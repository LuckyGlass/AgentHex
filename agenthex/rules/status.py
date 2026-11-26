"""What is on the bus, at a glance: the answer behind the panel (plan section 16.2).

A read. It changes nothing, settles nothing and infers nothing: everything here is
a row AgentHex or the System has written, shown as it stands.
"""

from __future__ import annotations

from typing import Any

from agenthex import clock as clockmod
from agenthex import messaging
from agenthex import settings as settingsmod
from agenthex.rules import presence
from agenthex.store import PRESENT, UNREACHABLE, Store

NEXT_DEADLINES = 8


def status(store: Store, now: int) -> dict[str, Any]:
    bus = store.bus()
    live = store.live_members()
    present = [m for m in live if m["state"] == PRESENT]
    unreachable = [m for m in live if m["state"] == UNREACHABLE]

    proposals = []
    for row in store.all(
        "SELECT * FROM messages WHERE kind IN (?, ?) AND closed_ms IS NULL ORDER BY id",
        messaging.PROPOSAL_KINDS,
    ):
        proposals.append(_awaiting_view(store, row))
    asks = [_awaiting_view(store, row) for row in _asks(store)]
    return {
        "bus": {
            "state": bus["state"],
            "workspace": bus["workspace"],
            "created_at": clockmod.iso(int(bus["created_ms"])),
            "members": len(live),
            "present": len(present),
            "unreachable": len(unreachable),
        },
        "members": [presence.member_view(store, now, row) for row in live],
        "proposals": proposals,
        "asks": asks,
        "packages": _packages(store, now),
        "locks": _locks(store)["locks"],
        "warnings": _count(store, "warning"),
        "next_deadlines": _next_deadlines(store),
    }


def _awaiting_view(store: Store, row: Any) -> dict[str, Any]:
    """Who still has something to do about an open proposal or ask."""
    msg_id = int(row["id"])
    receipts = store.receipts(msg_id)
    awaiting = []
    for recipient in store.recipients(msg_id):
        if int(recipient["member_id"]) not in receipts and recipient["withdrawn_ms"] is None:
            awaiting.append(str(recipient["role"]))
    holder = store.member(row["holder_member_id"]) if row["holder_member_id"] else None
    view: dict[str, Any] = {
        "msg_id": msg_id,
        "kind": row["kind"],
        "sender": messaging.role_of(store, row["sender_member_id"]),
        "recipients": [str(r["role"]) for r in store.recipients(msg_id)],
        "awaiting": awaiting,
        "due_at": clockmod.iso(row["due_ms"]),
        "hard_due_at": clockmod.iso(row["hard_due_ms"]),
        "body": str(row["body"])[:120],
    }
    if holder is not None:
        view["holder"] = holder["role"]
    return view


def _packages(store: Store, now: int) -> list[Any]:
    """The packages that have not ended, as the package rules show them."""
    from agenthex.rules import packages

    return packages.views(store, now)


def _locks(store: Store) -> dict[str, Any]:
    """The locks there are, each with the package that holds it."""
    from agenthex.rules import locks

    return locks.listing(store)


def _asks(store: Store) -> list[Any]:
    """Open asks: messages of a kind that owes a reply and are not closed."""
    owes = [k for k, v in settingsmod.kinds(settingsmod.load(store)).items() if v.get("reply")]
    if not owes:
        return []
    marks = ",".join("?" for _ in owes)
    return store.all(
        f"SELECT * FROM messages WHERE kind IN ({marks}) AND closed_ms IS NULL ORDER BY id", owes
    )


def _count(store: Store, kind: str) -> int:
    row = store.one("SELECT COUNT(*) AS n FROM messages WHERE kind = ?", (kind,))
    return int(row["n"]) if row else 0


def _next_deadlines(store: Store) -> list[dict[str, Any]]:
    out = []
    for row in store.all(
        "SELECT rule, ref, due_ms FROM pending WHERE settled_ms IS NULL ORDER BY due_ms LIMIT ?",
        (NEXT_DEADLINES,),
    ):
        out.append({"rule": row["rule"], "about": row["ref"], "due_at": clockmod.iso(int(row["due_ms"]))})
    return out
