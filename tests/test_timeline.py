"""Multi-scale timeline minimal-event API tests (D74, I85)."""

from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from agenthex import platform
from agenthex.clock import ManualClock
from tests.conftest import Bus, add_member


def _store_files(bus_dir: Path) -> dict[str, bytes]:
    return {
        name: (bus_dir / name).read_bytes() if (bus_dir / name).exists() else b""
        for name in ("bus.sqlite3", "bus.sqlite3-wal")
    }


def _start_server(clock: ManualClock) -> tuple[platform.Server, threading.Thread, int]:
    server = platform.Server(("127.0.0.1", 0), platform.Handler)
    plat = platform.Platform(clock=clock, token="timeline-test-token")
    server.platform = plat
    platform.Handler.platform = plat
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return server, thread, server.server_address[1]


def _get_json(port: int, path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        assert resp.status == 200
        return json.loads(resp.read().decode("utf-8"))


def test_timeline_returns_all_minimal_events_without_bodies(bus: Bus, clock: ManualClock) -> None:
    """Timeline returns the full stream of minimal events without bodies, even past 200 messages."""
    add_member(bus, "alice")
    add_member(bus, "bob")

    first_id: int | None = None
    for i in range(205):
        clock.advance(5_000)
        res = bus.call(
            "send",
            "--as",
            "alice",
            "--to",
            "bob",
            "--kind",
            "report",
            "--body",
            f"long body payload #{i} " + ("x" * 200),
        )
        if first_id is None:
            first_id = int(res["msg_id"])

    # Bob acknowledges the first message and replies to it; leaves the rest pending.
    assert first_id is not None
    bus.call("ack", "--as", "bob", "--msg-id", str(first_id))
    reply = bus.call(
        "send",
        "--as",
        "bob",
        "--to",
        "alice",
        "--kind",
        "report",
        "--reply-to",
        str(first_id),
        "--body",
        "got it",
    )
    reply_id = int(reply["msg_id"])

    server, thread, port = _start_server(clock)
    try:
        tl = _get_json(port, "/api/bus/timeline", {"w": str(bus.workspace)})
        assert tl["ok"] is True
        events = tl["events"]
        # Includes system notices + 205 alice messages + 1 bob reply.
        assert len(events) >= 206

        allowed_keys = {"msg_id", "created_at", "sender", "kind", "reply_to", "recipients", "pending"}
        for ev in events:
            assert set(ev.keys()) == allowed_keys
            assert "body" not in ev
            assert "acks" not in ev

        by_id = {ev["msg_id"]: ev for ev in events}
        assert first_id in by_id
        assert by_id[first_id]["sender"] == "alice"
        assert by_id[first_id]["recipients"] == ["bob"]
        assert by_id[first_id]["pending"] == []

        assert reply_id in by_id
        assert by_id[reply_id]["sender"] == "bob"
        assert by_id[reply_id]["reply_to"] == first_id
        assert by_id[reply_id]["pending"] == ["alice"]

        # Log with limit=200 omits the earliest message, while timeline keeps it and msg_id fetches it.
        log_window = _get_json(port, "/api/bus/log", {"w": str(bus.workspace), "after": 0, "limit": 200})
        log_ids = {m["msg_id"] for m in log_window["messages"]}
        assert first_id not in log_ids

        single = _get_json(port, "/api/bus/log", {"w": str(bus.workspace), "msg_id": first_id})
        assert len(single["messages"]) == 1
        assert single["messages"][0]["msg_id"] == first_id
        assert "long body payload #0" in single["messages"][0]["body"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_timeline_endpoint_is_readonly_and_never_settles(bus: Bus, clock: ManualClock) -> None:
    """Viewing /api/bus/timeline leaves the store untouched and triggers no settling (D53, I66)."""
    add_member(bus, "coder", poll_interval_ms=60_000)
    before = _store_files(bus.dir)
    # Advance past the probe deadline; a view must not settle it.
    clock.advance(120_000)

    server, thread, port = _start_server(clock)
    try:
        tl = _get_json(port, "/api/bus/timeline", {"w": str(bus.workspace)})
        assert tl["ok"] is True
        assert isinstance(tl["events"], list)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert _store_files(bus.dir) == before
