"""What follows a member that is gone, and whose vote counts (D27, D29; I34, I35).

These came out of bringing three parallel pieces of work together: a proposal that
waited only for a member that had gone never settled, an ask held by a member that
had left stayed held, and a bus whose members were all unreachable admitted a
newcomer without anybody's consent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from conftest import MINUTE, Bus

KEY = "--key"


def request(bus: Bus, role: str) -> int:
    profile = _profile(bus, role)
    return int(bus.call("join", "--as", role, "--profile", profile, KEY, bus.key)["request"])


def _profile(bus: Bus, role: str) -> Path:
    profile = bus.workspace / f"{role}.profile.json"
    profile.write_text(
        '{"role": "%s", "platform": "codex", "characteristics": "x", "responsibilities": "y",'
        ' "poll_interval": "5m"}' % role,
        encoding="utf-8",
    )
    return profile


def three(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    bus.join("reviewer")
    for role in ("planner", "coder", "reviewer"):
        while bus.inbox(role):
            bus.call("recv", "--as", role)  # shown; acknowledged below
            for view in bus.inbox(role):
                bus.call("ack", "--as", role, "--msg-id", view["msg_id"])


def notices_to(bus: Bus, role: str) -> list[dict[str, Any]]:
    return [
        row
        for row in bus.sql(
            """
            SELECT m.id, m.body FROM messages m JOIN recipients r ON r.msg_id = m.id
            JOIN members b ON b.id = r.member_id AND b.role = ?
            WHERE m.kind = 'notice' ORDER BY m.id
            """,
            role,
        )
    ]


def test_a_proposal_passes_once_the_member_that_held_it_is_ejected(bus: Bus) -> None:
    three(bus)
    waiting = request(bus, "observer")
    bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    bus.call("vote", "--as", "reviewer", "--msg-id", waiting, "--accept")
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "pending"

    # coder is alive, reads, and never votes: exactly what ejection is for (8.10).
    bus.call("admin", "eject", "coder", "--reason", "alive, reads, never votes", "--confirm", "coder")

    outcome = bus.call("join", "--status", waiting, KEY, bus.key)
    assert outcome["state"] == "accepted", outcome
    roles = [row["role"] for row in bus.sql("SELECT role FROM members WHERE state = 'present'")]
    assert sorted(roles) == ["observer", "planner", "reviewer"]


def test_a_proposal_passes_once_the_member_that_held_it_leaves(bus: Bus) -> None:
    three(bus)
    waiting = request(bus, "observer")
    bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    bus.call("vote", "--as", "reviewer", "--msg-id", waiting, "--accept")
    bus.call("leave", "--as", "coder", "--handoff", "off for the day")
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "accepted"


def test_a_vote_still_wait_for_a_member_that_is_only_unreachable(bus: Bus) -> None:
    three(bus)
    waiting = request(bus, "observer")
    bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    bus.call("vote", "--as", "reviewer", "--msg-id", waiting, "--accept")
    bus.call("recv", "--as", "coder")  # it read it; it simply does not vote
    for _ in range(4):
        bus.tick(6 * MINUTE)
    assert "unreachable" in [m["state"] for m in bus.sql("SELECT state FROM members WHERE role = 'coder'")]
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "pending"


def test_a_request_waits_for_members_that_are_unreachable(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    for _ in range(4):
        bus.tick(6 * MINUTE)
    states = sorted(m["state"] for m in bus.sql("SELECT state FROM members"))
    assert states == ["unreachable", "unreachable"]

    # Nobody is present. That is not nobody on the bus: consent is still asked.
    waiting = request(bus, "newcomer")
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "pending"
    asked = bus.sql("SELECT b.role FROM recipients r JOIN members b ON b.id = r.member_id WHERE msg_id = ?", waiting)
    assert sorted(row["role"] for row in asked) == ["coder", "planner"]

    bus.call("recv", "--as", "planner")
    bus.call("vote", "--as", "planner", "--msg-id", waiting, "--accept")
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "pending"
    bus.call("recv", "--as", "coder")
    bus.call("vote", "--as", "coder", "--msg-id", waiting, "--accept")
    assert bus.call("join", "--status", waiting, KEY, bus.key)["state"] == "accepted"


def test_a_hold_ends_when_the_holder_leaves(bus: Bus) -> None:
    three(bus)
    ask = bus.send("reviewer", "planner,coder", "Anyone?", answer="one")["msg_id"]
    assert [m["msg_id"] for m in bus.inbox("planner")] == [ask]
    bus.call("leave", "--as", "planner", "--handoff", "gone before answering")
    # The ask is coder's to answer now, behind the notice that planner has left.
    assert ask in [m["msg_id"] for m in bus.inbox("coder")]


def test_an_ask_left_with_nobody_to_answer_is_withdrawn_and_the_sender_told(bus: Bus) -> None:
    three(bus)
    ask = bus.send("planner", "coder", "Which runner?")["msg_id"]
    bus.call("leave", "--as", "coder", "--handoff", "gone")
    told = [row["body"] for row in notices_to(bus, "planner") if f"message {ask}" in row["body"]]
    assert any("Nobody answered" in body for body in told), told
    assert bus.sql("SELECT outcome FROM messages WHERE id = ?", ask)[0]["outcome"] == "withdrawn"


def test_an_ask_whose_last_answer_is_owed_by_one_who_leaves_is_closed_and_names_it(bus: Bus) -> None:
    three(bus)
    ask = bus.send("reviewer", "planner,coder", "Both of you: ready?", answer="each")["msg_id"]
    bus.call("send", "--as", "planner", "--to", "reviewer", "--kind", "report", "--reply-to", ask, "--body", "ready")
    assert bus.sql("SELECT closed_ms FROM messages WHERE id = ?", ask)[0]["closed_ms"] is None
    bus.call("leave", "--as", "coder", "--handoff", "gone")
    assert bus.sql("SELECT outcome FROM messages WHERE id = ?", ask)[0]["outcome"] == "withdrawn"
    told = [row["body"] for row in notices_to(bus, "reviewer") if f"message {ask}" in row["body"]]
    assert any("coder did not answer" in body for body in told), told


def test_all_and_system_are_nobody_s_role(bus: Bus) -> None:
    bus.join("planner")
    for role in ("all", "System"):
        bus.call("join", "--as", role, "--profile", _profile(bus, role), KEY, bus.key, ok=False)
    assert [m["role"] for m in bus.call("roster", "--as", "planner")["members"]] == ["planner"]


def test_join_status_wait_returns_at_once_when_the_request_no_longer_waits(bus: Bus) -> None:
    first = request(bus, "planner")
    outcome = bus.call("join", "--status", first, KEY, bus.key, "--wait", "30")
    assert outcome["state"] == "accepted"


def test_join_status_wait_gives_up_when_nothing_changes(bus: Bus) -> None:
    bus.join("planner")
    waiting = request(bus, "coder")
    outcome = bus.call("join", "--status", waiting, KEY, bus.key, "--wait", "0.2")
    assert outcome["state"] == "pending"


def test_a_negative_duration_is_refused(bus: Bus) -> None:
    bus.join("planner")
    bus.call("away", "--as", "planner", "-5", ok=False)
    with pytest.raises(AssertionError):
        bus.call("config", "set", "ask_hold", "-5")


def test_a_leftover_directory_is_not_a_bus(workspace: Path, clock: Any) -> None:
    (workspace / ".agenthex").mkdir(parents=True)
    made = Bus(clock, workspace)
    assert (made.dir / "bus.sqlite3").exists()
