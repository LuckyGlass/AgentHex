"""The timer: the process that settles a bus on the clock (plan section 6.4).

It is there for punctuality and for nothing else. A settling run from here is the
same settling a command runs, and nothing is lost when the timer is not running.

The timer leaves a mark beside the store, `timer.json`, with its process id and the
moment of its last beat. The mark is a file and not a row on purpose: a view must
find the store byte for byte as it was, and a timer writing to the store every
second would change it while nothing had happened.

Whether a process started from an agent's call outlives that call depends on the
platform. On ZCode it does not: the call runs inside a job object and whatever it
started is ended with it (plan section 6.4). So the timer is started by what can
keep a process, and `ensure_running` is for those places only.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from agenthex import process, settling
from agenthex.errors import HexError
from agenthex.store import CLOSED, Store

MARK = "timer.json"
DEFAULT_INTERVAL_S = 1.0
# A beat older than this means the process that wrote it is gone, whatever its id.
STALE_S = 5.0
MARK_IO_TRIES = 12
MARK_IO_WAIT_S = 0.01


def mark_path(bus_dir: Path | str) -> Path:
    return Path(bus_dir) / MARK


def read_mark(bus_dir: Path | str) -> dict[str, object] | None:
    path = mark_path(bus_dir)
    for attempt in range(MARK_IO_TRIES):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except PermissionError:
            if attempt + 1 < MARK_IO_TRIES:
                time.sleep(MARK_IO_WAIT_S)
        except (OSError, ValueError):
            return None
    return None


def write_mark(bus_dir: Path | str) -> None:
    mark = mark_path(bus_dir)
    tmp = mark.with_suffix(f".{os.getpid()}.tmp")
    replaced = False
    last: PermissionError | None = None
    try:
        tmp.write_text(
            json.dumps({"pid": os.getpid(), "beat": time.time(), "interval_s": DEFAULT_INTERVAL_S}),
            encoding="utf-8",
        )
        for attempt in range(MARK_IO_TRIES):
            try:
                os.replace(tmp, mark)
                replaced = True
                return
            except PermissionError as exc:
                last = exc
                if attempt + 1 < MARK_IO_TRIES:
                    time.sleep(MARK_IO_WAIT_S)
    finally:
        if not replaced:
            try:
                tmp.unlink()
            except OSError:
                pass
    assert last is not None
    raise last


def clear_mark(bus_dir: Path | str) -> None:
    try:
        mark_path(bus_dir).unlink()
    except OSError:
        pass


def is_running(bus_dir: Path | str, *, at_s: float | None = None) -> bool:
    """Whether a timer of this bus is beating. Sound, and not more (plan section 6.4):
    two timers on one bus would do no harm."""
    mark = read_mark(bus_dir)
    if not mark:
        return False
    if (at_s if at_s is not None else time.time()) - float(mark.get("beat", 0)) > STALE_S:
        return False
    return process.is_alive(int(mark.get("pid", -1)))


def ensure_running(bus_dir: Path | str) -> bool:
    """Start a timer for this bus unless one is running. Returns whether one is now.

    For a process that is not an agent's call, such as the platform. From an agent's
    call on a platform that ends everything the call started, what it starts dies
    with the call.
    """
    if is_running(bus_dir):
        return True
    store = Store.open(bus_dir)
    try:
        if store.bus_state() == CLOSED:
            return False
    finally:
        store.close()
    process.spawn_detached(process.interpreter_command(["timer", "--bus", str(bus_dir)]))
    return True


def step(store: Store, now: int) -> int:
    """One look at the clock: settle what is due, and take a lock only if something is."""
    return settling.settle_due(store, now)


def loop(
    bus_dir: Path | str,
    *,
    interval_s: float = DEFAULT_INTERVAL_S,
    should_stop: Callable[[], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Run the timer until its bus closes. Returns why it ended.

    `should_stop` and `sleep` are for a test that runs the loop in its own thread;
    the process started by `ensure_running` calls this with neither.
    """
    settling.load_rules()
    try:
        while should_stop is None or not should_stop():
            try:
                store = Store.open(bus_dir)
            except (HexError, sqlite3.Error):
                return "gone"
            try:
                write_mark(bus_dir)
                if store.bus_state() == CLOSED:
                    return "closed"
                step(store, store.now)
            except sqlite3.Error:
                # The store is being written by another; the next beat tries again.
                pass
            finally:
                store.close()
            sleep(interval_s)
        return "stopped"
    finally:
        clear_mark(bus_dir)
