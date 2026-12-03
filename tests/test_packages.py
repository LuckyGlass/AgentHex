"""The work-package lifecycle through the command line and the manual clock."""

from __future__ import annotations

import pytest

from agenthex import clock
from conftest import MINUTE, Bus, add_member


def make(bus: Bus, *flags: str) -> dict:
    return bus.call("wp", "open", "--as", "planner", "Build the parser", "--spec", "Hand over tests too.", *flags)


def change(bus: Bus, role: str, action: str, wp_id: int, *flags: str, ok: bool = True) -> dict:
    return bus.call("wp", action, "--as", role, wp_id, *flags, ok=ok)


def package(bus: Bus, wp_id: int) -> dict:
    return bus.call("wp", "show", wp_id)["package"]


def mail(bus: Bus, role: str, wp_id: int, kind: str) -> list[dict]:
    return [
        msg for msg in bus.inbox(role)
        if msg.get("about") == f"package:{wp_id}" and msg["kind"] == kind
    ]


def ack(bus: Bus, role: str, msg_id: int) -> None:
    bus.call("ack", "--as", role, "--msg-id", msg_id)


def test_named_package_and_whole_take(two: Bus) -> None:
    result = make(two, "--named", "coder", "--path", "src/a.py")
    offered = result["package"]
    wp_id = offered["wp_id"]
    assert result["announced_to"] == ["coder"]
    assert (offered["state"], offered["round"], offered["named"], offered["assignee"]) == (
        "offered", 1, ["coder"], None,
    )
    assert mail(two, "planner", wp_id, "report") == []
    offer, = mail(two, "coder", wp_id, "report")
    assert offer["sender"] == "planner"
    assert change(two, "planner", "take", wp_id, ok=False)["error"]["code"] == "package_not_named"

    taken = change(two, "coder", "take", wp_id)["package"]
    assert (taken["state"], taken["assignee"], taken["spec"], taken["delivery_time"]) == (
        "taken", "coder", "Hand over tests too.", None,
    )
    assert taken["paths"] == [{"path": "src/a.py", "locked": True}]
    assert two.sql("SELECT 1 FROM pending WHERE rule LIKE 'delivery.%' AND settled_ms IS NULL") == []
    assert two.sql("SELECT 1 FROM pending WHERE rule LIKE 'offer.%' AND settled_ms IS NULL") == []
    assert mail(two, "coder", wp_id, "report") == []
    taken_report, = mail(two, "planner", wp_id, "report")
    assert taken_report["sender"] == "coder"
    assert str(wp_id) in offer["body"]


def test_open_to_all_and_make_and_take(two: Bus) -> None:
    two.call("busy", "--as", "coder", "10m")
    result = make(two)
    opened = result["package"]
    wp_id = opened["wp_id"]
    assert (opened["state"], opened["round"], result["announced_to"]) == ("open", 2, ["planner"])
    coder_mail = [m for m in two.inbox("coder") if m.get("about") == f"package:{wp_id}"]
    assert [m for m in coder_mail if m["kind"] == "offer"] == []
    made, = [m for m in coder_mail if m["kind"] == "report"]
    assert made["sender"] == "planner"
    offer, = mail(two, "planner", wp_id, "offer")
    assert offer["sender"] == "System"
    assert change(two, "planner", "take", wp_id)["package"]["assignee"] == "planner"
    own = make(two, "--path", "src/new.py", "--take", "--in", "5m")["package"]
    assert (own["state"], own["requester"], own["assignee"]) == ("taken", "planner", "planner")
    assert own["delivery_time"] == clock.iso(two.clock.now() + 5 * MINUTE)
    assert own["paths"] == [{"path": "src/new.py", "locked": True}]


@pytest.mark.parametrize(
    ("flags", "code"),
    [
        (("--named", "missing"), "named_member_not_present"),
        (("--path", "../escape.py"), "path_outside_workspace"),
        (("--take", "--named", "coder"), "package_not_named"),
        (("--in", "2m"), "invalid_argument"),
        (("--take", "--in", "0s"), "invalid_delivery_time"),
    ],
)
def test_make_refuses_invalid_requests_atomically(two: Bus, flags: tuple[str, ...], code: str) -> None:
    result = two.call("wp", "open", "--as", "planner", "A title", "--spec", "A spec", *flags, ok=False)
    assert result["error"]["code"] == code
    assert two.sql("SELECT id FROM packages") == []
    assert two.sql("SELECT id FROM messages WHERE about LIKE 'package:%'") == []


def test_no_new_package_while_closing(two: Bus) -> None:
    two.call("close")
    result = two.call("wp", "open", "--as", "planner", "A title", "--spec", "A spec", ok=False)
    assert result["error"]["code"] == "bus_closing"


@pytest.mark.parametrize(("title", "spec"), [(" ", "Spec"), ("two\nlines", "Spec"), ("Title", " ")])
def test_title_and_spec_are_required(two: Bus, title: str, spec: str) -> None:
    error = two.call("wp", "open", "--as", "planner", title, "--spec", spec, ok=False)["error"]
    assert error["code"] == "invalid_argument"
    assert two.sql("SELECT id FROM packages") == []


def test_busy_named_member_is_informed_without_holding_the_round(two: Bus) -> None:
    two.call("busy", "--as", "coder", "10m")
    result = make(two, "--named", "coder")
    opened = result["package"]
    assert (opened["state"], opened["round"], opened["named"]) == ("open", 2, ["coder"])
    made, = mail(two, "coder", opened["wp_id"], "report")
    assert "was made" in made["body"]
    assert mail(two, "coder", opened["wp_id"], "offer") == []


def test_rounds_end_on_the_last_ack(two: Bus) -> None:
    add_member(two, "observer")
    wp_id = make(two, "--named", "coder,observer")["package"]["wp_id"]
    offer, = mail(two, "coder", wp_id, "report")
    ack(two, "coder", offer["msg_id"])
    assert package(two, wp_id)["state"] == "offered"

    two.call("busy", "--as", "coder", "10m")
    ack(two, "observer", offer["msg_id"])
    assert two.sql("SELECT state FROM packages WHERE id = ?", wp_id) == [{"state": "open"}]
    second, = mail(two, "observer", wp_id, "offer")
    assert (second["sender"], set(second["recipients"])) == ("System", {"planner", "observer"})
    ack(two, "observer", second["msg_id"])
    ack(two, "planner", second["msg_id"])
    assert two.sql("SELECT state FROM packages WHERE id = ?", wp_id) == [{"state": "failed"}]
    assert mail(two, "observer", wp_id, "notice") == []
    failure, = mail(two, "planner", wp_id, "notice")
    assert (failure["sender"], failure["recipients"]) == ("System", ["planner"])


def test_offer_warning_and_both_hard_deadlines(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=60 * MINUTE)
    add_member(bus, "coder", poll_interval_ms=60 * MINUTE)
    wp_id = make(bus, "--named", "coder")["package"]["wp_id"]
    bus.tick(10 * MINUTE, times=2)
    first_warning, = mail(bus, "coder", wp_id, "warning")
    assert first_warning["sender"] == "System"
    bus.tick(5 * MINUTE)
    assert package(bus, wp_id)["state"] == "open"
    assert mail(bus, "coder", wp_id, "report") == []
    assert len(mail(bus, "coder", wp_id, "offer")) == 1
    bus.tick(15 * MINUTE)
    assert package(bus, wp_id)["state"] == "failed"
    # First warning was auto-acked on recv; second round's warning arrives now.
    assert len(mail(bus, "coder", wp_id, "warning")) == 1
    assert len(bus.sql("SELECT id FROM messages WHERE kind = 'warning' AND about = ? AND to_spec = 'coder'", f"package:{wp_id}")) == 2
    assert mail(bus, "coder", wp_id, "notice") == []


def test_round_two_fails_immediately_with_nobody_eligible(two: Bus) -> None:
    wp_id = make(two, "--named", "coder")["package"]["wp_id"]
    for role in ("planner", "coder"):
        two.call("busy", "--as", role, "20m")
    two.tick(15 * MINUTE)
    assert package(two, wp_id)["state"] == "failed"
    assert mail(two, "coder", wp_id, "offer") == []
    assert mail(two, "coder", wp_id, "notice") == []
    assert len(mail(two, "planner", wp_id, "notice")) == 1


def test_leaving_withdraws_the_last_offered_recipient(two: Bus) -> None:
    wp_id = make(two, "--named", "coder")["package"]["wp_id"]
    two.call("leave", "--as", "coder", "--handoff", "I have not started.")
    assert package(two, wp_id)["state"] == "open"
    offer, = mail(two, "planner", wp_id, "offer")
    assert offer["recipients"] == ["planner"]


def test_delivery_warning_extend_and_hard_deadline(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=180 * MINUTE)
    add_member(bus, "coder", poll_interval_ms=180 * MINUTE)
    wp_id = make(bus, "--path", "src/a.py")["package"]["wp_id"]
    change(bus, "coder", "take", wp_id, "--in", "2m")
    change(bus, "coder", "note", wp_id, "Parser is built.")
    assert change(bus, "coder", "extend", wp_id, "1m", ok=False)["error"]["code"] == "invalid_delivery_time"
    bus.tick(2 * MINUTE, times=2)
    assert len(mail(bus, "coder", wp_id, "warning")) == 1
    new_time = change(bus, "coder", "extend", wp_id, "61m")["package"]["delivery_time"]
    assert new_time == clock.iso(bus.clock.now() + 61 * MINUTE)
    bus.tick(60 * MINUTE)
    assert package(bus, wp_id)["state"] == "taken"
    bus.tick(MINUTE, times=2)
    assert len(mail(bus, "coder", wp_id, "warning")) == 1
    assert len(bus.sql("SELECT id FROM messages WHERE kind = 'warning' AND about = ? AND to_spec = 'coder'", f"package:{wp_id}")) == 2
    bus.tick(60 * MINUTE)
    reopened = package(bus, wp_id)
    assert (reopened["state"], reopened["assignee"], reopened["delivery_time"]) == ("open", None, None)
    assert reopened["note"]["text"] == "Parser is built."
    assert reopened["paths"] == [{"path": "src/a.py", "locked": False}]
    returned, = mail(bus, "coder", wp_id, "notice")
    assert "no assignee" in returned["body"]
    assert set(returned["recipients"]) == {"planner", "coder"}


def test_deliver_accept_rework_and_note(two: Bus) -> None:
    wp_id = make(two, "--named", "coder", "--path", "a.py")["package"]["wp_id"]
    change(two, "coder", "take", wp_id, "--in", "20m")
    first = change(two, "coder", "note", wp_id, "First steps")
    assert first["previous"] is None
    assert change(two, "coder", "note", wp_id, "More steps")["previous"] == first["package"]["note"]
    assert change(two, "planner", "deliver", wp_id, ok=False)["error"]["code"] == "not_assignee"
    assert change(two, "planner", "accept", wp_id, ok=False)["error"]["code"] == "package_state"
    delivered = change(two, "coder", "deliver", wp_id, "--note", "Reviewed")["package"]
    assert delivered["state"] == "delivered"
    assert delivered["note"]["text"] == "Reviewed"
    assert delivered["paths"][0]["locked"]
    assert two.sql("SELECT 1 FROM pending WHERE rule LIKE 'delivery.%' AND settled_ms IS NULL") == []
    assert change(two, "coder", "accept", wp_id, ok=False)["error"]["code"] == "not_requester"
    assert change(two, "coder", "rework", wp_id, "--note", "x", ok=False)["error"]["code"] == "not_requester"
    assert change(two, "planner", "rework", wp_id, "--note", " ", ok=False)["error"]["code"] == "invalid_argument"
    reworked = change(two, "planner", "rework", wp_id, "--note", "Handle EOF")["package"]
    assert reworked["state"] == "taken" and reworked["delivery_time"] is None
    assert reworked["note"] == delivered["note"]
    assert reworked["paths"][0]["locked"]
    assert any("Handle EOF" in msg["body"] for msg in mail(two, "coder", wp_id, "report"))
    change(two, "coder", "deliver", wp_id)
    accepted = change(two, "planner", "accept", wp_id)["package"]
    assert accepted["state"] == "accepted" and not accepted["paths"][0]["locked"]
    assert {"package.noted", "package.delivered", "package.rework", "package.accepted"} <= {
        entry["event"] for entry in accepted["history"]
    }
    assert two.call("wp", "list")["packages"] == []
    assert two.call("wp", "list", "--state", "accepted")["packages"] == [accepted]


def test_give_back_and_drop(two: Bus) -> None:
    wp_id = make(two, "--named", "coder", "--path", "a.py")["package"]["wp_id"]
    change(two, "coder", "take", wp_id)
    assert change(two, "planner", "release", wp_id, "--note", "x", ok=False)["error"]["code"] == "not_assignee"
    assert change(two, "coder", "release", wp_id, "--note", " ", ok=False)["error"]["code"] == "invalid_argument"
    returned = change(two, "coder", "release", wp_id, "--note", "Needs more time")["package"]
    assert returned["state"] == "open" and not returned["paths"][0]["locked"]
    assert returned["note"]["text"] == "Needs more time"
    assert any("Needs more time" in msg["body"] for msg in mail(two, "planner", wp_id, "report"))
    assert mail(two, "coder", wp_id, "report") == []  # D79: no self-delivery
    change(two, "coder", "take", wp_id)
    assert change(two, "coder", "drop", wp_id, "--reason", "x", ok=False)["error"]["code"] == "not_requester"
    assert change(two, "planner", "drop", wp_id, "--reason", " ", ok=False)["error"]["code"] == "invalid_argument"
    dropped = change(two, "planner", "drop", wp_id, "--reason", "Scope changed")["package"]
    assert dropped["state"] == "dropped" and not dropped["paths"][0]["locked"]
    assert any("Scope changed" in msg["body"] for msg in mail(two, "coder", wp_id, "report"))
    assert {"package.returned", "package.dropped"} <= {entry["event"] for entry in dropped["history"]}
    assert change(two, "planner", "drop", wp_id, "--reason", "again", ok=False)["error"]["code"] == "package_state"


def test_status_includes_live_package_views(two: Bus) -> None:
    taken = make(two, "--take", "--path", "a.py")["package"]
    wp_id = taken["wp_id"]
    assert two.call("status")["packages"] == [taken]
    change(two, "planner", "drop", wp_id, "--reason", "Scope changed")
    assert two.call("status")["packages"] == []


@pytest.mark.parametrize("leaves", [True, False])
def test_member_gone_releases_taken_and_delivered(two: Bus, leaves: bool) -> None:
    taken = make(two, "--named", "coder", "--path", "a.py")["package"]["wp_id"]
    delivered = make(two, "--named", "coder", "--path", "b.py")["package"]["wp_id"]
    for wp_id in (taken, delivered):
        change(two, "coder", "take", wp_id)
        change(two, "coder", "note", wp_id, "Checkpoint")
    change(two, "coder", "deliver", delivered)
    if leaves:
        two.call("leave", "--as", "coder", "--handoff", "My handoff")
    else:
        two.call("admin", "eject", "coder", "--reason", "No votes", "--confirm", "coder")
    for wp_id in (taken, delivered):
        returned = package(two, wp_id)
        assert (returned["state"], returned["assignee"]) == ("open", None)
        assert returned["note"]["text"] == ("My handoff" if leaves else "Checkpoint")
        assert not returned["paths"][0]["locked"]
        assert len(mail(two, "planner", wp_id, "offer")) == 1


def test_unreachable_keeps_packages_and_successor_gets_them(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=60 * MINUTE)
    predecessor = add_member(bus, "coder")
    held = make(bus, "--named", "coder", "--path", "a.py")["package"]["wp_id"]
    offered = make(bus, "--named", "coder", "--path", "b.py")["package"]["wp_id"]
    change(bus, "coder", "take", held, "--in", "30m")
    change(bus, "coder", "note", held, "Checkpoint")
    bus.tick(5 * MINUTE)
    bus.tick(5 * MINUTE)
    assert bus.sql("SELECT state FROM members WHERE id = ?", predecessor) == [{"state": "unreachable"}]
    before = package(bus, held)
    assert before["state"] == "taken" and before["paths"][0]["locked"]
    assert bus.join("coder", succeed="coder")["state"] == "accepted"
    successor, = bus.sql("SELECT id FROM members WHERE role = 'coder' AND state = 'present'")
    assert successor["id"] != predecessor
    assert bus.sql("SELECT assignee_member_id FROM packages WHERE id = ?", held) == [
        {"assignee_member_id": successor["id"]}
    ]
    assert bus.sql("SELECT member_id FROM package_named WHERE package_id = ?", offered) == [
        {"member_id": successor["id"]}
    ]
    inherited = package(bus, held)
    for key in ("state", "paths", "note", "delivery_time"):
        assert inherited[key] == before[key]
    assert len(mail(bus, "coder", offered, "report")) == 1
    assert change(bus, "coder", "take", offered)["package"]["state"] == "taken"


def test_redeliver_updates_delivered_package_without_rework(two: Bus) -> None:
    wp_id = make(two, "--named", "coder", "--path", "a.py")["package"]["wp_id"]
    change(two, "coder", "take", wp_id)
    first = change(two, "coder", "deliver", wp_id, "--note", "v1")["package"]
    assert first["state"] == "delivered" and first["note"]["text"] == "v1"
    # D78: assignee can re-deliver directly without waiting for rework.
    second = change(two, "coder", "deliver", wp_id, "--note", "v2")["package"]
    assert second["state"] == "delivered" and second["note"]["text"] == "v2"
    reports = mail(two, "planner", wp_id, "report")
    assert any("v2" in msg["body"] for msg in reports)


def test_no_self_delivery_and_end_round_withdraws_offers(two: Bus) -> None:
    wp_id = make(two, "--path", "a.py")["package"]["wp_id"]
    offer_id = two.sql("SELECT id FROM messages WHERE kind = 'offer' AND about = ?", f"package:{wp_id}")[0]["id"]
    # Planner takes its own package: no self-delivery for take, deliver, or accept (D79).
    change(two, "planner", "take", wp_id)
    # Unacknowledged offer recipients are withdrawn when the round ends (D79).
    pending_recips = two.sql("SELECT * FROM recipients WHERE msg_id = ? AND withdrawn_ms IS NULL", offer_id)
    assert pending_recips == []
    change(two, "planner", "deliver", wp_id, "--note", "done")
    change(two, "planner", "accept", wp_id)
    assert mail(two, "planner", wp_id, "report") == []


def test_offer_overdue_warning_skipped_when_busy(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=60 * MINUTE)
    add_member(bus, "coder", poll_interval_ms=60 * MINUTE)
    wp_id = make(bus, "--named", "coder")["package"]["wp_id"]
    bus.call("busy", "--as", "coder", "20m", "--note", "working on another package")
    bus.tick(10 * MINUTE)
    assert bus.sql("SELECT id FROM messages WHERE kind = 'warning' AND about = ?", f"package:{wp_id}") == []
