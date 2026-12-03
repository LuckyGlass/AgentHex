"""Multi-scale timeline minimal-event API tests (D74, I85)."""

from __future__ import annotations

import json
import sqlite3
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from agenthex import platform
from agenthex.clock import ManualClock
from agenthex.rules import owner
from agenthex.store import Store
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


def test_timeline_stays_consistent_when_a_member_joins_during_the_read(bus: Bus) -> None:
    """A concurrent admission and message must not leave the timeline with unknown roles."""
    add_member(bus, "alice")
    joined = False

    with Store.open(bus.dir, readonly=True) as store:
        def admit_during_read(action, table, column, database, trigger):
            nonlocal joined
            if action == sqlite3.SQLITE_READ and table == "recipients" and not joined:
                joined = True
                add_member(bus, "bob")
                bus.send("bob", "alice", "A concurrent message", kind="report")
            return sqlite3.SQLITE_OK

        store.conn.set_authorizer(admit_during_read)
        try:
            result = owner.timeline(store, store.now)
        finally:
            store.conn.set_authorizer(None)

    assert joined
    for event in result["events"]:
        assert event["sender"] in {"alice", "bob", "System"}
        assert set(event["recipients"]) <= {"alice", "bob"}
    # The next snapshot must include the fully admitted member's message.
    with Store.open(bus.dir, readonly=True) as store:
        assert any(event["sender"] == "bob" for event in owner.timeline(store, store.now)["events"])


def test_timeline_busy_spans_active_ended_and_expired(bus: Bus, clock: ManualClock) -> None:
    """Timeline exposes active, early-ended, expired, and ejected busy spans with notes (D78, I89)."""
    add_member(bus, "coder", poll_interval_ms=60_000)
    add_member(bus, "reviewer", poll_interval_ms=60_000)

    # 1. Active busy span with note.
    clock.advance(10_000)
    res1 = bus.call("busy", "--as", "coder", "15m", "--note", "implementing parser")
    assert res1["note"] == "implementing parser"

    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    assert len(tl["busy"]) == 1
    span = tl["busy"][0]
    assert span["role"] == "coder"
    assert span["note"] == "implementing parser"
    assert span["ended_at"] is None
    assert span["end_cause"] is None
    assert span["capped"] is False

    # 2. Early end via a pure `recv` call records `member.busy_ended` with exact time.
    clock.advance(5 * 60_000)
    bus.call("recv", "--as", "coder")
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    assert len(tl["busy"]) == 1
    span = tl["busy"][0]
    assert span["ended_at"] is not None
    assert span["ended_at"] != span["until_at"]
    assert span["end_cause"] == "call"
    assert span["note"] == "implementing parser"

    # 3. Natural expiration after `until`.
    clock.advance(60_000)
    bus.call("busy", "--as", "coder", "10m", "--note", "running full suite")
    clock.advance(12 * 60_000)
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    assert len(tl["busy"]) == 2
    expired = tl["busy"][1]
    assert expired["ended_at"] == expired["until_at"]
    assert expired["end_cause"] == "expired"
    assert expired["note"] == "running full suite"

    # 4. Ejected while busy closes with cause `ejected`.
    bus.call("busy", "--as", "reviewer", "20m", "--note", "deep review")
    clock.advance(3 * 60_000)
    bus.call("admin", "eject", "reviewer", "--reason", "stuck", "--confirm", "reviewer")
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    rev_spans = [s for s in tl["busy"] if s["role"] == "reviewer"]
    assert len(rev_spans) == 1
    assert rev_spans[0]["ended_at"] is not None
    assert rev_spans[0]["end_cause"] == "ejected"
    assert rev_spans[0]["note"] == "deep review"

    # 5. Leaving while busy via CLI records cause `left` (not `call`).
    bus.call("busy", "--as", "coder", "20m", "--note", "wrapping up")
    clock.advance(2 * 60_000)
    bus.call("leave", "--as", "coder", "--handoff", "done for today")
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    coder_spans = [s for s in tl["busy"] if s["role"] == "coder"]
    assert len(coder_spans) == 3
    assert coder_spans[2]["ended_at"] is not None
    assert coder_spans[2]["ended_at"] != coder_spans[2]["until_at"]
    assert coder_spans[2]["end_cause"] == "left"
    assert coder_spans[2]["note"] == "wrapping up"


def test_timeline_busy_legacy_fallback_without_ended_event(bus: Bus, clock: ManualClock) -> None:
    """Older buses with `member.away` and no `member.busy_ended` still infer busy spans cleanly (I89)."""
    add_member(bus, "coder", poll_interval_ms=60_000)
    add_member(bus, "reviewer", poll_interval_ms=60_000)
    add_member(bus, "planner", poll_interval_ms=60_000)

    with Store.open(bus.dir, clock=clock) as store:
        with store.transaction():
            coder_id = int(store.one("SELECT id FROM members WHERE role = 'coder'")["id"])
            t0 = store.now
            # Legacy finished away event followed by a later message event from coder.
            store.run(
                "INSERT INTO events (at_ms, kind, ref, actor_member_id, detail) VALUES (?, ?, ?, ?, ?)",
                (t0, "member.away", f"member:{coder_id}", coder_id, json.dumps({"until_ms": t0 + 600_000, "capped": False})),
            )
            store.run(
                "INSERT INTO events (at_ms, kind, ref, actor_member_id, detail) VALUES (?, ?, ?, ?, ?)",
                (t0 + 180_000, "message.sent", "msg:999", coder_id, None),
            )
            # Legacy active away event without `note` in detail, inheriting `members.away_note`.
            rev_id = int(store.one("SELECT id FROM members WHERE role = 'reviewer'")["id"])
            until2 = t0 + 900_000
            store.run(
                "UPDATE members SET away_until_ms = ?, away_note = ? WHERE id = ?",
                (until2, "legacy active note", rev_id),
            )
            store.run(
                "INSERT INTO events (at_ms, kind, ref, actor_member_id, detail) VALUES (?, ?, ?, ?, ?)",
                (t0 + 60_000, "member.away", f"member:{rev_id}", rev_id, json.dumps({"until_ms": until2, "capped": True})),
            )
            # Legacy away ended early via `recv` (clears away_until_ms, updates last_seen_ms,
            # writes no event): must keep early end even after `now` passes `until_ms`.
            planner_id = int(store.one("SELECT id FROM members WHERE role = 'planner'")["id"])
            until3 = t0 + 600_000
            early_return = t0 + 180_000
            store.run(
                "UPDATE members SET away_until_ms = NULL, away_note = NULL, last_seen_ms = ? WHERE id = ?",
                (early_return, planner_id),
            )
            store.run(
                "INSERT INTO events (at_ms, kind, ref, actor_member_id, detail) VALUES (?, ?, ?, ?, ?)",
                (t0, "member.away", f"member:{planner_id}", planner_id, json.dumps({"until_ms": until3, "capped": False})),
            )

    clock.advance(240_000)
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)

    by_role = {s["role"]: s for s in tl["busy"]}
    assert by_role["coder"]["end_cause"] == "call"
    assert by_role["coder"]["ended_at"] is not None
    assert by_role["reviewer"]["ended_at"] is None
    assert by_role["reviewer"]["end_cause"] is None
    assert by_role["reviewer"]["note"] == "legacy active note"
    assert by_role["reviewer"]["capped"] is True
    assert by_role["planner"]["end_cause"] == "call"
    early_ended_before = by_role["planner"]["ended_at"]
    assert early_ended_before is not None and early_ended_before != by_role["planner"]["until_at"]

    # After `now` passes `until3`, planner's legacy early end must not flip to `expired`.
    clock.advance(600_000)
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl_later = owner.timeline(store, store.now)
    planner_later = next(s for s in tl_later["busy"] if s["role"] == "planner")
    assert planner_later["end_cause"] == "call"
    assert planner_later["ended_at"] == early_ended_before


def test_timeline_busy_expired_before_unreachable_stays_expired(bus: Bus, clock: ManualClock) -> None:
    """When a member never returns after `busy` and becomes unreachable, the span remains expired."""
    from agenthex import settling

    add_member(bus, "coder", poll_interval_ms=60_000)
    add_member(bus, "reviewer", poll_interval_ms=60_000)

    bus.call("busy", "--as", "coder", "10m", "--note", "long build")
    # Advance past busy (10m) + quiet interval (1m) -> probe sent, then + probe deadline (1m) -> unreachable.
    clock.advance(11 * 60_000 + 1_000)
    with Store.open(bus.dir, clock=clock) as store:
        with store.transaction():
            settling.settle(store, store.now)
    clock.advance(60_000 + 1_000)
    with Store.open(bus.dir, clock=clock) as store:
        with store.transaction():
            settling.settle(store, store.now)
        coder = store.one("SELECT state, away_until_ms FROM members WHERE role = 'coder'")
        assert coder["state"] == "unreachable"
        assert coder["away_until_ms"] is None

    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    coder_spans = [s for s in tl["busy"] if s["role"] == "coder"]
    assert len(coder_spans) == 1
    assert coder_spans[0]["ended_at"] == coder_spans[0]["until_at"]
    assert coder_spans[0]["end_cause"] == "expired"
    assert coder_spans[0]["note"] == "long build"


def test_timeline_readonly_handles_legacy_events_table_without_detail_column(
    bus: Bus, clock: ManualClock
) -> None:
    """Older unmigrated buses lacking `events.detail` must still load timeline events read-only."""
    add_member(bus, "alice", poll_interval_ms=60_000)
    add_member(bus, "bob", poll_interval_ms=60_000)
    bus.call("send", "--as", "alice", "--to", "bob", "--kind", "report", "--body", "legacy hello")

    with Store.open(bus.dir, clock=clock) as store:
        with store.transaction():
            store.run("ALTER TABLE events DROP COLUMN detail")

    before = _store_files(bus.dir)
    with Store.open(bus.dir, readonly=True, clock=clock) as store:
        tl = owner.timeline(store, store.now)
    assert any(ev["sender"] == "alice" for ev in tl["events"])
    assert tl["busy"] == []
    assert _store_files(bus.dir) == before
