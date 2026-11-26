"""Time: read from one place, and moved in a test by setting the clock (plan section 6.5)."""

from __future__ import annotations

import time

import pytest

from agenthex import clock
from agenthex.clock import DAY, HOUR, MINUTE, SECOND

# 2026-11-26T03:12:44Z, as the exact number of milliseconds since the epoch.
INSTANT_MS = 1_795_662_764_000
NOW = 1_794_900_000_000


def test_the_units_are_milliseconds():
    assert (SECOND, MINUTE, HOUR, DAY) == (1_000, 60_000, 3_600_000, 86_400_000)


@pytest.mark.parametrize(
    "text, ms",
    [
        ("500ms", 500),
        ("90s", 90_000),
        ("20m", 20 * MINUTE),
        ("1h", HOUR),
        ("2d", 2 * DAY),
        # A bare number is seconds, as on a command line.
        ("90", 90_000),
        (" 12 ", 12_000),
        ("1.5h", 5_400_000),
        ("0.5s", 500),
    ],
)
def test_a_duration_in_any_of_its_spellings(text: str, ms: int) -> None:
    assert clock.parse_duration(text) == ms


@pytest.mark.parametrize("text", ["0", "0m", "0ms", "-0"])
def test_no_time_is_a_duration(text: str) -> None:
    assert clock.parse_duration(text) == 0


@pytest.mark.parametrize("text", ["", "abc", "10x", "1h30m", "1.5", "m", "ms", "5M", "-5m"])
def test_what_is_not_a_duration_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        clock.parse_duration(text)


@pytest.mark.parametrize("text", ["infm", "infs", "nanm"])
def test_a_span_that_has_no_end_is_refused_as_a_value(text: str) -> None:
    """It is a bad value like any other: not an overflow that no caller is waiting for."""
    with pytest.raises(ValueError, match="not a duration"):
        clock.parse_duration(text)


def test_a_moment_a_duration_from_now() -> None:
    assert clock.parse_moment("10m", NOW) == NOW + 10 * MINUTE
    assert clock.parse_moment("90", NOW) == NOW + 90 * SECOND
    assert clock.parse_moment("0", NOW) == NOW


@pytest.mark.parametrize(
    "text, ms",
    [
        ("2026-11-26T03:12:44Z", INSTANT_MS),
        ("2026-11-26T03:12:44", INSTANT_MS),
        ("2026-11-26T05:12:44+02:00", INSTANT_MS),
        ("2026-11-26T03:12:44.120Z", INSTANT_MS + 120),
        ("2026-11-26", 1_795_651_200_000),
        (" 2026-11-26T03:12:44Z ", INSTANT_MS),
    ],
)
def test_an_iso_instant_is_read_against_no_clock(text: str, ms: int) -> None:
    assert clock.parse_moment(text, NOW) == ms
    assert clock.parse_moment(text, NOW + 30 * DAY) == ms


@pytest.mark.parametrize("text", ["", "soon", "not-a-moment", "2026-13-45", "2026-11-26T25:00"])
def test_what_is_not_a_moment_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="not a moment"):
        clock.parse_moment(text, NOW)


def test_a_clock_that_moves_only_when_told() -> None:
    manual = clock.ManualClock(NOW)
    assert manual.now() == NOW
    assert manual.now() == NOW
    assert manual.advance(MINUTE) == NOW + MINUTE
    assert manual.now() == NOW + MINUTE
    assert manual.advance(0) == NOW + MINUTE


def test_the_system_clock_is_milliseconds_since_the_epoch() -> None:
    system = clock.SystemClock()
    first = system.now()
    assert abs(first - time.time() * 1000) < MINUTE
    assert system.now() >= first


def test_iso_shows_a_moment_in_utc() -> None:
    assert clock.iso(NOW) == "2026-11-17T07:20:00.000Z"
    assert clock.iso(NOW + 120) == "2026-11-17T07:20:00.120Z"
    assert clock.iso(None) is None


def test_iso_and_parse_moment_agree_on_every_millisecond() -> None:
    """What one writes the other reads back, so a moment survives being shown and given again."""
    moments = [*range(INSTANT_MS - 1_500, INSTANT_MS + 1_500), 0, 1, 999, -1, 4_102_444_800_000]
    for ms in moments:
        assert clock.parse_moment(str(clock.iso(ms)), NOW) == ms


@pytest.mark.parametrize(
    "ms, text",
    [
        (None, None),
        (0, "0ms"),
        (1, "1ms"),
        (500, "500ms"),
        (90_000, "1m30s"),
        (20 * MINUTE, "20m"),
        (HOUR, "1h"),
        (2 * DAY, "2d"),
        (DAY + 30 * MINUTE, "1d30m"),
        (HOUR + 5 * MINUTE + 7 * SECOND, "1h5m7s"),
    ],
)
def test_human_writes_a_duration_as_a_reader_does(ms: int | None, text: str | None) -> None:
    assert clock.human(ms) == text
