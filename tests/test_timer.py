"""The timer: the process that settles a bus on the clock (plan section 6.4).

It is there for punctuality and for nothing else: a settling run from here is the
settling a command runs, and when nothing is due it lays no hand on the store.
"""

from __future__ import annotations

import os
import shutil
import signal
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest
from conftest import Bus, add_member

from agenthex import busdir, messaging, pending, process, settling, timer
from agenthex.clock import SystemClock
from agenthex.store import Store

SIXTY = 60_000
HOUR = 60 * SIXTY
REPO_ROOT = Path(__file__).resolve().parent.parent


def store_files(bus_dir: Path) -> dict[str, bytes | None]:
    """The store and its write-ahead log as they are on disk; nothing, where there is no file."""
    return {
        name: (bus_dir / name).read_bytes() if (bus_dir / name).exists() else None
        for name in ("bus.sqlite3", "bus.sqlite3-wal")
    }


def probes(bus: Bus) -> list[dict[str, Any]]:
    return bus.sql("SELECT * FROM messages WHERE kind = 'probe' ORDER BY id")


# ---- one look at the clock


def test_step_settles_what_is_due_and_returns_how_many_deadlines_it_ran(bus: Bus) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    with Store.open(bus.dir, clock=bus.clock) as store:
        bus.clock.advance(SIXTY - 1)
        assert timer.step(store, store.now) == 0
        bus.clock.advance(1)
        assert timer.step(store, store.now) == 1  # the probe went out
        assert timer.step(store, store.now) == 0  # once
    assert [p["to_spec"] for p in probes(bus)] == ["coder"]


def test_step_takes_no_lock_and_changes_nothing_when_nothing_is_due(bus: Bus) -> None:
    add_member(bus, "coder")
    store = Store.open(bus.dir, clock=bus.clock)
    other = Store.open(bus.dir, clock=bus.clock)
    try:
        # Were a lock taken, it would be refused at once and not after the usual wait.
        store.conn.execute("PRAGMA busy_timeout = 200")
        with store.transaction():
            store.run(
                "INSERT INTO settings (key, value, changed_ms) VALUES ('probe_factor', '2', ?)",
                (store.now,),
            )
        # The change is in the write-ahead log, and this open connection keeps the
        # store from folding it in: both files have something to compare.
        before = store_files(bus.dir)
        assert before["bus.sqlite3-wal"]

        with other.transaction():  # another holds the only write lock there is
            assert timer.step(store, store.now) == 0
        assert store_files(bus.dir) == before

        # The same step settles what is due, once the moment has come.
        bus.clock.advance(5 * 60_000)
        assert timer.step(store, store.now) == 1
    finally:
        store.close()
        other.close()
    assert len(probes(bus)) == 1


def test_two_timers_on_one_bus_do_no_harm(bus: Bus) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.clock.advance(SIXTY)
    settled = 0
    with Store.open(bus.dir, clock=bus.clock) as one, Store.open(bus.dir, clock=bus.clock) as two:
        for store in (one, two, one, two):
            settled += timer.step(store, store.now)
    assert settled == 1
    assert len(probes(bus)) == 1


def test_what_passed_together_is_settled_oldest_first_each_once(
    bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []
    monkeypatch.setitem(settling.RULES, "test.step", lambda store, now, ref: ran.append(ref))
    start = bus.clock.now()
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            # Armed out of order: `behind` is due from the moment it is armed.
            for ref, due in (("late", 900), ("first", 100), ("also-late", 900), ("also-first", 100), ("behind", 0)):
                pending.arm(store, "test.step", ref, start + due)
        bus.clock.advance(900)

        assert timer.step(store, store.now) == 5
        assert timer.step(store, store.now) == 0

    assert ran == ["behind", "first", "also-first", "late", "also-late"]  # by when, then by id
    assert bus.sql("SELECT id FROM pending WHERE settled_ms IS NULL") == []


def test_what_a_rule_makes_due_at_once_is_settled_in_the_same_step(
    bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []

    def first(store: Store, now: int, ref: str) -> None:
        ran.append(ref)
        pending.arm(store, "test.second", ref, now - 1)

    monkeypatch.setitem(settling.RULES, "test.first", first)
    monkeypatch.setitem(settling.RULES, "test.second", lambda store, now, ref: ran.append(f"then {ref}"))
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            pending.arm(store, "test.first", "a", store.now)
        assert timer.step(store, store.now) == 2
    assert ran == ["a", "then a"]


def test_a_deadline_whose_subject_was_settled_first_never_runs(bus: Bus) -> None:
    """When a member is ejected or leaves, its quiet deadline is marked settled (plan 6.3)."""
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            pending.cancel(store, pending.MEMBER_QUIET, coder)
        bus.clock.advance(HOUR)
        assert timer.step(store, store.now) == 0
    assert probes(bus) == []


def test_a_probe_that_was_answered_is_not_held_against_the_member_when_its_deadline_passes(
    bus: Bus,
) -> None:
    coder = add_member(bus, "coder", poll_interval_ms=SIXTY)
    bus.tick(SIXTY)  # the probe
    probe = probes(bus)[0]["id"]
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            # Answered, with the member's deadline left as it was.
            messaging.add_receipt(store, store.now, probe, coder)
    assert bus.tick(SIXTY) == 1  # the deadline passed, and the rule looked before it acted
    assert bus.sql("SELECT state FROM members")[0]["state"] == "present"
    assert bus.sql("SELECT kind FROM events WHERE kind = 'member.unreachable'") == []
    assert probes(bus)[0]["closed_ms"] == bus.clock.now()


# ---- the loop, in a thread of this process


def run_in_thread(fn: Callable[[], str], timeout: float = 10.0) -> str:
    """Run the timer's loop in a thread, with the test's own clock and stop: return why it ended."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["out"] = fn()
        except BaseException as exc:  # noqa: BLE001 - handed to the test
            box["exc"] = exc

    thread = threading.Thread(target=target, name="timer-under-test", daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), "the timer did not end"
    if "exc" in box:
        raise box["exc"]
    return box["out"]


def stop_after(n: int) -> tuple[threading.Event, list[int], Callable[[float], None]]:
    """A stop that is set once the loop has slept `n` times, and what it slept."""
    stop = threading.Event()
    sleeps: list[int] = []

    def sleep(seconds: float) -> None:
        sleeps.append(1)
        if len(sleeps) >= n:
            stop.set()

    return stop, sleeps, sleep


def test_the_loop_marks_itself_while_it_runs_and_takes_the_mark_away_when_it_ends(bus: Bus) -> None:
    stop, sleeps, sleep = stop_after(1)
    seen: dict[str, Any] = {}

    def watching(seconds: float) -> None:
        seen["mark"] = timer.read_mark(bus.dir)
        seen["running"] = timer.is_running(bus.dir)
        sleep(seconds)

    try:
        assert run_in_thread(lambda: timer.loop(bus.dir, should_stop=stop.is_set, sleep=watching)) == "stopped"
    finally:
        stop.set()

    mark = seen["mark"]
    assert mark["pid"] == os.getpid()
    assert abs(mark["beat"] - time.time()) < 5
    assert seen["running"] is True
    assert sleeps == [1]
    # Ended: the mark is gone, and nothing says a timer is running.
    assert timer.read_mark(bus.dir) is None
    assert timer.is_running(bus.dir) is False


def test_is_running_needs_a_fresh_beat_from_a_live_process(bus: Bus, monkeypatch: pytest.MonkeyPatch) -> None:
    assert timer.is_running(bus.dir) is False  # no mark at all
    timer.write_mark(bus.dir)
    beat = float(timer.read_mark(bus.dir)["beat"])
    assert timer.is_running(bus.dir, at_s=beat) is True
    assert timer.is_running(bus.dir, at_s=beat + timer.STALE_S - 0.5) is True
    assert timer.is_running(bus.dir, at_s=beat + timer.STALE_S + 0.5) is False  # a stale beat
    monkeypatch.setattr(process, "is_alive", lambda pid: False)
    assert timer.is_running(bus.dir, at_s=beat) is False  # a fresh beat from a process that is gone

    (bus.dir / timer.MARK).write_text("not json", encoding="utf-8")
    assert timer.is_running(bus.dir) is False


def test_the_loop_ends_when_its_bus_is_closed(bus: Bus) -> None:
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            store.run("UPDATE bus SET state = 'closed' WHERE id = 1")
    stop, sleeps, sleep = stop_after(1)
    try:
        assert run_in_thread(lambda: timer.loop(bus.dir, should_stop=stop.is_set, sleep=sleep)) == "closed"
    finally:
        stop.set()
    assert sleeps == []  # no waiting for a next beat
    assert timer.read_mark(bus.dir) is None


def test_the_loop_ends_when_its_bus_is_gone(bus: Bus) -> None:
    shutil.rmtree(bus.dir)
    assert run_in_thread(lambda: timer.loop(bus.dir, sleep=lambda seconds: None)) == "gone"


# ---- nobody calls: the clock alone moves the bus


def test_a_member_that_fell_silent_is_probed_and_marked_unreachable_by_the_timer_alone(
    bus: Bus,
) -> None:
    """No member makes a call: only the clock moves, and each settling is the timer's."""
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    start = bus.clock.now()

    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1
    assert [(p["to_spec"], p["created_ms"]) for p in probes(bus)] == [("coder", start + SIXTY)]
    assert bus.tick(SIXTY - 1) == 0
    assert bus.tick(1) == 1

    assert bus.sql("SELECT state FROM members") == [{"state": "unreachable"}]
    steps = bus.sql(
        "SELECT kind, at_ms FROM events WHERE kind IN ('probe.sent', 'member.unreachable') ORDER BY id"
    )
    assert steps == [
        {"kind": "probe.sent", "at_ms": start + SIXTY},
        {"kind": "member.unreachable", "at_ms": start + 2 * SIXTY},
    ]
    assert bus.tick(HOUR) == 0


# ---- one real process


def end_process(pid: int) -> None:
    """End a process this test started, and wait until it is gone."""
    if process.is_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass  # it ended between the two looks
    limit = time.monotonic() + 10
    while process.is_alive(pid) and time.monotonic() < limit:
        time.sleep(0.05)
    assert not process.is_alive(pid), f"process {pid} is still running"


@pytest.mark.process
def test_a_real_timer_process_settles_a_deadline_with_nobody_calling(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    # On the real clock: the fixture's clock moves only when told, and the timer is
    # another process, which has no way to be told.
    bus_dir, _key = busdir.create(workspace)
    real = Bus.__new__(Bus)
    real.clock, real.workspace, real.dir = SystemClock(), workspace, bus_dir
    add_member(real, "coder", poll_interval_ms=SIXTY, last_seen_ms=SystemClock().now() - SIXTY - 1)

    launched = process.spawn_detached(
        process.interpreter_command(["timer", "--bus", str(bus_dir)]), cwd=str(REPO_ROOT)
    )
    try:
        probe = None
        started = time.monotonic()
        limit = started + 20
        while probe is None and time.monotonic() < limit:
            with Store.open(bus_dir, readonly=True) as store:
                probe = store.one("SELECT to_spec, created_ms FROM messages WHERE kind = 'probe'")
            if probe is None:
                time.sleep(0.05)
        took = time.monotonic() - started
        mark = timer.read_mark(bus_dir)
        print(f"\ntimer: started process {launched}, timer.json says {mark and mark.get('pid')},"
              f" probe after {took:.2f}s")
        assert probe is not None, "the timer did not settle the deadline in 20 seconds"
        assert probe["to_spec"] == "coder"
        assert mark is not None
        assert timer.is_running(bus_dir) is True
    finally:
        # The mark names the process that runs the timer; what was started may be only
        # its launcher. Both are this test's to end.
        for pid in {launched, (timer.read_mark(bus_dir) or {}).get("pid")} - {None}:
            end_process(pid)
    assert timer.is_running(bus_dir) is False  # the mark is left behind, and its process is gone
