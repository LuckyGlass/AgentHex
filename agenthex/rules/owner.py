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
    from agenthex.rules import members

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


def timeline(store: Store, now: int) -> dict[str, Any]:
    """Minimal message events for the panel's timeline (D74, I85). It is a read.

    Returns the bus's full stream of messages with only the fields needed to plot
    the timeline, omitting message bodies and receipt notes. Selecting an event
    fetches the full message on demand via `log(..., msg_id=...)`.
    """
    del now
    roles = {int(row["id"]): str(row["role"]) for row in store.all("SELECT id, role FROM members")}
    recipients_by_msg: dict[int, list[str]] = {}
    pending_by_msg: dict[int, list[str]] = {}
    for row in store.all(
        """
        SELECT r.msg_id, r.member_id, CASE WHEN rc.msg_id IS NOT NULL THEN 1 ELSE 0 END AS acked
        FROM recipients r
        LEFT JOIN receipts rc ON rc.msg_id = r.msg_id AND rc.member_id = r.member_id
        ORDER BY r.msg_id, r.member_id
        """
    ):
        msg_id = int(row["msg_id"])
        role = roles[int(row["member_id"])]
        recipients_by_msg.setdefault(msg_id, []).append(role)
        if not row["acked"]:
            pending_by_msg.setdefault(msg_id, []).append(role)

    out: list[dict[str, Any]] = []
    for row in store.all(
        "SELECT id, created_ms, sender_member_id, kind, reply_to FROM messages ORDER BY id"
    ):
        msg_id = int(row["id"])
        sender_id = row["sender_member_id"]
        sender = messaging.SYSTEM if sender_id is None else roles[int(sender_id)]
        reply_to = int(row["reply_to"]) if row["reply_to"] is not None else None
        out.append(
            {
                "msg_id": msg_id,
                "created_at": clockmod.iso(int(row["created_ms"])),
                "sender": sender,
                "kind": str(row["kind"]),
                "reply_to": reply_to,
                "recipients": recipients_by_msg.get(msg_id, []),
                "pending": pending_by_msg.get(msg_id, []),
            }
        )
    return {"events": out}
