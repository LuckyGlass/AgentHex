"""The owner's commands (plan sections 8.10 and 13): the key, the settings, closing, ejecting, the log."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Bus, add_member, attempt

from agenthex import clock, identity

MINUTE = 60_000
HOUR = 60 * MINUTE
SIXTY = 60_000
# Long enough that a member is never probed while a test runs.
UNBOTHERED = 10 * HOUR
BAD_ARGUMENT = "invalid_argument"


def row(bus: Bus, role: str) -> dict[str, Any]:
    return bus.sql("SELECT * FROM members WHERE role = ?", role)[0]


def bus_facts(bus: Bus) -> list[tuple[str, str]]:
    return [(e["kind"], e["ref"]) for e in bus.sql("SELECT * FROM events WHERE ref = 'bus' ORDER BY id")]


def told(bus: Bus, kind: str) -> list[dict[str, Any]]:
    """The messages of a kind that the System sent, each with the members it went to."""
    out = []
    for message in bus.sql("SELECT * FROM messages WHERE kind = ? ORDER BY id", kind):
        message["to"] = [
            r["role"]
            for r in bus.sql(
                "SELECT m.role FROM recipients r JOIN members m ON m.id = r.member_id"
                " WHERE r.msg_id = ? ORDER BY m.id",
                message["id"],
            )
        ]
        out.append(message)
    return out


def applicant(bus: Bus, role: str) -> Path:
    """The profile of an applicant, as `join` reads it: everything it has to say."""
    path = bus.workspace / f"{role}.json"
    path.write_text(
        json.dumps(
            {
                "role": role,
                "platform": "codex",
                "characteristics": "writes and reads code",
                "responsibilities": "what it is asked",
                "poll_interval": "5m",
            }
        ),
        encoding="utf-8",
    )
    return path


# ---- the key


def test_key_rotate_prints_a_new_key_once_and_members_keep_working(bus: Bus) -> None:
    add_member(bus, "coder")
    old = bus.key
    assert bus.sql("SELECT key_hash FROM bus")[0]["key_hash"] == identity.token_hash(old)

    out = bus.call("key", "rotate")

    new = out["key"]
    assert out == {"ok": True, "key": new, "shown_once": True}
    assert isinstance(new, str) and len(new) >= 32 and new != old
    after = bus.sql("SELECT key_hash FROM bus")[0]["key_hash"]
    assert after == identity.token_hash(new)
    assert after != identity.token_hash(old)
    # The new key is in no file of the bus, and no command prints it again.
    for path in sorted(bus.dir.rglob("*")):
        if path.is_file():
            assert new.encode("utf-8") not in path.read_bytes(), path.name
    for args in (("config",), ("log",), ("roster", "--as", "coder")):
        assert new not in json.dumps(bus.call(*args)), args
    assert bus_facts(bus)[-1] == ("key.rotated", "bus")
    # Admitted members keep working: their credentials are their own (D04).
    assert attempt(bus, "roster", "--as", "coder")[0] == 0
    assert bus.call("busy", "--as", "coder", "5m")["role"] == "coder"


def test_the_old_key_no_longer_works_for_a_join_request(bus: Bus) -> None:
    add_member(bus, "coder")
    profile = applicant(bus, "latecomer")
    new = bus.call("key", "rotate")["key"]
    before = len(bus.sql("SELECT * FROM messages"))

    code, out = attempt(bus, "join", "--as", "latecomer", "--profile", profile, "--key", bus.key)

    assert code == 1
    assert out["ok"] is False
    assert len(bus.sql("SELECT * FROM messages")) == before  # no request was made
    assert bus.sql("SELECT * FROM members WHERE role = 'latecomer'") == []

    code, out = attempt(bus, "join", "--as", "latecomer", "--profile", profile, "--key", new)
    assert code == 0
    assert len(bus.sql("SELECT * FROM messages")) == before + 1  # the new key does


# ---- the settings


def test_a_changed_setting_is_announced_to_every_present_member(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    add_member(bus, "ghost", state="unreachable")
    bus.tick(MINUTE)

    out = bus.call("config", "set", "busy_max", "45m")

    assert out == {"ok": True, "key": "busy_max", "value": 45 * MINUTE}
    notices = told(bus, "notice")
    assert len(notices) == 1
    notice = notices[0]
    assert (notice["sender_member_id"], notice["to"]) == (None, ["coder", "planner"])
    assert (notice["about"], notice["created_ms"]) == ("setting:busy_max", bus.clock.now())
    assert "busy_max" in notice["body"] and "45m" in notice["body"]
    assert ("config.changed", "setting:busy_max") in [
        (e["kind"], e["ref"]) for e in bus.sql("SELECT * FROM events")
    ]


def test_the_deadline_of_a_kind_is_announced_in_units(bus: Bus) -> None:
    add_member(bus, "coder")
    bus.call("config", "set", "due.question", "7m")
    body = told(bus, "notice")[0]["body"]
    assert "due.question" in body and "7m" in body
    assert "420000" not in body


def test_a_change_is_recorded_though_nobody_is_there_to_be_told(bus: Bus) -> None:
    bus.call("config", "set", "ask_hold", "1m")
    assert bus.sql("SELECT * FROM messages") == []
    assert ("config.changed", "setting:ask_hold") in [
        (e["kind"], e["ref"]) for e in bus.sql("SELECT * FROM events")
    ]


# ---- closing


def test_close_puts_an_open_bus_into_closing_and_tells_present_members(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    add_member(bus, "ghost", state="unreachable")

    out = bus.call("close")

    assert out == {"ok": True, "state": "closing"}
    assert bus.sql("SELECT state, closed_ms FROM bus")[0] == {"state": "closing", "closed_ms": None}
    assert bus_facts(bus) == [("bus.created", "bus"), ("bus.closing", "bus")]
    notices = told(bus, "notice")
    assert len(notices) == 1
    assert notices[0]["sender_member_id"] is None
    assert notices[0]["to"] == ["coder", "planner"]
    assert "closing" in notices[0]["body"] and "handoff" in notices[0]["body"]
    # Members leave one by one: they still work on a closing bus.
    assert attempt(bus, "roster", "--as", "coder")[0] == 0


def test_closing_again_says_so_and_tells_nobody_twice(bus: Bus) -> None:
    add_member(bus, "coder")
    bus.call("close")
    bus.tick(MINUTE)

    out = bus.call("close")

    assert out == {"ok": True, "state": "closing", "already_closing": True}
    assert len(bus.sql("SELECT * FROM messages")) == 1
    assert bus_facts(bus) == [("bus.created", "bus"), ("bus.closing", "bus")]


def test_close_on_a_bus_where_nobody_is_left_closes_it_at_once(bus: Bus) -> None:
    out = bus.call("close")

    assert out == {"ok": True, "state": "closed"}
    assert bus.sql("SELECT state, closed_ms FROM bus")[0] == {"state": "closed", "closed_ms": bus.clock.now()}
    assert bus_facts(bus) == [("bus.created", "bus"), ("bus.closing", "bus"), ("bus.closed", "bus")]
    assert bus.sql("SELECT * FROM messages") == []  # nobody to tell
    # A closed bus stays readable, and is not closed again.
    assert attempt(bus, "config")[0] == 0
    assert attempt(bus, "log")[0] == 0
    code, refused = attempt(bus, "close")
    assert (code, refused["error"]["code"]) == (1, "bus_closed")


def test_a_closing_bus_waits_for_a_member_that_is_unreachable(bus: Bus) -> None:
    """It closes when nobody is left on the bus, `present` or `unreachable` (I32): an
    unreachable member may come back, and a closed bus is read-only."""
    add_member(bus, "coder", state="unreachable")

    assert bus.call("close") == {"ok": True, "state": "closing"}

    # ...until the owner ejects it, or it returns and leaves.
    bus.call("admin", "eject", "coder", "--reason", "the owner is done", "--confirm", "coder")
    assert bus.sql("SELECT state, closed_ms FROM bus")[0] == {
        "state": "closed",
        "closed_ms": bus.clock.now(),
    }
    assert bus_facts(bus)[-1] == ("bus.closed", "bus")


def test_a_closing_bus_closes_when_its_last_member_leaves(bus: Bus) -> None:
    add_member(bus, "coder")
    bus.call("close")

    out = bus.call("leave", "--as", "coder", "--handoff", "all done")

    assert out["bus"] == "closed"
    assert bus.sql("SELECT state FROM bus")[0]["state"] == "closed"
    assert bus_facts(bus)[-1] == ("bus.closed", "bus")


@pytest.mark.parametrize("state", ["left", "replaced", "ejected"])
def test_the_credential_of_a_member_that_is_gone_works_on_no_bus_at_all(bus: Bus, state: str) -> None:
    add_member(bus, "coder", state=state)
    assert bus.call("close")["state"] == "closed"

    code, out = attempt(bus, "roster", "--as", "coder")

    assert (code, out["error"]["code"]) == (1, "credential_revoked")


# ---- ejecting


def test_eject_needs_a_reason(bus: Bus) -> None:
    add_member(bus, "coder")
    argv = ["admin", "eject", "coder", "--confirm", "coder"]
    assert attempt(bus, *argv)[0] == 2
    for nothing in ("", "   "):
        code, out = attempt(bus, *argv[:3], "--reason", nothing, *argv[3:])
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
    assert row(bus, "coder")["state"] == "present"


def test_the_confirmation_repeats_the_role(bus: Bus) -> None:
    add_member(bus, "coder")
    for confirm in (None, "planner", "Coder"):
        argv = ["admin", "eject", "coder", "--reason", "why"]
        code, out = attempt(bus, *(argv + ["--confirm", confirm] if confirm else argv))
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT), confirm
        assert out["error"]["details"]["confirm"] == "coder"
    assert row(bus, "coder")["state"] == "present"
    assert bus.sql("SELECT * FROM messages") == []


@pytest.mark.parametrize("role", ["nobody", "quitter"])
def test_a_role_that_is_not_on_the_bus_is_refused(bus: Bus, role: str) -> None:
    add_member(bus, "quitter", state="left")
    code, out = attempt(bus, "admin", "eject", role, "--reason", "why", "--confirm", role)
    assert (code, out["error"]["code"]) == (1, "unknown_role")


def test_eject_removes_the_member_tells_the_others_and_closes_its_inbox(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "ghost", poll_interval_ms=UNBOTHERED, state="unreachable")
    bus.tick(SIXTY)  # coder has said nothing since: there is a probe in its inbox

    out = bus.call("admin", "eject", "coder", "--reason", "  it never votes  ", "--confirm", "coder")

    assert out == {"ok": True, "role": "coder", "state": "ejected", "reason": "it never votes"}
    gone = row(bus, "coder")
    assert (gone["state"], gone["left_ms"], gone["left_note"]) == (
        "ejected",
        bus.clock.now(),
        "it never votes",
    )
    facts = [(e["kind"], e["ref"]) for e in bus.sql("SELECT * FROM events")]
    assert ("member.ejected", f"member:{coder}") in facts
    # The others that are present are told, with the reason.
    notices = told(bus, "notice")
    assert len(notices) == 1
    assert (notices[0]["sender_member_id"], notices[0]["to"]) == (None, ["planner"])
    assert notices[0]["about"] == f"member:{coder}"
    assert "coder" in notices[0]["body"] and "it never votes" in notices[0]["body"]
    # Its inbox is closed to it, and nothing more is waited for from it.
    assert bus.sql("SELECT COUNT(*) AS n FROM recipients WHERE member_id = ? AND withdrawn_ms IS NULL", coder) == [
        {"n": 0}
    ]
    assert bus.sql(
        "SELECT id FROM pending WHERE ref = ? AND settled_ms IS NULL", str(coder)
    ) == []
    # It is off the roster, and its credential works no more.
    roster = bus.call("roster", "--as", "planner")["members"]
    assert [m["role"] for m in roster] == ["planner", "ghost"]
    code, refused = attempt(bus, "roster", "--as", "coder")
    assert (code, refused["error"]["code"]) == (1, "credential_revoked")


# ---- the log


def report(bus: Bus, body: str, tag: str | None = None) -> int:
    argv = ["send", "--as", "planner", "--to", "coder", "--kind", "report", "--body", body]
    return bus.call(*argv, *(["--tag", tag] if tag else []))["msg_id"]


def test_log_shows_the_whole_log_with_receipts(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    add_member(bus, "reviewer")
    first = report(bus, "first", tag="review")
    second = bus.call(
        "send", "--as", "planner", "--to", "coder,reviewer", "--kind", "question", "--body", "second"
    )["msg_id"]
    bus.tick(MINUTE)
    bus.call("config", "set", "busy_max", "45m")
    notice = bus.sql("SELECT id FROM messages WHERE kind = 'notice'")[0]["id"]
    bus.call("ack", "--as", "coder", "--msg-id", first, "--note", "seen")

    listed = bus.call("log")["messages"]

    assert [m["msg_id"] for m in listed] == [first, second, notice]
    assert listed[0] == {
        "msg_id": first,
        "created_at": clock.iso(bus.clock.now() - MINUTE),
        "sender": "planner",
        "kind": "report",
        "body": "first",
        "recipients": ["coder"],
        "tag": "review",
        "acks": {"coder": {"acked_at": clock.iso(bus.clock.now()), "verdict": None, "note": "seen"}},
        "outcome": None,
    }
    assert (listed[1]["recipients"], listed[1]["acks"]) == (["coder", "reviewer"], {})
    assert (listed[2]["sender"], listed[2]["kind"], listed[2]["about"]) == (
        "System",
        "notice",
        "setting:busy_max",
    )
    assert bus.call("log") == {"ok": True, "messages": listed}  # a read: the same again


def test_log_shows_a_vote_as_the_receipt_it_is(bus: Bus) -> None:
    add_member(bus, "coder")
    profile = applicant(bus, "latecomer")
    request = bus.call("join", "--as", "latecomer", "--profile", profile, "--key", bus.key)["request"]
    bus.call("vote", "--as", "coder", "--msg-id", request, "--accept")

    proposal = next(m for m in bus.call("log")["messages"] if m["msg_id"] == request)

    assert proposal["sender"] == "System"
    assert proposal["acks"]["coder"]["verdict"] == "accept"


def test_log_filters_by_tag_starting_id_and_limit(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    ids = [report(bus, f"m{i}", "review" if i in (1, 3) else None) for i in range(4)]

    def listed(*flags: Any) -> list[int]:
        return [m["msg_id"] for m in bus.call("log", *flags)["messages"]]

    assert listed() == ids
    assert listed("--tag", "review") == [ids[1], ids[3]]
    assert listed("--tag", "nothing") == []
    assert listed("--after", ids[1]) == [ids[2], ids[3]]
    assert listed("--after", ids[3]) == []
    # The limit keeps the newest, shown oldest first, as the predecessor's log did.
    assert listed("--limit", 2) == ids[-2:]
    assert listed("--limit", 1) == ids[-1:]
    assert listed("--after", ids[0], "--limit", 2) == [ids[2], ids[3]]
    assert listed("--tag", "review", "--after", ids[1]) == [ids[3]]


def test_the_log_of_a_quiet_bus_leaves_the_store_as_it_was(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    report(bus, "one")
    store = bus.dir / "bus.sqlite3"
    before = store.read_bytes()

    bus.call("log")

    assert store.read_bytes() == before


def test_log_needs_no_credential(bus: Bus) -> None:
    assert bus.call("log") == {"ok": True, "messages": []}

