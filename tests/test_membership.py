"""Joining: the profile, the key, whose vote counts, and taking over a member (plan section 8).

Every test drives the bus the way an agent does, one command at a time, and moves the
clock only with `tick`. A member that should stay present for a whole test promises
an interval no test waits out; one that should go unreachable promises a short one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agenthex import identity

MINUTE = 60_000
# A promise no test here waits out: a member that makes it is never probed.
STEADY = "1d"
# A member meant to go unreachable. It is, two intervals after its last call.
BRIEF = "1m"

WHOLE = {
    "role": "coder",
    "platform": "codex",
    "characteristics": "writes and reads code",
    "responsibilities": "what it is asked",
    "poll_interval": "5m",
}


def write(workspace: Path, fields: dict[str, Any]) -> Path:
    path = workspace / "applicant.profile.json"
    path.write_text(json.dumps(fields), encoding="utf-8")
    return path


def profile(workspace: Path, role: str, **fields: Any) -> Path:
    """A whole profile for `role`. The other fields are what a test is about."""
    return write(workspace, {**WHOLE, "role": role, "poll_interval": STEADY, **fields})


def ask(bus, role: str, path: Path, *flags: Any, key: str | None = None) -> dict:
    """A request to join, as an agent makes it."""
    return bus.call("join", "--as", role, "--profile", path, "--key", key or bus.key, *flags)


def refused(bus, *args: Any) -> dict:
    """The error of a command that has to fail."""
    return bus.call(*args, ok=False)["error"]


def request_row(bus, request: int) -> dict:
    return bus.sql("SELECT * FROM messages WHERE id = ?", request)[0]


def asked(bus, request: int) -> list[str]:
    """The roles of the members a proposal was addressed to."""
    return [
        str(row["role"])
        for row in bus.sql(
            """
            SELECT m.role FROM recipients r JOIN members m ON m.id = r.member_id
            WHERE r.msg_id = ? ORDER BY m.id
            """,
            request,
        )
    ]


def member_id(bus, role: str) -> int:
    """The member of this role that is on the bus now, when a role was taken over."""
    return int(bus.sql("SELECT id FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)[0]["id"])


def state_of(bus, role: str) -> str:
    rows = bus.sql("SELECT state FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)
    return str(rows[0]["state"]) if rows else "not a member"


def roster(bus, role: str) -> list[str]:
    return [str(m["role"]) for m in bus.call("roster", "--as", role)["members"]]


def events(bus) -> list[str]:
    return [str(row["kind"]) for row in bus.sql("SELECT kind FROM events ORDER BY id")]


def notices_to(bus, role: str) -> list[dict]:
    """The notices from the System that were sent to a member, oldest first."""
    return bus.sql(
        """
        SELECT m.* FROM messages m
        JOIN recipients r ON r.msg_id = m.id
        JOIN members x ON x.id = r.member_id
        WHERE m.kind = 'notice' AND x.role = ?
        ORDER BY m.id
        """,
        role,
    )


def warnings_to(bus, member: int) -> list[dict]:
    return bus.sql(
        """
        SELECT m.* FROM messages m
        JOIN recipients r ON r.msg_id = m.id
        WHERE m.kind = 'warning' AND r.member_id = ?
        ORDER BY m.id
        """,
        member,
    )


def open_refs(bus) -> set[str]:
    """What the clock is still waiting for: the refs of every open deadline."""
    return {str(row["ref"]) for row in bus.sql("SELECT ref FROM pending WHERE settled_ms IS NULL")}


def gone_quiet(bus, interval_ms: int) -> None:
    """Let a member miss its promise: it is probed, and marked unreachable when it does not answer."""
    bus.tick(interval_ms + 1)
    bus.tick(interval_ms + 1)


# ---- joining


def test_the_first_member_needs_no_vote_and_gets_its_credential_once(bus, workspace):
    request = ask(bus, "planner", profile(workspace, "planner"))

    assert request["state"] == "accepted"
    assert request["role"] == "planner"
    row = request_row(bus, request["request"])
    assert row["kind"] == "join-request"
    assert row["sender_member_id"] is None, "the System sends it"
    assert row["outcome"] == "passed"
    assert asked(bus, request["request"]) == [], "nobody was asked"

    first = bus.call("join", "--status", request["request"], "--key", bus.key)
    token = first["credential"]
    assert first["state"] == "accepted"
    assert first["reason"] is None
    assert token
    member = bus.sql("SELECT * FROM members")[0]
    assert member["state"] == "present"
    assert member["last_seen_ms"] == bus.clock.now()
    assert member["admitted_ms"] == bus.clock.now()
    assert member["credential_hash"] == identity.token_hash(token), "the bus keeps only the hash"
    assert identity.read_credential(bus.dir, "planner") == token, "the token, under the role"

    for _ in range(2):
        again = bus.call("join", "--status", request["request"], "--key", bus.key)
        assert again["credential"] is None
    assert roster(bus, "planner") == ["planner"], "and the credential opens the bus"
    assert events(bus) == ["bus.created", "message.sent", "proposal.passed", "member.admitted"]


def test_the_second_member_needs_the_vote_of_the_first_and_the_third_needs_both(bus, workspace):
    bus.join("planner", poll_interval=STEADY)

    coder = ask(bus, "coder", profile(workspace, "coder"))
    assert coder["state"] == "pending"
    assert asked(bus, coder["request"]) == ["planner"]
    assert roster(bus, "planner") == ["planner"], "nobody is a member before the vote"
    vote = bus.call("vote", "--as", "planner", "--msg-id", coder["request"], "--accept")
    assert vote["proposal"] == "passed"
    assert bus.call("join", "--status", coder["request"], "--key", bus.key)["state"] == "accepted"

    tester = ask(bus, "tester", profile(workspace, "tester"))
    assert tester["state"] == "pending"
    assert asked(bus, tester["request"]) == ["planner", "coder"]
    first = bus.call("vote", "--as", "planner", "--msg-id", tester["request"], "--accept")
    assert first["proposal"] == "open"
    assert state_of(bus, "tester") == "not a member"
    second = bus.call("vote", "--as", "coder", "--msg-id", tester["request"], "--accept")
    assert second["proposal"] == "passed"
    assert bus.call("join", "--status", tester["request"], "--key", bus.key)["state"] == "accepted"
    assert roster(bus, "tester") == ["planner", "coder", "tester"]


def test_a_request_says_who_asks_and_what_it_promises(bus, two, workspace):
    request = ask(
        bus,
        "writer",
        profile(
            workspace,
            "writer",
            platform="zcode",
            characteristics="rewrites prose",
            responsibilities="the README",
            poll_interval="90s",
        ),
    )["request"]
    row = request_row(bus, request)
    assert row["body"].splitlines() == [
        "writer asks to join the bus.",
        "Platform: zcode",
        "Characteristics: rewrites prose",
        "Responsibilities: the README",
        "Checks its inbox at least every 1m30s.",
    ]
    # The structured profile is AgentHex's own, kept for admission and not shown (D25).
    assert json.loads(row["data"]) == {
        "role": "writer",
        "profile": {
            "role": "writer",
            "platform": "zcode",
            "characteristics": "rewrites prose",
            "responsibilities": "the README",
            "poll_interval_ms": 90_000,
        },
        "succeed": None,
    }


def test_the_roster_shows_who_is_on_the_bus_with_their_profiles(bus, two):
    members = bus.call("roster", "--as", "coder")["members"]
    assert [m["role"] for m in members] == ["planner", "coder"]
    assert [m["state"] for m in members] == ["present", "present"]
    assert members[1]["platform"] == "codex"
    assert members[1]["responsibilities"] == "what it is asked"
    assert members[1]["poll_interval_ms"] == 5 * MINUTE


def test_the_members_are_told_who_joined_and_what_it_promises(bus, two):
    req_id = bus.join(
        "writer",
        platform="zcode",
        characteristics="rewrites prose",
        responsibilities="the README",
        poll_interval="90s",
    )["request"]
    # The full profile is in the join-request; the admission notice is concise (D81).
    req_body = bus.sql("SELECT body FROM messages WHERE id = ?", req_id)[0]["body"]
    assert req_body.splitlines() == [
        "writer asks to join the bus.",
        "Platform: zcode",
        "Characteristics: rewrites prose",
        "Responsibilities: the README",
        "Checks its inbox at least every 1m30s.",
    ]
    for member in ("planner", "coder"):
        assert notices_to(bus, member)[-1]["body"] == "writer joined the bus."
    assert notices_to(bus, "writer") == [], "a member is not told about itself"


# ---- the key and the role


def test_the_key_has_to_open_the_bus(bus, workspace):
    path = profile(workspace, "planner")
    for args in (
        ("join", "--as", "planner", "--profile", path, "--key", "not the key"),
        ("join", "--status", "1", "--key", "not the key"),
    ):
        assert refused(bus, *args)["code"] == "bad_key"
    assert bus.sql("SELECT * FROM members") == []
    assert bus.sql("SELECT * FROM messages") == []


def test_a_key_that_was_rotated_no_longer_opens_the_bus(bus, two, workspace):
    path = profile(workspace, "writer")
    new_key = bus.call("key", "rotate")["key"]

    error = refused(bus, "join", "--as", "writer", "--profile", path, "--key", bus.key)
    assert error["code"] == "bad_key"
    request = ask(bus, "writer", path, key=new_key)
    assert request["state"] == "pending", "the new key opens the bus"
    assert roster(bus, "planner") == ["planner", "coder"], "and admitted members keep working (D04)"


def test_a_role_in_use_is_refused_in_every_spelling_of_its_case(bus, two, workspace):
    before = len(bus.sql("SELECT * FROM messages"))
    for spelling in ("coder", "CODER", "Coder", "cOdEr"):
        error = refused(
            bus, "join", "--as", spelling, "--profile", profile(workspace, spelling), "--key", bus.key
        )
        assert error["code"] == "role_taken"
        assert error["details"] == {"role": spelling, "holder": "coder", "state": "present"}
    assert len(bus.sql("SELECT * FROM messages")) == before, "no request was made"
    assert roster(bus, "planner") == ["planner", "coder"]


def test_the_role_of_an_unreachable_member_is_still_taken(bus, workspace):
    bus.join("planner", poll_interval=BRIEF)
    gone_quiet(bus, MINUTE)
    assert state_of(bus, "planner") == "unreachable"

    error = refused(
        bus, "join", "--as", "PLANNER", "--profile", profile(workspace, "PLANNER"), "--key", bus.key
    )
    assert error["code"] == "role_taken"
    assert error["details"]["state"] == "unreachable"


def test_the_role_of_a_member_that_left_is_free_again(bus, two, workspace):
    bus.call("leave", "--as", "coder", "--handoff", "done with the parser")

    request = ask(bus, "coder", profile(workspace, "coder"))
    assert request["state"] == "pending", "planner is present and has to vote"


def test_a_role_that_cannot_be_a_name_is_refused(bus, workspace):
    for role in ("bad role", "-coder", "coder!", "c" * 65, ""):
        error = refused(bus, f"--as={role}", "--profile", profile(workspace, role), "--key", bus.key)
        assert error["code"] == "invalid_argument", role
    assert bus.sql("SELECT * FROM members") == []
    assert bus.sql("SELECT * FROM messages") == []


def test_nobody_takes_the_name_of_the_system(bus, workspace):
    for spelling in ("System", "system", "SYSTEM", "SysTem"):
        error = refused(
            bus, "join", "--as", spelling, "--profile", profile(workspace, spelling), "--key", bus.key
        )
        assert error["code"] == "invalid_argument"
    assert bus.sql("SELECT * FROM members") == []


# ---- the profile


def test_a_profile_has_to_say_everything_the_bus_needs(bus, workspace):
    for field in ("platform", "characteristics", "responsibilities", "poll_interval"):
        partial = {name: value for name, value in WHOLE.items() if name != field}
        error = refused(bus, "join", "--as", "coder", "--profile", write(workspace, partial), "--key", bus.key)
        assert error["code"] == "invalid_argument", field
        assert error["details"]["field"] == field

    for field, value in (
        ("platform", "  "),
        ("platform", ["codex"]),
        ("characteristics", ""),
        ("responsibilities", None),
        ("poll_interval", "soon"),
        ("poll_interval", 0),
        ("poll_interval", -300_000),
        ("poll_interval", "300000"),
        ("poll_interval", True),
        ("poll_interval", None),
    ):
        error = refused(
            bus, "join", "--as", "coder", "--profile", write(workspace, {**WHOLE, field: value}), "--key", bus.key
        )
        assert error["code"] == "invalid_argument", (field, value)
        assert error["details"]["field"] == field

    other = refused(
        bus, "join", "--as", "coder", "--profile", write(workspace, {**WHOLE, "role": "planner"}), "--key", bus.key
    )
    assert other["code"] == "invalid_argument", "the profile and the command name one role"
    assert bus.sql("SELECT * FROM members") == []
    assert bus.sql("SELECT * FROM messages") == []


@pytest.mark.parametrize(
    ("given", "ms"), [("5m", 300_000), (" 90s ", 90_000), ("2500ms", 2_500), (90_000, 90_000), (2500.0, 2_500)]
)
def test_the_interval_is_a_duration_or_a_number_of_milliseconds(bus, workspace, given, ms):
    request = ask(bus, "coder", write(workspace, {**WHOLE, "poll_interval": given}))
    assert request["state"] == "accepted"
    assert bus.sql("SELECT poll_interval_ms FROM members")[0]["poll_interval_ms"] == ms


def test_the_role_in_the_profile_may_be_left_out_and_its_case_does_not_matter(bus, workspace):
    without = {name: value for name, value in WHOLE.items() if name != "role"}
    assert ask(bus, "coder", write(workspace, without))["state"] == "accepted"
    assert bus.sql("SELECT role FROM members")[0]["role"] == "coder"

    # The member already on the bus still has to vote; the case of the profile is no refusal.
    request = ask(bus, "planner", write(workspace, {**WHOLE, "role": "PLANNER"}))
    assert request["state"] == "pending"
    bus.call("vote", "--as", "coder", "--msg-id", request["request"], "--accept")
    assert bus.sql("SELECT role FROM members ORDER BY id") == [{"role": "coder"}, {"role": "planner"}]


# ---- who may vote, and how often


def test_a_vote_comes_from_a_member_that_was_asked_once_on_an_open_proposal(bus, two, workspace):
    waiting = ask(bus, "tester", profile(workspace, "tester"))["request"]
    bus.join("writer", poll_interval=STEADY)
    error = refused(bus, "vote", "--as", "writer", "--msg-id", waiting, "--accept")
    assert error["code"] == "not_a_recipient", "a member admitted later was not asked (D27)"

    notice = bus.sql("SELECT id FROM messages WHERE kind = 'notice' LIMIT 1")[0]["id"]
    for msg_id in (notice, 10_000):
        error = refused(bus, "vote", "--as", "planner", "--msg-id", msg_id, "--accept")
        assert error["code"] == "not_a_proposal"

    bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    for verdict in (("--accept",), ("--reject", "changed my mind")):
        error = refused(bus, "vote", "--as", "planner", "--msg-id", waiting, *verdict)
        assert error["code"] == "already_voted"
    bus.call("vote", "--as", "coder", "--msg-id", waiting, "--accept")
    assert state_of(bus, "tester") == "present"

    settled = ask(bus, "late", profile(workspace, "late"))["request"]
    bus.call("vote", "--as", "planner", "--msg-id", settled, "--reject", "the bus is full")
    for voter in ("coder", "writer", "tester"):
        error = refused(bus, "vote", "--as", voter, "--msg-id", settled, "--accept")
        assert error["code"] == "proposal_settled"
        assert error["details"]["outcome"] == "refused"


def test_a_rejection_says_why(bus, two, workspace):
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]

    error = refused(bus, "vote", "--as", "planner", "--msg-id", request, "--reject", "   ")
    assert error["code"] == "invalid_argument"
    assert request_row(bus, request)["outcome"] is None
    assert bus.sql("SELECT * FROM receipts WHERE msg_id = ?", request) == []


# ---- taking over an unreachable member (D11, D29)


def test_an_unreachable_member_is_succeeded_by_a_new_session_under_its_role(bus, workspace):
    old_token = bus.join("planner", poll_interval=BRIEF)["credential"]
    bus.join("coder", poll_interval=STEADY)
    predecessor = member_id(bus, "planner")
    gone_quiet(bus, MINUTE)
    assert state_of(bus, "planner") == "unreachable"

    error = refused(
        bus,
        "join",
        "--as",
        "coder",
        "--profile",
        profile(workspace, "coder"),
        "--key",
        bus.key,
        "--succeed",
        "CODER",
    )
    assert error["code"] == "not_unreachable", "a member that is present keeps its seat"

    new = bus.join("planner", poll_interval=STEADY, succeed="planner")
    assert new["state"] == "accepted"
    assert asked(bus, new["request"]) == ["coder"], "a member does not vote on its own succession"

    successor = member_id(bus, "planner")
    assert successor != predecessor
    old = bus.sql("SELECT * FROM members WHERE id = ?", predecessor)[0]
    assert old["state"] == "replaced"
    assert old["credential_hash"] == identity.token_hash(old_token)
    taken = bus.sql("SELECT replaced_member_id FROM members WHERE id = ?", successor)[0]
    assert taken["replaced_member_id"] == predecessor
    assert sorted(roster(bus, "coder")) == ["coder", "planner"], "one seat, not two"
    assert events(bus).count("member.replaced") == 1

    # The session that was replaced still holds its token. It opens nothing.
    identity.save_credential(bus.dir, "planner", old_token)
    assert refused(bus, "roster", "--as", "planner")["code"] == "credential_revoked"
    identity.save_credential(bus.dir, "planner", new["credential"])
    assert sorted(roster(bus, "planner")) == ["coder", "planner"], "and the successor's opens it"


def test_succeed_names_an_unreachable_member_whose_role_is_joined_under(bus, workspace):
    path = profile(workspace, "coder")
    bus.join("planner", poll_interval=STEADY)

    def taking_the_place_of(member: str, path: Path) -> dict:
        """A join under `member`'s own role that asks to succeed it."""
        return refused(
            bus, "join", "--as", member, "--profile", path, "--key", bus.key, "--succeed", member
        )

    error = taking_the_place_of("nobody", profile(workspace, "nobody"))
    assert error["code"] == "unknown_role"
    error = taking_the_place_of("planner", profile(workspace, "planner"))
    assert error["code"] == "not_unreachable", "a member that is present keeps its seat"
    assert error["details"]["state"] == "present"

    bus.call("leave", "--as", "planner", "--handoff", "off for today")
    error = taking_the_place_of("planner", profile(workspace, "planner"))
    assert error["code"] == "not_unreachable", "a member that left has no place to take"
    assert error["details"]["state"] == "left"

    bus.join("ghost", poll_interval=BRIEF)
    gone_quiet(bus, MINUTE)
    error = refused(bus, "join", "--as", "coder", "--profile", path, "--key", bus.key, "--succeed", "ghost")
    assert error["code"] == "invalid_argument", "a place is taken by joining under its role (D11)"
    assert state_of(bus, "coder") == "not a member"


def test_the_only_member_of_a_bus_is_succeeded_without_a_vote(bus, workspace):
    bus.join("planner", poll_interval=BRIEF)
    gone_quiet(bus, MINUTE)

    new = bus.join("planner", poll_interval=STEADY, succeed="planner")
    assert new["state"] == "accepted"
    assert asked(bus, new["request"]) == []
    assert bus.sql("SELECT state FROM members ORDER BY id") == [{"state": "replaced"}, {"state": "present"}]


def test_a_member_that_came_back_is_not_replaced_behind_its_back(bus, workspace):
    bus.join("planner", poll_interval=BRIEF)
    bus.join("coder", poll_interval=STEADY)
    gone_quiet(bus, MINUTE)
    request = ask(bus, "planner", profile(workspace, "planner"), "--succeed", "planner")
    assert request["state"] == "pending"

    # The predecessor is alive again. The file still holds its token: the successor
    # is not admitted, and never wrote its own there.
    bus.call("roster", "--as", "planner")
    assert state_of(bus, "planner") == "present"
    vote = bus.call("vote", "--as", "coder", "--msg-id", request["request"], "--accept")
    assert vote["proposal"] == "refused"
    status = bus.call("join", "--status", request["request"], "--key", bus.key)
    assert status["state"] == "refused"
    assert "no longer unreachable" in status["reason"]
    assert status["credential"] is None
    assert bus.sql("SELECT COUNT(*) AS n FROM members WHERE role = 'planner'")[0]["n"] == 1
    assert state_of(bus, "planner") == "present"
    assert "member.replaced" not in events(bus)


def test_the_successor_owes_the_votes_the_predecessor_owed(bus, workspace):
    bus.join("planner", poll_interval=BRIEF)
    bus.join("coder", poll_interval=STEADY)
    waiting = ask(bus, "writer", profile(workspace, "writer"))["request"]
    predecessor = member_id(bus, "planner")
    gone_quiet(bus, MINUTE)

    new = bus.join("planner", poll_interval=STEADY, succeed="planner")
    successor = member_id(bus, "planner")

    assert asked(bus, waiting) == ["planner", "coder", "planner"], "addressed to the successor too"
    row = bus.sql(
        "SELECT withdrawn_ms FROM recipients WHERE msg_id = ? AND member_id = ?", waiting, successor
    )[0]
    assert row["withdrawn_ms"] is None

    # Its own deadline, counted from now; and nothing of the predecessor's is left.
    due = bus.sql(
        "SELECT due_ms FROM pending WHERE rule = 'vote.due' AND settled_ms IS NULL AND ref = ?",
        f"{waiting}:{successor}",
    )
    assert [r["due_ms"] for r in due] == [bus.clock.now() + 10 * MINUTE]
    probes = [
        str(r["msg_id"])
        for r in bus.sql(
            """
            SELECT r.msg_id FROM recipients r JOIN messages m ON m.id = r.msg_id
            WHERE r.member_id = ? AND m.kind = 'probe'
            """,
            predecessor,
        )
    ]
    assert probes, "the predecessor was probed before it was marked unreachable"
    assert not open_refs(bus) & {str(predecessor), f"{waiting}:{predecessor}", *probes}
    assert bus.sql(
        "SELECT * FROM recipients WHERE member_id = ? AND withdrawn_ms IS NULL", predecessor
    ) == [], "its inbox is closed"

    first = bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    assert first["proposal"] == "open", "coder still owes its own vote"
    assert bus.call("vote", "--as", "coder", "--msg-id", waiting, "--accept")["proposal"] == "passed"
    assert bus.call("join", "--status", waiting, "--key", bus.key)["state"] == "accepted"


def test_the_successor_is_warned_on_its_own_clock(bus, workspace):
    bus.join("planner", poll_interval=BRIEF)
    bus.join("coder", poll_interval=STEADY)
    waiting = ask(bus, "writer", profile(workspace, "writer"))["request"]
    gone_quiet(bus, MINUTE)
    predecessor = member_id(bus, "planner")
    bus.join("planner", poll_interval=STEADY, succeed="planner")
    successor = member_id(bus, "planner")

    # The deadline the predecessor had was counted from the request, and ended with it.
    assert bus.tick(10 * MINUTE - (2 * MINUTE + 2)) == 1, "only the vote coder has owed since then"
    assert [w["about"] for w in warnings_to(bus, member_id(bus, "coder"))] == [f"msg:{waiting}"]
    assert warnings_to(bus, predecessor) == []
    assert warnings_to(bus, successor) == []

    # The successor is warned a whole `vote_due` after it took the seat.
    assert bus.tick(2 * MINUTE + 2) == 1
    assert [w["about"] for w in warnings_to(bus, successor)] == [f"msg:{waiting}"]
    assert warnings_to(bus, predecessor) == []
