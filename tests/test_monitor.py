"""Tests for the terminal monitor (`agenthex.monitor`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agenthex import cli, monitor
from agenthex.rules import owner as owner_rules
from agenthex.rules import status as status_rules
from agenthex.store import Store
from tests.conftest import MINUTE, Bus


def _strip_ansi(text: str) -> str:
    return monitor.ANSI_SEQUENCE.sub("", text)


def _snapshot(bus: Bus) -> dict[str, Any]:
    """Read `status` and `log` through a read-only store, as the monitor does."""
    return monitor.collect(bus.dir, clock=bus.clock)


def _rich_bus(two: Bus) -> Bus:
    """Populate a bus with two members, both kinds of mail, an ask, packages, a lock and a warning."""
    # Make a file in the workspace so a lock path can resolve cleanly.
    src = two.workspace / "src"
    src.mkdir(exist_ok=True)
    (src / "engine.py").write_text("x = 1\n", encoding="utf-8")

    # Ordinary report, an answered ask, and an open ask (with --due so we can trigger a warning).
    two.send("planner", "coder", "Initial plan ready.", kind="report")
    answered_ask = two.send("planner", "coder", "Ready to start?", kind="question")
    two.send("coder", "planner", "Yes, starting now.", kind="report", reply_to=answered_ask["msg_id"])
    ask = two.send("planner", "coder", "Which parser should we use?", kind="question", due="2m")

    # Package 1: opened and taken with a locked path.
    pkg1 = two.call(
        "wp", "open", "--as", "planner", "Core engine",
        "--spec", "Build the core engine.",
        "--named", "coder",
        "--path", "src/engine.py",
    )
    two.call("wp", "take", "--as", "coder", pkg1["package"]["wp_id"], "--in", "30m")

    # Package 2: opened and offered to coder (stays offered).
    two.call(
        "wp", "open", "--as", "planner", "Docs update",
        "--spec", "Update the docs.",
        "--named", "coder",
    )

    # Advance past the ask's due deadline so the System issues a warning.
    two.tick(3 * MINUTE)
    assert ask["msg_id"] > 0
    return two


def test_frame_rich_bus_invariants_and_contents(two: Bus) -> None:
    bus = _rich_bus(two)
    data = _snapshot(bus)
    width, height = 120, 60

    lines = monitor.frame(data, width=width, height=height, color=False)
    assert len(lines) <= height
    for line in lines:
        assert monitor.visible_width(line) <= width
        assert "\x1b[" not in line

    joined = "\n".join(lines)
    assert "planner" in joined
    assert "coder" in joined
    assert "Core engine" in joined
    assert "Docs update" in joined
    assert "src/engine.py" in joined
    assert "warning" in joined
    assert "question" in joined
    assert "report" in joined
    assert "System" in joined


def test_frame_widths_and_heights_with_and_without_color(two: Bus) -> None:
    bus = _rich_bus(two)
    # Add extra messages and packages so short heights exercise the drop ranks.
    for i in range(6):
        bus.send("planner", "coder", f"Status note {i}", kind="report")
    data = _snapshot(bus)

    widths = (40, 60, 80, 100, 140, 200)
    heights = (10, 15, 22, 35, 50, 70)

    for width in widths:
        for height in heights:
            plain = monitor.frame(data, width=width, height=height, color=False)
            colored = monitor.frame(data, width=width, height=height, color=True)
            assert len(plain) <= height
            assert len(colored) <= height
            for line in plain:
                assert monitor.visible_width(line) <= width
                assert "\x1b[" not in line
            for line in colored:
                assert monitor.visible_width(line) <= width
            # Colour codes are added only to finished cells: stripping ANSI matches plain exactly.
            assert [_strip_ansi(line) for line in colored] == plain

    # Fixed order of dropping: shrinking height monotonically drops lines in the exact same order
    # on repeated calls, and a shorter frame never invents lines absent from a taller one (except
    # the hidden-count notice on the final line).
    w = 100
    full = monitor.frame(data, width=w, height=70, color=False)
    short_a = monitor.frame(data, width=w, height=12, color=False)
    short_b = monitor.frame(data, width=w, height=12, color=False)
    assert short_a == short_b
    assert len(short_a) == 12
    assert "lines hidden" in short_a[-1]
    for line in short_a[:-1]:
        assert line in full


def test_frame_chinese_body_alignment(two: Bus) -> None:
    two.send("planner", "coder", "请检查核心模块接口，确保中文宽度按两列对齐。", kind="question")
    two.send("coder", "planner", "已完成全部接口检查与单元测试。", kind="report")
    data = _snapshot(two)

    for width in (60, 100, 140):
        plain = monitor.frame(data, width=width, height=50, color=False)
        colored = monitor.frame(data, width=width, height=50, color=True)
        for line in plain:
            assert monitor.visible_width(line) <= width
        for line in colored:
            assert monitor.visible_width(line) <= width
        assert [_strip_ansi(line) for line in colored] == plain

    # Verify table column alignment in MESSAGES on a wide frame with Chinese bodies.
    lines = monitor.frame(data, width=140, height=50, color=False)
    msg_start = next(i for i, line in enumerate(lines) if line.startswith("MESSAGES"))
    msg_section = lines[msg_start:]
    msg_lines = [line for line in msg_section if "请检查核心模块" in line or "已完成全部接口" in line]
    assert len(msg_lines) == 2
    # Both message rows have their body starting at the exact same terminal cell column.
    col_a = monitor.text_width(msg_lines[0].split("已完成全部接口")[0])
    col_b = monitor.text_width(msg_lines[1].split("请检查核心模块")[0])
    assert col_a == col_b


def test_frame_empty_bus_sections_are_single_lines(bus: Bus) -> None:
    data = _snapshot(bus)
    lines = monitor.frame(data, width=100, height=50, color=False)
    joined = "\n".join(lines)

    # Every empty section reports nothing to show on a single line, without a table separator.
    assert "----" not in joined
    for heading in ("ATTENTION", "ROSTER", "WAITING", "PACKAGES", "MESSAGES", "LOCKS", "DEADLINES"):
        matching = [line for line in lines if line.startswith(heading)]
        assert len(matching) == 1, f"expected one compact line for {heading}, got {matching}"


def test_frame_highlights_unreachable_busy_and_quiet_over_interval(two: Bus) -> None:
    # Mark planner busy, and let coder go quiet past its 5m poll interval (without ticking yet).
    two.call("busy", "--as", "planner", "20m", "--note", "building")
    two.clock.advance(6 * MINUTE)
    data = _snapshot(two)
    lines = monitor.frame(data, width=120, height=50, color=False)
    joined = "\n".join(lines)
    assert "busy" in joined
    assert "quiet" in joined

    # Now tick so coder is probed and then marked unreachable.
    two.tick(0)
    two.tick(10 * MINUTE)
    data2 = _snapshot(two)
    lines2 = monitor.frame(data2, width=120, height=50, color=False)
    joined2 = "\n".join(lines2)
    assert "! unreachable" in joined2


def test_main_once_json_locks_show_and_bad_args(two: Bus, capsys: pytest.CaptureFixture[str]) -> None:
    bus = _rich_bus(two)

    # --once
    rc = monitor.main(["--once", "--width", "100", "--height", "40", "--color", "never"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    out_lines = captured.out.splitlines()
    assert 1 <= len(out_lines) <= 40
    assert all(monitor.visible_width(line) <= 100 for line in out_lines)
    assert "Core engine" in captured.out

    # --json
    rc = monitor.main(["--json"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["bus"]["state"] == "open"
    assert len(payload["members"]) == 2
    assert len(payload["packages"]) == 2
    assert len(payload["locks"]) == 1
    assert payload["warnings"] >= 1
    assert isinstance(payload["messages"], list)

    # --locks
    rc = monitor.main(["--locks"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 0
    assert "src/engine.py" in captured.out

    # --show with valid and invalid ids
    first_id = payload["messages"][0]["msg_id"]
    rc = monitor.main(["--show", str(first_id)], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 0
    assert f"#{first_id}" in captured.out

    rc = monitor.main(["--show", "999999"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 1
    assert "#999999" in captured.err

    # --role and --package narrowing
    rc = monitor.main(["--json", "--package", "1"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 0
    pkg_msgs = json.loads(captured.out)["messages"]
    assert pkg_msgs
    assert all(m.get("about") == "package:1" or m.get("tag") in ("1", "package:1", "wp:1") for m in pkg_msgs)

    # Unknown argument -> exit code 2, names the unknown argument
    rc = monitor.main(["--not-a-real-flag"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 2
    assert "--not-a-real-flag" in captured.err

    # Invalid width -> exit code 2
    rc = monitor.main(["--once", "--width", "10"], bus_dir=bus.dir)
    captured = capsys.readouterr()
    assert rc == 2
    assert "--width" in captured.err

    # CLI handoff: `agenthex --bus DIR monitor --once`
    rc = cli.run(["--bus", str(bus.dir), "monitor", "--once", "--width", "90", "--height", "30", "--color", "never"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "AgentHex monitor" in captured.out


def test_readonly_proof_leaves_database_byte_for_byte_unchanged(
    two: Bus, capsys: pytest.CaptureFixture[str]
) -> None:
    """Plan D53 & I48: a view never writes and never settles, even when deadlines are due."""
    bus = _rich_bus(two)
    # Advance the clock far past every pending deadline without settling:
    # the monitor must not settle anything or modify the database bytes.
    bus.clock.advance(60 * MINUTE)

    db_path = bus.dir / "bus.sqlite3"
    wal_path = bus.dir / "bus.sqlite3-wal"

    before_db = db_path.read_bytes()
    before_wal = wal_path.read_bytes() if wal_path.exists() else None

    for argv in (
        ["--once", "--width", "100", "--height", "40", "--color", "never"],
        ["--json"],
        ["--locks"],
        ["--frames", "1", "--width", "100", "--height", "40", "--color", "never"],
    ):
        rc = monitor.main(argv, bus_dir=bus.dir)
        capsys.readouterr()
        assert rc == 0

    assert db_path.read_bytes() == before_db
    if before_wal is not None:
        assert wal_path.exists()
        assert wal_path.read_bytes() == before_wal
    else:
        # WAL file may be created empty by SQLite on read, or not exist at all; never non-empty.
        assert not wal_path.exists() or wal_path.read_bytes() == b""
