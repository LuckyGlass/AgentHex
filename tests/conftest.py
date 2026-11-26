"""What every test starts from: a bus, a clock that moves only when told, and members.

A test drives the bus the way agents do: through the command line, one command at a
time. Nothing here starts a process, and nothing waits on a real clock.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from agenthex import busdir, cli, events, identity, registry, settling, timer
from agenthex.clock import ManualClock
from agenthex.rules import presence
from agenthex.store import Store

# A fixed instant, so that times in a test mean the same thing every day.
BASE_MS = 1_794_900_000_000

MINUTE = 60_000


def call(clock: ManualClock, *args: Any, ok: bool = True) -> dict[str, Any]:
    """Run one command, as a process would. Returns what it printed.

    With `ok` the command must succeed; with `ok=False` it must fail, and what it
    printed is returned so that the error can be read.
    """
    out = io.StringIO()
    code = cli.run([str(a) for a in args], clock=clock, out=out, agenthex_running=True, start_platform=False)
    payload = json.loads(out.getvalue() or "{}")
    if ok:
        assert payload.get("ok") is True, f"{args} failed: {payload}"
        assert code == 0
    else:
        assert payload.get("ok") is False, f"{args} should have failed: {payload}"
        assert code != 0
    return payload


def attempt(bus: "Bus", *args: Any) -> tuple[int, dict[str, Any]]:
    """Run one command without caring whether it succeeds. Returns its exit code and what it printed."""
    out = io.StringIO()
    code = cli.run(
        [str(a) for a in ("--bus", bus.dir, *args)],
        clock=bus.clock,
        out=out,
        agenthex_running=True,
        start_platform=False,
    )
    return code, json.loads(out.getvalue())


class Bus:
    """A bus under test, with its clock."""

    def __init__(self, clock: ManualClock, workspace: Path) -> None:
        self.clock = clock
        self.workspace = workspace
        self.dir, self.key = busdir.create(workspace, clock=clock)

    def call(self, *args: Any, ok: bool = True) -> dict[str, Any]:
        return call(self.clock, "--bus", self.dir, *args, ok=ok)

    def join(
        self,
        role: str,
        *,
        platform: str = "codex",
        characteristics: str = "writes and reads code",
        responsibilities: str = "what it is asked",
        poll_interval: str = "5m",
        succeed: str | None = None,
        vote: str = "accept",
    ) -> dict[str, Any]:
        """Bring a member onto the bus the whole way: the request, the votes, the credential.

        `vote` is what the members already present answer. Returns what the last
        `join --status` printed.
        """
        profile = self.workspace / f"{role}.profile.json"
        profile.write_text(
            json.dumps(
                {
                    "role": role,
                    "platform": platform,
                    "characteristics": characteristics,
                    "responsibilities": responsibilities,
                    "poll_interval": poll_interval,
                }
            ),
            encoding="utf-8",
        )
        args: list[Any] = ["join", "--as", role, "--profile", profile, "--key", self.key]
        if succeed is not None:
            args += ["--succeed", succeed]
        # Read the voters first: they are the members already present. A member admitted
        # at once is present by the time the call returns, and does not vote on its own.
        voters = self.sql("SELECT role FROM members WHERE state = 'present' ORDER BY id")
        request = self.call(*args)["request"]
        for voter in voters:
            if succeed is not None and voter["role"] == succeed:
                continue
            if vote == "accept":
                self.call("vote", "--as", voter["role"], "--msg-id", request, "--accept")
            else:
                self.call(
                    "vote", "--as", voter["role"], "--msg-id", request, "--reject", vote
                )
        return self.call("join", "--status", request, "--key", self.key)

    def tick(self, ms: int = 0, *, times: int = 1) -> int:
        """Move time forward and let the timer look at it: one settling, as the timer would run it.

        Returns how many deadlines were settled.
        """
        self.clock.advance(ms)
        settling.load_rules()
        settling.load_rules()
        settled = 0
        for _ in range(times):
            store = Store.open(self.dir, clock=self.clock)
            try:
                settled += timer.step(store, store.now)
            finally:
                store.close()
        return settled

    def sql(self, query: str, *params: Any) -> list[dict[str, Any]]:
        """Read the store directly, for what no command shows."""
        store = Store.open(self.dir, clock=self.clock)
        try:
            return [dict(row) for row in store.all(query, params)]
        finally:
            store.close()

    def inbox(self, role: str) -> list[dict[str, Any]]:
        return self.call("recv", "--as", role)["messages"]

    def send(self, role: str, to: str, body: str, **flags: Any) -> dict[str, Any]:
        args: list[Any] = ["send", "--as", role, "--to", to, "--kind", "question", "--body", body]
        if "kind" in flags:
            args[args.index("question")] = flags.pop("kind")
        for name, value in flags.items():
            args += [f"--{name.replace('_', '-')}", value]
        return self.call(*args)


def add_member(
    bus: Bus,
    role: str,
    *,
    poll_interval_ms: int = 300_000,
    state: str = "present",
    last_seen_ms: int | None = None,
    platform: str = "codex",
    characteristics: str = "writes and reads code",
    responsibilities: str = "what it is asked",
) -> int:
    """Put a member on the bus without a join: its row and its saved credential.

    For a test that is not about joining. The member counts as last seen at
    `last_seen_ms`, or at the bus's now, and owes its poll interval from there like
    any other. Returns its id.
    """
    token = identity.new_token()
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            now = store.now
            seen = now if last_seen_ms is None else last_seen_ms
            cursor = store.run(
                """
                INSERT INTO members (
                    role, platform, profile, poll_interval_ms, state, last_seen_ms,
                    credential_hash, admitted_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    role,
                    platform,
                    json.dumps(
                        {
                            "role": role,
                            "platform": platform,
                            "characteristics": characteristics,
                            "responsibilities": responsibilities,
                        }
                    ),
                    poll_interval_ms,
                    state,
                    seen,
                    identity.token_hash(token),
                    now,
                ),
            )
            member_id = int(cursor.lastrowid)
            events.record(store, now, events.MEMBER_ADMITTED, f"member:{member_id}")
            presence.arm_quiet(store, now, member_id, from_ms=seen)
    identity.save_credential(bus.dir, role, token)
    return member_id


@pytest.fixture(autouse=True)
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AgentHex's own directory is the test's own: no test touches the owner's
    registry or the platform's mark, and no test finds a platform running."""
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path / "agenthex-home"))


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(BASE_MS)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return tmp_path / "workspace"


@pytest.fixture
def bus(clock: ManualClock, workspace: Path) -> Bus:
    workspace.mkdir()
    return Bus(clock, workspace)


@pytest.fixture
def two(bus: Bus) -> Bus:
    """A bus with two members on it, `planner` and `coder`."""
    bus.join("planner")
    bus.join("coder")
    return bus
