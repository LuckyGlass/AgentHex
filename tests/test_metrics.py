"""Owner figures and advice, through the CLI and a manual clock."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agenthex import clock
from agenthex.store import DB_FILE, Store
from conftest import MINUTE, Bus, add_member

SECOND = clock.SECOND
LONG_POLL = 6 * clock.HOUR
EMPTY_SPREAD = {"count": 0, "median_ms": None, "p90_ms": None, "buckets": []}


def set_config(bus: Bus, **settings: str) -> None:
    for key, value in settings.items():
        bus.call("config", "set", key, value)


def figures(bus: Bus) -> dict:
    return bus.call("metrics")["figures"]


def signal(bus: Bus, setting: str) -> list[dict]:
    return [row for row in bus.call("metrics")["advice"] if row["setting"] == setting]


def add_regular_members(bus: Bus, *roles: str) -> None:
    for role in roles:
        add_member(bus, role, poll_interval_ms=LONG_POLL)


def check_advice(
    bus: Bus, setting: str, verdict: str, key: str, samples: int, matches: int,
) -> dict:
    share = matches / samples
    line = share / 2
    set_config(bus, **{"advice.min_samples": str(samples + 1), key: str(line)})
    assert signal(bus, setting) == []
    set_config(bus, **{"advice.min_samples": str(samples), key: str(share)})
    assert signal(bus, setting) == []
    set_config(bus, **{key: str(line)})
    item, = signal(bus, setting)
    assert (item["setting"], item["verdict"], item["samples"], item["share"], item["line"]) == (
        setting, verdict, samples, share, line,
    )
    assert item["rule"] and item["says"] and str(matches) in item["says"]
    assert sorted(item["figures"].values()) == sorted((matches, samples))
    return item


def reply(bus: Bus, role: str, msg_id: int) -> None:
    bus.send(role, "planner", "An answer.", kind="report", reply_to=msg_id)


def request(bus: Bus, role: str) -> int:
    profile = bus.workspace / f"{role}.json"
    profile.write_text(json.dumps({
        "role": role, "platform": "codex", "characteristics": "reviews code",
        "responsibilities": "the code under review", "poll_interval": "1h",
    }), encoding="utf-8")
    return bus.call("join", "--as", role, "--profile", profile, "--key", bus.key)["request"]


def make(bus: Bus, title: str, *flags: str) -> int:
    return bus.call("wp", "open", "--as", "planner", title, "--spec", "Hand over the changes.", *flags)[
        "package"
    ]["wp_id"]


def package(bus: Bus, action: str, role: str, wp_id: int, *flags: str) -> dict:
    return bus.call("wp", action, "--as", role, wp_id, *flags)["package"]


def test_empty_bus_has_zero_figures_and_no_advice(bus: Bus) -> None:
    payload = bus.call("metrics")
    result = payload["figures"]
    assert payload["advice"] == []
    assert result["since"] == result["until"] == clock.iso(bus.clock.now())
    assert result["asks"] == {
        "sent": 0, "answered": 0, "late": 0, "withdrawn": 0, "wait": EMPTY_SPREAD, "fetch_delay": EMPTY_SPREAD,
        "holds": 0, "holds_ran_out": 0,
        "answered_by_holder_after_the_hold": 0, "answered_by_another_after_the_hold": 0,
        "by_kind": {"question": {
            "answered": 0, "late": 0, "withdrawn": 0, "withdrawn_then_sent_again_and_answered": 0,
        }},
    }
    for section, spreads in (
        ("proposals", {"time_to_pass"}), ("packages", {"made_to_taken", "taken_to_delivered"}),
        ("presence", set()), ("warnings", set()),
    ):
        assert result[section]
        assert all(value == (EMPTY_SPREAD if key in spreads else 0) for key, value in result[section].items())
    assert result["locks"] == {"packages": []}


def held_ask(bus: Bus, body: str, *, fetch_delay: int, answerer: str) -> None:
    msg_id = bus.send("planner", "coder,reviewer", body, answer="one")["msg_id"]
    bus.tick(fetch_delay)
    assert msg_id in {message["msg_id"] for message in bus.inbox("coder")}
    bus.tick(3 * SECOND)
    reply(bus, answerer, msg_id)


def test_asks_are_counted_per_ask_and_retries_match_exactly(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder", "reviewer")
    set_config(bus, **{"ask_hold": "3s", "due.question": "6s", "hard_due.question": "10s"})
    direct = bus.send("planner", "coder", "Direct ask")["msg_id"]
    bus.tick(SECOND)
    reply(bus, "coder", direct)

    to_each = bus.send("planner", "coder,reviewer", "Two answers", answer="each")["msg_id"]
    bus.tick(2 * SECOND)
    reply(bus, "coder", to_each)
    bus.tick(5 * SECOND)
    reply(bus, "reviewer", to_each)
    held_ask(bus, "Holder answers", fetch_delay=SECOND, answerer="coder")
    held_ask(bus, "Other answers", fetch_delay=0, answerer="reviewer")
    held_ask(bus, "Holder again", fetch_delay=0, answerer="coder")

    bus.send("planner", "coder", "Exact body")
    bus.send("planner", "coder", "No retry")
    bus.tick(10 * SECOND)
    wrong_recipient = bus.send("planner", "reviewer", "Exact body")["msg_id"]
    reply(bus, "reviewer", wrong_recipient)
    different_body = bus.send("planner", "coder", "No retry ")["msg_id"]
    reply(bus, "coder", different_body)
    assert figures(bus)["asks"]["by_kind"]["question"]["withdrawn_then_sent_again_and_answered"] == 0
    retry = bus.send("planner", "coder", "Exact body")["msg_id"]
    reply(bus, "coder", retry)

    result = figures(bus)["asks"]
    assert {key: result[key] for key in ("sent", "answered", "withdrawn", "late", "holds", "holds_ran_out")} == {
        "sent": 10, "answered": 8, "withdrawn": 2, "late": 1, "holds": 3, "holds_ran_out": 3,
    }
    assert result["by_kind"]["question"] == {
        "answered": 8, "late": 1, "withdrawn": 2, "withdrawn_then_sent_again_and_answered": 1,
    }
    assert result["answered_by_holder_after_the_hold"] == 2
    assert result["answered_by_another_after_the_hold"] == 1
    assert result["wait"]["count"] == 8
    assert result["wait"]["p90_ms"] == 7 * SECOND
    assert result["fetch_delay"]["count"] == 3
    assert result["fetch_delay"]["p90_ms"] == SECOND
    set_config(bus, **{"advice.too_long_share": "0.1"})
    # Both hold rules qualify, but only the larger share speaks.
    check_advice(bus, "due.question", "out_of_step", "advice.late_share", 8, 1)
    check_advice(bus, "hard_due.question", "too_short", "advice.too_short_share", 2, 1)
    set_config(bus, **{"advice.min_samples": "3"})
    hold, = signal(bus, "ask_hold")
    assert (hold["verdict"], hold["samples"], hold["share"], hold["line"]) == ("too_short", 3, 2 / 3, 0.25)
    set_config(bus, **{"advice.too_long_share": "1"})
    check_advice(bus, "ask_hold", "too_short", "advice.too_short_share", 3, 2)
    set_config(bus, **{"advice.too_short_share": "1"})
    check_advice(bus, "ask_hold", "too_long", "advice.too_long_share", 3, 1)


def test_early_release_is_not_a_hold_that_ran_out(bus: Bus) -> None:
    add_regular_members(bus, "planner", "reviewer")
    add_member(bus, "coder", poll_interval_ms=SECOND)
    set_config(bus, ask_hold="10s")
    msg_id = bus.send("planner", "coder,reviewer", "Hold this", answer="one")["msg_id"]
    bus.inbox("coder")
    bus.tick(SECOND)
    bus.tick(SECOND)
    reply(bus, "reviewer", msg_id)
    result = figures(bus)["asks"]
    assert (result["holds"], result["holds_ran_out"], result["answered_by_another_after_the_hold"]) == (1, 0, 0)


def test_equal_hold_signals_give_no_advice(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder", "reviewer")
    set_config(bus, **{
        "ask_hold": "3s", "advice.min_samples": "2",
        "advice.too_short_share": "0.1", "advice.too_long_share": "0.1",
    })
    held_ask(bus, "Holder", fetch_delay=0, answerer="coder")
    held_ask(bus, "Other", fetch_delay=0, answerer="reviewer")
    assert signal(bus, "ask_hold") == []


def test_ask_spread_has_median_nearest_rank_and_inclusive_bounds(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    set_config(bus, **{"due.question": "1h", "hard_due.question": "2h"})
    for delay in (MINUTE, 5 * MINUTE, 15 * MINUTE, 16 * MINUTE):
        msg_id = bus.send("planner", "coder", "Take your time")["msg_id"]
        bus.tick(delay)
        reply(bus, "coder", msg_id)
    result = figures(bus)["asks"]
    assert result["wait"] == {
        "count": 4, "median_ms": 10 * MINUTE, "p90_ms": 16 * MINUTE,
        "buckets": [[MINUTE, 1], [5 * MINUTE, 1], [15 * MINUTE, 1], [None, 1]],
    }
    assert result["fetch_delay"] == EMPTY_SPREAD


def test_reply_kinds_follow_configuration_without_losing_historical_counts(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    set_config(bus, **{
        "kinds": '{"review":{"reply":true},"report":{"reply":false}}',
        "due.review": "1s", "hard_due.review": "3s", "advice.min_samples": "1",
    })
    msg_id = bus.send("planner", "coder", "Needs review", kind="review")["msg_id"]
    bus.tick(2 * SECOND)
    reply(bus, "coder", msg_id)
    assert set(figures(bus)["asks"]["by_kind"]) == {"review"}
    item, = signal(bus, "due.review")
    assert (item["samples"], item["share"]) == (1, 1)

    set_config(bus, kinds='{"question":{"reply":true},"report":{"reply":false}}')
    assert figures(bus)["asks"]["by_kind"]["review"]["late"] == 1
    assert signal(bus, "due.review") == []


def test_proposal_outcomes_and_repeated_join(bus: Bus) -> None:
    add_regular_members(bus, "planner")
    set_config(bus, vote_due="1s", vote_hard_due="2s")
    request(bus, "reviewer")
    request(bus, "absent")
    bus.tick(2 * SECOND)
    different = request(bus, "coder")
    bus.call("vote", "--as", "planner", "--msg-id", different, "--reject", "try later")
    retry = request(bus, "reviewer")
    bus.tick(SECOND)
    bus.call("vote", "--as", "planner", "--msg-id", retry, "--accept")

    result = figures(bus)["proposals"]
    assert result == {
        "made": 4, "passed": 1, "refused": 1, "withdrawn": 2,
        "withdrawn_then_made_again_and_passed": 1,
        "time_to_pass": {
            "count": 1, "median_ms": SECOND, "p90_ms": SECOND,
            "buckets": [[MINUTE, 1], [5 * MINUTE, 0], [15 * MINUTE, 0], [None, 0]],
        },
    }
    check_advice(bus, "vote_hard_due", "too_short", "advice.too_short_share", 2, 1)


def test_an_end_proposal_retries_the_same_proposer(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    set_config(bus, vote_due="1s", vote_hard_due="2s")
    bus.call("end", "--as", "coder", "--note", "First proposer")
    bus.call("end", "--as", "planner", "--note", "Second proposer")
    bus.tick(2 * SECOND)
    retry = bus.call("end", "--as", "planner", "--note", "Different note")["request"]
    for role in ("planner", "coder"):
        bus.call("vote", "--as", role, "--msg-id", retry, "--accept")
    result = figures(bus)["proposals"]
    assert (result["withdrawn"], result["passed"], result["withdrawn_then_made_again_and_passed"]) == (2, 1, 1)


def test_package_events_and_delivery_and_offer_advice(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder", "reviewer")
    set_config(bus, offer_due="1s", offer_hard_due="2s", delivery_hard_due="1s")

    first = make(bus, "Accepted", "--named", "coder")
    bus.tick(SECOND)
    package(bus, "take", "coder", first)
    bus.tick(SECOND)
    package(bus, "deliver", "coder", first)
    package(bus, "rework", "planner", first, "--note", "A second pass")
    bus.tick(SECOND)
    package(bus, "deliver", "coder", first)
    package(bus, "accept", "planner", first)
    dropped = make(bus, "Dropped")
    package(bus, "drop", "planner", dropped, "--reason", "Scope changed")

    make(bus, "Try again", "--named", "coder")
    make(bus, "Not tried again", "--named", "coder")
    bus.tick(2 * SECOND)
    bus.tick(2 * SECOND)
    make(bus, "Try again", "--take")

    expires = make(bus, "Change assignee", "--named", "coder")
    same_assignee = make(bus, "Keep assignee", "--named", "coder")
    for wp_id in (expires, same_assignee):
        package(bus, "take", "coder", wp_id, "--in", "1s")
    bus.tick(SECOND)
    bus.tick(SECOND)
    package(bus, "take", "reviewer", expires)
    package(bus, "take", "coder", same_assignee)
    package(bus, "deliver", "reviewer", expires)

    voluntary = make(bus, "Voluntary", "--named", "coder")
    package(bus, "take", "coder", voluntary)
    package(bus, "release", "coder", voluntary, "--note", "Go ahead")
    package(bus, "take", "reviewer", voluntary)

    result = figures(bus)["packages"]
    assert {key: val for key, val in result.items() if not isinstance(val, dict)} == {
        "made": 8, "taken": 8, "delivered": 3, "accepted": 1, "reworked": 1, "dropped": 1,
        "failed": 2, "returned_late": 2, "returned_then_taken_by_another": 2,
        "failed_then_made_again_and_taken": 1,
    }
    assert result["made_to_taken"]["count"] == 5
    assert result["made_to_taken"]["p90_ms"] == SECOND
    assert result["taken_to_delivered"]["count"] == 3
    assert result["taken_to_delivered"]["median_ms"] == SECOND
    assert result["taken_to_delivered"]["p90_ms"] == SECOND
    check_advice(bus, "offer_due", "too_short", "advice.too_short_share", 2, 1)
    check_advice(bus, "offer_hard_due", "too_short", "advice.too_short_share", 2, 1)
    check_advice(bus, "delivery_hard_due", "too_short", "advice.too_short_share", 2, 1)


def test_a_successor_who_retakes_a_return_is_the_same_assignee(bus: Bus) -> None:
    add_regular_members(bus, "planner")
    add_member(bus, "coder", poll_interval_ms=SECOND)
    set_config(bus, delivery_hard_due="1s")
    wp_id = make(bus, "Succeeds", "--named", "coder")
    package(bus, "take", "coder", wp_id, "--in", "3s")
    bus.tick(SECOND)
    bus.tick(SECOND)
    assert bus.join("coder", succeed="coder", poll_interval="1h")["state"] == "accepted"
    bus.tick(SECOND)
    bus.tick(SECOND)
    package(bus, "take", "coder", wp_id)
    result = figures(bus)["packages"]
    assert (result["returned_late"], result["returned_then_taken_by_another"]) == (1, 0)


def test_probes_busy_declarations_and_presence_advice(bus: Bus) -> None:
    add_member(bus, "coder", poll_interval_ms=SECOND)
    add_member(bus, "reviewer", poll_interval_ms=SECOND)
    bus.tick(SECOND)
    bus.inbox("coder")
    bus.tick(SECOND)
    bus.tick(SECOND)
    bus.inbox("coder")
    bus.call("busy", "--as", "coder", "1m")
    bus.call("busy", "--as", "coder", "1h")
    assert figures(bus)["presence"] == {
        "probes": 3, "probes_answered": 1, "unreachable": 2, "came_back": 1,
        "busy_declared": 2, "busy_cut_to_cap": 1,
    }
    check_advice(bus, "probe_factor", "too_eager", "advice.came_back_share", 2, 1)
    check_advice(bus, "busy_max", "too_small", "advice.too_short_share", 2, 1)


def test_warnings_are_counted_by_structured_kind(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    set_config(bus, **{"due.question": "1s", "vote_due": "1s", "offer_due": "1s"})
    bus.send("planner", "coder", "Needs a reply")
    request(bus, "reviewer")
    make(bus, "Offered", "--named", "coder")
    make(bus, "Deliver", "--take", "--in", "1s")
    bus.tick(SECOND, times=2)
    assert figures(bus)["warnings"] == {
        "reply_overdue": 1, "vote_overdue": 2, "offer_overdue": 1, "delivery_overdue": 1,
    }


def test_lock_spread_and_directory_advice(bus: Bus) -> None:
    add_regular_members(bus, "planner")
    for folder, count in (("assets", 4), ("guides", 2), ("scripts", 2)):
        parent = bus.workspace / folder
        parent.mkdir()
        for index in range(count):
            (parent / f"{index}.txt").write_text("test", encoding="utf-8")
    (bus.workspace / "assets" / "subfolder").mkdir()

    assets = make(
        bus, "Assets and scripts", "--take", "--path", "assets/0.txt", "--path", "assets/1.txt",
        "--path", "assets/2.txt", "--path", "scripts/0.txt",
    )
    guides = make(bus, "Guides", "--take", "--path", "guides/0.txt", "--path", "guides/1.txt")
    missing = make(bus, "Future file", "--take", "--path", "unavailable/future.txt")
    assert figures(bus)["locks"] == {"packages": [
        {"wp_id": assets, "files": 4, "folder_share": 0.75},
        {"wp_id": guides, "files": 2, "folder_share": 1.0},
        {"wp_id": missing, "files": 1, "folder_share": None},
    ]}

    set_config(bus, **{"advice.min_samples": "4", "advice.folder_share": "0.6"})
    assert signal(bus, "locks") == []
    set_config(bus, **{"advice.min_samples": "3", "advice.folder_share": "0.75"})
    assert signal(bus, "locks") == []
    set_config(bus, **{"advice.folder_share": "0.6"})
    suggestion, = signal(bus, "locks")
    assert (suggestion["verdict"], suggestion["samples"], suggestion["share"], suggestion["line"]) == (
        "directories", 3, 2 / 3, 0.6,
    )
    assert suggestion["figures"] == {"packages_with_locks": 3, "packages_covering_folder": 2}
    assert "directory locks" in suggestion["says"]


def test_metrics_does_not_write_or_settle(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    set_config(bus, **{"due.question": "1s"})
    bus.send("planner", "coder", "A future warning")
    paths = [path for path in bus.dir.glob(DB_FILE + "*") if path.is_file()]
    before = {path: path.read_bytes() for path in paths if not path.name.endswith("-shm")}
    result = figures(bus)
    assert result["warnings"]["reply_overdue"] == 0
    assert {path: path.read_bytes() for path in before} == before

    bus.clock.advance(SECOND)
    assert figures(bus)["warnings"]["reply_overdue"] == 0
    assert {path: path.read_bytes() for path in before} == before
    bus.tick()
    assert figures(bus)["warnings"]["reply_overdue"] == 1


def test_metrics_reads_an_old_bus_in_a_path_with_a_hash(tmp_path: Path, clock: clock.ManualClock) -> None:
    workspace = tmp_path / "workspace #1"
    workspace.mkdir()
    bus = Bus(clock, workspace)
    with Store.open(bus.dir, clock=clock) as store:
        with store.transaction():
            store.run("ALTER TABLE events DROP COLUMN detail")
    assert figures(bus)["warnings"] == dict.fromkeys(
        ("reply_overdue", "vote_overdue", "offer_overdue", "delivery_overdue"), 0
    )
    with Store.open(bus.dir, clock=clock, readonly=True) as store:
        assert store.one("SELECT name FROM pragma_table_info('events') WHERE name = 'detail'") is None


def test_fetch_delay_counts_direct_ask_fetched_and_lock_spread_persists_after_accept(bus: Bus) -> None:
    add_regular_members(bus, "planner", "coder")
    (bus.workspace / "pkg").mkdir()
    (bus.workspace / "pkg" / "a.py").write_text("x", encoding="utf-8")
    (bus.workspace / "pkg" / "b.py").write_text("y", encoding="utf-8")

    # Direct ask: no hold is created, only ask.fetched; fetch_delay must still count it (I88).
    ask_id = bus.send("planner", "coder", "Ready?")["msg_id"]
    bus.tick(5 * SECOND)
    assert bus.inbox("coder")[0]["msg_id"] == ask_id
    bus.send("coder", "planner", "Yes", kind="report", reply_to=ask_id)
    assert figures(bus)["asks"]["fetch_delay"]["count"] == 1
    assert figures(bus)["asks"]["fetch_delay"]["median_ms"] == 5 * SECOND

    # Lock spread stays visible after a package is accepted and releases its locks (I88).
    wp_id = make(bus, "Work", "--named", "coder", "--path", "pkg/a.py")
    package(bus, "take", "coder", wp_id)
    package(bus, "deliver", "coder", wp_id)
    package(bus, "accept", "planner", wp_id)
    assert figures(bus)["locks"]["packages"] == [{"wp_id": wp_id, "files": 1, "folder_share": 0.5}]
