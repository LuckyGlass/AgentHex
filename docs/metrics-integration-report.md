# Metrics Integration Report

AgentHex now computes the figures and owner advice defined by the metrics handoff. All 15 targeted tests pass in the shared checkout with Prism's read-only CLI routing.

## What is built

| Function | Behavior |
| --- | --- |
| `figures` | Reads event counts and timing distributions for asks, proposals, packages, presence and warnings. It also returns current lock coverage by package. |
| `advice` | Evaluates the handoff's rules against the current settings. Each suggestion gives the setting, verdict, sample count, share, threshold, evidence and rule. |
| `lock_spread` | Counts held paths per package and measures coverage of its most-locked folder using files directly in that folder. An unreadable folder has a null share. |

The remaining figures from plan §16.3 are listed under contract gaps. [Metrics implementation](../agenthex/metrics.py)

## Test command and result

Run from `D:\workspace\AgentHex` in PowerShell.

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
& 'C:/Users/ysmao/.zcode/workspace/default/.venv/Scripts/python.exe' -m pytest tests/test_metrics.py -q -p no:cacheprovider
```

```text
...............                                                          [100%]
15 passed in 8.14s
```

The tests verify that viewing metrics leaves the database bytes unchanged, does not settle overdue work, and reads an older event schema without migrating it. [Metrics tests](../tests/test_metrics.py)

## Specification interpretations

- An ask contributes one answer timing sample at its last recorded answer. A retry matches the exact body, sender admission and recorded recipient admissions. Spread buckets end at 1, 5 and 15 minutes, with a final overflow bucket. The p90 uses nearest rank.
- Hold advice uses holds recorded as ending at their deadline. Shares must exceed the configured threshold, and tied `ask_hold` signals produce no advice.
- Delivery advice uses the next recorded take by another member after a deadline return. The handoff supplies no elapsed-time cutoff for “at once.”

## Changes outside the assigned files

Prism added structured metadata for hold endings and package returns. Prism also routed `metrics` through a read-only store regardless of whether AgentHex is running, as required by the plan, and encoded SQLite URI paths so workspaces containing `#` open correctly. The current test run includes these fixes. [CLI routing](../agenthex/cli.py) · [Read-only store](../agenthex/store.py)

## Gaps in the supplied contract

Plan §16.3 also calls for refused-reply counts, separate reply phases, per-kind lateness and withdrawal durations, takes by round, and deliveries after a deadline return. These figures need fields in the metrics response. Refused replies and fetches of asks without holds also need source events. [Plan §16.3](plan.md#163-metrics-and-advice)
