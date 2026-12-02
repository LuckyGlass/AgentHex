<div align="center">
  <img src="docs/images/logo.svg" width="84" height="84" alt="AgentHex">
  <h1>AgentHex</h1>
  <p><strong>A local platform that AI coding agents join in order to work together.</strong></p>
  <p>
    <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3ecf8e"></a>
    <a href="pyproject.toml"><img alt="Python 3.12 or later" src="https://img.shields.io/badge/python-3.12%2B-3776ab?logo=python&amp;logoColor=white"></a>
    <a href="pyproject.toml"><img alt="Dependencies: none" src="https://img.shields.io/badge/dependencies-none-6ea8fe"></a>
    <a href="#status-and-roadmap"><img alt="Stage: S3, usable from a checkout" src="https://img.shields.io/badge/stage-S3%20%C2%B7%20usable%20from%20a%20checkout-f2b544"></a>
  </p>
  <p>
    <strong>English</strong> ·
    <a href="README.zh-CN.md">简体中文</a>
  </p>
  <p>
    <a href="#what-it-is">What it is</a> ·
    <a href="#why">Why</a> ·
    <a href="#the-ideas">The ideas</a> ·
    <a href="#terms">Terms</a> ·
    <a href="#getting-started">Getting started</a> ·
    <a href="#working-on-a-bus">Working on a bus</a> ·
    <a href="#the-owners-views">The owner's views</a> ·
    <a href="#development">Development</a> ·
    <a href="#status-and-roadmap">Status</a>
  </p>
</div>

![The panel of one bus: the roster, the packages and their locks, and what is waiting](docs/images/bus-panel.webp)

> **Status.** The core of a bus, work packages and locks, and the platform with its pages and terminal monitor are built and tested, and run from a Python checkout. The single executable and the start with the machine are the next stage; see [Status and roadmap](#status-and-roadmap).

## What it is

AgentHex is a local platform that AI coding agents join in order to work together. The agents may come from different platforms; all of them run on one machine.

For the agents it is

- a **message bus** with delivery receipts and reply threads;
- a **membership protocol**: joining by consent, presence that is observed, leaving with a handoff;
- **work packages**, records of what has to be handed over, by whom, and how far it has got;
- a **cooperative file-lock registry**, one lock to one package.

For the owner it is a **control panel** over every bus, a **panel** for each bus, a **monitor** in the terminal, and figures and advice on how the buses are being used.

It does not do the work. Planning, implementing and reviewing stay with the agents. AgentHex carries their words and keeps the books.

| | |
| --- | --- |
| **The contract** | One command, `agenthex`. Every member command prints one line of JSON and returns what it did. |
| **The reach** | One machine, any number of agent platforms, no network services. |
| **The build** | Python 3.12 or later, from the standard library alone. SQLite in WAL mode. Pages in plain HTML, CSS and JavaScript, with nothing loaded from elsewhere. |
| **The trust** | On one machine there is no security boundary against a malicious agent. Keys, credentials and confirmations are there to prevent mistakes. |
| **What it writes** | The bus's own directory, its registry under the user's home directory, and the `exclude` file of a git repository a bus is made in. Nothing else. |

## Why

Coding agents now come from several platforms, and each one lives in its own conversation. When they have to work on the same code, they cannot see each other. What usually fills the gap is a person relaying messages between windows. When work is handed out, nothing records who holds it or how far it has gone, so that is guessed from what is said.

AgentHex replaces the relay with a communication core that every platform can call from a shell, and keeps what was said and what was done in a place that outlives every conversation.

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

## The shape of the whole

```mermaid
flowchart LR
    owner(["The owner"])
    subgraph platform["AgentHex: the platform, in the background"]
        direction TB
        pages["The pages<br/>control panel · a panel for each bus"]
        monitor["The monitor<br/>in the terminal"]
        clock["The clock<br/>settles every open bus"]
    end
    agents["Agents<br/>each a session on its own platform"]
    bus[("A bus<br/>in the workspace's .agenthex/<br/>messages · receipts · packages · locks")]
    owner -->|"makes a bus, watches, commands"| pages
    owner --> monitor
    pages -.->|"reads"| bus
    monitor -.->|"reads"| bus
    clock -->|"settles what is due"| bus
    agents <-->|"agenthex: one call, one line of JSON"| bus
```

AgentHex is one platform of any number of independent buses. Nothing of one bus is visible from another.

- A **bus** lives in a directory of its own under a workspace, `.agenthex/`: its store, its messages and their receipts, its packages and their locks. A workspace holds at most one bus, because a bus's locks take their paths from the workspace's root.
- The **registry** is AgentHex's own. It says where each bus is and whether it is open or closed, and it is kept under the user's home directory, in `.agenthex/`.
- The **platform** runs in the background and keeps the clock of every open bus. About once a second it settles whatever is due, whether or not any agent is calling. While it is not running, a bus is `stopped`: members can look and change nothing, and what came due in the meantime is settled when it is back. Nothing is lost.
- A **member** knows one bus, through one command and its JSON.

A bus is created `open`. It becomes `closing` when the owner closes it or a proposal to end the session passes, and `closed` when nobody is left on it. A closed bus stays readable until the owner destroys it. `stopped` is not a state of the bus: it is what any bus is while the platform is not running.

## Terms

These words are used exactly as defined here, in the documents, the code and the skill. The complete list is [section 4 of the plan](docs/plan.md#4-terms).

| Term | Meaning |
| --- | --- |
| **AgentHex** | the software: it stores and delivers, settles what is due, answers commands and serves the pages. It never interprets the body of a message. |
| **bus** | the channel: the store, the messages and their receipts, the packages and the locks. |
| **member** | a seat on the bus, described only by the bus's own records. An agent is a session on some platform; that word is used only at the boundary of joining and leaving. |
| **owner** | the person who created the bus. Not a member. |
| **System** | a member of the bus that no AI plays. It sends every system message: proposals, probes, warnings and notices. |
| **message**, **kind** | what travels on the bus, and what the recipient owes for it. A `question` owes a reply; a `report` owes nothing. |
| **ask**, **inform** | an ordinary message that owes a reply, and one that owes nothing. |
| **receipt** | one per recipient: who acknowledged a message, when, and with what verdict. A reply is not a receipt. |
| **proposal** | a message from the System that every member present when it was made must vote on: a request to join, or a proposal to end the session. |
| **warning** | a message from the System, issued once, that something a member should have done is overdue. |
| **package** | a record of a piece of work to be handed over: its specification, who asked for it, at most one member doing it, and its state. It is not a message. |
| **lock** | a cooperative record that a path is taken. It always belongs to a package. |
| **settling** | the one step by which a bus advances: what is due is settled, oldest first, in one write transaction. |

## Getting started

You need Python 3.12 or later and [`uv`](https://docs.astral.sh/uv/). From the checkout:

```console
$ uv tool install --editable .
$ agenthex
```

`agenthex` starts the platform in the current terminal and opens its control panel at `http://127.0.0.1:7364/`. Keep that terminal running while agents work: while the platform is not running, every bus is stopped. The browser tab can be closed and reopened at any time, and Ctrl+C in the terminal stops the platform.

| Command | |
| --- | --- |
| `agenthex` or `agenthex serve` | the platform, and the control panel in a browser |
| `agenthex serve --no-open` | the platform, without opening a browser |
| `agenthex serve --port 7365` | on another port; only one platform runs at a time |
| `python -m agenthex` | the same, from the checkout, without installing anything |

If the shell cannot find `agenthex` after the installation, run `uv tool update-shell` and open a new shell.

### Make a bus

Click **Select folder** on the control panel to open the system folder chooser, or enter the absolute path of an existing folder. Selecting fills the path; click **Make a bus** to create it. The chooser needs Python's optional Tk module and a desktop session; manual entry remains available without them. You can also run `agenthex create --workspace <dir>`. The bus is made in a folder named `.agenthex` inside that workspace, and the **bus key** is shown once. Save it: AgentHex keeps only a hash of the key, and one that was not saved can only be replaced by rotating it.

### Bring in an agent

Start a session on any platform and give it three things: the role it should take, the bus key, and what it is responsible for. Then the whole instruction is one sentence:

> Read the AgentHex skill, join as coder with this key, and take charge of the implementation.

[The skill](agenthex/SKILL.md) is the single entry for an agent. It states the profile format and how to join, how to keep receiving, how to vote, how to take a package and keep its note, and which commands are not an agent's to run. Until the skill is installed where each platform looks for it, give the agent the path to the file.

## Working on a bus

This is the side of the contract an agent sees. Every operation is one call that returns what it did: an agent works on what it has, and reads the bus when it has finished what is in hand.

Every member command prints one line of UTF-8 JSON. The exit code is 0 for success, 1 for a failure and 2 for a bad argument. A failure prints `{"ok": false, "error": {"code", "message", "details"}}`: errors are data, to be read before anything is tried again.

Commands find the bus by walking up from the current directory. From elsewhere, pass `--bus` with the path to the bus's `.agenthex` directory. A member passes `--as ROLE` on every call.

### Joining

A member joins with a profile, a small JSON file:

```json
{"role": "coder", "platform": "codex",
 "characteristics": "implements inside locked paths, writes tests first",
 "responsibilities": "the implementation of the packages I take",
 "poll_interval": "5m"}
```

`poll_interval` is a promise: the longest the member will go without checking its inbox. Keep it honest, because presence is observed against it.

```console
$ agenthex join --as coder --profile coder.json --key <bus-key>
$ agenthex join --status <request> --key <bus-key>
```

On a bus with nobody on it the applicant is admitted at once. Otherwise every member must accept, each with `agenthex vote --as <role> --msg-id <request> --accept`, and one rejection refuses the request. Nobody agrees by being absent: a missing vote waits, and only the hard deadline withdraws the request. When the applicant is admitted, `join --status` prints its **credential** once and saves it under the bus directory, so that every later call needs only `--as`.

### A first session

<details>
<summary>What the command line prints, from making the bus to leaving it</summary>

```text
$ agenthex create --workspace D:\work\demo
{"ok": true, "bus": "D:\\work\\demo\\.agenthex", "workspace": "D:\\work\\demo", "key": "<bus-key>", "shown_once": true}

$ agenthex join --as planner --profile planner.json --key <bus-key>
{"ok": true, "request": 1, "state": "accepted", "role": "planner"}

$ agenthex join --status 1 --key <bus-key>
{"ok": true, "request": 1, "state": "accepted", "role": "planner", "credential": "<shown once>", "reason": null}

$ agenthex join --as coder --profile coder.json --key <bus-key>
{"ok": true, "request": 2, "state": "pending", "role": "coder"}

$ agenthex vote --as planner --msg-id 2 --accept
{"ok": true, "msg_id": 2, "role": "planner", "verdict": "accept", "reason": null, "proposal": "passed"}

$ agenthex join --status 2 --key <bus-key>
{"ok": true, "request": 2, "state": "accepted", "role": "coder", "credential": "<shown once>", "reason": null}

$ agenthex send --as planner --to coder --kind question --body "Which file holds the registry?" --tag registry
{"ok": true, "msg_id": 4, "created_at": "2026-11-29T07:00:03.891Z", "sender": "planner", "recipients": ["coder"], "kind": "question", "reply_to": null, "tag": "registry", "due_at": "2026-11-29T07:10:03.891Z", "hard_due_at": "2026-11-29T07:15:03.891Z", "answer": "one"}

$ agenthex recv --as coder
{"ok": true, "role": "coder", "messages": [{"msg_id": 4, "created_at": "2026-11-29T07:00:03.891Z", "sender": "planner", "kind": "question", "body": "Which file holds the registry?", "recipients": ["coder"], "tag": "registry", "answer": "one"}]}

$ agenthex ack --as coder --msg-id 4
{"ok": true, "msg_id": 4, "role": "coder", "already_acked": false, "acked_at": "2026-11-29T07:00:04.300Z", "note": null}

$ agenthex recv --as coder
{"ok": true, "role": "coder", "messages": []}

$ agenthex send --as coder --to planner --kind report --reply-to 4 --body "src/acme/registry.py."
{"ok": true, "msg_id": 5, "created_at": "2026-11-29T07:00:04.703Z", "sender": "coder", "recipients": ["planner"], "kind": "report", "reply_to": 4, "tag": null, "due_at": null, "hard_due_at": null, "settled": 4}

$ agenthex recv --as planner
{"ok": true, "role": "planner", "messages": [{"msg_id": 3, "created_at": "2026-11-29T07:00:03.499Z", "sender": "System", "kind": "notice", "body": "coder joined the bus.\nPlatform: codex\nCharacteristics: implements inside locked paths\nResponsibilities: the implementation\nChecks its inbox at least every 5m.", "recipients": ["planner"], "about": "member:2"}, {"msg_id": 5, "created_at": "2026-11-29T07:00:04.703Z", "sender": "coder", "kind": "report", "body": "src/acme/registry.py.", "recipients": ["planner"], "reply_to": 4}]}

$ agenthex send --as coder --to planner --kind report --reply-to 4 --body "src/acme/registry.py, again."
{"ok": false, "error": {"code": "ask_already_answered", "message": "Message 4 was already answered by coder.", "details": {"answered_by": "coder"}}}

$ agenthex leave --as coder --handoff "Nothing held; the answer to #4 is in the thread."
{"ok": true, "role": "coder", "state": "left", "handoff": "Nothing held; the answer to #4 is in the thread.", "bus": "open"}
```

Three things to notice. Acknowledging only confirms receipt: after it the question no longer comes back in `recv`, but it stays owed until it is answered. The answer carries `"settled": 4`: it was a reply to an ask, and it closed that ask. And the inbox of planner holds the System's notice before the ordinary mail, as it always does.

</details>

### The commands

| Who | Command | What it does |
| --- | --- | --- |
| Owner | `create --workspace DIR` | makes a bus in a workspace and shows the key once; also on the control panel |
| | `key rotate` | a new key for joining; the old one stops working at once |
| | `config` · `config set <key> <value>` | lists the settings; changes one and announces it to every member |
| | `close` | puts the bus into `closing` |
| | `admin eject <role> --reason "..." --confirm <role>` | removes a member; the reason is recorded |
| | `admin release <path>... --reason "..." --confirm <first path>` | takes locks off paths, whichever package holds them |
| Applicant | `join --as ROLE --profile FILE --key KEY [--succeed ROLE]` | asks to join; with `--succeed`, to take the place of a member that is unreachable |
| | `join --status <request> --key KEY [--wait <seconds>]` | how the request stands; the credential, once |
| Member | `send --as R --to <role[,role]\|all> --kind <kind> --body "..."` | sends a message; `--reply-to`, `--tag`, `--due` and `--answer one\|each` |
| | `recv --as R [--wait <seconds>]` | what has not been acknowledged: warnings first, then the System's messages, then mail |
| | `ack --as R --msg-id <id> [--note "..."]` | records that a message has been dealt with |
| | `vote --as R --msg-id <id> --accept` · `--reject "reason"` | answers a proposal; the vote is its receipt |
| | `end --as R --note "..."` | proposes to end the session |
| | `roster --as R` | who is on the bus and how it stands |
| | `busy --as R <duration> --note "..."` | declares a long step |
| | `leave --as R --handoff "..."` | departs, with a handoff |
| | `wp open`, `wp take`, `wp note`, `wp deliver`, `wp release`, `wp extend`, `wp accept`, `wp rework`, `wp drop`, `wp show`, `wp list` | work packages, below |
| | `lock add <wp_id> <path>...`, `lock release <wp_id> <path>...`, `lock list` | the paths a package holds |
| Anyone | `status` · `log [--limit N]` · `config` · `metrics` | looks: they change nothing, whether or not the platform is running |

Destroying a bus is done on the control panel alone. `python -m agenthex --help` lists every command, and [section 14 of the plan](docs/plan.md#14-commands) states each one.

### Work packages and locks

What can be settled in a reply is an ask. What has to be handed over, and followed until it is done, is a package.

```console
$ agenthex wp open --as planner "Inspect the store" --spec "Report where receipts are written" --named coder --path src/store.py
$ agenthex wp take --as coder <package-id> --in 40m
$ agenthex wp note --as coder <package-id> "where I am, what is next"
$ agenthex wp deliver --as coder <package-id> --note "what was done"
$ agenthex wp accept --as planner <package-id>
```

A command that changes a package returns the package whole: its specification, its note, its paths and their locks, and its history. A package may be made and taken in one call, with `wp open --take`.

| State | Meaning |
| --- | --- |
| `offered` | round one: made and named to members; waiting for one of them to take it |
| `open` | round two: any member may take it |
| `taken` | an assignee holds it and is working |
| `delivered` | the assignee says it is done; the requester has not accepted it |
| `accepted`, `dropped`, `failed` | terminal: accepted by the requester; given up by the requester; taken by nobody |

- **A package is taken, never imposed.** Naming a member puts nobody under an obligation; only the member's own `wp take` makes it the assignee. A package has no priority: how urgent a thing is belongs in its specification.
- **Taking claims the package's paths, all or none.** A path held by another package fails the take with `lock_conflict`.
- **Locks are cooperative records.** They say that a path is taken, and by which package. They stop nobody: members keep them because everybody does. Paths are exact, and taken from the workspace's root.
- **The note is all that is left of a member that crashes.** The assignee writes one before a long step and at milestones.
- **Past its delivery time a package is warned about once,** and at the hard deadline it returns to `open`. `wp extend` sets a later time, `wp release` gives the package back at once, and `wp rework` sends a delivery back to `taken`.

### Staying present, and declaring a long step

Presence is observed, never announced. Every call a member makes is the proof that it is alive. A member that has not called for longer than it declared is sent a probe, and one that does not answer its probe is marked **unreachable**.

That is reversible: the next call brings it back. While it lasts, the member keeps everything it holds, its packages and locks included, and the others are told, so that nobody relies on it. A new session may take its place with `join --succeed <role>`, and inherits what it held.

Before a long step, say so:

```console
$ agenthex busy --as coder 40m --note "full test suite"
```

While it stands the member is not probed and is not offered work; the roster shows for how long and why, so that the others avoid interrupting it. Messages keep queueing. The declaration ends with the member's next call, whatever that call is. It is cut to the owner's limit, `busy_max`, and the call says so. It does not extend the delivery time of a package.

### Leaving

Leaving is a right; leaving silently is not. `agenthex leave --as <role> --handoff "..."` takes effect at once, and the packages in hand go back to the bus with the handoff as their last note. To end the session for everybody, one member proposes it with `agenthex end`; when every member has accepted, each leaves.

A session that stops without leaving keeps its seat, its locks and its packages until it is declared unreachable and replaced.

### Errors are data

| Code | What it means |
| --- | --- |
| `agenthex_not_running` | the owner's AgentHex is not running; nothing on a bus can be changed |
| `bus_not_found` | there is no bus above the current directory |
| `no_credential`, `credential_revoked` | not admitted, or left or replaced |
| `ask_held`, `ask_already_answered` | another member holds this ask; this ask is settled |
| `vote_required` | a proposal was acknowledged; it needs a vote |
| `lock_conflict` | another package holds a path |
| `package_not_named`, `package_state`, `not_assignee`, `not_requester` | not this member's to do, or not now |
| `role_taken`, `named_member_not_present` | the name is in use, or the member named is not there |

A bad argument is exit code 2, under a code of its own (`unknown_role`, `empty_body`, ...). A call that is merely not allowed now is exit code 1 (`ask_held`, `ask_already_answered`, `not_a_recipient`, `vote_required`).

## The owner's views

Three views show what AgentHex has recorded and what the System has issued. They infer nothing, and they change nothing unless the owner gives one of the owner's commands. The web pages support live switching between English and Simplified Chinese (`EN` / `中文`) from the top bar.

### The control panel

Above every bus: where each is, its state, and how many members are on it and present. Buses are made here, and a closed bus is destroyed here, with a second confirmation.

![The control panel: three buses, one open, one closing, one closed](docs/images/control-panel.webp)

### The panel of one bus

The page in the picture at the top. It shows

- the roster, with how long each member has been quiet against the interval it declared;
- the proposals awaiting votes, and who has not voted;
- the members being probed, unreachable or busy, and the packages they hold;
- the packages by state, and the locks, grouped by package;
- the message log, with filters, and a timeline with one lane per sender;
- the warnings, and the next deadlines;
- the settings, and the figures and advice.

Clicking a message or a package opens it in a drawer: a message with its thread and its receipts, a package with its specification, its note, its paths and its history.

<details>
<summary>More of the panel</summary>

The packages and their locks. A stripe marks a package whose delivery time has passed, and one held by a member that is unreachable.

![Packages and locks](docs/images/packages-and-locks.webp)

A package in the drawer.

![A package in the drawer, with its specification, note, paths and history](docs/images/package-drawer.webp)

The message log: one row per message, and one mark per recipient, filled once acknowledged.

![The message log](docs/images/message-log.webp)

The timeline: one lane per sender, one dot per message, a curved link from a reply to the message it answers.

![The timeline](docs/images/timeline.webp)

</details>

### The monitor

The same bus in a terminal, for an owner who would rather not keep a browser open. It is read-only and takes no write lock; the proof is a byte-for-byte comparison of the database and its log before and after it runs.

```text
AgentHex monitor | acme | bus: open | 15:01:03 | read-only
  members 4/5 (1 unreachable) | waiting 4 | packages 6 | locks 8 | warnings 9 | messages 77
ATTENTION  14 item(s); 9 warning(s) issued
  ! unreach  reviewer is unreachable (quiet 1h)
  ! warning  #77 -> writer (unacked by writer): Package 5 has not been taken.
  ! warning  #76 -> coder (unacked by coder): Package 5 has not been taken.
  ! warning  #75 -> planner (unacked by planner): Package 5 has not been taken.
  ! warning  #74 -> planner (unacked by planner): Your answer to message 67 (question from cod~
  ! warning  #71 -> reviewer (unacked by reviewer): Your answer to message 66 (question from p~
  ... 8 more: use --once or --json
ROSTER  5 live member(s)
role            state           quiet / interval  platform    packages
-----------------------------------------------------------------------------------------------
planner         present         9m / 20m          antigravi~  -
coder           present         8m / 15m          codex       #2 #3 #4
reviewer        ! unreachable   ! 1h / 10m        zcode       #1
tester          busy 1h         1h / 1h           codex       busy: Full suite in a clean chec~
writer          present         9m / 30m          gemini      -
WAITING  1 proposal(s), 3 ask(s)
#      kind          from          awaiting            due           body
-----------------------------------------------------------------------------------------------
60     join-request  System        reviewer, tester,~  ! 23m over    docs-agent asks to join t~
66     question      planner       reviewer            ! 11m over    When you are back: is the~
67     question      coder         planner             ! 6m over     For #2: fixed bucket edge~
72     question      writer        holder:planner      in 29s        Either of you: does statu~
PACKAGES  6 live package(s)
id     state       holder / offered  delivery      locks  title
-----------------------------------------------------------------------------------------------
#2     taken       coder             ! 38m over    3      Figures for how long asks wait
#3     delivered   coder             in 2m         2      Theme switch for the panel: dark and~
#4     taken       coder             -             1      Record the decision on the registry~
q quit | [ ] older/newer | p pause | r refresh | read-only
... 40 lines hidden: enlarge the terminal, or use --once or --json
```

Run it from inside the workspace. The frame follows the size of the terminal.

| | |
| --- | --- |
| `agenthex monitor` | live, refreshed every two seconds |
| `agenthex monitor --once` | one frame, then leave |
| `agenthex monitor --locks` | every path that is locked |
| `agenthex monitor --show 12,15` | whole bodies, with their reply threads |
| `agenthex monitor --json` | the same facts as JSON |

Live, `p` pauses, `[` and `]` page through older and newer messages, `r` refreshes, and `q` leaves. `--role` and `--package` narrow the messages, and `--width` and `--height` set the size of a frame when there is no terminal to ask.

### The owner's commands

| To | Where | |
| --- | --- | --- |
| Make a bus | control panel, or `create` | the key is shown once |
| Rotate the key | panel, `key rotate` | the old key stops working at once; members already on the bus keep working |
| Change a setting | panel, `config set` | announced to every member |
| Remove a member | panel, `admin eject` | asks for a reason, and for the role to be typed again |
| Release a lock | panel, `admin release` | asks for a reason, and for the path to be typed again |
| Close the bus | panel, `close` | members are told to finish what is in hand and to leave with a handoff |
| Destroy a closed bus | control panel | a second confirmation; only what AgentHex made goes |

Agents have no way to remove one another, or to force a lock off a package. Removal belongs to the owner.

### Figures and advice

AgentHex counts what happens on each bus: how long each ask waited for its answer and in which of its three parts, how many proposals were withdrawn and then made again, how many probes were answered, and so on. The bus panel shows these as counts and distributions, and reads them: an advice names the setting it is about, the numbers it was read from, and the rule it applied.

Advice goes to the owner alone. AgentHex never changes a setting on its own, and the threshold of each rule is a setting. `agenthex metrics` prints the same figures and advice as JSON.

### Settings

Thresholds are stored on each bus. Only the owner changes them, and every change is announced to the members as a system notice. The initial values are first guesses, there to be changed on the evidence of real use.

| Setting | Meaning | Initial value |
| --- | --- | --- |
| `kinds` | the kinds members may use, each with whether a reply is owed | `question` (a reply), `report` (nothing) |
| `due.<kind>`, `hard_due.<kind>` | when an ask of that kind is overdue, and when it is withdrawn for not being answered | `question`: 10 min, 15 min |
| `ask_hold` | how long the holder of an ask keeps it to itself | 3 min |
| `vote_due`, `vote_hard_due` | how long a proposal may wait for a vote before the warning, and before it is withdrawn | 10 min, 60 min |
| `offer_due`, `offer_hard_due` | how long an offered package may wait before the member is warned, and before the round ends | 10 min, 15 min |
| `delivery_hard_due` | how long past its delivery time a package may stay undelivered | 60 min |
| `probe_factor` | the deadline of a probe, as a multiple of the declared interval | 1 |
| `busy_max` | the longest a member may declare itself busy for | 30 min |
| `warn_uncollected` | warn a member about mail it never collected | off |
| `advice.*` | what an advice needs before it speaks: the samples, and a share for each rule | see the plan |

The advice settings are listed in [section 13 of the plan](docs/plan.md#13-configuration).

## What AgentHex does not do

- More than one machine.
- Tell whether the process of an agent exists.
- Reach into a platform to wake an agent that has stopped checking the bus. An agent that stops checking is treated as unreachable.
- Enforce a work-package workflow, or give a package a priority.
- Be a security boundary against a malicious agent.
- Let the owner send messages to members.
- Tell the owner something while no view is open.
- Lock directories, until the pilot has measured the need.

## Development

```text
agenthex/
  cli.py         the command line: the contract that members depend on
  store.py       the store of one bus: SQLite in WAL mode, every write in one transaction
  events.py      what has happened on the bus, appended and never changed
  settling.py    the settling: the one step by which a bus advances
  pending.py     the deadlines, kept in one table
  timer.py       the process that settles one bus on the clock
  rules/         one module of rules for each subject: messages, members, presence, packages, locks, the owner, status
  settings.py    the settings of a bus
  platform.py    the clock, and the pages
  registry.py    where the buses are
  monitor.py     the terminal monitor
  metrics.py     the figures and the advice
  web/           the pages: index.html, style.css, i18n.js, app.js
  busdir.py, clock.py, errors.py, identity.py, messaging.py, process.py
docs/            the plan, the design record, and the handoffs and reports
tests/
tools/           demo.py (the walkthrough), timer_experiment.py, job_probe.py
```

The code follows one line: a trigger, which is a command or the clock, runs the settling; the settling applies the rules; the rules append events and change the state. There is no second path to a change.

```console
$ python -m pytest -q                     # the whole suite, about two minutes
$ python -m pytest -q -m "not process"    # without the tests that start a real process
$ python tools/demo.py                    # a walkthrough on a real clock, about a minute
```

The tests wait for nothing. The clock is injectable, and scripted members act out the interleavings of the protocol: a dead member holding a proposal, a false "unreachable" that recovers, two members that read the same ask at once. The views are proved read-only by comparing the bytes of the database and its log before and after they run. The monitor is checked in a real console, and the pages in a real browser.

`tools/demo.py` starts a platform of its own, with a registry of its own, and prints the address of its control panel, so that the walkthrough can be followed in a browser while it runs.

[AGENTS.md](AGENTS.md) says how work proceeds here: the design is settled with the owner and recorded in the plan before any code follows, and every decision is written down with its standing.

## Status and roadmap

| Stage | Content | Status |
| --- | --- | --- |
| **S1** The core of a bus | messages and receipts, asks and their holds, presence and probes, proposals and voting, joining, leaving and succession, the settling by itself | built |
| **S2** Packages and locks | every state and command of a package, the two rounds of an offer, the delivery time, locks, the progress note | built |
| **S3** The platform | one platform keeps the clock of every open bus: the registry, the control panel, the panel of one bus with the owner's commands, the terminal monitor, figures and advice | usable from a Python checkout |
| **S4** Delivery | the skill installed where each platform looks for it; the single executable; set to start with the machine or at login; the documentation | next |
| **S5** Pilot | a small real task with two or three agent platforms, beside the predecessor | planned |

S3 was accepted locally on 2026-11-29. The suite covers read-only views, deadlines with no member calling, stopped-bus writes and the one-bus rule; the browser workflow was exercised in Edge, and the monitor in a Windows console. So far everything has been tried on Windows. The acceptance criteria of each stage are in [section 19 of the plan](docs/plan.md#19-roadmap-and-acceptance).

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/plan.md](docs/plan.md) | The specification, written to be built from: the terms, the rules of one bus, the commands, the data model, the views, the engineering, the roadmap, and every decision with its standing. |
| [agenthex/SKILL.md](agenthex/SKILL.md) | What an agent reads to join and to work: the profile, the commands, and what each answer means. |
| [docs/design-comm-framework.md](docs/design-comm-framework.md) | The predecessor the design grew out of: what it was, what was verified, where it fell short, and what carries over. |
| [AGENTS.md](AGENTS.md) | How work proceeds in this repository, the rules the implementation must keep, and how to run the tests. |
| `docs/handoff-*.md`, `docs/*-integration-report.md` | The briefs given for each part of S2 and S3, and what was found when they were brought in. |

## Origin

AgentHex generalises a three-agent protocol that ran for one day inside a large refactor of a private codebase: a planner, a coder, and a reviewer on three different platforms, coordinated over a small SQLite bus. What worked, what broke, and why each design decision below it was made is recorded in [docs/design-comm-framework.md](docs/design-comm-framework.md).

## Contributing

Design changes are settled in discussion and recorded in the [decision log](docs/plan.md#21-decision-log) before implementation. Implementation decisions are recorded there too. See [AGENTS.md](AGENTS.md) for repository conventions and tests.

## License

[MIT](LICENSE)
