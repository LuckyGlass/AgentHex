"""Work packages: records of what has to be handed over, by whom, and how far it has got.

Plan section 11, and in the decision log D23, D37 to D45, D52 and the led decisions
I05 to I09, I12, I13. A package is a record on the bus and not a message; any member
may make one and name the members it wants to do it, but only the member's own
`take` makes it the assignee; a package is offered in two rounds; AgentHex records
its state and enforces no workflow.

**This file is an interface.** The signatures, what each takes and what each returns,
are settled, and the command line (`agenthex/cli.py`), the settling
(`agenthex/settling.py`), the membership rules (`agenthex/rules/members.py`) and the
status (`agenthex/rules/status.py`) already call these functions by these names.
The bodies are to be written in stage S2: each raises, except the four that the rest
of the program calls on its way past, which do nothing until then.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from agenthex import pending
from agenthex import settling
from agenthex.store import ACCEPTED, DELIVERED, DROPPED, FAILED, OFFERED, OPEN_PKG, TAKEN, Store

# ---- what a package looks like when shown


def view(store: Store, row: sqlite3.Row) -> dict[str, Any]:
    """A package as a member or the owner is shown it.

        {"wp_id": 7, "title": "...", "spec": "...", "state": "taken",
         "requester": "planner", "named": ["coder"], "assignee": "coder",
         "round": 1,
         "note": {"text": "...", "by": "coder", "at": "2026-11-26T09:00:00.000Z"} or None,
         "delivery_time": "2026-11-26T10:00:00.000Z" or None,
         "paths": [{"path": "src/a.py", "locked": True}],
         "history": [{"at": "...", "event": "package.taken", "who": "coder"}]}

    `history` is read from the events of the bus: the events whose `ref` is
    `package:<id>`, oldest first. `paths` is `package_paths`, locked or not.
    """
    raise NotImplementedError


def views(store: Store, now: int) -> list[dict[str, Any]]:
    """Every package that has not ended, for the owner's status. Ordered by id."""
    return []


# ---- making one, and taking it


def create(
    store: Store,
    now: int,
    *,
    actor: sqlite3.Row,
    title: str,
    spec: str,
    named: list[str],
    paths: list[str],
    take: bool,
    delivery: str | None = None,
) -> dict[str, Any]:
    """Make a package (plan sections 11.1 and 11.3).

    `named` are the roles the requester wants to do the work; each must be a member
    that is present. `paths` are exact paths, canonicalised against the workspace
    (which is `store.bus()["workspace"]`); a path that cannot be locked is refused
    here, so that the package never holds one that could not be claimed. The title
    and the spec must not be blank.

    With names the package is `offered`, and round one starts: a short `report` is
    posted in the requester's name to the named members, saying what was made and
    naming the package (D38), with `about = "package:<id>"`. With no name it is
    `open`, and round two starts at once: the System posts an `offer` of it to every
    present member that is not `away`. Each round arms its deadlines (section 6.3).

    With `take`, the maker takes the package in the same call, as `take` would.

    Returns `{"package": view, "announced_to": [roles]}`.
    """
    raise NotImplementedError


def take(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, delivery: str | None = None
) -> dict[str, Any]:
    """Take a package (plan sections 11.2 to 11.4).

    In `offered` only a named member may; in `open` any present member may, the
    requester included. Taking claims all the package's paths at once: if any is
    held by another package, the take fails with `lock_conflict`, the member is not
    made assignee and nothing changes (I08). `delivery` is the member's own estimate,
    a duration from now or an ISO instant; optional.

    The requester is told, by a `report` in the taker's name. Returns
    `{"package": view}`, whole: the member gets the spec and the note in this call.
    """
    raise NotImplementedError


# ---- while it is in hand


def note(store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, text: str) -> dict[str, Any]:
    """Write the progress note (plan section 11.9). Only the assignee may.

    Returns `{"package": view, "previous": <the note as it was, or None>}`.
    """
    raise NotImplementedError


def deliver(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str | None = None
) -> dict[str, Any]:
    """Hand the package over: `taken` becomes `delivered`. Only the assignee may.

    Its delivery deadlines are ended. The requester is told, by a `report` in the
    assignee's name. Returns `{"package": view}`.
    """
    raise NotImplementedError


def give_back(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str
) -> dict[str, Any]:
    """Give the package back: `taken` or `delivered` becomes `open` (plan section 11.8).

    Only the assignee may, and the note saying why is required; it becomes the
    package's note. The locks are released, the delivery deadlines are ended, round
    two starts, and the requester and every present member are told (section 11.4).
    Returns `{"package": view}`.
    """
    raise NotImplementedError


def extend(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, delivery: str
) -> dict[str, Any]:
    """Set a later delivery time. Only the assignee may (plan section 11.7)."""
    raise NotImplementedError


# ---- the requester's side


def accept(store: Store, now: int, *, actor: sqlite3.Row, wp_id: int) -> dict[str, Any]:
    """Accept what was delivered: `delivered` becomes `accepted` (plan section 11.2).

    Only the requester may. The locks are released, the package is ended, and the
    assignee is told. Returns `{"package": view}`.
    """
    raise NotImplementedError


def rework(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str
) -> dict[str, Any]:
    """Send it back to be done again: `delivered` becomes `taken` (I07).

    Only the requester may, and the note saying what is wanted is required. The
    locks stay (I10). The assignee is told. Returns `{"package": view}`.
    """
    raise NotImplementedError


def drop(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, reason: str
) -> dict[str, Any]:
    """Give the package up: any state but an ended one becomes `dropped` (plan section 11.8).

    Only the requester may, and the reason is required. The locks are released, the
    deadlines are ended, and the assignee, if there is one, is told with the reason.
    Returns `{"package": view}`.
    """
    raise NotImplementedError


# ---- looking


def show(store: Store, now: int, *, wp_id: int) -> dict[str, Any]:
    """One package, for anyone. Returns `{"package": view}`."""
    raise NotImplementedError


def listing(store: Store, now: int, *, state: str | None = None) -> dict[str, Any]:
    """The packages, by state when one is given, that have not ended otherwise.

    Returns `{"packages": [views]}`.
    """
    raise NotImplementedError


# ---- what the rest of the program calls


def check_rounds(store: Store, now: int) -> None:
    """End any round in which every member offered has answered without taking (D43).

    Called by the settling after the deadlines. A round ends when every member
    offered has acknowledged the announcement and none has taken the package; the
    deadlines end it too. What follows the end of a round is the same whoever ended
    it (see `offer_hard_due`).
    """
    return None


def member_gone(store: Store, now: int, member_id: int, *, note: str | None = None) -> None:
    """A member has left or been ejected: its packages go back to the bus.

    Every package it held, `taken` or `delivered`, returns to `open` with its locks
    released, its delivery deadlines ended, and round two starting again (section
    12). `note` is the handoff it left when it left, which becomes the final note of
    each; when it was ejected there is none and the note stands as it was. The
    requester and every present member are told (section 11.4). A package it was
    named for is not touched.
    """
    return None


def pass_to(store: Store, now: int, predecessor_id: int, successor_id: int) -> None:
    """A member is being replaced: what it holds passes to its successor (D11, I12).

    The packages it held keep their state, locks, notes and delivery times, and the
    assignee becomes the successor. A package in round one that named the
    predecessor names the successor instead, and the successor is offered it.
    """
    return None


# ---- the deadline rules


def _return_to_open(store: Store, now: int, package_id: int, why: str) -> None:
    """Put a `taken` package back into `open`: locks released, delivery deadlines
    ended, round two started again, event `package.returned`, the assignee told that
    the package is no longer its own, the requester and every present member told
    that it is open (sections 11.4 and 11.7). `why` says what brought it back."""
    raise NotImplementedError


@settling.rule(pending.OFFER_DUE)
def offer_due(store: Store, now: int, ref: str) -> None:
    """A member offered a package has not taken it by `offer_due`: warn it once.

    `ref` is `<package>:<round>:<member>`. Nothing is sent when the round has ended,
    the package is no longer in the round, or the member has taken it.
    """
    raise NotImplementedError


@settling.rule(pending.OFFER_HARD_DUE)
def offer_hard_due(store: Store, now: int, ref: str) -> None:
    """A round ended with nobody taking the package. `ref` is `<package>:<round>`.

    After round one the package becomes `open`: round two starts, and the System
    posts an `offer` to every present member that is not `away`. After round two the
    package `failed`: it is ended, and the requester alone is told (D41). When there
    is nobody to offer it to, the package fails at once (I05).
    """
    raise NotImplementedError


@settling.rule(pending.DELIVERY_DUE)
def delivery_due(store: Store, now: int, ref: str) -> None:
    """The delivery time has passed and the package was not delivered: warn the
    assignee once (D52)."""
    raise NotImplementedError


@settling.rule(pending.DELIVERY_HARD_DUE)
def delivery_hard_due(store: Store, now: int, ref: str) -> None:
    """`delivery_hard_due` after the delivery time, and still not delivered or
    extended: the package returns to `open` (D52)."""
    raise NotImplementedError
