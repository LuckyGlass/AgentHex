"""Figures and advice: how the bus has been used, and what that says about its settings.

Plan section 16.3 and the decisions D32 and D33. The owner changes the thresholds
on evidence; this is where the evidence comes from.

- `figures` counts what happened. Every figure is a count of events, or of time
  between two events; nothing is kept apart, and nothing is guessed.
- `advice` reads the figures against the rules, and says what it finds, each time
  naming the setting, the numbers and the rule it applied. It is worked out when
  the owner looks and stored nowhere, and it changes nothing.
- `lock_spread` looks at the workspace, read-only, to tell how much of a folder a
  package locks.

An ask is "sent again" when a later ask from the same admission has the exact
same body and recorded recipient admissions. Each withdrawal counts once if
such a later ask was answered. The duration buckets end at 1, 5 and 15 minutes,
then include everything longer. The p90 is the sample at the 90th percentile
by nearest rank.
"""

from __future__ import annotations

import os
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from typing import Any

from agenthex import clock, events
from agenthex import settings as settingsmod
from agenthex.store import Store

_BOUNDS = (clock.MINUTE, 5 * clock.MINUTE, 15 * clock.MINUTE)
_WARNINGS = ("reply_overdue", "vote_overdue", "offer_overdue", "delivery_overdue")

# An ask can emit several answers. Its latest answer is the single timing and
# lateness sample, and its first fetch (`ask.fetched` or `ask.held`) is the single
# fetch-delay sample (I72, I88).
_ASKS = """
    WITH asks AS (
        SELECT m.id, m.kind, m.created_ms, m.due_ms, m.sender_member_id,
               MIN(e.id) FILTER (WHERE e.kind = 'message.sent') AS sent_id,
               MAX(e.id) FILTER (WHERE e.kind = 'ask.answered') AS answer_id,
               MIN(e.id) FILTER (WHERE e.kind IN ('ask.held', 'ask.fetched')) AS first_fetch_id,
               MIN(e.id) FILTER (WHERE e.kind = 'message.withdrawn') AS withdrawn_id
        FROM events e
        JOIN messages m ON m.id = CAST(substr(e.ref, 5) AS INTEGER) AND e.ref = 'msg:' || m.id
        WHERE e.kind IN ('message.sent', 'ask.answered', 'ask.held', 'ask.fetched', 'message.withdrawn')
          AND m.answer_mode IS NOT NULL
        GROUP BY m.id
    )
"""

# Group successful sends once by exact signature. Comparing event IDs also
# distinguishes a retry from an earlier send at the same clock tick.
_ASK_RETRIES = _ASKS + """
    , candidates AS (
        SELECT a.*, m.body, (
            SELECT group_concat(member_id) FROM (
                SELECT member_id FROM recipients WHERE msg_id = a.id ORDER BY member_id
            )
        ) AS audience
        FROM asks a JOIN messages m ON m.id = a.id
        WHERE a.withdrawn_id IS NOT NULL OR a.answer_id IS NOT NULL
    ), answered AS (
        SELECT sender_member_id, body, audience, MAX(sent_id) AS last_sent
        FROM candidates WHERE answer_id IS NOT NULL
        GROUP BY sender_member_id, body, audience
    )
    SELECT c.kind, COUNT(*) AS retries
    FROM candidates c JOIN answered a USING (sender_member_id, body, audience)
    WHERE c.withdrawn_id < a.last_sent
    GROUP BY c.kind
"""

_PROPOSALS = """
    WITH proposals AS (
        SELECT m.id, m.kind,
               CASE m.kind WHEN 'join-request' THEN json_extract(m.data, '$.role')
                           ELSE json_extract(m.data, '$.proposer') END AS subject,
               MIN(e.id) FILTER (WHERE e.kind = 'message.sent') AS sent_id,
               MIN(e.id) FILTER (WHERE e.kind = 'proposal.passed') AS passed_id,
               MIN(e.id) FILTER (WHERE e.kind = 'proposal.refused') AS refused_id,
               MIN(e.id) FILTER (WHERE e.kind = 'proposal.withdrawn') AS withdrawn_id
        FROM events e
        JOIN messages m ON m.id = CAST(substr(e.ref, 5) AS INTEGER) AND e.ref = 'msg:' || m.id
        WHERE m.kind IN ('join-request', 'end-proposal')
          AND e.kind IN ('message.sent', 'proposal.passed', 'proposal.refused', 'proposal.withdrawn')
        GROUP BY m.id
    )
"""

_PACKAGE_COUNTS = {
    "made": events.PACKAGE_MADE,
    "taken": events.PACKAGE_TAKEN,
    "delivered": events.PACKAGE_DELIVERED,
    "accepted": events.PACKAGE_ACCEPTED,
    "reworked": events.PACKAGE_REWORK,
    "dropped": events.PACKAGE_DROPPED,
    "failed": events.PACKAGE_FAILED,
}


def _spread(samples: list[int]) -> dict[str, Any]:
    if not samples:
        return {"count": 0, "median_ms": None, "p90_ms": None, "buckets": []}
    samples.sort()
    counts = [0] * (len(_BOUNDS) + 1)
    for sample in samples:
        counts[bisect_left(_BOUNDS, sample)] += 1
    return {
        "count": len(samples),
        "median_ms": median(samples),
        "p90_ms": samples[(9 * len(samples) - 1) // 10],
        "buckets": [[bound, count] for bound, count in zip((*_BOUNDS, None), counts)],
    }


def _event_detail(store: Store) -> str:
    # Read-only opens of older buses do not migrate the events table.
    has_detail = store.one("SELECT 1 FROM pragma_table_info('events') WHERE name = 'detail'")
    return "detail" if has_detail else "NULL"


@contextmanager
def _snapshot(store: Store) -> Iterator[None]:
    """Keep the counts and spreads on the same WAL snapshot."""
    if store.conn.in_transaction:
        yield
        return
    store.conn.execute("BEGIN")
    try:
        yield
    finally:
        store.conn.rollback()


def _ask_counts(store: Store, config: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    by_kind = {
        kind: {"answered": 0, "late": 0, "withdrawn": 0, "withdrawn_then_sent_again_and_answered": 0}
        for kind, definition in settingsmod.kinds(config).items() if definition["reply"]
    }
    sent = 0
    for row in store.all(_ASKS + """
        SELECT a.kind, COUNT(a.sent_id) AS sent, COUNT(a.answer_id) AS answered,
               COUNT(*) FILTER (WHERE answer.at_ms > a.due_ms) AS late,
               COUNT(a.withdrawn_id) AS withdrawn
        FROM asks a LEFT JOIN events answer ON answer.id = a.answer_id
        GROUP BY a.kind
    """):
        sent += row["sent"]
        by_kind[row["kind"]] = {
            "answered": row["answered"], "late": row["late"], "withdrawn": row["withdrawn"],
            "withdrawn_then_sent_again_and_answered": 0,
        }
    for row in store.all(_ASK_RETRIES):
        by_kind[row["kind"]]["withdrawn_then_sent_again_and_answered"] = row["retries"]
    return sent, by_kind


def _holds(store: Store, detail: str) -> dict[str, int]:
    row = store.one(f"""
        WITH history AS (
            SELECT kind, {detail} AS info,
                   LAG(actor_member_id) OVER (PARTITION BY ref ORDER BY id) AS previous_actor,
                   MIN(id) FILTER (WHERE kind = 'ask.answered') OVER (
                       PARTITION BY ref ORDER BY id ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING
                   ) AS next_answer
            FROM events WHERE kind IN ('ask.held', 'ask.hold_ended', 'ask.answered')
        ), holds AS (
            SELECT *, kind = 'ask.hold_ended' AND json_extract(info, '$.cause') = 'deadline' AS ran_out,
                   COALESCE(json_extract(info, '$.holder_member_id'), previous_actor) AS holder
            FROM history
        )
        SELECT COUNT(*) FILTER (WHERE holds.kind = 'ask.held') AS holds,
               COUNT(*) FILTER (WHERE ran_out) AS holds_ran_out,
               COUNT(*) FILTER (WHERE ran_out AND answer.actor_member_id = holder)
                   AS answered_by_holder_after_the_hold,
               COUNT(*) FILTER (WHERE ran_out AND answer.actor_member_id <> holder)
                   AS answered_by_another_after_the_hold
        FROM holds LEFT JOIN events answer ON answer.id = holds.next_answer
    """)
    assert row is not None
    return dict(row)


def _proposal_counts(store: Store) -> dict[str, Any]:
    row = store.one(_PROPOSALS + """
        , passed AS (
            SELECT kind, subject, MAX(sent_id) AS last_sent FROM proposals
            WHERE passed_id IS NOT NULL GROUP BY kind, subject
        )
        SELECT COUNT(p.sent_id) AS made, COUNT(p.passed_id) AS passed, COUNT(p.refused_id) AS refused,
               COUNT(p.withdrawn_id) AS withdrawn,
               COUNT(*) FILTER (WHERE p.withdrawn_id < s.last_sent) AS withdrawn_then_made_again_and_passed
        FROM proposals p LEFT JOIN passed s USING (kind, subject)
    """)
    assert row is not None
    return dict(row)


def _package_counts(store: Store, detail: str) -> tuple[dict[str, Any], int]:
    kinds = tuple(_PACKAGE_COUNTS.values())
    marks = ", ".join("?" for _ in kinds)
    by_event = {
        row["kind"]: row["count"] for row in store.all(
            f"SELECT kind, COUNT(*) AS count FROM events WHERE kind IN ({marks}) GROUP BY kind", kinds
        )
    }
    counts = {label: by_event.get(kind, 0) for label, kind in _PACKAGE_COUNTS.items()}
    returned = store.one(f"""
        WITH ownership AS (
            SELECT kind, {detail} AS info,
                   MAX(id) FILTER (WHERE kind = 'package.taken') OVER (
                       PARTITION BY ref ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                   ) AS old_take,
                   MIN(id) FILTER (WHERE kind = 'package.taken') OVER (
                       PARTITION BY ref ORDER BY id ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING
                   ) AS new_take
            FROM events WHERE kind IN ('package.taken', 'package.returned')
        ), returns AS (
            SELECT json_extract(o.info, '$.cause') = 'delivery_deadline' AS late,
                   n.actor_member_id <> COALESCE(json_extract(o.info, '$.assignee_member_id'),
                                                 p.actor_member_id) AS another
            FROM ownership o
            LEFT JOIN events p ON p.id = o.old_take
            LEFT JOIN events n ON n.id = o.new_take
            WHERE o.kind = 'package.returned'
        )
        SELECT COUNT(*) FILTER (WHERE late) AS returned_late,
               COUNT(*) FILTER (WHERE another) AS returned_then_taken_by_another,
               COUNT(*) FILTER (WHERE late AND another) AS late_then_taken_by_another
        FROM returns
    """)
    assert returned is not None
    counts["returned_late"] = returned["returned_late"]
    counts["returned_then_taken_by_another"] = returned["returned_then_taken_by_another"]
    retried = store.one("""
        WITH timeline AS (
            SELECT ref,
                   MIN(id) FILTER (WHERE kind = 'package.made') AS made_id,
                   MIN(id) FILTER (WHERE kind = 'package.failed') AS failed_id,
                   MIN(id) FILTER (WHERE kind = 'package.taken') AS taken_id
            FROM events WHERE kind IN ('package.made', 'package.taken', 'package.failed')
            GROUP BY ref
        ), packages_with_events AS (
            SELECT p.requester_member_id, p.title, t.made_id, t.failed_id, t.taken_id
            FROM timeline t
            JOIN packages p ON p.id = CAST(substr(t.ref, 9) AS INTEGER) AND t.ref = 'package:' || p.id
        ), taken AS (
            SELECT requester_member_id, title, MAX(made_id) AS last_made
            FROM packages_with_events WHERE taken_id IS NOT NULL GROUP BY requester_member_id, title
        )
        SELECT COUNT(*) AS count FROM packages_with_events p JOIN taken t USING (requester_member_id, title)
        WHERE p.failed_id < t.last_made
    """)
    assert retried is not None
    counts["failed_then_made_again_and_taken"] = retried["count"]
    return counts, returned["late_then_taken_by_another"]


def _presence(store: Store, detail: str) -> dict[str, int]:
    row = store.one(f"""
        SELECT COUNT(*) FILTER (WHERE kind = 'probe.sent') AS probes,
               COUNT(*) FILTER (WHERE kind = 'probe.sent' AND EXISTS (
                   SELECT 1 FROM receipts WHERE msg_id = CAST(substr(events.ref, 5) AS INTEGER)
               )) AS probes_answered,
               COUNT(*) FILTER (WHERE kind = 'member.unreachable') AS unreachable,
               COUNT(*) FILTER (WHERE kind = 'member.back') AS came_back,
               COUNT(*) FILTER (WHERE kind IN ('member.busy', 'member.away')) AS busy_declared,
               COUNT(*) FILTER (WHERE kind IN ('member.busy', 'member.away') AND json_extract({detail}, '$.capped') = 1)
                   AS busy_cut_to_cap
        FROM events WHERE kind IN ('probe.sent', 'member.unreachable', 'member.back', 'member.busy', 'member.away')
    """)
    assert row is not None
    return dict(row)


def _durations(store: Store, query: str) -> dict[str, Any]:
    return _spread([row["ms"] for row in store.all(query)])


def figures(store: Store, now: int) -> dict[str, Any]:
    """What happened on the bus, counted from its events.

    A read. The shape, every value a plain number or a list, so that a page can
    show it without knowing the rules:

        {"since": "2026-11-26T09:00:00.000Z", "until": "2026-11-26T11:00:00.000Z",
         "asks": {"sent": 12, "answered": 10, "withdrawn": 2, "late": 1,
                  "wait": <spread>, "fetch_delay": <spread>,
                  "holds": 4, "holds_ran_out": 3,
                  "answered_by_holder_after_the_hold": 2,
                  "answered_by_another_after_the_hold": 1,
                  "by_kind": {"question": {"answered": 10, "late": 1, "withdrawn": 2,
                                           "withdrawn_then_sent_again_and_answered": 1}}},
         "proposals": {"made": 6, "passed": 5, "refused": 1, "withdrawn": 1,
                       "withdrawn_then_made_again_and_passed": 1,
                       "time_to_pass": <spread>},
         "packages": {"made": 9, "taken": 9, "delivered": 6, "accepted": 5, "reworked": 1,
                      "dropped": 1, "failed": 1, "returned_late": 2,
                      "returned_then_taken_by_another": 2,
                      "failed_then_made_again_and_taken": 1,
                      "made_to_taken": <spread>, "taken_to_delivered": <spread>},
         "locks": {"packages": [{"wp_id": 7, "files": 12, "folder_share": 0.75}]},
         "presence": {"probes": 4, "probes_answered": 3, "unreachable": 2,
                      "came_back": 2, "busy_declared": 5, "busy_cut_to_cap": 1},
         "warnings": {"reply_overdue": 1, "vote_overdue": 0,
                      "offer_overdue": 2, "delivery_overdue": 2}}

    A `<spread>` is a distribution as the page can draw it and a reader can read it:

        {"count": 10, "median_ms": 84000, "p90_ms": 410000,
         "buckets": [[60000, 3], [300000, 4], [900000, 2], [null, 1]]}

    where a bucket is `[upper bound in ms, how many]`, the bounds rise, and `null`
    is the last one, for everything above the bound before it. A spread with
    nothing in it has count 0, no median and no buckets.
    """
    with _snapshot(store):
        return _figures(store, now)


def _figures(store: Store, now: int) -> dict[str, Any]:
    detail = _event_detail(store)
    sent, by_kind = _ask_counts(store, settingsmod.load(store))
    waits, fetches = [], []
    for row in store.all(_ASKS + """
        SELECT answer.at_ms - a.created_ms AS wait, first_fetch.at_ms - a.created_ms AS fetch
        FROM asks a LEFT JOIN events answer ON answer.id = a.answer_id
        LEFT JOIN events first_fetch ON first_fetch.id = a.first_fetch_id
        WHERE a.answer_id IS NOT NULL OR a.first_fetch_id IS NOT NULL
    """):
        if row["wait"] is not None:
            waits.append(row["wait"])
        if row["fetch"] is not None:
            fetches.append(row["fetch"])
    proposals = _proposal_counts(store)
    proposals["time_to_pass"] = _durations(store, _PROPOSALS + """
        SELECT finish.at_ms - start.at_ms AS ms
        FROM proposals p JOIN events finish ON finish.id = p.passed_id
        JOIN events start ON start.id = p.sent_id
    """)

    packages, _ = _package_counts(store, detail)
    packages["made_to_taken"] = _durations(store, """
        WITH firsts AS (
            SELECT MIN(id) FILTER (WHERE kind = 'package.made') AS made_id,
                   MIN(id) FILTER (WHERE kind = 'package.taken') AS taken_id
            FROM events WHERE kind IN ('package.made', 'package.taken') GROUP BY ref
        )
        SELECT taken.at_ms - made.at_ms AS ms FROM firsts f
        JOIN events taken ON taken.id = f.taken_id JOIN events made ON made.id = f.made_id
    """)
    packages["taken_to_delivered"] = _durations(store, """
        WITH history AS (
            SELECT kind, at_ms, MAX(id) FILTER (WHERE kind IN ('package.taken', 'package.rework')) OVER (
                PARTITION BY ref ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
            ) AS start_id
            FROM events WHERE kind IN ('package.taken', 'package.rework', 'package.delivered')
        )
        SELECT h.at_ms - start.at_ms AS ms FROM history h JOIN events start ON start.id = h.start_id
        WHERE h.kind = 'package.delivered'
    """)
    warnings = dict.fromkeys(_WARNINGS, 0)
    for row in store.all(f"""
        SELECT json_extract({detail}, '$.warning') AS warning, COUNT(*) AS count
        FROM events WHERE kind = ? GROUP BY warning
    """, (events.WARNING_ISSUED,)):
        if row["warning"] in warnings:
            warnings[row["warning"]] = row["count"]

    return {
        "since": clock.iso(store.bus()["created_ms"]),
        "until": clock.iso(now),
        "asks": {
            "sent": sent,
            **{key: sum(counts[key] for counts in by_kind.values()) for key in ("answered", "withdrawn", "late")},
            "wait": _spread(waits),
            "fetch_delay": _spread(fetches),
            **_holds(store, detail),
            "by_kind": by_kind,
        },
        "proposals": proposals,
        "packages": packages,
        "locks": {"packages": lock_spread(store)},
        "presence": _presence(store, detail),
        "warnings": warnings,
    }


def advice(store: Store, now: int) -> list[dict[str, Any]]:
    """What the figures say about the settings, for the owner alone (D32, D33).

    Read from the figures and the settings in force, never stored, never sent as a
    message. A rule speaks only when it has `advice.min_samples` cases to go on,
    and when the share it reads crosses its line; otherwise it says nothing. What
    it says names all of it:

        [{"setting": "ask_hold", "verdict": "too_short",
          "samples": 3, "share": 0.67, "line": 0.5,
          "figures": {"holds_ran_out": 3, "answered_by_holder_after_the_hold": 2},
          "rule": "The share of holds that ran out answered by the holder exceeds
                   advice.too_short_share.",
          "says": "ask_hold looks too short. 2 of 3 holds that ran out were answered
                   by the holder after the hold ended."}]

    `says` is one or two sentences, in English, that the owner can read with no
    other context. The rules, and the line each reads, are in the handoff.
    """
    with _snapshot(store):
        return _advice(store)


def _advice(store: Store) -> list[dict[str, Any]]:
    config = settingsmod.load(store)
    detail = _event_detail(store)
    result: list[dict[str, Any]] = []

    def consider(
        setting: str, verdict: str, threshold: str, counts: dict[str, Any],
        total: str, matching: str, population: str, outcome: str,
    ) -> None:
        samples, matches, line = counts[total], counts[matching], config[threshold]
        if samples < config["advice.min_samples"] or matches / samples <= line:
            return
        result.append({
            "setting": setting,
            "verdict": verdict,
            "samples": samples,
            "share": matches / samples,
            "line": line,
            "figures": {total: samples, matching: matches},
            "rule": f"The share of {population} that {outcome} exceeds {threshold}.",
            "says": f"{setting} looks {verdict.replace('_', ' ')}. {matches} of {samples} {population} {outcome}.",
        })

    short = "advice.too_short_share"
    holds = _holds(store, detail)
    consider(
        "ask_hold", "too_short", short, holds,
        "holds_ran_out", "answered_by_holder_after_the_hold", "holds that ran out",
        "were answered by the holder after the hold ended",
    )
    consider(
        "ask_hold", "too_long", "advice.too_long_share", holds,
        "holds_ran_out", "answered_by_another_after_the_hold", "holds that ran out",
        "were answered by another member after the hold ended",
    )
    if len(result) == 2:
        shorter, longer = result
        result = [] if shorter["share"] == longer["share"] else [max(result, key=lambda item: item["share"])]

    consider(
        "vote_hard_due", "too_short", short, _proposal_counts(store),
        "withdrawn", "withdrawn_then_made_again_and_passed", "withdrawn proposals",
        "were made again and passed",
    )
    _, by_kind = _ask_counts(store, config)
    for kind, definition in sorted(settingsmod.kinds(config).items()):
        if definition["reply"]:
            consider(
                f"due.{kind}", "out_of_step", "advice.late_share", by_kind[kind],
                "answered", "late", f"answered {kind} asks", "were answered after their due time",
            )
            consider(
                f"hard_due.{kind}", "too_short", short, by_kind[kind],
                "withdrawn", "withdrawn_then_sent_again_and_answered", f"withdrawn {kind} asks",
                "were sent again and answered",
            )
    packages, late_retakes = _package_counts(store, detail)
    for setting in ("offer_due", "offer_hard_due"):
        consider(
            setting, "too_short", short, packages,
            "failed", "failed_then_made_again_and_taken", "failed packages", "were made again and taken",
        )
    consider(
        "delivery_hard_due", "too_short", short,
        {"returned_late": packages["returned_late"], "late_then_taken_by_another": late_retakes},
        "returned_late", "late_then_taken_by_another", "packages returned at their delivery deadline",
        "were taken next by another member",
    )

    presence = _presence(store, detail)
    consider(
        "probe_factor", "too_eager", "advice.came_back_share", presence,
        "unreachable", "came_back", "times a member was marked unreachable", "ended with the member returning",
    )
    consider(
        "busy_max", "too_small", short, presence,
        "busy_declared", "busy_cut_to_cap", "busy declarations", "were cut to the cap",
    )

    line = config["advice.folder_share"]
    locked = lock_spread(store)
    covers_folder = sum(row["folder_share"] is not None and row["folder_share"] >= line for row in locked)
    consider(
        "locks", "directories", "advice.folder_share",
        {"packages_with_locks": len(locked), "packages_covering_folder": covers_folder},
        "packages_with_locks", "packages_covering_folder", "packages with locks",
        f"lock at least {line:.0%} of the files in their most-locked folder",
    )
    if result and result[-1]["setting"] == "locks":
        result[-1]["says"] = (
            f"Review whether directory locks would help. {covers_folder} of {len(locked)} packages with locks "
            f"lock at least {line:.0%} of the files in their most-locked folder."
        )
    return result


def lock_spread(store: Store) -> list[dict[str, Any]]:
    """For each package that holds locks: how many files, and what share of their folder.

    A read of the workspace, and nothing more. The share is the files the package
    locks among the files directly in the folder of the most-locked folder's paths;
    when a path's folder cannot be read, it is counted and leaves no share.
    """
    rows = store.all("""
        SELECT package_id, display_path FROM package_paths
        WHERE locked_ms IS NOT NULL
           OR EXISTS (
               SELECT 1 FROM events e
               WHERE e.kind = 'lock.claimed' AND e.ref = 'package:' || package_paths.package_id
           )
        ORDER BY package_id, path_key
    """)
    if not rows:
        return []
    paths: dict[int, dict[Path, set[str]]] = defaultdict(lambda: defaultdict(set))
    for row in rows:
        path = Path(row["display_path"])
        paths[row["package_id"]][path.parent].add(os.path.normcase(path.name))

    root = Path(store.bus()["workspace"])
    listings: dict[Path, set[str]] = {}
    result = []
    for wp_id, folders in paths.items():
        folder = min(folders, key=lambda path: (-len(folders[path]), path.as_posix()))
        if folder not in listings:
            listings[folder] = _folder_files(root, folder)
        names = listings[folder]
        result.append({
            "wp_id": wp_id,
            "files": sum(map(len, folders.values())),
            "folder_share": len(folders[folder] & names) / len(names) if names else None,
        })
    return result


def _folder_files(root: Path, folder: Path) -> set[str]:
    try:
        workspace = root.resolve()
        resolved = (workspace / folder).resolve()
        if not resolved.is_relative_to(workspace):
            return set()
        with os.scandir(resolved) as entries:
            return {os.path.normcase(entry.name) for entry in entries if entry.is_file(follow_symlinks=False)}
    except (OSError, RuntimeError):
        return set()
