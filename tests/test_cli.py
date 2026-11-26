"""The contract of the command line (plan section 14.1): JSON out, exit codes, errors as data."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import Bus, add_member, attempt

from agenthex import busdir, cli, identity
from agenthex.clock import ManualClock
from agenthex.errors import HexError
from agenthex.rules import members
from agenthex.rules import messages as message_rules

CHINESE = "正在跑完整的测试套件，请稍等。"
BAD_ARGUMENT = "invalid_argument"


def printed(clock: ManualClock, *args: Any) -> tuple[int, bytes]:
    """Run one command on a stream opened with another encoding, as a console can be.

    Returns its exit code and the bytes it wrote.
    """
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    code = cli.run(
        [str(a) for a in args], clock=clock, out=out, agenthex_running=True, start_platform=False
    )
    return code, raw.getvalue()


def one_line_of_json(raw: bytes) -> dict[str, Any]:
    """What every command prints: one line, in UTF-8, holding one JSON object."""
    text = raw.decode("utf-8")
    assert text.endswith("\n") and text.count("\n") == 1, repr(text)
    payload = json.loads(text)
    assert isinstance(payload, dict) and isinstance(payload.get("ok"), bool)
    return payload


def joined(argv: list[str], role: str = "coder") -> list[str]:
    """A member's command as the member gives it."""
    return [*argv[:1], "--as", role, *argv[1:]]


@pytest.fixture
def with_member(bus: Bus) -> Bus:
    add_member(bus, "coder")
    add_member(bus, "planner")
    return bus


# ---- one line of JSON


def test_create_prints_one_line_of_utf8_json(clock: ManualClock, workspace: Path) -> None:
    workspace.mkdir()
    code, raw = printed(clock, "create", "--workspace", workspace)
    assert code == 0
    assert one_line_of_json(raw)["ok"] is True


@pytest.mark.parametrize(
    "argv",
    [
        ["key", "rotate"],
        ["config"],
        ["config", "set", "away_max", "12m"],
        ["log"],
        ["roster", "--as", "coder"],
        ["away", "--as", "coder", "5m", "--note", CHINESE],
        ["close"],
    ],
    ids=lambda argv: " ".join(argv[:2]),
)
def test_every_command_prints_one_line_of_utf8_json(with_member: Bus, argv: list[str]) -> None:
    code, raw = printed(with_member.clock, "--bus", with_member.dir, *argv)
    assert code == 0
    assert one_line_of_json(raw)["ok"] is True


@pytest.mark.parametrize(
    "argv",
    [
        ["frobnicate"],
        [],
        ["key"],
        ["admin"],
        ["send", "--to", "all", "--kind", "question"],
        ["roster"],
        ["config", "set", "away_max", "0"],
        ["log", "--limit", "x"],
    ],
    ids=lambda argv: " ".join(argv) or "(nothing)",
)
def test_a_bad_argument_prints_one_line_of_json(with_member: Bus, argv: list[str]) -> None:
    code, raw = printed(with_member.clock, "--bus", with_member.dir, *argv)
    assert code == 2
    assert one_line_of_json(raw)["ok"] is False


# ---- exit codes and errors as data


def test_exit_codes_are_0_1_and_2(bus: Bus) -> None:
    add_member(bus, "coder")
    assert attempt(bus, "config")[0] == 0
    assert attempt(bus, "roster", "--as", "nobody")[0] == 1
    assert attempt(bus, "config", "set", "away_max", "0")[0] == 2


@pytest.mark.parametrize(
    "argv",
    [
        joined(["roster"]),
        joined(["away", "5m"]),
        joined(["ack", "--msg-id", "1"]),
        joined(["vote", "--msg-id", "1", "--accept"]),
        joined(["end", "--note", "done"]),
        joined(["leave", "--handoff", "bye"]),
        joined(["recv"]),
        joined(["send", "--to", "all", "--kind", "report", "--body", "hi"]),
    ],
    ids=lambda argv: " ".join(argv[:1]),
)
def test_a_member_command_without_a_credential_fails(bus: Bus, argv: list[str]) -> None:
    code, out = attempt(bus, *argv)
    assert code == 1
    assert out["error"]["code"] == "no_credential"
    assert out["error"]["details"]["role"] == "coder"
    assert out["error"]["details"]["hint"]


@pytest.mark.parametrize("state", ["left", "replaced", "ejected"])
def test_the_credential_of_a_member_that_is_gone_no_longer_works(bus: Bus, state: str) -> None:
    add_member(bus, "coder", state=state)
    code, out = attempt(bus, "roster", "--as", "coder")
    assert code == 1
    assert out["error"]["code"] == "credential_revoked"
    assert out["error"]["details"] == {"role": "coder"}


def test_a_credential_that_was_never_issued_to_anyone_works_for_nobody(bus: Bus) -> None:
    add_member(bus, "coder")
    identity.save_credential(bus.dir, "coder", identity.new_token())
    code, out = attempt(bus, "roster", "--as", "coder")
    assert code == 1
    assert out["error"]["code"] == "credential_revoked"


def test_the_credential_of_an_unreachable_member_still_works(bus: Bus) -> None:
    """Unreachable is reversible (plan section 8.4): its seat is not given up."""
    add_member(bus, "coder", state="unreachable")
    assert attempt(bus, "roster", "--as", "coder")[0] == 0


def test_a_failure_prints_an_error_that_is_data(bus: Bus) -> None:
    for argv in (
        ["roster", "--as", "nobody"],
        ["admin", "eject", "nobody", "--reason", "why", "--confirm", "nobody"],
        ["config", "set", "away_max", "0"],
        ["frobnicate"],
    ):
        code, out = attempt(bus, *argv)
        assert code in (1, 2), argv
        assert list(out) == ["ok", "error"], argv
        assert out["ok"] is False
        error = out["error"]
        assert isinstance(error["code"], str) and error["code"], argv
        assert isinstance(error["message"], str) and error["message"], argv
        assert set(error) <= {"code", "message", "details"}, argv


# ---- text in any language


def test_what_a_member_says_comes_through_intact(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    code, raw = printed(bus.clock, "--bus", bus.dir, "away", "--as", "coder", "5m", "--note", CHINESE)
    assert code == 0
    assert one_line_of_json(raw)["note"] == CHINESE

    code, raw = printed(bus.clock, "--bus", bus.dir, "roster", "--as", "planner")
    roster = one_line_of_json(raw)["members"]
    assert next(m for m in roster if m["role"] == "coder")["away"]["note"] == CHINESE


def test_a_body_comes_through_the_bus_intact(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    sent = bus.call("send", "--as", "coder", "--to", "planner", "--kind", "report", "--body", CHINESE)

    code, raw = printed(bus.clock, "--bus", bus.dir, "recv", "--as", "planner")
    assert code == 0
    assert [m["body"] for m in one_line_of_json(raw)["messages"]] == [CHINESE]
    listed = bus.call("log")["messages"]
    assert [m["body"] for m in listed if m["msg_id"] == sent["msg_id"]] == [CHINESE]


# ---- arguments that are refused before anything is done


@pytest.mark.parametrize(
    "argv",
    [
        joined(["recv", "--limit", "0"]),
        joined(["recv", "--limit", "-3"]),
        joined(["recv", "--poll-ms", "49"]),
        joined(["recv", "--wait", "-1"]),
        joined(["recv", "--wait", "nan"]),
        ["log", "--limit", "0"],
        ["log", "--after", "later"],
    ],
)
def test_a_limit_that_makes_no_sense_is_a_bad_argument(with_member: Bus, argv: list[str]) -> None:
    code, out = attempt(with_member, *argv)
    assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)


def test_the_smallest_limits_are_taken(with_member: Bus, monkeypatch: pytest.MonkeyPatch) -> None:
    assert attempt(with_member, "log", "--limit", "1")[0] == 0
    # The rule of `recv` is not what is tried here: the stand-in only shows that the
    # argument got past the command line.
    seen: list[int] = []
    monkeypatch.setattr(message_rules, "recv", lambda *args, **flags: seen.append(1) or {"messages": []})
    assert attempt(with_member, "recv", "--as", "coder", "--poll-ms", "50")[0] == 0
    assert seen == [1]


def test_a_command_with_no_bus_fails(
    clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alone = tmp_path / "alone"
    alone.mkdir()
    monkeypatch.chdir(alone)
    monkeypatch.delenv(busdir.ENV_BUS, raising=False)
    for argv in (["config"], ["roster", "--as", "coder"], ["--bus", str(alone), "log"]):
        code, raw = printed(clock, *argv)
        assert (code, one_line_of_json(raw)["error"]["code"]) == (1, "bus_not_found"), argv


# ---- an applicant holds the key, not a credential


def test_join_status_is_nobodys_call(bus: Bus, monkeypatch: pytest.MonkeyPatch) -> None:
    reached: list[tuple[int, str]] = []

    def join_status(store: object, now: int, *, request: int, key: str) -> dict[str, Any]:
        reached.append((request, key))
        raise HexError("stopped_at_the_rule", "The rule of membership was reached.")

    monkeypatch.setattr(members, "join_status", join_status)
    for argv in (
        ["join", "--status", "7", "--key", "a-key"],
        ["join", "--as", "ghost", "--status", "7", "--key", "a-key"],
    ):
        code, out = attempt(bus, *argv)
        assert (code, out["error"]["code"]) == (1, "stopped_at_the_rule"), argv
    assert reached == [(7, "a-key"), (7, "a-key")]


@pytest.mark.parametrize("before", [True, False])
def test_the_monitor_is_handed_its_bus_wherever_it_is_named(
    bus: Bus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], before: bool
) -> None:
    """`monitor` is a view and not a call: it takes over, with the bus wherever it was named."""
    from agenthex import monitor

    seen: list[tuple[list[str], Path]] = []
    monkeypatch.setattr(monitor, "main", lambda after, *, bus_dir: seen.append((after, bus_dir)) or 0)
    argv = ["--bus", str(bus.dir), "monitor", "--once"] if before else ["monitor", "--once", "--bus", str(bus.dir)]
    out = io.StringIO()
    code = cli.run(argv, clock=bus.clock, out=out, start_platform=False)
    assert code == 0 and out.getvalue() == ""
    assert seen == [(["--once"], bus.dir)]


def test_a_key_is_one_argument_whatever_it_starts_with(bus: Bus, monkeypatch: pytest.MonkeyPatch) -> None:
    """A key is hex (`identity.new_token`), so it may begin with a digit: after `--key`
    it is read whole. A credential never is on the command line: it is read from its file."""
    seen: list[str] = []
    monkeypatch.setattr(
        members,
        "join_status",
        lambda store, now, *, request, key: seen.append(key) or {"request": request, "state": "pending"},
    )
    keys = ["0" * 64, "9" + "f" * 63, "a" + "0" * 63, identity.new_token()]
    for key in keys:
        code, out = attempt(bus, "join", "--status", "1", "--key", key)
        assert (code, out["ok"]) == (0, True), key
    assert seen == keys

    add_member(bus, "coder")
    assert re.fullmatch(r"[0-9a-f]{64}", identity.read_credential(bus.dir, "coder"))
    assert attempt(bus, "roster", "--as", "coder")[0] == 0


def test_a_join_request_names_the_role_asked_for(bus: Bus) -> None:
    profile = bus.workspace / "who.json"
    profile.write_text("{}", encoding="utf-8")
    for argv in (
        ["join", "--profile", profile, "--key", "a-key"],
        ["join", "--as", "latecomer", "--key", "a-key"],
        ["join", "--as", "latecomer", "--profile", bus.workspace / "missing.json", "--key", "a-key"],
    ):
        code, out = attempt(bus, *argv)
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT), argv
    profile.write_text("[]", encoding="utf-8")
    code, out = attempt(bus, "join", "--as", "latecomer", "--profile", profile, "--key", "a-key")
    assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
