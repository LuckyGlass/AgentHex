# Report: Terminal Monitor (`agenthex/monitor.py`)

Prepared per `docs/handoff-monitor.md` section 8. Only the two files inside the assigned boundary were modified/created:

- `agenthex/monitor.py`
- `tests/test_monitor.py`

No git state was changed, no processes were left running, and no files outside the boundary were created in the repository.

---

## 1. What is built, and what is not

### Built

- **Read-only snapshot collection** (`collect` in `agenthex/monitor.py`):
  - Opens the bus with `Store.open(bus_dir, readonly=True)` inside a `BEGIN` / `COMMIT` read transaction.
  - Reads `status(store, now)`, `owner.log(store, now)`, and `owner.get_settings(store)`.
  - Never settles anything, never checks whether the platform is running, and never spawns a process.
- **Pure frame renderer** (`frame(data, *, width, height, color) -> list[str]`):
  - Counts terminal cell widths (`text_width`, `visible_width`, `clip`) with East Asian wide characters as 2 cells and zero-width characters as 0.
  - Applies ANSI colour only to finished cells (`Pen`, `compose`, `Table`); stripping ANSI from `color=True` matches `color=False` byte for byte.
  - Drops optional table columns on narrow widths (`Table._layout`) and drops lines in fixed rank order on short heights (`_fit_lines`), ending with `... N lines hidden` when even essential lines overflow.
  - Renders: bus state and summary counts; attention/warnings (recorded warnings, unreachable members, members quiet past their declared interval, overdue proposals/asks/deliveries); roster (state, `busy` remaining time and note, probed status, quiet vs. declared interval, held packages); waiting proposals and asks; live work packages; locks grouped by package; next deadlines; and latest-first message flow with receipts.
  - Empty sections render as a single compact line without a table header or separator.
- **CLI entry point** (`main(argv, *, bus_dir) -> int`):
  - Modes: live view with single-key control (`q`, `[`, `]`, `p`, `r`, `\x03`) and `--frames N`; `--once`; `--json`; `--locks`; `--show ID[,ID...]`.
  - Filtering & sizing: `--role`, `--package` (with `--wp` alias), `--width`, `--height`, `--interval`, `--flow`, `--color {auto,always,never}`.
  - Console handling: Windows VT mode enable/restore via `kernel32` and POSIX `cbreak` restore; hides/restores cursor (`\x1b[?25l` / `\x1b[?25h`) in `finally` on every exit path.
  - Bad arguments print an error naming the invalid argument to `stderr` and return exit code `2`; store/runtime errors return `1`.
- **Test suite** (`tests/test_monitor.py`, 7 tests):
  1. Rich bus frame (two members, `question`/`report` and `System` messages, answered ask and open ask, taken and offered packages, lock, warning): size invariants and presence of names, packages, lock, and warning.
  2. Matrix of widths `40..200` and heights `10..70` with and without colour: size invariants, `strip_ansi(color=True) == color=False`, and deterministic drop order.
  3. Chinese message bodies: cell-width invariants and column alignment in `MESSAGES`.
  4. Empty bus: every empty section is a single compact line with no table headers/separators.
  5. Highlighting of `busy`, quiet-over-interval, and `! unreachable` members.
  6. CLI modes (`--once`, `--json`, `--locks`, `--show` valid/missing, `--package` filtering, unknown argument / invalid `--width` returning exit code `2`, and `cli.run` handoff).
  7. Read-only proof (plan D53 & I48): `--once`, `--json`, `--locks`, and `--frames 1` leave `bus.sqlite3` (and existing `bus.sqlite3-wal`) byte for byte unchanged even with overdue deadlines.

### Not built

- No dedicated settings table or system-event timeline section inside the compact terminal frame (settings are included in `--json`; system messages appear in the message flow).
- No separate headless-console subprocess test (live mode is tested in-process via `--frames 1`).

---

## 2. Exact test command and result

Command:

```powershell
C:\Users\ysmao\.zcode\workspace\default\.venv\Scripts\python.exe -m pytest tests/test_monitor.py -q -p no:cacheprovider
```

Last lines of output:

```text
.......                                                                  [100%]
7 passed in 2.15s
```

---

## 3. Ambiguities and how they were resolved

- **`frame(data, ...)` input schema**: The brief specifies that `frame` takes what `status` and `log` give. Because `status(store, now)` and `owner.log(store, now)` have disjoint top-level keys, `frame` accepts their flat merge `{**status, **log}` and tolerates missing optional keys (`now`, `settings`, `view`). When `now` is absent, `frame` derives it deterministically from `last_seen + quiet_for_ms` on any member (falling back to message/bus timestamps).
- **Package filter flag name**: `docs/handoff-monitor.md` section 4 specifies `--package <id>`, whereas the stub docstring in `agenthex/monitor.py` mentioned `--wp`. Resolved by supporting `--package` with `--wp` as an alias, matching `about == f"package:{id}"` or `tag` in `(str(id), f"package:{id}", f"wp:{id}")`.
- **Plan 16.2 vs. `status.py` output**: Plan 16.2 lists warnings issued, probed members, settings, and system events, while `status(store, now)` returns only an integer `"warnings"` count and omits settings and probed flags. Resolved inside `agenthex/monitor.py` by reading `owner.log(store, now)` (for warning bodies, unacknowledged probes, and system messages) and `owner.get_settings(store)` (for `--json`).
- **Coloured trailing spaces in table cells**: Right-padding the final column before wrapping in ANSI codes caused `.rstrip()` to behave differently with and without colour. Resolved by omitting right-padding on the final rendered column so `strip_ansi(color=True) == color=False` holds at every size.

---

## 4. Changes needed in files outside my boundary

None required for `agenthex/monitor.py` or `tests/test_monitor.py` to work and pass.

---

## 5. Observations on what was given

- `agenthex/store.py` (`Store.open(..., readonly=True)`, lines 216–218) constructs the SQLite URI with `f"file:{path.as_posix()}?mode=ro"` rather than `f"{path.resolve().as_uri()}?mode=ro"`. This works for ordinary paths but could misparse paths containing `#` or `?`. Left untouched per boundary rules.
- `agenthex/rules/status.py` (line 47) exposes `"warnings"` only as an integer count and does not include settings or open-probe state; worked around inside `agenthex/monitor.py` using `owner.log()` and `owner.get_settings()`.
