"""The settling: the one step by which a bus advances (plan section 6.2).

A command and the timer both come here. There is no other way in, and a rule never
starts a settling of its own: whatever a rule makes due at once is handled inside
the transaction it is running in.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from agenthex import pending
from agenthex.store import Store


class DeadlineRule(Protocol):
    def __call__(self, store: Store, now: int, ref: str) -> None: ...


# The rule of each deadline, by the name it is armed under (plan section 6.3).
RULES: dict[str, DeadlineRule] = {}

# A rule that arms a deadline which is already due would keep the settling going for
# ever. Far more than this has never been reached by anything that was not a loop.
MAX_ROUNDS = 10_000


def rule(name: str) -> Callable[[DeadlineRule], DeadlineRule]:
    """Name a rule as the one to run when a deadline of that name has passed."""

    def decorate(fn: DeadlineRule) -> DeadlineRule:
        RULES[name] = fn
        return fn

    return decorate


def load_rules() -> None:
    """Import every module of rules, so that each has registered its deadlines."""
    from agenthex.rules import members, messages, packages, presence  # noqa: F401


def settle(
    store: Store, now: int, *, actor_id: int | None = None, busy_end_cause: str = "call"
) -> int:
    """Settle what is due, oldest first. Returns how many deadlines were run.

    Must be called inside the transaction of the call that triggered it.
    """
    if actor_id is not None:
        from agenthex.rules.presence import touch

        touch(store, now, actor_id, busy_end_cause=busy_end_cause)
    ran = 0
    while True:
        due = pending.take_due(store, now)
        if not due:
            break
        ran += len(due)
        if ran > MAX_ROUNDS:
            raise RuntimeError("a settling did not come to an end")
        for row in due:
            pending.mark_settled(store, int(row["id"]))
            RULES[str(row["rule"])](store, now, str(row["ref"]))
    from agenthex.rules import packages

    # A round of offering also ends when everybody offered has answered, which is
    # not a deadline and has no row: it is looked for after the deadlines.
    packages.check_rounds(store, now)
    return ran


def settle_due(store: Store, now: int) -> int:
    """The timer's step: read whether anything is due, and take a lock only then."""
    if not pending.has_due(store, now):
        return 0
    with store.transaction():
        return settle(store, now)
