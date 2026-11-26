"""Where a bus lives, and how a call finds it (plan sections 5.2 and 5.3)."""

from __future__ import annotations

import os
from pathlib import Path

from agenthex import clock as clockmod
from agenthex import events, identity, store as storemod
from agenthex.errors import HexError

BUS_DIR = ".agenthex"
ENV_BUS = "AGENTHEX_BUS"


def resolve(start: Path | None, override: str | None) -> Path:
    """The directory of the bus a call is about.

    `--bus` comes first, then the `AGENTHEX_BUS` variable, then the first bus found
    walking up from where the call was made.
    """
    if override:
        path = Path(override)
        if not (path / storemod.DB_FILE).exists():
            raise HexError("bus_not_found", f"There is no bus at {path}", {"bus": str(path)})
        return path
    from_env = os.environ.get(ENV_BUS)
    if from_env:
        path = Path(from_env)
        if not (path / storemod.DB_FILE).exists():
            raise HexError("bus_not_found", f"{ENV_BUS} points at no bus: {path}")
        return path
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / BUS_DIR / storemod.DB_FILE).exists():
            return candidate / BUS_DIR
    raise HexError(
        "bus_not_found",
        f"No bus found walking up from {here}",
        {"bus_dir": BUS_DIR, "hint": "make one with `agenthex create --workspace DIR`"},
    )


def has_bus(workspace: Path) -> bool:
    return (workspace / BUS_DIR / storemod.DB_FILE).exists()


def create(workspace: Path, clock: clockmod.Clock | None = None) -> tuple[Path, str]:
    """Make a bus in a workspace: its directory and store, and the System.

    Returns the directory of the bus and the bus key, which is shown once (D04).
    The timer is not started here: who may start one depends on the platform (plan
    section 6.4).
    """
    workspace = Path(workspace).resolve()
    if not workspace.is_dir():
        raise HexError("no_workspace", f"{workspace} is not a directory")
    if has_bus(workspace):
        raise HexError(
            "workspace_has_bus",
            f"This workspace already has a bus; destroy it first (D64)",
            {"bus": str(workspace / BUS_DIR)},
        )
    bus_dir = workspace / BUS_DIR
    now = (clock or clockmod.SystemClock()).now()
    # A directory left over from a bus that was destroyed is not a bus.
    bus_dir.mkdir(parents=True, exist_ok=True)
    key = identity.new_token()
    try:
        store = storemod.Store.open(bus_dir, clock=clock, create=True)
        try:
            with store.transaction():
                store.run(
                    "INSERT INTO bus (id, state, key_hash, workspace, created_ms) VALUES (1, ?, ?, ?, ?)",
                    (storemod.OPEN, identity.token_hash(key), str(workspace), now),
                )
                events.record(store, now, events.BUS_CREATED, "bus")
        finally:
            store.close()
    except BaseException:
        # Nothing half made is left behind.
        import shutil

        shutil.rmtree(bus_dir, ignore_errors=True)
        raise
    exclude_from_git(workspace, BUS_DIR)
    # The control panel knows the bus from the registry (D60).
    from agenthex import registry

    registry.upsert(str(workspace), bus_dir)
    return bus_dir, key


def exclude_from_git(workspace: Path, relative: str) -> bool:
    """Keep the bus directory out of git's way, where the workspace is a repository.

    A credential lives in the bus directory, and must never be committed. This
    writes the one file of the repository that AgentHex ever writes (I11).
    """
    import subprocess

    git = workspace / ".git"
    try:
        found = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "--git-path", "info/exclude"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if found.returncode != 0:
        return False
    exclude = Path(found.stdout.strip() or "")
    if not exclude.is_absolute():
        exclude = workspace / exclude
    try:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
        entry = f"/{relative}/"
        if entry not in [line.strip() for line in lines]:
            with exclude.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("" if not lines or lines[-1] == "" else "\n")
                handle.write(f"{entry}\n")
    except OSError:
        return False
    return True
