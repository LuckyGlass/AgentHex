"""Exact paths, exclusive claims and owner releases through the command line."""

from __future__ import annotations

import pytest

from conftest import Bus


def make(bus: Bus, *flags: str) -> dict:
    return bus.call("wp", "open", "--as", "planner", "Edit files", "--spec", "Hand over the changes.", *flags)["package"]


def test_relative_absolute_and_case_aliases_are_one_lock(two: Bus) -> None:
    absolute = two.workspace / "src" / "a.py"
    held = make(two, "--path", "src/A.py", "--path", str(absolute), "--take")
    wp_id = held["wp_id"]
    assert held["paths"] == [{"path": "src/A.py", "locked": True}]
    duplicate = two.call("lock", "add", "--as", "planner", wp_id, absolute, "SRC/a.py")
    assert duplicate["claimed"] == []
    assert duplicate["already_held"] == ["src/A.py"]


def test_lock_list_is_readable_and_can_filter_by_package(two: Bus) -> None:
    wp_id = make(two, "--path", "src/A.py", "--take")["wp_id"]
    other = make(two, "--path", "src/b.py", "--take")["wp_id"]
    assert [item["wp_id"] for item in two.call("lock", "list")["locks"]] == [wp_id, other]
    locks = two.call("lock", "list", "--wp", wp_id)["locks"]
    assert len(locks) == 1
    assert locks[0]["wp_id"] == wp_id
    assert locks[0]["assignee"] == "planner"
    assert locks[0]["path"] == "src/A.py"
    assert locks[0]["title"] == "Edit files"
    assert locks[0]["claimed_at"].endswith("Z")


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("src/../a.py", "path_outside_workspace"),
        (".", "path_outside_workspace"),
        ("src/*.py", "wildcard_path"),
        ("src/[ab].py", "wildcard_path"),
        (" ", "invalid_path"),
    ],
)
def test_invalid_path_is_refused(two: Bus, path: str, code: str) -> None:
    wp_id = make(two, "--take")["wp_id"]
    result = two.call("lock", "add", "--as", "planner", wp_id, path, ok=False)
    assert result["error"]["code"] == code
    assert two.sql("SELECT * FROM package_paths") == []


def test_take_conflicts_list_every_holder_and_leave_the_package_alone(two: Bus) -> None:
    waiting = make(two, "--named", "coder", "--path", "a.py", "--path", "b.py", "--path", "c.py")
    first = make(two, "--path", "a.py", "--take")
    second = make(two, "--named", "coder", "--path", "b.py")
    two.call("wp", "take", "--as", "coder", second["wp_id"])
    wp_id = waiting["wp_id"]
    error = two.call("wp", "take", "--as", "coder", wp_id, ok=False)["error"]
    assert error["code"] == "lock_conflict"
    assert error["details"]["conflicts"] == [
        {"path": "a.py", "wp_id": first["wp_id"], "assignee": "planner"},
        {"path": "b.py", "wp_id": second["wp_id"], "assignee": "coder"},
    ]
    assert two.call("wp", "show", wp_id)["package"] == waiting
    assert two.sql("SELECT 1 FROM package_paths WHERE path_key = 'c.py' AND locked_ms IS NOT NULL") == []
    error = two.call("wp", "open", "--as", "planner", "Overlap", "--spec", "Conflict.", "--path", "a.py", ok=False)
    assert error["error"]["code"] == "lock_conflict"


def test_only_assignee_changes_locks_and_batches_are_atomic(two: Bus) -> None:
    occupied = make(two, "--path", "b.py", "--take")["wp_id"]
    wp_id = make(two, "--path", "a.py", "--take")["wp_id"]
    for operation in ("add", "release"):
        error = two.call("lock", operation, "--as", "coder", wp_id, "a.py", ok=False)
        assert error["error"]["code"] == "not_assignee"
    conflict = two.call("lock", "add", "--as", "planner", wp_id, "c.py", "b.py", ok=False)["error"]
    assert conflict["code"] == "lock_conflict"
    assert conflict["details"]["conflicts"][0]["wp_id"] == occupied
    assert two.sql("SELECT * FROM package_paths WHERE path_key = 'c.py'") == []
    made = two.call("lock", "add", "--as", "planner", wp_id, "a.py", "c.py")
    assert made["claimed"] == ["c.py"] and made["already_held"] == ["a.py"]
    failure = two.call("lock", "release", "--as", "planner", wp_id, "a.py", "missing.py", ok=False)["error"]
    assert failure["code"] == "lock_not_held"
    before = two.call("wp", "show", wp_id)["package"]
    assert all(path["locked"] for path in before["paths"])
    assert two.call("lock", "release", "--as", "planner", wp_id, "A.py")["released"] == ["a.py"]
    after = two.call("wp", "show", wp_id)["package"]
    assert after["paths"] == [{"path": "a.py", "locked": False}, {"path": "c.py", "locked": True}]
    assert [entry["event"] for entry in after["history"]].count("lock.claimed") == 2
    assert {"event": "lock.released", "at": after["history"][-1]["at"], "who": "planner"} == after["history"][-1]


def test_owner_release_requires_confirmation_and_keeps_package_paths(two: Bus) -> None:
    first = make(two, "--path", "a.py", "--take")["wp_id"]
    second = make(two, "--path", "b.py", "--take")["wp_id"]
    two.call("admin", "release", "a.py", "--reason", "stuck", ok=False)
    two.call("admin", "release", "a.py", "--reason", "stuck", "--confirm", "A.py", ok=False)
    assert len(two.sql("SELECT * FROM package_paths WHERE locked_ms IS NOT NULL")) == 2
    result = two.call("admin", "release", "a.py", "b.py", "none.py", "--reason", "stuck", "--confirm", "a.py")
    assert result["released"] == [{"path": "a.py", "wp_id": first}, {"path": "b.py", "wp_id": second}]
    assert result["not_locked"] == ["none.py"]
    assert two.sql("SELECT 1 FROM package_paths WHERE locked_ms IS NOT NULL") == []
    for wp_id, path in ((first, "a.py"), (second, "b.py")):
        package = two.call("wp", "show", wp_id)["package"]
        assert package["state"] == "taken"
        assert package["paths"] == [{"path": path, "locked": False}]
        assert package["history"][-1]["event"] == "lock.released"
