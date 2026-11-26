"""What an event keeps beyond its name: why a hold ended, who held a package, why a warning came.

These details are what the figures are read from (plan section 16.3), so they are
held to their shape here.
"""

from __future__ import annotations

import json
from typing import Any

from conftest import MINUTE, Bus


def details(bus: Bus, kind: str) -> list[dict[str, Any]]:
    rows = bus.sql("SELECT ref, detail FROM events WHERE kind = ? ORDER BY id", kind)
    return [
        {"ref": row["ref"], **(json.loads(row["detail"]) if row["detail"] else {"detail": None})}
        for row in rows
    ]


def drain(bus: Bus, role: str) -> None:
    """Read what is waiting and acknowledge it, as a member that has dealt with it."""
    for view in bus.inbox(role):
        if view["kind"] not in ("join-request", "end-proposal"):
            bus.call("ack", "--as", role, "--msg-id", view["msg_id"])


def three(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    bus.join("reviewer")
    for role in ("planner", "coder", "reviewer"):
        drain(bus, role)


def held_ask(bus: Bus) -> int:
    ask = bus.send("reviewer", "planner,coder", "Anyone ready?", answer="one")["msg_id"]
    bus.call("recv", "--as", "planner")
    return ask


def test_a_hold_that_runs_out_says_so_and_names_its_holder(bus: Bus) -> None:
    three(bus)
    ask = held_ask(bus)
    bus.tick(4 * MINUTE)
    (event,) = details(bus, "ask.hold_ended")
    assert event["ref"] == f"msg:{ask}"
    assert event["cause"] == "deadline"
    assert event["holder_member_id"] == bus.sql("SELECT id FROM members WHERE role = 'planner'")[0]["id"]


def test_a_hold_released_because_its_holder_left_says_so(bus: Bus) -> None:
    three(bus)
    ask = held_ask(bus)
    bus.call("leave", "--as", "planner", "--handoff", "gone before answering")
    (event,) = details(bus, "ask.hold_ended")
    assert (event["ref"], event["cause"]) == (f"msg:{ask}", "holder_gone")


def test_a_hold_released_because_its_holder_is_unreachable_says_so(bus: Bus) -> None:
    three(bus)
    # The hold must outlast the probe, or it runs out first and that is its own cause.
    bus.call("config", "set", "ask_hold", "1h")
    ask = held_ask(bus)
    for _ in range(4):
        bus.tick(6 * MINUTE)
    kinds = [row["kind"] for row in bus.sql("SELECT kind FROM events")]
    assert "member.unreachable" in kinds
    (event,) = details(bus, "ask.hold_ended")
    assert (event["ref"], event["cause"]) == (f"msg:{ask}", "holder_unreachable")


def _taken_package(bus: Bus, delivery: str | None = None) -> int:
    three(bus)
    made = bus.call(
        "wp", "open", "--as", "planner", "A title", "--spec", "the work", "--named", "coder", "--path", "src/a.py"
    )
    wp_id = made["package"]["wp_id"]
    bus.call("wp", "take", "--as", "coder", wp_id, *(["--in", delivery] if delivery else []))
    return wp_id


def test_a_package_returned_by_its_deadline_says_who_held_it(bus: Bus) -> None:
    wp_id = _taken_package(bus, "10m")
    coder = bus.sql("SELECT id FROM members WHERE role = 'coder'")[0]["id"]
    for _ in range(4):
        bus.tick(20 * MINUTE)
    (event,) = details(bus, "package.returned")
    assert event == {
        "ref": f"package:{wp_id}",
        "cause": "delivery_deadline",
        "assignee_member_id": coder,
    }
    assert bus.sql("SELECT assignee_member_id FROM packages WHERE id = ?", wp_id)[0]["assignee_member_id"] is None


def test_a_package_returned_by_a_departure_says_who_held_it(bus: Bus) -> None:
    wp_id = _taken_package(bus)
    bus.call("leave", "--as", "coder", "--handoff", "half done")
    (event,) = details(bus, "package.returned")
    assert event["cause"] == "member_gone"
    assert event["assignee_member_id"] == bus.sql("SELECT id FROM members WHERE role = 'coder'")[0]["id"]


def test_a_package_given_back_says_so(bus: Bus) -> None:
    wp_id = _taken_package(bus)
    bus.call("wp", "release", "--as", "coder", wp_id, "--note", "cannot finish")
    (event,) = details(bus, "package.returned")
    assert event["cause"] == "given_back"


def test_each_warning_names_its_kind(bus: Bus) -> None:
    three(bus)
    bus.call("config", "set", "due.question", "2m")
    bus.call("config", "set", "offer_due", "2m")
    bus.call("config", "set", "vote_due", "2m")
    # A reply overdue: coder is asked and does not answer.
    bus.send("planner", "coder", "Which runner?")
    # Votes overdue: every member owes one on the proposal to end, and none votes.
    bus.call("end", "--as", "reviewer", "--note", "done for today")
    # An offer overdue: a package is offered to coder, who does not take it.
    bus.call("wp", "open", "--as", "planner", "A title", "--spec", "the work", "--named", "coder")
    for role in ("planner", "coder", "reviewer"):
        bus.call("recv", "--as", role)
    bus.tick(3 * MINUTE)
    kinds = sorted(event["warning"] for event in details(bus, "warning.issued"))
    assert kinds == ["offer_overdue", "reply_overdue", "vote_overdue", "vote_overdue", "vote_overdue"]
