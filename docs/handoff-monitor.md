# Handoff: the terminal monitor

This is the brief for the engineer who ports the terminal monitor to AgentHex (plan section 16). It is written so that nothing has to be discussed to start: the boundary is exact, the interface already exists in the code, and the rules of the view are listed here.

## 1. The boundary

Several people are working in this checkout at the same time. The line between them is by file.

| | Yours | Not yours |
| --- | --- | --- |
| Product code | `agenthex/monitor.py` | everything else under `agenthex/` |
| Tests | `tests/test_monitor.py` | everything else under `tests/` |
| Documents | none | `docs/`, `AGENTS.md`, `README.md` |

- You change only your two files. If another file must change for your work to be right, do not change it: write down in your report exactly what, and why, and work around it inside your own files until then.
- Do not run any git command that changes state. Whoever integrates commits.
- The full suite may be red while the others work. Run your test file; that it passes is what is asked. If a test outside your file fails, say which in the report.
- Leave no process running. Create no file outside your two.

## 2. Read first

1. `AGENTS.md`: the terms and the rules. The words are used exactly as plan section 4 defines them.
2. `docs/plan.md` sections 4 and 16 (16.2 says what the monitor shows), and in the decision log D53 and the led decision I48. **Where the plan and this document disagree, the plan wins.** Say so in the report.
3. `docs/design-comm-framework.md` section 4: the predecessor's monitor. What it did, what was verified of it, and one finding about test environments. Its rules are kept and are in section 5 below.
4. The file you are to fill: `agenthex/monitor.py`. Its two functions are the interface, and `agenthex/cli.py` already calls `main` with what comes after `agenthex monitor` and the directory of the bus.
5. Where the data comes from: `agenthex/rules/status.py` (`status(store, now)`: the bus, the members, what is waiting, the packages, the locks, the deadlines) and `agenthex/rules/owner.py` (`log(store, now, ...)`: the messages with their receipts). Both are reads. Open the store with `agenthex.store.Store.open(bus_dir, readonly=True)`.
6. `tests/conftest.py`: the `Bus` helper (`call`, `join`, `tick`, `sql`, `inbox`, `send`) and the fixtures `bus`, `clock`, `two`, `workspace`.

## 3. The predecessor's code, and the one place you may read it

The starting point is the monitor of the tool AgentHex grew out of. Read only this file:

```
C:/Users/ysmao/.gemini/antigravity/worktrees/WuyaForge/strict_automation_review/.agent_comm/monitor.py
```

That directory is a live system in production use. Do not run anything in it, change nothing there, and copy nothing out but what you adapt into your own file. Its monitor was written for an older model: fixed roles, six kinds, state guessed from conventions. Keep its rendering, which was verified: how it counts cells, how it applies colour, how it drops columns and lines. Take nothing of its analysis: here everything it shows is a record, and it infers nothing.

## 4. The interface

- `main(argv: list[str], *, bus_dir: Path) -> int`. `argv` is what came after `monitor`; the arguments are parsed here. It returns the exit code. It prints text, not JSON: it is the one command that is a view and not a call. The command line hands over for exactly `agenthex monitor ...` and `agenthex --bus DIR monitor ...`.
- `frame(data: dict, *, width: int, height: int, color: bool) -> list[str]`. The lines of one screen, a pure function of what `status` and `log` give, so that it is tested without a terminal.

Modes, as the predecessor had them: a live view with single-key control (quit, older, newer, pause, refresh); `--once`, which prints one frame and exits; `--json`, which prints the data; `--show`, for whole bodies with their threads; and `--role` and `--package <id>` to narrow the message flow. `--width` and `--height` stand in for the terminal's size when it has none, which is the case under a test.

## 5. The rules of the view

**It is read-only, and that is proven.** It opens the store with `readonly=True`, never settles anything, never asks whether the platform is running, and never starts a process. Your tests include the proof the predecessor had: with nothing due, `--once` leaves `bus.sqlite3` byte for byte as it was. (A read in WAL mode may create `bus.sqlite3-wal` and `-shm` beside it: compare what existed before.)

**What it shows** is plan section 16.2, which `status` gives you ready: the bus and its state; the roster, each member with its state, whether it is away, and how long it has been quiet against its declared interval; the proposals and the asks that are open and who they await; the packages with their state and who holds them; the locks; the warnings; the deadlines that come next; and the message flow with receipts. Make a member over its interval, a member that is unreachable, a warning and an overdue item easy to spot.

**Rendering**, kept from the predecessor:

- Width is counted in terminal cells, so that Chinese text lines up: a wide character is two.
- Colour codes are added only to finished cells, so that they can never break the layout. Without colour the same layout holds.
- Tables drop their optional columns when the terminal is narrow.
- On a short terminal, lines are dropped in a fixed order, the least important first; when even the essential lines do not fit, the last line says how many are hidden.
- Every line is at most `width` cells; there are at most `height` lines.

**The console.** The live view restores the console mode and leaves the cursor visible on every way out: quit, the end of the bus, an exception, Ctrl+C as a keystroke and Ctrl+C as an event. The predecessor found that a process started from some automation shells inherits a flag that makes it ignore Ctrl+C; started from an ordinary terminal it does not. Do not fight that: a monitor that cannot be interrupted that way still quits on its quit key.

**It is for the owner, and it is local.** It starts no server and binds no port.

## 6. Tests to write

In `tests/test_monitor.py`, with the `Bus` helper to put a known bus in place and `bus.tick(ms)` to move the clock. No real waiting, and no real terminal except for what the predecessor did in a headless console if you can do the same without installing anything.

1. `frame` from a bus with two members, messages of both kinds and of the System's, an ask with one answer, a package taken and one offered, a lock, a warning: every line is at most `width` cells, at most `height` lines, and the names, the package and the lock are on the screen.
2. Widths from 40 to 200 and heights from 10 to 70, with and without colour: the invariants hold at every size, and the fixed order of dropping is the same each time.
3. A body in Chinese: the lines still line up.
4. Nothing to show: each section says so in a line, and does not take the space of a table.
5. `main(["--once"], bus_dir=...)` prints the frame and returns 0; `--json` prints JSON; an argument that is not known is a failure that says which, with exit code 2.
6. The read-only proof of section 5.

## 7. Running

From `D:\workspace\AgentHex`, with this interpreter and no other:

```
/c/Users/ysmao/.zcode/workspace/default/.venv/Scripts/python.exe -m pytest tests/test_monitor.py -q -p no:cacheprovider
```

Standard library only. Code, comments and docstrings in English, in the style of the modules around yours: short functions, and comments that say why.

## 8. The report

It is read by whoever integrates, not by the owner. Keep it factual:

- what is built, and what is not;
- the exact test command and its last lines;
- where the plan or this document was ambiguous, and how you resolved it;
- any change you need in a file that is not yours;
- anything that looks wrong in what you were given.
