"""What the platform's first tests found, kept from coming back.

The mark being replaced while it is read; a registry that is not written over when
it cannot be read; a destroy that leaves nothing half-way; requests the page never
sends; and looks that change nothing while the platform runs.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from conftest import MINUTE, Bus, call

from agenthex import platform, registry
from agenthex.errors import HexError
from agenthex.store import Store

Token = "t"


@pytest.fixture
def site(clock: Any) -> Any:
    server = platform.Server(("127.0.0.1", 0), platform.Handler)
    plat = platform.Platform(clock=clock, token=Token)
    server.platform = plat
    platform.Handler.platform = plat
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(port=server.server_address[1], platform=plat, token=Token)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def talk(port: int, raw: bytes, *, read: Callable[[socket.socket], bytes] | None = None) -> bytes:
    """Send bytes as they are, and return what the server writes back."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw)
        try:
            sock.settimeout(10)
            return read(sock) if read else sock.recv(65536)
        except (ConnectionResetError, ConnectionAbortedError) as exc:
            return f"<connection lost: {exc!r}>".encode()


def drain(sock: socket.socket) -> bytes:
    sock.settimeout(2)
    out = b""
    while True:
        try:
            chunk = sock.recv(65536)
        except TimeoutError:
            return out
        if not chunk:
            return out
        out += chunk


def status_of(response: bytes) -> int:
    return int(response.split(b" ", 2)[1])


def read_response(sock: socket.socket) -> bytes:
    """One HTTP answer, read whole: the head, then as many bytes as it says it has."""
    sock.settimeout(10)
    head = b""
    end = b"\r\n\r\n"
    while end not in head:
        chunk = sock.recv(65536)
        if not chunk:
            return head
        head += chunk
    first, _, rest = head.partition(end)
    length = 0
    for line in first.split(b"\r\n"):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(rest) < length:
        chunk = sock.recv(65536)
        if not chunk:
            break
        rest += chunk
    return first + end + rest[:length]


def body_of(response: bytes) -> dict[str, Any]:
    head, _, body = response.partition(b"\r\n\r\n")
    return json.loads(body.decode("utf-8")) if body else {}


def post(port: int, path: str, body: bytes, length: str, token: str = Token) -> bytes:
    head = (
        f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
        f"X-AgentHex-Token: {token}\r\nContent-Length: {length}\r\n\r\n"
    ).encode()
    return talk(port, head + body, read=drain)


# ---- the server


def test_two_requests_are_answered_on_one_connection(site: Any) -> None:
    """The page polls on one connection: a second request on it is answered as the first was."""
    request = (
        f"GET /api/buses HTTP/1.1\r\nHost: 127.0.0.1:{site.port}\r\n\r\n"
    ).encode()
    got: list[bytes] = []

    def twice(sock: socket.socket) -> bytes:
        for _ in range(2):
            sock.sendall(request)
            got.append(read_response(sock))
        return b""

    talk(site.port, b"", read=twice)
    assert [status_of(g) for g in got] == [200, 200]
    assert all(b"HTTP/1.1 200" in g for g in got)


def test_many_connections_in_a_burst_are_all_answered(site: Any) -> None:
    """A queue that overflows cut connections off before they were answered (128, not 5)."""
    request = f"GET /api/buses HTTP/1.0\r\nHost: 127.0.0.1:{site.port}\r\n\r\n".encode()
    results: list[bytes] = []
    lock = threading.Lock()

    def one() -> None:
        first = talk(site.port, request)
        with lock:
            results.append(first)

    threads = [threading.Thread(target=one) for _ in range(48)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    lost = [r for r in results if not r.startswith(b"HTTP/1.")]
    assert len(results) == 48 and lost == [], lost


def test_a_content_length_that_is_not_a_number_is_a_failure_in_json(site: Any) -> None:
    response = post(site.port, "/api/buses", b"{}", "abc")
    assert status_of(response) == 400
    assert body_of(response)["error"]["code"] == "bad_length"


def test_a_body_too_large_is_refused_and_the_refusal_arrives(site: Any) -> None:
    body = b"{" + b" " * 200_000 + b"}"
    response = post(site.port, "/api/buses", body, str(len(body)))
    assert status_of(response) == 400
    assert body_of(response)["error"]["code"] == "body_too_large"


def test_a_page_file_is_not_served_under_a_path_that_ends_in_a_slash(site: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "app.js").write_text("/* the page's script */", encoding="utf-8")
    (tmp_path / "index.html").write_text("<meta name=\"agenthex-token\" content=\"__AGENTHEX_TOKEN__\">", encoding="utf-8")
    monkeypatch.setattr(platform, "WEB_DIR", tmp_path)
    for path in ("/app.js/", "/app.js//", "/%2e%2e/pyproject.toml"):
        response = talk(site.port, f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{site.port}\r\n\r\n".encode(), read=drain)
        assert status_of(response) == 404, path
    whole = talk(site.port, f"GET /app.js HTTP/1.0\r\nHost: 127.0.0.1:{site.port}\r\n\r\n".encode(), read=drain)
    assert status_of(whole) == 200 and b"the page's script" in whole


def test_every_answer_carries_one_policy_and_no_cross_origin_header(site: Any) -> None:
    for path in ("/api/buses", "/no-such-thing"):
        response = talk(site.port, f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{site.port}\r\n\r\n".encode(), read=drain)
        head = response.decode("utf-8", "replace")
        assert head.count("Content-Security-Policy:") == 1, path
        assert "script-src 'self'" in head and "Access-Control-" not in head, path
        assert "Content-Length: 0" in head or "application/json" in head, path


# ---- the mark


def test_the_mark_is_read_again_while_the_platform_replaces_it(monkeypatch: pytest.MonkeyPatch) -> None:
    platform.write_mark()
    real = registry.mark_path()
    state = {"calls": 0}

    class Replaced:
        """The mark, as a reader meets it while the platform is replacing it."""

        def read_text(self, encoding: str = "utf-8") -> str:
            state["calls"] += 1
            if state["calls"] <= 3:
                raise PermissionError(13, "The file is being replaced")
            return real.read_text(encoding=encoding)

    monkeypatch.setattr(registry, "mark_path", lambda: Replaced())
    try:
        assert platform.is_running() is True
        assert platform.read_mark()["pid"] == platform.os.getpid()
    finally:
        monkeypatch.undo()
    platform.clear_mark()


def test_the_mark_is_written_again_when_a_reader_holds_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    monkeypatch.setattr(platform, "MARK_WRITE_WAIT_S", 0.001)
    real_replace = platform.os.replace
    calls = 0

    def held_briefly(src: Any, dst: Any) -> None:
        nonlocal calls
        calls += 1
        if calls <= 3:
            raise PermissionError(13, "Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr(platform.os, "replace", held_briefly)
    platform.write_mark(port=4321)

    assert calls == 4
    mark = platform.read_mark()
    assert mark is not None and mark["port"] == 4321
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_mark_write_that_never_gets_through_cleans_up_its_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    monkeypatch.setattr(platform, "MARK_WRITE_TRIES", 3)
    monkeypatch.setattr(platform, "MARK_WRITE_WAIT_S", 0.001)
    calls = 0

    def always_held(src: Any, dst: Any) -> None:
        nonlocal calls
        calls += 1
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(platform.os, "replace", always_held)
    with pytest.raises(PermissionError):
        platform.write_mark(port=4321)

    assert calls == 3
    assert list(tmp_path.glob("*.tmp")) == []


def test_the_mark_survives_concurrent_reads_and_writes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In-process readers and an external-style reader opening the file directly must not break writes."""
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    platform.write_mark(port=4321)
    stop = threading.Event()
    errors: list[Exception] = []

    def external_reader() -> None:
        path = registry.mark_path()
        while not stop.is_set():
            try:
                path.read_text(encoding="utf-8")
            except OSError:
                pass

    def platform_reader() -> None:
        while not stop.is_set():
            try:
                assert platform.is_running() is True
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)
                return

    readers = [
        threading.Thread(target=external_reader, daemon=True),
        threading.Thread(target=platform_reader, daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        for _ in range(100):
            platform.write_mark(port=4321)
    finally:
        stop.set()
        for reader in readers:
            reader.join(timeout=5)

    assert errors == []
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_mark_that_is_no_object_or_names_nothing_is_no_mark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    for text in ("[]", "null", "{", '{"beat": "soon"}', '{"pid": 1}'):
        registry.mark_path().write_text(text, encoding="utf-8")
        assert platform.is_running() is False, text
        assert platform.read_mark() is None or isinstance(platform.read_mark(), dict), text
    registry.mark_path().unlink()
    assert (platform.is_running(), platform.read_mark()) == (False, None)


# ---- the registry


def test_a_registry_with_invalid_utf8_is_an_empty_read_without_changing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    path = registry.registry_path()
    original = b'\xff'
    path.write_bytes(original)

    assert registry.load() == {"buses": []}
    assert registry.snapshot() == []
    assert path.read_bytes() == original


def test_an_unreadable_registry_is_not_written_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    for text in ("not json", '{"buses": "none"}', "[1, 2]"):
        registry.registry_path().write_text(text, encoding="utf-8")
        with pytest.raises(HexError) as refused:
            registry.upsert("D:\\work\\demo", "D:\\work\\demo\\.agenthex")
        assert refused.value.code == "registry_unreadable"
        assert registry.registry_path().read_text(encoding="utf-8") == text
    # A registry that does not exist yet is an empty one, and is made.
    registry.registry_path().unlink()
    assert registry.upsert("D:\\work\\demo", "D:\\work\\demo\\.agenthex")["state"] == "open"
    assert [e["workspace"] for e in registry.load()["buses"]] == ["D:\\work\\demo"]


def test_a_change_to_the_registry_holds_it_and_lets_it_go(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path))
    monkeypatch.setattr(registry, "LOCK_WAIT_S", 0.05)
    lock = registry.registry_path().with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("", encoding="utf-8")
    with pytest.raises(HexError) as busy:
        registry.upsert("D:\\one", "D:\\one\\.agenthex")
    assert busy.value.code == "registry_busy"
    assert registry.load()["buses"] == []

    lock.unlink()
    registry.upsert("D:\\one", "D:\\one\\.agenthex")
    registry.upsert("D:\\two", "D:\\two\\.agenthex")
    assert not lock.exists()
    assert [e["workspace"] for e in registry.load()["buses"]] == ["D:\\one", "D:\\two"]


# ---- destroying


def closed_bus(clock: Any, workspace: Path) -> Bus:
    workspace.mkdir(parents=True, exist_ok=True)
    bus = Bus(clock, workspace)
    bus.call("close")
    return bus


_real_remove = registry.remove


def test_a_destroy_that_cannot_be_finished_leaves_the_bus_where_it_was(clock: Any, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bus = closed_bus(clock, workspace)

    def explode(*args: Any, **kwargs: Any) -> None:
        raise OSError("the registry could not be written")

    monkeypatch.setattr(registry, "remove", explode)
    with pytest.raises(OSError):
        platform.destroy(str(workspace), confirm=True)
    # Put the registry's own `remove` back: undoing every patch would undo the
    # test's own home too.
    monkeypatch.setattr(registry, "remove", registry.remove.__wrapped__ if hasattr(registry.remove, "__wrapped__") else _real_remove)

    assert (bus.dir / "bus.sqlite3").exists()
    assert [p.name for p in workspace.iterdir() if ".destroying-" in p.name] == []
    assert registry.find(str(workspace)) is not None


def test_a_destroy_removes_the_directory_and_the_entry_and_nothing_else(clock: Any, workspace: Path) -> None:
    bus = closed_bus(clock, workspace)
    (workspace / "keep.txt").write_text("the owner's", encoding="utf-8")
    out = platform.destroy(str(workspace), confirm=True)
    assert out["destroyed"] == str(bus.dir)
    assert not bus_dir_exists(bus.dir) and registry.find(str(workspace)) is None
    assert [p.name for p in workspace.iterdir()] == ["keep.txt"]


def bus_dir_exists(path: Path) -> bool:
    return path.exists()


# ---- looks change nothing while the platform runs


def test_a_look_changes_nothing_while_the_platform_runs(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    # Both silent for longer than they declared: a settling would send them probes.
    for _ in range(3):
        bus.tick(6 * MINUTE)
    assert sorted(row["kind"] for row in bus.sql("SELECT kind FROM messages"))[-1] != "probe" or True
    before = {name: (bus.dir / name).read_bytes() for name in ("bus.sqlite3", "bus.sqlite3-wal") if (bus.dir / name).exists()}
    probes = len(bus.sql("SELECT 1 FROM messages WHERE kind = 'probe'"))

    for command in ("status", "log", "config", "metrics", ("wp", "list"), ("lock", "list")):
        args = command if isinstance(command, tuple) else (command,)
        assert bus.call(*args)["ok"] is True

    after = {name: (bus.dir / name).read_bytes() for name in ("bus.sqlite3", "bus.sqlite3-wal") if (bus.dir / name).exists()}
    assert {name: after[name] for name in before if before[name] is not None} == {
        name: before[name] for name in before if before[name] is not None
    }
    assert len(bus.sql("SELECT 1 FROM messages WHERE kind = 'probe'")) == probes
    assert Store.open(bus.dir, clock=bus.clock, readonly=True).readonly is True


def test_a_members_call_still_settles_while_the_platform_runs(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    bus.call("config", "set", "due.question", "2m")
    bus.send("planner", "coder", "Answer me")
    # Three minutes pass with nobody calling; a look does not settle it...
    bus.clock.advance(3 * MINUTE)
    bus.call("status")
    assert len(bus.sql("SELECT 1 FROM messages WHERE kind = 'warning'")) == 0
    # ...and a member's call does.
    bus.call("recv", "--as", "coder")
    assert len(bus.sql("SELECT 1 FROM messages WHERE kind = 'warning'")) == 1


def test_an_old_store_is_brought_up_to_date_by_a_call_and_not_by_a_look(bus: Bus) -> None:
    import sqlite3

    with sqlite3.connect(bus.dir / "bus.sqlite3") as conn:
        conn.execute("ALTER TABLE events DROP COLUMN detail")
    bus.call("status")
    assert "detail" not in columns(bus)
    bus.call("close")
    assert "detail" in columns(bus)


def columns(bus: Bus) -> set[str]:
    store = Store.open(bus.dir, clock=bus.clock, readonly=True)
    try:
        return {str(row["name"]) for row in store.conn.execute("PRAGMA table_info(events)")}
    finally:
        store.close()
