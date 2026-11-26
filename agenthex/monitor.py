"""The terminal monitor: a read-only view of one bus, in the terminal (plan section 16).

It is for the owner who wants the bus in a terminal rather than in a browser. It
opens the store so that it cannot write, settles nothing, and shows what AgentHex
has recorded and what the System has issued: it infers nothing.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import select
import shutil
import sqlite3
import sys
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agenthex import clock as clockmod
from agenthex.errors import HexError
from agenthex.rules import owner as owner_rules
from agenthex.rules import status as status_rules
from agenthex.store import Store

WIDE = frozenset("WF")
ZERO_WIDTH = frozenset(("Cf", "Mn", "Me"))
STYLES = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "cyan": "36",
    "magenta": "35",
    "gray": "90",
}
KIND_STYLE = {
    "warning": "red",
    "probe": "yellow",
    "join-request": "magenta",
    "end-proposal": "magenta",
    "offer": "cyan",
    "notice": "cyan",
    "question": "yellow",
    "report": "green",
}
BUS_STATE_STYLE = {"open": "green", "closing": "yellow", "closed": "gray"}
PKG_STATE_STYLE = {
    "offered": "cyan",
    "open": "yellow",
    "taken": "green",
    "delivered": "magenta",
    "accepted": "green",
    "dropped": "gray",
    "failed": "red",
}
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
STD_OUTPUT_HANDLE = -11
DEFAULT_INTERVAL_S = 2.0
DEFAULT_FLOW = 12
MAX_ATTENTION = 6
MAX_DEADLINES = 4
ANSI_SEQUENCE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
Cell = str | tuple[str, str | None]


class _ArgumentError(Exception):
    """Raised by the monitor's argument parser so `main` returns 2 instead of exiting."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise _ArgumentError(message)


@dataclass
class _View:
    offset: int = 0
    paused: bool = False


# ---- cell width, clipping and colour


def _cell_width(ch: str) -> int:
    if unicodedata.category(ch) in ZERO_WIDTH:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in WIDE else 1


def text_width(text: str) -> int:
    """Width of plain text in terminal cells, wide East Asian characters as two."""
    return sum(_cell_width(ch) for ch in text)


def visible_width(text: str) -> int:
    """Width in terminal cells after stripping ANSI SGR sequences."""
    return text_width(ANSI_SEQUENCE.sub("", text))


def clip(text: str, width: int) -> str:
    """Truncate to at most `width` terminal cells, marking a cut with a trailing tilde."""
    if width < 1:
        return ""
    if text_width(text) <= width:
        return text
    kept: list[str] = []
    used = 1
    for ch in text:
        cell = _cell_width(ch)
        if used + cell > width:
            break
        kept.append(ch)
        used += cell
    return "".join(kept).rstrip() + "~"


def one_line(text: str) -> str:
    """Strip ANSI codes and collapse control characters and whitespace into one line."""
    stripped = ANSI_SEQUENCE.sub("", text)
    return " ".join("".join(ch if ch.isprintable() else " " for ch in stripped).split())


class Pen:
    """Wraps finished cells in ANSI SGR codes when colour is enabled."""

    def __init__(self, color: bool) -> None:
        self.color = color

    def __call__(self, text: str, *styles: str | None) -> str:
        codes = [STYLES[style] for style in styles if style]
        if not self.color or not codes or not text:
            return text
        return f"\x1b[{';'.join(codes)}m{text}\x1b[0m"


def _clip_prefix(text: str, budget: int) -> tuple[str, int]:
    """Take the longest prefix of `text` whose cell width is at most `budget`."""
    kept: list[str] = []
    used = 0
    for ch in text:
        cell = _cell_width(ch)
        if used + cell > budget:
            break
        kept.append(ch)
        used += cell
    return "".join(kept), used


def compose(
    parts: Sequence[tuple[str, str | None]], pen: Pen, width: int, sep: str = " | "
) -> str:
    """Join styled parts within `width` cells without letting colour break the layout."""
    if width < 1:
        return ""
    plain = sep.join(text for text, _ in parts)
    if text_width(plain) <= width:
        return sep.join(pen(text, style) if style else text for text, style in parts)
    if width == 1:
        return "~"
    # Reserve one cell for the trailing tilde so styled prefixes stay readable on narrow widths.
    budget = width - 1
    out: list[str] = []
    used = 0
    for index, (text, style) in enumerate(parts):
        if index > 0 and sep:
            piece, w = _clip_prefix(sep, budget - used)
            if piece:
                out.append(piece)
                used += w
            if len(piece) < len(sep):
                break
        piece, w = _clip_prefix(text, budget - used)
        if piece:
            out.append(pen(piece, style) if style else piece)
            used += w
        if len(piece) < len(text):
            break
    out.append("~")
    return "".join(out)


# ---- time formatting


def _parse_iso_ms(text: str | None) -> int | None:
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def _fmt_duration_ms(ms: int | float) -> str:
    seconds = int(max(0, ms) // 1000)
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    return f"{hours // 24}d"


def _fmt_relative_ms(target_ms: int | None, now_ms: int) -> tuple[str, bool]:
    """Format a deadline against `now_ms`, returning `(text, is_overdue)`."""
    if target_ms is None:
        return "-", False
    delta = target_ms - now_ms
    if delta < 0:
        return f"! {_fmt_duration_ms(-delta)} over", True
    return f"in {_fmt_duration_ms(delta)}", False


def _local_clock(iso_text: str | None) -> str:
    ms = _parse_iso_ms(iso_text)
    if ms is None:
        return "-"
    return datetime.fromtimestamp(ms / 1000, tz=UTC).astimezone().strftime("%H:%M:%S")


def _infer_now_ms(data: dict[str, Any]) -> int:
    """Resolve the reference timestamp for a pure `frame` call."""
    raw = data.get("now")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        parsed = _parse_iso_ms(raw)
        if parsed is not None:
            return parsed
    # `member_view` records `last_seen` and `quiet_for_ms` from the exact `now` of `status`.
    for member in data.get("members", ()):
        last_seen = _parse_iso_ms(member.get("last_seen"))
        quiet = member.get("quiet_for_ms")
        if last_seen is not None and isinstance(quiet, (int, float)):
            return last_seen + int(quiet)
    candidates: list[int] = []
    bus = data.get("bus") or {}
    created = _parse_iso_ms(bus.get("created_at"))
    if created is not None:
        candidates.append(created)
    for msg in data.get("messages", ()):
        ts = _parse_iso_ms(msg.get("created_at"))
        if ts is not None:
            candidates.append(ts)
    return max(candidates) if candidates else int(time.time() * 1000)


# ---- tables


@dataclass(frozen=True)
class Column:
    title: str
    width: int | None
    optional: int = 0


ROSTER_COLUMNS = (
    Column("role", 14),
    Column("state", 14),
    Column("quiet / interval", 16),
    Column("platform", 10, optional=2),
    Column("packages", None),
)
WAITING_COLUMNS = (
    Column("#", 5),
    Column("kind", 12),
    Column("from", 12, optional=2),
    Column("awaiting", 18),
    Column("due", 12, optional=1),
    Column("body", None),
)
PACKAGE_COLUMNS = (
    Column("id", 5),
    Column("state", 10),
    Column("holder / offered", 16),
    Column("delivery", 12, optional=1),
    Column("locks", 5, optional=2),
    Column("title", None),
)
LOCK_COLUMNS = (
    Column("wp", 5),
    Column("assignee", 13),
    Column("paths", 5, optional=1),
    Column("package", 18, optional=2),
    Column("first path", None),
)
DEADLINE_COLUMNS = (
    Column("due", 12),
    Column("rule", 18),
    Column("about", None),
)
FLOW_COLUMNS = (
    Column("#", 5),
    Column("time", 8, optional=1),
    Column("from", 12),
    Column("kind", 12),
    Column("to", 12, optional=3),
    Column("re", 5, optional=4),
    Column("ack", 18, optional=2),
    Column("message", None),
)


class Table:
    """Fixed-width text table whose optional columns drop away on narrow terminals."""

    GAP = "  "

    def __init__(self, columns: Sequence[Column], pen: Pen, *, min_flex: int = 16) -> None:
        self.columns = tuple(columns)
        self.pen = pen
        self.min_flex = min_flex
        self._layouts: dict[int, list[int]] = {}

    def _layout(self, width: int) -> list[int]:
        cached = self._layouts.get(width)
        if cached is not None:
            return cached
        chosen = [i for i, c in enumerate(self.columns) if c.width is not None and not c.optional]
        flex = [i for i, c in enumerate(self.columns) if c.width is None]
        optional = sorted(
            (i for i, c in enumerate(self.columns) if c.optional),
            key=lambda i: self.columns[i].optional,
        )
        for index in optional:
            cols = chosen + [index] + flex
            fixed = sum(self.columns[i].width or 0 for i in cols)
            if fixed + len(self.GAP) * (len(cols) - 1) + self.min_flex <= width:
                chosen.append(index)
        layout = sorted(chosen + flex)
        self._layouts[width] = layout
        return layout

    def row(self, cells: dict[str, Cell], width: int) -> tuple[str, int]:
        fitted: list[tuple[Column, int, int]] = []
        used = 0
        for index in self._layout(width):
            leading = len(self.GAP) if fitted else 0
            column = self.columns[index]
            room = width - used - leading
            if room <= 0 or room < (self.min_flex // 2 if column.width is None else 4):
                break
            size = room if column.width is None else min(column.width, room)
            fitted.append((column, size, leading))
            used += leading + size
        parts: list[str] = []
        for idx, (column, size, leading) in enumerate(fitted):
            cell = cells.get(column.title, "")
            text, style = cell if isinstance(cell, tuple) else (cell, None)
            shown = clip(text, size)
            is_last = idx == len(fitted) - 1
            # Leaving trailing spaces off the last cell keeps colour and plain output identical.
            padded = shown.rstrip() if is_last else shown + " " * (size - text_width(shown))
            prefix = self.GAP if leading else ""
            parts.append(prefix + (self.pen(padded, style) if style else padded))
        return "".join(parts), used

    def header(self, width: int) -> list[str]:
        text, used = self.row(
            {column.title: (column.title, "gray") for column in self.columns}, width
        )
        return [text, self.pen("-" * used, "dim")]


# ---- read-only data collection


def collect(bus_dir: Path, *, clock: clockmod.Clock | None = None) -> dict[str, Any]:
    """Read one consistent snapshot of the bus without writing to or settling it."""
    store = Store.open(bus_dir, clock=clock, readonly=True)
    try:
        store.conn.execute("BEGIN")
        try:
            now = store.now
            snap = status_rules.status(store, now)
            logged = owner_rules.log(store, now)
            cfg = owner_rules.get_settings(store)["settings"]
            store.conn.execute("COMMIT")
        except BaseException:
            try:
                store.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    finally:
        store.close()
    return {
        **snap,
        "messages": logged["messages"],
        "settings": cfg,
        "now": clockmod.iso(now),
    }


def _message_matches(
    msg: dict[str, Any], *, role: str | None = None, package: int | None = None
) -> bool:
    if role:
        needle = role.lower()
        sender = str(msg.get("sender") or "").lower()
        recipients = [str(r).lower() for r in msg.get("recipients", ())]
        if needle not in sender and not any(needle in r for r in recipients):
            return False
    if package is not None:
        about = str(msg.get("about") or "")
        tag = str(msg.get("tag") or "")
        if about != f"package:{package}" and tag not in (
            str(package),
            f"package:{package}",
            f"wp:{package}",
        ):
            return False
    return True


def _lock_groups(locks: Sequence[dict[str, Any]]) -> list[tuple[tuple[int, str, str], list[dict[str, Any]]]]:
    groups: dict[tuple[int, str, str], list[dict[str, Any]]] = defaultdict(list)
    for lock in locks:
        key = (int(lock["wp_id"]), str(lock.get("title") or ""), str(lock.get("assignee") or "-"))
        groups[key].append(lock)
    return sorted(groups.items(), key=lambda item: (item[0][0], item[0][2]))


def _open_probed_roles(messages: Sequence[dict[str, Any]]) -> set[str]:
    """Roles with an unacknowledged probe in the log (recorded facts only)."""
    probed: set[str] = set()
    for msg in messages:
        if msg.get("kind") != "probe" or msg.get("outcome") is not None:
            continue
        acks = msg.get("acks") or {}
        for recipient in msg.get("recipients", ()):
            if recipient not in acks:
                probed.add(str(recipient))
    return probed


def _collect_attention(
    data: dict[str, Any], now_ms: int
) -> list[tuple[str, str, str]]:
    """Gather recorded warnings, unreachable or quiet members, and overdue items."""
    items: list[tuple[str, str, str]] = []
    for member in data.get("members", ()):
        role = str(member["role"])
        state = str(member.get("state") or "")
        if state == "unreachable":
            quiet = _fmt_duration_ms(member.get("quiet_for_ms", 0))
            items.append(("red", "! unreach", f"{role} is unreachable (quiet {quiet})"))
        elif state == "present":
            away = member.get("away")
            away_until = _parse_iso_ms(away.get("until")) if isinstance(away, dict) else None
            quiet_ms = int(member.get("quiet_for_ms", 0))
            interval_ms = int(member.get("poll_interval_ms", 0))
            if (away_until is None or away_until <= now_ms) and interval_ms > 0 and quiet_ms > interval_ms:
                items.append(
                    (
                        "yellow",
                        "quiet",
                        f"{role} quiet {_fmt_duration_ms(quiet_ms)} (interval {_fmt_duration_ms(interval_ms)})",
                    )
                )
    for msg in reversed(data.get("messages", ())):
        if msg.get("kind") != "warning":
            continue
        acks = msg.get("acks") or {}
        recipients = [str(r) for r in msg.get("recipients", ())]
        unacked = [r for r in recipients if r not in acks]
        state_note = f"unacked by {','.join(unacked)}" if unacked else "acked"
        items.append(
            (
                "red",
                "! warning",
                f"#{msg['msg_id']} -> {','.join(recipients) or '-'} ({state_note}): {one_line(str(msg.get('body') or ''))}",
            )
        )
    for group_name, key in (("proposal", "proposals"), ("ask", "asks")):
        for entry in data.get(key, ()):
            due_ms = _parse_iso_ms(entry.get("due_at"))
            if due_ms is not None and due_ms < now_ms:
                over = _fmt_duration_ms(now_ms - due_ms)
                awaiting = ", ".join(entry.get("awaiting") or ()) or "-"
                items.append(
                    (
                        "red",
                        "! overdue",
                        f"{group_name} #{entry['msg_id']} ({entry['kind']}) overdue {over}; awaiting {awaiting}",
                    )
                )
    for pkg in data.get("packages", ()):
        if pkg.get("state") == "taken":
            due_ms = _parse_iso_ms(pkg.get("delivery_time"))
            if due_ms is not None and due_ms < now_ms:
                over = _fmt_duration_ms(now_ms - due_ms)
                items.append(
                    (
                        "red",
                        "! overdue",
                        f"package #{pkg['wp_id']} ({pkg.get('assignee') or '-'}) delivery overdue {over}",
                    )
                )
    return items


# ---- pure frame rendering


def _fit_lines(lines: Sequence[tuple[str, int]], limit: int, width: int) -> list[str]:
    """Drop the least important lines in fixed rank order so a frame fits in `limit` rows."""
    if limit <= 0:
        return []
    if len(lines) <= limit:
        return [text for text, _ in lines]
    kept = list(lines)
    while len(kept) >= limit and max(rank for _, rank in kept) > 0:
        kept.pop(max(range(len(kept)), key=lambda index: (kept[index][1], index)))
    shown = min(len(kept), max(limit - 1, 0))
    notice = f"... {len(lines) - shown} lines hidden: enlarge the terminal, or use --once or --json"
    return [text for text, _ in kept[:shown]] + [clip(notice, width)]


def frame(data: dict[str, Any], *, width: int, height: int, color: bool) -> list[str]:
    """The lines of one screen, from what `status` and `log` give.

    A pure function of its input, so that it is tested without a terminal. No line
    is wider than `width` terminal cells, Chinese text counted as two, and colour
    codes never break the layout. There are at most `height` lines; when the
    essential lines do not fit, the last one says how many are hidden.
    """
    if width < 1 or height < 1:
        return []
    pen = Pen(color)
    now_ms = _infer_now_ms(data)
    view_cfg = data.get("view") or {}
    flow_limit = int(view_cfg.get("flow", DEFAULT_FLOW))
    offset = int(view_cfg.get("offset", 0))
    paused = bool(view_cfg.get("paused", False))
    interval = view_cfg.get("interval")
    role_filter = view_cfg.get("role")
    package_filter = view_cfg.get("package")

    bus = data.get("bus") or {}
    members = list(data.get("members") or ())
    proposals = list(data.get("proposals") or ())
    asks = list(data.get("asks") or ())
    packages = list(data.get("packages") or ())
    locks = list(data.get("locks") or ())
    deadlines = list(data.get("next_deadlines") or ())
    all_messages = list(data.get("messages") or ())
    warning_count = int(data.get("warnings") or 0)

    filtered_msgs = [
        m for m in all_messages if _message_matches(m, role=role_filter, package=package_filter)
    ]
    max_offset = max(0, len(filtered_msgs) - flow_limit)
    offset = min(max(0, offset), max_offset)
    end = len(filtered_msgs) - offset
    window = filtered_msgs[max(0, end - flow_limit) : end] if end > 0 else []

    lines: list[tuple[str, int]] = []

    def put(text: str, rank: int = 0) -> None:
        lines.append((text, rank))

    def gap() -> None:
        put("", rank=90)

    def section(title: str, note: str, rank: int = 0, table: Table | None = None) -> None:
        parts: list[tuple[str, str | None]] = [(title, "bold")]
        if note:
            parts.append((note, "gray"))
        put(compose(parts, pen, width, sep="  "), rank)
        if table is not None:
            for hdr in table.header(width):
                put(hdr, rank or 5)

    # ---- Header (rank 0)
    workspace_raw = str(bus.get("workspace") or "")
    workspace_name = Path(workspace_raw).name if workspace_raw else "-"
    bus_state = str(bus.get("state") or "unknown")
    header_parts: list[tuple[str, str | None]] = [
        ("AgentHex monitor", "bold"),
        (one_line(workspace_name), None),
        (f"bus: {bus_state}", BUS_STATE_STYLE.get(bus_state)),
        (_local_clock(clockmod.iso(now_ms)), None),
        ("read-only", "cyan"),
    ]
    if interval is not None:
        header_parts.append((f"refresh {interval:g}s", None))
    if paused:
        header_parts.append(("PAUSED", "yellow"))
    if offset:
        header_parts.append((f"{offset} newer hidden", "yellow"))
    put(compose(header_parts, pen, width))

    present_n = int(bus.get("present", sum(1 for m in members if m.get("state") == "present")))
    total_n = int(bus.get("members", len(members)))
    unreach_n = int(bus.get("unreachable", sum(1 for m in members if m.get("state") == "unreachable")))
    waiting_n = len(proposals) + len(asks)
    stats: list[tuple[str, str | None]] = [
        ("  members ", "gray"),
        (f"{present_n}/{total_n}", None),
    ]
    if unreach_n:
        stats += [(" (", "gray"), (f"{unreach_n} unreachable", "red"), (")", "gray")]
    stats += [
        (" | waiting ", "gray"),
        (str(waiting_n), "yellow" if waiting_n else None),
        (" | packages ", "gray"),
        (str(len(packages)), None),
        (" | locks ", "gray"),
        (str(len(locks)), None),
        (" | warnings ", "gray"),
        (str(warning_count), "red" if warning_count else None),
        (" | messages ", "gray"),
        (str(len(all_messages)), None),
    ]
    put(compose(stats, pen, width, sep=""))

    # ---- Attention & Warnings (rank 8-9)
    gap()
    attention = _collect_attention(data, now_ms)
    if attention:
        note = f"{len(attention)} item(s); {warning_count} warning(s) issued"
        section("ATTENTION", note, rank=8)
        for style, tag, text in attention[:MAX_ATTENTION]:
            put(compose([("  ", None), (tag, style), (f"  {text}", None)], pen, width, sep=""), rank=9)
        if len(attention) > MAX_ATTENTION:
            put(
                compose(
                    [(f"  ... {len(attention) - MAX_ATTENTION} more: use --once or --json", "gray")],
                    pen,
                    width,
                    sep="",
                ),
                rank=9,
            )
    else:
        put(
            compose(
                [("ATTENTION", "bold"), ("none", "green"), ("no warnings, unreachable members, or overdue items", "gray")],
                pen,
                width,
                sep="  ",
            ),
            rank=8,
        )

    # ---- Roster (rank 0 for rows, 5 for table headers)
    gap()
    if not members:
        put(compose([("ROSTER", "bold"), ("no members", "gray")], pen, width, sep="  "))
    else:
        probed = _open_probed_roles(all_messages)
        held_by_role: dict[str, list[str]] = defaultdict(list)
        for pkg in packages:
            assignee = pkg.get("assignee")
            if assignee:
                held_by_role[str(assignee)].append(f"#{pkg['wp_id']}")
        roster_table = Table(ROSTER_COLUMNS, pen)
        section("ROSTER", f"{total_n} live member(s)", table=roster_table)
        for member in members:
            role = str(member["role"])
            state = str(member.get("state") or "")
            away = member.get("away")
            away_until = _parse_iso_ms(away.get("until")) if isinstance(away, dict) else None
            is_away = away_until is not None and away_until > now_ms
            if state == "unreachable":
                state_cell: Cell = ("! unreachable", "red")
            elif is_away:
                rem = _fmt_duration_ms(away_until - now_ms)
                state_cell = (f"away {rem}", "cyan")
            elif role in probed:
                state_cell = ("probed", "yellow")
            else:
                state_cell = (state, "green" if state == "present" else None)

            quiet_ms = int(member.get("quiet_for_ms", 0))
            interval_ms = int(member.get("poll_interval_ms", 0))
            quiet_text = f"{_fmt_duration_ms(quiet_ms)} / {_fmt_duration_ms(interval_ms)}"
            over_interval = (
                state == "present" and not is_away and interval_ms > 0 and quiet_ms > interval_ms
            )
            if state == "unreachable":
                quiet_cell: Cell = (f"! {quiet_text}", "red")
            elif over_interval:
                quiet_cell = (f"! {quiet_text}", "yellow")
            else:
                quiet_cell = quiet_text

            pkg_list = " ".join(held_by_role.get(role, ())) or "-"
            if is_away and isinstance(away, dict) and away.get("note"):
                pkg_list = f"{pkg_list} | away: {one_line(str(away['note']))}" if pkg_list != "-" else f"away: {one_line(str(away['note']))}"
            put(
                roster_table.row(
                    {
                        "role": (role, "bold"),
                        "state": state_cell,
                        "quiet / interval": quiet_cell,
                        "platform": str(member.get("platform") or "-"),
                        "packages": pkg_list,
                    },
                    width,
                )[0]
            )

    # ---- Waiting: Proposals & Asks (rank 10-15)
    gap()
    waiting_items = proposals + asks
    if not waiting_items:
        put(compose([("WAITING", "bold"), ("no open proposals or asks", "gray")], pen, width, sep="  "), rank=10)
    else:
        waiting_table = Table(WAITING_COLUMNS, pen)
        section(
            "WAITING",
            f"{len(proposals)} proposal(s), {len(asks)} ask(s)",
            rank=10,
            table=waiting_table,
        )
        for idx, item in enumerate(waiting_items):
            kind = str(item.get("kind") or "")
            awaiting = ", ".join(item.get("awaiting") or ()) or "-"
            holder = item.get("holder")
            if holder:
                awaiting = f"holder:{holder}"
            due_text, overdue = _fmt_relative_ms(_parse_iso_ms(item.get("due_at")), now_ms)
            due_cell: Cell = (due_text, "red" if overdue else ("gray" if due_text == "-" else None))
            put(
                waiting_table.row(
                    {
                        "#": str(item.get("msg_id", "")),
                        "kind": (kind, KIND_STYLE.get(kind)),
                        "from": str(item.get("sender") or "-"),
                        "awaiting": (awaiting, "yellow"),
                        "due": due_cell,
                        "body": one_line(str(item.get("body") or "")),
                    },
                    width,
                )[0],
                rank=11 + min(idx, 4),
            )

    # ---- Packages (rank 20 for header, 21-24 for first 4, 71+ beyond)
    gap()
    if not packages:
        put(compose([("PACKAGES", "bold"), ("none", "gray")], pen, width, sep="  "), rank=20)
    else:
        pkg_table = Table(PACKAGE_COLUMNS, pen)
        section("PACKAGES", f"{len(packages)} live package(s)", rank=20, table=pkg_table)
        for idx, pkg in enumerate(packages):
            state = str(pkg.get("state") or "")
            assignee = pkg.get("assignee")
            if assignee:
                who: Cell = (str(assignee), "bold")
            else:
                named = ", ".join(pkg.get("named") or ())
                who = (f"to: {named}" if named else f"open (r{pkg.get('round', 1)})", "gray")
            due_text, overdue = _fmt_relative_ms(_parse_iso_ms(pkg.get("delivery_time")), now_ms)
            if state != "taken":
                overdue = False
            due_cell = (due_text, "red" if overdue else ("gray" if due_text == "-" else None))
            locked_n = sum(1 for p in pkg.get("paths") or () if p.get("locked"))
            put(
                pkg_table.row(
                    {
                        "id": f"#{pkg['wp_id']}",
                        "state": (state, PKG_STATE_STYLE.get(state)),
                        "holder / offered": who,
                        "delivery": due_cell,
                        "locks": (str(locked_n), "cyan" if locked_n else "gray"),
                        "title": one_line(str(pkg.get("title") or "")),
                    },
                    width,
                )[0],
                rank=24 - idx if idx < 4 else 71 + idx,
            )

    # ---- Messages (rank 47 for header, 48+ for rows)
    gap()
    if not window:
        note = "none matching filter" if (role_filter or package_filter) else "none"
        put(compose([("MESSAGES", "bold"), (note, "gray")], pen, width, sep="  "), rank=47)
    else:
        flow_table = Table(FLOW_COLUMNS, pen)
        narrow = (
            f" | {len(filtered_msgs)} match(es)"
            if (role_filter or package_filter)
            else " | --role / --package narrow"
        )
        section("MESSAGES", f"latest first | [ older ] newer{narrow}", rank=47, table=flow_table)
        for idx, msg in enumerate(reversed(window)):
            recipients = [str(r) for r in msg.get("recipients") or ()]
            acks = msg.get("acks") or {}
            missing = [r for r in recipients if r not in acks]
            if not recipients:
                ack_cell: Cell = ("-", "gray")
            elif not missing:
                ack_cell = (f"{len(recipients)}/{len(recipients)}", "green")
            else:
                ack_cell = (
                    f"{len(recipients) - len(missing)}/{len(recipients)} -{','.join(missing)}",
                    "yellow",
                )
            sender = str(msg.get("sender") or "")
            kind = str(msg.get("kind") or "")
            reply_to = msg.get("reply_to")
            put(
                flow_table.row(
                    {
                        "#": str(msg.get("msg_id", "")),
                        "time": _local_clock(msg.get("created_at")),
                        "from": (sender, "cyan" if sender == "System" else None),
                        "kind": (kind, KIND_STYLE.get(kind)),
                        "to": ",".join(recipients) or "-",
                        "re": f"re{reply_to}" if reply_to is not None else "",
                        "ack": ack_cell,
                        "message": one_line(str(msg.get("body") or "")),
                    },
                    width,
                )[0],
                rank=48 + idx,
            )

    # ---- Locks (rank 61 for header, 62+ for rows)
    gap()
    if not locks:
        put(compose([("LOCKS", "bold"), ("none", "gray")], pen, width, sep="  "), rank=61)
    else:
        lock_table = Table(LOCK_COLUMNS, pen)
        section("LOCKS", f"{len(locks)} path(s) | --locks lists every path", rank=61, table=lock_table)
        for idx, ((wp_id, title, assignee), group) in enumerate(_lock_groups(locks)):
            first = one_line(str(group[0]["path"]))
            if len(group) > 1:
                first = f"{first} (+{len(group) - 1})"
            put(
                lock_table.row(
                    {
                        "wp": f"#{wp_id}",
                        "assignee": (assignee, "bold"),
                        "paths": str(len(group)),
                        "package": one_line(title),
                        "first path": first,
                    },
                    width,
                )[0],
                rank=62 + idx,
            )

    # ---- Next Deadlines (rank 65 for header, 66+ for rows)
    gap()
    if not deadlines:
        put(compose([("DEADLINES", "bold"), ("none", "gray")], pen, width, sep="  "), rank=65)
    else:
        dl_table = Table(DEADLINE_COLUMNS, pen)
        section("DEADLINES", f"next {min(len(deadlines), MAX_DEADLINES)} of {len(deadlines)}", rank=65, table=dl_table)
        role_by_id = {str(m["id"]): str(m["role"]) for m in members if "id" in m}
        for idx, dl in enumerate(deadlines[:MAX_DEADLINES]):
            due_text, overdue = _fmt_relative_ms(_parse_iso_ms(dl.get("due_at")), now_ms)
            rule = str(dl.get("rule") or "")
            about = str(dl.get("about") or "")
            if rule == "member.quiet" and about in role_by_id:
                about = f"member:{about} ({role_by_id[about]})"
            put(
                dl_table.row(
                    {
                        "due": (due_text, "red" if overdue else None),
                        "rule": rule,
                        "about": about,
                    },
                    width,
                )[0],
                rank=66 + idx,
            )

    # ---- Footer (rank 0)
    gap()
    put(
        compose(
            [("q quit | [ ] older/newer | p pause | r refresh | read-only", "gray")],
            pen,
            width,
        )
    )
    return _fit_lines(lines, height, width)


# ---- non-live output modes


def _print_locks(data: dict[str, Any]) -> None:
    locks = list(data.get("locks") or ())
    groups = _lock_groups(locks)
    print(f"{len(locks)} locked path(s) in {len(groups)} package(s)")
    for (wp_id, title, assignee), group in groups:
        print(f"\n#{wp_id} | {assignee} | {title} | {len(group)} path(s)")
        for lock in group:
            print(f"  {lock['path']}  (claimed {_local_clock(lock.get('claimed_at'))})")


def _print_message(msg: dict[str, Any], by_id: dict[int, dict[str, Any]], now_ms: int) -> None:
    recipients = [str(r) for r in msg.get("recipients") or ()]
    created_ms = _parse_iso_ms(msg.get("created_at"))
    stamp = (
        datetime.fromtimestamp(created_ms / 1000, tz=UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        if created_ms is not None
        else "-"
    )
    head = f"#{msg['msg_id']}  {stamp}  {msg['sender']} -> {', '.join(recipients) or '-'}  [{msg['kind']}]"
    if msg.get("about"):
        head += f"  about={msg['about']}"
    if msg.get("tag"):
        head += f"  tag={msg['tag']}"
    if msg.get("reply_to") is not None:
        head += f"  reply_to=#{msg['reply_to']}"
    if msg.get("outcome"):
        head += f"  outcome={msg['outcome']}"
    print(head)

    acks = msg.get("acks") or {}
    received: list[str] = []
    for role, rec in acks.items():
        acked_ms = _parse_iso_ms(rec.get("acked_at"))
        delta = (
            f" +{_fmt_duration_ms(acked_ms - created_ms)}"
            if acked_ms is not None and created_ms is not None
            else ""
        )
        verdict = f" ({rec['verdict']})" if rec.get("verdict") else ""
        received.append(f"{role}{delta}{verdict}")
    pending = [r for r in recipients if r not in acks]
    receipt_line = f"  received by: {', '.join(received) or '-'}"
    if pending:
        receipt_line += f" | pending: {', '.join(pending)}"
    print(receipt_line)
    print(msg.get("body") or "")

    reply_to = msg.get("reply_to")
    parent = by_id.get(reply_to) if reply_to is not None else None
    if parent is not None:
        print(f"  replies to #{parent['msg_id']} ({parent['kind']} by {parent['sender']})")
    for reply in by_id.values():
        if reply.get("reply_to") == msg["msg_id"]:
            r_ms = _parse_iso_ms(reply.get("created_at"))
            age = _fmt_duration_ms(now_ms - r_ms) if r_ms is not None else "-"
            print(f"  reply #{reply['msg_id']} {reply['kind']} by {reply['sender']} ({age} ago)")
    print()


def _show_messages(data: dict[str, Any], raw_ids: str) -> int:
    try:
        wanted = [int(part) for part in raw_ids.split(",") if part.strip()]
    except ValueError as exc:
        raise _ArgumentError("--show expects comma-separated message ids") from exc
    if not wanted:
        raise _ArgumentError("--show expects at least one message id")
    by_id = {int(m["msg_id"]): m for m in data.get("messages") or ()}
    now_ms = _infer_now_ms(data)
    missing: list[int] = []
    for msg_id in wanted:
        if msg_id in by_id:
            _print_message(by_id[msg_id], by_id, now_ms)
        else:
            missing.append(msg_id)
    if missing:
        names = ", ".join(f"#{mid}" for mid in missing)
        print(f"no such message on the bus: {names}", file=sys.stderr)
        return 1
    return 0


# ---- console mode and live loop


def _kernel32() -> tuple[Any, Any]:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = (wintypes.DWORD,)
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    return kernel32, wintypes


def _enable_vt() -> tuple[bool, Callable[[], None] | None]:
    """Let the Windows console interpret ANSI sequences, returning how to restore its mode."""
    if os.name != "nt":
        return True, None
    kernel32, wintypes = _kernel32()
    handle = kernel32.GetStdHandle(wintypes.DWORD(STD_OUTPUT_HANDLE))
    mode = wintypes.DWORD()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False, None
    if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
        return True, None
    if not kernel32.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING):
        return False, None
    return True, lambda: kernel32.SetConsoleMode(handle, mode.value)


def _resolve_color(requested: str) -> tuple[bool, bool, Callable[[], None] | None]:
    """Return whether to colour, whether cursor addressing works, and console-mode restore."""
    if requested == "never" or (
        requested == "auto" and (os.environ.get("NO_COLOR") or not sys.stdout.isatty())
    ):
        return False, False, None
    available, restore = _enable_vt()
    if requested == "always":
        return True, True, restore
    return available, available, restore


def _prepare_input() -> Callable[[], None]:
    """Make single keypresses readable without Enter while leaving Ctrl+C working."""
    if os.name == "nt":
        return lambda: None
    import termios
    import tty

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    return lambda: termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def _read_keys(interactive: bool) -> str:
    if not interactive:
        return ""
    try:
        if os.name == "nt":
            import msvcrt

            keys: list[str] = []
            while msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in ("\x00", "\xe0"):
                    msvcrt.getwch()
                    continue
                keys.append(key)
            return "".join(keys)
        ready, _, _ = select.select([sys.stdin], [], [], 0)
        return os.read(sys.stdin.fileno(), 64).decode("utf-8", "replace") if ready else ""
    except (OSError, ImportError, ValueError):
        return ""


def _resolve_size(args: argparse.Namespace) -> tuple[int, int]:
    size = shutil.get_terminal_size()
    width = args.width if args.width is not None else max(40, size.columns - 1)
    height = args.height if args.height is not None else max(10, size.lines - 1)
    return width, height


def _run_live(
    args: argparse.Namespace,
    bus_dir: Path,
    *,
    color: bool,
    addressing: bool,
) -> int:
    view = _View()
    interactive = sys.stdin.isatty()
    restore_input = _prepare_input() if interactive else None
    out = sys.stdout
    pen = Pen(color)
    failed = False
    try:
        if addressing:
            out.write("\x1b[?25l")
        due = 0.0
        dirty = True
        frames = 0
        while True:
            for key in _read_keys(interactive):
                if key in ("q", "\x03"):
                    # A console may hand Ctrl+C over as a keystroke rather than a signal.
                    return 130 if key == "\x03" else (1 if failed else 0)
                if key == "p":
                    view.paused = not view.paused
                elif key == "[":
                    view.offset += args.flow
                elif key == "]":
                    view.offset = max(0, view.offset - args.flow)
                elif key != "r":
                    continue
                dirty = True
            now_mono = time.monotonic()
            dirty = dirty or (not view.paused and now_mono >= due)
            if dirty:
                due = now_mono + args.interval
                dirty = False
                failed = False
                width, height = _resolve_size(args)
                clearing = "\x1b[H\x1b[J" if addressing else "\n"
                try:
                    data = collect(bus_dir)
                    matching = sum(
                        1
                        for m in data.get("messages") or ()
                        if _message_matches(m, role=args.role, package=args.package)
                    )
                    view.offset = min(view.offset, max(0, matching - args.flow))
                    data["view"] = {
                        "flow": args.flow,
                        "offset": view.offset,
                        "paused": view.paused,
                        "interval": args.interval,
                        "role": args.role,
                        "package": args.package,
                    }
                    lines = frame(data, width=width, height=height, color=color)
                    out.write(clearing + "\n".join(lines))
                except (HexError, sqlite3.Error, OSError) as exc:
                    failed = True
                    out.write(
                        clearing
                        + compose(
                            [
                                ("AgentHex monitor", "bold"),
                                ("UNAVAILABLE", "red"),
                                (str(exc), None),
                                (f"retrying every {args.interval:g}s", "gray"),
                            ],
                            pen,
                            width,
                        )
                    )
                except Exception as exc:
                    failed = True
                    out.write(
                        clearing
                        + compose(
                            [
                                ("AgentHex monitor", "bold"),
                                ("INTERNAL ERROR", "red"),
                                (f"{type(exc).__name__}: {exc}", None),
                                ("rerun with --once for the traceback", "gray"),
                            ],
                            pen,
                            width,
                        )
                    )
                out.flush()
                frames += 1
                if args.frames and frames >= args.frames:
                    break
            time.sleep(0.05)
        return 1 if failed else 0
    finally:
        if addressing:
            out.write("\x1b[?25h\n")
            out.flush()
        if restore_input is not None:
            restore_input()


# ---- CLI entry point


def _build_parser() -> _Parser:
    parser = _Parser(
        prog="agenthex monitor",
        description=(
            "Read-only terminal view of one AgentHex bus: roster, open proposals and asks, "
            "work packages, locks, warnings, deadlines and the message flow."
        ),
    )
    parser.add_argument(
        "--interval", type=float, default=DEFAULT_INTERVAL_S, help="live refresh in seconds; default 2"
    )
    parser.add_argument(
        "--flow", type=int, default=DEFAULT_FLOW, help="messages shown per page; default 12"
    )
    parser.add_argument("--role", help="narrow messages to those sent by or addressed to a matching role")
    parser.add_argument(
        "--package",
        "--wp",
        dest="package",
        type=int,
        metavar="ID",
        help="narrow messages to those about work package ID",
    )
    parser.add_argument("--width", type=int, help="force the frame width instead of the terminal width")
    parser.add_argument("--height", type=int, help="force the frame height instead of the terminal height")
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    parser.add_argument("--frames", type=int, default=0, help="leave live mode after this many frames")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="print one frame and leave")
    mode.add_argument("--json", action="store_true", help="print bus data as JSON and leave")
    mode.add_argument("--locks", action="store_true", help="print every file lock and leave")
    mode.add_argument(
        "--show", metavar="ID[,ID...]", help="print full message bodies with their reply threads and leave"
    )
    return parser


def main(argv: list[str], *, bus_dir: Path) -> int:
    """`agenthex monitor [options] --bus DIR`: the live view, until it is quit."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
        if args.interval < 0.2:
            raise _ArgumentError("--interval must be at least 0.2 seconds")
        if args.flow < 1:
            raise _ArgumentError("--flow must be at least 1")
        if args.width is not None and args.width < 40:
            raise _ArgumentError("--width must be at least 40")
        if args.height is not None and args.height < 10:
            raise _ArgumentError("--height must be at least 10")
        if args.frames < 0:
            raise _ArgumentError("--frames cannot be negative")
    except _ArgumentError as exc:
        print(f"agenthex monitor: {exc}", file=sys.stderr)
        return 2
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0

    try:
        color, addressing, restore = _resolve_color(args.color)
    except (OSError, AttributeError, ValueError):
        color = addressing = args.color == "always"
        restore = None

    try:
        if args.show is not None:
            data = collect(bus_dir)
            return _show_messages(data, args.show)
        if args.json:
            data = collect(bus_dir)
            if args.role or args.package is not None:
                data["messages"] = [
                    m
                    for m in data.get("messages") or ()
                    if _message_matches(m, role=args.role, package=args.package)
                ]
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        if args.locks:
            _print_locks(collect(bus_dir))
            return 0
        if args.once:
            data = collect(bus_dir)
            data["view"] = {
                "flow": args.flow,
                "offset": 0,
                "paused": False,
                "role": args.role,
                "package": args.package,
            }
            width, height = _resolve_size(args)
            print("\n".join(frame(data, width=width, height=height, color=color)))
            return 0
        return _run_live(args, bus_dir, color=color, addressing=addressing)
    except _ArgumentError as exc:
        print(f"agenthex monitor: {exc}", file=sys.stderr)
        return 2
    except (HexError, sqlite3.Error, OSError) as exc:
        print(f"agenthex monitor: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        if restore is not None:
            restore()
