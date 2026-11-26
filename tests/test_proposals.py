"""Proposals: whose vote counts, what one rejection does, and what the deadlines do.

Plan sections 8.2 and 9. The lengths of the deadlines are settings, so every test
reads them from the bus instead of trusting the initial values.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

MINUTE = 60_000
# A promise no test here waits out: a member that makes it is never probed.
STEADY = "1d"
# A member meant to go unreachable. It is, two intervals after its last call.
BRIEF = "1m"


def profile(workspace: Path, role: str) -> Path:
    path = workspace / "applicant.profile.json"
    path.write_text(
        json.dumps(
            {
                "role": role,
                "platform": "codex",
                "characteristics": "writes and reads code",
                "responsibilities": "what it is asked",
                "poll_interval": STEADY,
            }
        ),
        encoding="utf-8",
    )
    return path


def ask(bus, role: str, path: Path) -> dict:
    return bus.call("join", "--as", role, "--profile", path, "--key", bus.key)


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
    return int(bus.sql("SELECT id FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)[0]["id"])


def state_of(bus, role: str) -> str:
    rows = bus.sql("SELECT state FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)
    return str(rows[0]["state"]) if rows else "not a member"


def bus_state(bus) -> str:
    return str(bus.sql("SELECT state FROM bus")[0]["state"])


def events(bus) -> list[str]:
    return [str(row["kind"]) for row in bus.sql("SELECT kind FROM events ORDER BY id")]


def vote_times(bus) -> tuple[int, int]:
    """When a missing vote is warned, and when waiting ends."""
    settings = bus.call("config")["settings"]
    return int(settings["vote_due"]["ms"]), int(settings["vote_hard_due"]["ms"])


def vote_hard_due_as_written(bus) -> str:
    return str(bus.call("config")["settings"]["vote_hard_due"]["for"])


def waiting_on(bus, request: int) -> list[dict]:
    """The deadlines of a proposal that are still open."""
    rows = bus.sql("SELECT * FROM pending WHERE settled_ms IS NULL ORDER BY id")
    return [row for row in rows if str(row["ref"]).split(":")[0] == str(request)]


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


def notices_about(bus, role: str, request: int) -> list[dict]:
    return [notice for notice in notices_to(bus, role) if notice["about"] == f"msg:{request}"]


def warnings(bus) -> list[tuple[int, str]]:
    """Every warning on the bus: which member it was sent to, and what it is about."""
    return [
        (int(row["member_id"]), str(row["about"]))
        for row in bus.sql(
            """
            SELECT r.member_id, m.about FROM messages m
            JOIN recipients r ON r.msg_id = m.id
            WHERE m.kind = 'warning' ORDER BY m.id
            """
        )
    ]


def gone_quiet(bus, interval_ms: int) -> None:
    """Let a member miss its promise: it is probed, and marked unreachable when it does not answer."""
    bus.tick(interval_ms + 1)
    bus.tick(interval_ms + 1)


# ---- what one vote does


def test_one_rejection_refuses_a_request_at_once_and_those_who_voted_are_told(bus, workspace):
    for role in ("planner", "coder", "writer"):
        bus.join(role, poll_interval=STEADY)
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]
    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")

    vote = bus.call("vote", "--as", "coder", "--msg-id", request, "--reject", "the bus is full")
    assert vote == {
        "ok": True,
        "msg_id": request,
        "role": "coder",
        "verdict": "reject",
        "reason": "the bus is full",
        "proposal": "refused",
    }
    row = request_row(bus, request)
    assert (row["outcome"], row["closed_ms"]) == ("refused", bus.clock.now())
    assert state_of(bus, "tester") == "not a member"
    assert waiting_on(bus, request) == []

    # The vote is the receipt (D25): one for each member that voted, and no other step.
    receipts = bus.sql(
        """
        SELECT x.role, a.verdict, a.note FROM receipts a JOIN members x ON x.id = a.member_id
        WHERE a.msg_id = ? ORDER BY x.id
        """,
        request,
    )
    assert receipts == [
        {"role": "planner", "verdict": "accept", "note": None},
        {"role": "coder", "verdict": "reject", "note": "the bus is full"},
    ]

    status = bus.call("join", "--status", request, "--key", bus.key)
    assert (status["state"], status["reason"], status["credential"]) == (
        "refused",
        "the bus is full",
        None,
    )

    told = (
        f"Proposal {request}, tester's request to join the bus, was refused."
        " coder rejected it.\nReason: the bus is full"
    )
    for voter in ("planner", "coder"):
        assert [n["body"] for n in notices_about(bus, voter, request)] == [told]
    assert notices_about(bus, "writer", request) == [], "who never dealt with it is not told (I06)"

    # Nothing about it is left to run: the member that never voted is not warned later.
    due, hard_due = vote_times(bus)
    assert bus.tick(hard_due) == 0
    assert events(bus).count("proposal.refused") == 1
    assert warnings(bus) == []


def test_a_missing_vote_waits_even_when_the_member_becomes_unreachable(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=BRIEF)
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]
    due, _ = vote_times(bus)

    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    assert request_row(bus, request)["outcome"] is None, "one vote of two passes nothing (D27)"

    gone_quiet(bus, MINUTE)
    assert state_of(bus, "coder") == "unreachable"
    assert request_row(bus, request)["outcome"] is None, "and nor does its absence (D29)"
    assert state_of(bus, "tester") == "not a member"

    assert bus.tick(due - 2 * (MINUTE + 1)) == 1, "time passes: the member is warned, and nothing more"
    assert warnings(bus) == [(member_id(bus, "coder"), f"msg:{request}")]
    assert request_row(bus, request)["outcome"] is None

    vote = bus.call("vote", "--as", "coder", "--msg-id", request, "--accept")
    assert vote["proposal"] == "passed", "it is back, and votes as usual"
    assert state_of(bus, "coder") == "present"
    assert bus.call("join", "--status", request, "--key", bus.key)["state"] == "accepted"
    assert waiting_on(bus, request) == []


def test_whose_votes_count_is_fixed_when_the_request_is_made(bus, two, workspace):
    first = ask(bus, "tester", profile(workspace, "tester"))["request"]
    second = ask(bus, "writer", profile(workspace, "writer"))["request"]
    assert asked(bus, first) == ["planner", "coder"]
    assert asked(bus, second) == ["planner", "coder"], "an applicant is not a member yet"

    bus.call("vote", "--as", "planner", "--msg-id", first, "--accept")
    bus.call("vote", "--as", "coder", "--msg-id", first, "--accept")
    assert state_of(bus, "tester") == "present"

    bus.call("vote", "--as", "coder", "--msg-id", second, "--accept")
    assert request_row(bus, second)["outcome"] is None
    bus.call("vote", "--as", "planner", "--msg-id", second, "--accept")
    assert request_row(bus, second)["outcome"] == "passed", "and it is not asked about the later one"
    assert state_of(bus, "writer") == "present"


def test_two_requests_for_one_role_admit_one_member(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    path = profile(workspace, "coder")
    first = ask(bus, "coder", path)["request"]
    second = ask(bus, "coder", path)["request"]

    bus.call("vote", "--as", "planner", "--msg-id", second, "--accept")
    assert bus.call("join", "--status", second, "--key", bus.key)["state"] == "accepted"

    vote = bus.call("vote", "--as", "planner", "--msg-id", first, "--accept")
    assert vote["proposal"] == "refused", "the vote took time, and the role was taken meanwhile"
    status = bus.call("join", "--status", first, "--key", bus.key)
    assert status["state"] == "refused"
    assert status["reason"] == "The role 'coder' is no longer free."
    assert status["credential"] is None
    assert bus.sql("SELECT COUNT(*) AS n FROM members WHERE role = 'coder'")[0]["n"] == 1
    [notice] = notices_about(bus, "planner", first)
    assert notice["body"] == (
        f"Proposal {first}, coder's request to join the bus, was refused.\n"
        "Reason: The role 'coder' is no longer free."
    )


# ---- the deadlines of a proposal


def test_a_member_that_owes_a_vote_is_warned_once_when_it_is_due(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=STEADY)
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]
    due, hard_due = vote_times(bus)
    row = request_row(bus, request)
    assert (row["due_ms"] - row["created_ms"], row["hard_due_ms"] - row["created_ms"]) == (due, hard_due)

    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    coder = member_id(bus, "coder")
    assert bus.tick(due - 1) == 0
    assert warnings(bus) == []

    assert bus.tick(1) == 1, "the member that has not voted is warned; the one that voted is not"
    assert warnings(bus) == [(coder, f"msg:{request}")]
    body = bus.sql("SELECT body FROM messages WHERE kind = 'warning'")[0]["body"]
    assert body == (
        f"Your vote is overdue on proposal {request}, tester's request to join the bus.\n"
        f'Answer it with `vote {request} --accept` or `vote {request} --reject "reason"`.'
    )
    assert events(bus).count("warning.issued") == 1

    # Not again while it lasts. The hard deadline is what ends the waiting (D50).
    assert bus.tick(hard_due - due - 1) == 0
    assert warnings(bus) == [(coder, f"msg:{request}")]
    assert request_row(bus, request)["outcome"] is None


def test_the_deadlines_of_a_proposal_are_the_settings_in_force_when_it_is_made(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=STEADY)
    slow = ask(bus, "slow", profile(workspace, "slow"))["request"]
    bus.call("config", "set", "vote_due", "1m")
    bus.call("config", "set", "vote_hard_due", "3m")
    fast = ask(bus, "fast", profile(workspace, "fast"))["request"]

    row = request_row(bus, fast)
    assert (row["due_ms"] - row["created_ms"], row["hard_due_ms"] - row["created_ms"]) == (MINUTE, 3 * MINUTE)
    bus.tick(MINUTE)
    assert warnings(bus) == [(1, f"msg:{fast}"), (2, f"msg:{fast}")]
    assert waiting_on(bus, slow) and request_row(bus, slow)["outcome"] is None

    assert bus.tick(2 * MINUTE) == 1
    assert request_row(bus, fast)["outcome"] == "withdrawn"
    assert request_row(bus, slow)["outcome"] is None, "and the request made before the change waits as it was"


def test_a_proposal_nobody_settles_is_withdrawn_at_its_hard_deadline(bus, workspace):
    for role in ("planner", "coder", "writer"):
        bus.join(role, poll_interval=STEADY)
    mark = len(events(bus))
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]
    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    bus.call("vote", "--as", "writer", "--msg-id", request, "--accept")
    _, hard_due = vote_times(bus)
    before = int(bus.sql("SELECT MAX(id) AS id FROM messages")[0]["id"])

    # The clock runs past both deadlines at once: each rule runs once, the warning first.
    assert bus.tick(hard_due) == 2
    warning, notice = bus.sql("SELECT * FROM messages WHERE id > ? ORDER BY id", before)
    assert (warning["kind"], notice["kind"]) == ("warning", "notice")
    assert (warning["about"], notice["about"]) == (f"msg:{request}", f"msg:{request}")

    row = request_row(bus, request)
    assert (row["outcome"], row["closed_ms"]) == ("withdrawn", bus.clock.now())
    assert state_of(bus, "tester") == "not a member"
    assert waiting_on(bus, request) == [], "nothing about it is left to run"

    # Those who dealt with it are told. The member that never did is not (D30).
    told = (
        f"Proposal {request}, tester's request to join the bus, was withdrawn: the hard deadline"
        " passed before every member had voted on it. The votes cast come to nothing."
    )
    for voter in ("planner", "writer"):
        assert [n["body"] for n in notices_about(bus, voter, request)] == [told]
    assert notices_about(bus, "coder", request) == []

    # It stays in the log, marked withdrawn, with the votes that came to nothing.
    logged = {m["msg_id"]: m for m in bus.call("log")["messages"]}
    assert logged[request]["outcome"] == "withdrawn"
    verdicts = {role: ack["verdict"] for role, ack in logged[request]["acks"].items()}
    assert verdicts == {"planner": "accept", "writer": "accept"}

    status = bus.call("join", "--status", request, "--key", bus.key)
    assert status["state"] == "withdrawn"
    assert status["reason"] == (
        "The hard deadline passed: not every member that had to vote on it had,"
        f" within {vote_hard_due_as_written(bus)}."
    )
    assert status["credential"] is None
    assert events(bus).count("proposal.withdrawn") == 1
    assert "proposal.passed" not in events(bus)[mark:], "the applicant was never admitted"

    # A deadline that no longer means anything does nothing, and a settled proposal gets no vote.
    assert bus.tick(hard_due) == 0
    error = refused(bus, "vote", "--as", "coder", "--msg-id", request, "--accept")
    assert (error["code"], error["details"]["outcome"]) == ("proposal_settled", "withdrawn")
    assert events(bus).count("proposal.withdrawn") == 1

    again = ask(bus, "tester", profile(workspace, "tester"))
    assert again["state"] == "pending", "the applicant may ask again"


# ---- ending the session is a proposal too


def test_an_end_proposal_goes_to_every_present_member_and_needs_every_vote(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=STEADY)

    proposal = bus.call("end", "--as", "planner", "--note", "the release is out")
    request = int(proposal["request"])
    assert proposal["state"] == "pending"
    row = request_row(bus, request)
    assert row["kind"] == "end-proposal"
    assert row["sender_member_id"] is None, "the System sends it"
    assert row["body"] == "planner proposes to end the session.\nNote: the release is out"
    assert json.loads(row["data"]) == {"proposer": member_id(bus, "planner")}
    assert asked(bus, request) == ["planner", "coder"], "the proposer votes like the others"

    first = bus.call("vote", "--as", "coder", "--msg-id", request, "--accept")
    assert first["proposal"] == "open"
    assert bus_state(bus) == "open"
    last = bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    assert last["proposal"] == "passed"
    assert bus_state(bus) == "closing"
    assert events(bus)[-3:-1] == ["proposal.passed", "bus.closing"]
    assert waiting_on(bus, request) == []

    for member in ("planner", "coder"):
        assert notices_to(bus, member)[-1]["body"] == (
            "The session is ending: every member accepted the proposal to end it.\n"
            "planner proposes to end the session.\n"
            "Note: the release is out\n"
            "Finish what is in hand and leave with a handoff."
        )


def test_one_rejection_refuses_an_end_proposal_and_the_session_goes_on(bus, two):
    request = bus.call("end", "--as", "planner", "--note", "the release is out")["request"]
    vote = bus.call("vote", "--as", "coder", "--msg-id", request, "--reject", "the parser still fails")
    assert vote["proposal"] == "refused"
    assert request_row(bus, request)["outcome"] == "refused"
    assert bus_state(bus) == "open"
    [notice] = notices_about(bus, "planner", request)
    assert notice["body"] == (
        f"Proposal {request}, planner's proposal to end the session, was refused."
        " coder rejected it.\nReason: the parser still fails"
    )

    # It was a question and not a decision (D28): anyone may ask again, and a member
    # that has had enough may simply leave.
    again = bus.call("end", "--as", "coder", "--note", "then let us stop for today")
    assert asked(bus, again["request"]) == ["planner", "coder"]
    bus.call("leave", "--as", "planner", "--handoff", "back tomorrow")
    assert bus_state(bus) == "open", "one member leaving is not the end of the session"


@pytest.mark.parametrize("proposer_votes", [False, True])
def test_an_end_proposal_nobody_settles_is_withdrawn_and_whoever_dealt_with_it_is_told(
    bus, workspace, proposer_votes
):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=STEADY)
    request = bus.call("end", "--as", "planner", "--note", "the release is out")["request"]
    if proposer_votes:
        bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    _, hard_due = vote_times(bus)

    bus.tick(hard_due)
    assert request_row(bus, request)["outcome"] == "withdrawn"
    assert bus_state(bus) == "open", "a withdrawn proposal ends nothing"
    # The proposer is told, once, whether or not it is among those who voted.
    [notice] = notices_about(bus, "planner", request)
    assert notice["body"] == (
        f"Proposal {request}, planner's proposal to end the session, was withdrawn: the hard"
        " deadline passed before every member had voted on it. The votes cast come to nothing."
    )
    assert notices_about(bus, "coder", request) == [], "it never dealt with the proposal"


def test_an_end_proposal_says_what_makes_the_member_ask(bus, two):
    for note in ("", "   "):
        error = refused(bus, "end", "--as", "planner", "--note", note)
        assert error["code"] == "invalid_argument"
    assert bus.sql("SELECT * FROM messages WHERE kind = 'end-proposal'") == []
    assert bus_state(bus) == "open"
