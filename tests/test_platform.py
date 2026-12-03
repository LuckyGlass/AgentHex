"""The platform: the mark, the clock that settles every open bus, and its pages (plan sections 5.1, 6.4, 16.4, 18.4)."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from conftest import Bus, add_member, attempt

from agenthex import __version__, identity, platform, registry
from agenthex import rules
from agenthex.clock import ManualClock, iso
from agenthex.store import Store

MINUTE = 60_000
SIXTY = 60_000
HOUR = 60 * MINUTE
JSON_TYPE = "application/json; charset=utf-8"
POLICY = "content-security-policy"
TOKEN = "the-token-of-this-test"
PLACEHOLDER = "__AGENTHEX_TOKEN__"


def within(seconds: float, answered: Callable[[], Any]) -> Any:
    """Wait for `answered` to have something, on the real clock and only as long as it takes."""
    limit = time.monotonic() + seconds
    while True:
        got = answered()
        if got is not None:
            return got
        assert time.monotonic() < limit, f"nothing came within {seconds} seconds"
        time.sleep(0.01)


def probes(bus: Bus) -> list[dict[str, Any]]:
    return bus.sql("SELECT * FROM messages WHERE kind = 'probe' ORDER BY id")


def store_files(bus_dir: Path) -> dict[str, bytes | None]:
    """The store and its write-ahead log as they are on disk; nothing, where there is no file (I48)."""
    return {
        name: (bus_dir / name).read_bytes() if (bus_dir / name).exists() else None
        for name in ("bus.sqlite3", "bus.sqlite3-wal")
    }


def as_before(bus_dir: Path, before: dict[str, bytes | None]) -> bool:
    """Whether the store and the log hold what they held. A read in WAL mode may create the log
    and the shared-memory index beside the store, and a read-only connection cannot take them
    away again (I48): a file that was not there is not compared."""
    after = store_files(bus_dir)
    return all(after[name] == content for name, content in before.items() if content is not None)


def tree(root: Path) -> dict[str, bytes]:
    """Every file under a directory and what is in it: what was written, and what was not."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def at(bus: Bus) -> str:
    """The workspace of a bus, spelled as the registry holds it."""
    return str(bus.workspace.resolve())


# ---- the mark


def test_no_mark_says_the_platform_is_not_running_and_clearing_says_nothing() -> None:
    assert platform.read_mark() is None
    assert platform.is_running() is False
    platform.clear_mark()
    assert platform.read_mark() is None


def test_the_mark_names_the_process_and_its_beat_and_is_taken_away_when_cleared() -> None:
    platform.write_mark(port=4321)

    mark = platform.read_mark()

    assert mark == {"pid": os.getpid(), "beat": mark["beat"], "port": 4321, "version": __version__}
    assert abs(mark["beat"] - time.time()) < 5
    assert platform.is_running() is True
    platform.clear_mark()
    assert platform.read_mark() is None
    assert platform.is_running() is False


def test_a_beat_older_than_the_stale_window_says_the_platform_is_not_running() -> None:
    platform.write_mark()
    beat = float(platform.read_mark()["beat"])
    assert platform.is_running(at_s=beat) is True
    assert platform.is_running(at_s=beat + platform.STALE_S - 0.5) is True
    assert platform.is_running(at_s=beat + platform.STALE_S + 0.5) is False  # too old to be trusted


def test_a_mark_that_names_a_process_that_is_not_running_says_the_platform_is_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        gone.wait(timeout=60)
        with monkeypatch.context() as patch:
            patch.setattr(platform.os, "getpid", lambda: gone.pid)
            platform.write_mark()  # a fresh beat, from a process that has ended
    finally:
        if gone.poll() is None:
            gone.kill()
            gone.wait(timeout=60)
    assert platform.read_mark()["pid"] == gone.pid

    assert platform.is_running() is False


@pytest.mark.parametrize(
    "text",
    ["", "{not json", "[]", '"x"', "3", "null"],
    ids=["empty", "not json", "a list", "a string", "a number", "null"],
)
def test_a_mark_that_cannot_be_read_or_is_no_object_is_no_mark(text: str) -> None:
    registry.mark_path().parent.mkdir(parents=True, exist_ok=True)
    registry.mark_path().write_text(text, encoding="utf-8")
    assert platform.read_mark() is None
    assert platform.is_running() is False


@pytest.mark.parametrize(
    "text",
    ['{"pid": 1}', '{"beat": 1}', '{"beat": "now", "pid": 1}', '{"beat": null, "pid": 1}', '{"beat": 1, "pid": "now"}'],
    ids=["no beat", "no process", "a beat that is no time", "a beat that is nothing", "a process that is no id"],
)
def test_a_mark_that_names_no_beat_or_no_process_says_the_platform_is_not_running(text: str) -> None:
    """`is_running` is asked by every call a member makes: it answers, and never raises."""
    registry.mark_path().parent.mkdir(parents=True, exist_ok=True)
    registry.mark_path().write_text(text, encoding="utf-8")
    assert platform.is_running() is False


def test_with_no_mark_the_platform_says_it_is_not_running(clock: ManualClock) -> None:
    """On this test's own home (the fixture `own_home`), where no platform has left a mark."""
    assert platform.is_running() is False
    assert platform.Platform(clock=clock).buses()["platform"] == {
        "running": False,
        "pid": os.getpid(),
        "beat": None,
        "version": __version__,
        "skill_path": str(Path(__file__).resolve().parent.parent / "agenthex" / "SKILL.md"),
    }


def test_a_platform_has_a_token_of_its_own(clock: ManualClock) -> None:
    """The token is what the page sends back, and no other page has it (I14, I61)."""
    tokens = {platform.Platform(clock=clock).token for _ in range(3)}
    assert len(tokens) == 3
    assert all(isinstance(token, str) and len(token) >= 32 for token in tokens)


# ---- the clock


def test_tick_returns_how_many_deadlines_it_settled_and_settles_each_once(bus: Bus, clock: ManualClock) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    keeper = platform.Keeper(clock)

    clock.advance(SIXTY - 1)
    assert keeper.tick() == 0  # not yet
    clock.advance(1)
    assert keeper.tick() == 1  # the probe
    assert keeper.tick() == 0  # once
    assert keeper.settled == 1
    assert [p["to_spec"] for p in probes(bus)] == ["coder"]


def test_tick_settles_what_is_due_on_every_open_bus_and_on_no_closed_one(clock: ManualClock, tmp_path: Path) -> None:
    open_one, other, closed = (tmp_path / name for name in ("open", "other", "closed"))
    for workspace in (open_one, other, closed):
        workspace.mkdir()
        add_member(Bus(clock, workspace), "coder", poll_interval_ms=SIXTY)
    with Store.open(closed / ".agenthex", clock=clock) as store, store.transaction():
        store.run("UPDATE bus SET state = 'closed' WHERE id = 1")
    clock.advance(SIXTY)

    assert platform.Keeper(clock).tick() == 2

    for workspace, how_many in ((open_one, 1), (other, 1), (closed, 0)):
        with Store.open(workspace / ".agenthex", clock=clock, readonly=True) as store:
            assert store.one("SELECT COUNT(*) AS n FROM messages WHERE kind = 'probe'")["n"] == how_many


def test_tick_skips_a_bus_whose_directory_has_vanished_and_goes_on(bus: Bus, clock: ManualClock, tmp_path: Path) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    (tmp_path / "gone").mkdir()
    vanished = Bus(clock, tmp_path / "gone")
    add_member(vanished, "coder", poll_interval_ms=SIXTY)
    shutil.rmtree(vanished.dir)
    clock.advance(SIXTY)

    assert platform.Keeper(clock).tick() == 1

    assert [p["to_spec"] for p in probes(bus)] == ["coder"]
    assert registry.find(vanished.workspace) is None  # a place that holds nothing is forgotten


def test_tick_takes_no_hand_on_a_bus_where_nothing_is_due(bus: Bus, clock: ManualClock) -> None:
    """A view must find the store as it was: with nothing to do, the clock leaves it byte for byte."""
    add_member(bus, "coder")
    before = store_files(bus.dir)
    assert platform.Keeper(clock).tick() == 0
    assert store_files(bus.dir) == before


def test_a_member_that_fell_silent_is_probed_and_marked_unreachable_by_the_clock_alone(
    bus: Bus, clock: ManualClock
) -> None:
    """No member makes a call: only the clock moves, and each settling is the keeper's (D66)."""
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    start = clock.now()
    keeper = platform.Keeper(clock)

    clock.advance(SIXTY - 1)
    assert keeper.tick() == 0
    clock.advance(1)
    assert keeper.tick() == 1
    assert [(p["to_spec"], p["created_ms"]) for p in probes(bus)] == [("coder", start + SIXTY)]
    clock.advance(SIXTY - 1)
    assert keeper.tick() == 0
    clock.advance(1)
    assert keeper.tick() == 1

    assert bus.sql("SELECT state FROM members") == [{"state": "unreachable"}]
    assert bus.sql(
        "SELECT kind, at_ms FROM events WHERE kind IN ('probe.sent', 'member.unreachable') ORDER BY id"
    ) == [
        {"kind": "probe.sent", "at_ms": start + SIXTY},
        {"kind": "member.unreachable", "at_ms": start + 2 * SIXTY},
    ]
    clock.advance(HOUR)
    assert keeper.tick() == 0


class StopAfter:
    """Stands in for the stop of the loop: set once the loop has waited `beats` times."""

    def __init__(self, beats: int) -> None:
        self.left = beats
        self.stopped = False
        self.marks: list[dict[str, Any] | None] = []

    def is_set(self) -> bool:
        return self.stopped

    def wait(self, seconds: float) -> bool:
        self.marks.append(platform.read_mark())  # what stands after each beat
        self.left -= 1
        self.stopped = self.left <= 0
        return self.stopped


def test_a_beat_whose_mark_cannot_be_written_does_not_end_the_keeper(
    bus: Bus, clock: ManualClock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every call reads the mark, and on Windows a file cannot be replaced while it is being read. The
    mark of the beat before stands, the next beat writes it again, and no clock is lost."""
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    clock.advance(SIXTY)
    write = platform.write_mark
    beats = 0

    def refused_once(port: int | None = None) -> None:
        nonlocal beats
        beats += 1
        if beats == 1:
            raise PermissionError(13, "the mark is being read")
        write(port)

    monkeypatch.setattr(platform, "write_mark", refused_once)
    keeper = platform.Keeper(clock)
    stop = StopAfter(2)

    keeper.loop(should_stop=stop)  # type: ignore[arg-type]

    assert len(stop.marks) == 2 and stop.marks[0] is None  # the refused beat wrote nothing
    written = stop.marks[1]
    assert written == {"pid": os.getpid(), "beat": written["beat"], "port": None, "version": __version__}
    assert len(probes(bus)) == 1  # the clock ran on the beat whose mark was refused, and on the next
    assert "could not write its mark" in capsys.readouterr().err
    assert platform.read_mark() is None  # ended: the mark is taken away


def test_the_loop_keeps_a_fresh_mark_while_it_runs_and_takes_it_away_when_it_stops(
    bus: Bus, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_member(bus, "coder", poll_interval_ms=SIXTY)
    clock.advance(SIXTY)
    monkeypatch.setattr(platform, "INTERVAL_S", 0.05)
    stop = threading.Event()
    thread = threading.Thread(
        target=platform.Keeper(clock).loop, kwargs={"should_stop": stop, "port": 4321}, name="keeper-under-test", daemon=True
    )
    try:
        thread.start()
        first = within(10, platform.read_mark)
        assert (first["pid"], first["port"]) == (os.getpid(), 4321)
        assert abs(first["beat"] - time.time()) < platform.STALE_S

        def beaten_again() -> dict[str, Any] | None:
            mark = platform.read_mark()
            return mark if mark is not None and mark["beat"] > first["beat"] else None

        later = within(10, beaten_again)  # it beats on, and the mark stays fresh
        assert abs(later["beat"] - time.time()) < platform.STALE_S
        assert within(10, lambda: platform.is_running() or None) is True
        assert len(within(10, lambda: probes(bus) or None)) == 1  # and nobody called
    finally:
        stop.set()
        thread.join(10)
    assert not thread.is_alive()
    assert platform.read_mark() is None
    assert platform.is_running() is False


# ---- the pages, served by this process


class Answer:
    """What one request got: the status, the headers by their lower-case names, and the body."""

    def __init__(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        self.status = status
        self.headers = {name.lower(): value for name, value in headers}
        self.body = body

    @property
    def data(self) -> dict[str, Any]:
        """The body as the JSON object it must be, read as UTF-8."""
        assert self.headers.get("content-type") == JSON_TYPE
        return json.loads(self.body)

    @property
    def error(self) -> dict[str, Any]:
        return self.data["error"]


class Site:
    """The pages of a platform, served by this process on a port of its own."""

    def __init__(self, clock: ManualClock) -> None:
        self.server = platform.Server((platform.HOST, 0), platform.Handler)
        self.platform = platform.Platform(clock=clock, token=TOKEN)
        self.server.platform = self.platform  # type: ignore[attr-defined]
        platform.Handler.platform = self.platform  # type: ignore[assignment]
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, name="platform-under-test", daemon=True
        )
        self.address = f"http://{platform.HOST}:{self.server.server_address[1]}"

    def send(
        self, method: str, path: str, body: Any = None, *, token: str | None = TOKEN, host: str | None = None
    ) -> Answer:
        """One request, as the page makes it: a JSON body, the token on a POST (`None` sends none)."""
        headers = {"Host": host} if host is not None else {}
        if token is not None:
            headers[platform.TOKEN_HEADER] = token
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.address + path, data=raw, headers=headers, method=method)
        for attempt in (1, 2):
            try:
                return self._exchange(request)
            except (ConnectionAbortedError, ConnectionResetError):
                # A read may be asked for again: once in some three thousand connections on this
                # machine one is aborted before a byte of an answer arrives, for no reason found
                # in the server. A change is never asked for twice.
                if method != "GET" or attempt == 2:
                    raise
        raise AssertionError("unreachable")

    def _exchange(self, request: urllib.request.Request) -> Answer:
        try:
            with urllib.request.urlopen(request, timeout=10) as came:
                return Answer(came.status, came.getheaders(), came.read())
        except urllib.error.HTTPError as refused:
            return Answer(refused.code, refused.getheaders(), refused.read())

    def get(self, path: str, *, host: str | None = None) -> Answer:
        return self.send("GET", path, host=host, token=None)

    def post(self, path: str, body: Any = None, *, token: str | None = TOKEN, host: str | None = None) -> Answer:
        return self.send("POST", path, body, token=token, host=host)

    def status(self, bus: Bus) -> Answer:
        return self.get(f"/api/bus/status?w={quote(at(bus), safe='')}")

    def log(self, bus: Bus, *filters: str) -> Answer:
        return self.get(f"/api/bus/log?w={quote(at(bus), safe='')}" + "".join(f"&{f}" for f in filters))

    def command(self, bus: Bus, *args: str) -> Answer:
        return self.post("/api/bus/command", {"w": at(bus), "args": list(args)})


@pytest.fixture
def site(clock: ManualClock) -> Iterator[Site]:
    """The pages of a platform, served by this process on a port of its own.

    Whatever the test does, the server is stopped, its socket is closed and every thread
    of it has ended before the next test starts: this is the test's `finally`.
    """
    made = Site(clock)
    threads_before = threading.active_count()
    made.thread.start()
    try:
        yield made
    finally:
        made.server.shutdown()
        made.server.server_close()
        made.thread.join(10)
        # A request is answered in a thread of its own: none may outlive the test.
        limit = time.monotonic() + 5
        while threading.active_count() > threads_before and time.monotonic() < limit:
            time.sleep(0.01)
        assert not made.thread.is_alive(), "the server did not stop"
        assert threading.active_count() == threads_before, "a thread of the server is still running"


@pytest.fixture
def twins(clock: ManualClock, tmp_path: Path) -> tuple[Bus, Bus]:
    """Two buses made the same way, a member on each: a command is typed on the one and asked
    for through the panel on the other."""
    made = []
    for name in ("typed", "served"):
        (tmp_path / name).mkdir()
        bus = Bus(clock, tmp_path / name)
        add_member(bus, "coder")
        made.append(bus)
    return made[0], made[1]


@pytest.fixture
def pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pages of a stand-in, so that no test depends on what the real pages say."""
    where = tmp_path / "web"
    where.mkdir()
    (where / "index.html").write_bytes(
        b'<!doctype html>\n<meta name="agenthex-token" content="' + PLACEHOLDER.encode() + b'">\n<p>AgentHex</p>\n'
    )
    (where / "app.js").write_bytes(b"const meta = document.querySelector('meta');\n")
    # A file outside them, which a path that tries to leave the pages would find.
    (tmp_path / "pyproject.toml").write_bytes(b"this is not a page")
    monkeypatch.setattr(platform, "WEB_DIR", where)
    return where


# ---- the control panel


@pytest.mark.parametrize("cancel", [False, True])
def test_native_folder_selection_returns_a_path_or_cancel_without_writing(
    site: Site, bus: Bus, monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    selected = None if cancel else at(bus)
    before = tree(bus.workspace)
    registry_before = tree(registry.home())

    def chooser(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        assert args == [sys.executable, "-m", "agenthex.folder_picker", at(bus), "zh"]
        # A chooser must not stop the server answering other requests.
        # Use the page so this independent request does not open SQLite and create
        # its permitted empty WAL/SHM files inside the tree being compared below.
        assert site.get("/").status == 200
        return subprocess.CompletedProcess(args, 0, json.dumps({"ok": True, "path": selected}))

    monkeypatch.setattr(platform.subprocess, "run", chooser)
    answer = site.post("/api/workspaces/pick", {"path": at(bus), "language": "zh"})
    assert answer.status == 200
    assert answer.data == {"ok": True, "path": selected}
    assert tree(bus.workspace) == before
    assert tree(registry.home()) == registry_before


def test_native_folder_picker_requires_host_token_and_valid_arguments(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("An unauthorized or malformed request must never open a chooser")

    monkeypatch.setattr(platform.subprocess, "run", unexpected)
    endpoint = "/api/workspaces/pick"
    assert site.post(endpoint, {}, token=None).status == 403
    assert site.post(endpoint, {}, host="elsewhere.example").status == 403
    for body in ({"path": []}, {"path": None}, {"language": "unknown"}, {"language": {}}):
        answer = site.post(endpoint, body)
        assert (answer.status, answer.error["code"]) == (400, "bad_arguments")


@pytest.mark.parametrize("failure", ["no_toolkit", "bad_output", "timeout", "missing_path"])
def test_native_folder_picker_errors_allow_retry(
    site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    def failed(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, 300)
        output = {"no_toolkit": '{"ok": false}', "bad_output": "not JSON", "missing_path": json.dumps({"ok": True, "path": str(tmp_path / "missing")})}
        return subprocess.CompletedProcess(args, 0, output[failure])

    monkeypatch.setattr(platform.subprocess, "run", failed)
    answer = site.post("/api/workspaces/pick", {})
    assert answer.error["code"] == ("folder_picker_timeout" if failure == "timeout" else "folder_picker_unavailable")
    monkeypatch.setattr(platform.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, '{"ok": true, "path": null}'))
    assert site.post("/api/workspaces/pick", {}).data == {"ok": True, "path": None}


def test_only_one_native_folder_picker_can_be_open(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("A second chooser must not be opened")

    monkeypatch.setattr(platform.subprocess, "run", unexpected)
    with site.platform._folder_picker_lock:
        answer = site.post("/api/workspaces/pick", {})
    assert (answer.status, answer.error["code"]) == (400, "folder_picker_busy")


def test_the_control_panel_answers_every_bus_with_its_state_and_how_many_are_on_it(
    site: Site, bus: Bus, clock: ManualClock, tmp_path: Path
) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    add_member(bus, "ghost", state="unreachable")
    (tmp_path / "other").mkdir()
    other = Bus(clock, tmp_path / "other")
    other.call("close")  # with nobody on it, a bus that is closing is closed at once

    out = site.get("/api/buses").data

    assert out["ok"] is True
    skill_path = Path(out["platform"]["skill_path"])
    assert skill_path.is_absolute()
    assert skill_path.read_text(encoding="utf-8").startswith("---\nname: agenthex\n")
    assert out["platform"] == {
        "running": False, "pid": os.getpid(), "beat": None, "version": __version__,
        "skill_path": str(Path(__file__).resolve().parent.parent / "agenthex" / "SKILL.md"),
    }
    assert [
        (b["workspace"], b["bus_dir"], b["state"], b["members"], b["present"], b["unreachable"])
        for b in out["buses"]
    ] == [
        (at(bus), str(bus.dir), "open", 3, 2, 1),
        (at(other), str(other.dir), "closed", 0, 0, 0),
    ]


def test_the_control_panel_answers_that_the_platform_is_running_from_its_mark(site: Site) -> None:
    platform.write_mark(port=4321)

    running = site.get("/api/buses").data["platform"]

    assert (running["running"], running["pid"], running["version"]) == (True, os.getpid(), __version__)
    assert abs(running["beat"] - time.time()) < platform.STALE_S


# ---- who may change something


@pytest.mark.parametrize("token", [None, "", "not-the-token"], ids=["no token", "an empty token", "a wrong token"])
def test_a_post_without_the_token_is_refused_and_changes_nothing(site: Site, bus: Bus, token: str | None) -> None:
    add_member(bus, "coder")
    before = store_files(bus.dir)

    answer = site.post("/api/bus/command", {"w": at(bus), "args": ["close"]}, token=token)

    assert (answer.status, answer.error["code"]) == (403, "bad_token")
    assert bus.sql("SELECT state FROM bus") == [{"state": "open"}]
    assert store_files(bus.dir) == before


def test_no_bus_is_made_by_a_post_without_the_token(site: Site, tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()

    answer = site.post("/api/buses", {"workspace": str(workspace)}, token=None)

    assert (answer.status, answer.error["code"]) == (403, "bad_token")
    assert list(workspace.iterdir()) == []
    assert registry.load() == {"buses": []}


@pytest.mark.parametrize("name", ["elsewhere.example", "localhost.elsewhere.example", "127.0.0.1.elsewhere.example"])
def test_a_request_under_another_name_is_refused(site: Site, name: str) -> None:
    """A page on another site that pointed its own name at the loopback address could not read the buses."""
    reading = site.get("/api/buses", host=name)
    changing = site.post("/api/buses", {"workspace": "C:/nowhere"}, host=name)
    assert [(a.status, a.error["code"]) for a in (reading, changing)] == [(403, "bad_host"), (403, "bad_host")]
    assert registry.load() == {"buses": []}


def test_a_request_under_the_platform_s_own_names_is_answered(site: Site) -> None:
    port = site.server.server_address[1]
    assert site.get("/api/buses", host=f"{platform.HOST}:{port}").status == 200
    assert site.get("/api/buses", host=f"localhost:{port}").status == 200


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"[1, 2]", b'"a string"', b"5", b"null", b'{"workspace": "\xff"}'],
    ids=["not json", "a list", "a string", "a number", "null", "not utf-8"],
)
def test_a_body_that_is_not_json_or_not_an_object_is_a_failure_in_json(site: Site, raw: bytes) -> None:
    answer = site.post("/api/buses", raw)

    assert (answer.status, answer.error["code"]) == (400, "bad_json")
    assert isinstance(answer.error["message"], str)
    assert registry.load() == {"buses": []}


@pytest.mark.parametrize(
    "headers",
    [{}, {platform.TOKEN_HEADER: "not-the-token"}, {"Host": "elsewhere.example", platform.TOKEN_HEADER: TOKEN}],
    ids=["no token", "a wrong token", "another name"],
)
def test_a_post_that_is_refused_reads_what_came_with_it_before_it_is_answered(headers: dict[str, str]) -> None:
    """A connection closed with something unread is reset on Windows, and the one asking loses the
    refusal: with a body of 300 000 bytes, three answers in four were lost before this was read."""
    body = b'{"w": "nowhere", "pad": "' + b"p" * 300_000 + b'"}'
    handler = object.__new__(platform.Handler)
    handler.headers = {"Host": platform.HOST, "Content-Length": str(len(body)), **headers}
    handler.rfile = io.BytesIO(body)
    handler.platform = platform.Platform(clock=ManualClock(0), token=TOKEN)
    read_when_answered: list[tuple[int, int]] = []

    def answer(payload: dict[str, Any], status: int = 200) -> None:
        read_when_answered.append((status, handler.rfile.tell()))

    handler._reply = answer  # type: ignore[method-assign]
    handler.do_POST()

    assert read_when_answered == [(403, len(body))]


# ---- making a bus


def test_a_bus_is_made_from_the_control_panel_and_its_key_shown_once(site: Site, tmp_path: Path, clock: ManualClock) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()

    answer = site.post("/api/buses", {"workspace": str(workspace)})

    assert answer.status == 200
    made = answer.data
    assert made["ok"] is True
    assert made["shown_once"] is True
    key = made["key"]
    assert isinstance(key, str) and len(key) >= 32
    assert made["bus"] == {
        "workspace": str(workspace.resolve()),
        "bus_dir": str(workspace / ".agenthex"),
        "state": "open",
        "added_at": made["bus"]["added_at"],
        "members": 0,
        "present": 0,
        "unreachable": 0,
    }
    # Only the hash of the key is kept (D04), the bus is on the platform's clock, and ...
    with Store.open(made["bus"]["bus_dir"], clock=clock) as store:
        assert store.bus()["key_hash"] == identity.token_hash(key)
        assert [(e["kind"], e["at_ms"]) for e in store.all("SELECT * FROM events")] == [("bus.created", clock.now())]
    # ... the key is in no answer after the one that made the bus.
    assert key not in json.dumps(site.get("/api/buses").data)
    assert site.get("/api/buses").data["buses"] == [made["bus"]]


def test_a_second_bus_in_the_same_workspace_is_refused_and_the_first_stands(site: Site, tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    first = site.post("/api/buses", {"workspace": str(workspace)}).data["bus"]
    before = tree(workspace)

    refused = site.post("/api/buses", {"workspace": str(workspace)})

    assert (refused.status, refused.error["code"]) == (400, "workspace_has_bus")
    assert tree(workspace) == before
    assert site.get("/api/buses").data["buses"] == [first]


@pytest.mark.parametrize("what", ["a file", "a directory that is not there"])
def test_a_workspace_that_is_no_directory_is_refused(site: Site, tmp_path: Path, what: str) -> None:
    workspace = tmp_path / ("a-file.txt" if what == "a file" else "nowhere")
    if what == "a file":
        workspace.write_text("not a directory", encoding="utf-8")

    answer = site.post("/api/buses", {"workspace": str(workspace)})

    assert (answer.status, answer.error["code"]) == (400, "no_workspace")
    assert [p.name for p in tmp_path.iterdir()] == (["a-file.txt"] if what == "a file" else [])
    assert site.get("/api/buses").data["buses"] == []


@pytest.mark.parametrize(
    "body", [{}, {"workspace": ""}, {"workspace": "   "}, {"workspace": None}],
    ids=["nothing given", "an empty path", "a blank path", "no path at all"],
)
def test_an_empty_path_is_refused(site: Site, body: dict[str, Any]) -> None:
    answer = site.post("/api/buses", body)
    assert (answer.status, answer.error["code"]) == (400, "no_workspace")


# ---- reading a bus


def test_the_status_of_a_bus_answers_what_the_command_line_shows_with_the_settings(
    site: Site, bus: Bus, clock: ManualClock
) -> None:
    add_member(bus, "planner")
    add_member(bus, "coder")
    add_member(bus, "ghost", state="unreachable")
    ask = bus.send("planner", "coder", "where do we stand?")["msg_id"]
    bus.call("config", "set", "busy_max", "45m")
    clock.advance(MINUTE)

    out = site.status(bus).data

    assert out == {"ok": True, **bus.call("status"), "settings": bus.call("config")["settings"]}
    assert out.keys() >= {"ok", "bus", "members", "proposals", "asks", "packages", "settings"}
    assert (out["bus"]["members"], out["bus"]["present"], out["bus"]["unreachable"]) == (3, 2, 1)
    assert [(m["role"], m["state"]) for m in out["members"]] == [
        ("planner", "present"),
        ("coder", "present"),
        ("ghost", "unreachable"),
    ]
    assert [(a["msg_id"], a["awaiting"]) for a in out["asks"]] == [(ask, ["coder"])]  # what is waited for
    assert (out["proposals"], out["packages"]) == ([], [])
    assert out["settings"]["busy_max"] == {"ms": 45 * MINUTE, "for": "45m"}


def test_the_log_of_a_bus_answers_what_the_command_line_shows_with_the_receipts(site: Site, bus: Bus, clock: ManualClock) -> None:
    add_member(bus, "planner")
    add_member(bus, "coder")
    add_member(bus, "reviewer")
    first = bus.send("planner", "coder", "第一份报告：正在跑测试", kind="report", tag="review")["msg_id"]
    second = bus.send("planner", "coder,reviewer", "second")["msg_id"]
    clock.advance(MINUTE)
    bus.call("ack", "--as", "coder", "--msg-id", first, "--note", "seen")

    answer = site.log(bus)

    assert answer.data == bus.call("log")
    assert [m["msg_id"] for m in answer.data["messages"]] == [first, second]
    assert answer.data["messages"][0]["acks"] == {
        "coder": {"acked_at": iso(clock.now()), "verdict": None, "note": "seen"}
    }
    assert answer.data["messages"][1]["acks"] == {}
    assert "第一份报告：正在跑测试" in answer.body.decode("utf-8")  # UTF-8, as the contract says


def test_the_log_api_exposes_both_invitation_rounds_and_their_recorded_closure(site: Site, bus: Bus) -> None:
    add_member(bus, "planner")
    add_member(bus, "coder")
    bus.call(
        "wp", "open", "--as", "planner", "Review the parser",
        "--spec", "Deliver a review.", "--named", "coder",
    )
    first, = site.log(bus).data["messages"]
    assert first["offer"] == {"type": "requester", "round": 1, "state": "open", "closed_at": None}
    bus.clock.advance(1)
    bus.call("ack", "--as", "coder", "--msg-id", first["msg_id"])

    answer = site.log(bus)

    assert answer.status == 200
    assert answer.data == bus.call("log")
    closed, opened = answer.data["messages"]
    assert closed["offer"] == {
        "type": "requester", "round": 1, "state": "closed", "closed_at": iso(bus.clock.now()),
    }
    assert opened["offer"] == {"type": "system", "round": 2, "state": "open", "closed_at": None}


def test_the_log_of_a_bus_is_filtered_as_the_command_line_filters_it(site: Site, bus: Bus) -> None:
    add_member(bus, "planner")
    add_member(bus, "coder")
    for i in range(4):
        bus.send("planner", "coder", f"m{i}", **({"tag": "review"} if i % 2 else {}))

    for filters in (("tag=review",), ("after=2",), ("limit=2",), ("after=1", "limit=2", "tag=review")):
        answer = site.log(bus, *filters)
        assert answer.data == bus.call("log", *[part for f in filters for part in ("--" + f.split("=")[0], f.split("=")[1])]), filters


def test_a_bus_the_registry_does_not_hold_is_a_failure_in_json_with_status_404(site: Site, bus: Bus, tmp_path: Path) -> None:
    nowhere = str(tmp_path / "nowhere")
    registry.upsert(nowhere, tmp_path / "nowhere" / ".agenthex")  # a place the registry holds that holds no bus
    asking = [
        site.get(f"/api/bus/status?w={quote(at(bus) + '-elsewhere', safe='')}"),
        site.get(f"/api/bus/log?w={quote(at(bus) + '-elsewhere', safe='')}"),
        site.post("/api/bus/command", {"w": at(bus) + "-elsewhere", "args": ["close"]}),
        site.post("/api/buses/destroy", {"workspace": at(bus) + "-elsewhere", "confirm": True}),
        site.get(f"/api/bus/status?w={quote(nowhere, safe='')}"),
    ]

    assert [(a.status, a.error["code"]) for a in asking] == [(404, "unknown_bus")] * 4 + [(404, "bus_not_found")]
    assert bus.sql("SELECT state FROM bus") == [{"state": "open"}]


def test_a_request_the_interface_does_not_know_is_a_failure_in_json(site: Site, bus: Bus) -> None:
    w = quote(at(bus), safe="")
    asking = [
        (site.get("/api/nothing"), 404, "not_found"),
        (site.post("/api/nothing", {}), 404, "not_found"),
        (site.get("/api/bus/status"), 400, "missing_parameter"),
        (site.get(f"/api/bus/log?w={w}&limit=abc"), 400, "bad_parameter"),
        (site.post("/api/bus/command", {"w": at(bus), "args": "close"}), 400, "bad_arguments"),
        (site.post("/api/bus/command", {"w": at(bus), "args": ["close", 7]}), 400, "bad_arguments"),
    ]
    assert [(a.status, a.error["code"]) for a, _, _ in asking] == [(status, code) for _, status, code in asking]
    assert bus.sql("SELECT state FROM bus") == [{"state": "open"}]


# ---- the owner's commands


@pytest.mark.parametrize(
    "args",
    [
        ["config", "set", "busy_max", "45m"],
        ["close"],
        ["admin", "eject", "coder", "--reason", "it never votes", "--confirm", "coder"],
        ["admin", "release", "src/a.py", "--reason", "the owner needs it", "--confirm", "src/a.py"],
    ],
    ids=["config set", "close", "admin eject", "admin release"],
)
def test_an_owner_command_is_answered_exactly_as_the_command_line_prints_it(
    site: Site, twins: tuple[Bus, Bus], args: list[str]
) -> None:
    typed, served = twins

    answer = site.command(served, *args)

    assert answer.status == 200
    assert answer.data == typed.call(*args)
    # And it ran at the same moment, on the platform's clock: the bus keeps the same facts.
    assert served.sql("SELECT * FROM events") == typed.sql("SELECT * FROM events")


def test_an_owner_command_that_fails_answers_the_command_line_s_own_error(site: Site, bus: Bus) -> None:
    add_member(bus, "coder")
    facts = bus.sql("SELECT * FROM events")
    args = ["admin", "eject", "nobody", "--reason", "why", "--confirm", "nobody"]

    answer = site.command(bus, *args)

    assert (answer.status, answer.data) == (400, attempt(bus, *args)[1])
    assert bus.sql("SELECT * FROM events") == facts


def test_key_rotate_through_the_panel_prints_a_new_key_once(bus: Bus, site: Site) -> None:
    add_member(bus, "coder")
    old = bus.key

    answer = site.command(bus, "key", "rotate")

    new = answer.data["key"]
    assert answer.data == {"ok": True, "key": new, "shown_once": True}
    assert isinstance(new, str) and len(new) >= 32 and new != old
    assert bus.sql("SELECT key_hash FROM bus")[0]["key_hash"] == identity.token_hash(new)
    assert new not in json.dumps(site.status(bus).data) + json.dumps(site.log(bus).data)
    assert new not in json.dumps(site.get("/api/buses").data)


@pytest.mark.parametrize(
    "args",
    [
        ["send", "--to", "all", "--kind", "report", "--body", "from the owner"],
        ["vote", "1", "--accept"],
        ["ack", "--msg-id", "1"],
        ["join", "--as", "newcomer", "--key", "a-key"],
        ["leave", "--handoff", "bye"],
        ["roster"],
        ["log"],
        ["wp", "list"],
        ["wp", "open", "a title", "--spec", "do it"],
        ["lock", "add", "1", "src/a.py"],
        ["create", "--workspace", "C:/nowhere"],
        ["timer"],
        [],
    ],
    ids=[
        "send", "vote", "ack", "join", "leave", "roster", "log", "wp list", "wp open", "lock add", "create", "timer", "nothing",
    ],
)
def test_what_is_not_one_of_the_owner_s_commands_is_refused(site: Site, bus: Bus, args: list[str]) -> None:
    add_member(bus, "coder")
    facts = bus.sql("SELECT * FROM events")

    answer = site.command(bus, *args)

    assert (answer.status, answer.error["code"]) == (400, "not_owner_command")
    assert answer.error["details"] == {"args": args}
    assert bus.sql("SELECT * FROM events") == facts


@pytest.mark.parametrize(
    "args, given_only_as",
    [
        (["config"], "`config set`"),
        (["config", "unset", "busy_max"], "`config set`"),
        (["key"], "`key rotate`"),
        (["admin"], "`admin eject`; `admin release`"),
        (["admin", "promote", "coder"], "`admin eject`; `admin release`"),
    ],
)
def test_an_owner_command_in_a_form_that_does_not_exist_is_refused(
    site: Site, bus: Bus, args: list[str], given_only_as: str
) -> None:
    add_member(bus, "coder")
    facts = bus.sql("SELECT * FROM events")

    answer = site.command(bus, *args)

    assert (answer.status, answer.error["code"]) == (400, "not_owner_command")
    assert given_only_as in answer.error["message"]
    assert bus.sql("SELECT * FROM events") == facts


def test_an_owner_command_whose_rule_is_not_built_answers_not_built_and_the_server_goes_on(
    site: Site, bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The contract's own answer for a rule still to be written (I65): said in JSON, and no clock is lost."""
    add_member(bus, "coder")
    facts = bus.sql("SELECT * FROM events")

    def not_written(store: Store, now: int, paths: list[str], *, reason: str = "") -> dict[str, Any]:
        raise NotImplementedError

    monkeypatch.setattr(rules.locks, "force_release", not_written)

    answer = site.command(bus, "admin", "release", "src/a.py", "--reason", "why", "--confirm", "src/a.py")

    assert (answer.status, answer.data) == (
        400,
        {"ok": False, "error": {"code": "not_built", "message": "That command is not built yet."}},
    )
    assert bus.sql("SELECT * FROM events") == facts
    assert site.get("/api/buses").status == 200


# ---- destroying a bus


@pytest.mark.parametrize("confirm", [{}, {"confirm": False}, {"confirm": "yes"}], ids=["nothing", "false", "a word"])
def test_destroying_needs_the_second_confirmation(site: Site, bus: Bus, confirm: dict[str, Any]) -> None:
    bus.call("close")
    before = tree(bus.dir)

    answer = site.post("/api/buses/destroy", {"workspace": at(bus), **confirm})

    assert (answer.status, answer.error["code"]) == (400, "confirmation_required")
    assert tree(bus.dir) == before
    assert registry.find(bus.workspace) is not None


@pytest.mark.parametrize("closing", [False, True], ids=["open", "closing"])
def test_destroying_a_bus_that_is_not_closed_is_refused_and_the_bus_stays(
    site: Site, bus: Bus, closing: bool
) -> None:
    add_member(bus, "coder")
    if closing:
        bus.call("close")
    state = bus.sql("SELECT state FROM bus")[0]["state"]
    before = store_files(bus.dir)

    answer = site.post("/api/buses/destroy", {"workspace": at(bus), "confirm": True})

    assert (answer.status, answer.error["code"], answer.error["details"]) == (400, "bus_not_closed", {"state": state})
    assert [b["state"] for b in site.get("/api/buses").data["buses"]] == [state]  # still listed
    assert store_files(bus.dir)["bus.sqlite3"] is not None  # still there
    assert as_before(bus.dir, before)  # and still as it was


def test_destroying_a_closed_bus_removes_it_and_nothing_else_in_the_workspace(site: Site, bus: Bus) -> None:
    add_member(bus, "coder")
    kept = {"src/main.py": b"print('hello')\n", "README.md": "mine\n".encode("utf-8")}
    for name, content in kept.items():
        (bus.workspace / name).parent.mkdir(parents=True, exist_ok=True)
        (bus.workspace / name).write_bytes(content)
    bus.call("close")
    bus.call("leave", "--as", "coder", "--handoff", "done")  # the last one out closes the bus
    assert bus.sql("SELECT state FROM bus") == [{"state": "closed"}]

    answer = site.post("/api/buses/destroy", {"workspace": at(bus), "confirm": True})

    assert answer.status == 200
    assert answer.data == {"ok": True, "destroyed": str(bus.dir), "workspace": at(bus)}
    assert not bus.dir.exists()
    assert registry.find(bus.workspace) is None
    assert tree(bus.workspace) == kept
    assert site.get("/api/buses").data["buses"] == []
    assert (site.status(bus).status, site.status(bus).error["code"]) == (404, "unknown_bus")


# ---- the page


def test_the_page_is_served_with_the_token_in_place_of_the_placeholder(site: Site, pages: Path) -> None:
    answer = site.get("/")

    assert answer.status == 200
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    page = answer.body.decode("utf-8")
    assert f'content="{TOKEN}"' in page
    assert PLACEHOLDER not in page
    assert page == (pages / "index.html").read_text(encoding="utf-8").replace(PLACEHOLDER, TOKEN)
    assert site.get("/index.html").body == answer.body


def test_the_other_files_of_the_pages_are_served_as_they_are_and_get_no_token(site: Site, pages: Path) -> None:
    answer = site.get("/app.js")
    assert (answer.status, answer.headers["content-type"], answer.body) == (
        200,
        "text/javascript; charset=utf-8",
        (pages / "app.js").read_bytes(),
    )
    assert TOKEN.encode("utf-8") not in answer.body


@pytest.mark.parametrize("path", ["/nope.js", "/style.css", "/missing/"], ids=str)
def test_a_file_that_is_not_there_is_404(site: Site, pages: Path, path: str) -> None:
    answer = site.get(path)
    assert (answer.status, answer.body) == (404, b"")


@pytest.mark.parametrize(
    "path",
    [
        "/../pyproject.toml",
        "/..%2Fpyproject.toml",
        "/%2e%2e/pyproject.toml",
        "/..%5Cpyproject.toml",
        "/index.html/../../pyproject.toml",
    ],
)
def test_a_path_that_tries_to_leave_the_pages_is_never_served(site: Site, pages: Path, path: str) -> None:
    answer = site.get(path)
    assert answer.status == 404
    assert b"not a page" not in answer.body
    assert answer.body == b""


# ---- what every answer is


def test_every_answer_is_json_with_the_policy_and_carries_no_cross_origin_header(site: Site, bus: Bus, pages: Path) -> None:
    """The pages are for this machine alone (plan section 18.4): no answer tells another origin anything."""
    add_member(bus, "coder")
    asked = [
        ("/api/buses", site.get("/api/buses")),
        ("/api/bus/status", site.status(bus)),
        ("/api/bus/log", site.log(bus)),
        ("/", site.get("/")),
        ("/app.js", site.get("/app.js")),
        ("/nope.js", site.get("/nope.js")),
        ("/api/nothing", site.get("/api/nothing")),
        ("/api/buses under another name", site.get("/api/buses", host="elsewhere.example")),
        ("/api/buses without the token", site.post("/api/buses", {"workspace": "C:/nowhere"}, token=None)),
        ("/api/buses with a body that is no JSON", site.post("/api/buses", b"[1]")),
        ("/api/bus/command", site.command(bus, "config", "set", "busy_max", "45m")),
        ("/api/bus/command refused", site.command(bus, "send")),
    ]
    assert [answer.status for _, answer in asked] == [200, 200, 200, 200, 200, 404, 404, 403, 403, 400, 200, 400]

    for what, answer in asked:
        assert not [name for name in answer.headers if name.startswith("access-control-")], what
        assert answer.headers[POLICY], what
    for what, answer in asked:
        if what not in ("/", "/app.js", "/nope.js"):  # the page and its files are not JSON
            assert answer.data["ok"] in (True, False), what


def test_reading_the_status_and_the_log_changes_nothing_on_the_bus(site: Site, bus: Bus) -> None:
    """The read-only proof (plan section 18.3, I48): a view settles nothing and writes nothing."""
    add_member(bus, "planner")
    add_member(bus, "coder")
    bus.send("planner", "coder", "where do we stand?")
    bus.call(
        "wp", "open", "--as", "planner", "Review the parser",
        "--spec", "Deliver a review.", "--named", "coder",
    )
    # An open connection keeps the store in WAL mode, with its log beside it: as it is while members are at work.
    store = Store.open(bus.dir, clock=bus.clock)
    try:
        with store.transaction():
            store.run("INSERT INTO settings (key, value, changed_ms) VALUES ('ask_hold', '60000', ?)", (store.now,))
        before = store_files(bus.dir)
        assert before["bus.sqlite3-wal"]  # the log has something in it that is not yet in the store

        assert site.status(bus).status == 200
        assert site.log(bus).status == 200
        assert site.get(f"/api/bus/metrics?w={quote(at(bus), safe='')}").status == 200
        assert site.get("/api/buses").status == 200

        assert store_files(bus.dir) == before
    finally:
        store.close()
    before = store_files(bus.dir)

    assert site.status(bus).status == 200
    assert site.log(bus).status == 200

    assert as_before(bus.dir, before)


def test_the_control_panel_reads_a_new_state_without_updating_the_registry(site: Site, bus: Bus) -> None:
    bus.call("close")
    path = registry.registry_path()
    before = path.read_bytes()
    assert registry.find(bus.workspace)["state"] == "open"

    answer = site.get("/api/buses")

    assert answer.status == 200
    assert [entry["state"] for entry in answer.data["buses"]] == ["closed"]
    assert path.read_bytes() == before


# ---- one platform


def test_a_second_platform_cannot_share_the_port(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The port is bound exclusively (I60): the second says so and ends, and opens no browser."""
    threads_before = threading.active_count()
    opened: list[str] = []
    monkeypatch.setattr(platform.webbrowser, "open", lambda address: opened.append(address))
    holder = platform.Server((platform.HOST, 0), platform.Handler)
    port = holder.server_address[1]
    try:
        code = platform.serve(port=port, open_browser=False)
    finally:
        holder.server_close()

    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    lines = err.splitlines()
    assert len(lines) == 1
    said = json.loads(lines[0])
    assert said == {
        "ok": False,
        "error": {"code": "port_taken", "message": said["error"]["message"], "details": {"port": port}},
    }
    assert f"http://{platform.HOST}:{port}/" in said["error"]["message"]
    assert opened == []
    assert threading.active_count() == threads_before


def test_startup_banner_shows_url_and_adapts_to_color_and_encoding() -> None:
    url = "http://127.0.0.1:7364/"
    plain = platform.format_startup_banner(url, version="0.1.0", open_browser=True, color=False, unicode=True)
    assert url in plain
    assert "AgentHex v0.1.0" in plain
    assert "opened" in plain
    assert "Press Ctrl+C to stop." in plain
    assert "\x1b[" not in plain

    styled = platform.format_startup_banner(url, version="0.1.0", open_browser=False, color=True, unicode=True)
    assert url in styled
    assert "disabled (--no-open)" in styled
    assert "\x1b[" in styled

    ascii_only = platform.format_startup_banner(url, version="0.1.0", open_browser=False, color=False, unicode=False)
    assert url in ascii_only
    assert ascii_only.isascii()
    assert platform.format_shutdown_notice(color=False, unicode=False).isascii()


def test_terminal_helpers_respect_encoding_tty_and_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Stream:
        def __init__(self, encoding: str, tty: bool) -> None:
            self.encoding = encoding
            self._tty = tty

        def isatty(self) -> bool:
            return self._tty

    assert platform._supports_unicode(_Stream("utf-8", True)) is True  # type: ignore[arg-type]
    assert platform._supports_unicode(_Stream("cp1252", True)) is False  # type: ignore[arg-type]
    assert platform._supports_unicode(_Stream("ascii", True)) is False  # type: ignore[arg-type]

    monkeypatch.delenv("NO_COLOR", raising=False)
    assert platform._resolve_terminal_style(_Stream("utf-8", False)) == (False, None)  # type: ignore[arg-type]

    assert platform.format_terminal_title(7364) == "AgentHex :7364"

    monkeypatch.setenv("NO_COLOR", "1")
    assert platform._resolve_terminal_style(_Stream("utf-8", True)) == (False, None)  # type: ignore[arg-type]


def test_set_terminal_title_skips_non_tty_and_restores_on_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Buf(io.StringIO):
        def __init__(self, tty: bool) -> None:
            super().__init__()
            self._tty = tty

        def isatty(self) -> bool:
            return self._tty

    non_tty = _Buf(False)
    assert platform._set_terminal_title("AgentHex :7364", non_tty, vt=True) is None
    assert non_tty.getvalue() == ""

    tty = _Buf(True)
    monkeypatch.setattr(platform.os, "name", "posix")
    restore = platform._set_terminal_title("AgentHex :7364", tty, vt=True)
    assert restore is not None
    assert tty.getvalue() == "\x1b[22;0t\x1b]0;AgentHex :7364\x07"
    restore()
    assert tty.getvalue() == "\x1b[22;0t\x1b]0;AgentHex :7364\x07\x1b[23;0t"


def test_serve_prints_url_banner_on_start_and_notice_on_stop(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Starting the platform prints its URL and stops cleanly with a notice (I87)."""
    opened: list[str] = []
    monkeypatch.setattr(platform.webbrowser, "open", lambda address: opened.append(address))

    def _stop_immediately(self: platform.Server, poll_interval: float = 0.5) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(platform.Server, "serve_forever", _stop_immediately)

    code = platform.serve(port=0, open_browser=True)

    out, err = capsys.readouterr()
    assert code == 0
    assert err == ""
    assert len(opened) == 1
    assert opened[0].startswith(f"http://{platform.HOST}:")
    assert opened[0] in out
    assert "Press Ctrl+C to stop." in out
    assert "AgentHex stopped." in out
    assert platform.read_mark() is None
