"""Leaving, ending a session, and the owner's removal (plan sections 8.6, 8.9 and 8.10).

A closing bus becomes closed when nobody is left on it, and on the bus is `present`
or `unreachable` (I32): a member that is unreachable keeps the bus in `closing` until
it comes back and leaves, or until the owner ejects it.
"""

from __future__ import annotations

import json
from pathlib import Path

from agenthex.rules import members
from agenthex.store import Store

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


def refused(bus, *args) -> dict:
    """The error of a command that has to fail."""
    return bus.call(*args, ok=False)["error"]


def member_id(bus, role: str) -> int:
    return int(bus.sql("SELECT id FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)[0]["id"])


def state_of(bus, role: str) -> str:
    rows = bus.sql("SELECT state FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", role)
    return str(rows[0]["state"]) if rows else "not a member"


def bus_state(bus) -> str:
    return str(bus.sql("SELECT state FROM bus")[0]["state"])


def events(bus) -> list[str]:
    return [str(row["kind"]) for row in bus.sql("SELECT kind FROM events ORDER BY id")]


def asked(bus, request: int) -> list[str]:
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


def open_refs(bus) -> set[str]:
    """What the clock is still waiting for: the refs of every open deadline."""
    return {str(row["ref"]) for row in bus.sql("SELECT ref FROM pending WHERE settled_ms IS NULL")}


def gone_quiet(bus, interval_ms: int) -> None:
    """Let a member miss its promise: it is probed, and marked unreachable when it does not answer."""
    bus.tick(interval_ms + 1)
    bus.tick(interval_ms + 1)


def end_the_session(bus) -> int:
    """A proposal to end the session that every member accepts."""
    request = int(bus.call("end", "--as", "planner", "--note", "the release is out")["request"])
    for role in ("coder", "planner"):
        bus.call("vote", "--as", role, "--msg-id", request, "--accept")
    return request


# ---- leaving


def test_leaving_takes_effect_at_once(bus, workspace):
    for role in ("planner", "coder"):
        bus.join(role, poll_interval=STEADY)
    coder = member_id(bus, "coder")
    proposals = len(bus.sql("SELECT * FROM messages WHERE kind IN ('join-request', 'end-proposal')"))

    left = bus.call("leave", "--as", "coder", "--handoff", "the parser is half done; see parser.py")
    assert left == {
        "ok": True,
        "role": "coder",
        "state": "left",
        "handoff": "the parser is half done; see parser.py",
        "bus": "open",
    }
    row = bus.sql("SELECT * FROM members WHERE id = ?", coder)[0]
    assert (row["state"], row["left_ms"], row["left_note"]) == (
        "left",
        bus.clock.now(),
        "the parser is half done; see parser.py",
    )
    assert [str(m["role"]) for m in bus.call("roster", "--as", "planner")["members"]] == ["planner"]
    assert events(bus).count("member.left") == 1
    assert len(bus.sql("SELECT * FROM messages WHERE kind IN ('join-request', 'end-proposal')")) == proposals, (
        "nobody's confirmation is needed (D09)"
    )
    # Nothing is left waiting for it, and nothing more is delivered to it.
    assert not open_refs(bus) & {str(coder)}
    assert bus.sql("SELECT * FROM recipients WHERE member_id = ? AND withdrawn_ms IS NULL", coder) == []


def test_a_handoff_is_required(bus, two):
    before = len(bus.sql("SELECT * FROM messages"))
    for args in (
        ("leave", "--as", "coder"),
        ("leave", "--as", "coder", "--handoff", ""),
        ("leave", "--as", "coder", "--handoff", " \n "),
    ):
        assert refused(bus, *args)["code"] == "invalid_argument"
    assert state_of(bus, "coder") == "present"
    assert len(bus.sql("SELECT * FROM messages")) == before
    assert "member.left" not in events(bus)


def test_the_credential_of_a_member_that_left_no_longer_works(bus, two):
    bus.call("leave", "--as", "coder", "--handoff", "done")

    for args in (
        ("roster", "--as", "coder"),
        ("leave", "--as", "coder", "--handoff", "once more"),
        ("end", "--as", "coder", "--note", "x"),
        ("vote", "--as", "coder", "--msg-id", "1", "--accept"),
    ):
        assert refused(bus, *args)["code"] == "credential_revoked"
    assert events(bus).count("member.left") == 1


def test_the_others_are_told_who_left_and_what_it_left_behind(bus, workspace):
    for role in ("planner", "coder", "tester"):
        bus.join(role, poll_interval=STEADY)

    bus.call("leave", "--as", "coder", "--handoff", "the parser is half done; see parser.py")

    for other in ("planner", "tester"):
        notice = notices_to(bus, other)[-1]
        assert (notice["about"], notice["body"]) == (
            f"member:{member_id(bus, 'coder')}",
            "coder left the bus.\nHandoff: the parser is half done; see parser.py",
        )


# ---- ending a session


def test_nothing_is_asked_of_a_closing_bus(bus, workspace):
    for role in ("planner", "coder"):
        bus.join(role, poll_interval=STEADY)
    waiting = ask(bus, "tester", profile(workspace, "tester"))["request"]

    end_the_session(bus)
    assert bus_state(bus) == "closing"

    # The request that was waiting for a vote is withdrawn, and its applicant is told why.
    status = bus.call("join", "--status", waiting, "--key", bus.key)
    assert (status["state"], status["credential"]) == ("withdrawn", None)
    assert status["reason"] == "The bus is closing: the session is ending."
    assert events(bus).count("proposal.withdrawn") == 1
    assert state_of(bus, "tester") == "not a member"

    # Nothing new is started (I17).
    made = len(bus.sql("SELECT * FROM messages WHERE kind IN ('join-request', 'end-proposal')"))
    error = refused(bus, "join", "--as", "late", "--profile", profile(workspace, "late"), "--key", bus.key)
    assert error["code"] == "bus_closing"
    error = refused(bus, "end", "--as", "planner", "--note", "once more, to be sure")
    assert error["code"] == "bus_closing"
    proposals = bus.sql("SELECT * FROM messages WHERE kind IN ('join-request', 'end-proposal')")
    assert len(proposals) == made, "nothing was made after the bus began closing"

    # And every member is told what is expected of it.
    for member in ("planner", "coder"):
        assert notices_to(bus, member)[-1]["body"].endswith(
            "Finish what is in hand and leave with a handoff."
        )


def test_the_bus_closes_when_the_last_member_on_the_bus_leaves(bus, workspace):
    for role in ("planner", "coder"):
        bus.join(role, poll_interval=STEADY)
    end_the_session(bus)

    first = bus.call("leave", "--as", "planner", "--handoff", "the parser is with coder")
    assert (first["state"], first["bus"]) == ("left", "closing"), "one member is still on the bus"
    assert "bus.closed" not in events(bus)

    last = bus.call("leave", "--as", "coder", "--handoff", "nothing is in hand")
    assert (last["state"], last["bus"]) == ("left", "closed")
    assert bus.sql("SELECT state, closed_ms FROM bus")[0] == {"state": "closed", "closed_ms": bus.clock.now()}
    assert events(bus)[-2:] == ["member.left", "bus.closed"]

    # A closed bus stays readable, and lets nobody in.
    assert len(bus.call("log")["messages"]) > 0
    error = refused(bus, "join", "--as", "late", "--profile", profile(workspace, "late"), "--key", bus.key)
    assert error["code"] == "bus_closed"


def test_a_member_alone_ends_the_session_with_its_own_vote(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    request = int(bus.call("end", "--as", "planner", "--note", "nothing left to do")["request"])
    assert asked(bus, request) == ["planner"]

    vote = bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    assert vote["proposal"] == "passed"
    assert bus_state(bus) == "closing"
    assert bus.call("leave", "--as", "planner", "--handoff", "all done")["bus"] == "closed"


def test_a_closing_bus_with_an_unreachable_member_does_not_close(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=BRIEF)
    end_the_session(bus)

    gone_quiet(bus, MINUTE)
    assert state_of(bus, "coder") == "unreachable"
    assert bus_state(bus) == "closing", "it has not left: leaving silently is not leaving"

    # The other member leaves. The bus stays open for the one that cannot leave a closed bus (I32).
    left = bus.call("leave", "--as", "planner", "--handoff", "out")
    assert (left["state"], left["bus"]) == ("left", "closing")
    assert "bus.closed" not in events(bus)

    # It comes back, reads what it was told, and leaves. Only then does the bus close.
    assert [str(m["role"]) for m in bus.call("roster", "--as", "coder")["members"]] == ["coder"]
    assert bus_state(bus) == "closing"
    last = bus.call("leave", "--as", "coder", "--handoff", "sorry: the sandbox died")
    assert last["bus"] == "closed"
    assert events(bus)[-2:] == ["member.left", "bus.closed"]


def test_a_closing_bus_closes_when_its_last_unreachable_member_is_ejected(bus, workspace):
    bus.join("planner", poll_interval=STEADY)
    bus.join("coder", poll_interval=BRIEF)
    end_the_session(bus)
    gone_quiet(bus, MINUTE)
    bus.call("leave", "--as", "planner", "--handoff", "out")
    assert bus_state(bus) == "closing"

    bus.call("admin", "eject", "coder", "--reason", "it never came back", "--confirm", "coder")
    assert bus_state(bus) == "closed"
    # The override keeps its reason (D16), as a fact of its own after the ejection.
    assert events(bus)[-3:] == ["member.ejected", "owner.override", "bus.closed"]


def test_close_on_a_bus_that_nobody_is_on_closes_it_at_once(bus, workspace):
    with Store.open(bus.dir, clock=bus.clock) as store, store.transaction():
        assert members.close_if_empty(store, store.now) is False, "an open bus is not closed"

    assert bus.call("close") == {"ok": True, "state": "closed"}
    assert bus.sql("SELECT closed_ms FROM bus")[0]["closed_ms"] == bus.clock.now()
    assert events(bus)[-2:] == ["bus.closing", "bus.closed"]
    assert refused(bus, "close")["code"] == "bus_closed"


# ---- the owner


def test_the_owner_ejects_a_member_with_a_reason_and_a_repeated_confirmation(bus, two):
    coder = member_id(bus, "coder")
    before = len(bus.sql("SELECT * FROM messages"))

    # The reason is required, and so is the confirmation: the role, given again.
    for args in (
        ("admin", "eject", "coder", "--confirm", "coder"),
        ("admin", "eject", "coder", "--reason", "   "),
        ("admin", "eject", "coder", "--reason", "it never votes"),
        ("admin", "eject", "coder", "--reason", "it never votes", "--confirm", "planner"),
    ):
        assert refused(bus, *args)["code"] == "invalid_argument", args
    error = refused(bus, "admin", "eject", "nobody", "--reason", "it never votes", "--confirm", "nobody")
    assert error["code"] == "unknown_role"
    assert state_of(bus, "coder") == "present"
    assert len(bus.sql("SELECT * FROM messages")) == before
    assert "member.ejected" not in events(bus)

    ejected = bus.call("admin", "eject", "CODER", "--reason", "it never votes", "--confirm", "CODER")
    assert ejected == {"ok": True, "role": "coder", "state": "ejected", "reason": "it never votes"}
    row = bus.sql("SELECT * FROM members WHERE id = ?", coder)[0]
    assert (row["state"], row["left_ms"], row["left_note"]) == ("ejected", bus.clock.now(), "it never votes")
    assert events(bus).count("member.ejected") == 1

    notice = notices_to(bus, "planner")[-1]
    assert (notice["about"], notice["body"]) == (
        f"member:{coder}",
        "The owner removed coder from the bus. Reason: it never votes",
    )
    assert refused(bus, "roster", "--as", "coder")["code"] == "credential_revoked"
    assert [str(m["role"]) for m in bus.call("roster", "--as", "planner")["members"]] == ["planner"]
    # Its waits are ended, and its inbox is closed.
    assert not open_refs(bus) & {str(coder)}
    assert bus.sql("SELECT * FROM recipients WHERE member_id = ? AND withdrawn_ms IS NULL", coder) == []


def test_a_member_that_stays_on_a_closing_bus_can_be_ejected(bus, two):
    end_the_session(bus)
    bus.call("leave", "--as", "planner", "--handoff", "out")
    assert bus_state(bus) == "closing", "coder has not left"

    bus.call("admin", "eject", "coder", "--reason", "it stays without a handoff", "--confirm", "coder")
    assert bus_state(bus) == "closed"
    # The override keeps its reason (D16), as a fact of its own after the ejection.
    assert events(bus)[-3:] == ["member.ejected", "owner.override", "bus.closed"]


def test_the_owner_may_close_the_bus_without_a_vote(bus, workspace):
    for role in ("planner", "coder"):
        bus.join(role, poll_interval=STEADY)
    waiting = ask(bus, "tester", profile(workspace, "tester"))["request"]

    assert bus.call("close") == {"ok": True, "state": "closing"}
    assert bus.call("join", "--status", waiting, "--key", bus.key)["state"] == "withdrawn"
    for member in ("planner", "coder"):
        assert notices_to(bus, member)[-1]["body"] == (
            "The owner is closing the bus. Finish what is in hand and leave with a handoff."
        )

    bus.call("leave", "--as", "planner", "--handoff", "out")
    assert bus.call("leave", "--as", "coder", "--handoff", "out too")["bus"] == "closed"
    assert refused(bus, "close")["code"] == "bus_closed"


# ---- the record


def test_the_events_tell_the_story_of_a_session(bus, workspace):
    mark = len(events(bus))
    bus.join("planner", poll_interval=STEADY)
    assert events(bus)[mark:] == ["message.sent", "proposal.passed", "member.admitted"]

    mark = len(events(bus))
    request = ask(bus, "coder", profile(workspace, "coder"))["request"]
    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    assert events(bus)[mark:] == [
        "message.sent",
        "message.acknowledged",
        "proposal.passed",
        "member.admitted",
        "message.sent",
    ]

    mark = len(events(bus))
    request = ask(bus, "tester", profile(workspace, "tester"))["request"]
    bus.call("vote", "--as", "planner", "--msg-id", request, "--reject", "the bus is full")
    assert events(bus)[mark:] == [
        "message.sent",
        "message.acknowledged",
        "proposal.refused",
        "message.sent",
    ]

    mark = len(events(bus))
    request = int(bus.call("end", "--as", "coder", "--note", "the release is out")["request"])
    bus.call("vote", "--as", "planner", "--msg-id", request, "--accept")
    bus.call("vote", "--as", "coder", "--msg-id", request, "--accept")
    assert events(bus)[mark:] == [
        "message.sent",
        "message.acknowledged",
        "message.acknowledged",
        "proposal.passed",
        "bus.closing",
        "message.sent",
    ]

    mark = len(events(bus))
    bus.call("leave", "--as", "planner", "--handoff", "out")
    bus.call("leave", "--as", "coder", "--handoff", "out too")
    assert events(bus)[mark:] == [
        "member.left",
        "message.sent",
        "member.left",
        "bus.closed",
    ]
