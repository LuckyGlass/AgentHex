# AGENTS.md

Guidance for AI agents working on AgentHex. Read this first, then the documents below.

## What the project is

AgentHex is a local platform that AI coding agents join in order to work together. For the agents it is a message bus with delivery receipts and reply threads, a membership protocol (joining by consent, presence that is observed, leaving with a handoff), work packages with a cooperative file-lock registry. For the owner it is a control panel over every bus, a panel for each bus, and figures and advice on how the buses are used. Several agent platforms, one machine, no network services. AgentHex runs in the background and keeps the clock of every open bus; while it is not running, a bus is `stopped` and members can change nothing on it.

It does not do the work. Planning, implementing and reviewing stay with the agents. AgentHex carries their words and keeps the books.

**Status: S1 and S2 are built, and the S3 platform is usable from a Python checkout.** This includes the browser panels, terminal monitor, registry and clock. See the plan for delivery and pilot work and the figures still to add.

## Documents

| Document | Read it for |
| --- | --- |
| `docs/plan.md` | The specification, written to be built from: terms, the rules of one bus, the commands, the data model, the views, engineering, the roadmap, and every decision with its standing. Section 1 explains how to read it. |
| `docs/design-comm-framework.md` | The predecessor the design grew out of: what it was, what was verified, where it fell short, what carries over. |
| `README.md` | The public summary. |

When this file and `docs/plan.md` disagree, the plan wins and this file should be fixed.

## How work proceeds here

1. **Macro design is the owner's; how it is built is yours.** What AgentHex is and does is settled in discussion with the owner. How it is built is left to whoever builds it (D61). Take a question to the owner only when it changes what the owner or a member would see, or when it asks for a trade the owner should weigh. Decide the rest yourself, record it in the plan as a led decision, and move on.
2. **Record every decision.** A decision settled with the owner goes into the plan's decision log (section 21.1) before any code follows. A decision taken on delegation goes into its list of led decisions (section 21.2). When a change alters behaviour, a command, a table or a setting, update `docs/plan.md` in the same change; when it alters what the project is, update `README.md` too.
3. **Respect the standing of each rule.** A **D** rule was agreed with the owner: do not overturn it; if it looks wrong, raise it. A **P** rule is a default not yet confirmed (section 22): build on it, never overturn it silently. An **I** rule was led: build on it, and the owner may overturn it.
4. **Build in stage order.** S1 the core of a bus, S2 packages and locks, S3 the platform, S4 delivery, S5 pilot. Each stage is accepted by the criterion in plan section 19.
5. **Work on a branch** when the change is larger than a fix to the documents. Commit or push only when the owner asks.

## The code, and running it

The bus core lives in `agenthex/` and its rules in `agenthex/rules/`. `platform.py` runs the clock and serves `web/`. `registry.py`, `monitor.py` and `metrics.py` provide the registry, terminal view and figures. Tests are in `tests/`, and `tools/` holds the walkthrough and timer experiment. Plan section 18.1 gives the layout.

The project is installed editable into `C:\Users\ysmao\.zcode\workspace\default\.venv\Scripts\python.exe`. From another interpreter: `uv pip install --python <python> -e .` in the checkout.

- `python -m pytest -q` runs the whole suite, including local HTTP tests and a real `agenthex timer` process. `-m "not process"` skips the process test.
- `python tools\demo.py` — the walkthrough on a real clock, about a minute; `--workspace DIR` keeps the bus it makes.
- `python tools\timer_experiment.py spawn|check|stop --dir DIR` — whether a process started inside an agent's call outlives it (plan section 6.4).

## Rules the implementation must keep

These come from the plan. They are the things most easily broken by a well-meant change.

**Stage.** The plan assigns acceptance criteria to each stage. S4 covers delivery and automatic startup, and S5 covers the cross-platform pilot.

- **Use the terms of plan section 4 exactly.** In particular: **AgentHex** is the software, the **System** is a member that no AI plays and that sends every system message, the **timer** is the part of AgentHex that settles every open bus on the clock, **stopped** is what a bus is while AgentHex is not running, and the **bus** is the channel.
- **The contract is the command line.** Agents depend on `agenthex` and its UTF-8 JSON output. Members get exit code 0 for success, 1 for failure and 2 for bad arguments. A failure prints `{"ok": false, "error": {...}}`. The terminal monitor is an owner view with text output by default.
- **One settling, however it is reached.** State changes go through events. A write settles what is due at its start in a `BEGIN IMMEDIATE` transaction, then performs the operation in the same transaction. The clock runs the same settling. SQLite uses WAL mode.
- **AgentHex keeps the clock of every open bus.** `agenthex` or `agenthex serve` runs the platform. Deadlines count down while the platform is stopped and are settled on restart. No view ever triggers a settling.
- **A stopped bus takes no write from a member.** While AgentHex is stopped, member and applicant writes fail with `agenthex_not_running`. Read-only commands still work, and `recv` becomes a pure look. `stopped` is derived from the platform's availability.
- **No member call starts a process to keep time.** On ZCode a process started inside an agent's call is ended with the call (plan section 6.4). Keep time from the platform started by the owner.
- **Nothing about the agents is written down in advance.** Roles, kinds in use, and who is present are runtime state or configuration, never tuples in the source.
- **Identity is a credential.** Every call by a member is attributed to an admission. The bus key and the member credentials are stored hashed and shown once.
- **AgentHex never interprets the body of a message.** When it needs a fact, it is told in a command or a structured field. A state is never guessed from words.
- **A member is shown only what it needs to act.** The fields that only AgentHex uses stay out of what `recv` returns. Nothing is added to a member's input that it did not need.
- **System messages come first, and each costs the receiving agent a turn.** `recv` returns warnings, then other system messages, then ordinary mail. A warning is issued once. The views (S3) display what the System has issued and infer nothing.
- **A proposal needs every member on the bus when it was made (S1).** The votes that count are fixed then, and a member that is unreachable still owes its vote. A member that leaves, is replaced or is ejected no longer counts, and a proposal that waited only for it passes at once (I34, I35). Nobody agrees by being absent; a missing vote waits; only the hard deadline withdraws a proposal.
- **Presence is observed (S1).** Traffic refreshes last seen; only a quiet member is probed; an unanswered probe means unreachable, which is reversible. An unreachable member's packages and locks are not touched (packages and locks are S2).
- **Busy means working (D69).** Before a long step on a package, declare `busy` with a duration and reason. This suspends probes and new work offers while peers can see to avoid interruptions; messages still queue. It is not a temporary departure, does not extend a delivery deadline, and ends on the next member call. Use `leave --handoff` when ending a session.
- **A package is taken, never imposed.** Naming a member puts nobody under an obligation. Only the member's own `take` makes it the assignee. A package has no priority.
- **Every operation is one call that returns what it did.** A member never has to stop and wait after asking for something, and never polls for anything.
- **Leaving is a right; leaving silently is not.** Leave takes effect at once, with a required handoff.
- **Removal belongs to the owner.** Agents have no way to remove one another or to force a lock off a package. `admin eject` and `admin release` ask for a confirmation and record a reason.
- **Locks are cooperative records, not enforcement.** Every lock belongs to a package. Exact paths only, taken from the workspace root, case-folded keys, all or nothing.
- **Views never settle.** They leave the store and registry unchanged and take no write lock. The only writes made from a view are the owner's commands, each one write of its own. The pages bind to loopback only, accept only their own `Host` header and send no cross-origin headers.
- **Advice goes to the owner alone,** in the bus panel. AgentHex changes no setting on its own.
- **Thresholds are settings, not code (S1),** and a setting belongs to one thing. Anything that cannot be known before real use belongs in the bus configuration, changeable by the owner only and announced on change.
- **AgentHex writes in three places only.** The bus directory, a git repository's `exclude` file and AgentHex's own registry directory under the user's home directory (D60).

## Conventions

- **Language.** Documents, code, comments and commit messages are in English. Conversation with the owner is in Chinese.
- **Tests** follow plan section 18.3. Use an injectable clock, scripted members for protocol interleavings and read-only proofs for the views. Verify the monitor in a real console and the panel in a real browser.
- **Never commit the bus directory.** `.agenthex/` is in `.gitignore`, and making a bus inside a git repository also adds it to `.git/info/exclude`.
- **Line endings** are set in `.gitattributes`: LF for source and documents, CRLF for Windows batch files.

## The predecessor's code

The predecessor is the starting material for AgentHex, not something to move out as it is. `docs/plan.md` is the specification, and most of it does not exist in that code: membership, credentials, presence, probes, warnings, settling, configuration, packages and succession are all new. Keep from the predecessor what `docs/design-comm-framework.md` lists as carried over (sections 2.4 and 8); build the rest against the plan. Where the two conflict, the plan wins.

None of the predecessor is in this repository yet. It lives in a private codebase and is **still in production use** there:

```
C:/Users/ysmao/.gemini/antigravity/worktrees/WuyaForge/strict_automation_review/
  .agent_comm/bus.py        the bus and the lock registry
  .agent_comm/monitor.py    the terminal monitor
  .agent_comm/panel.py      the web panel server
  .agent_comm/panel.html    the panel page
  .agents/skills/tri-agent-comm/SKILL.md   the protocol the agents follow
```

- **Treat that directory as read-only.** Never edit, move or delete anything in it, and never run one of its commands: `bus.sqlite3` there is a live bus with agents working on it. Copy what is needed out; read the files, nothing more.
- **Copy only the five files above.** The rest of `.agent_comm/` is state and material from the private project (the database, review snapshots, audit notes) and does not belong here.
- **Expect it to drift.** It is uncommitted and may still change while the owner uses it. When starting work that depends on it, compare the copy in this repository with the original first.
- `SKILL.md` describes the private project's three-role workflow and its file names. It is the source for the generic `SKILL.md` of plan section 17, not something to copy verbatim.
- `docs/design-comm-framework.md` describes this code as it was on 2026-11-24, and the design it was part of. Where the code and that document differ, the code is what ran; where that document and the plan differ, the plan is what is being built; tell the owner about either.
