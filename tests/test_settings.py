"""Settings of a bus: what cannot be known before real use, changed by the owner (plan section 13)."""

from __future__ import annotations

import pytest
from conftest import Bus, attempt

from agenthex import clock

MINUTE = 60_000
HOUR = 60 * MINUTE
DAY = 24 * HOUR

# The table of plan section 13, as `config` shows it on a bus nobody has touched.
THE_DEFAULTS = {
    "kinds": {"question": {"reply": True}, "report": {"reply": False}},
    "due.question": {"ms": 10 * MINUTE, "for": "10m"},
    "hard_due.question": {"ms": 15 * MINUTE, "for": "15m"},
    "ask_hold": {"ms": 3 * MINUTE, "for": "3m"},
    "vote_due": {"ms": 10 * MINUTE, "for": "10m"},
    "vote_hard_due": {"ms": 60 * MINUTE, "for": "1h"},
    "offer_due": {"ms": 10 * MINUTE, "for": "10m"},
    "offer_hard_due": {"ms": 15 * MINUTE, "for": "15m"},
    "delivery_hard_due": {"ms": 60 * MINUTE, "for": "1h"},
    "probe_factor": 1.0,
    "away_max": {"ms": 30 * MINUTE, "for": "30m"},
    "warn_uncollected": False,
}

TWO_KINDS = '{"question": {"reply": true}, "report": {"reply": false}}'
WITH_REVIEW = '{"question": {"reply": true}, "report": {"reply": false}, "review": {"reply": true}}'
BAD_ARGUMENT = "invalid_argument"


def test_the_defaults_are_those_of_the_plan(bus: Bus) -> None:
    assert bus.call("config") == {"ok": True, "settings": THE_DEFAULTS}


@pytest.mark.parametrize(
    "key, text, ms",
    [
        ("ask_hold", "12m", 12 * MINUTE),
        ("vote_hard_due", "1h", HOUR),
        ("away_max", "45000ms", 45_000),
        ("vote_due", "90s", 90_000),
        ("offer_due", "2d", 2 * DAY),
        # A bare number is seconds; a number of milliseconds says so.
        ("ask_hold", "90000", 90_000_000),
    ],
)
def test_a_duration_takes_any_of_its_spellings(bus: Bus, key: str, text: str, ms: int) -> None:
    bus.call("config", "set", key, text)
    assert bus.call("config")["settings"][key] == {"ms": ms, "for": clock.human(ms)}


@pytest.mark.parametrize(
    "key, text",
    [
        ("ask_hold", "0"),
        ("ask_hold", "0m"),
        ("ask_hold", "0ms"),
        ("ask_hold", "-5m"),
        ("ask_hold", "-5"),
        ("away_max", "0"),
        ("vote_due", "-1s"),
        ("probe_factor", "0"),
        ("probe_factor", "-1"),
    ],
)
def test_nothing_and_less_are_refused(bus: Bus, key: str, text: str) -> None:
    before = bus.call("config")["settings"]
    # After `--` the value is read as given, even when it starts with a minus.
    code, out = attempt(bus, "config", "set", key, "--", text)
    assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
    assert key in out["error"]["message"]
    # A refused change is no change: not among the settings, and nothing was announced.
    assert bus.call("config")["settings"] == before
    assert bus.sql("SELECT * FROM messages") == []
    assert bus.sql("SELECT * FROM events WHERE kind = 'config.changed'") == []


@pytest.mark.parametrize("key", ["colour", "due", "hard_due", "Due.question", "settings"])
def test_an_unknown_setting_is_refused(bus: Bus, key: str) -> None:
    code, out = attempt(bus, "config", "set", key, "5m")
    assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
    assert "unknown setting" in out["error"]["message"]


def test_the_deadline_of_a_kind_that_is_not_in_use_is_refused(bus: Bus) -> None:
    for key in ("due.review", "hard_due.review"):
        code, out = attempt(bus, "config", "set", key, "5m")
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
        assert "review is not a kind in use" in out["error"]["message"]

    # Once the owner brings the kind into use, its deadlines can be set apart.
    bus.call("config", "set", "kinds", WITH_REVIEW)
    bus.call("config", "set", "due.review", "5m")
    bus.call("config", "set", "hard_due.review", "8m")
    settings = bus.call("config")["settings"]
    assert settings["due.review"] == {"ms": 5 * MINUTE, "for": "5m"}
    assert settings["hard_due.review"] == {"ms": 8 * MINUTE, "for": "8m"}


def test_kinds_map_each_kind_to_whether_a_reply_is_owed(bus: Bus) -> None:
    bus.call("config", "set", "kinds", TWO_KINDS)
    assert bus.call("config")["settings"]["kinds"] == THE_DEFAULTS["kinds"]
    bus.call("config", "set", "kinds", WITH_REVIEW)
    assert bus.call("config")["settings"]["kinds"] == {
        "question": {"reply": True},
        "report": {"reply": False},
        "review": {"reply": True},
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        "[1]",
        '"question"',
        "42",
        '{"question": true}',
        '{"question": "reply"}',
        '{"question": {}}',
        '{"question": {"reply": "yes"}}',
        '{"question": {"reply": 1}}',
        '{"question": {"reply": null}}',
    ],
)
def test_a_malformed_kinds_is_refused(bus: Bus, text: str) -> None:
    code, out = attempt(bus, "config", "set", "kinds", text)
    assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
    assert bus.call("config")["settings"]["kinds"] == THE_DEFAULTS["kinds"]


def test_a_number_and_a_switch(bus: Bus) -> None:
    bus.call("config", "set", "probe_factor", "2")
    bus.call("config", "set", "warn_uncollected", "on")
    settings = bus.call("config")["settings"]
    assert (settings["probe_factor"], settings["warn_uncollected"]) == (2.0, True)
    bus.call("config", "set", "probe_factor", "1.5")
    bus.call("config", "set", "warn_uncollected", "off")
    settings = bus.call("config")["settings"]
    assert (settings["probe_factor"], settings["warn_uncollected"]) == (1.5, False)

    for key, text in (("probe_factor", "two"), ("warn_uncollected", "maybe")):
        code, out = attempt(bus, "config", "set", key, text)
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)


def test_config_lists_what_was_changed_with_the_value_the_owner_set(bus: Bus) -> None:
    bus.call("config", "set", "ask_hold", "12m")
    bus.call("config", "set", "probe_factor", "2")
    bus.call("config", "set", "warn_uncollected", "on")
    assert bus.call("config")["settings"] == {
        **THE_DEFAULTS,
        "ask_hold": {"ms": 12 * MINUTE, "for": "12m"},
        "probe_factor": 2.0,
        "warn_uncollected": True,
    }
    # Only what was changed is kept on the bus.
    keys = [row["key"] for row in bus.sql("SELECT key FROM settings ORDER BY key")]
    assert keys == ["ask_hold", "probe_factor", "warn_uncollected"]


def test_the_time_of_a_change_is_kept(bus: Bus) -> None:
    bus.tick(5 * MINUTE)
    bus.call("config", "set", "ask_hold", "12m")
    row = bus.sql("SELECT * FROM settings WHERE key = 'ask_hold'")[0]
    assert (row["value"], row["changed_ms"]) == ("720000", bus.clock.now())


def test_config_set_needs_a_key_and_a_value(bus: Bus) -> None:
    for args in (("config", "set", "ask_hold"), ("config", "set"), ("config", "ask_hold")):
        code, out = attempt(bus, *args)
        assert (code, out["error"]["code"]) == (2, BAD_ARGUMENT)
