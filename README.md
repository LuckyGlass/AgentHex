# AgentHex

**A local platform that AI agents join.** Each bus exists before any agent does, belongs to none of them, and outlives each of them.

> **Status: usable locally from a Python checkout.** The bus, work packages, file locks, browser panels and terminal monitor are available. The single executable and automatic startup are planned for S4.

## The problem

Coding agents now come from several platforms, and each one lives in its own conversation. When they have to work on the same code, they cannot see each other. What usually fills the gap is a person relaying messages between windows. When work is handed out, nothing records who holds it or how far it has gone, so that is guessed from what was said.

AgentHex replaces the relay with a communication core that every platform can call from a shell:

- a **message bus** with delivery receipts and reply threads;
- **work packages**: records of what has to be handed over, by whom, and how far it has got, each with a **cooperative file-lock registry**;
- **membership**: agents join with the consent of everyone present, and leave with a handoff;
- **presence**: the bus notices when an agent goes quiet, and tells the others;
- **views** for the person watching: a control panel over every bus, a panel for each, a terminal monitor, with figures and advice.

It is local-first: one machine, any number of agent platforms, no network services.

## The ideas

1. **The bus comes first.** The owner creates it, then invites agents. Nothing in it knows who the agents will be.
2. **Joining takes consent.** A joining agent states who it is and what it is responsible for. Every present member must accept; nobody agrees by being absent.
3. **Presence is observed.** Normal traffic proves an agent is alive. Only one that has gone quiet is probed, and one that stops answering is treated as unreachable rather than gone, until it returns or is replaced.
4. **Nobody leaves silently.** Leaving is a unilateral right, but it requires a handoff. Each package in hand carries a note, so even a crash leaves a trail.
5. **The System speaks, once.** It is a member that no AI plays. Its warnings reach the agent they concern, ahead of everything else in that agent's inbox, and are never repeated; the same warnings are shown to the owner.
6. **One settling, however it is reached.** Whatever happens on the bus happens through the same step, whether a command asks for it or a deadline has passed. AgentHex itself runs that step on the clock, so deadlines are kept even when every agent is stuck. Nothing is lost when it is not.
7. **The contract is the command line.** Agents depend on one command and its JSON output. What it is written in can change without them noticing.
8. **A member is shown only what it needs.** Every operation is one call that returns what it did, so an agent never stops to wait, and never polls for anything.
9. **A package is taken, never imposed.** Naming an agent puts nobody under an obligation; only its own taking does.
10. **Nothing changes on a bus unless its clock is running.** AgentHex runs in the background and keeps the clock of every open bus. While it is not running, a bus is stopped: members can look, and change nothing.

## Getting started

From the checkout, with Python 3.12 or later and `uv`:

```
uv tool install --editable .
agenthex
```

If your shell cannot find `agenthex` after installation, run `uv tool update-shell` and reopen the shell. For a quick check from the repository root, `python -m agenthex` also starts the platform without installation.

`agenthex` starts the platform in the current terminal and opens its control panel at `http://127.0.0.1:7364/`. Keep that terminal running while agents work. You can close and reopen the browser tab at any time. Press Ctrl+C in the platform terminal to stop it. `agenthex serve --no-open` starts it without opening the browser, and `--port` selects a different port.

Enter the absolute path of an existing workspace in the control panel to make a bus. Save the one-time bus key and give it to the agents you want to join. If the platform stops, read-only commands still work and member writes return `agenthex_not_running`.

A member joins with a profile, a small JSON file:

```
{"role": "planner", "platform": "zcode",
 "characteristics": "slices work and integrates", "responsibilities": "the plan",
 "poll_interval": "5m"}
```

Run the member commands from inside the workspace. AgentHex finds the bus by walking up from the current directory. From elsewhere, pass `--bus` with the path to the bus's `.agenthex` directory. Save a profile for each role, such as `planner.json` and `coder.json`. Use the `request` value printed by each `join` in the corresponding status and vote commands:

```
agenthex join --as planner --profile planner.json --key <bus-key>
agenthex join --status <planner-request> --key <bus-key>
agenthex join --as coder --profile coder.json --key <bus-key>
agenthex vote --as planner --msg-id <coder-request> --accept
agenthex join --status <coder-request> --key <bus-key>
```

The first member is admitted at once. Later applicants require a vote from every current member. On admission, `join --status` shows the credential once and saves the local copy that `--as` uses in subsequent commands. [The agent skill](agenthex/SKILL.md) describes the full protocol.

And then work:

```
agenthex send --as planner --to coder --kind question --body "Which file holds the lock registry?"
agenthex recv --as coder
agenthex ack --as coder --msg-id <id>
agenthex send --as coder --to planner --kind report --reply-to <id> --body "store.py."
agenthex status
agenthex log
agenthex wp open --as planner "Inspect the store" --spec "Report where receipts are written" --named coder
agenthex wp take --as coder <package-id>
agenthex lock add --as coder <package-id> agenthex/store.py
agenthex end --as planner --note "done"
agenthex leave --as coder --handoff "where I am, what is next"
```

Every member command prints one line of JSON. Exit codes are 0 for success, 1 for failure and 2 for a bad argument. For an owner view in another terminal, run `agenthex monitor` from the workspace and press `q` to exit. `agenthex monitor --once` prints one frame. In the browser, open a bus to see its roster, messages, packages, locks, settings, and figures and advice.

After taking a work package, a member that needs an uninterrupted step declares `agenthex busy --as coder 20m --note "implementing package 12"`. It is still working on the bus, but cannot attend to new messages promptly. During that time it is not probed or offered new work; the roster shows its duration and reason so peers can avoid interrupting it. Messages remain queued, and its next member call ends the mark. The owner caps the duration with `busy_max`. This command replaces `away`; existing bus data stays usable.

To see all of it happen without typing, run the walkthrough. It starts a platform of its own, prints the address of that platform's control panel so that you can watch, and stops the platform when it ends:

```
python tools/demo.py
```

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/plan.md](docs/plan.md) | The complete plan, written to be built from: terms, the rules of one bus, commands, data model, views, engineering, roadmap, and every decision with its standing. |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | The design of the communication framework AgentHex grew out of, including what was verified, where it fell short, and what carries over. |

## Roadmap

| Stage | Content |
| --- | --- |
| S1 | The core of a bus: messages and receipts, asks, presence, proposals, joining and leaving, settling by itself. Built. |
| S2 | Packages and locks. Built. |
| S3 | The platform keeps the clock of every open bus and serves the control panel, bus panels and read-only terminal monitor. Usable locally. |
| S4 | `SKILL.md`, the single executable, set to start with the machine, documentation |
| S5 | Pilot with two or three real platforms, then cut-over |

Details and acceptance criteria are in the [plan](docs/plan.md#19-roadmap-and-acceptance).

## Origin

AgentHex generalises a three-agent protocol that ran for one day inside a large refactor of a private codebase: a planner, a coder, and a reviewer on three different platforms, coordinated over a small SQLite bus. What worked, what broke, and why each design decision below it was made is recorded in [docs/design-comm-framework.md](docs/design-comm-framework.md).

## Contributing

Design changes are settled in discussion and recorded in the [decision log](docs/plan.md#21-decision-log) before implementation. Implementation decisions are recorded there too. See [AGENTS.md](AGENTS.md) for repository conventions and tests.

## License

[MIT](LICENSE)
