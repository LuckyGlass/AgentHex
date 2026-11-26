# The existing communication framework: key design

Status: implemented on 2026-11-24 and in use since then, as uncommitted scripts inside one worktree of a private codebase. No code from it is in this repository. This document records the design so that AgentHex can keep what worked and change what did not. The plan that follows from it is [plan.md](plan.md).

## 1. What it is

| Part | Size | Role |
| --- | --- | --- |
| `bus.py` | about 590 lines | the message bus and the file-lock registry, as one command |
| `SKILL.md` | about 110 lines | the protocol the agents follow |
| `monitor.py` | about 1260 lines | read-only terminal monitor |
| `panel.py`, `panel.html` | about 280 and 920 lines | read-only web panel |

All of it is Python 3.13 from the standard library alone. The panel page is plain HTML, CSS and JavaScript with no external resources. The bus stores everything in one SQLite database in WAL mode. The whole framework sits in a single untracked directory inside a worktree and runs with the host project's virtual environment.

For one day it coordinated three roles on three platforms: a planner (`ag-manager`, on Antigravity), a coder and a reviewer (`sol-coder` and `sol-reviewer`, two Codex sessions). A fourth role (`prism`, on ZCode) was added later as a free agent outside the three-party consensus.

## 2. The bus

### 2.1 Storage

| Table | Content |
| --- | --- |
| `messages` | `msg_id`, UTC creation time, `sender`, `to_spec` as typed, `wp_id` (a free tag), `reply_to`, `kind`, `body` |
| `msg_recipients` | one row per (message, role), expanded when the message is sent |
| `acks` | one row per (message, role): who acknowledged when, with an optional note |
| `file_locks` | case-folded path key, display path, `wp_id`, owner, claim time |

### 2.2 Commands

| Command | Semantics |
| --- | --- |
| `send` | `--from`, `--to role[,role] or all`, `--wp`, `--reply-to`, `--kind`, `--body` or `--stdin`. `all` expands, at send time, into every other role. The message replied to must exist. |
| `recv` | the messages addressed to a role that it has not acknowledged, oldest first. Read-only: it never acknowledges anything. `--wait` polls; `--after` only filters. |
| `ack` | records that a role received one message. Idempotent. Refused for anyone who is not a recipient. |
| `log` | the whole log with acknowledgements; filters by package tag, starting id and limit. |
| `lock claim` | claims exact paths for one role and one package. Atomic over several paths. |
| `lock release` | releases by path or all at once, after checking both owner and package. |
| `lock list` | the current locks. |

Kinds are fixed: `dispatch`, `question`, `status`, `review`, `done`, `decision`. There is deliberately no `ack` kind; an acknowledgement is a receipt, never a message.

### 2.3 Lock rules

- Paths must be exact: `*`, `?` and `[` are refused.
- A path is canonicalised against the worktree root. It may not escape with `..`, may not pass through a link that leaves the root, and may not be the root itself.
- Keys are case-folded, so two spellings of one path cannot both be locked on Windows.
- A conflicting claim fails as a whole and lists every conflict.
- Locks are cooperative records, not enforcement. They say that a path is taken; they stop nobody. They never expire; a stale lock needs an explicit handoff.

### 2.4 Properties worth keeping

- **The log is append-only, and receipts are stored apart from content.** Transport state and business state are different records, which is what lets a viewer say "received but not answered".
- **Recipients are stored expanded when the message is sent.** Later role changes never rewrite history.
- **Each command is one process and one transaction.** Nothing runs in the background, so there is nothing to start, supervise or recover.
- **Errors are data.** Every command prints UTF-8 JSON; a failure exits non-zero with `{"ok": false, "error": {...}}`.

### 2.5 What is fixed in the source

- The set of roles is a tuple in `bus.py`. So is the set of kinds.
- A role is whatever string is passed on the command line. Nothing checks who is behind it.

## 3. The protocol

The protocol is a skill document, not code. Its main rules:

| Topic | Rule |
| --- | --- |
| Roles | the planner approves manifests, slices work packages and integrates; the coder implements only inside paths it has locked; the reviewer audits and never edits an implementation |
| Work package | spec written down, paths locked, dispatch, implementation, one bundled `done`, independent review, locks released after a pass |
| Cadence | coarse. Business messages only for blockers, interface changes and delivery; an acknowledgement gets no reply |
| Exit | nobody leaves the communication until all three roles explicitly consent to the same exit proposal. A timeout, a silence or an acknowledgement never counts as consent. |
| Hygiene | the bus directory and the working notes are never committed |

Each platform wakes differently, and the document says how:

- **Antigravity** keeps a background `recv --wait 300` armed before ending a turn. A message arriving makes the session resume.
- **Codex** has no such wake-up once a turn ends, so its agents loop over bounded `recv --wait 45` calls between work steps.

## 4. The monitor

### 4.1 One read-only snapshot

Each refresh opens the database read-only, with writes forbidden on the connection, and reads everything in a single transaction. So one frame is always a consistent view. Message bodies are loaded only for the messages on screen.

### 4.2 State is derived from the log

| Derived notion | Definition |
| --- | --- |
| Unreceived mail | addressed to a role, not acknowledged by it |
| Open question | a `question` that nobody has replied to |
| Delivery awaiting review | a `done` from the role that holds the package's locks, with no later `review` by anyone else in that package or in direct reply to it |
| Exit round | the first `decision` whose tag starts with `EXIT`; later decisions replying to it show who has stated a position, not what the position is |
| Agent state | inbox, open question, idle, or never seen; graded red, amber, quiet or active |

### 4.3 Rendering

- Width is counted in terminal cells, so Chinese text lines up.
- Colour codes are added only to finished cells, so they can never break the layout.
- Tables drop their optional columns when the terminal is narrow.
- On a short terminal, lines are dropped in a fixed order: gaps, package rows beyond the first four, lock rows, message rows, the first four package rows, alerts, column titles. When even the essential lines do not fit, the last row says how many are hidden.

### 4.4 Modes

A live view with single-key control (quit, older, newer, pause, refresh), plus `--once`, `--json`, `--locks` and `--show` for full bodies with their threads. `--wp` and `--role` narrow the message flow.

## 5. The panel

### 5.1 Server

- Listens on the loopback address only, and accepts only its own `Host` header. A page on another site that pointed its own name at the loopback address could not read the bus.
- Sends no cross-origin headers and a strict content policy; the page makes no request to any other origin.
- Serves four things: the page, a status feed, the lock list and message threads. `GET` only.
- On Windows it binds exclusively, so a second panel on the same port fails with a clear message instead of splitting requests.
- Imports the monitor for its analysis, and reads the page from disk on every request, so a page edit needs only a browser reload.

### 5.2 Page

- One DOM node per message, member and lock, updated in place at every refresh. Expanded messages, selection and scroll position survive polling.
- All text is inserted as text, never as markup, so nothing a message contains can be rendered as code.
- A timeline with one lane per role: one dot per message, coloured by kind, hollow while not everyone has received it, curved links for replies.
- Filters by role, package, kind and text; paging; a drawer showing a message with its parent and replies.

## 6. What was verified

| Property | How | Result |
| --- | --- | --- |
| The viewers never write to the bus | An isolated copy of the database, with a writer connected and uncheckpointed data in the write-ahead log. Every monitor mode and 191 panel requests ran against it. | Database and log byte-identical afterwards. The only file that changes is the shared-memory index, and only its header, refreshed by whichever reader comes first after a write. The bus's own read commands do exactly the same. |
| Monitor logic and layout | Scenario tests with an injectable clock, and widths from 40 to 200 columns with and without colour. | 842 assertions passed. |
| Panel HTTP contract | Every route, wrong parameters, a foreign `Host` header, a write method, a second server on the same port. | 54 checks passed. |
| Terminal in a real console | A headless console started in the classic console mode and driven with real keypresses. | Pause, paging, colours and fit verified in 70-row and 10-row consoles. Six exit paths, two interpreters each with quit, Ctrl+C as a keystroke and Ctrl+C as an event, all restore the console mode and leave the cursor visible. |
| Panel in a real browser | Filters, paging, the thread drawer, locks, pause and timeline range clicked through; window resized from 900 to 1520 pixels. | No script errors and no overflow at any width. |

Not verified:

- The panel was seen only in ZCode's built-in browser. Other browsers and the light theme were not tried.
- Starting the panel without `--no-open`, which opens the system browser, was never run.
- The monitor was not run in a real console window, only through the headless console.
- Key handling on Linux and macOS is written but was never executed.

One finding about test environments: processes started from some automation shells inherit a flag that makes them ignore Ctrl+C. A monitor started from such a shell does not react to it. A monitor started from an ordinary interactive shell does.

## 7. Where it fell short

Each of these was observed during the day, not imagined.

1. **Roles were fixed in the source.** Adding a role meant editing `bus.py`, which changed a hash that a reviewer had already accepted, and left a stale sentence in the protocol: "`all` expands to the other two roles".
2. **A role was only a name.** Two sessions ended up acting under the same role name, and nothing could tell them apart.
3. **There was no membership.** Nothing recorded who was present, what each one was responsible for, or who had agreed to what.
4. **Silence was ambiguous.** A reviewer quiet for twenty minutes could be deep in a review or gone. The viewer could flag overdue mail; the agents could not act on it.
5. **The system never spoke.** Every alert existed only in the viewer, computed after the fact for the owner. No agent ever saw one.
6. **State was guessed from conventions.** An exit round was recognised by a tag prefix; "awaiting review" by who held the locks. Both are heuristics.
7. **There was no way out but consensus, and no handoff.** A session that crashed left its locks behind with no trail of what it was doing.
8. **It depended on the host project.** It lived inside a worktree and ran with that project's environment.

## 8. What carries over into AgentHex

| Concern | Current framework | AgentHex |
| --- | --- | --- |
| Bus, receipts, threads, locks, read-only viewers | as designed here | kept |
| Roles | fixed in the source | membership created at run time |
| Identity | a name on the command line | a credential issued at admission |
| Admission | none | consent of every present member |
| Presence | inferred from the last message | observed, with a probe only for a quiet member |
| Leaving | exit by consensus only | a unilateral leave with a handoff; the session ends by consent |
| Warnings | computed in the viewer, for the owner | issued by the system and delivered to the agents first |
| State | inferred from conventions | explicit records with deadlines |
| Locks | owner and package tag | also a purpose; passed on to a successor |
| Setup | inside a worktree, with the project's environment | one executable on `PATH`, a bus directory per workspace |

## 9. Notes for anyone still running it

The framework is started with the host project's Python: `bus.py` for the bus, `monitor.py` for the terminal view, `panel.py --no-open --port N` for the web panel. The page is then at `http://127.0.0.1:N/`.

The scaffolding used for the verification in section 6 was temporary and has been deleted. Section 6 describes each check closely enough to rebuild it.
