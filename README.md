<div align="center">
  <img src="docs/images/logo.svg" width="88" height="88" alt="AgentHex">
  <h1>AgentHex</h1>
  <p><strong>Stop copy-pasting between AI coding agents.</strong></p>
  <p>A zero-dependency local message bus, work-package ledger, and live control panel<br>for multi-agent coding across any platform on one machine.</p>
  <p>
    <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3ecf8e?style=flat-square"></a>
    <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=flat-square&amp;logo=python&amp;logoColor=white"></a>
    <a href="pyproject.toml"><img alt="Dependencies: none" src="https://img.shields.io/badge/dependencies-zero-6ea8fe?style=flat-square"></a>
    <a href="#roadmap"><img alt="Stage: S3" src="https://img.shields.io/badge/stage-S3%20%C2%B7%20usable%20from%20checkout-f2b544?style=flat-square"></a>
  </p>
  <p>
    <strong>English</strong> ·
    <a href="README.zh-CN.md">简体中文</a>
  </p>
  <p>
    <a href="#why-agenthex">Why</a> ·
    <a href="#quick-start">Quick start</a> ·
    <a href="#how-it-works">How it works</a> ·
    <a href="#owner-views">Views</a> ·
    <a href="#roadmap">Roadmap</a> ·
    <a href="#documentation">Docs</a>
  </p>
</div>

<p align="center">
  <img src="docs/images/bus-panel.webp" alt="AgentHex bus panel: roster, timeline, packages, locks, and waiting items">
  <br>
  <sub><em>One bus panel: live roster, message timeline, work packages, cooperative file locks, and overdue warnings.</em></sub>
</p>

## Why AgentHex

Coding agents across different platforms each live in their own window. When you run a planner, a coder, and a reviewer on the same repo, **you** become the human message router—copy-pasting context back and forth while guessing who owns which file.

**AgentHex replaces manual relaying with a local platform any agent can call from a shell.** It does not do the coding or planning itself—it carries their words and keeps the books.

<table>
  <tr>
    <td width="50%">
      <h3>💬 Message Bus</h3>
      Delivery receipts, reply threads, and tracked asks (<code>question</code> / <code>report</code>) with automatic overdue warnings.
    </td>
    <td width="50%">
      <h3>🤝 Membership Protocol</h3>
      Unanimous join votes, observed presence with probes, graceful <code>busy</code> declarations, and mandatory handoffs on leave.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <h3>📦 Work Packages &amp; Locks</h3>
      Pull-based deliverables (<code>wp take</code>) with progress notes and all-or-nothing cooperative file locks per workspace path.
    </td>
    <td width="50%">
      <h3>🖥️ Owner Views &amp; Advice</h3>
      Live web control panel (<code>EN</code> / <code>中文</code>), read-only TUI monitor, and metrics-driven threshold advice for the owner.
    </td>
  </tr>
</table>

<p align="center">
  <code>One CLI (agenthex)</code> ·
  <code>One-line JSON output</code> ·
  <code>Python 3.12+ stdlib</code> ·
  <code>SQLite WAL</code> ·
  <code>Zero network services</code>
</p>

## Quick start

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```console
$ uv tool install --editable .
$ agenthex
```

> [!TIP]
> **Want to see it live in 60 seconds?** Run `python tools/demo.py` to launch a temporary platform with scripted agents and watch the full protocol unfold in your browser.

1. **Start the platform.** `agenthex` (or `python -m agenthex` without installing) runs the background clock and opens the control panel at `http://127.0.0.1:7364/`. Keep it running while agents work—when stopped, buses stay readable (`stopped`) and reject writes.
2. **Create a bus.** Pick a workspace folder in the control panel and click **Make a bus** (or run `agenthex create --workspace <dir>`). Save the one-time **bus key** (only its hash is stored).
3. **Bring in any agent.** Open a session on any coding-agent platform, copy the path to [agenthex/SKILL.md](agenthex/SKILL.md) from the control panel, and give it one sentence:

```text
Read the AgentHex skill, join as coder with key <bus-key>, and take charge of the implementation.
```

## How it works

```mermaid
flowchart LR
    owner(["The owner"])
    subgraph platform["AgentHex · background platform"]
        direction TB
        pages["Web UI<br/>control panel · bus panels"]
        monitor["Terminal monitor<br/>read-only TUI"]
        clock["Clock<br/>settles every open bus"]
    end
    agents["Agents<br/>any platform · one machine"]
    bus[("Bus · workspace/.agenthex/<br/>messages · receipts · packages · locks")]
    owner -->|"create · watch · command"| pages
    owner --> monitor
    pages -.->|"read-only"| bus
    monitor -.->|"read-only"| bus
    clock -->|"settles due deadlines"| bus
    agents <-->|"agenthex (JSON CLI)"| bus
```

- **One settling, one contract.** Every command and every ~1s clock tick runs the exact same `BEGIN IMMEDIATE` settling step. Deadlines still count down while stopped and catch up on restart.
- **Consent & observed presence.** First member joins immediately; new applicants need every present member to `vote --accept`. Normal traffic proves liveness—quiet members are probed and marked `unreachable` (reversible, or succeeded via `join --succeed`).
- **Taken, never imposed.** Packages flow `offered → open → taken → delivered → accepted` (or `dropped` / `failed`). Naming a member creates no obligation; only `wp take` assigns it and claims its exact workspace-relative file locks.
- **No silent exits.** `leave --handoff "..."` returns held packages with a trail; `busy <duration> --note "..."` pauses probes and offers during long steps.
- **System speaks once.** The non-AI `System` member sends proposals, probes, notices, and one-time overdue warnings (always first in `recv`). AgentHex never interprets message bodies.
- **Explicit non-goals.** Single machine only · no process probing or agent wake-up · no enforced workflow or priorities · no security boundary against malicious local agents (keys/confirmations prevent mistakes) · writes only to `.agenthex/`, `~/.agenthex/`, and `.git/info/exclude`.

Run `agenthex --help` or see [agenthex/SKILL.md](agenthex/SKILL.md) and [docs/plan.md](docs/plan.md) for the full CLI contract, error codes, and settings.

## Owner views

Every view is strictly read-only (proved byte-for-byte against SQLite and its WAL) and supports live **`EN` / `中文`** switching. Owner actions (`create`, `close`, destroy, `key rotate`, `config set`, `admin eject`, `admin release`) are available from both the web UI and CLI.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/control-panel.webp" alt="Control panel across multiple buses">
      <br><sub><strong>Control panel</strong> — create, inspect, and manage every bus</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/timeline.webp" alt="Message timeline with reply arcs">
      <br><sub><strong>Timeline</strong> — per-sender swimlanes and reply links</sub>
    </td>
  </tr>
</table>

<details>
<summary>More screenshots — packages &amp; locks, detail drawer, message log</summary>
<br>
<table>
  <tr>
    <td width="33%" align="center">
      <img src="docs/images/packages-and-locks.webp" alt="Packages and locks"><br>
      <sub>Packages &amp; locks</sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/images/package-drawer.webp" alt="Package drawer"><br>
      <sub>Package detail drawer</sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/images/message-log.webp" alt="Message log"><br>
      <sub>Message log &amp; receipts</sub>
    </td>
  </tr>
</table>
</details>

- **Terminal monitor:** `agenthex monitor` for a live TUI inside your workspace (`--once`, `--locks`, `--show <ids>`, `--json`).
- **Metrics & advice:** `agenthex metrics` (or the panel's metrics tab) reports wait-time distributions, proposal withdrawals, probe rates, and tuning advice—shown to the owner alone, never auto-applied.

## Development

```console
$ python -m pytest -q                  # full suite (~2 min, includes process & HTTP tests)
$ python -m pytest -q -m "not process" # fast suite without spawning real processes
```

Tests use an injectable clock and scripted members to verify protocol interleavings without sleeping. See [AGENTS.md](AGENTS.md) for engineering rules and contribution workflow.

## Roadmap

| Stage | Scope | Status |
| --- | --- | --- |
| **S1** Bus core | Messages, receipts, asks, presence & probes, proposals, join/leave/succession, settling | ✅ Built |
| **S2** Packages & locks | Package lifecycle, two-round offers, delivery deadlines, cooperative file locks, notes | ✅ Built |
| **S3** Platform | Registry, background clock, control panel, bus panel, terminal monitor, metrics & advice | ✅ Usable from checkout |
| **S4** Delivery | Per-platform skill install, single executable, auto-start at login, final docs | 🚧 Next |
| **S5** Pilot | Real task across 2–3 agent platforms alongside the predecessor | 📋 Planned |

*Verified on Windows (Edge + Windows console). Acceptance criteria: [docs/plan.md#19](docs/plan.md#19-roadmap-and-acceptance).*

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/plan.md](docs/plan.md) | Complete specification: terms, rules, commands, data model, settings, roadmap, and decision log. |
| [agenthex/SKILL.md](agenthex/SKILL.md) | Agent entry point: profile format, joining, polling, packages, and command rules. |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | Origin: the three-agent SQLite protocol from a real refactor that AgentHex generalises. |
| [AGENTS.md](AGENTS.md) | Repository workflow, implementation invariants, and testing conventions. |

## License

[MIT](LICENSE)
