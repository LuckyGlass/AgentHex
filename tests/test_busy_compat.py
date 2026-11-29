"""The busy vocabulary must preserve live buses and their append-only history."""

from __future__ import annotations

from conftest import Bus, add_member, attempt

from agenthex import clock, events
from agenthex.store import Store


def test_legacy_busy_mark_and_cap_are_read_without_migrating_the_bus(bus: Bus) -> None:
    member = add_member(bus, "coder")
    until = bus.clock.now() + 12 * clock.MINUTE
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            store.run(
                "UPDATE members SET away_until_ms = ?, away_note = ? WHERE id = ?",
                (until, "implementing package 12", member),
            )
            store.run(
                "INSERT INTO settings (key, value, changed_ms) VALUES ('away_max', ?, ?)",
                (str(12 * clock.MINUTE), bus.clock.now()),
            )

    before = (bus.dir / "bus.sqlite3").read_bytes()
    status = bus.call("status")
    settings = bus.call("config")["settings"]
    assert status["members"][0]["busy"] == {
        "until": clock.iso(until), "note": "implementing package 12",
    }
    assert "away" not in status["members"][0]
    assert settings["busy_max"] == {"ms": 12 * clock.MINUTE, "for": "12m"}
    assert "away_max" not in settings
    assert (bus.dir / "bus.sqlite3").read_bytes() == before
    assert not (bus.dir / "bus.sqlite3-wal").exists() or not (bus.dir / "bus.sqlite3-wal").read_bytes()

    # The new command obeys the old cap; an older running clock still sees it.
    out = bus.call("busy", "--as", "coder", "1h", "--note", "implementation")
    assert out["capped"] is True
    assert out["busy_until_ms"] == until
    assert "away_until_ms" not in out and "away_until" not in out
    bus.call("config", "set", "busy_max", "15m")
    assert bus.sql("SELECT key, value FROM settings") == [
        {"key": "away_max", "value": str(15 * clock.MINUTE)},
    ]
    assert bus.call("config")["settings"]["busy_max"]["for"] == "15m"


def test_busy_figures_include_legacy_events_without_rewriting_history(bus: Bus) -> None:
    member = add_member(bus, "coder")
    with Store.open(bus.dir, clock=bus.clock) as store:
        with store.transaction():
            events.record(
                store, store.now, "member.away", f"member:{member}", member,
                detail={"until_ms": store.now + clock.MINUTE, "capped": True},
            )
    legacy = bus.sql("SELECT * FROM events WHERE kind = 'member.away'")
    bus.call("busy", "--as", "coder", "1m")

    presence = bus.call("metrics")["figures"]["presence"]
    assert presence["busy_declared"] == 2
    assert presence["busy_cut_to_cap"] == 1
    assert "away_declared" not in presence and "away_cut_to_cap" not in presence
    assert bus.sql("SELECT * FROM events WHERE kind = 'member.away'") == legacy
    assert len(bus.sql("SELECT * FROM events WHERE kind = 'member.busy'")) == 1


def test_busy_does_not_extend_the_delivery_time_of_a_taken_package(bus: Bus) -> None:
    add_member(bus, "coder")
    package = bus.call(
        "wp", "open", "--as", "coder", "Long step", "--spec", "Complete the step",
    )["package"]["wp_id"]
    bus.call("wp", "take", "--as", "coder", package, "--in", "5m")
    delivery = bus.call("wp", "show", package)["package"]["delivery_time"]
    bus.call("busy", "--as", "coder", "20m", "--note", "working on the package")
    bus.tick(6 * clock.MINUTE)

    status = bus.call("status")
    assert status["members"][0]["state"] == "present"
    assert "busy" in status["members"][0]
    assert bus.call("wp", "show", package)["package"]["delivery_time"] == delivery
    assert status["warnings"] == 1  # delivery still becomes overdue


def test_departure_vocabulary_is_not_an_alias_for_busy(bus: Bus) -> None:
    add_member(bus, "coder")
    code, out = attempt(bus, "away", "--as", "coder", "5m")
    assert (code, out["error"]["code"]) == (2, "invalid_argument")
    assert "busy" not in bus.call("status")["members"][0]
