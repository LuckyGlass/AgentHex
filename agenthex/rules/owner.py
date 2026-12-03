"""The owner's commands (plan section 8.10): what only the owner does.

There is no credential for the owner. On one machine there is no security boundary
(plan section 18.4): these commands are the owner's because the skill says so, and
because each asks for a confirmation that has to be typed.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from agenthex import clock as clockmod
from agenthex import events, messaging, pending
from agenthex import settings as settingsmod
from agenthex.errors import BadArgument, HexError
from agenthex.store import CLOSING, CLOSED, EJECTED, OPEN, PRESENT, Store

CONFIRMATION = "The confirmation is the name of what is being acted on, given again with --confirm."


def close_bus(store: Store, now: int) -> dict[str, Any]:
    """Put the bus into closing (I09). Members are told; it closes when nobody is left."""
    from agenthex.rules import members

    state = store.bus_state()
    if state == CLOSED:
        raise HexError("bus_closed", "This bus is closed.")
    if state == CLOSING:
        return {"state": state, "already_closing": True}
    store.run("UPDATE bus SET state = ? WHERE id = 1", (CLOSING,))
    events.record(store, now, events.BUS_CLOSING, "bus")
    # Nothing that needs a vote can pass on a closing bus.
    for proposal in store.all(
        "SELECT id FROM messages WHERE kind IN (?, ?) AND closed_ms IS NULL",
        messaging.PROPOSAL_KINDS,
    ):
        msg_id = int(proposal["id"])
        pending.cancel(store, pending.VOTE_DUE)
        pending.cancel(store, pending.VOTE_HARD_DUE, msg_id)
        messaging.close(store, now, msg_id, "withdrawn")
        events.record(store, now, events.PROPOSAL_WITHDRAWN, f"msg:{msg_id}")
    messaging.notify(
        store,
        now,
        [int(m["id"]) for m in store.present_members()],
        "The owner is closing the bus. Finish what is in hand and leave with a handoff.",
    )
    # With nobody left whose leaving would close it, it closes here and now.
    members.close_if_empty(store, now)
    return {"state": store.bus_state()}


def rotate_key(store: Store, now: int) -> dict[str, Any]:
    """A new bus key. The old one stops working; admitted members keep working (D04)."""
    from agenthex import identity

    key = identity.new_token()
    store.run("UPDATE bus SET key_hash = ? WHERE id = 1", (identity.token_hash(key),))
    events.record(store, now, events.KEY_ROTATED, "bus")
    return {"key": key, "shown_once": True}


def set_setting(store: Store, now: int, key: str, value: str) -> dict[str, Any]:
    """Change a setting and announce it (D14)."""
    changed = settingsmod.set_value(store, key, value)
    events.record(store, now, events.CONFIG_CHANGED, f"setting:{key}")
    shown = (
        clockmod.human(changed["value"])
        if settingsmod.is_duration(key)
        else json.dumps(changed["value"])
    )
    messaging.notify(
        store,
        now,
        [int(m["id"]) for m in store.present_members()],
        f"The owner changed the setting {key} to {shown}.",
        about=f"setting:{key}",
    )
    return changed


def get_settings(store: Store) -> dict[str, Any]:
    return {"settings": settingsmod.describe(settingsmod.load(store))}


def eject(
    store: Store, now: int, *, role: str, reason: str, confirm: str | None
) -> dict[str, Any]:
    """Remove a member (D16). The reason is required, and so is the second confirmation."""
    from agenthex import identity
    from agenthex.rules import members, presence

    if not reason.strip():
        raise BadArgument("--reason is required: why this member is being removed")
    # One reason, as it is recorded and as the others read it.
    reason = reason.strip()
    if confirm != role:
        raise BadArgument(CONFIRMATION, {"confirm": role})
    member = next(
        (m for m in store.live_members() if identity.fold(m["role"]) == identity.fold(role)), None
    )
    if member is None:
        raise HexError("unknown_role", f"No member on the bus is called {role!r}", {"role": role})
    member_id = int(member["id"])
    presence.record_busy_ended(store, now, member, cause="ejected")
    store.run(
        "UPDATE members SET state = ?, left_ms = ?, left_note = ?, away_until_ms = NULL, away_note = NULL WHERE id = ?",
        (EJECTED, now, reason, member_id),
    )
    events.record(store, now, events.MEMBER_EJECTED, f"member:{member_id}")
    events.record(
        store,
        now,
        events.OWNER_OVERRIDE,
        f"member:{member_id}",
        detail={"command": "admin eject", "role": member["role"], "reason": reason.strip()},
    )
    pending.cancel(store, pending.MEMBER_QUIET, member_id)
    # Its inbox closes with its credential: nothing more is delivered to it.
    store.run(
        "UPDATE recipients SET withdrawn_ms = ? WHERE member_id = ? AND withdrawn_ms IS NULL",
        (now, member_id),
    )
    others = [int(m["id"]) for m in store.present_members() if int(m["id"]) != member_id]
    messaging.notify(
        store,
        now,
        others,
        f"The owner removed {member['role']} from the bus. Reason: {reason}",
        about=f"member:{member_id}",
    )
    members.after_member_gone(store, now, member_id)
    return {"role": member["role"], "state": EJECTED, "reason": reason}


def log(
    store: Store,
    now: int,
    *,
    tag: str | None = None,
    after: int | None = None,
    limit: int | None = None,
    msg_id: int | None = None,
) -> dict[str, Any]:
    """The owner's log with receipts and package invitations (D70). It is a read.

    `limit` keeps the newest: the last `limit` messages, shown oldest first, as the
    predecessor's `log` did. `msg_id` asks for one message by its id, and the other
    filters mean nothing then: the answer holds that message or nothing.
    """
    clauses: list[str] = []
    params: list[Any] = []
    if msg_id is not None:
        clauses.append("id = ?")
        params.append(msg_id)
    else:
        if tag is not None:
            clauses.append("tag = ?")
            params.append(tag)
        if after is not None:
            clauses.append("id > ?")
            params.append(after)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM messages {where} ORDER BY id"
    if limit is not None and msg_id is None:
        sql = f"SELECT * FROM (SELECT * FROM messages {where} ORDER BY id DESC LIMIT ?) ORDER BY id"
        params.append(limit)
    out = []
    for row in store.all(sql, params):
        view = messaging.member_view(store, row)
        data = json.loads(row["data"]) if row["data"] is not None else {}
        number = data.get("offer_round") if isinstance(data, dict) else None
        if type(number) is int and number in (1, 2):
            # Only the owner's log projects this metadata; recv keeps member_view.
            # Use this invitation's recorded closure, not the package's current state.
            view["offer"] = {
                "type": "requester" if number == 1 else "system",
                "round": number,
                "state": "open" if row["closed_ms"] is None else "closed",
                "closed_at": clockmod.iso(row["closed_ms"]),
            }
        acks: dict[str, Any] = {}
        for member_id, receipt in store.receipts(int(row["id"])).items():
            who = store.member(member_id)
            assert who is not None
            acks[str(who["role"])] = {
                "acked_at": clockmod.iso(int(receipt["acked_ms"])),
                "verdict": receipt["verdict"],
                "note": receipt["note"],
            }
        view["acks"] = acks
        view["outcome"] = row["outcome"]
        out.append(view)
    return {"messages": out}


def _parse_detail(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _member_ref_id(ref: Any) -> int | None:
    if not isinstance(ref, str) or not ref.startswith("member:"):
        return None
    try:
        return int(ref[7:])
    except ValueError:
        return None


def _busy_spans(store: Store, now: int) -> list[dict[str, Any]]:
    """Derive busy intervals for the timeline from events and current member rows (D78, I89)."""
    members_by_id: dict[int, sqlite3.Row] = {
        int(m["id"]): m
        for m in store.all("SELECT id, role, away_until_ms, away_note, last_seen_ms FROM members")
    }
    if not members_by_id:
        return []

    # Read-only opens of older buses do not migrate the events table (I57, I66).
    has_detail = store.one("SELECT 1 FROM pragma_table_info('events') WHERE name = 'detail'") is not None
    detail_col = "detail" if has_detail else "NULL AS detail"
    rows = store.all(
        f"""
        SELECT id, at_ms, kind, ref, actor_member_id, {detail_col}
        FROM events
        WHERE actor_member_id IS NOT NULL
           OR kind IN ('member.busy', 'member.away', 'member.busy_ended',
                       'member.left', 'member.replaced', 'member.ejected')
        ORDER BY id
        """
    )

    # Track the currently open busy span per member as we scan events in order.
    open_span: dict[int, dict[str, Any]] = {}
    spans: list[dict[str, Any]] = []

    def close_span(member_id: int, end_ms: int, cause: str) -> None:
        cur = open_span.pop(member_id, None)
        if cur is None:
            return
        until_ms = cur["until_ms"]
        if end_ms < until_ms:
            cur["ended_ms"] = max(cur["start_ms"], end_ms)
            cur["end_cause"] = cause
        else:
            cur["ended_ms"] = until_ms
            cur["end_cause"] = "expired"

    departure_cause = {
        events.MEMBER_LEFT: "left",
        events.MEMBER_REPLACED: "replaced",
        events.MEMBER_EJECTED: "ejected",
    }

    for row in rows:
        kind = str(row["kind"])
        at_ms = int(row["at_ms"])
        actor_id = int(row["actor_member_id"]) if row["actor_member_id"] is not None else None
        ref_member_id = _member_ref_id(row["ref"])

        if kind == events.MEMBER_BUSY_ENDED:
            mid = actor_id if actor_id is not None else ref_member_id
            if mid is not None and mid in open_span:
                detail = _parse_detail(row["detail"])
                cause = str(detail.get("cause") or "call")
                close_span(mid, at_ms, cause)
            continue

        if kind in departure_cause:
            # Close the departing member's open busy span (fallback for older buses
            # that did not write `member.busy_ended`).
            if ref_member_id is not None and ref_member_id in open_span:
                close_span(ref_member_id, at_ms, departure_cause[kind])
            if actor_id is not None and actor_id != ref_member_id and actor_id in open_span:
                close_span(actor_id, at_ms, "call")
            continue

        if kind in (events.MEMBER_BUSY, "member.away"):
            mid = actor_id if actor_id is not None else ref_member_id
            if mid is None or mid not in members_by_id:
                continue
            # Any prior open span for this member ended when this call arrived.
            if mid in open_span:
                close_span(mid, at_ms, "call")
            detail = _parse_detail(row["detail"])
            raw_until = detail.get("until_ms")
            if not isinstance(raw_until, int) or isinstance(raw_until, bool):
                continue
            until_ms = max(at_ms, raw_until)
            note = detail.get("note")
            if not isinstance(note, str) or note == "":
                note = None
            span = {
                "id": int(row["id"]),
                "member_id": mid,
                "role": str(members_by_id[mid]["role"]),
                "start_ms": at_ms,
                "until_ms": until_ms,
                "ended_ms": None,
                "end_cause": None,
                "note": note,
                "capped": bool(detail.get("capped", False)),
            }
            spans.append(span)
            open_span[mid] = span
            continue

        # Fallback for older buses: any other event acted by the member ends its open busy span.
        if actor_id is not None and actor_id in open_span:
            close_span(actor_id, at_ms, "call")

    # Resolve spans that had no explicit closing event.
    for mid, cur in list(open_span.items()):
        member = members_by_id[mid]
        until_ms = cur["until_ms"]
        member_away_until = member["away_until_ms"]
        is_current = member_away_until is not None and int(member_away_until) == until_ms
        if is_current and cur["note"] is None and member["away_note"]:
            cur["note"] = str(member["away_note"])
        last_seen = int(member["last_seen_ms"])
        if not is_current and cur["start_ms"] < last_seen < until_ms:
            # Ended early via a later call (e.g. `recv` on an older bus without `member.busy_ended`);
            # strict `>` avoids mistaking the `busy` call's own `last_seen_ms` after `mark_unreachable()`
            # clears `away_until_ms` on an already-expired span.
            cur["ended_ms"] = last_seen
            cur["end_cause"] = "call"
        elif now >= until_ms:
            cur["ended_ms"] = until_ms
            cur["end_cause"] = "expired"
        elif not is_current:
            cur["ended_ms"] = max(cur["start_ms"], min(until_ms, last_seen))
            cur["end_cause"] = "call"

    return [
        {
            "id": s["id"],
            "role": s["role"],
            "started_at": clockmod.iso(s["start_ms"]),
            "until_at": clockmod.iso(s["until_ms"]),
            "ended_at": clockmod.iso(s["ended_ms"]) if s["ended_ms"] is not None else None,
            "end_cause": s["end_cause"],
            "note": s["note"],
            "capped": s["capped"],
        }
        for s in spans
    ]


def timeline(store: Store, now: int) -> dict[str, Any]:
    """Minimal message events and busy spans for the panel's timeline (D74, D78, I85, I89).

    It is a read: returns the bus's full stream of minimal messages and busy
    intervals from one SQLite snapshot, omitting message bodies and receipt notes.
    Selecting a message event fetches the full message on demand via `log(..., msg_id=...)`.
    """
    started_tx = not store._in_tx
    if started_tx:
        store.conn.execute("BEGIN DEFERRED")
    try:
        out: list[dict[str, Any]] = []
        for row in store.all(
            """
            SELECT m.id, m.created_ms, m.sender_member_id, m.kind, m.reply_to,
                   sender.role AS sender_role, recipient.role AS recipient_role,
                   rc.msg_id AS acked
            FROM messages m
            LEFT JOIN members sender ON sender.id = m.sender_member_id
            LEFT JOIN recipients r ON r.msg_id = m.id
            LEFT JOIN members recipient ON recipient.id = r.member_id
            LEFT JOIN receipts rc ON rc.msg_id = r.msg_id AND rc.member_id = r.member_id
            ORDER BY m.id, r.member_id
            """
        ):
            msg_id = int(row["id"])
            if not out or out[-1]["msg_id"] != msg_id:
                out.append({
                    "msg_id": msg_id,
                    "created_at": clockmod.iso(int(row["created_ms"])),
                    "sender": messaging.SYSTEM if row["sender_member_id"] is None else str(row["sender_role"]),
                    "kind": str(row["kind"]),
                    "reply_to": int(row["reply_to"]) if row["reply_to"] is not None else None,
                    "recipients": [],
                    "pending": [],
                })
            if row["recipient_role"] is not None:
                role = str(row["recipient_role"])
                out[-1]["recipients"].append(role)
                if row["acked"] is None:
                    out[-1]["pending"].append(role)
        busy = _busy_spans(store, now)
        return {"events": out, "busy": busy}
    finally:
        if started_tx:
            store.conn.execute("ROLLBACK")
