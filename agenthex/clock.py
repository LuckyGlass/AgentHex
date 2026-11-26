"""Time, from one place.

Everything on the bus reads the time through a clock, so that a test can move the
clock to any moment instead of waiting. Times are integer milliseconds since the
epoch. They are stored as that, and shown as ISO 8601 in UTC.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Protocol

MS = 1
SECOND = 1000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE
DAY = 24 * HOUR


class Clock(Protocol):
    def now(self) -> int: ...


class SystemClock:
    def now(self) -> int:
        from time import time_ns

        return time_ns() // 1_000_000


class ManualClock:
    """A clock that moves only when told to."""

    def __init__(self, now_ms: int) -> None:
        self.t = now_ms

    def now(self) -> int:
        return self.t

    def advance(self, ms: int) -> int:
        self.t += ms
        return self.t


def iso(ms: int | None) -> str | None:
    """Milliseconds since the epoch as `2026-11-26T03:12:44.120Z`."""
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


_UNITS = {"ms": MS, "s": SECOND, "m": MINUTE, "h": HOUR, "d": DAY}


def parse_duration(text: str) -> int:
    """`90s`, `20m`, `1h`, `2d`, `500ms`, a bare number of seconds, or an ISO instant.

    An ISO instant is read against no clock, so it can only be used where the caller
    passes the moment it is read against (see `parse_moment`).
    """
    text = str(text).strip()
    try:
        bare = int(text) * SECOND
    except ValueError:
        pass
    else:
        if bare < 0:
            raise ValueError(f"not a duration: {text!r}")
        return bare
    for unit in ("ms", "s", "m", "h", "d"):
        if text.endswith(unit):
            number = text[: -len(unit)].strip()
            value = float(number)
            # Not negative, and not endless (`infm`): that would fail as an overflow
            # far from here, where no caller turns it into an error that is data.
            if not math.isfinite(value) or value < 0:
                break
            return int(value * _UNITS[unit])
    raise ValueError(f"not a duration: {text!r}")


def parse_moment(text: str, now: int) -> int:
    """A moment given as a duration from now (`10m`) or as an ISO instant."""
    text = str(text).strip()
    try:
        return now + parse_duration(text)
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"not a moment: {text!r}") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return int(moment.timestamp() * 1000)


def human(ms: int | None) -> str | None:
    """A duration as a reader writes it: `500ms`, `90s`, `20m`, `1h`, `1d30m`."""
    if ms is None:
        return None
    left = int(ms)
    parts: list[str] = []
    for unit, size in (("d", DAY), ("h", HOUR), ("m", MINUTE), ("s", SECOND)):
        count, left = divmod(left, size)
        if count:
            parts.append(f"{count}{unit}")
    return "".join(parts) if parts else f"{ms}ms"
