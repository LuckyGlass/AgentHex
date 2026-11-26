"""Messages at the level below the rules: what every rule uses to put one on the bus.

A rule of a command never inserts a message itself. It comes through `post`, so that
a message always has its recipients fixed when it is sent and always leaves an event,
whichever rule sent it: a member's, or the System's.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from agenthex import clock as clockmod
from agenthex import events, pending
from agenthex.errors import HexError
from agenthex.store import Store

# Kinds that only the System may use. `offer` is the System's round of a package
# (plan section 11.4); the requester's round is a `report` in the requester's name.
SYSTEM_KINDS = ("join-request", "end-proposal", "probe", "warning", "notice", "offer")
PROPOSAL_KINDS = ("join-request", "end-proposal")

ONE_ANSWER = "one"
EACH_ANSWER = "each"
ACCEPT = "accept"
REJECT = "reject"

SYSTEM = "System"


def role_of(store: Store, member_id: int | None) -> str:
    if member_id is None:
        return SYSTEM
    row = store.member(member_id)
    assert row is not None
    return str(row["role"])


def post(
    store: Store,
    now: int,
    *,
    kind: str,
    body: str,
    recipient_ids: list[int],
    sender_member_id: int | None = None,
    reply_to: int | None = None,
    tag: str | None = None,
    to_spec: str | None = None,
    data: dict[str, Any] | None = None,
    about: str | None = None,
    answer_mode: str | None = None,
    due_ms: int | None = None,
    hard_due_ms: int | None = None,
) -> int:
    """Put a message on the bus. Its recipients are fixed here, for good.

    `data` is AgentHex's own: what it needs to settle the message, and what a member
    is never shown (D26).
    """
    if sender_member_id is None:
        if kind not in SYSTEM_KINDS:
            raise HexError("not_system_kind", f"Only the System sends a {kind}")
    recipient_ids = list(dict.fromkeys(recipient_ids))
    if to_spec is None:
        to_spec = ",".join(role_of(store, m) for m in recipient_ids)
    cursor = store.run(
        """
        INSERT INTO messages (
            created_ms, sender_member_id, kind, body, reply_to, tag, to_spec, data,
            about, answer_mode, due_ms, hard_due_ms
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now,
            sender_member_id,
            kind,
            body,
            reply_to,
            tag,
            to_spec,
            None if data is None else json.dumps(data, ensure_ascii=False),
            about,
            answer_mode,
            due_ms,
            hard_due_ms,
        ),
    )
    assert cursor.lastrowid is not None
    msg_id = int(cursor.lastrowid)
    store.conn.executemany(
        "INSERT INTO recipients (msg_id, member_id) VALUES (?, ?)",
        [(msg_id, member_id) for member_id in recipient_ids],
    )
    events.record(store, now, events.MESSAGE_SENT, f"msg:{msg_id}", sender_member_id)
    return msg_id


def notify(
    store: Store,
    now: int,
    recipient_ids: list[int],
    body: str,
    *,
    about: str | None = None,
    data: dict[str, Any] | None = None,
) -> int | None:
    """A system message of kind `notice`, from the System. Nothing, when there is nobody."""
    recipient_ids = list(dict.fromkeys(recipient_ids))
    if not recipient_ids:
        return None
    return post(
        store, now, kind="notice", body=body, recipient_ids=recipient_ids, about=about, data=data
    )


def warn(
    store: Store,
    now: int,
    member_id: int,
    body: str,
    *,
    about: str | None = None,
    warning: str | None = None,
) -> int:
    """A warning: issued once by the rule that armed it (D50).

    `warning` names which of the four it is (`reply_overdue`, `vote_overdue`,
    `offer_overdue`, `delivery_overdue`), so that the figures can count each apart.
    """
    msg_id = post(
        store,
        now,
        kind="warning",
        body=body,
        recipient_ids=[member_id],
        about=about,
    )
    events.record(
        store,
        now,
        events.WARNING_ISSUED,
        f"msg:{msg_id}",
        detail=None if warning is None else {"warning": warning},
    )
    return msg_id


def add_receipt(
    store: Store,
    now: int,
    msg_id: int,
    member_id: int,
    *,
    verdict: str | None = None,
    note: str | None = None,
) -> bool:
    """Record that a member received a message. False when it already had.

    One receipt per member and message: an acknowledgement is idempotent, and a vote
    is its receipt.
    """
    already = store.one(
        "SELECT 1 FROM receipts WHERE msg_id = ? AND member_id = ?", (msg_id, member_id)
    )
    if already is not None:
        return False
    store.run(
        "INSERT INTO receipts (msg_id, member_id, acked_ms, verdict, note) VALUES (?, ?, ?, ?, ?)",
        (msg_id, member_id, now, verdict, note),
    )
    events.record(store, now, events.MESSAGE_ACKNOWLEDGED, f"msg:{msg_id}", member_id)
    return True


def close(store: Store, now: int, msg_id: int, outcome: str | None = None) -> None:
    """Take a message out of every inbox: it has nothing left for anybody to do."""
    store.run(
        "UPDATE messages SET closed_ms = ?, outcome = COALESCE(?, outcome) WHERE id = ?",
        (now, outcome, msg_id),
    )


def member_view(store: Store, row: sqlite3.Row) -> dict[str, Any]:
    """A message as a member is shown it: only what it needs in order to act (D26)."""
    recipients = [str(r["role"]) for r in store.recipients(int(row["id"]))]
    view: dict[str, Any] = {
        "msg_id": int(row["id"]),
        "created_at": clockmod.iso(int(row["created_ms"])),
        "sender": role_of(store, row["sender_member_id"]),
        "kind": str(row["kind"]),
        "body": str(row["body"]),
        "recipients": recipients,
    }
    for column in ("reply_to", "tag", "about", "answer_mode"):
        if row[column] is not None:
            view["answer" if column == "answer_mode" else column] = row[column]
    return view
