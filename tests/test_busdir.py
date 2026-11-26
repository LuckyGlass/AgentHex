"""Making a bus, where it lives, and how a call finds it (plan sections 5.2, 5.3 and 8.1)."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import Bus, add_member, attempt, call

from agenthex import busdir, cli, identity, process, store as storemod, timer
from agenthex.clock import ManualClock
from agenthex.store import Store

BUS_DIR = ".agenthex"
EXCLUDE_ENTRY = "/.agenthex/"


def run(clock: ManualClock, *args: Any) -> tuple[int, dict[str, Any]]:
    """Run one command from wherever the test stands, with no bus given for it."""
    out = io.StringIO()
    code = cli.run(
        [str(a) for a in args], clock=clock, out=out, agenthex_running=True, start_platform=False
    )
    return code, json.loads(out.getvalue())


def tree(root: Path) -> dict[str, bytes]:
    """Every file under a directory and what is in it: what was written, and what was not."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def git(workspace: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(workspace), *args], check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return done.stdout


@pytest.fixture
def place(workspace: Path) -> Path:
    """The workspace, there and empty: a bus is made in a directory that exists."""
    workspace.mkdir()
    return workspace


@pytest.fixture
def elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A directory with no bus above it, and no variable saying where one is."""
    spot = tmp_path / "elsewhere"
    spot.mkdir()
    monkeypatch.chdir(spot)
    monkeypatch.delenv(busdir.ENV_BUS, raising=False)
    return spot


@pytest.fixture
def repository(workspace: Path) -> Path:
    """The workspace as a git repository, as a project usually is."""
    workspace.mkdir()
    git(workspace, "init", "--quiet")
    return workspace


# ---- making a bus


def test_create_makes_the_directory_and_the_store(clock: ManualClock, place: Path) -> None:
    out = call(clock, "create", "--workspace", place)
    bus_dir = place / BUS_DIR
    assert out == {
        "ok": True,
        "bus": str(bus_dir),
        "workspace": str(place),
        "key": out["key"],
        "shown_once": True,
    }
    assert [p.name for p in bus_dir.iterdir()] == [storemod.DB_FILE]
    with Store.open(bus_dir, clock=clock) as store:
        row = store.bus()
        assert (row["state"], row["workspace"], row["closed_ms"]) == ("open", str(place), None)
        assert row["created_ms"] == clock.now()
        facts = [(e["kind"], e["ref"], e["at_ms"]) for e in store.all("SELECT * FROM events")]
    assert facts == [("bus.created", "bus", clock.now())]


def test_the_workspace_may_be_given_relative_to_where_the_owner_is(
    clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "project").mkdir()
    monkeypatch.chdir(tmp_path)
    out = call(clock, "create", "--workspace", "project")
    assert out["workspace"] == str(tmp_path.resolve() / "project")
    assert (tmp_path / "project" / BUS_DIR / storemod.DB_FILE).is_file()


def test_the_key_is_shown_once_and_only_its_hash_is_stored(bus: Bus) -> None:
    key = bus.key
    assert isinstance(key, str) and len(key) >= 32
    assert bus.sql("SELECT key_hash FROM bus")[0]["key_hash"] == identity.token_hash(key)

    def key_in_no_file() -> None:
        for name, content in tree(bus.dir).items():
            assert key.encode("utf-8") not in content, name

    key_in_no_file()
    add_member(bus, "coder")
    for args in (("config",), ("log",), ("roster", "--as", "coder"), ("close",)):
        assert key not in json.dumps(bus.call(*args)), args
    key_in_no_file()


def test_a_second_bus_in_the_same_workspace_is_refused(clock: ManualClock, place: Path) -> None:
    call(clock, "create", "--workspace", place)
    before = tree(place)
    code, out = run(clock, "create", "--workspace", place)
    assert (code, out["error"]["code"]) == (1, "workspace_has_bus")
    # The first bus is as it was.
    assert tree(place) == before


@pytest.mark.parametrize("state", ["closing", "closed"])
def test_the_workspace_is_kept_by_a_bus_that_is_closing_or_closed(bus: Bus, state: str) -> None:
    """A workspace holds at most one bus, open or closed (D64): destroy the first, or keep it."""
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            store.run("UPDATE bus SET state = ? WHERE id = 1", (state,))
    code, out = run(bus.clock, "create", "--workspace", bus.workspace)
    assert (code, out["error"]["code"]) == (1, "workspace_has_bus")


@pytest.mark.parametrize("what", ["missing", "a file"])
def test_a_workspace_that_is_no_directory_is_refused(clock: ManualClock, tmp_path: Path, what: str) -> None:
    workspace = tmp_path / ("nowhere" if what == "missing" else "a-file.txt")
    if what == "a file":
        workspace.write_text("not a directory", encoding="utf-8")
    code, out = run(clock, "create", "--workspace", workspace)
    assert (code, out["error"]["code"]) == (1, "no_workspace")
    assert [p.name for p in tmp_path.iterdir()] == (["a-file.txt"] if what == "a file" else [])


def test_create_starts_no_process(
    clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No command starts a process to keep time (I27): that is the platform's."""
    started: list[Path] = []
    monkeypatch.setattr(timer, "ensure_running", lambda bus_dir: started.append(bus_dir) or True)
    monkeypatch.setattr(process, "spawn_detached", lambda *a, **k: started.append(Path("spawned")))
    (tmp_path / "one").mkdir()

    code, out = run(clock, "create", "--workspace", tmp_path / "one")

    assert (code, out["ok"]) == (0, True)
    assert started == []


# ---- finding a bus


def test_the_bus_is_found_walking_up_from_a_subdirectory(bus: Bus, monkeypatch: pytest.MonkeyPatch) -> None:
    deep = bus.workspace / "src" / "package"
    deep.mkdir(parents=True)
    monkeypatch.chdir(deep)
    monkeypatch.delenv(busdir.ENV_BUS, raising=False)
    assert call(bus.clock, "config")["ok"] is True


def test_of_nested_buses_the_nearest_is_found(bus: Bus, clock: ManualClock, monkeypatch: pytest.MonkeyPatch) -> None:
    bus.call("config", "set", "away_max", "7m")
    inner = bus.workspace / "inner"
    inner.mkdir()
    Bus(clock, inner)
    monkeypatch.delenv(busdir.ENV_BUS, raising=False)
    monkeypatch.chdir(inner)
    assert call(clock, "config")["settings"]["away_max"]["for"] == "30m"
    monkeypatch.chdir(bus.workspace)
    assert call(clock, "config")["settings"]["away_max"]["for"] == "7m"


def test_the_bus_flag_goes_before_or_after_the_command(bus: Bus, elsewhere: Path) -> None:
    for argv in (["--bus", bus.dir, "config"], ["config", "--bus", bus.dir]):
        code, out = run(bus.clock, *argv)
        assert (code, out["ok"]) == (0, True), argv
    # A directory with no store in it is no bus.
    code, out = run(bus.clock, "--bus", elsewhere, "config")
    assert (code, out["error"]["code"]) == (1, "bus_not_found")


def test_the_bus_flag_may_be_relative_to_where_the_call_is_made(
    bus: Bus, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(bus.workspace)
    code, out = run(bus.clock, "--bus", BUS_DIR, "config")
    assert (code, out["ok"]) == (0, True)


def test_the_variable_names_the_bus_and_the_flag_comes_first(
    bus: Bus, elsewhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(busdir.ENV_BUS, str(bus.dir))
    assert call(bus.clock, "config")["ok"] is True

    monkeypatch.setenv(busdir.ENV_BUS, str(elsewhere / "no-bus"))
    code, out = run(bus.clock, "--bus", bus.dir, "config")
    assert (code, out["ok"]) == (0, True)
    code, out = run(bus.clock, "config")
    assert (code, out["error"]["code"]) == (1, "bus_not_found")
    assert busdir.ENV_BUS in out["error"]["message"]


def test_an_empty_variable_is_as_good_as_none(bus: Bus, elsewhere: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(busdir.ENV_BUS, "")
    code, out = run(bus.clock, "config")
    assert (code, out["error"]["code"]) == (1, "bus_not_found")


def test_with_no_bus_the_error_says_where_it_looked(clock: ManualClock, elsewhere: Path) -> None:
    code, out = run(clock, "roster", "--as", "coder")
    assert (code, out["error"]["code"]) == (1, "bus_not_found")
    assert str(elsewhere.resolve()) in out["error"]["message"]
    assert out["error"]["details"]["bus_dir"] == BUS_DIR
    assert "create" in out["error"]["details"]["hint"]


# ---- what is written into a workspace


def test_inside_a_repository_the_bus_directory_is_left_out_of_git(
    clock: ManualClock, repository: Path
) -> None:
    exclude = repository / ".git" / "info" / "exclude"
    exclude.write_text("# rules of my own\nbuild/\n", encoding="utf-8")
    call(clock, "create", "--workspace", repository)
    lines = exclude.read_text(encoding="utf-8").splitlines()
    assert lines[:2] == ["# rules of my own", "build/"]
    assert lines[lines.index(EXCLUDE_ENTRY) :] == [EXCLUDE_ENTRY]
    assert git(repository, "status", "--porcelain") == ""

    # Said once, however often it is asked.
    assert busdir.exclude_from_git(repository, BUS_DIR) is True
    assert exclude.read_text(encoding="utf-8").count(EXCLUDE_ENTRY) == 1


def test_an_exclude_file_without_a_break_at_its_end_keeps_its_last_rule(
    clock: ManualClock, repository: Path
) -> None:
    exclude = repository / ".git" / "info" / "exclude"
    exclude.write_text("build/", encoding="utf-8")
    call(clock, "create", "--workspace", repository)
    assert exclude.read_text(encoding="utf-8") == "build/\n/.agenthex/\n"
    assert git(repository, "status", "--porcelain") == ""


def test_outside_a_repository_nothing_else_is_written(clock: ManualClock, place: Path) -> None:
    call(clock, "create", "--workspace", place)
    assert [p.name for p in place.iterdir()] == [BUS_DIR]
    assert [p.name for p in (place / BUS_DIR).iterdir()] == [storemod.DB_FILE]


def test_agenthex_writes_nothing_else_into_the_workspace(bus: Bus) -> None:
    add_member(bus, "coder")
    bus.call("roster", "--as", "coder")
    bus.call("away", "--as", "coder", "5m", "--note", "busy")
    bus.call("config", "set", "away_max", "12m")
    bus.call("key", "rotate")
    bus.call("log")
    attempt(bus, "away", "--as", "coder", "abc")
    bus.call("close")

    written = tree(bus.workspace)
    assert f"{BUS_DIR}/{storemod.DB_FILE}" in written
    assert f"{BUS_DIR}/credentials/coder.token" in written
    assert all(name.startswith(f"{BUS_DIR}/") for name in written), sorted(written)
