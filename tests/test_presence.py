"""Presence: what the bus knows about whether a member is still there (plan section 8.4).

Members are put on the bus with `add_member`: joining is not what is tried here. A
member that never joined owes its interval from the moment it counts as last seen.
"""

from __future__ import annotations

from typing import Any

import pytest
from conftest import Bus, add_member, attempt

from agenthex import clock, pending
from agenthex.store import Store

MINUTE = 60_000
HOUR = 60 * MINUTE
SIXTY = 60_000
# Long enough that a member is never probed while a test runs.
UNBOTHERED = 10 * HOUR


def member_row(bus: Bus, role: str) -> dict[str, Any]:
    return bus.sql("SELECT * FROM members WHERE role = ?", role)[0]


def messages(bus: Bus, kind: str | None = None) -> list[dict[str, Any]]:
    if kind is None:
        return bus.sql("SELECT * FROM messages ORDER BY id")
    return bus.sql("SELECT * FROM messages WHERE kind = ? ORDER BY id", kind)


def recipients_of(bus: Bus, msg_id: int) -> list[str]:
    rows = bus.sql(
        "SELECT m.role FROM recipients r JOIN members m ON m.id = r.member_id"
        " WHERE r.msg_id = ? ORDER BY m.id",
        msg_id,
    )
    return [row["role"] for row in rows]


def facts(bus: Bus, *kinds: str) -> list[tuple[str, str, str | None]]:
    """The events of these kinds, in order: what each is about, and which member did it."""
    marks = ",".join("?" for _ in kinds)
    rows = bus.sql(
        "SELECT e.kind, e.ref, m.role FROM events e LEFT JOIN members m ON m.id = e.actor_member_id"
        f" WHERE e.kind IN ({marks}) ORDER BY e.id",
        *kinds,
    )
    return [(row["kind"], row["ref"], row["role"]) for row in rows]


def open_deadlines(bus: Bus) -> list[tuple[str, str, int]]:
    rows = bus.sql("SELECT rule, ref, due_ms FROM pending WHERE settled_ms IS NULL ORDER BY rule, ref")
    return [(row["rule"], row["ref"], row["due_ms"]) for row in rows]


def probes(bus: Bus, role: str) -> list[dict[str, Any]]:
    return [m for m in messages(bus, "probe") if role in m["to_spec"].split(",")]


# ---- the promise to keep checking


def test_a_member_that_keeps_calling_is_never_probed(bus: Bus) -> None:
    start = bus.clock.now()
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    for _ in range(10):
        bus.tick(50_000)
        bus.call("roster", "--as", "coder")
    assert bus.clock.now() == start + 500_000
    assert messages(bus) == []
    # It is the caller's last seen that moves, and nobody else's.
    coder = member_row(bus, "coder")
    assert (coder["state"], coder["last_seen_ms"]) == ("present", start + 500_000)
    assert member_row(bus, "planner")["last_seen_ms"] == start


def test_the_owners_commands_are_nobodys_call(bus: Bus) -> None:
    start = bus.clock.now()
    add_member(bus, "coder")
    bus.call("config")
    bus.call("log")
    bus.call("config", "set", "away_max", "12m")
    assert member_row(bus, "coder")["last_seen_ms"] == start


def test_a_member_silent_for_longer_than_its_interval_is_sent_a_probe_to_it_alone(bus: Bus) -> None:
    start = bus.clock.now()
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    planner = add_member(bus, "planner", poll_interval_ms=UNBOTHERED)

    assert bus.tick(SIXTY - 1) == 0
    assert messages(bus) == []
    assert bus.tick(1) == 1

    probe = messages(bus)[0]
    assert (probe["kind"], probe["sender_member_id"], probe["to_spec"]) == ("probe", None, "coder")
    assert (probe["about"], probe["created_ms"], probe["closed_ms"]) == (
        f"member:{coder}",
        start + SIXTY,
        None,
    )
    assert probe["body"]
    assert recipients_of(bus, probe["id"]) == ["coder"]
    assert probes(bus, "planner") == []
    assert facts(bus, "probe.sent") == [("probe.sent", f"msg:{probe['id']}", None)]
    # The probe waits one more interval, by `probe_factor`.
    assert open_deadlines(bus) == [
        ("member.quiet", str(planner), start + UNBOTHERED),
        ("probe.expire", str(probe["id"]), start + 2 * SIXTY),
    ]
    assert member_row(bus, "coder")["state"] == "present"


def test_no_second_probe_goes_out_while_one_is_open(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.call("config", "set", "probe_factor", "4")  # the probe stays open for four intervals
    bus.tick(SIXTY)
    first = messages(bus, "probe")[0]["id"]

    for _ in range(3):
        assert bus.tick(SIXTY) == 0
    assert [m["id"] for m in messages(bus, "probe")] == [first]

    # Even a quiet deadline that passed behind the open probe sends nothing.
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            pending.arm(store, pending.MEMBER_QUIET, coder, bus.clock.now() - 1)
    assert bus.tick(1) == 1
    assert [m["id"] for m in messages(bus, "probe")] == [first]

    assert bus.tick(SIXTY) == 1
    assert member_row(bus, "coder")["state"] == "unreachable"


# ---- answering a probe


def test_a_probe_is_answered_by_any_call_the_member_makes(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    bus.tick(SIXTY)
    probe = messages(bus, "probe")[0]["id"]
    bus.tick(30_000)  # half of the probe's time has passed

    bus.call("roster", "--as", "coder")

    now = bus.clock.now()
    assert bus.sql("SELECT * FROM receipts") == [
        {"msg_id": probe, "member_id": coder, "acked_ms": now, "verdict": None, "note": None}
    ]
    assert facts(bus, "message.acknowledged") == [("message.acknowledged", f"msg:{probe}", "coder")]
    assert ("probe.expire", str(probe), now) not in open_deadlines(bus)
    # Nothing else was sent; and the member is not marked unreachable after all.
    assert len(messages(bus)) == 1
    assert facts(bus, "member.unreachable", "member.back") == []
    # Its promise runs again from that call.
    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1
    assert len(probes(bus, "coder")) == 2


def test_a_probe_is_answered_by_acknowledging_it(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.tick(SIXTY)
    probe = messages(bus, "probe")[0]["id"]

    out = bus.call("ack", "--as", "coder", "--msg-id", probe)

    assert out["msg_id"] == probe
    assert bus.sql("SELECT msg_id, member_id FROM receipts") == [
        {"msg_id": probe, "member_id": coder}
    ]
    bus.tick(SIXTY)  # when the first probe would have expired
    assert member_row(bus, "coder")["state"] == "present"
    assert facts(bus, "member.unreachable") == []


# ---- unreachable, and back


@pytest.mark.parametrize(
    "factor, expires_after",
    [(None, 2 * SIXTY), ("2", 3 * SIXTY), ("0.5", 90_000)],
)
def test_a_probe_not_answered_in_time_marks_the_member_unreachable(
    bus: Bus, factor: str | None, expires_after: int
) -> None:
    if factor is not None:
        bus.call("config", "set", "probe_factor", factor)
    start = bus.clock.now()
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    bus.tick(SIXTY)  # the probe goes out
    probe = messages(bus, "probe")[0]["id"]
    before = member_row(bus, "coder")

    assert bus.tick(expires_after - SIXTY - 1) == 0
    assert member_row(bus, "coder")["state"] == "present"
    assert bus.tick(1) == 1

    after = member_row(bus, "coder")
    assert after["state"] == "unreachable"
    # A member that was holding nothing is otherwise untouched.
    assert {k: v for k, v in after.items() if k != "state"} == {
        k: v for k, v in before.items() if k != "state"
    }
    assert facts(bus, "member.unreachable") == [("member.unreachable", f"member:{coder}", None)]
    assert facts(bus, "ask.hold_ended") == []
    # The others are told; the member itself is sent nothing.
    told = messages(bus, "notice")
    assert len(told) == 1
    assert recipients_of(bus, told[0]["id"]) == ["planner"]
    assert (told[0]["about"], told[0]["sender_member_id"]) == (f"member:{coder}", None)
    assert "coder" in told[0]["body"] and "unreachable" in told[0]["body"]
    # The probe is over, and nothing is waited for any more.
    assert messages(bus, "probe")[0]["closed_ms"] == bus.clock.now()
    assert [d for d in open_deadlines(bus) if d[1] in (str(coder), str(probe))] == []

    # An unreachable member is not asked again.
    assert bus.tick(HOUR) == 0
    assert len(messages(bus)) == 2


def test_only_present_members_are_told(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "ghost", poll_interval_ms=UNBOTHERED, state="unreachable")
    add_member(bus, "quitter", state="left")

    bus.tick(SIXTY)
    bus.tick(SIXTY)

    assert member_row(bus, "coder")["state"] == "unreachable"
    assert messages(bus, "notice") == []  # nobody present to tell: nothing is sent
    assert facts(bus, "member.unreachable") == [("member.unreachable", f"member:{coder}", None)]


def test_an_unreachable_member_that_calls_again_is_back(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    bus.tick(SIXTY)
    bus.tick(SIXTY)
    assert member_row(bus, "coder")["state"] == "unreachable"
    assert bus.tick(SIXTY) == 0

    out = bus.call("roster", "--as", "coder")  # its credential was never revoked

    assert [(m["role"], m["state"]) for m in out["members"]] == [
        ("coder", "present"),
        ("planner", "present"),
    ]
    assert member_row(bus, "coder")["last_seen_ms"] == bus.clock.now()
    assert facts(bus, "member.back") == [("member.back", f"member:{coder}", "coder")]
    told = messages(bus, "notice")[1:]
    assert len(told) == 1
    assert recipients_of(bus, told[0]["id"]) == ["planner"]
    assert (told[0]["about"], told[0]["sender_member_id"]) == (f"member:{coder}", None)
    assert "coder is back" in told[0]["body"]
    # Its promise runs again from that call.
    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1
    assert len(probes(bus, "coder")) == 2


def test_a_member_comes_back_on_a_bus_where_nobody_can_be_told(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.tick(SIXTY)
    bus.tick(SIXTY)
    assert member_row(bus, "coder")["state"] == "unreachable"

    bus.call("roster", "--as", "coder")

    assert member_row(bus, "coder")["state"] == "present"
    assert len(messages(bus)) == 1  # the probe, and nothing else
    assert facts(bus, "member.back") == [("member.back", f"member:{coder}", "coder")]


# ---- away


def test_away_is_cut_to_away_max_and_the_call_says_so(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    start = bus.clock.now()

    out = bus.call("away", "--as", "coder", "2h", "--note", "full test suite")

    until = start + 30 * MINUTE
    assert out == {
        "ok": True,
        "role": "coder",
        "away_until": clock.iso(until),
        "away_until_ms": until,
        "capped": True,
        "note": "full test suite",
    }
    row = member_row(bus, "coder")
    assert (row["state"], row["away_until_ms"], row["away_note"]) == (
        "present",
        until,
        "full test suite",
    )
    assert facts(bus, "member.away") == [("member.away", f"member:{coder}", "coder")]

    # The cap is the owner's to move.
    bus.call("config", "set", "away_max", "10m")
    out = bus.call("away", "--as", "coder", "20m")
    assert (out["capped"], out["away_until_ms"]) == (True, start + 10 * MINUTE)
    out = bus.call("away", "--as", "coder", "5m", "--note", "quick")
    assert (out["capped"], out["away_until_ms"], out["note"]) == (False, start + 5 * MINUTE, "quick")


def test_an_away_member_is_sent_no_probe_until_one_interval_after_the_declared_time(
    bus: Bus,
) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.call("away", "--as", "coder", "20m", "--note", "full test suite")

    for ms in (5 * MINUTE, 5 * MINUTE, 5 * MINUTE, 4 * MINUTE, 59_000, 1_000):
        assert bus.tick(ms) == 0
    assert messages(bus) == []
    assert member_row(bus, "coder")["state"] == "present"

    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1  # it has not called: probed one interval after the declared time
    assert recipients_of(bus, messages(bus, "probe")[0]["id"]) == ["coder"]


def test_the_next_call_ends_the_away_and_nothing_is_counted_against_the_member(bus: Bus) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    start = bus.clock.now()
    bus.call("away", "--as", "coder", "20m", "--note", "full test suite")
    bus.tick(5 * MINUTE)

    out = bus.call("roster", "--as", "coder")

    assert "away" not in next(m for m in out["members"] if m["role"] == "coder")
    row = member_row(bus, "coder")
    assert (row["away_until_ms"], row["away_note"], row["last_seen_ms"]) == (
        None,
        None,
        start + 5 * MINUTE,
    )
    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1  # the interval runs again from that call
    assert len(probes(bus, "coder")) == 1


def test_an_away_member_that_never_comes_back_is_marked_unreachable(bus: Bus) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.call("away", "--as", "coder", "20m", "--note", "full test suite")

    bus.tick(21 * MINUTE)  # probed one interval after the declared time
    bus.tick(SIXTY)

    row = member_row(bus, "coder")
    assert (row["state"], row["away_until_ms"], row["away_note"]) == ("unreachable", None, None)


def test_a_call_that_fails_changes_nothing_not_even_the_presence_of_the_caller(bus: Bus) -> None:
    """The settling of a call and the operation it asked for are one transaction (plan
    section 6.2). A call that fails is rolled back whole, the caller's own proof of life
    with it: what stands afterwards is what stood before."""
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    start = bus.clock.now()
    bus.call("away", "--as", "coder", "20m", "--note", "full test suite")
    bus.tick(5 * MINUTE)

    code, out = attempt(bus, "away", "--as", "coder", "abc")

    assert (code, out["error"]["code"]) == (2, "invalid_argument")
    row = member_row(bus, "coder")
    assert (row["away_until_ms"], row["last_seen_ms"]) == (start + 20 * MINUTE, start)


def test_an_ask_an_away_member_held_goes_back_to_the_others_when_it_is_marked_unreachable(
    bus: Bus,
) -> None:
    """When the holder of an ask is marked unreachable, its hold ends at once (I13)."""
    bus.call("config", "set", "ask_hold", "2h")
    bus.call("config", "set", "due.question", "2h")
    bus.call("config", "set", "hard_due.question", "3h")
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    add_member(bus, "reviewer", poll_interval_ms=UNBOTHERED)
    sent = bus.call(
        "send", "--as", "planner", "--to", "coder,reviewer", "--kind", "question",
        "--body", "Who reviews this?", "--answer", "one",
    )
    ask = sent["msg_id"]
    assert [m["msg_id"] for m in bus.inbox("coder")] == [ask]  # coder took it first
    assert bus.inbox("reviewer") == []  # and it is kept from reviewer meanwhile

    bus.call("away", "--as", "coder", "20m")
    bus.tick(21 * MINUTE)
    bus.tick(SIXTY)

    assert member_row(bus, "coder")["state"] == "unreachable"
    row = bus.sql("SELECT * FROM messages WHERE id = ?", ask)[0]
    assert (row["holder_member_id"], row["hold_until_ms"], row["closed_ms"]) == (None, None, None)
    assert facts(bus, "ask.hold_ended") == [("ask.hold_ended", f"msg:{ask}", None)]
    assert [d for d in open_deadlines(bus) if d[0] == "ask.hold"] == []
    assert ask in [m["msg_id"] for m in bus.inbox("reviewer")]  # back to the others


# ---- the roster


def test_roster_shows_each_member_and_how_it_stands(bus: Bus) -> None:
    start = bus.clock.now()
    add_member(
        bus, "planner", platform="zcode", characteristics="plans and reviews",
        responsibilities="the plan and the reviews", poll_interval_ms=5 * MINUTE,
    )
    add_member(
        bus, "coder", platform="codex", characteristics="writes code fast",
        responsibilities="the implementation", poll_interval_ms=SIXTY,
    )
    add_member(bus, "ghost", poll_interval_ms=SIXTY)
    add_member(bus, "quitter", state="left")
    bus.call("away", "--as", "coder", "20m", "--note", "full test suite")
    bus.tick(SIXTY)
    bus.tick(SIXTY)  # ghost has not been heard of since; coder's away still holds

    out = bus.call("roster", "--as", "planner")

    now = bus.clock.now()
    shown = ("role", "platform", "characteristics", "responsibilities", "poll_interval_ms", "state", "last_seen")
    members = [{k: m[k] for k in shown} for m in out["members"]]
    assert members == [
        {
            "role": "planner", "platform": "zcode", "characteristics": "plans and reviews",
            "responsibilities": "the plan and the reviews", "poll_interval_ms": 5 * MINUTE,
            "state": "present", "last_seen": clock.iso(now),
        },
        {
            "role": "coder", "platform": "codex", "characteristics": "writes code fast",
            "responsibilities": "the implementation", "poll_interval_ms": SIXTY,
            "state": "present", "last_seen": clock.iso(start),
        },
        {
            "role": "ghost", "platform": "codex", "characteristics": "writes and reads code",
            "responsibilities": "what it is asked", "poll_interval_ms": SIXTY,
            "state": "unreachable", "last_seen": clock.iso(start),
        },
    ]
    # `away` is a mark on a member, shown only on the member that carries it.
    assert out["members"][1]["away"] == {"until": clock.iso(start + 20 * MINUTE), "note": "full test suite"}
    assert ["away" in m for m in out["members"]] == [False, True, False]


# ---- the facts it leaves


def test_presence_leaves_a_fact_for_each_step(bus: Bus) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.call("away", "--as", "coder", "5m")
    bus.tick(5 * MINUTE)
    bus.tick(SIXTY)
    bus.tick(SIXTY)
    bus.call("roster", "--as", "coder")
    probe = messages(bus, "probe")[0]["id"]

    assert facts(bus, "member.away", "probe.sent", "member.unreachable", "member.back") == [
        ("member.away", f"member:{coder}", "coder"),
        ("probe.sent", f"msg:{probe}", None),
        ("member.unreachable", f"member:{coder}", None),
        ("member.back", f"member:{coder}", "coder"),
    ]
