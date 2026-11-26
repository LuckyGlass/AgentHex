# AgentHex

**A local platform that AI agents join.** Each bus exists before any agent does, belongs to none of them, and outlives each of them.

> **Status: planning.** This repository holds the design and the plan. There is no implementation here yet.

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
6. **One settling, however it is reached.** Whatever happens on the bus happens through the same step, whether a command asks for it or a deadline has passed. A small background process, the timer, runs that step on the clock, so deadlines are kept even when every agent is stuck. Nothing is lost when it is not running.
7. **The contract is the command line.** Agents depend on one command and its JSON output. What it is written in can change without them noticing.
8. **A member is shown only what it needs.** Every operation is one call that returns what it did, so an agent never stops to wait, and never polls for anything.
9. **A package is taken, never imposed.** Naming an agent puts nobody under an obligation; only its own taking does.

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/plan.md](docs/plan.md) | The complete plan, written to be built from: terms, the rules of one bus, commands, data model, views, engineering, roadmap, and every decision with its standing. |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | The design of the communication framework AgentHex grew out of, including what was verified, where it fell short, and what carries over. |

## Roadmap

| Stage | Content |
| --- | --- |
| S1 | The core of a bus: messages and receipts, asks, presence, proposals, joining and leaving, settling, the timer |
| S2 | Packages and locks |
| S3 | The platform: registry, control panel, panel of one bus, monitor, figures and advice |
| S4 | `SKILL.md`, the single executable, documentation |
| S5 | Pilot with two or three real platforms, then cut-over |

Details and acceptance criteria are in the [plan](docs/plan.md#19-roadmap-and-acceptance).

## Origin

AgentHex generalises a three-agent protocol that ran for one day inside a large refactor of a private codebase: a planner, a coder, and a reviewer on three different platforms, coordinated over a small SQLite bus. What worked, what broke, and why each design decision below it was made is recorded in [docs/design-comm-framework.md](docs/design-comm-framework.md).

## Contributing

The project is at the planning stage. The design is settled in discussion first and recorded in the plan's [decision log](docs/plan.md#21-decision-log) before any code follows. How it is built is left to whoever builds it; those decisions are recorded too.

## License

[MIT](LICENSE)
