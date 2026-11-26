"""An override by the owner keeps its reason (D16), and what came out of bringing S2 in."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from conftest import Bus, call

from agenthex.store import Store


def overrides(bus: Bus) -> list[dict[str, Any]]:
    rows = bus.sql("SELECT ref, detail FROM events WHERE kind = 'owner.override' ORDER BY id")
    for row in rows:
        row["detail"] = json.loads(row["detail"]) if row["detail"] else None
    return rows


def package_with_a_lock(bus: Bus, path: str = "src/a.py") -> int:
    bus.join("planner")
    bus.join("coder")
    made = bus.call(
        "wp", "open", "--as", "planner", "A title", "--spec", "what has to be handed over",
        "--named", "coder", "--path", path,
    )
    wp_id = made["package"]["wp_id"]
    bus.call("wp", "take", "--as", "coder", wp_id)
    return wp_id


def test_a_release_by_the_owner_needs_its_reason_and_keeps_it(bus: Bus) -> None:
    wp_id = package_with_a_lock(bus)
    bus.call("admin", "release", "src/a.py", "--confirm", "src/a.py", ok=False)
    assert bus.call("admin", "release", "src/a.py", "--reason", "   ", "--confirm", "src/a.py", ok=False)

    out = bus.call(
        "admin", "release", "src/a.py", "--reason", "the package is stuck", "--confirm", "src/a.py"
    )
    assert [r["path"] for r in out["released"]] == ["src/a.py"]
    assert out["released"][0]["wp_id"] == wp_id
    assert bus.call("lock", "list")["locks"] == []
    # The package is still about the path; it has lost the lock.
    assert bus.call("wp", "show", wp_id)["package"]["paths"] == [{"path": "src/a.py", "locked": False}]

    kept = overrides(bus)
    assert len(kept) == 1
    assert kept[0]["detail"]["command"] == "admin release"
    assert kept[0]["detail"]["reason"] == "the package is stuck"
    assert [r["path"] for r in kept[0]["detail"]["released"]] == ["src/a.py"]


def test_an_ejection_keeps_its_reason_with_the_fact(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    bus.call("admin", "eject", "coder", "--reason", "never votes", "--confirm", "coder")
    kept = overrides(bus)
    assert [(row["ref"], row["detail"]["reason"]) for row in kept] == [("member:2", "never votes")]


def test_a_named_role_is_found_in_any_spelling_of_its_case(bus: Bus) -> None:
    bus.join("planner")
    bus.join("coder")
    made = bus.call(
        "wp", "open", "--as", "planner", "A title", "--spec", "the work", "--named", "Coder,PLANNER",
    )
    assert sorted(made["package"]["named"]) == ["coder", "planner"]


def test_a_store_made_before_the_detail_was_kept_is_brought_up_to_date(bus: Bus) -> None:
    path = bus.dir / "bus.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE events DROP COLUMN detail")

    # A view opens read-only and asks nothing of an old store.
    old = Store.open(bus.dir, clock=bus.clock, readonly=True)
    try:
        assert "detail" not in {row["name"] for row in old.conn.execute("PRAGMA table_info(events)")}
    finally:
        old.close()

    # A call opens the store to write, and brings it up to date first.
    store = Store.open(bus.dir, clock=bus.clock)
    try:
        assert "detail" in {row["name"] for row in store.conn.execute("PRAGMA table_info(events)")}
    finally:
        store.close()


def test_a_command_whose_rule_is_not_written_answers_in_the_contract_s_form(
    bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agenthex.rules import packages

    monkeypatch.setattr(packages, "show", lambda *a, **k: (_ for _ in ()).throw(NotImplementedError()))
    out = call(bus.clock, "--bus", bus.dir, "wp", "show", "1", ok=False)
    assert out["error"]["code"] == "not_built"
