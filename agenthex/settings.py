"""Settings of a bus: what cannot be known before real use (plan section 13).

A setting belongs to one thing: the deadline of an ask, of a proposal and of a
package offer are set apart, and none reuses another's value (D51). Only the owner
changes them, and every change is announced (D14).
"""

from __future__ import annotations

import json
from typing import Any

from agenthex import clock as clockmod
from agenthex.errors import BadArgument
from agenthex.store import Store

# The kinds members start with, and whether each owes a reply (D21).
STARTING_KINDS: dict[str, dict[str, bool]] = {
    "question": {"reply": True},
    "report": {"reply": False},
}

DEFAULTS: dict[str, Any] = {
    "kinds": STARTING_KINDS,
    "due.question": 10 * clockmod.MINUTE,
    "hard_due.question": 15 * clockmod.MINUTE,
    "ask_hold": 3 * clockmod.MINUTE,
    "vote_due": 10 * clockmod.MINUTE,
    "vote_hard_due": 60 * clockmod.MINUTE,
    "offer_due": 10 * clockmod.MINUTE,
    "offer_hard_due": 15 * clockmod.MINUTE,
    "delivery_hard_due": 60 * clockmod.MINUTE,
    "probe_factor": 1.0,
    "busy_max": 30 * clockmod.MINUTE,
    "warn_uncollected": False,
    # The advice (plan section 16.3). A rule speaks once it has `min_samples` cases
    # to go on, and when the share it reads crosses its line. A share is 0 to 1.
    "advice.min_samples": 5,
    "advice.too_short_share": 0.5,
    "advice.too_long_share": 0.5,
    "advice.late_share": 0.25,
    "advice.came_back_share": 0.5,
    "advice.folder_share": 0.8,
}

DURATIONS = (
    "ask_hold",
    "vote_due",
    "vote_hard_due",
    "offer_due",
    "offer_hard_due",
    "delivery_hard_due",
    "busy_max",
)
NUMBERS = ("probe_factor",)
SWITCHES = ("warn_uncollected",)
COUNTS = ("advice.min_samples",)
SHARES = (
    "advice.too_short_share",
    "advice.too_long_share",
    "advice.late_share",
    "advice.came_back_share",
    "advice.folder_share",
)


def is_duration(key: str) -> bool:
    """Whether a setting is a span of time. The deadline of a kind is one, whichever
    kind it is named after: kinds are runtime state, so none is listed above."""
    return key in DURATIONS or key.startswith(("due.", "hard_due."))


def load(store: Store) -> dict[str, Any]:
    """The settings in force: the defaults, under what the owner has changed."""
    values = dict(DEFAULTS)
    kinds = dict(STARTING_KINDS)
    for row in store.all("SELECT key, value FROM settings ORDER BY changed_ms, key"):
        value = json.loads(row["value"])
        key = str(row["key"])
        # Keep existing buses and older running clocks on the same stored cap.
        # Only the public name changes (I77); reading settings never migrates them.
        if key == "away_max":
            key = "busy_max"
        if key == "kinds":
            kinds = value
        else:
            values[key] = value
    values["kinds"] = kinds
    return values


def kinds(settings: dict[str, Any]) -> dict[str, dict[str, bool]]:
    return settings["kinds"]  # type: ignore[return-value]


def owes_reply(settings: dict[str, Any], kind: str) -> bool | None:
    """Whether a member's kind owes a reply; None when it is not a kind in use."""
    entry = kinds(settings).get(kind)
    return None if entry is None else bool(entry.get("reply"))


def describe(settings: dict[str, Any]) -> dict[str, Any]:
    """The settings as the owner sees them, with what each is worth to a reader."""
    out: dict[str, Any] = {}
    for key, value in settings.items():
        if key == "kinds":
            out["kinds"] = value
        elif is_duration(key):
            out[key] = {"ms": value, "for": clockmod.human(value)}
        else:
            out[key] = value
    return out


def parse(key: str, text: str, settings: dict[str, Any]) -> Any:
    """Read a value as given on the command line, and refuse what does not hold.

    A duration is `10m`, `90s`, `1h` or a number of milliseconds. `kinds` is JSON.
    """
    if key == "kinds":
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BadArgument(f"kinds must be JSON: {exc}") from exc
        if not isinstance(value, dict) or not all(
            isinstance(v, dict) and isinstance(v.get("reply"), bool) for v in value.values()
        ):
            raise BadArgument('kinds must map each kind to {"reply": true or false}')
        return value
    if key in DURATIONS:
        try:
            value = clockmod.parse_duration(text)
        except ValueError as exc:
            raise BadArgument(f"{key} must be a duration such as 10m: {exc}") from exc
        if value <= 0:
            raise BadArgument(f"{key} must be longer than nothing")
        return value
    if key in NUMBERS:
        try:
            value = float(text)
        except ValueError as exc:
            raise BadArgument(f"{key} must be a number") from exc
        if value <= 0:
            raise BadArgument(f"{key} must be greater than zero")
        return value
    if key in COUNTS:
        try:
            value = int(text)
        except ValueError as exc:
            raise BadArgument(f"{key} is a whole number of cases") from exc
        if value < 1:
            raise BadArgument(f"{key} is one case or more")
        return value
    if key in SHARES:
        try:
            value = float(text)
        except ValueError as exc:
            raise BadArgument(f"{key} must be a number") from exc
        if not 0 <= value <= 1:
            raise BadArgument(f"{key} is a share, between 0 and 1")
        return value
    if key in SWITCHES:
        if text.lower() in ("on", "true", "1", "yes"):
            return True
        if text.lower() in ("off", "false", "0", "no"):
            return False
        raise BadArgument(f"{key} is on or off")
    if key.startswith("due.") or key.startswith("hard_due."):
        kind = key.split(".", 1)[1]
        if kind not in kinds(settings):
            raise BadArgument(f"{kind} is not a kind in use")
        try:
            value = clockmod.parse_duration(text)
        except ValueError as exc:
            raise BadArgument(f"{key} must be a duration such as 10m: {exc}") from exc
        if value <= 0:
            raise BadArgument(f"{key} must be longer than nothing")
        return value
    known = ", ".join(sorted(DEFAULTS)) + ", due.<kind>, hard_due.<kind>"
    raise BadArgument(f"unknown setting {key!r}; the settings are {known}")


def set_value(store: Store, key: str, text: str) -> dict[str, Any]:
    """Change one setting. The caller announces it."""
    settings = load(store)
    value = parse(key, text, settings)
    store.run(
        "INSERT INTO settings (key, value, changed_ms) VALUES (?, ?, ?)\n"
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, changed_ms = excluded.changed_ms",
        ("away_max" if key == "busy_max" else key, json.dumps(value), store.now),
    )
    return {"key": key, "value": value}


def is_known(key: str, settings: dict[str, Any]) -> bool:
    if key in DEFAULTS:
        return True
    head, _, kind = key.partition(".")
    return head in ("due", "hard_due") and kind in kinds(settings)
