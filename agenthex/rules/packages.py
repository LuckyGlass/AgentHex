"""Work packages: records of what has to be handed over, by whom, and how far it has got.

Plan section 11, and in the decision log D23, D37 to D45, D52 and the led decisions
I05 to I09, I12, I13. A package is a record on the bus and not a message; any member
may make one and name the members it wants to do it, but only the member's own
`take` makes it the assignee; a package is offered in two rounds; AgentHex records
its state and enforces no workflow.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from agenthex import clock, events, identity, messaging, pending, settings, settling
from agenthex.errors import BadArgument, HexError
from agenthex.rules import locks
from agenthex.store import (
    ACCEPTED, CLOSED, DELIVERED, DROPPED, FAILED, OFFERED, OPEN, OPEN_PKG,
    PACKAGE_ENDED, PACKAGE_LIVE, PRESENT, TAKEN, Store,
)

_IN_HAND = (TAKEN, DELIVERED)


def _get(store: Store, wp_id: int) -> sqlite3.Row:
    row = store.one("SELECT * FROM packages WHERE id = ?", (wp_id,))
    if row is None:
        raise BadArgument(f"There is no package {wp_id}.", {"wp_id": wp_id}, code="unknown_package")
    return row


def _require_state(row: sqlite3.Row, *allowed: str) -> None:
    if row["state"] not in allowed:
        raise HexError(
            "package_state", f"Package {row['id']} is {row['state']}.",
            {"wp_id": row["id"], "state": row["state"], "expected": list(allowed)},
        )


def require_assignee(store: Store, wp_id: int, actor: sqlite3.Row) -> sqlite3.Row:
    """The actor must hold the package, whether working on it or having delivered it."""
    row = _get(store, wp_id)
    if row["assignee_member_id"] != actor["id"]:
        raise HexError("not_assignee", f"Only the assignee can act on package {wp_id}.")
    _require_state(row, *_IN_HAND)
    return row


def _requester(store: Store, wp_id: int, actor: sqlite3.Row) -> sqlite3.Row:
    row = _get(store, wp_id)
    if row["requester_member_id"] != actor["id"]:
        raise HexError("not_requester", f"Only the requester can act on package {wp_id}.")
    return row


def _ref(wp_id: int) -> str:
    return f"package:{wp_id}"


def _actor_role(store: Store, member_id: int | None) -> str | None:
    return None if member_id is None else messaging.role_of(store, member_id)


def _note_view(store: Store, row: sqlite3.Row) -> dict[str, Any] | None:
    if row["note"] is None:
        return None
    return {
        "text": row["note"], "by": _actor_role(store, row["note_by_member_id"]),
        "at": clock.iso(row["note_ms"]),
    }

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
    wp_id = row["id"]
    return {
        "wp_id": wp_id, "title": row["title"], "spec": row["spec"], "state": row["state"],
        "requester": messaging.role_of(store, row["requester_member_id"]),
        "named": [
            member["role"] for member in store.all(
                """
                SELECT m.role FROM package_named pn JOIN members m ON m.id = pn.member_id
                WHERE pn.package_id = ? ORDER BY m.id
                """,
                (wp_id,),
            )
        ],
        "assignee": _actor_role(store, row["assignee_member_id"]), "round": row["round"],
        "note": _note_view(store, row), "delivery_time": clock.iso(row["delivery_time_ms"]),
        "paths": [
            {"path": path["display_path"], "locked": path["locked_ms"] is not None}
            for path in store.all("SELECT * FROM package_paths WHERE package_id = ? ORDER BY path_key", (wp_id,))
        ],
        "history": [
            {"at": clock.iso(event["at_ms"]), "event": event["kind"], "who": event["who"]}
            for event in store.all(
                """
                SELECT e.at_ms, e.kind, m.role AS who
                FROM events e LEFT JOIN members m ON m.id = e.actor_member_id
                WHERE e.ref = ? ORDER BY e.id
                """,
                (_ref(wp_id),),
            )
        ],
    }


def views(store: Store, now: int) -> list[dict[str, Any]]:
    """Every package that has not ended, for the owner's status. Ordered by id."""
    return [view(store, row) for row in store.all("SELECT * FROM packages WHERE ended_ms IS NULL ORDER BY id")]


def _tell(
    store: Store, now: int, wp_id: int, recipients: list[int], body: str, *, sender: int | None = None,
) -> None:
    if sender is not None:
        recipients = [r for r in recipients if r != sender]
    if not recipients:
        return
    if sender is None:
        messaging.notify(store, now, recipients, body, about=_ref(wp_id))
    else:
        messaging.post(
            store, now, kind="report", body=body, recipient_ids=recipients,
            sender_member_id=sender, about=_ref(wp_id),
        )


def _require_text(value: str, field: str) -> None:
    if not value.strip():
        raise BadArgument(f"{field} must not be blank.")


def _busy(member: sqlite3.Row, now: int) -> bool:
    return member["away_until_ms"] is not None and member["away_until_ms"] > now


def _deadline(store: Store, now: int, delivery: str) -> int:
    try:
        when = clock.parse_moment(delivery, now)
        clock.iso(when + settings.load(store)["delivery_hard_due"])
    except (ValueError, OverflowError, OSError) as exc:
        raise BadArgument(f"Invalid delivery time {delivery!r}.", code="invalid_delivery_time") from exc
    if when <= now:
        raise BadArgument("Delivery time must be in the future.", code="invalid_delivery_time")
    return when


def _cancel_delivery(store: Store, wp_id: int) -> None:
    pending.cancel(store, pending.DELIVERY_DUE, wp_id)
    pending.cancel(store, pending.DELIVERY_HARD_DUE, wp_id)


def _arm_delivery(store: Store, wp_id: int, when: int) -> None:
    pending.arm(store, pending.DELIVERY_DUE, wp_id, when)
    pending.arm(store, pending.DELIVERY_HARD_DUE, wp_id, when + settings.load(store)["delivery_hard_due"])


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

    With names the package starts in round one, with a `report` from the requester.
    With no names it starts in round two, with an `offer` from the System. Members
    who are `busy` can hear that it was made without owing a receipt for the round.

    With `take`, the maker takes the package in the same call, as `take` would.

    Returns `{"package": view, "announced_to": [roles]}`.
    """
    bus_state = store.bus_state()
    if bus_state != OPEN:
        code = "bus_closed" if bus_state == CLOSED else "bus_closing"
        raise HexError(code, f"The bus is {bus_state}.")
    _require_text(title, "Title")
    if "\n" in title or "\r" in title:
        raise BadArgument("Title must fit on one line.")
    _require_text(spec, "Specification")
    if delivery is not None and not take:
        raise BadArgument("--in requires --take when making a package.")
    requester = int(actor["id"])
    members = store.present_members()
    by_role = {identity.fold(member["role"]): member for member in members}
    named_members = []
    for role in dict.fromkeys(named):
        member = by_role.get(identity.fold(role))
        if member is None:
            raise HexError("named_member_not_present", f"{role!r} is not present.", {"role": role})
        named_members.append(member)
    paths_by_key = locks.canonical_paths(store, paths)
    locks.ensure_available(store, paths_by_key)

    round_number = 1 if named else 2
    state = OFFERED if named else OPEN_PKG
    cursor = store.run(
        """
        INSERT INTO packages (created_ms, title, spec, requester_member_id, state, round, round_started_ms)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (now, title, spec, requester, state, round_number, now),
    )
    wp_id = cursor.lastrowid
    assert wp_id is not None
    store.conn.executemany(
        "INSERT INTO package_named (package_id, member_id) VALUES (?, ?)",
        [(wp_id, member["id"]) for member in named_members],
    )
    store.conn.executemany(
        "INSERT INTO package_paths (package_id, path_key, display_path) VALUES (?, ?, ?)",
        [(wp_id, key, path) for key, path in paths_by_key.items()],
    )
    events.record(store, now, events.PACKAGE_MADE, _ref(wp_id), requester)

    row = _get(store, wp_id)
    round_members = named_members if named else members
    informed = [member["id"] for member in round_members if not named or _busy(member, now)]
    if informed:
        _tell(
            store, now, wp_id, informed, f"Package {wp_id} was made: {title}.", sender=requester,
        )
    announced = _start_round(store, now, row, round_members)
    if take:
        _take(store, now, actor=actor, wp_id=wp_id, delivery=delivery)
    return {"package": view(store, _get(store, wp_id)), "announced_to": announced}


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
    _take(store, now, actor=actor, wp_id=wp_id, delivery=delivery)
    return show(store, now, wp_id=wp_id)


def _take(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, delivery: str | None,
) -> None:
    row = _get(store, wp_id)
    _require_state(row, OFFERED, OPEN_PKG)
    member_id = actor["id"]
    if row["state"] == OFFERED and store.one(
        "SELECT 1 FROM package_named WHERE package_id = ? AND member_id = ?", (wp_id, member_id)
    ) is None:
        raise HexError("package_not_named", f"Package {wp_id} can only be taken by a named member.")
    when = _deadline(store, now, delivery) if delivery is not None else None
    paths = {
        path["path_key"]: path["display_path"]
        for path in store.all("SELECT * FROM package_paths WHERE package_id = ? ORDER BY path_key", (wp_id,))
    }
    locks.claim_paths(store, now, wp_id, member_id, paths)
    _end_round(store, now, row)
    store.run(
        "UPDATE packages SET state = ?, assignee_member_id = ?, delivery_time_ms = ? WHERE id = ?",
        (TAKEN, member_id, when, wp_id),
    )
    if when is not None:
        _arm_delivery(store, wp_id, when)
    events.record(store, now, events.PACKAGE_TAKEN, _ref(wp_id), member_id)
    _tell(store, now, wp_id, [row["requester_member_id"]], f"Package {wp_id} was taken.", sender=member_id)


# ---- while it is in hand


def note(store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, text: str) -> dict[str, Any]:
    """Write the progress note (plan section 11.9). Only the assignee may.

    Returns `{"package": view, "previous": <the note as it was, or None>}`.
    """
    row = require_assignee(store, wp_id, actor)
    _require_text(text, "Note")
    previous = _note_view(store, row)
    _write_note(store, now, wp_id, actor["id"], text)
    events.record(store, now, "package.noted", _ref(wp_id), actor["id"])
    return {**show(store, now, wp_id=wp_id), "previous": previous}


def _write_note(store: Store, now: int, wp_id: int, member_id: int, text: str) -> None:
    store.run(
        "UPDATE packages SET note = ?, note_by_member_id = ?, note_ms = ? WHERE id = ?",
        (text, member_id, now, wp_id),
    )


def deliver(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str | None = None
) -> dict[str, Any]:
    """Hand the package over: `taken` becomes `delivered`, or updates an existing `delivered` package (D80).

    Only the assignee may. Its delivery deadlines are ended. The requester is told,
    by a `report` in the assignee's name. Returns `{"package": view}`.
    """
    row = require_assignee(store, wp_id, actor)
    _require_state(row, TAKEN, DELIVERED)
    if note is not None:
        _require_text(note, "Note")
        _write_note(store, now, wp_id, actor["id"], note)
    _cancel_delivery(store, wp_id)
    store.run("UPDATE packages SET state = ? WHERE id = ?", (DELIVERED, wp_id))
    events.record(store, now, events.PACKAGE_DELIVERED, _ref(wp_id), actor["id"])
    body = (
        f"Package {wp_id} was delivered. Please review the delivery, then accept it with "
        f"`agenthex wp accept --as <your-role> {wp_id}`, or request changes with "
        f'`agenthex wp rework --as <your-role> {wp_id} --note "<required changes>"`.'
    )
    if note is not None:
        body += f"\n{note}"
    _tell(store, now, wp_id, [row["requester_member_id"]], body, sender=actor["id"])
    return show(store, now, wp_id=wp_id)


def give_back(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str
) -> dict[str, Any]:
    """Give the package back: `taken` or `delivered` becomes `open` (plan section 11.8).

    Only the assignee may, and the note saying why is required; it becomes the
    package's note. The locks are released, the delivery deadlines are ended, round
    two starts, and the requester and every present member are told (section 11.4).
    Returns `{"package": view}`.
    """
    row = require_assignee(store, wp_id, actor)
    _require_text(note, "Note")
    _write_note(store, now, wp_id, actor["id"], note)
    _reopen(store, now, row, note, sender=actor["id"], cause="given_back")
    return show(store, now, wp_id=wp_id)


def extend(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, delivery: str
) -> dict[str, Any]:
    """Set a later delivery time. Only the assignee may (plan section 11.7)."""
    row = require_assignee(store, wp_id, actor)
    _require_state(row, TAKEN)
    when = _deadline(store, now, delivery)
    if row["delivery_time_ms"] is not None and when <= row["delivery_time_ms"]:
        raise BadArgument("Delivery time must move later.", code="invalid_delivery_time")
    _cancel_delivery(store, wp_id)
    store.run("UPDATE packages SET delivery_time_ms = ? WHERE id = ?", (when, wp_id))
    _arm_delivery(store, wp_id, when)
    events.record(store, now, events.PACKAGE_DELIVERY_CHANGED, _ref(wp_id), actor["id"])
    return show(store, now, wp_id=wp_id)


# ---- the requester's side


def accept(store: Store, now: int, *, actor: sqlite3.Row, wp_id: int) -> dict[str, Any]:
    """Accept what was delivered: `delivered` becomes `accepted` (plan section 11.2).

    Only the requester may. The locks are released, the package is ended, and the
    assignee is told. Returns `{"package": view}`.
    """
    row = _requester(store, wp_id, actor)
    _require_state(row, DELIVERED)
    _end(store, now, wp_id, ACCEPTED)
    events.record(store, now, events.PACKAGE_ACCEPTED, _ref(wp_id), actor["id"])
    _tell(store, now, wp_id, [row["assignee_member_id"]], f"Package {wp_id} was accepted.", sender=actor["id"])
    return show(store, now, wp_id=wp_id)


def rework(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, note: str
) -> dict[str, Any]:
    """Send it back to be done again: `delivered` becomes `taken` (I07).

    Only the requester may, and the note saying what is wanted is required. The
    locks stay (I10). The assignee is told. Returns `{"package": view}`.
    """
    row = _requester(store, wp_id, actor)
    _require_state(row, DELIVERED)
    _require_text(note, "Note")
    store.run("UPDATE packages SET state = ?, delivery_time_ms = NULL WHERE id = ?", (TAKEN, wp_id))
    events.record(store, now, events.PACKAGE_REWORK, _ref(wp_id), actor["id"])
    _tell(
        store, now, wp_id, [row["assignee_member_id"]],
        f"Package {wp_id} was put back into work.\n{note}", sender=actor["id"],
    )
    return show(store, now, wp_id=wp_id)


def drop(
    store: Store, now: int, *, actor: sqlite3.Row, wp_id: int, reason: str
) -> dict[str, Any]:
    """Give the package up: any state but an ended one becomes `dropped` (plan section 11.8).

    Only the requester may, and the reason is required. The locks are released, the
    deadlines are ended, and the assignee, if there is one, is told with the reason.
    Returns `{"package": view}`.
    """
    row = _requester(store, wp_id, actor)
    _require_state(row, *PACKAGE_LIVE)
    _require_text(reason, "Reason")
    _end_round(store, now, row)
    _cancel_delivery(store, wp_id)
    _end(store, now, wp_id, DROPPED, reason)
    events.record(store, now, events.PACKAGE_DROPPED, _ref(wp_id), actor["id"])
    if row["assignee_member_id"] is not None:
        _tell(
            store, now, wp_id, [row["assignee_member_id"]],
            f"Package {wp_id} was dropped.\n{reason}", sender=actor["id"],
        )
    return show(store, now, wp_id=wp_id)


def _end(store: Store, now: int, wp_id: int, state: str, reason: str | None = None) -> None:
    locks.release_all(store, now, wp_id)
    store.run(
        "UPDATE packages SET state = ?, ended_ms = ?, end_reason = ? WHERE id = ?",
        (state, now, reason, wp_id),
    )


# ---- looking


def show(store: Store, now: int, *, wp_id: int) -> dict[str, Any]:
    """One package, for anyone. Returns `{"package": view}`."""
    return {"package": view(store, _get(store, wp_id))}


def listing(store: Store, now: int, *, state: str | None = None) -> dict[str, Any]:
    """The packages, by state when one is given, that have not ended otherwise.

    Returns `{"packages": [views]}`.
    """
    if state is None:
        return {"packages": views(store, now)}
    if state not in (*PACKAGE_LIVE, *PACKAGE_ENDED):
        raise BadArgument(f"Unknown package state {state!r}.", code="invalid_package_state")
    rows = store.all("SELECT * FROM packages WHERE state = ? ORDER BY id", (state,))
    return {"packages": [view(store, row) for row in rows]}


# ---- what the rest of the program calls


def _offer_message(store: Store, row: sqlite3.Row) -> sqlite3.Row | None:
    return store.one(
        """
        SELECT id FROM messages
        WHERE about = ? AND closed_ms IS NULL AND json_extract(data, '$.offer_round') = ?
        ORDER BY id DESC LIMIT 1
        """,
        (_ref(row["id"]), row["round"]),
    )


def _start_round(store: Store, now: int, row: sqlite3.Row, members: list[sqlite3.Row]) -> list[str]:
    wp_id, number = row["id"], row["round"]
    eligible = [member for member in members if not _busy(member, now)]
    if not eligible:
        if number == 1:
            _open_to_all(store, now, wp_id)
        else:
            _fail(store, now, row, "There was nobody to offer it to.")
        return []

    config = settings.load(store)
    reference = f"{wp_id}:{number}"
    recipient_ids = [member["id"] for member in eligible]
    messaging.post(
        store, now, kind="report" if number == 1 else "offer",
        sender_member_id=row["requester_member_id"] if number == 1 else None,
        recipient_ids=recipient_ids, body=f"Package {wp_id} is offered: {row['title']}.",
        about=_ref(wp_id), data={"offer_round": number},
    )
    for member_id in recipient_ids:
        pending.arm(store, pending.OFFER_DUE, f"{reference}:{member_id}", now + config["offer_due"])
    pending.arm(store, pending.OFFER_HARD_DUE, reference, now + config["offer_hard_due"])
    return [member["role"] for member in eligible]


def _end_round(store: Store, now: int, row: sqlite3.Row) -> None:
    if row["state"] not in (OFFERED, OPEN_PKG):
        return
    msg = _offer_message(store, row)
    if msg is None:
        return
    reference = f"{row['id']}:{row['round']}"
    for recipient in store.recipients(msg["id"]):
        pending.cancel(store, pending.OFFER_DUE, f"{reference}:{recipient['member_id']}")
    pending.cancel(store, pending.OFFER_HARD_DUE, reference)
    store.run(
        """
        UPDATE recipients SET withdrawn_ms = ?
        WHERE msg_id = ? AND withdrawn_ms IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM receipts a WHERE a.msg_id = recipients.msg_id AND a.member_id = recipients.member_id
          )
        """,
        (now, msg["id"]),
    )
    messaging.close(store, now, msg["id"])


def _open_to_all(store: Store, now: int, wp_id: int) -> None:
    store.run(
        "UPDATE packages SET state = ?, round = 2, round_started_ms = ? WHERE id = ?",
        (OPEN_PKG, now, wp_id),
    )
    events.record(store, now, events.PACKAGE_OPENED, _ref(wp_id))
    _start_round(store, now, _get(store, wp_id), store.present_members())


def _fail(store: Store, now: int, row: sqlite3.Row, reason: str) -> None:
    wp_id = row["id"]
    _end(store, now, wp_id, FAILED, reason)
    events.record(store, now, events.PACKAGE_FAILED, _ref(wp_id))
    _tell(store, now, wp_id, [row["requester_member_id"]], f"Package {wp_id} failed. {reason}")


def check_rounds(store: Store, now: int) -> None:
    """End any round in which every member offered has answered without taking (D43).

    Called by the settling after the deadlines. A round ends when every member
    offered has acknowledged the announcement and none has taken the package; the
    deadlines end it too. What follows the end of a round is the same whoever ended
    it (see `offer_hard_due`).
    """
    for row in store.all("SELECT * FROM packages WHERE state IN (?, ?) ORDER BY id", (OFFERED, OPEN_PKG)):
        msg = _offer_message(store, row)
        if msg is None:
            continue
        waiting = store.one(
            """
            SELECT 1 FROM recipients r
            WHERE r.msg_id = ? AND r.withdrawn_ms IS NULL
              AND NOT EXISTS (SELECT 1 FROM receipts a WHERE a.msg_id = r.msg_id AND a.member_id = r.member_id)
            LIMIT 1
            """,
            (msg["id"],),
        )
        if waiting is None:
            offer_hard_due(store, now, f"{row['id']}:{row['round']}")


def member_gone(store: Store, now: int, member_id: int, *, note: str | None = None) -> None:
    """A member has left or been ejected: its packages go back to the bus.

    Every package it held, `taken` or `delivered`, returns to `open` with its locks
    released, its delivery deadlines ended, and round two starting again (section
    12). `note` is the handoff it left when it left, which becomes the final note of
    each; when it was ejected there is none and the note stands as it was. The
    requester and every present member are told (section 11.4). A package it was
    named for is not touched.
    """
    held = store.all(
        "SELECT * FROM packages WHERE assignee_member_id = ? AND state IN (?, ?) ORDER BY id",
        (member_id, *_IN_HAND),
    )
    for row in held:
        if note is not None:
            _write_note(store, now, row["id"], member_id, note)
        _reopen(
            store, now, row, note if note is not None else "The assignee was ejected.",
            sender=member_id if note is not None else None, cause="member_gone",
        )
    check_rounds(store, now)


def pass_to(store: Store, now: int, predecessor_id: int, successor_id: int) -> None:
    """A member is being replaced: what it holds passes to its successor (D11, I12).

    The packages it held keep their state, locks, notes and delivery times, and the
    assignee becomes the successor. A package in round one that named the
    predecessor names the successor instead, and the successor is offered it.
    """
    held = store.all(
        "SELECT id FROM packages WHERE assignee_member_id = ? AND state IN (?, ?) ORDER BY id",
        (predecessor_id, *_IN_HAND),
    )
    for row in held:
        store.run("UPDATE packages SET assignee_member_id = ? WHERE id = ?", (successor_id, row["id"]))
        events.record(store, now, "package.reassigned", _ref(row["id"]), successor_id)

    for row in store.all("SELECT * FROM packages WHERE state IN (?, ?) ORDER BY id", (OFFERED, OPEN_PKG)):
        msg = _offer_message(store, row)
        if msg is None:
            continue
        wp_id = row["id"]
        if row["state"] == OFFERED:
            named = store.run(
                "DELETE FROM package_named WHERE package_id = ? AND member_id = ?",
                (wp_id, predecessor_id),
            ).rowcount
            if not named:
                continue
            store.run(
                "INSERT OR IGNORE INTO package_named (package_id, member_id) VALUES (?, ?)",
                (wp_id, successor_id),
            )
        elif store.one(
            "SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ?", (msg["id"], predecessor_id)
        ) is None:
            continue
        _pass_offer(store, now, row, msg["id"], predecessor_id, successor_id)


def _pass_offer(
    store: Store, now: int, row: sqlite3.Row, msg_id: int, predecessor_id: int, successor_id: int,
) -> None:
    old_ref = f"{row['id']}:{row['round']}:{predecessor_id}"
    due = store.one(
        "SELECT due_ms FROM pending WHERE rule = ? AND ref = ? ORDER BY id DESC LIMIT 1",
        (pending.OFFER_DUE, old_ref),
    )
    pending.cancel(store, pending.OFFER_DUE, old_ref)
    store.run(
        "UPDATE recipients SET withdrawn_ms = ? WHERE msg_id = ? AND member_id = ? AND withdrawn_ms IS NULL",
        (now, msg_id, predecessor_id),
    )
    store.run("INSERT OR IGNORE INTO recipients (msg_id, member_id) VALUES (?, ?)", (msg_id, successor_id))
    due_at = due["due_ms"] if due is not None else row["round_started_ms"] + settings.load(store)["offer_due"]
    pending.arm(store, pending.OFFER_DUE, f"{row['id']}:{row['round']}:{successor_id}", due_at)
    events.record(store, now, "package.offer_passed", _ref(row["id"]), successor_id)


# ---- the deadline rules


def _return_to_open(store: Store, now: int, package_id: int, why: str) -> None:
    """Put a `taken` package back into `open`: locks released, delivery deadlines
    ended, round two started again, event `package.returned`, the assignee told that
    the package is no longer its own, the requester and every present member told
    that it is open (sections 11.4 and 11.7). `why` says what brought it back."""
    _reopen(store, now, _get(store, package_id), why, tell_old_assignee=True, cause="delivery_deadline")


def _reopen(
    store: Store, now: int, row: sqlite3.Row, why: str, *,
    sender: int | None = None, tell_old_assignee: bool = False, cause: str = "other",
) -> None:
    """`cause` is what brought the package back: `given_back`, `member_gone`,
    `delivery_deadline`. The figures count each apart, so it is kept with the event."""
    wp_id = row["id"]
    locks.release_all(store, now, wp_id)
    _cancel_delivery(store, wp_id)
    store.run(
        """
        UPDATE packages SET state = ?, assignee_member_id = NULL, delivery_time_ms = NULL,
                            round = 2, round_started_ms = ?
        WHERE id = ?
        """,
        (OPEN_PKG, now, wp_id),
    )
    # Who held it is kept with the fact: after a succession the row no longer says
    # who held the package when it was returned.
    events.record(
        store,
        now,
        events.PACKAGE_RETURNED,
        _ref(wp_id),
        sender,
        detail={"cause": cause, "assignee_member_id": row["assignee_member_id"]},
    )
    members = store.present_members()
    recipients = [row["requester_member_id"], *(member["id"] for member in members)]
    if tell_old_assignee:
        recipients.append(row["assignee_member_id"])
    _tell(store, now, wp_id, recipients, f"Package {wp_id} was returned and has no assignee.\n{why}", sender=sender)
    _start_round(store, now, _get(store, wp_id), members)


def _at_round(store: Store, wp_id: int, number: int) -> sqlite3.Row | None:
    state = OFFERED if number == 1 else OPEN_PKG
    return store.one("SELECT * FROM packages WHERE id = ? AND state = ? AND round = ?", (wp_id, state, number))


@settling.rule(pending.OFFER_DUE)
def offer_due(store: Store, now: int, ref: str) -> None:
    """A member offered a package has not taken it by `offer_due`: warn it once unless `busy` (D81).

    `ref` is `<package>:<round>:<member>`. Nothing is sent when the round has ended,
    the package is no longer in the round, the member has taken it, or the member is `busy`.
    """
    wp_id, number, member_id = map(int, ref.split(":"))
    row = _at_round(store, wp_id, number)
    if row is None:
        return
    member = store.member(member_id)
    if member is None or _busy(member, now):
        return
    msg = _offer_message(store, row)
    if msg is None or store.one(
        "SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ? AND withdrawn_ms IS NULL",
        (msg["id"], member_id),
    ) is None:
        return
    messaging.warn(
        store, now, member_id, f"Package {wp_id} has not been taken.", about=_ref(wp_id), warning="offer_overdue"
    )


@settling.rule(pending.OFFER_HARD_DUE)
def offer_hard_due(store: Store, now: int, ref: str) -> None:
    """A round ended with nobody taking the package. `ref` is `<package>:<round>`.

    After round one the package becomes `open`: round two starts, and the System
    posts an `offer` to every present member that is not `busy`. After round two the
    package `failed`: it is ended, and the requester alone is told (D41). When there
    is nobody to offer it to, the package fails at once (I05).
    """
    wp_id, number = map(int, ref.split(":"))
    row = _at_round(store, wp_id, number)
    if row is None:
        return
    _end_round(store, now, row)
    if number == 1:
        _open_to_all(store, now, wp_id)
    else:
        _fail(store, now, row, "Nobody took it.")


@settling.rule(pending.DELIVERY_DUE)
def delivery_due(store: Store, now: int, ref: str) -> None:
    """The delivery time has passed and the package was not delivered: warn the
    assignee once (D52)."""
    row = _due_delivery(store, now, int(ref))
    if row is not None:
        messaging.warn(
            store, now, row["assignee_member_id"],
            f"Package {ref} is past its delivery time. Deliver it or set a later time.",
            about=_ref(int(ref)),
            warning="delivery_overdue",
        )


@settling.rule(pending.DELIVERY_HARD_DUE)
def delivery_hard_due(store: Store, now: int, ref: str) -> None:
    """`delivery_hard_due` after the delivery time, and still not delivered or
    extended: the package returns to `open` (D52)."""
    if _due_delivery(store, now, int(ref)) is not None:
        _return_to_open(store, now, int(ref), "Its delivery deadline passed.")


def _due_delivery(store: Store, now: int, wp_id: int) -> sqlite3.Row | None:
    return store.one(
        "SELECT * FROM packages WHERE id = ? AND state = ? AND delivery_time_ms <= ?",
        (wp_id, TAKEN, now),
    )
