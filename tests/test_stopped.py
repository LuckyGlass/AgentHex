"""A stopped bus: what a call may do while AgentHex is not running (plan section 6.4, D67, D68, I31).

While AgentHex is not running a bus is `stopped`. It is not a stored state: a call looks
for the platform's mark, and a test gives the answer in its place (`agenthex_running`).
"""

from __future__ import annotations

import io
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import Bus, add_member

from agenthex import cli, platform, registry
from agenthex.clock import ManualClock

MINUTE = 60_000
NOT_RUNNING = "agenthex_not_running"
# Long enough that a member is never probed while a test runs.
UNBOTHERED = 10 * 60 * MINUTE


def call(given: Bus | ManualClock, *args: Any, running: bool | None = False) -> tuple[int, dict[str, Any]]:
    """Run one command as a process would, with AgentHex running or not.

    Returns the exit code and what was printed, which is one line of JSON whatever happened.
    """
    argv = ["--bus", given.dir] if isinstance(given, Bus) else []
    clock = given.clock if isinstance(given, Bus) else given
    out = io.StringIO()
    code = cli.run(
        [str(a) for a in (*argv, *args)],
        clock=clock,
        out=out,
        agenthex_running=running,
        start_platform=False,
    )
    lines = out.getvalue().splitlines()
    assert len(lines) == 1, out.getvalue()
    return code, json.loads(lines[0])


def store_files(bus_dir: Path) -> dict[str, bytes | None]:
    """The store and its write-ahead log as they are on disk; nothing, where there is no file (I48)."""
    return {
        name: (bus_dir / name).read_bytes() if (bus_dir / name).exists() else None
        for name in ("bus.sqlite3", "bus.sqlite3-wal")
    }


def unchanged(before: dict[str, bytes | None], after: dict[str, bytes | None]) -> bool:
    """What was on disk is as it was.

    A read in WAL mode may make the log beside the store (I48): a log that was not
    there before may have been made, and then it is empty. That is the store's way
    of being read, and nothing was changed by it.
    """
    for name, was in before.items():
        if was is None:
            if after[name] not in (None, b""):
                return False
        elif after[name] != was:
            return False
    return True


def applicant(bus: Bus, role: str) -> Path:
    """The profile of an applicant, as `join` reads it."""
    path = bus.workspace / f"{role}.profile.json"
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


def change(bus: Bus, which: str) -> list[Any]:
    """A command of a member or of an applicant that would change something on the bus, with what
    it needs already there."""
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    report = bus.send("planner", "coder", "read this", kind="report")["msg_id"]
    request = bus.call("join", "--as", "latecomer", "--profile", applicant(bus, "latecomer"), "--key", bus.key)["request"]
    return {
        "send": ["send", "--as", "coder", "--to", "planner", "--kind", "report", "--body", "where do we stand?"],
        "ack": ["ack", "--as", "coder", "--msg-id", report],
        "vote": ["vote", "--as", "coder", "--msg-id", request, "--accept"],
        "end": ["end", "--as", "planner", "--note", "we are done here"],
        "busy": ["busy", "--as", "coder", "20m", "--note", "the whole suite"],
        "leave": ["leave", "--as", "coder", "--handoff", "everything is in the notes"],
        "join": ["join", "--as", "newcomer", "--profile", applicant(bus, "newcomer"), "--key", bus.key],
    }[which]


CHANGES = ["send", "ack", "vote", "end", "busy", "leave", "join"]


# ---- what changes nothing


@pytest.mark.parametrize("which", CHANGES)
def test_while_agenthex_is_not_running_a_command_that_would_change_something_is_refused(
    bus: Bus, which: str
) -> None:
    args = change(bus, which)
    before = store_files(bus.dir)

    code, out = call(bus, *args)

    assert (code, out["ok"], out["error"]["code"]) == (1, False, NOT_RUNNING)
    assert unchanged(before, store_files(bus.dir))


def test_the_refusal_is_one_line_of_json_that_tells_the_member_to_wait_and_to_tell_the_owner(bus: Bus) -> None:
    code, out = call(bus, "leave", "--as", "coder", "--handoff", "bye")

    assert code == 1
    assert out["ok"] is False
    assert out["error"]["code"] == NOT_RUNNING
    assert "not running" in out["error"]["message"]
    assert "Wait" in out["error"]["message"] and "tell the owner" in out["error"]["message"]


def test_no_bus_is_made_while_agenthex_is_not_running(clock: ManualClock, workspace: Path) -> None:
    workspace.mkdir()

    code, out = call(clock, "create", "--workspace", workspace)

    assert (code, out["ok"], out["error"]["code"]) == (1, False, NOT_RUNNING)
    assert list(workspace.iterdir()) == []
    assert registry.load() == {"buses": []}
    assert call(clock, "create", "--workspace", workspace, running=True)[0] == 0


def test_the_owner_s_commands_still_work_on_a_stopped_bus(bus: Bus) -> None:
    """They are given in a terminal by the owner, who is told so and can start AgentHex (plan 6.4)."""
    add_member(bus, "coder")

    assert call(bus, "config", "set", "busy_max", "45m")[1]["value"] == 45 * MINUTE
    assert call(bus, "admin", "eject", "coder", "--reason", "it never votes", "--confirm", "coder")[1]["state"] == "ejected"
    assert call(bus, "close")[1]["state"] == "closed"  # nobody is left: it closes at once


# ---- what still answers


def test_the_lookups_answer_on_a_stopped_bus_and_change_nothing(bus: Bus, clock: ManualClock) -> None:
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    request = bus.call("join", "--as", "planner", "--profile", applicant(bus, "planner"), "--key", bus.key)["request"]
    bus.call("vote", "--as", "coder", "--msg-id", request, "--accept")
    bus.call("join", "--status", request, "--key", bus.key)  # the outcome, and the credential shown once
    bus.send("planner", "coder", "read this", kind="report")
    clock.advance(MINUTE)
    before = store_files(bus.dir)

    for lookup in (("log",), ("status",), ("config",), ("wp", "list")):
        code, out = call(bus, *lookup)
        assert (code, out) == (0, bus.call(*lookup)), lookup
    code, out = call(bus, "join", "--status", request, "--key", bus.key)
    assert (code, out) == (
        0,
        {
            "ok": True,
            "request": request,
            "state": "accepted",
            "role": "planner",
            "credential": None,
            "reason": None,
            "bus": str(bus.dir),
            "workspace": str(bus.workspace.resolve()),
        },
    )

    assert unchanged(before, store_files(bus.dir))


def test_recv_answers_on_a_stopped_bus(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    bus.send("planner", "coder", "read this", kind="report")

    code, out = call(bus, "recv", "--as", "coder")

    assert (code, out["ok"], out["role"]) == (0, True, "coder")
    assert [m["body"] for m in out["messages"]] == ["read this"]


def test_recv_on_a_stopped_bus_refreshes_no_presence(bus: Bus, clock: ManualClock) -> None:
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    bus.send("planner", "coder", "read this", kind="report")
    seen = bus.sql("SELECT last_seen_ms FROM members WHERE role = 'coder'")[0]["last_seen_ms"]
    clock.advance(MINUTE)

    call(bus, "recv", "--as", "coder")

    assert bus.sql("SELECT last_seen_ms FROM members WHERE role = 'coder'")[0]["last_seen_ms"] == seen


def test_recv_on_a_stopped_bus_gives_no_ask_a_holder(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    add_member(bus, "reviewer", poll_interval_ms=UNBOTHERED)
    ask = bus.send("planner", "coder,reviewer", "who takes this?", answer="one")["msg_id"]

    call(bus, "recv", "--as", "coder")

    assert bus.sql("SELECT holder_member_id FROM messages WHERE id = ?", ask) == [{"holder_member_id": None}]


def test_recv_on_a_stopped_bus_leaves_the_store_as_it_was(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    bus.send("planner", "coder", "read this", kind="report")
    before = store_files(bus.dir)

    call(bus, "recv", "--as", "coder")

    assert unchanged(before, store_files(bus.dir))


def test_a_lookup_on_a_stopped_bus_leaves_what_ran_out_to_the_clock(bus: Bus, clock: ManualClock) -> None:
    add_member(bus, "coder", poll_interval_ms=MINUTE)
    clock.advance(MINUTE)  # the member has been silent for longer than it declared

    for lookup in ("log", "status", "config"):
        assert call(bus, lookup)[0] == 0

    assert bus.sql("SELECT COUNT(*) AS n FROM messages WHERE kind = 'probe'") == [{"n": 0}]


# ---- what stands in for the mark, and what the command line finds by itself


@pytest.mark.parametrize("which", CHANGES)
def test_the_same_commands_work_once_agenthex_is_running(bus: Bus, which: str) -> None:
    args = change(bus, which)
    before = store_files(bus.dir)

    code, out = call(bus, *args, running=True)

    assert (code, out["ok"]) == (0, True), out
    assert store_files(bus.dir) != before


def test_with_no_mark_the_command_line_refuses_what_would_change_something(bus: Bus) -> None:
    """`agenthex_running=None`: the call reads the platform's mark for itself, in this test's own home."""
    args = change(bus, "leave")
    assert platform.read_mark() is None

    code, out = call(bus, *args, running=None)

    assert (code, out["ok"], out["error"]["code"]) == (1, False, NOT_RUNNING)


def test_with_the_platform_s_mark_the_command_line_lets_the_same_command_through(bus: Bus) -> None:
    args = change(bus, "leave")
    platform.write_mark()

    code, out = call(bus, *args, running=None)

    assert (code, out["ok"], out["state"]) == (0, True, "left")
    platform.clear_mark()


def test_a_mark_whose_beat_is_old_is_no_mark_to_a_command(bus: Bus) -> None:
    """Time that passed while AgentHex was down counts (D68): an old beat says it is not running."""
    args = change(bus, "leave")
    stale = time.time() - platform.STALE_S - 1
    registry.mark_path().parent.mkdir(parents=True, exist_ok=True)
    registry.mark_path().write_text(json.dumps({"pid": os.getpid(), "beat": stale}), encoding="utf-8")

    code, out = call(bus, *args, running=None)

    assert (code, out["ok"], out["error"]["code"]) == (1, False, NOT_RUNNING)


def test_stopped_log_keeps_invitation_metadata_without_settling_its_due_round(bus: Bus) -> None:
    add_member(bus, "planner", poll_interval_ms=UNBOTHERED)
    add_member(bus, "coder", poll_interval_ms=UNBOTHERED)
    bus.call(
        "wp", "open", "--as", "planner", "Review the parser",
        "--spec", "Deliver a review.", "--named", "coder",
    )
    expected = bus.call("log")
    bus.clock.advance(16 * MINUTE)
    before = store_files(bus.dir)

    code, out = call(bus, "log")

    assert code == 0 and out == expected
    assert out["messages"][0]["offer"] == {
        "type": "requester", "round": 1, "state": "open", "closed_at": None,
    }
    assert unchanged(before, store_files(bus.dir))


# ---- the platform is started by nobody's command but the owner's


@pytest.mark.parametrize("argv", [[], ["serve"], ["serve", "--port", "7364"]], ids=["no command", "serve", "serve with a port"])
def test_a_test_starts_no_platform_and_is_told_the_commands(
    clock: ManualClock, monkeypatch: pytest.MonkeyPatch, argv: list[Any]
) -> None:
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(platform, "serve", lambda **options: started.append(options) or 0)

    code, out = call(clock, *argv)

    assert code == 2
    assert out["ok"] is False
    assert out["error"]["code"] == "invalid_argument"
    assert "a command is required" in out["error"]["message"]
    commands = out["error"]["details"]["commands"]
    assert commands == sorted(commands) and "timer" not in commands
    assert {"create", "join", "send", "recv", "vote", "leave", "log", "status", "config", "close", "serve"} <= set(commands)
    assert started == []
