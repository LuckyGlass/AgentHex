"""Presence: what the bus knows about whether a member is still there (plan section 8.4).

Joining promises that a member will not go longer than its declared interval
without checking its inbox. Every call keeps that promise; `busy` suspends it for a
declared time; a member that breaks it is probed, and marked unreachable when the
probe is not answered. Unreachable is reversible.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from agenthex import clock as clockmod
from agenthex import events, messaging, pending
from agenthex import settings as settingsmod
from agenthex import settling
from agenthex.errors import BadArgument, HexError
from agenthex.store import PRESENT, UNREACHABLE, Store


# ---- the promise


def arm_quiet(store: Store, now: int, member_id: int, *, from_ms: int | None = None) -> None:
    """Restart the promise: a probe goes out if the member is not seen for one interval.

    A member that is `busy` is given one more interval after the time it declared,
    and is then treated like any other.
    """
    row = store.member(member_id)
    if row is None or row["state"] != PRESENT:
        pending.cancel(store, pending.MEMBER_QUIET, member_id)
        return
    interval = int(row["poll_interval_ms"])
    busy_until = row["away_until_ms"]
    if busy_until is not None and int(busy_until) > now:
        base = int(busy_until)
    else:
        base = now if from_ms is None else from_ms
    pending.arm(store, pending.MEMBER_QUIET, member_id, base + interval)


def open_probes(store: Store, member_id: int) -> list[sqlite3.Row]:
    """Probes sent to a member that it has not acknowledged."""
    return store.all(
        """
        SELECT m.* FROM messages m
        JOIN recipients r ON r.msg_id = m.id AND r.member_id = ?
        WHERE m.kind = 'probe' AND m.closed_ms IS NULL
          AND NOT EXISTS (SELECT 1 FROM receipts a WHERE a.msg_id = m.id AND a.member_id = ?)
        """,
        (member_id, member_id),
    )


def record_busy_ended(
    store: Store, now: int, member: sqlite3.Row | None, *, cause: str
) -> None:
    """Record that an active `busy` mark ended before its declared `until` (D78, I89)."""
    if member is None:
        return
    until = member["away_until_ms"]
    if until is None or int(until) <= now:
        return
    member_id = int(member["id"])
    events.record(
        store,
        now,
        events.MEMBER_BUSY_ENDED,
        f"member:{member_id}",
        member_id,
        detail={"cause": cause},
    )


def touch(store: Store, now: int, member_id: int, *, busy_end_cause: str = "call") -> None:
    """The first step of a settling made for a member: its call is the proof of life.

    Refreshes its last-seen time, ends its `busy`, brings it back if it was
    unreachable, answers any probe it was sent, and restarts the promise.
    """
    row = store.member(member_id)
    if row is None:
        return
    record_busy_ended(store, now, row, cause=busy_end_cause)
    if row["state"] == UNREACHABLE:
        store.run("UPDATE members SET state = ? WHERE id = ?", (PRESENT, member_id))
        events.record(store, now, events.MEMBER_BACK, f"member:{member_id}", member_id)
        others = [int(m["id"]) for m in store.present_members() if int(m["id"]) != member_id]
        messaging.notify(
            store, now, others, f"{row['role']} is back.", about=f"member:{member_id}"
        )
    store.run(
        "UPDATE members SET last_seen_ms = ?, away_until_ms = NULL, away_note = NULL WHERE id = ?",
        (now, member_id),
    )
    for probe in open_probes(store, member_id):
        messaging.add_receipt(store, now, int(probe["id"]), member_id)
        pending.cancel(store, pending.PROBE_EXPIRE, int(probe["id"]))
    arm_quiet(store, now, member_id)


def release_holds(
    store: Store, now: int, member_id: int, *, cause: str = "holder_unreachable"
) -> None:
    """An ask this member held goes back to the others that may answer it.

    `cause` says why the hold ended before its time: `holder_unreachable`, or
    `holder_gone` when the member has left, been replaced or been ejected. A hold
    that runs out is ended by its own rule, with the cause `deadline`.
    """
    held = store.all(
        "SELECT id FROM messages WHERE holder_member_id = ? AND closed_ms IS NULL", (member_id,)
    )
    for row in held:
        msg_id = int(row["id"])
        store.run(
            "UPDATE messages SET holder_member_id = NULL, hold_until_ms = NULL WHERE id = ?",
            (msg_id,),
        )
        pending.cancel(store, pending.ASK_HOLD, msg_id)
        events.record(
            store, now, events.ASK_HOLD_ENDED, f"msg:{msg_id}", detail={"cause": cause, "holder_member_id": member_id}
        )


def mark_unreachable(store: Store, now: int, member: sqlite3.Row) -> None:
    member_id = int(member["id"])
    store.run(
        "UPDATE members SET state = ?, away_until_ms = NULL, away_note = NULL WHERE id = ?",
        (UNREACHABLE, member_id),
    )
    events.record(store, now, events.MEMBER_UNREACHABLE, f"member:{member_id}")
    release_holds(store, now, member_id)
    others = [int(m["id"]) for m in store.present_members()]
    messaging.notify(
        store,
        now,
        others,
        f"{member['role']} is unreachable: it has not been seen for longer than it declared,"
        " and did not answer a probe.",
        about=f"member:{member_id}",
    )


# ---- the deadline rules


@settling.rule(pending.MEMBER_QUIET)
def member_quiet(store: Store, now: int, ref: str) -> None:
    """The member has not been seen for its interval: ask whether it is still there."""
    member_id = int(ref)
    row = store.member(member_id)
    if row is None or row["state"] != PRESENT:
        return
    busy_until = row["away_until_ms"]
    if busy_until is not None and int(busy_until) > now:
        arm_quiet(store, now, member_id)
        return
    if open_probes(store, member_id):
        return
    factor = float(settingsmod.load(store)["probe_factor"])
    interval = int(row["poll_interval_ms"])
    msg_id = messaging.post(
        store,
        now,
        kind="probe",
        body=f"Are you still there? Acknowledge this message; no reply is wanted.",
        recipient_ids=[member_id],
        about=f"member:{member_id}",
    )
    events.record(store, now, events.PROBE_SENT, f"msg:{msg_id}")
    pending.arm(store, pending.PROBE_EXPIRE, msg_id, now + int(interval * factor))


@settling.rule(pending.PROBE_EXPIRE)
def probe_expired(store: Store, now: int, ref: str) -> None:
    """The probe was not answered in time. A member seen since then is not asked twice."""
    msg_id = int(ref)
    msg = store.message(msg_id)
    if msg is None or msg["closed_ms"] is not None:
        return
    for recipient in store.recipients(msg_id):
        member_id = int(recipient["member_id"])
        member = store.member(member_id)
        if member is None or member["state"] != PRESENT:
            continue
        answered = store.one(
            "SELECT 1 FROM receipts WHERE msg_id = ? AND member_id = ?", (msg_id, member_id)
        )
        if answered is not None:
            continue
        mark_unreachable(store, now, member)
    messaging.close(store, now, msg_id)


# ---- commands


def busy(
    store: Store, now: int, *, actor: sqlite3.Row, duration_ms: int, note: str | None
) -> dict[str, Any]:
    """Declare time spent working without attending to new messages (D46, D69)."""
    if duration_ms <= 0:
        raise BadArgument("the duration must be longer than nothing")
    cap = int(settingsmod.load(store)["busy_max"])
    until = now + min(duration_ms, cap)
    store.run(
        "UPDATE members SET away_until_ms = ?, away_note = ? WHERE id = ?",
        (until, note, int(actor["id"])),
    )
    detail: dict[str, Any] = {"until_ms": until, "capped": duration_ms > cap}
    if note is not None:
        detail["note"] = note
    events.record(
        store,
        now,
        events.MEMBER_BUSY,
        f"member:{int(actor['id'])}",
        int(actor["id"]),
        detail=detail,
    )
    arm_quiet(store, now, int(actor["id"]))
    return {
        "role": actor["role"],
        "busy_until": clockmod.iso(until),
        "busy_until_ms": until,
        "capped": duration_ms > cap,
        "note": note,
    }


def member_view(store: Store, now: int, row: sqlite3.Row) -> dict[str, Any]:
    import json

    profile = json.loads(row["profile"])
    view: dict[str, Any] = {
        # The row's id: a deadline names a member by it (`member.quiet` is about `<id>`).
        "id": int(row["id"]),
        "role": row["role"],
        "platform": row["platform"],
        "characteristics": profile.get("characteristics"),
        "responsibilities": profile.get("responsibilities"),
        "poll_interval_ms": int(row["poll_interval_ms"]),
        "state": row["state"],
        "last_seen": clockmod.iso(int(row["last_seen_ms"])),
        "quiet_for_ms": max(0, now - int(row["last_seen_ms"])),
    }
    if row["away_until_ms"] is not None:
        view["busy"] = {"until": clockmod.iso(int(row["away_until_ms"])), "note": row["away_note"]}
    return view


def roster(store: Store, now: int, *, actor: sqlite3.Row | None) -> dict[str, Any]:
    """Who is on the bus and how it stands."""
    return {"members": [member_view(store, now, row) for row in store.live_members()]}
