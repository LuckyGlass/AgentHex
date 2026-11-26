"""Locks: cooperative records that a path is taken, and by which package (plan section 12).

A lock stops nobody; members respect it because the skill tells them to. Every lock
belongs to a package. A path is an exact one, taken relative to the workspace root,
and a path is in the hands of one package at most, which the store sees to
(`package_paths_one_holder`). Nobody takes a lock from a package: only the owner may
force a release.

**This file is an interface.** The signatures and what each returns are settled, and
the command line (`agenthex/cli.py`) and the owner's commands already call these by
these names. The bodies are to be written in stage S2.
"""

from __future__ import annotations

import sqlite3
from typing import Any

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
    raise NotImplementedError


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
    raise NotImplementedError


def release(
    store: Store, now: int, *, wp_id: int, actor: sqlite3.Row, paths: list[str]
) -> dict[str, Any]:
    """Unlock paths of a package the member holds. Only the assignee may.

    A path the package does not hold is `lock_not_held`. The row stays in
    `package_paths`, unlocked, so that the package is still about it.

    Returns `{"wp_id", "released": [shown paths]}`.
    """
    raise NotImplementedError


def listing(store: Store, *, wp_id: int | None = None) -> dict[str, Any]:
    """The locks there are, for one package when its id is given, else for all.

    Returns `{"locks": [{"path", "wp_id", "title", "assignee", "claimed_at"}]}`,
    by path.
    """
    raise NotImplementedError


def release_all(store: Store, now: int, wp_id: int) -> int:
    """Unlock every path of a package: it ended, or it went back to `open`.

    Called by the package rules. Returns how many were locked.
    """
    raise NotImplementedError


def force_release(store: Store, now: int, paths: list[str]) -> dict[str, Any]:
    """The owner's `admin release <path>...`: take the lock off, whichever package
    holds it (plan sections 8.10 and 12). The package keeps the path and loses the
    lock. A path that is not locked is named in the answer, not refused.

    Returns `{"released": [{"path", "wp_id"}], "not_locked": [shown paths]}`.
    """
    raise NotImplementedError
