"""Figures and advice: how the bus has been used, and what that says about its settings.

Plan section 16.3 and the decisions D32 and D33. The owner changes the thresholds
on evidence; this is where the evidence comes from.

- `figures` counts what happened. Every figure is a count of events, or of time
  between two events; nothing is kept apart, and nothing is guessed.
- `advice` reads the figures against the rules, and says what it finds, each time
  naming the setting, the numbers and the rule it applied. It is worked out when
  the owner looks and stored nowhere, and it changes nothing.
- `lock_spread` looks at the workspace, read-only, to tell how much of a folder a
  package locks.

**This file is an interface.** The signatures and what each returns are settled.
`agenthex/cli.py` (`agenthex metrics`) and `agenthex/platform.py`
(`GET /api/bus/metrics`) already call these by these names. The bodies are to be
written: until then the figures are empty and no advice is given, so that a look
never fails.
"""

from __future__ import annotations

from typing import Any

from agenthex import settings as settingsmod
from agenthex.store import Store


def figures(store: Store, now: int) -> dict[str, Any]:
    """What happened on the bus, counted from its events.

    A read. The shape, every value a plain number or a list, so that a page can
    show it without knowing the rules:

        {"since": "2026-11-26T09:00:00.000Z", "until": "2026-11-26T11:00:00.000Z",
         "asks": {"sent": 12, "answered": 10, "withdrawn": 2, "late": 1,
                  "wait": <spread>, "fetch_delay": <spread>,
                  "holds": 4, "holds_ran_out": 3,
                  "answered_by_holder_after_the_hold": 2,
                  "answered_by_another_after_the_hold": 1,
                  "by_kind": {"question": {"answered": 10, "late": 1, "withdrawn": 2,
                                           "withdrawn_then_sent_again_and_answered": 1}}},
         "proposals": {"made": 6, "passed": 5, "refused": 1, "withdrawn": 1,
                       "withdrawn_then_made_again_and_passed": 1,
                       "time_to_pass": <spread>},
         "packages": {"made": 9, "taken": 9, "delivered": 6, "accepted": 5, "reworked": 1,
                      "dropped": 1, "failed": 1, "returned_late": 2,
                      "returned_then_taken_by_another": 2,
                      "failed_then_made_again_and_taken": 1,
                      "made_to_taken": <spread>, "taken_to_delivered": <spread>},
         "locks": {"packages": [{"wp_id": 7, "files": 12, "folder_share": 0.75}]},
         "presence": {"probes": 4, "probes_answered": 3, "unreachable": 2,
                      "came_back": 2, "away_declared": 5, "away_cut_to_cap": 1},
         "warnings": {"reply_overdue": 1, "vote_overdue": 0,
                      "offer_overdue": 2, "delivery_overdue": 2}}

    A `<spread>` is a distribution as the page can draw it and a reader can read it:

        {"count": 10, "median_ms": 84000, "p90_ms": 410000,
         "buckets": [[60000, 3], [300000, 4], [900000, 2], [null, 1]]}

    where a bucket is `[upper bound in ms, how many]`, the bounds rise, and `null`
    is the last one, for everything above the bound before it. A spread with
    nothing in it has count 0, no median and no buckets.
    """
    return {}


def advice(store: Store, now: int) -> list[dict[str, Any]]:
    """What the figures say about the settings, for the owner alone (D32, D33).

    Read from the figures and the settings in force, never stored, never sent as a
    message. A rule speaks only when it has `advice.min_samples` cases to go on,
    and when the share it reads crosses its line; otherwise it says nothing. What
    it says names all of it:

        [{"setting": "ask_hold", "verdict": "too_short",
          "samples": 3, "share": 0.67, "line": 0.5,
          "figures": {"holds_ran_out": 3, "answered_by_holder_after_the_hold": 2},
          "rule": "Of the holds that ran out, more than the line were answered by the
                   holder after all: the holder was at work, and the hold ended first.",
          "says": "ask_hold looks too short: of 3 holds that ran out, 2 were answered by
                   the holder after all."}]

    `says` is one or two sentences, in English, that the owner can read with no
    other context. The rules, and the line each reads, are in the handoff.
    """
    return []


def lock_spread(store: Store) -> list[dict[str, Any]]:
    """For each package that holds locks: how many files, and what share of their folder.

    A read of the workspace, and nothing more. The share is the files the package
    locks among the files directly in the folder of the most-locked folder's paths;
    when a path's folder cannot be read, it is counted and leaves no share.
    """
    return []
