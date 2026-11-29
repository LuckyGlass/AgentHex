"""The store of one bus: SQLite in WAL mode, with every write in one transaction.

The tables are those of plan section 15. A command never writes to them on its own
terms: it runs inside `transaction`, after a settling, and leaves an event behind
for whatever it changed (plan section 6).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote

from agenthex import clock as clockmod
from agenthex.errors import HexError

DB_FILE = "bus.sqlite3"
SCHEMA_VERSION = 1

# Member states. A member that is `busy` is present: `busy` is a mark, not a state.
PRESENT = "present"
UNREACHABLE = "unreachable"
LEFT = "left"
REPLACED = "replaced"
EJECTED = "ejected"
LIVE_STATES = (PRESENT, UNREACHABLE)
GONE_STATES = (LEFT, REPLACED, EJECTED)

# States of a work package (plan section 11.2).
OFFERED = "offered"
OPEN_PKG = "open"
TAKEN = "taken"
DELIVERED = "delivered"
ACCEPTED = "accepted"
DROPPED = "dropped"
FAILED = "failed"
PACKAGE_LIVE = (OFFERED, OPEN_PKG, TAKEN, DELIVERED)
PACKAGE_ENDED = (ACCEPTED, DROPPED, FAILED)

# States of a bus.
OPEN = "open"
CLOSING = "closing"
CLOSED = "closed"

SCHEMA = """
CREATE TABLE bus (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    workspace TEXT NOT NULL,
    created_ms INTEGER NOT NULL,
    closed_ms INTEGER
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    changed_ms INTEGER NOT NULL
);

CREATE TABLE members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    platform TEXT NOT NULL,
    profile TEXT NOT NULL,
    poll_interval_ms INTEGER NOT NULL,
    state TEXT NOT NULL,
    last_seen_ms INTEGER NOT NULL,
    -- Private legacy column names: the public mark is busy (D69, I77).
    away_until_ms INTEGER,
    away_note TEXT,
    credential_hash TEXT NOT NULL,
    credential_shown INTEGER NOT NULL DEFAULT 0,
    admitted_ms INTEGER NOT NULL,
    replaced_member_id INTEGER REFERENCES members(id),
    left_ms INTEGER,
    left_note TEXT
);
CREATE INDEX members_role ON members(role);

-- A message whose sender is NULL is a system message: the System is its sender.
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ms INTEGER NOT NULL,
    sender_member_id INTEGER REFERENCES members(id),
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    reply_to INTEGER REFERENCES messages(id),
    tag TEXT,
    to_spec TEXT NOT NULL,
    data TEXT,
    about TEXT,
    answer_mode TEXT,
    due_ms INTEGER,
    hard_due_ms INTEGER,
    holder_member_id INTEGER REFERENCES members(id),
    hold_until_ms INTEGER,
    outcome TEXT,
    closed_ms INTEGER
);
CREATE INDEX messages_reply_to ON messages(reply_to);

CREATE TABLE recipients (
    msg_id INTEGER NOT NULL REFERENCES messages(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    withdrawn_ms INTEGER,
    PRIMARY KEY (msg_id, member_id)
);
CREATE INDEX recipients_member ON recipients(member_id, msg_id);

CREATE TABLE receipts (
    msg_id INTEGER NOT NULL REFERENCES messages(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    acked_ms INTEGER NOT NULL,
    verdict TEXT,
    note TEXT,
    PRIMARY KEY (msg_id, member_id)
);

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at_ms INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT,
    actor_member_id INTEGER REFERENCES members(id),
    detail TEXT
);
CREATE INDEX events_kind ON events(kind, at_ms);

-- The deadlines of plan section 6.3. One open row for a rule and what it is about.
CREATE TABLE pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule TEXT NOT NULL,
    ref TEXT NOT NULL,
    due_ms INTEGER NOT NULL,
    settled_ms INTEGER
);
CREATE UNIQUE INDEX pending_open ON pending(rule, ref) WHERE settled_ms IS NULL;
CREATE INDEX pending_due ON pending(due_ms) WHERE settled_ms IS NULL;

-- Work packages (plan section 11). `round` is 1 while the requester's offer stands
-- and 2 once the package is open to every member.
CREATE TABLE packages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_ms INTEGER NOT NULL,
    title TEXT NOT NULL,
    spec TEXT NOT NULL,
    requester_member_id INTEGER NOT NULL REFERENCES members(id),
    state TEXT NOT NULL,
    assignee_member_id INTEGER REFERENCES members(id),
    round INTEGER NOT NULL DEFAULT 1,
    round_started_ms INTEGER,
    note TEXT,
    note_by_member_id INTEGER REFERENCES members(id),
    note_ms INTEGER,
    delivery_time_ms INTEGER,
    ended_ms INTEGER,
    end_reason TEXT
);
CREATE INDEX packages_state ON packages(state, id);

-- The members the requester named for a package.
CREATE TABLE package_named (
    package_id INTEGER NOT NULL REFERENCES packages(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    PRIMARY KEY (package_id, member_id)
);

-- The paths a package is about. A path is locked while `locked_ms` is set, and the
-- index below is what keeps a path in the hands of one package at most.
CREATE TABLE package_paths (
    package_id INTEGER NOT NULL REFERENCES packages(id),
    path_key TEXT NOT NULL,
    display_path TEXT NOT NULL,
    locked_ms INTEGER,
    PRIMARY KEY (package_id, path_key)
);
CREATE UNIQUE INDEX package_paths_one_holder ON package_paths(path_key) WHERE locked_ms IS NOT NULL;
"""


class Store:
    """One connection to the store of one bus."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        clock: clockmod.Clock,
        path: Path,
        *,
        readonly: bool = False,
    ) -> None:
        self.conn = conn
        self.clock = clock
        self.path = path
        self.readonly = readonly
        self._in_tx = False

    # ---- opening and closing

    @classmethod
    def open(
        cls,
        bus_dir: Path | str,
        *,
        clock: clockmod.Clock | None = None,
        create: bool = False,
        readonly: bool = False,
    ) -> "Store":
        path = Path(bus_dir) / DB_FILE
        if not create and not path.exists():
            raise HexError("bus_not_found", f"There is no bus at {Path(bus_dir)}")
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
        if readonly:
            # Quoted: a directory with `#`, `?` or `%` in its name is a path like any other.
            conn = sqlite3.connect(
                f"file:{quote(path.as_posix())}?mode=ro", uri=True, timeout=5.0, isolation_level=None
            )
            conn.execute("PRAGMA query_only = ON;")
        else:
            conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
        conn.row_factory = sqlite3.Row
        store = cls(conn, clock or clockmod.SystemClock(), path, readonly=readonly)
        if create:
            # Not inside a transaction: executescript commits whatever is open first.
            conn.executescript(SCHEMA)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
        else:
            store._bring_up_to_date()
        return store

    def _bring_up_to_date(self) -> None:
        """A store made by an earlier build gets what this one expects of it.

        There is one addition so far: a detail kept with an event, for the reason the
        owner gives for an override (D16). A view opens read-only and asks nothing.
        """
        if self.readonly:
            return
        columns = {str(row["name"]) for row in self.conn.execute("PRAGMA table_info(events)")}
        if columns and "detail" not in columns:
            with self.transaction():
                self.conn.execute("ALTER TABLE events ADD COLUMN detail TEXT")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- transactions

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """One write transaction. There is never one inside another.

        A settling and the operation asked for share it, so that a rule never sees
        a state that is half changed, and a caller never waits on a lock it holds.
        """
        if self._in_tx:
            raise RuntimeError("a transaction was started inside a transaction")
        self._in_tx = True
        self.conn.execute("BEGIN IMMEDIATE;")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK;")
            raise
        else:
            self.conn.execute("COMMIT;")
        finally:
            self._in_tx = False

    # ---- time

    @property
    def now(self) -> int:
        return self.clock.now()

    # ---- queries

    def one(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, params).fetchone()

    def all(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def run(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> sqlite3.Cursor:
        """A write. It is refused outside a transaction, so that nothing is changed
        without the settling that has to come before it."""
        if not self._in_tx:
            raise RuntimeError("a write outside a transaction")
        return self.conn.execute(sql, params)

    # ---- the bus

    def bus(self) -> sqlite3.Row:
        row = self.one("SELECT * FROM bus WHERE id = 1")
        assert row is not None
        return row

    def bus_state(self) -> str:
        return str(self.bus()["state"])

    # ---- members

    def member(self, member_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM members WHERE id = ?", (member_id,))

    def member_by_role(self, role: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM members WHERE role = ? ORDER BY id DESC LIMIT 1", (role,))

    def member_by_credential(self, token_hash: str) -> sqlite3.Row | None:
        return self.one(
            "SELECT * FROM members WHERE credential_hash = ? AND state IN (?, ?)",
            (token_hash, PRESENT, UNREACHABLE),
        )

    def members(self, states: tuple[str, ...] | None = None) -> list[sqlite3.Row]:
        if states is None:
            return self.all("SELECT * FROM members ORDER BY id")
        marks = ",".join("?" for _ in states)
        return self.all(f"SELECT * FROM members WHERE state IN ({marks}) ORDER BY id", states)

    def present_members(self) -> list[sqlite3.Row]:
        return self.members((PRESENT,))

    def live_members(self) -> list[sqlite3.Row]:
        return self.members(LIVE_STATES)

    # ---- messages

    def message(self, msg_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM messages WHERE id = ?", (msg_id,))

    def recipients(self, msg_id: int) -> list[sqlite3.Row]:
        return self.all(
            """
            SELECT r.member_id, r.withdrawn_ms, m.role
            FROM recipients r JOIN members m ON m.id = r.member_id
            WHERE r.msg_id = ? ORDER BY m.id
            """,
            (msg_id,),
        )

    def receipts(self, msg_id: int) -> dict[int, sqlite3.Row]:
        rows = self.all("SELECT * FROM receipts WHERE msg_id = ?", (msg_id,))
        return {int(r["member_id"]): r for r in rows}
