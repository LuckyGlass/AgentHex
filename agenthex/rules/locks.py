"""Locks: cooperative records that a path is taken, and by which package (plan section 12).

A lock stops nobody; members respect it because the skill tells them to. Every lock
belongs to a package. A path is an exact one, taken relative to the workspace root,
and a path is in the hands of one package at most, which the store sees to
(`package_paths_one_holder`). Nobody takes a lock from a package: only the owner may
force a release.

"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from agenthex import clock, events
from agenthex.errors import BadArgument, HexError
from agenthex.store import Store

GLOB_CHARS = frozenset("*?[]")


def canonicalize(raw_path: str, workspace: str) -> tuple[str, str]:
    """The key a path is known by, and the path as it is shown.

    `workspace` is the root of the workspace, an absolute path. A relative
    `raw_path` is taken from it. The path may not contain `*`, `?` or `[`, may not
    escape the root with `..` or through a link that leaves it, and may not be the
    root itself: each is refused with `wildcard_path` or `path_outside_workspace`.
    The key is case-folded, so that two spellings of one path cannot both be locked
    on Windows. The shown path is relative to the root, with `/`.

    This is what the predecessor's `bus.py` did in `_canonicalize_lock_path`; that
    code is the starting point, and it is to be read, not imported.
    """
    if not raw_path.strip() or "\0" in raw_path:
        raise BadArgument("A lock needs an exact path.", code="invalid_path")
    if any(char in GLOB_CHARS for char in raw_path):
        raise BadArgument(f"Wildcards are forbidden in {raw_path!r}.", code="wildcard_path")
    candidate = Path(raw_path)
    if ".." in candidate.parts or (candidate.anchor and not candidate.is_absolute()):
        raise _outside(raw_path)
    try:
        root = Path(workspace).resolve()
        resolved = (root / candidate).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise BadArgument(f"Cannot resolve {raw_path!r}: {exc}", code="invalid_path") from exc
    if not resolved.is_relative_to(root) or resolved == root:
        raise _outside(raw_path)
    shown = resolved.relative_to(root).as_posix()
    return shown.casefold(), shown


def _outside(path: str) -> BadArgument:
    return BadArgument(
        f"Lock path {path!r} must name a path below the workspace root without '..'.",
        {"path": path},
        code="path_outside_workspace",
    )


def canonical_paths(store: Store, paths: list[str]) -> dict[str, str]:
    """Canonicalize a batch, keeping the first spelling of each path."""
    workspace = str(store.bus()["workspace"])
    result: dict[str, str] = {}
    for path in paths:
        key, shown = canonicalize(path, workspace)
        result.setdefault(key, shown)
    return result


_HELD = """
    SELECT pp.*, p.title, m.role AS assignee
    FROM package_paths pp
    JOIN packages p ON p.id = pp.package_id
    LEFT JOIN members m ON m.id = p.assignee_member_id
    WHERE pp.locked_ms IS NOT NULL
"""


def ensure_available(
    store: Store, paths: dict[str, str], wp_id: int | None = None
) -> dict[str, str]:
    """Refuse the entire batch on conflict and return the paths already held here."""
    conflicts = []
    held = {}
    for key in paths:
        row = store.one(_HELD + " AND pp.path_key = ?", (key,))
        if row is None:
            continue
        if row["package_id"] == wp_id:
            held[key] = row["display_path"]
        else:
            conflicts.append({
                "path": row["display_path"], "wp_id": row["package_id"], "assignee": row["assignee"],
            })
    if conflicts:
        raise HexError("lock_conflict", "Paths are held by another package.", {"conflicts": conflicts})
    return held


def claim_paths(
    store: Store, now: int, wp_id: int, member_id: int, paths: dict[str, str]
) -> dict[str, Any]:
    """Claim canonical paths after the caller has checked who may take or add them."""
    held = ensure_available(store, paths, wp_id)
    claimed = []
    for key, shown in paths.items():
        if key in held:
            continue
        row = store.run(
            """
            INSERT INTO package_paths (package_id, path_key, display_path, locked_ms)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (package_id, path_key) DO UPDATE SET locked_ms = excluded.locked_ms
            RETURNING display_path
            """,
            (wp_id, key, shown, now),
        ).fetchone()
        assert row is not None
        claimed.append(row["display_path"])
    if claimed:
        events.record(store, now, events.LOCK_CLAIMED, f"package:{wp_id}", member_id)
    return {"wp_id": wp_id, "claimed": claimed, "already_held": list(held.values())}


def claim(
    store: Store, now: int, *, wp_id: int, actor: sqlite3.Row, paths: list[str]
) -> dict[str, Any]:
    """Lock paths for a package the member holds (plan section 12).

    Only the assignee may, and only while the package is in hand. It is all or
    nothing: if any path is held by another package, nothing is claimed and
    `lock_conflict` is raised with every conflict, each naming the path, the package
    and the member holding it. A path the same package already holds is claimed
    again without complaint. Each path is recorded in `package_paths`, locked.

    Returns `{"wp_id", "claimed": [shown paths], "already_held": [shown paths]}`.
    """
    from agenthex.rules import packages

    packages.require_assignee(store, wp_id, actor)
    return claim_paths(store, now, wp_id, int(actor["id"]), canonical_paths(store, paths))


def release(
    store: Store, now: int, *, wp_id: int, actor: sqlite3.Row, paths: list[str]
) -> dict[str, Any]:
    """Unlock paths of a package the member holds. Only the assignee may.

    A path the package does not hold is `lock_not_held`. The row stays in
    `package_paths`, unlocked, so that the package is still about it.

    Returns `{"wp_id", "released": [shown paths]}`.
    """
    from agenthex.rules import packages

    packages.require_assignee(store, wp_id, actor)
    requested = canonical_paths(store, paths)
    held = {}
    for key, shown in requested.items():
        row = store.one(_HELD + " AND pp.package_id = ? AND pp.path_key = ?", (wp_id, key))
        if row is None:
            raise HexError(
                "lock_not_held", f"Package {wp_id} does not hold {shown!r}.",
                {"wp_id": wp_id, "path": shown},
            )
        held[key] = row["display_path"]
    for key in held:
        _unlock(store, wp_id, key)
    if held:
        events.record(store, now, events.LOCK_RELEASED, f"package:{wp_id}", int(actor["id"]))
    return {"wp_id": wp_id, "released": list(held.values())}


def _unlock(store: Store, wp_id: int, key: str) -> None:
    store.run(
        "UPDATE package_paths SET locked_ms = NULL WHERE package_id = ? AND path_key = ?",
        (wp_id, key),
    )


def listing(store: Store, *, wp_id: int | None = None) -> dict[str, Any]:
    """The locks there are, for one package when its id is given, else for all.

    Returns `{"locks": [{"path", "wp_id", "title", "assignee", "claimed_at"}]}`,
    by path.
    """
    query, params = _HELD, ()
    if wp_id is not None:
        query += " AND pp.package_id = ?"
        params = (wp_id,)
    return {"locks": [
        {
            "path": row["display_path"], "wp_id": row["package_id"], "title": row["title"],
            "assignee": row["assignee"], "claimed_at": clock.iso(row["locked_ms"]),
        }
        for row in store.all(query + " ORDER BY pp.path_key", params)
    ]}


def release_all(store: Store, now: int, wp_id: int) -> int:
    """Unlock every path of a package: it ended, or it went back to `open`.

    Called by the package rules. Returns how many were locked.
    """
    count = store.run(
        "UPDATE package_paths SET locked_ms = NULL WHERE package_id = ? AND locked_ms IS NOT NULL",
        (wp_id,),
    ).rowcount
    if count:
        events.record(store, now, events.LOCK_RELEASED, f"package:{wp_id}")
    return count


def force_release(
    store: Store, now: int, paths: list[str], *, reason: str | None = None
) -> dict[str, Any]:
    """The owner's `admin release <path>...`: take the lock off, whichever package
    holds it (plan sections 8.10 and 12). The package keeps the path and loses the
    lock. A path that is not locked is named in the answer, not refused.

    `reason` is why, and it is kept with the event: an override by the owner is
    recorded with its reason (D16).

    Returns `{"released": [{"path", "wp_id"}], "not_locked": [shown paths]}`.
    """
    released = []
    not_locked = []
    changed: set[int] = set()
    for key, shown in canonical_paths(store, paths).items():
        row = store.one(_HELD + " AND pp.path_key = ?", (key,))
        if row is None:
            not_locked.append(shown)
            continue
        wp_id = int(row["package_id"])
        _unlock(store, wp_id, key)
        released.append({"path": row["display_path"], "wp_id": wp_id})
        changed.add(wp_id)
    for wp_id in sorted(changed):
        events.record(store, now, events.LOCK_RELEASED, f"package:{wp_id}")
    if changed:
        events.record(
            store,
            now,
            events.OWNER_OVERRIDE,
            f"lock:{','.join(sorted(str(wp) for wp in changed))}",
            detail={
                "command": "admin release",
                "reason": reason,
                "released": released,
            },
        )
    return {"released": released, "not_locked": not_locked}
