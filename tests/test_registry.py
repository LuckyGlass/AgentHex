"""The registry: where AgentHex keeps the places of the buses (plan section 5.3, D60).

It holds places and states, and nothing else. Everything a bus contains stays in the
bus's own directory, so that deleting that directory deletes the bus.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest
from conftest import Bus, add_member, call

from agenthex import busdir, identity, registry, store as storemod
from agenthex.clock import ManualClock
from agenthex.errors import HexError

# What the registry records of a bus: where the workspace is, where the bus is, how it
# stands, and when it was put there.
PLACE = {"workspace", "bus_dir", "state", "added_at"}


def written(text: str) -> None:
    """Put this where the registry is kept, whatever it is."""
    registry.registry_path().parent.mkdir(parents=True, exist_ok=True)
    registry.registry_path().write_text(text, encoding="utf-8")


# ---- reading it


def test_before_anything_is_recorded_the_registry_is_empty_and_stays_unwritten() -> None:
    assert registry.load() == {"buses": []}
    assert registry.find("C:/nowhere") is None
    assert not registry.home().exists()


@pytest.mark.parametrize(
    "text",
    ["", "{not json", "[]", '"one bus"', '{"buses": {}}', '{"workspaces": []}'],
    ids=["empty", "not json", "a list", "a string", "buses that are no list", "another name for them"],
)
def test_a_registry_that_is_not_json_or_has_no_list_of_buses_is_an_empty_one(text: str) -> None:
    """Never an exception: the panel comes up, and the next bus made starts the registry again."""
    written(text)
    assert registry.load() == {"buses": []}


def test_an_entry_that_names_no_workspace_is_no_bus() -> None:
    kept = {"workspace": "C:/one", "bus_dir": "C:/one/.agenthex"}
    written(json.dumps({"buses": [{"bus_dir": "C:/nowhere"}, "a string", 7, None, kept]}))
    assert registry.load() == {"buses": [kept]}


def test_the_registry_and_the_mark_are_kept_in_agenthex_s_own_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(registry.ENV_HOME, raising=False)
    assert registry.home() == Path.home() / ".agenthex"
    assert registry.registry_path() == registry.home() / registry.REGISTRY_FILE
    assert registry.mark_path() == registry.home() / registry.MARK_FILE

    monkeypatch.setenv(registry.ENV_HOME, str(tmp_path / "elsewhere"))
    assert registry.home() == tmp_path / "elsewhere"


# ---- what is recorded


def test_upsert_puts_a_bus_in_the_registry_with_the_moment_it_was_put_there(tmp_path: Path) -> None:
    entry = registry.upsert(tmp_path / "one", tmp_path / "one" / ".agenthex")

    assert entry == {
        "workspace": str(tmp_path / "one"),
        "bus_dir": str(tmp_path / "one" / ".agenthex"),
        "state": "open",
        "added_at": entry["added_at"],
    }
    assert abs(datetime.fromisoformat(entry["added_at"]).timestamp() - time.time()) < 60
    assert registry.load() == {"buses": [entry]}
    assert registry.find(tmp_path / "one") == entry  # written down, and read again


def test_upsert_of_a_bus_that_is_already_there_moves_what_is_recorded_of_it(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    first = registry.upsert(one, one / "bus")
    registry.upsert(two, two / "bus")

    moved = registry.upsert(one, one / "moved")

    assert moved == {**first, "bus_dir": str(one / "moved")}  # put there when it was, where it is now
    assert [e["workspace"] for e in registry.load()["buses"]] == [str(one), str(two)]


def test_upsert_keeps_the_state_that_was_recorded_unless_one_is_given(tmp_path: Path) -> None:
    registry.upsert(tmp_path, tmp_path / "bus", state="closed")
    assert registry.upsert(tmp_path, tmp_path / "moved")["state"] == "closed"
    assert registry.upsert(tmp_path, tmp_path / "moved", state="open")["state"] == "open"
    assert registry.find(tmp_path)["state"] == "open"


def test_a_workspace_is_recognised_whatever_the_case_of_its_path(tmp_path: Path) -> None:
    """Paths are compared as the operating system compares them: on Windows `One` and `one` are one directory."""
    workspace = tmp_path / "Project"
    first = registry.upsert(workspace, workspace / "bus")
    spelled = str(workspace).swapcase()

    again = registry.upsert(spelled, workspace / "moved")

    if os.path.normcase(spelled) == os.path.normcase(str(workspace)):
        assert again == {**first, "bus_dir": str(workspace / "moved")}
        assert len(registry.load()["buses"]) == 1
    else:
        # A system on which the case of a name matters: the other spelling is another directory.
        assert [e["workspace"] for e in registry.load()["buses"]] == [str(workspace), spelled]


# ---- taking one out


def test_remove_takes_a_bus_out_of_the_registry(tmp_path: Path) -> None:
    registry.upsert(tmp_path, tmp_path / "bus")
    assert registry.remove(tmp_path) is True
    assert registry.load() == {"buses": []}


def test_remove_of_a_bus_that_is_not_there_says_so_and_writes_nothing(tmp_path: Path) -> None:
    registry.upsert(tmp_path / "one", tmp_path / "one" / "bus")
    before = registry.registry_path().read_bytes()
    assert registry.remove(tmp_path / "two") is False
    assert registry.registry_path().read_bytes() == before


# ---- what the registry finds out about a bus


def test_read_state_answers_the_state_of_the_bus_in_that_directory(bus: Bus) -> None:
    assert registry.read_state(bus.dir) == "open"
    bus.call("close")
    assert registry.read_state(bus.dir) == "closed"


def no_bus(tmp_path: Path, what: str) -> Path:
    """A place that holds no bus: no directory, an empty one, or a file that is no store."""
    place = tmp_path / "place"
    if what != "no directory":
        place.mkdir()
    if what == "a file that is no store":
        (place / storemod.DB_FILE).write_bytes(b"this is not a database")
    return place


@pytest.mark.parametrize("what", ["no directory", "an empty directory", "a file that is no store"])
def test_read_state_of_a_place_that_holds_no_bus_is_nothing(tmp_path: Path, what: str) -> None:
    assert registry.read_state(no_bus(tmp_path, what)) is None


def test_refresh_brings_the_recorded_state_up_to_date_after_the_bus_changes_its_state(
    bus: Bus, clock: ManualClock, tmp_path: Path
) -> None:
    (tmp_path / "other").mkdir()
    other = Bus(clock, tmp_path / "other")
    bus.call("close")  # with nobody on it, a bus that is closing is closed at once
    assert registry.find(bus.workspace)["state"] == "open"  # what was recorded when it was made

    kept = registry.refresh()

    assert [(e["workspace"], e["state"]) for e in kept] == [
        (str(bus.workspace.resolve()), "closed"),
        (str(other.workspace.resolve()), "open"),
    ]
    assert registry.find(bus.workspace)["state"] == "closed"  # and written down


def test_refresh_leaves_the_registry_alone_when_nothing_changed(bus: Bus) -> None:
    registry.refresh()
    before = registry.registry_path().read_bytes()
    assert registry.refresh() == registry.load()["buses"]
    assert registry.registry_path().read_bytes() == before


def test_refresh_keeps_a_registration_made_during_the_initial_scan(
    bus: Bus, clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    bus.call("close")
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    read_state = registry.read_state

    def register_during_scan(bus_dir: Path) -> str | None:
        monkeypatch.setattr(registry, "read_state", read_state)
        Bus(clock, other_workspace)
        return read_state(bus_dir)

    monkeypatch.setattr(registry, "read_state", register_during_scan)

    current = registry.refresh()

    assert [(entry["workspace"], entry["state"]) for entry in current] == [
        (str(bus.workspace.resolve()), "closed"),
        (str(other_workspace.resolve()), "open"),
    ]
    assert registry.load()["buses"] == current


def test_refresh_forgets_a_bus_whose_directory_was_deleted(
    bus: Bus, clock: ManualClock, tmp_path: Path
) -> None:
    add_member(bus, "coder")
    (tmp_path / "other").mkdir()
    other = Bus(clock, tmp_path / "other")
    shutil.rmtree(bus.dir)

    assert [e["workspace"] for e in registry.refresh()] == [str(other.workspace.resolve())]
    assert registry.find(bus.workspace) is None


def test_a_bus_that_is_there_and_cannot_be_read_at_this_moment_is_not_forgotten(
    bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forgetting is for a place that holds nothing. A moment at which a bus cannot be read says nothing about that."""
    monkeypatch.setattr(registry, "read_state", lambda bus_dir: None)

    kept = registry.refresh()

    assert [e["workspace"] for e in kept] == [str(bus.workspace.resolve())]
    assert registry.find(bus.workspace) == kept[0]

    shutil.rmtree(bus.dir)
    assert registry.refresh() == []
    assert registry.find(bus.workspace) is None


def test_members_on_counts_who_is_on_the_bus(bus: Bus) -> None:
    add_member(bus, "coder")
    add_member(bus, "planner")
    add_member(bus, "ghost", state="unreachable")
    add_member(bus, "quitter", state="left")
    assert registry.members_on(bus.dir) == {"members": 3, "present": 2, "unreachable": 1}

    bus.call("leave", "--as", "coder", "--handoff", "done")

    assert registry.members_on(bus.dir) == {"members": 2, "present": 1, "unreachable": 1}


@pytest.mark.parametrize("what", ["no directory", "an empty directory", "a file that is no store"])
def test_members_on_of_a_place_that_holds_no_bus_answers_zeros(tmp_path: Path, what: str) -> None:
    assert registry.members_on(no_bus(tmp_path, what)) == {"members": 0, "present": 0, "unreachable": 0}


# ---- a bus that was made is in it


def test_a_bus_made_by_the_command_line_is_in_the_registry(clock: ManualClock, workspace: Path) -> None:
    workspace.mkdir()
    out = call(clock, "create", "--workspace", workspace)

    entry = registry.load()["buses"][0]
    assert entry == {
        "workspace": str(workspace.resolve()),
        "bus_dir": out["bus"],
        "state": "open",
        "added_at": entry["added_at"],
    }


def test_a_second_bus_in_the_same_workspace_is_refused_and_the_registry_still_holds_the_first(
    clock: ManualClock, workspace: Path
) -> None:
    workspace.mkdir()
    call(clock, "create", "--workspace", workspace)
    with pytest.raises(HexError) as refused:
        busdir.create(workspace, clock=clock)
    assert refused.value.code == "workspace_has_bus"
    assert [e["bus_dir"] for e in registry.load()["buses"]] == [str(workspace.resolve() / busdir.BUS_DIR)]


def test_nothing_is_recorded_but_places_and_states(bus: Bus) -> None:
    """Where each bus is and whether it is open or closed (D60): no message, no credential, no key."""
    add_member(bus, "coder")
    add_member(bus, "planner")
    bus.send("planner", "coder", "a body that stays in the bus")

    text = registry.registry_path().read_text(encoding="utf-8")

    assert bus.key not in text
    assert identity.read_credential(bus.dir, "coder") not in text
    assert identity.read_credential(bus.dir, "planner") not in text
    assert "a body that stays in the bus" not in text
    assert all(set(e) == PLACE for e in registry.load()["buses"])
    assert {e["state"] for e in registry.load()["buses"]} <= {"open", "closing", "closed"}


def test_a_bus_under_a_path_with_a_hash_in_it_is_read_like_any_other(clock: ManualClock, tmp_path: Path) -> None:
    """The command line works there, since it opens the store for writing. The registry reads only."""
    workspace = tmp_path / "c# project"
    workspace.mkdir()
    bus = Bus(clock, workspace)
    add_member(bus, "coder")

    assert registry.read_state(bus.dir) == "open"
    assert registry.members_on(bus.dir) == {"members": 1, "present": 1, "unreachable": 0}
