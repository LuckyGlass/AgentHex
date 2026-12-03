"""Events: the facts of the bus, appended and never changed (plan section 6.1)."""

from __future__ import annotations

from typing import Any

from agenthex.store import Store

# The bus.
BUS_CREATED = "bus.created"
BUS_CLOSING = "bus.closing"
BUS_CLOSED = "bus.closed"
CONFIG_CHANGED = "config.changed"
KEY_ROTATED = "key.rotated"
# An override by the owner, with the reason given for it (D16).
OWNER_OVERRIDE = "owner.override"

# Members.
MEMBER_ADMITTED = "member.admitted"
MEMBER_LEFT = "member.left"
MEMBER_REPLACED = "member.replaced"
MEMBER_EJECTED = "member.ejected"
MEMBER_UNREACHABLE = "member.unreachable"
MEMBER_BACK = "member.back"
MEMBER_BUSY = "member.busy"
MEMBER_BUSY_ENDED = "member.busy_ended"

# Messages.
MESSAGE_SENT = "message.sent"
MESSAGE_ACKNOWLEDGED = "message.acknowledged"
MESSAGE_WITHDRAWN = "message.withdrawn"
ASK_HELD = "ask.held"
# A receiver was shown an ask that nobody holds: the fetch of a direct ask.
ASK_FETCHED = "ask.fetched"
ASK_HOLD_ENDED = "ask.hold_ended"
ASK_ANSWERED = "ask.answered"

# Proposals.
PROPOSAL_PASSED = "proposal.passed"
PROPOSAL_REFUSED = "proposal.refused"
PROPOSAL_WITHDRAWN = "proposal.withdrawn"

# Work packages and locks.
PACKAGE_MADE = "package.made"
PACKAGE_OPENED = "package.opened"
PACKAGE_TAKEN = "package.taken"
PACKAGE_DELIVERED = "package.delivered"
PACKAGE_ACCEPTED = "package.accepted"
PACKAGE_REWORK = "package.rework"
PACKAGE_DROPPED = "package.dropped"
PACKAGE_FAILED = "package.failed"
PACKAGE_RETURNED = "package.returned"
PACKAGE_DELIVERY_CHANGED = "package.delivery_changed"
LOCK_CLAIMED = "lock.claimed"
LOCK_RELEASED = "lock.released"

# The System.
WARNING_ISSUED = "warning.issued"
PROBE_SENT = "probe.sent"


def record(
    store: Store,
    now: int,
    kind: str,
    ref: str | int | None = None,
    actor_member_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> int:
    """Append a fact. `ref` names what it is about: `msg:12`, `member:3`, `bus`.

    A rule that changes something records it here, in the same transaction. What
    the fact needs beyond its name, such as the reason the owner gave for an
    override, is kept with it as `detail`.
    """
    import json

    cursor = store.run(
        "INSERT INTO events (at_ms, kind, ref, actor_member_id, detail) VALUES (?, ?, ?, ?, ?)",
        (
            now,
            kind,
            None if ref is None else str(ref),
            actor_member_id,
            None if detail is None else json.dumps(detail, ensure_ascii=False),
        ),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)
