"""Deadlines: the `pending` table of plan section 6.3.

A deadline is set when the event that starts the wait happens. It is an absolute
moment. When it has passed, the settling takes it, oldest first, and runs the rule
of its name. When the thing it is about is settled first, the deadline is cancelled:
its row is marked settled and its rule never runs.
"""

from __future__ import annotations

import sqlite3

from agenthex.store import Store

# The rules, and what `ref` names for each.
MEMBER_QUIET = "member.quiet"  # "<member>"
PROBE_EXPIRE = "probe.expire"  # "<probe msg>"
VOTE_DUE = "vote.due"  # "<proposal msg>:<member>"
VOTE_HARD_DUE = "vote.hard_due"  # "<proposal msg>"
ASK_DUE = "ask.due"  # "<msg>"
ASK_HOLD = "ask.hold"  # "<msg>"
ASK_HARD_DUE = "ask.hard_due"  # "<msg>"
OFFER_DUE = "offer.due"  # "<package>:<round>:<member>"
OFFER_HARD_DUE = "offer.hard_due"  # "<package>:<round>"
DELIVERY_DUE = "delivery.due"  # "<package>"
DELIVERY_HARD_DUE = "delivery.hard_due"  # "<package>"


def arm(store: Store, rule: str, ref: str | int, due_ms: int) -> None:
    """Set a deadline, replacing any open one for the same rule and the same thing."""
    store.run(
        """
        INSERT INTO pending (rule, ref, due_ms, settled_ms)
        VALUES (?, ?, ?, NULL)
        ON CONFLICT (rule, ref) WHERE settled_ms IS NULL
        DO UPDATE SET due_ms = excluded.due_ms
        """,
        (rule, str(ref), due_ms),
    )


def cancel(store: Store, rule: str, ref: str | int | None = None) -> int:
    """End the wait: the open deadlines of this rule, for this thing or for anything."""
    now = store.now
    if ref is None:
        cursor = store.run(
            "UPDATE pending SET settled_ms = ? WHERE rule = ? AND settled_ms IS NULL", (now, rule)
        )
    else:
        cursor = store.run(
            """
            UPDATE pending SET settled_ms = ?
            WHERE rule = ? AND ref = ? AND settled_ms IS NULL
            """,
            (now, rule, str(ref)),
        )
    return cursor.rowcount


def has_due(store: Store, now: int) -> bool:
    """Whether anything is due. A read, for the timer to make before it takes a lock."""
    row = store.one("SELECT 1 FROM pending WHERE due_ms <= ? AND settled_ms IS NULL LIMIT 1", (now,))
    return row is not None


def take_due(store: Store, now: int) -> list[sqlite3.Row]:
    return store.all(
        """
        SELECT * FROM pending
        WHERE due_ms <= ? AND settled_ms IS NULL
        ORDER BY due_ms, id
        """,
        (now,),
    )


def mark_settled(store: Store, pending_id: int) -> None:
    store.run("UPDATE pending SET settled_ms = ? WHERE id = ?", (store.now, pending_id))
