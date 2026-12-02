"""The registry: where AgentHex keeps the places of the buses (plan section 5.3).

It is AgentHex's own, in a directory of its own under the user's home directory, and
it holds places and nothing else. Everything a bus contains stays in the bus's own
directory, so that deleting that directory deletes the bus.
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from agenthex import clock as clockmod
from agenthex import store as storemod
from agenthex.errors import HexError

# A test points this at a directory of its own, so that it never touches the owner's.
ENV_HOME = "AGENTHEX_HOME"
REGISTRY_FILE = "registry.json"
# The platform's mark: its process id and the moment of its last beat.
MARK_FILE = "platform.json"
# How long a writer waits for the one before it to let the registry go.
LOCK_WAIT_S = 3.0
# How often, and with what pause, the registry is read or replaced again while contended on Windows.
IO_TRIES = 12
IO_WAIT_S = 0.01


def home() -> Path:
    """AgentHex's own directory."""
    told = os.environ.get(ENV_HOME)
    return Path(told) if told else Path.home() / ".agenthex"


def registry_path() -> Path:
    return home() / REGISTRY_FILE


def mark_path() -> Path:
    return home() / MARK_FILE


def load() -> dict[str, Any]:
    """What the registry holds. A registry that cannot be read is an empty one."""
    text: str | None = None
    for attempt in range(IO_TRIES):
        try:
            text = registry_path().read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return {"buses": []}
        except PermissionError:
            if attempt + 1 < IO_TRIES:
                time.sleep(IO_WAIT_S)
        except (OSError, UnicodeError):
            return {"buses": []}
    if text is None:
        return {"buses": []}
    try:
        data = json.loads(text)
    except ValueError:
        return {"buses": []}
    if not isinstance(data, dict) or not isinstance(data.get("buses"), list):
        return {"buses": []}
    return {"buses": [e for e in data["buses"] if isinstance(e, dict) and "workspace" in e]}


def save(registry: dict[str, Any]) -> None:
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    replaced = False
    last: PermissionError | None = None
    try:
        tmp.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
        for attempt in range(IO_TRIES):
            try:
                os.replace(tmp, path)
                replaced = True
                return
            except PermissionError as exc:
                last = exc
                if attempt + 1 < IO_TRIES:
                    time.sleep(IO_WAIT_S)
    finally:
        if not replaced:
            try:
                tmp.unlink()
            except OSError:
                pass
    assert last is not None
    raise last


def _load_to_write() -> dict[str, Any]:
    """What the registry holds, for a change that will be written back.

    A registry that does not exist is an empty one. One that exists and cannot be
    read is refused: to write over it would be to forget every bus in it for good,
    over a moment's failure to read.
    """
    path = registry_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"buses": []}
    except OSError as exc:
        raise HexError("registry_unreadable", f"The registry cannot be read: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise HexError("registry_unreadable", f"The registry is not JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("buses"), list):
        raise HexError("registry_unreadable", "The registry does not hold a list of buses.")
    return {"buses": [e for e in data["buses"] if isinstance(e, dict) and "workspace" in e]}


@contextmanager
def _locked() -> Iterator[None]:
    """Hold the registry while it is read and written back, so that two writers do
    not each save a registry missing the other's change."""
    lock = registry_path().with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise HexError(
                    "registry_busy",
                    f"Another process is writing the registry, or stopped while it held {lock}.",
                    {"lock": str(lock)},
                )
            time.sleep(0.02)
            continue
        except OSError as exc:
            raise HexError("registry_unwritable", f"The registry cannot be written: {exc}") from exc
        os.close(handle)
        break
    try:
        yield
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def _same(a: str, b: str) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def find(workspace: str | Path) -> dict[str, Any] | None:
    for entry in load()["buses"]:
        if _same(entry["workspace"], str(workspace)):
            return entry
    return None


def upsert(workspace: str | Path, bus_dir: str | Path, state: str | None = None) -> dict[str, Any]:
    """Put a bus in the registry, or move what is recorded of it."""
    now = clockmod.SystemClock().now()
    with _locked():
        registry = _load_to_write()
        for entry in registry["buses"]:
            if _same(entry["workspace"], str(workspace)):
                entry["bus_dir"] = str(bus_dir)
                if state is not None:
                    entry["state"] = state
                save(registry)
                return entry
        entry = {
            "workspace": str(workspace),
            "bus_dir": str(bus_dir),
            "state": state or storemod.OPEN,
            "added_at": clockmod.iso(now),
        }
        registry["buses"].append(entry)
        save(registry)
        return entry


def remove(workspace: str | Path) -> bool:
    with _locked():
        registry = _load_to_write()
        kept = [e for e in registry["buses"] if not _same(e["workspace"], str(workspace))]
        if len(kept) == len(registry["buses"]):
            return False
        registry["buses"] = kept
        save(registry)
        return True


def read_state(bus_dir: str | Path) -> str | None:
    """The state of the bus in that directory, read and nothing more. None when there is none."""
    try:
        store = storemod.Store.open(bus_dir, readonly=True)
    except (HexError, OSError):
        return None
    try:
        return store.bus_state()
    except Exception:
        return None
    finally:
        store.close()


def _current_buses(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Read the current states and omit places that no longer hold a bus.

    Keep the recorded state of a store that is still there but cannot be read.
    """
    kept: list[dict[str, Any]] = []
    for entry in entries:
        bus_dir = Path(entry.get("bus_dir", ""))
        state = read_state(bus_dir)
        if state is not None:
            kept.append({**entry, "state": state})
        elif (bus_dir / storemod.DB_FILE).exists():
            kept.append(entry)
    return kept


def snapshot() -> list[dict[str, Any]]:
    """What the control panel sees, without writing or taking the registry lock."""
    return _current_buses(load()["buses"])


def refresh() -> list[dict[str, Any]]:
    """Reconcile the registry from the clock, locking only when something changed."""
    recorded = load()["buses"]
    current = _current_buses(recorded)
    if current == recorded:
        return current
    with _locked():
        registry = _load_to_write()
        current = _current_buses(registry["buses"])
        if current != registry["buses"]:
            registry["buses"] = current
            save(registry)
    return current


def members_on(bus_dir: str | Path) -> dict[str, int]:
    """How many members are on the bus, for the control panel's table."""
    empty = {"members": 0, "present": 0, "unreachable": 0}
    try:
        store = storemod.Store.open(bus_dir, readonly=True)
    except (HexError, OSError):
        return empty
    try:
        live = store.live_members()
        return {
            "members": len(live),
            "present": sum(1 for m in live if m["state"] == storemod.PRESENT),
            "unreachable": sum(1 for m in live if m["state"] == storemod.UNREACHABLE),
        }
    except Exception:
        return empty
    finally:
        store.close()
