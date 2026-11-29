"""Owner invitation metadata describes recorded rounds without enlarging member mail."""

from __future__ import annotations

import pytest

from agenthex import clock
from agenthex.store import Store
from conftest import MINUTE, Bus, add_member


@pytest.fixture
def named_offer(bus: Bus) -> tuple[Bus, int, int]:
    for role in ("planner", "coder"):
        add_member(bus, role, poll_interval_ms=180 * MINUTE)
    wp_id = bus.call(
        "wp", "open", "--as", "planner", "Inspect the parser",
        "--spec", "Deliver a review.", "--named", "coder",
    )["package"]["wp_id"]
    first, = bus.call("log")["messages"]
    return bus, wp_id, first["msg_id"]


def entry(bus: Bus, msg_id: int) -> dict:
    return next(m for m in bus.call("log")["messages"] if m["msg_id"] == msg_id)


def test_owner_sees_both_rounds_but_members_receive_only_the_original_message(named_offer) -> None:
    bus, wp_id, first_id = named_offer
    first = entry(bus, first_id)
    assert first["kind"] == "report"
    assert first["offer"] == {"type": "requester", "round": 1, "state": "open", "closed_at": None}
    first_mail, = bus.inbox("coder")
    assert first_mail == {k: v for k, v in first.items() if k not in ("offer", "acks", "outcome")}

    bus.clock.advance(1)
    bus.call("ack", "--as", "coder", "--msg-id", first_id)
    second, = [m for m in bus.call("log")["messages"] if m["kind"] == "offer"]
    assert entry(bus, first_id)["offer"] == {
        "type": "requester", "round": 1, "state": "closed", "closed_at": clock.iso(bus.clock.now()),
    }
    assert second["offer"] == {"type": "system", "round": 2, "state": "open", "closed_at": None}
    assert second["about"] == f"package:{wp_id}"
    second_mail, = bus.inbox("coder")
    assert second_mail == {k: v for k, v in second.items() if k not in ("offer", "acks", "outcome")}
    assert "data" not in second and "data" not in second_mail


@pytest.mark.parametrize("action", ["take", "drop", "acknowledge", "deadline"])
def test_owner_sees_the_recorded_closure_without_requiring_a_receipt(named_offer, action: str) -> None:
    bus, wp_id, first_id = named_offer
    bus.clock.advance(1)
    if action == "take":
        bus.call("wp", "take", "--as", "coder", wp_id)
    elif action == "drop":
        bus.call("wp", "drop", "--as", "planner", wp_id, "--reason", "No longer needed.")
    elif action == "acknowledge":
        bus.call("ack", "--as", "coder", "--msg-id", first_id)
    else:
        bus.tick(15 * MINUTE)
    message = entry(bus, first_id)
    assert message["offer"] == {
        "type": "requester", "round": 1, "state": "closed", "closed_at": clock.iso(bus.clock.now()),
    }
    assert message["outcome"] is None  # Round closure is not a proposal verdict.
    assert bool(message["acks"]) is (action == "acknowledge")


def test_second_round_closes_on_failure_and_repeated_looks_keep_its_timestamp(bus: Bus) -> None:
    for role in ("planner", "coder"):
        add_member(bus, role, poll_interval_ms=180 * MINUTE)
    wp_id = bus.call("wp", "open", "--as", "planner", "Review", "--spec", "Report.")["package"]["wp_id"]
    second, = [m for m in bus.call("log")["messages"] if "offer" in m]
    assert second["offer"]["state"] == "open"
    bus.tick(15 * MINUTE)
    closed_at = clock.iso(bus.clock.now())
    assert bus.call("wp", "show", wp_id)["package"]["state"] == "failed"
    bus.clock.advance(MINUTE)
    message = entry(bus, second["msg_id"])
    assert message["offer"] == {"type": "system", "round": 2, "state": "closed", "closed_at": closed_at}
    assert message["acks"] == {}


def test_reopening_a_package_does_not_reopen_its_old_invitation(named_offer) -> None:
    bus, wp_id, first_id = named_offer
    bus.clock.advance(1)
    bus.call("wp", "take", "--as", "coder", wp_id)
    old_offer = entry(bus, first_id)["offer"]
    bus.clock.advance(1)
    bus.call("wp", "release", "--as", "coder", wp_id, "--note", "Another member should review.")
    assert bus.call("wp", "show", wp_id)["package"]["state"] == "open"
    assert entry(bus, first_id)["offer"] == old_offer
    assert old_offer["state"] == "closed"
    newest, = [m for m in bus.call("log")["messages"] if m["kind"] == "offer"]
    assert newest["offer"] == {"type": "system", "round": 2, "state": "open", "closed_at": None}


def test_ordinary_package_reports_and_offer_like_text_are_not_invitations(bus: Bus) -> None:
    for role in ("planner", "coder"):
        add_member(bus, role)
    bus.call("wp", "open", "--as", "planner", "Review", "--spec", "Report.")
    ordinary_id = bus.send(
        "planner", "coder", "Package 1 is offered: Review. offer_round=1 state=closed", kind="report",
    )["msg_id"]
    log = bus.call("log")["messages"]
    made, = [m for m in log if m.get("about") == "package:1" and m["kind"] == "report"]
    assert "offer" not in made and "data" not in made
    assert "offer" not in entry(bus, ordinary_id)


def test_enriched_log_never_settles_an_overdue_round_or_changes_existing_store_bytes(named_offer) -> None:
    bus, _, first_id = named_offer
    bus.clock.advance(16 * MINUTE)  # Due, but no timer or member command has settled it.
    with Store.open(bus.dir, clock=bus.clock) as observer:
        paths = [bus.dir / "bus.sqlite3", bus.dir / "bus.sqlite3-wal"]
        before = {path: path.read_bytes() for path in paths if path.exists()}
        event_count = observer.one("SELECT COUNT(*) AS n FROM events")["n"]
        assert entry(bus, first_id)["offer"]["state"] == "open"
        assert entry(bus, first_id)["offer"]["closed_at"] is None
        assert all(path.read_bytes() == content for path, content in before.items())
        assert observer.one("SELECT COUNT(*) AS n FROM events")["n"] == event_count
