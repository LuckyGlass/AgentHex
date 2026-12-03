"""Membership: joining, voting, leaving, and taking over an unreachable member.

Plan sections 8 and 9. A proposal is a specialised message from the System; every
member present when it was made must accept it; nobody agrees by being absent; a
missing vote waits, and only the hard deadline withdraws a proposal.
"""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any

from agenthex import clock as clockmod
from agenthex import events, identity, messaging, pending
from agenthex import settings as settingsmod
from agenthex import settling
from agenthex.errors import BadArgument, HexError
from agenthex.rules import presence
from agenthex.store import (
    CLOSED,
    CLOSING,
    LEFT,
    LIVE_STATES,
    OPEN,
    PRESENT,
    REPLACED,
    UNREACHABLE,
    Store,
)

JOIN_REQUEST, END_PROPOSAL = messaging.PROPOSAL_KINDS

# How a proposal ended, as its `outcome` and the log show it.
PASSED = "passed"
REFUSED = "refused"
WITHDRAWN = "withdrawn"

# The fields of a profile that are text (plan section 8.2). `role` and `poll_interval`
# are checked apart: the one against the command, the other for what it promises.
PROFILE_TEXT = ("platform", "characteristics", "responsibilities")


# ---- the bus key, and who is on the bus


def _check_key(store: Store, key: str) -> None:
    """The key is the invitation and nothing else (D04). Only its hash is kept."""
    if identity.token_hash(key) != store.bus()["key_hash"]:
        raise HexError(
            "bad_key",
            "This key does not open the bus.",
            {"hint": "a key is shown once, by `create` and by `key rotate`"},
        )


def _require_open(store: Store) -> None:
    """A closing bus accepts no request to join and no new proposal (I17)."""
    state = store.bus_state()
    if state in (CLOSING, CLOSED):
        raise HexError(
            "bus_closing" if state == CLOSING else "bus_closed",
            f"This bus is {state}: no request to join and no new proposal is accepted.",
            {"state": state},
        )


def _by_role(store: Store, role: str, states: tuple[str, ...] | None = None) -> sqlite3.Row | None:
    """The last member of this role, in any spelling of its case."""
    wanted = identity.fold(role)
    for member in reversed(store.members(states)):
        if identity.fold(member["role"]) == wanted:
            return member
    return None


def _holder(store: Store, role: str, *, except_id: int | None = None) -> sqlite3.Row | None:
    """The member on the bus that has this role, when the role is not free."""
    wanted = identity.fold(role)
    for member in reversed(store.live_members()):
        if identity.fold(member["role"]) == wanted and int(member["id"]) != except_id:
            return member
    return None


def _data(msg: sqlite3.Row) -> dict[str, Any]:
    return json.loads(msg["data"]) if msg["data"] else {}


def _keep(store: Store, msg_id: int, **fields: Any) -> None:
    """Add to what AgentHex keeps about a message in its `data`. A member is never
    shown it (D26)."""
    msg = store.message(msg_id)
    assert msg is not None
    data = _data(msg)
    data.update(fields)
    store.run(
        "UPDATE messages SET data = ? WHERE id = ?", (json.dumps(data, ensure_ascii=False), msg_id)
    )


def _subject(store: Store, msg: sqlite3.Row) -> str:
    """What a proposal is about, for a message that names it."""
    if msg["kind"] == END_PROPOSAL:
        proposer = store.member(int(_data(msg)["proposer"]))
        assert proposer is not None
        return f"{proposer['role']}'s proposal to end the session"
    return f"{_data(msg)['role']}'s request to join the bus"


# ---- the profile


def _line(profile: dict[str, Any], name: str) -> str:
    value = profile.get(name)
    if not isinstance(value, str) or not value.strip():
        raise BadArgument(
            f"the profile needs a {name}, in text that is not blank", {"field": name}
        )
    return value.strip()


def _interval(profile: dict[str, Any]) -> int:
    """`poll_interval` as milliseconds: a duration such as `5m`, or a number of milliseconds.

    A number written as text is refused. The clock would read it as seconds, and the
    promise would be a thousand times longer than the one the member meant to make.
    """
    value = profile.get("poll_interval")
    ms: float | int = 0
    if isinstance(value, int) and not isinstance(value, bool):
        ms = value
    elif isinstance(value, float):
        ms = value if math.isfinite(value) else 0
    elif isinstance(value, str) and not value.strip().lstrip("+-").isdigit():
        try:
            ms = clockmod.parse_duration(value)
        except ValueError:
            pass
    if int(ms) <= 0:
        raise BadArgument(
            "the profile needs a poll_interval: a duration such as 5m, or a number of milliseconds",
            {"field": "poll_interval", "value": value},
        )
    return int(ms)


def _read_profile(profile: dict[str, Any], role: str) -> dict[str, Any]:
    """The profile as the bus keeps it. Only structure is checked: what a profile says
    about its holder is for the members to judge (D05)."""
    stated = profile.get("role")
    if stated is not None and (
        not isinstance(stated, str) or identity.fold(stated) != identity.fold(role)
    ):
        raise BadArgument(
            f"the profile names the role {stated!r} and the command names {role!r}",
            {"role": role, "profile_role": stated},
        )
    kept = {name: _line(profile, name) for name in PROFILE_TEXT}
    kept["role"] = role
    kept["poll_interval_ms"] = _interval(profile)
    return kept


def _profile_lines(profile: dict[str, Any]) -> list[str]:
    """What the others are told about a member, in the order of plan section 8.2."""
    return [
        f"Platform: {profile['platform']}",
        f"Characteristics: {profile['characteristics']}",
        f"Responsibilities: {profile['responsibilities']}",
        f"Checks its inbox at least every {clockmod.human(int(profile['poll_interval_ms']))}.",
    ]


# ---- joining


def join(
    store: Store,
    now: int,
    *,
    role: str,
    profile: dict[str, Any],
    key: str,
    succeed: str | None = None,
) -> dict[str, Any]:
    """Ask to join the bus (plan section 8.2).

    With nobody whose vote counts, the member is admitted at once. Otherwise the
    request becomes a proposal to every member present, and to every one but the
    member being succeeded. Returns the id of the request and whether it already stands.
    """
    _check_key(store, key)
    _require_open(store)
    role = identity.check_role_name(role)
    kept = _read_profile(profile, role)

    predecessor_id: int | None = None
    takes_place_of: str | None = None
    if succeed is not None:
        predecessor = _succeeded(store, succeed, role)
        predecessor_id = int(predecessor["id"])
        takes_place_of = str(predecessor["role"])
    holder = _holder(store, role, except_id=predecessor_id)
    if holder is not None:
        raise HexError(
            "role_taken",
            f"The role {holder['role']!r} is already in use on this bus.",
            {"role": role, "holder": holder["role"], "state": holder["state"]},
        )

    lines = [f"{role} asks to join the bus.", *_profile_lines(kept)]
    if takes_place_of is not None:
        lines.append(f"It takes the place of {takes_place_of}, which is unreachable.")

    # Whose votes count is fixed here, and never again (D27): every member on the
    # bus, a member that is unreachable included, which owes its vote until it
    # returns. Otherwise a newcomer would walk onto a bus whose members had all
    # gone quiet, with nobody's consent. The member being succeeded does not vote
    # on its own succession.
    voters = [int(m["id"]) for m in store.live_members() if int(m["id"]) != predecessor_id]
    msg_id = messaging.post(
        store,
        now,
        kind=JOIN_REQUEST,
        body="\n".join(lines),
        recipient_ids=voters,
        data={"role": role, "profile": kept, "succeed": predecessor_id},
    )
    bus_info = {"bus": str(store.path.parent), "workspace": str(store.bus()["workspace"])}
    if not voters:
        # Nobody is asked: the first member needs no votes, and nor does the only
        # successor of a bus where nobody else is present.
        _passed(store, now, _proposal(store, msg_id), None)
        return {"request": msg_id, "state": "accepted", "role": role, **bus_info}
    _start(store, now, msg_id, voters)
    return {"request": msg_id, "state": "pending", "role": role, **bus_info}


def _succeeded(store: Store, succeed: str, role: str) -> sqlite3.Row:
    """The member whose place is taken. There is one way to take it (D11): by joining
    under its role, and only while it is unreachable."""
    predecessor = _by_role(store, succeed, LIVE_STATES)
    if predecessor is None:
        predecessor = _by_role(store, succeed)
    if predecessor is None:
        raise HexError(
            "unknown_role", f"No member of this bus is called {succeed!r}.", {"role": succeed}
        )
    if identity.fold(predecessor["role"]) != identity.fold(role):
        raise BadArgument(
            f"--succeed takes the place of a member by joining under its role,"
            f" which is {predecessor['role']!r}, not {role!r}.",
            {"role": role, "succeed": predecessor["role"]},
        )
    if predecessor["state"] != UNREACHABLE:
        raise HexError(
            "not_unreachable",
            f"{predecessor['role']} is {predecessor['state']}, not unreachable:"
            " its place cannot be taken.",
            {"role": predecessor["role"], "state": predecessor["state"]},
        )
    return predecessor


def join_status(
    store: Store, now: int, *, request: int, key: str, may_show: bool = True
) -> dict[str, Any]:
    """How the request stands. On acceptance, the credential is returned once.

    `may_show` false is a look on a stopped bus, which changes nothing: the
    credential then waits for a call made while AgentHex is running.
    """
    _check_key(store, key)
    msg = store.message(request)
    if msg is None:
        raise HexError(
            "unknown_request",
            f"There is no request {request} on this bus.",
            {"request": request},
        )
    if msg["kind"] != JOIN_REQUEST:
        raise HexError(
            "not_a_request",
            f"Message {request} is not a request to join.",
            {"request": request},
        )
    data = _data(msg)
    state = {PASSED: "accepted", REFUSED: REFUSED, WITHDRAWN: WITHDRAWN}.get(
        msg["outcome"], "pending"
    )
    # Admission records the member on the request, so the credential is found from it.
    member_id = int(data["member"]) if data.get("member") is not None else None
    accepted = state == "accepted" and member_id is not None
    credential = _credential(store, member_id) if accepted and may_show else None
    out = {
        "request": request,
        "state": state,
        "role": data.get("role"),
        "credential": credential,
        "reason": data.get("reason"),
        "bus": str(store.path.parent),
        "workspace": str(store.bus()["workspace"]),
    }
    if accepted and not may_show and store.member(member_id) is not None:
        # Said only when it is so, so that a look on a stopped bus answers as a call does.
        if not bool(store.member(member_id)["credential_shown"]):
            out["credential_waits"] = True
    return out


def _credential(store: Store, member_id: int) -> str | None:
    """The token of a member, shown once (plan section 8.3). After that it is only in
    the file under the bus directory."""
    member = store.member(member_id)
    if member is None or member["credential_shown"] or member["state"] not in LIVE_STATES:
        return None
    token = identity.read_credential(store.path.parent, str(member["role"]))
    if token is None or identity.token_hash(token) != member["credential_hash"]:
        # The file is gone, or is no longer this member's: a successor under the same
        # role has overwritten it. What would be shown is not this member's credential.
        return None
    store.run("UPDATE members SET credential_shown = 1 WHERE id = ?", (member_id,))
    return token


# ---- voting


def vote(
    store: Store,
    now: int,
    *,
    actor: sqlite3.Row,
    msg_id: int,
    verdict: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Accept or reject a proposal. The vote is the member's receipt of it (D25).

    One rejection refuses it at once. When every member required has accepted, it
    passes: a join admits the member, an end puts the bus into closing.
    """
    if verdict not in (messaging.ACCEPT, messaging.REJECT):
        raise BadArgument("a vote is an accept or a reject")
    note: str | None = None
    if verdict == messaging.REJECT:
        note = (reason or "").strip()
        if not note:
            # The reason is what the applicant and the other members have to go on.
            raise BadArgument('--reject needs a reason: why it should not go ahead')

    msg = store.message(msg_id)
    if msg is None or msg["kind"] not in messaging.PROPOSAL_KINDS:
        raise HexError(
            "not_a_proposal", f"Message {msg_id} is not a proposal.", {"msg_id": msg_id}
        )
    member_id = int(actor["id"])
    if store.one(
        "SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ?", (msg_id, member_id)
    ) is None:
        raise HexError(
            "not_a_recipient",
            f"You were not asked to vote on proposal {msg_id}.",
            {"msg_id": msg_id},
        )
    if store.one(
        "SELECT 1 FROM receipts WHERE msg_id = ? AND member_id = ?", (msg_id, member_id)
    ) is not None:
        raise HexError(
            "already_voted", f"You have already voted on proposal {msg_id}.", {"msg_id": msg_id}
        )
    if msg["closed_ms"] is not None:
        raise HexError(
            "proposal_settled",
            f"Proposal {msg_id} is no longer open: it was {msg['outcome']}.",
            {"msg_id": msg_id, "outcome": msg["outcome"]},
        )

    messaging.add_receipt(store, now, msg_id, member_id, verdict=verdict, note=note)
    pending.cancel(store, pending.VOTE_DUE, f"{msg_id}:{member_id}")
    if verdict == messaging.REJECT:
        _refuse(store, now, msg, note, actor_id=member_id, by=str(actor["role"]))
        state = REFUSED
    elif _owed(store, msg_id):
        state = "open"
    else:
        state = _passed(store, now, msg, member_id)
    return {
        "msg_id": msg_id,
        "role": actor["role"],
        "verdict": verdict,
        "reason": note,
        "proposal": state,
    }


def _owed(store: Store, msg_id: int) -> list[sqlite3.Row]:
    """The recipients that still owe a vote: they are on the bus and have not voted.

    A member that is unreachable still owes it (D27, D29). A member that has left,
    been replaced or been ejected does not: it can never vote, and waiting for it
    would be waiting for nobody. What it held is settled when it goes
    (`_settle_released`); a replaced member's vote is its successor's (D29).
    """
    return store.all(
        """
        SELECT m.id, m.role FROM recipients r JOIN members m ON m.id = r.member_id
        WHERE r.msg_id = ? AND m.state IN (?, ?)
          AND NOT EXISTS (
              SELECT 1 FROM receipts a WHERE a.msg_id = r.msg_id AND a.member_id = r.member_id
          )
        ORDER BY m.id
        """,
        (msg_id, PRESENT, UNREACHABLE),
    )


def _voters(store: Store, msg_id: int) -> list[int]:
    return [
        int(r["member_id"])
        for r in store.all(
            "SELECT member_id FROM receipts WHERE msg_id = ? ORDER BY acked_ms, member_id",
            (msg_id,),
        )
    ]


def _readers(store: Store, member_ids: list[int]) -> list[int]:
    """Those of these members that still have an inbox. A member that has left, been
    replaced or been ejected is told nothing."""
    live = {int(m["id"]) for m in store.live_members()}
    return [member_id for member_id in dict.fromkeys(member_ids) if member_id in live]


def _to_tell(store: Store, msg: sqlite3.Row) -> list[int]:
    """Those who dealt with a proposal, and the one behind it: every member that voted
    on it. The applicant of a join request has `join --status`. The proposer of an end
    proposal has nothing else, so it is told when it is not among the voters."""
    told = _voters(store, int(msg["id"]))
    if msg["kind"] == END_PROPOSAL:
        told.append(int(_data(msg)["proposer"]))
    return told


def _start(store: Store, now: int, msg_id: int, voters: list[int]) -> None:
    """The wait of a proposal runs from the moment it is made to its hard deadline.
    Both are settings, the same for every proposal (D31)."""
    settings = settingsmod.load(store)
    store.run(
        "UPDATE messages SET due_ms = ?, hard_due_ms = ? WHERE id = ?",
        (now + int(settings["vote_due"]), now + int(settings["vote_hard_due"]), msg_id),
    )
    _arm(store, now, msg_id, voters)
    pending.arm(store, pending.VOTE_HARD_DUE, msg_id, now + int(settings["vote_hard_due"]))


def _arm(store: Store, now: int, msg_id: int, member_ids: list[int]) -> None:
    """A vote is owed from now on. Its warning comes at `vote_due` if it is still owed."""
    due = now + int(settingsmod.load(store)["vote_due"])
    for member_id in member_ids:
        pending.arm(store, pending.VOTE_DUE, f"{msg_id}:{member_id}", due)


def _end_deadlines(store: Store, msg_id: int) -> None:
    """The proposal is settled: nothing about it is left to run."""
    for recipient in store.recipients(msg_id):
        pending.cancel(store, pending.VOTE_DUE, f"{msg_id}:{int(recipient['member_id'])}")
    pending.cancel(store, pending.VOTE_HARD_DUE, msg_id)


def _refuse(
    store: Store,
    now: int,
    msg: sqlite3.Row,
    reason: str,
    *,
    actor_id: int | None = None,
    by: str | None = None,
) -> None:
    """One rejection is enough (D03): the proposal is closed at once and those who
    dealt with it are told why. The applicant reads the reason from `join --status`."""
    msg_id = int(msg["id"])
    _keep(store, msg_id, reason=reason)
    messaging.close(store, now, msg_id, REFUSED)
    events.record(store, now, events.PROPOSAL_REFUSED, f"msg:{msg_id}", actor_id)
    _end_deadlines(store, msg_id)
    body = f"Proposal {msg_id}, {_subject(store, msg)}, was refused."
    if by is not None:
        body += f" {by} rejected it."
    messaging.notify(
        store,
        now,
        _readers(store, _to_tell(store, msg)),
        f"{body}\nReason: {reason}",
        about=f"msg:{msg_id}",
    )


def _passed(store: Store, now: int, msg: sqlite3.Row, actor_id: int | None) -> str:
    """Every vote is in. Returns how the proposal ended: a request can still be
    refused at admission, because the vote took time and the bus moved on."""
    msg_id = int(msg["id"])
    if msg["kind"] == JOIN_REQUEST:
        blocked = _blocker(store, msg)
        if blocked is not None:
            _refuse(store, now, msg, blocked, actor_id=actor_id)
            return REFUSED
    messaging.close(store, now, msg_id, PASSED)
    _end_deadlines(store, msg_id)
    events.record(store, now, events.PROPOSAL_PASSED, f"msg:{msg_id}", actor_id)
    if msg["kind"] == END_PROPOSAL:
        _begin_closing(store, now, msg)
    else:
        _admit(store, now, msg)
    return PASSED


def _blocker(store: Store, msg: sqlite3.Row) -> str | None:
    """Why a request that passed cannot be admitted after all."""
    state = store.bus_state()
    if state != OPEN:
        return f"The bus is no longer open: it is {state}."
    data = _data(msg)
    succeeded = data.get("succeed")
    holder = _holder(store, str(data["role"]), except_id=succeeded)
    if holder is not None:
        return f"The role {holder['role']!r} is no longer free."
    if succeeded is not None:
        predecessor = store.member(int(succeeded))
        assert predecessor is not None
        if predecessor["state"] != UNREACHABLE:
            # The members voted to replace a member that was unreachable. One that
            # is back has a session of its own, and is not replaced behind its back.
            return (
                f"{predecessor['role']} is no longer unreachable: it is"
                f" {predecessor['state']}, so its place is not to be taken."
            )
    return None


def _admit(store: Store, now: int, msg: sqlite3.Row) -> None:
    """Bring the applicant onto the bus: a seat, and a credential of its own (D06)."""
    msg_id = int(msg["id"])
    data = _data(msg)
    profile = data["profile"]
    role = str(data["role"])
    succeeded = data.get("succeed")

    token = identity.new_token()
    cursor = store.run(
        """
        INSERT INTO members (
            role, platform, profile, poll_interval_ms, state, last_seen_ms,
            credential_hash, credential_shown, admitted_ms, replaced_member_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            role,
            profile["platform"],
            json.dumps(profile, ensure_ascii=False),
            profile["poll_interval_ms"],
            PRESENT,
            now,
            identity.token_hash(token),
            now,
            succeeded,
        ),
    )
    assert cursor.lastrowid is not None
    member_id = int(cursor.lastrowid)
    events.record(store, now, events.MEMBER_ADMITTED, f"member:{member_id}")
    # The token is in a file named after the role, so that later calls need only `--as`.
    identity.save_credential(store.path.parent, role, token)
    _keep(store, msg_id, member=member_id)
    presence.arm_quiet(store, now, member_id)

    body = f"{role} joined the bus."
    if succeeded is not None:
        body = (
            f"A new session joined as {role}. It takes the place of the one that was unreachable."
        )
    others = [int(m["id"]) for m in store.present_members() if int(m["id"]) != member_id]
    messaging.notify(
        store,
        now,
        others,
        body,
        about=f"member:{member_id}",
        data={"member": member_id, "profile": profile},
    )
    if succeeded is not None:
        _replace(store, now, member_id, int(succeeded))


def _replace(store: Store, now: int, successor_id: int, predecessor_id: int) -> None:
    """The predecessor gives its seat up to the successor (D11). Its credential stops
    with its state, so it cannot come back and start a second member; and what waited
    on it waits on the successor (D29)."""
    # Only what was still waiting on the predecessor as a member of the bus. What was
    # said to it about itself, a probe or a warning, is not the successor's to answer.
    waiting = store.all(
        """
        SELECT m.id, m.kind FROM messages m
        JOIN recipients r ON r.msg_id = m.id AND r.member_id = ?
        WHERE m.closed_ms IS NULL AND r.withdrawn_ms IS NULL
          AND m.kind NOT IN ('probe', 'warning')
          AND NOT EXISTS (
              SELECT 1 FROM receipts a WHERE a.msg_id = m.id AND a.member_id = ?
          )
        ORDER BY m.id
        """,
        (predecessor_id, predecessor_id),
    )
    presence.record_busy_ended(store, now, store.member(predecessor_id), cause="replaced")
    store.run(
        "UPDATE members SET state = ?, away_until_ms = NULL, away_note = NULL WHERE id = ?",
        (REPLACED, predecessor_id),
    )
    events.record(store, now, events.MEMBER_REPLACED, f"member:{predecessor_id}", successor_id)
    _end_member(store, now, predecessor_id)
    for row in waiting:
        msg_id = int(row["id"])
        store.run(
            "INSERT OR IGNORE INTO recipients (msg_id, member_id) VALUES (?, ?)",
            (msg_id, successor_id),
        )
        if row["kind"] in messaging.PROPOSAL_KINDS:
            # The successor is warned on its own clock, and the hard deadline stands.
            pending.cancel(store, pending.VOTE_DUE, f"{msg_id}:{predecessor_id}")
            _arm(store, now, msg_id, [successor_id])
    # The packages the predecessor took pass to the successor with their locks and
    # their notes, and a package offered to it is offered to the successor (I12).
    # That is why `after_member_gone` does not run here: nothing of a replaced member
    # returns to `open`.
    from agenthex.rules import packages

    packages.pass_to(store, now, predecessor_id, successor_id)
    _settle_released(store, now)


def _settle_released(store: Store, now: int) -> None:
    """Pass every proposal that is still open and no longer waits for anybody.

    When the member that held a proposal back has left, been ejected or been
    replaced by one that already voted, the others have all accepted, and it
    passes. This is what makes ejection the remedy for a member that never votes
    (plan section 8.10)."""
    for row in store.all(
        "SELECT * FROM messages WHERE kind IN (?, ?) AND closed_ms IS NULL ORDER BY id",
        messaging.PROPOSAL_KINDS,
    ):
        if not _owed(store, int(row["id"])):
            _passed(store, now, row, None)


def _begin_closing(store: Store, now: int, msg: sqlite3.Row) -> None:
    """The session ends by consent (D15): the step the owner's `close` makes."""
    if store.bus_state() != OPEN:
        return
    store.run("UPDATE bus SET state = ? WHERE id = 1", (CLOSING,))
    events.record(store, now, events.BUS_CLOSING, "bus")
    # Nothing that needs a vote can pass on a closing bus, so nothing waits for one.
    for row in store.all(
        "SELECT id FROM messages WHERE kind IN (?, ?) AND closed_ms IS NULL",
        messaging.PROPOSAL_KINDS,
    ):
        other = int(row["id"])
        _keep(store, other, reason="The bus is closing: the session is ending.")
        messaging.close(store, now, other, WITHDRAWN)
        events.record(store, now, events.PROPOSAL_WITHDRAWN, f"msg:{other}")
        _end_deadlines(store, other)
    messaging.notify(
        store,
        now,
        [int(m["id"]) for m in store.present_members()],
        "The session is ending: every member accepted the proposal to end it.\n"
        f"{msg['body']}\n"
        "Finish what is in hand and leave with a handoff.",
        about=f"msg:{int(msg['id'])}",
    )


# ---- leaving, and ending a session


def leave(store: Store, now: int, *, actor: sqlite3.Row, handoff: str) -> dict[str, Any]:
    """Depart at once, with a handoff that is required (plan section 8.6).

    Nobody's confirmation is needed (D09). A session's memory goes with it, so the
    note is the only thing left for whoever takes over.
    """
    handoff = handoff.strip()
    if not handoff:
        raise BadArgument("--handoff is required: the note left for whoever takes over")
    member_id = int(actor["id"])
    presence.record_busy_ended(store, now, store.member(member_id), cause="left")
    store.run(
        """
        UPDATE members
        SET state = ?, left_ms = ?, left_note = ?, away_until_ms = NULL, away_note = NULL
        WHERE id = ?
        """,
        (LEFT, now, handoff, member_id),
    )
    events.record(store, now, events.MEMBER_LEFT, f"member:{member_id}", member_id)
    others = [int(m["id"]) for m in store.present_members() if int(m["id"]) != member_id]
    messaging.notify(
        store,
        now,
        others,
        f"{actor['role']} left the bus.\nHandoff: {handoff}",
        about=f"member:{member_id}",
    )
    after_member_gone(store, now, member_id, note=handoff)
    return {"role": actor["role"], "state": LEFT, "handoff": handoff, "bus": store.bus_state()}


def end(store: Store, now: int, *, actor: sqlite3.Row, note: str) -> dict[str, Any]:
    """Propose to end the session (plan section 8.9)."""
    note = note.strip()
    if not note:
        raise BadArgument("--note is required: what makes the member propose to end the session")
    _require_open(store)
    # Every member on the bus votes, a member that is unreachable included: it owes
    # its vote until it returns (D27). The proposer is present, since it is making
    # this call, and votes like the others.
    voters = [int(m["id"]) for m in store.live_members()]
    msg_id = messaging.post(
        store,
        now,
        kind=END_PROPOSAL,
        body=f"{actor['role']} proposes to end the session.\nNote: {note}",
        recipient_ids=voters,
        data={"proposer": int(actor["id"])},
    )
    _start(store, now, msg_id, voters)
    return {"request": msg_id, "state": "pending"}


def _end_member(store: Store, now: int, member_id: int) -> None:
    """Nothing more is asked of a member that is gone, and nothing about it is left
    to the clock: its waits are ended and its inbox is closed. What it held of the
    bus, a hold on an ask or an answer it owed, is given back."""
    from agenthex.rules import messages

    messages.member_gone(store, now, member_id)
    pending.cancel(store, pending.MEMBER_QUIET, member_id)
    for probe in presence.open_probes(store, member_id):
        pending.cancel(store, pending.PROBE_EXPIRE, int(probe["id"]))
        messaging.close(store, now, int(probe["id"]))
    store.run(
        "UPDATE recipients SET withdrawn_ms = ? WHERE member_id = ? AND withdrawn_ms IS NULL",
        (now, member_id),
    )


def after_member_gone(store: Store, now: int, member_id: int, *, note: str | None = None) -> None:
    """What follows a member that has left, been ejected or given up what it held.

    Its deadlines are ended, a proposal that waited only for it no longer does, the
    packages it held go back to the bus, and a closing bus closes when nobody is
    left on it. `note` is the handoff it left, which becomes the final note of each
    package it held. Not for a member that was replaced: what it held passes to its
    successor instead of going back to the bus.
    """
    from agenthex.rules import packages

    _end_member(store, now, member_id)
    _settle_released(store, now)
    packages.member_gone(store, now, member_id, note=note)
    close_if_empty(store, now)


def close_if_empty(store: Store, now: int) -> bool:
    """Close a closing bus when nobody is left on it (plan section 5.4, I32). Returns
    whether it closed.

    On the bus is `present` or `unreachable`. Unreachable is reversible, and a closed
    bus is read-only: a member that came back to one could not even leave it. So an
    unreachable member keeps the bus in `closing` until it returns and leaves, or
    until the owner ejects it.
    """
    if store.bus_state() != CLOSING or store.live_members():
        return False
    store.run("UPDATE bus SET state = ?, closed_ms = ? WHERE id = 1", (CLOSED, now))
    events.record(store, now, events.BUS_CLOSED, "bus")
    return True


# ---- the deadline rules of a proposal


def _proposal(store: Store, msg_id: int) -> sqlite3.Row:
    """A proposal by its id, as this module has just made it or read it."""
    msg = store.message(msg_id)
    assert msg is not None
    return msg


def _open_proposal(store: Store, msg_id: int) -> sqlite3.Row | None:
    """The proposal, when it is still open. A settled one is not touched again."""
    msg = store.message(msg_id)
    if msg is None or msg["closed_ms"] is not None or msg["kind"] not in messaging.PROPOSAL_KINDS:
        return None
    return msg


@settling.rule(pending.VOTE_DUE)
def vote_due(store: Store, now: int, ref: str) -> None:
    """A vote is overdue: warn, once, the member that owes it (plan section 10)."""
    msg_id, _, member_id = ref.partition(":")
    msg = _open_proposal(store, int(msg_id))
    if msg is None or store.member(int(member_id)) is None:
        return
    if store.one(
        "SELECT 1 FROM receipts WHERE msg_id = ? AND member_id = ?", (int(msg_id), int(member_id))
    ) is not None:
        # It voted before the warning was due.
        return
    messaging.warn(
        store,
        now,
        int(member_id),
        f"Your vote is overdue on proposal {msg_id}, {_subject(store, msg)}.\n"
        f'Answer it with `vote {msg_id} --accept` or `vote {msg_id} --reject "reason"`.',
        about=f"msg:{msg_id}",
        warning="vote_overdue",
    )


@settling.rule(pending.VOTE_HARD_DUE)
def vote_hard_due(store: Store, now: int, ref: str) -> None:
    """Waiting is over: withdraw the proposal and tell those who dealt with it (plan
    section 9.5). It stays in the log, marked withdrawn."""
    msg = _open_proposal(store, int(ref))
    if msg is None:
        return
    msg_id = int(msg["id"])
    hard_due = clockmod.human(int(settingsmod.load(store)["vote_hard_due"]))
    _keep(
        store,
        msg_id,
        reason="The hard deadline passed: not every member that had to vote on it"
        f" had, within {hard_due}.",
    )
    messaging.close(store, now, msg_id, WITHDRAWN)
    events.record(store, now, events.PROPOSAL_WITHDRAWN, f"msg:{msg_id}")
    _end_deadlines(store, msg_id)
    # Those who never saw it are not told: there is nothing for them to unlearn. The
    # applicant of a join request reads it from `join --status` instead.
    messaging.notify(
        store,
        now,
        _readers(store, _to_tell(store, msg)),
        f"Proposal {msg_id}, {_subject(store, msg)}, was withdrawn: the hard deadline"
        " passed before every member had voted on it. The votes cast come to nothing.",
        about=f"msg:{msg_id}",
    )
