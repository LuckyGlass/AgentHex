# AgentHex plan

Revision 3 (2026-11-26), with implementation status updated on 2026-11-29. [Section 23](#23-changes) records the design revisions.

**What is available:** S1 provides the bus core and S2 adds work packages and file locks. The S3 platform is usable locally from a Python checkout. It runs the clock, serves the control panel and bus panel, and provides the terminal monitor. The bus panel shows the available figures and advice. [Getting started](../README.md#getting-started) shows how to install and run it. `tools/demo.py` runs a bus end to end with a platform of its own.

**Remaining work:** Some planned figures are listed in the [metrics integration report](metrics-integration-report.md#gaps-in-the-supplied-contract). S4 covers the single executable and startup at boot or login. S5 covers the cross-platform pilot.

## 1. How to read this plan

The plan is written to be built from. It is in five parts:

| Part | Sections | What it settles |
| --- | --- | --- |
| Concepts | 2 to 5 | what the words mean, and the shape of the whole |
| Rules of one bus | 6 to 13 | messages, membership, packages, locks, settings |
| The contract | 14 to 15 | the commands and the data behind them |
| Platform and delivery | 16 to 20 | views, the skill, engineering, the roadmap |
| Record | 21 to 23 | decisions, open defaults, changes |

A rule in this plan stands in one of three ways:

- **Agreed (D).** Settled in discussion with the owner. The number refers to the decision log (section 21.1). Do not overturn one; if it looks wrong, raise it with the owner.
- **Proposed (P).** A default that has not been confirmed on its own (section 22). It may be built on, and it must not be overturned silently.
- **Led (I).** An implementation decision taken on the owner's delegation (D61): the owner settles the macro design and leaves how it is built to whoever builds it. They are listed in section 21.2 so that the owner can overturn any of them.

## 2. Goal

AgentHex is a local platform that AI coding agents join in order to work together. The agents may come from different platforms; all of them run on one machine.

For the agents it provides:

- a message bus with delivery receipts and reply threads;
- a membership protocol: joining by consent, presence that is observed, leaving with a handoff;
- work packages: records of what has to be handed over, by whom, and how far it has got;
- a cooperative file-lock registry, one lock to one package.

For the owner it provides a control panel over every bus, a panel for each bus, and figures and advice on how the buses are being used.

It does not do the work. Planning, implementing and reviewing stay with the agents. AgentHex carries their words and keeps the books.

## 3. Principles

1. **The bus comes first.** It is created before any agent exists and belongs to none of them.
2. **Nothing about the agents is written down in advance.** Who they are is runtime state.
3. **Admission takes consent.** Every member present must accept a proposal, and nobody agrees by being absent.
4. **Identity is a credential**, not a name typed on a command line.
5. **Presence is observed, not requested.** Normal traffic proves that a member is alive; only a quiet one is probed.
6. **Leaving is a right. Leaving silently is not.**
7. **The System speaks, and says it once.** Its warnings reach the member they concern, ahead of everything else, and are never repeated.
8. **One settling, however it is reached.** A command and the clock advance the bus by the same step, in the same code.
9. **Nothing changes except through an event.** A command never alters the state without leaving a fact behind.
10. **The contract is the command line.** The backend is an implementation detail.
11. **A member is shown only what it needs to act.** Everything else stays with AgentHex.
12. **A package is taken, never imposed.** Naming a member puts nobody under an obligation.
13. **Whatever cannot be known before real use is a setting**, not code, and a setting belongs to one thing.

## 4. Terms

These words are used exactly as defined here, in documents, code and discussion.

| Term | Meaning |
| --- | --- |
| **AgentHex** | the software. It stores and delivers, settles what is due, answers commands, and serves the pages. It never interprets the body of a message. When it needs a fact, it is told in a command or a structured field. |
| **bus** | the channel: the store, the messages and their receipts, the packages and the locks. Also the unit AgentHex is made of (section 5). |
| **System** | a special member of the bus. No AI plays it. It is the sender of every system message: proposals, probes, warnings, notices, and the second round of a package offer. It is not a program and runs nothing. |
| **timer** (provisional name) | the part of AgentHex that settles every open bus on the clock. It is not a process of its own, and it is not the System. |
| **agent** | a session on some platform. It has a context, a budget of turns, and it can end or crash; none of that is visible to the bus. The word is used only at the boundary of joining and leaving. |
| **member** | a seat on the bus. Only the bus's own records describe it. Every rule is about members. One agent holds at most one seat at a time. |
| **owner** | the person who created the bus. Not a member. |
| **applicant** | an agent that holds the bus key and has asked to join. |
| **message** | what travels on the bus. Structured. Its body is text that AgentHex stores and passes on. |
| **system message** | a message whose sender is the System. The kinds are `join-request`, `end-proposal`, `probe`, `warning`, `notice`, and the System's round of an offer. |
| **receipt** | one per recipient of a message: who acknowledged, when, and with an optional `verdict`. A reply is not a receipt, and a receipt is not a reply. |
| **kind** | what the recipient owes. Members start with `question` (a reply) and `report` (nothing). |
| **ask**, **inform** | the two classes of ordinary message: one that owes a reply, and one that owes nothing. The class follows from the kind. |
| **proposal** | a specialised message from the System that every member present when it was made must vote on: `join` or `end`. A vote is a receipt with a `verdict`. |
| **probe** | a specialised message from the System to one quiet member, with a deadline. An acknowledgement answers it. |
| **warning** | a specialised message from the System, issued once, that something the member should have done is overdue. A probe is not a warning. |
| **work package**, **package** | a record on the bus: a piece of work, its specification, who asked for it, at most one member doing it, and a recorded state. It is not a message. |
| **requester** | the member that made a package. |
| **assignee** | the member that took a package and has not given it back. |
| **lock** | a cooperative record that a path is taken. It always belongs to a package. |
| **holder** | the member whose `recv` first returned an ask that needs one answer. |
| **due**, **hard deadline** | for a thing that waits: the `due` is when it starts to be overdue and the warning is sent; the hard deadline is when waiting ends and AgentHex acts. |
| **stopped** | what a bus is while AgentHex is not running. Not a stored state, and not `closed`: in a stopped bus nothing may be changed by a member, and the bus is back in use when AgentHex is. |
| **settling** | the one step by which the bus advances: what is due is settled, oldest first, in one write transaction. |
| **trigger** | what starts a settling: a command, or the clock. There is no third. |
| **event** | a fact that has happened on the bus, appended and never changed. |
| **control panel** | the page above all buses: lists them, creates them. The owner's alone. |
| **panel** | the page of one bus: what is on it, and the owner's commands for that bus. |
| **monitor** | the read-only view of one bus in the terminal. |

## 5. The shape of the whole

### 5.1 A bus is the unit

AgentHex is one platform of any number of independent buses. Nothing of one bus is visible from another (D56). It runs in the background, and is installed to start with the machine or at login, so that there is always something to keep the clocks (D66).

```
AgentHex                      the platform: a local program that runs in the background
  control panel               above the buses: lists them, creates them, destroys them
    bus                       the unit: its directory, its store, the System; its clock is AgentHex's
      panel, monitor          views of that one bus
```

Creating a bus makes everything that belongs to it at the same time: its directory and store, the System as a member, and its place on AgentHex's clock. Nobody sets up any of them apart from the others (D55).

The contract for members does not change with this. A member knows one bus, through one command and its JSON.

### 5.2 Where a bus lives

A bus lives in a directory of its own under a workspace, `.agenthex/` (P02). It is never made apart from a workspace, because its locks take their paths from the workspace's root. The owner gives the path of the workspace on the control panel, selects an existing folder with its folder picker, or picks it from the places the registry already knows (D62, D71). Selecting a folder fills the path field; creating the bus remains a separate action.

A workspace holds at most one bus, open or closed. A second one is refused with the reason; the first has to be destroyed first (D64).

### 5.3 The registry

The control panel knows the buses from one registry of AgentHex's own, kept in a directory of its own under the user's home directory: where each bus is, and whether it is open or closed (D60). The registry holds places and nothing else. Everything a bus contains stays in the bus's directory.

The control panel reads the current state of each registered bus. The clock reconciles changes in the registry under the registry write lock (I74).

AgentHex writes in three places only: the bus directory, the registry, and the `exclude` file of a git repository the bus is made in (section 8.1). It writes nothing else into a workspace, and nothing into a platform's directories.

### 5.4 States of a bus

`open`, `closing`, `closed` are the states a bus is put into, and they are stored. **`stopped` is not one of them**: it is what any bus is while AgentHex is not running, it follows from that alone, and it is gone when AgentHex is back (section 6.4).

`open`, `closing`, `closed`. A bus is created `open`. It becomes `closing` by the owner's `close` or by an end proposal that passed. It becomes `closed` when it is `closing` and no member is left on the bus (section 8.9). A closed bus stays readable until the owner destroys it.

## 6. The core: triggers, rules, events, settling

### 6.1 One line for every change

Nothing on the bus changes by itself, and nothing changes except through an event (D54). Every change runs along one line:

```
trigger  ->  rule  ->  event  ->  state
```

- **A trigger** is a command or the clock.
- **A rule** decides what happens. The rule of a command is short. The rules of deadlines are in sections 7 to 12.
- **An event** is a fact that has happened, appended to the log and never changed: a package taken, a message sent, an ask withdrawn, a member marked unreachable.
- **The state** is what the events have left behind: the state of each package, the last-seen time of each member, each inbox.

A command never changes the state except through an event. The metrics (section 16.3) are counts of events, and the views read the same events for their timeline. The state is kept in tables as usual; events are not replayed to rebuild it.

### 6.2 A settling

Whoever triggers it, a settling is the same step, in one `BEGIN IMMEDIATE` transaction:

1. **The caller.** Refresh the caller's last-seen time. If it was unreachable, it is present again. Its `busy` ends.
2. **What is due.** Take every deadline that has passed, oldest first, and run the rule of each. A rule checks that its deadline still means anything before it acts: an ask that was answered is not withdrawn.
3. **The operation asked for**, if a command triggered the settling. Its rule runs, and produces its own events.

A rule may append events, messages and new deadlines. A rule never starts a settling of its own: whatever it makes due at once is handled inside the same transaction.

### 6.3 Deadlines are kept in one table

A deadline is set when the event that starts the wait happens, and it is an absolute time (I02). All deadlines are rows of one table, `pending`: what rule, about which thing, when it is due, and when it was settled. A settling reads it with one query, ordered by the time due.

| Deadline | Set when | Rule that runs |
| --- | --- | --- |
| `member.quiet` | on every call of a present member | send it a probe |
| `probe.expire` | when a probe is sent | mark the member unreachable |
| `vote.due` | when a proposal is made, one row per voter | warn a voter that has not voted |
| `vote.hard_due` | when a proposal is made | withdraw the proposal |
| `ask.due` | when an ask is sent | warn whoever owes an answer and has not given it |
| `ask.hold` | when an ask gets a holder | end the hold |
| `ask.hard_due` | when an ask is sent | withdraw what is unanswered |
| `offer.due` | when a round starts, one row per member offered | warn one that has not taken the package |
| `offer.hard_due` | when a round starts | end the round |
| `delivery.due` | when a delivery time is set | warn the assignee |
| `delivery.hard_due` | when a delivery time is set | return the package to `open` |

When the thing a deadline is about is settled first, its row is marked settled and the rule never runs.

### 6.4 Who keeps the clock

**AgentHex keeps the clock of every open bus (D66).** AgentHex is installed to start with the machine or at login (S4) and runs in the background for as long as the machine is on. The control panel and the panels are its pages: closing one is closing a page, and stops no clock. AgentHex looks at every open bus about once a second and runs a settling whenever anything is due.

With a source installation, `agenthex` or `agenthex serve` runs the platform in the terminal until Ctrl+C, printing the control panel URL and status once listening (I87). The browser can be closed and reopened while the platform continues to run.

A settling run from there is the same settling a command runs, and never differs because the clock asked for it. So deadlines are kept even when every member is stuck, and the owner's views show each bus as it is.

That closing the control panel stops no clock is what D58 asked for. The means changed, from one process for each bus to one process for all of them, because of what the experiment below found.

**A bus is `stopped` while AgentHex is not running (D67).** `stopped` is not a stored state: it is what a bus is while AgentHex is not running, and it needs nobody to write it down, so a crash or a power cut cannot leave it wrong. In a stopped bus:

- a call that would change something, made with a credential by a member or by an applicant, is refused with `agenthex_not_running` and changes nothing: nothing is sent, acknowledged, voted, taken or left;
- `recv` answers, as a pure look: it shows the inbox and changes nothing, so no presence is refreshed and no ask is held;
- `create` is refused, because the registry belongs to the platform;
- a lookup that changes nothing still answers: `log`, `config`, `wp show`, `wp list`;
- the owner's other commands, given in a terminal, still work.

So nothing on a bus changes unless its clock is running. The rule for members, in the skill: on that error, wait and tell the owner; do not try again in a tight loop.

**Starting again.** When AgentHex starts, every bus the registry holds as open or closing is back in use, and its first settling settles whatever ran out in the meantime, oldest first, exactly as the next call would have (D53).

**Time runs while a bus is stopped (D68).** Every deadline is an absolute moment, and the time AgentHex was down counts like any other. A proposal still waiting at the end of the day is withdrawn when AgentHex starts next morning; a package whose delivery time passed goes back to `open`; and every member is sent one probe, for having been silent for longer than it declared, which it answers with its next call. There is one time, the clock on the wall, and no second time of the bus's own. If AgentHex dies, its buses are stopped until it runs again; how it is started again is a property of how it is installed (S4), not of any bus.

Two settlements of one bus may overlap, the platform's and a waiting call's, and do no harm: a settling is one `BEGIN IMMEDIATE` transaction, and whichever comes second finds nothing left to do.

**No call starts a clock by itself (I27).** A call that waits settles at every look (section 6.2), which is a property of the settling and not a second clock. A call does not start a process to keep time:

- **Started from inside an agent's call, a process does not outlive the call.** This is what the experiment of section 18.3 found on ZCode on 2026-11-26, with `tools/timer_experiment.py`: the call runs inside a Windows job object, a process started from it stays in a job whether it asks to leave or not, and one started this way stopped about one second after the call returned.
- **Started as a background task of the session, it does.** The platform's own background-task facility keeps a process alive across calls: one started this way ran for several minutes, across about seven calls, and ended cleanly when told to. AgentHex does not depend on this.
- **Codex and Antigravity have not been tried.** The commands to run are in section 19.

Leaving the job object by other means was not tried, and is not to be tried on the tool's own account: the job is the platform's boundary, and whether a tool may leave it is a question for the owner to put to the platform, not one for the tool to settle.

### 6.5 The clock is injectable

Every rule reads the time from one place. In tests the clock is set to any moment, and a rule is tested by moving the clock, never by waiting.

## 7. Messages

### 7.1 What a message carries

| Belongs to | Field | Content |
| --- | --- | --- |
| AgentHex | `msg_id` | assigned in order |
| AgentHex | `created_at` | when it was sent |
| AgentHex | `sender` | the member, taken from its credential; a member cannot send in another's name. For a system message, the System. |
| AgentHex | `recipients` | fixed when the message is sent. `all` means every present member other than the sender. |
| AgentHex | `receipts` | one per recipient |
| The sender | `to` | one member, several, or `all` |
| The sender | `kind` | one of the kinds in use |
| The sender | `body` | text. AgentHex stores it and passes it on. |
| The sender | `reply_to` | optional: the message this one answers |
| The sender | `tag` | optional: a free label for grouping |
| The sender | `due` | optional (P01); otherwise the default of the kind applies |
| The sender | `answer` | for an ask with several receivers: `one` or `each` (section 7.4) |
| AgentHex | `about` | for a system message and for an announcement: the message, proposal or package it concerns |
| AgentHex | `due_at`, `hard_due_at` | the deadlines, once computed |
| AgentHex | `holder`, `hold_until` | for an ask that needs one answer |
| AgentHex | `withdrawn_at` | when it was withdrawn, if it was |

A message has one recipient or several. Each recipient holds its own receipt, for a direct message and for a broadcast alike. A message counts as safely received when every recipient has acknowledged it (D20).

**What a member is shown.** `recv` returns only what the member needs in order to act: the sender's fields, who else received it, and whether it has been answered or withdrawn when that matters. The fields that only AgentHex uses, such as a deadline or the structured content behind a proposal, are left out (D26). When a member wants a fact that is not in a message, it asks in a command.

### 7.2 Kinds

Members start with two kinds, chosen by what the recipient owes (D21):

| Kind | The recipient owes |
| --- | --- |
| `question` | a reply |
| `report` | nothing |

New kinds are added when real use asks for them. Each addition states the same two things: whether a reply is owed, and the default deadline. A stage of a workflow is not a kind; a delivery, a review's verdict or a decision is a `report`, or a change to a package. The list is a setting (section 13).

### 7.3 Asks and informs

Among ordinary messages there are two classes, and the line is the one that separates the kinds (D34):

- An **ask** owes a reply. It can wait only so long. At its `due` the member that owes the answer is warned once. At its hard deadline AgentHex withdraws it: it leaves the inbox of every member that has not answered, and the sender alone is told that the receiver did not respond. The sender is then free to move on to other work.
- An **inform** owes nothing. It is never withdrawn. The receiver must come to know it, however late.

The class follows from the kind, so a new kind is covered by this rule without any extra field.

### 7.4 An ask with several receivers

A sender may address an ask to several members, because any of them could answer, or because their loads differ and it cannot tell who is free. It says which of the two it means (D35):

- **`one`: one answer is enough.** The first answer settles the ask.
- **`each`: every receiver answers.** Each one owes a reply on its own. A receiver that has not answered by the hard deadline is withdrawn from the ask, and the sender is told who did not respond.

When one answer is enough, AgentHex keeps several members from working on the same ask at once. The member doing the work never thinks about it; the rule for members is only: handle what `recv` returns.

1. The first member whose `recv` returns the ask is its **holder**. AgentHex records that and starts the hold.
2. While the ask is held, `recv` does not return it to any other member, so they go on with what else they have.
3. When the holder answers, the ask is settled and leaves every inbox. A later answer from another member is refused, and that member is told who already answered.
4. If the holder has not answered when the hold time passes, the hold ends and the ask is returned to the other members.

Two members may still `recv` the same ask at the same moment, before either is recorded as holder. AgentHex cannot prevent that; the refusal of the later answer is what limits the waste.

A member that is `busy` is never made holder, and is not returned such an ask (I05). An ask addressed only to members that are `busy` waits without a holder, and its deadlines run all the same: the sender can see on the roster who is busy. When the holder is marked unreachable, its hold ends at once (I13).

### 7.5 Order of delivery

`recv` returns what the member has not acknowledged and what is still its to see, in three tiers (D65), each in order of `msg_id`:

1. warnings;
2. other system messages;
3. ordinary messages.

A member processes its inbox in order and the System's messages come first, so it never needs a deadline to decide what to handle first.

`recv` does not return: a withdrawn message; an ask that another member holds; an offer of the second round to a member that is `busy`. It never acknowledges anything.

### 7.6 Replying

`send --reply-to <id>` makes a message that answers another. The message answered must exist.

For an ask that needs one answer, only the holder's reply settles it; a reply from any other member is refused, with the holder named. For an ask that every receiver answers, the reply of each recipient settles its part. Any member may answer a message in a thread; only a recipient's reply counts as an answer to an ask (I04).

### 7.7 Two kinds of task

Work can be asked of another member in two ways, kept apart by what the deliverable is (D37). AgentHex cannot enforce this, since it does not read a body; the rule is stated in `SKILL.md`.

| | An ask, by message | A work package |
| --- | --- | --- |
| The deliverable | the reply itself | something to be handed over |
| State | none; it ends with the answer | recorded until the package ends |
| Locks | none | may carry them |
| How it is accepted | it is answered | the member takes the package itself |

What can be settled in a reply is an ask. What has to be handed over, and followed until it is handed over, is a package. A message may mention a package but never puts one on anybody: "please take package 7" is a pointer, and package 7 is taken only when the member takes it.

## 8. Membership

### 8.1 Creating a bus

The owner creates a bus on the control panel, or with `agenthex create` in a terminal. Either way three things happen at once: the bus directory and store are made, the System comes into being as a member, and the bus is open, on AgentHex's clock (D55). A bus is made only while AgentHex is running. The registry gets the bus. Inside a git repository, the bus directory is also added to `.git/info/exclude`, so that credentials are never committed (I11).

The bus key is generated and shown once. Only a hash of it is stored, so it really is available only to whoever was there at creation. `key rotate` issues a new one and invalidates the old; admitted members keep working (D04).

The key is the invitation and nothing else. There are no invitation records and AgentHex never invites anyone. The owner starts a session on a platform and gives that agent the key and the role it should take.

### 8.2 Joining

A joining agent presents a profile:

| Field | Content |
| --- | --- |
| `role` | unique among present members |
| `platform` | which agent platform it runs on |
| `characteristics` | what it is and what it is good at |
| `responsibilities` | what it intends to take care of |
| `poll_interval` | the longest it will go without checking its inbox; a promise |

The request becomes a proposal from the System: a system message of kind `join-request` to every member on the bus at that moment, a member that is unreachable included (I35). Its content is its body, written by AgentHex from the profile; the structured profile is kept for admission and is not shown (D25).

- **Whose votes count** is fixed when the request is made: the members on the bus at that moment. Every one of them must accept (D27). Nobody is taken to have agreed by being absent, and no proposal passes while a member that is still on the bus has not voted. A member that becomes unreachable still owes its vote. A member that leaves, is replaced or is ejected no longer counts: it can never vote, and a proposal that waited only for it passes at once (I34). Otherwise a bus whose members had all gone quiet would let a newcomer in with nobody's consent, and ejection would not be the remedy for a member that never votes (section 8.10).
- **A member does not vote on its own succession.** The proposal goes to every member present but the one being succeeded.
- **A member answers with a vote**, `vote <id> --accept` or `--reject "reason"`. The vote is its receipt; there is no separate acknowledgement.
- **One rejection refuses the request** at once, with the reason recorded. The applicant is told the reason, and so is every member that voted.
- **When every required member has accepted**, AgentHex admits the new member, issues its credential, and notifies everyone.
- **The first member needs no votes.** On a bus with nobody present, the request is admitted directly.
- **No request is accepted on a closing bus.**
- **Role names are judged by the members** (D05). They are unique among present members, and a member that is asked to vote can run `roster` to see the names in use. AgentHex checks only structure, for example that the member named by `--succeed` really is unreachable.

The applicant learns the outcome by `join --status <id>`: `pending`, `accepted` (the credential is returned once), `refused` (with the reason), or `withdrawn`.

Unless `--bus` or `AGENTHEX_BUS` is given, `join` and `join --status` locate the bus from `--key` alone by matching its hash read-only across registered buses (and any bus found walking up from the current directory), and both return `bus` and `workspace` so a joining agent needs no working directory beforehand to join or to make later calls (D83, I92).

A proposal that is settled, by passing or by being refused, leaves the inbox of every member, including those who had not voted. They are not told: there is nothing for them to unlearn (I06).

### 8.3 Credentials

Admission issues a random token. Its hash is stored; the token itself is shown once, through `agenthex join --status`. By default it is saved under the bus directory in a file named after the role, so later calls need only `--as <role>`. A successor joining under the same role name overwrites that file (D06).

The credential exists for lifecycle, not for secrecy. It lets AgentHex attribute every message to one admission, revoke a member that has left or been replaced, and tell two sessions apart. See section 18.4.

### 8.4 Presence

Joining promises that a member will not go longer than its `poll_interval` without checking its inbox.

- Every call made with a credential refreshes the member's **last seen** time. Normal traffic is the proof of life.
- A present member that has not been seen for longer than its declared interval receives a **probe**: a system message to it alone. The probe is answered by acknowledging it; no business reply is wanted (D07).
- The probe's deadline is one more declared interval, as a multiple set by `probe_factor` (P03). When it passes without an acknowledgement, the member is marked **unreachable**.
- **A probe is answered by any call of the member**, and not only by acknowledging it: a call is the proof of life.
- **Unreachable is reversible.** Any later call by that member restores it, and the others are told it is back. Its packages and locks were never touched.
- When a member is marked unreachable, the others are told, and the notice names the packages it held.

Member states: `present`, `unreachable`, `left`, `replaced`, `ejected`. A member that is `busy` is present; `busy` is a mark on it and not a state.

**`busy`.** A member doing work that prevents it from attending to new messages declares the expected duration: `agenthex busy --as coder 20m --note "implementing package 12"` (D46, D69). The usual case is a long step after taking a work package. It remains a working member of the bus; this is not a temporary departure or a handoff. Peers can see the duration and reason on the roster and should avoid interrupting it with new requests. AgentHex never ejects a member automatically; `busy` prevents a working member from being mistaken for an unreachable one during that time.

- **It is not probed.** During the declared time it is sent no probe and is not marked unreachable.
- **It is not offered work.** It is not made the holder of an ask, and it is left out when a package is offered to every member present.
- **Senders are told it is busy, and it is not warned on reply timeouts.** Messages still queue and `hard_due` still runs, but `send` includes `busy_recipients` (each busy recipient's role, `until`, and `note`) so the sender knows not to expect an immediate reply, and `reply_overdue` warnings are skipped for recipients that are `busy` when `due` passes (D76).
- **It still owes its votes**, and it still receives every message; it reads them when it returns.
- **It ends by itself.** The member's next call ends it, whatever the call is. A `recv` that is waiting is a call too (I23): a member that has declared `busy` keeps none armed, which the skill says (section 17.1).
- **It does not last forever.** Past the declared time the member is treated like any other: if one more interval passes without a call, it is probed, and marked unreachable if the probe is not answered (I22).

How long a member may declare is capped by `busy_max`. A declaration longer than the cap is cut to the cap, and the call says so. A member's estimate of its own task must not decide how long the bus may be held up. `busy` does not extend a package's delivery time: the assignee still declares an adequate time with `take --in` or `wp extend`.

Whether a member needs `busy` depends on its platform (section 17.2). Where a session is woken by a message, a member keeps receiving while it works and needs `busy` only for a long step in the foreground. Where it is not, a member cannot read at all until its current step is over, and `busy` is what keeps that from being counted against it (D47).

### 8.5 When a member reads

A member decides for itself when to read. Every operation is one call that returns what was done, so a member never has to stop and wait after asking for something. It works on what it has, and reads its inbox when it has finished what is in hand and chooses to read.

That a member then reads late is not left to good intentions. It is the presence rule above: each member declares how long it will go without checking, and AgentHex notices when it does not keep that.

### 8.6 Leaving

`agenthex leave --handoff "..."` takes effect at once. The credential is revoked. The packages it held return to `open` with their locks released and the handoff as their final note. The others are notified. Nobody's confirmation is needed: an unreachable member could otherwise trap everybody, and no agent should be held in a session against its will (D09).

The handoff is required. A session's memory disappears with it; the note is the only thing left for whoever takes over.

### 8.7 Unexpected exit

A crashed agent cannot leave a note, so the trail has to exist beforehand:

- **Every lock belongs to a package**, and the package states what it is for. A lock found after a crash says what was being done to its path and for which piece of work.
- **Every package in hand carries a progress note**, written by its assignee: where the work stands and what comes next. The assignee writes it with one call, which also returns the note as it was, at milestones and before a long task, never on a schedule (D49).

When a member is declared unreachable, nothing of its packages moves. They stay taken, with their locks and their notes, until it returns or a successor takes its place.

### 8.8 Taking over an unreachable member

There is exactly one way: a new session joins under the same role name with `--succeed <role>` and goes through the vote of every other member present. On admission the predecessor becomes `replaced` and its credential is revoked, so it cannot come back and start a second one. Its taken packages pass to the successor with their locks and notes, a package offered to it is offered to the successor instead (I12), and a vote the predecessor owed is owed by the successor (D29).

Other members cannot take a package or a lock from an unreachable member. If that is really needed, the owner acts (section 8.10).

### 8.9 Ending a session

Any member may propose to end the session: `agenthex end --note "..."`. The proposal goes to every member on the bus and through the same vote as a join. Once every member present has accepted (D15):

- the bus enters **closing**: no join request is accepted, no new proposal is made, and no new package is made; those already made may be finished, given back or dropped (I17);
- members leave one by one, each with a handoff;
- when no member is left on the bus, the bus **closes** and stays readable.

A member is on the bus while its state is `present` or `unreachable`. So an unreachable member keeps a closing bus in `closing` until it returns and leaves, or until the owner ejects it (I32). A closed bus is read-only: a member that came back to one could not even leave, and would be stuck on it.

The owner may close the bus at any time, without a vote. That puts it into `closing` the same way; members are told and leave, and one that stays can be ejected (I09). An individual member leaving early is not the end of the session; the rest carry on until someone proposes again.

### 8.10 Owner overrides and destroying a bus

The owner's commands are given on the panel, or in an interactive terminal on the machine. Each asks for a confirmation, and a reason is recorded (D16).

| Command | Effect |
| --- | --- |
| `admin release <path>...` | takes the lock off the path, whichever package holds it |
| `admin eject <role> --reason "..."` | removes a member: credential revoked, its packages return to `open` with their locks released, the others notified with the reason |
| `close` | puts the bus into `closing` |
| `destroy` | on the control panel only: removes a closed bus for good |

Agents have no way to remove one another. Removal is needed because a member that is alive, keeps reading and simply never votes holds every proposal, and presence cannot catch that.

**Destroying a bus.** A closed bus keeps its records and stays readable. The owner may go further and destroy it (D63):

- only a bus in the `closed` state can be destroyed, never one that is open or closing, so that a wrong click can at most close a bus and can never remove work in progress with its whole history;
- the owner confirms it a second time;
- only what AgentHex made is removed: the bus directory and its entry in the registry, and nothing else in the workspace.

## 9. Proposals

### 9.1 What a proposal is for

A proposal is not the announcement of a decision. It is a question: the one who asks does not know the other members' situation, and each of them judges from what it knows whether the thing may go ahead (D28). Joining and ending the session are such questions, because every member present is changed by the answer.

What the sender already knows to be fine, and that merely affects the others, is an ordinary message, a `report`: it informs and asks for nothing. A member that is unsure which of the two applies asks itself whether it needs the others' judgement or only their attention.

### 9.2 Proposals are specialised messages

A proposal is a message in full: it has an id, a time, the System as sender, recipients and receipts, and it travels in the same inbox and the same log as everything else. What sets it apart is its kind, which the System alone may use, and how its receipts are settled (D25). A vote is a receipt carrying a `verdict`, so it is one step and never needs a separate acknowledgement. A proposal has no table of its own.

### 9.3 A missing vote waits

A member that becomes unreachable leaves the proposal where it is: neither passed nor refused. If it returns, it votes as usual. If a successor takes its place, the successor owes the vote. Unreachable is reversible, and a proposal withdrawn over a false alarm would have to be made again (D29).

A member that is gone for good is the other case. It does not keep the proposal waiting: when the last member still on the bus has accepted, the proposal passes (I34). What a member holds is given back when it goes: a hold on an ask ends at once, and an ask left with nobody to answer is withdrawn, with the sender told who did not answer (I36).

### 9.4 Due and hard deadline

Every proposal carries a `due` of `vote_due` and a hard deadline of `vote_hard_due`, counted from the moment it is made. The `due` is when a missing vote starts to be overdue and the member is warned; the hard deadline is when waiting ends. Both are the same for every proposal and are never set by the applicant or the proposer (D31).

### 9.5 Withdrawal

When a proposal passes its hard deadline, AgentHex withdraws it (D30):

1. **It is marked withdrawn.** Its outcome is failure, with the passing of the hard deadline as the reason.
2. **It leaves the inbox of every member that has not dealt with it.** They will not see it in `recv` and have nothing to answer.
3. **The votes already cast come to nothing.** They stay in the log as receipts and produce no result.
4. **Those who dealt with it, and the one who asked, are told.** Every member that voted on it, and the applicant or proposer behind it, receive a notice that it was withdrawn. A member that never saw it is not told: there is nothing for it to unlearn.

A withdrawn proposal stays in the log, marked as withdrawn. That somebody asked, and nobody answered in time, is itself a fact worth seeing.

## 10. Warnings

**Principle:** every warning is delivered to the member it concerns, as a system message, and shown to the owner in the views. The two see the same findings. The views display what the System has issued; they do not infer (D12).

A warning is a specialised message from the System. Its kind is `warning`, its body says what is waiting, and it names the message or package concerned. A member answers it only by doing the thing; it owes no reply of its own.

| Warning | Trigger | Ends when |
| --- | --- | --- |
| Reply overdue | the member owes an answer to an ask, is not `busy`, and has not answered by the `due` (D76) | the ask is answered, or withdrawn |
| Vote overdue | a proposal has waited for the member's vote longer than `vote_due` | the member votes, or the proposal is settled or withdrawn |
| Offer overdue | a package is offered to the member and it has not taken it by `offer_due` | the member takes the package, or the round ends |
| Delivery overdue | the member holds a package and its delivery time has passed without a delivery | the member delivers, sets a later time, or the package returns to `open` |
| Probe | the member has not been seen for longer than it declared, and is not `busy` | the member is seen again, or marked unreachable |

**A warning is issued once.** It is sent when its trigger is met and not again while the situation lasts (D50). A member that has not acted on it is either not there, in which case a second one would not reach it either, or has chosen to wait, in which case a second one would only cost it a turn. What ends the waiting is the hard deadline, and each hard deadline tells whoever needs to know.

A probe is not an overdue warning. It does not say that something was left undone; it asks whether the member is still there, and is its own kind.

Not issued, for now: a warning about mail that was never collected. When the member comes back, that mail and the probe are already at the top of what it receives. The behaviour is a switch in the configuration, off by default, to be revisited after real use (D13).

System messages are kept rare on purpose: each one costs the receiving agent a turn.

## 11. Work packages

### 11.1 What a package is

A **work package** is a record on the bus: one piece of work to finish, with who asked for it, who holds it and how far it has got. Messages talk about it; it is not itself a message. It is created and moved on by commands, and each change of state is an event (D23).

| Field | Content |
| --- | --- |
| `wp_id` | assigned by the bus; unique, never reused |
| `title` | one line |
| `spec` | self-contained: goal, paths involved, constraints, acceptance; free text that AgentHex neither reads nor checks |
| `paths` | the exact paths the work is expected to touch; locked when the package is taken |
| `requester` | the member that made it |
| `named` | the members the requester wants to do it; may be empty |
| `assignee` | the member that took it; empty until then |
| `state` | section 11.2 |
| `round` | `1` while the requester's offer stands, `2` once the package is open to all |
| `note` | the assignee's progress note: where the work stands and what comes next |
| `delivery_time` | optional; set by the assignee when it takes the package |
| `history` | the events that changed it: who, when, and why |

The specification lives on the bus, so the views can show it and whoever takes over finds it whole. AgentHex **records** the state of a package and enforces no workflow: it does not require an acceptance before anything, for example. What a requester accepts, and when, is left to the members.

### 11.2 States

| State | Meaning | Left by |
| --- | --- | --- |
| `offered` | round one: made and named to members; waiting for one of them to take it | a `take`; the end of round one; a `drop` |
| `open` | round two: any member may take it | a `take`; the end of round two; a `drop` |
| `taken` | an assignee holds it and is working | a `deliver`; a give-back; a `drop`; the delivery hard deadline; the assignee leaving |
| `delivered` | the assignee says it is done; the requester has not accepted it | an `accept`; a `rework`; a `drop` |
| `accepted` | the requester accepted it. Terminal. | |
| `dropped` | the requester gave it up. Terminal. | |
| `failed` | nobody took it in either round. Terminal. | |

A package is made `offered` when it names members and `open` when it names none. `rework` returns `delivered` to `taken` (I07).

### 11.3 Any member may make a package, and only a member can take it

Any member may make a package and name the members it wants to do it. That member becomes the assignee only by taking the package. Nobody is put under an obligation by being named (D39).

### 11.4 Hearing of a package

A member hears of a package only when something changes, and only through its inbox. It never polls for packages, and nothing about packages is added to what `recv` otherwise returns, so that a member's input stays as small as its mail alone (D38, D42).

Each change is announced by a short message that says what happened and names the package. The announcement is an ordinary `report` in the name of the member whose action it is, sent by AgentHex on that member's behalf when the command runs. The System's round is the one exception: it is announced by the System, because the offer is the System's.

Every delivery announcement, including a re-delivery, explicitly asks the requester to review the delivery and gives the commands to accept it (`wp accept`) or request changes (`wp rework --note`). The delivery note, if supplied, follows these instructions (D84).

| Change | Who is told |
| --- | --- |
| made and named | the named members |
| made and open to all | every present member |
| the System's round | every present member that is not `busy` |
| taken, delivered | the requester |
| accepted, dropped, put back into work | the assignee |
| given back, returned by the delivery hard deadline | the requester and every present member |
| failed | the requester alone |

**A command returns what it did.** A command that changes a package returns the package as it now stands, whole. A member that takes a package gets its specification and its note in the same call, and never has to follow with `wp show`.

### 11.5 Offering a package in two rounds

Members rarely refuse outright; the common case is silence. So a package is offered in two rounds (D41):

1. **The requester's round.** The requester names the members it wants, and the package is offered to them. They show that they take it by taking it; nothing else counts.
2. **The System's round.** If none of them has taken the package by the time the round has ended, the System offers it again, to every present member that is not `busy`.

If nobody takes it in the second round either, the package **fails**. It ends there, and the requester alone is told. The requester then knows that the work has to be done differently: split up, described again, or taken by the requester itself.

**When a round ends.** When every member offered has acknowledged the announcement without taking the package, or when the round passes `offer_hard_due`, whichever comes first (D43). An acknowledgement is only how a member shows that it has read the offer; taking the package is the one thing that counts as a yes.

Each round has its own `offer_due` and `offer_hard_due`, counted from the moment it starts, and the two settings belong to the package offer alone (D51). At `offer_due` each member offered that has not taken the package is warned once.

If there is nobody to offer the package to in the System's round, it fails at once (I05).

**The owner's log identifies both rounds (D70).** An invitation in either round carries an `offer` object in `log` and the panel's log API: `type` is `requester` or `system`, `round` is 1 or 2, `state` is `open` or `closed`, and `closed_at` is the recorded closing time in UTC or `null` while open (I80). The first round remains a `report` and the second remains an `offer`; message kinds and receipts do not change. Closing an invitation round does not require a receipt and is distinct from ending the package. Reopening the package creates a new invitation; it does not reopen the old log entry. These fields are absent from member `recv` output.

### 11.6 A package has no priority

Under competition for the members' time, every requester would soon mark its own package as most urgent, and the field would say nothing. How urgent a package is belongs in its specification and in the words of the requester, and each member judges for itself what to take first. AgentHex orders nothing by urgency (D44).

### 11.7 Delivery time

When a member takes a package it may say how long it expects to need. That is its own estimate and it is not required: nothing is set by the requester, and a package taken without one has no deadline (D52).

1. **At the delivery time** the assignee is warned once. It may then set a later delivery time with one call, `wp extend`, as often as it keeps to this.
2. **`delivery_hard_due` after the delivery time**, if the package is neither delivered nor extended, it returns to `open`: its locks are released, the assignee is told that the package is no longer its own, and any member may take it.

So a package is taken away from its assignee only when the assignee was warned and did not answer. The note it left stays on the package, and whoever takes it next finds the work as it was left. A member that cannot read while it works must say a delivery time long enough for the whole task.

### 11.8 Dropping a package, and giving one back

Only the requester may drop a package, with `wp drop`, and the reason is required. It may do so in any state but the terminal ones, including while the package is being worked on: what it asked for may have changed, and stopping early costs less than finishing and being refused. Dropping releases every lock of the package, and the assignee is told, with the reason (D45).

The assignee cannot drop a package, but it can give one back with `wp release`, with a note saying why. The package returns to `open` and the note reaches the requester with the announcement.

### 11.9 The progress note

The assignee keeps a short note on each package it holds: where the work stands and what comes next. `wp note <id> "..."` writes it and returns the note as it was. It is written at milestones and before a long task, never on a schedule.

## 12. Locks

A lock is a cooperative record. It says that a path is taken, and by which package; it stops nobody. Members respect it because the skill tells them to.

**Every lock belongs to a package.** There are no locks outside one. The package is the reason for the lock, so a lock carries no purpose of its own: its purpose is the package's specification. The member holding the package holds its locks with it (D48).

**What can be locked.** An exact path: no `*`, `?` or `[`. A directory is not locked as a whole, only the files named. The path is taken relative to the workspace root, may not escape it and may not be the root itself. Keys are case-folded, so two spellings of one path cannot both be locked on Windows.

Whether directories should be lockable is left open until the pilot. AgentHex measures how often the exact paths get in the way: how many files a package locks, and how large a share of their folder they are.

**Claiming.** Taking a package claims its paths, all or nothing: if any path is held by another package, the take fails, the member is not made assignee, and the answer lists every conflict with the package and member holding it. A path held by the same package is claimed again without complaint. The assignee may add more paths while it holds the package (I08).

**When another package holds the path.** The member asks for it in a message, and the holder decides: it finishes, or gives its package back. Nobody takes a lock from a package. Only the owner may force a release, which takes the lock out of the package that held it.

**Release.** The assignee releases a path when it no longer needs it. AgentHex releases a package's locks by itself when the package ends or loses its assignee: on `accepted` and `dropped`, when the package returns to `open`, and when the assignee leaves or is ejected. Locks stay through `delivered`, so that the assignee can still act on a rework (I10). A package whose assignee is unreachable keeps its locks untouched, and they pass to a successor with the package.

**A small change.** A one-line fix needs a package too, so that it has something to hand over and something to show in the views. It costs one call: a package may be made and taken in the same command, with its paths.

## 13. Configuration

Thresholds and switches are configuration stored on the bus. Only the owner may change them; members can look. Every change is announced to all members as a system notice, so that nobody keeps acting on an old deadline (D14). A setting belongs to one thing: the deadline of an ask, of a proposal and of a package offer are set apart, and none of them reuses another's value (D51).

| Setting | Meaning | Initial value |
| --- | --- | --- |
| `kinds` | the kinds members may use, each with whether a reply is owed and its default deadline | `question` (a reply), `report` (nothing) |
| `due.<kind>` | default `due` for messages of that kind | `question`: 10 min; others: none |
| `hard_due.<kind>` | when an ask of that kind is withdrawn because it was not answered (D36) | `question`: 15 min (P09) |
| `ask_hold` | how long the holder of an ask keeps it to itself | 3 min (P08) |
| `vote_due` | how long a proposal may wait for a vote before the warning | 10 min |
| `vote_hard_due` | how long a proposal may wait before it is withdrawn (D31) | 60 min (P07) |
| `offer_due` | when a member that has not taken a package it is offered is warned | 10 min (P11) |
| `offer_hard_due` | when a round of offering ends with nobody taking the package | 15 min (P11) |
| `delivery_hard_due` | how long past its delivery time a package may stay undelivered | 60 min (P12) |
| `probe_factor` | the probe's deadline, as a multiple of the declared interval | 1 (P03) |
| `busy_max` | the longest a member may declare itself `busy` for (D46) | 30 min (P10) |
| `warn_uncollected` | warn a member about mail it never collected (D13) | off |
| `advice.min_samples` | how many cases a rule of the advice needs before it speaks (section 16.3) | 5 |
| `advice.too_short_share` | the share of repeats that means a deadline is too short | 0.5 |
| `advice.too_long_share` | the share that means a hold is too long | 0.5 |
| `advice.late_share` | the share of late answers that means a deadline is out of step with how long answers take | 0.25 |
| `advice.came_back_share` | the share of unreachable members that come back which means the presence rule is too eager | 0.5 |
| `advice.folder_share` | how much of its folder a package locks before directories should be lockable | 0.8 |

Initial values are first guesses. They exist to be changed on the evidence of the pilot.

## 14. Commands

### 14.1 The contract

The contract is the command line, its JSON output and the bus-directory convention. The backend is one implementation of it (D17).

- One executable, `agenthex`, on `PATH`.
- Every command prints UTF-8 JSON. Exit codes: 0 success, 1 failure, 2 bad arguments. A failure prints `{"ok": false, "error": {"code", "message", "details"}}`. Errors are data.
- Commands find the bus by walking up from the current directory; `--bus DIR` and an environment variable override. For `join` and `join --status`, when neither `--bus` nor `AGENTHEX_BUS` is given, `--key` locates the bus across registered buses (and the current directory's bus, if any) without needing the working directory beforehand (D83, I92).
- A member passes `--as ROLE` on every call. Its credential is read from the file saved at admission.
- A call that would change something fails with `agenthex_not_running`, and changes nothing, while AgentHex is not running; `recv` and the lookups still answer (section 6.4).
- A command that changes a package returns the package whole.

### 14.2 The commands

| Who | Command | Note |
| --- | --- | --- |
| Owner | `create --workspace DIR` | makes a bus: its directory, the System, a place on the clock; shows the key once. Also on the control panel. Only while AgentHex is running. |
| | `key rotate` | new key, old one invalid |
| | `config set <key> <value>` | changes a setting and announces it |
| | `admin release <path>... --reason "..." --confirm <first path>` | takes locks off paths, whichever package holds them; the reason is recorded; the first path is given again as the confirmation |
| | `admin eject <role> --reason "..."` | removes a member; confirmation |
| | `close` | puts the bus into `closing` |
| | `destroy` | control panel only; a closed bus; a second confirmation |
| Applicant | `join --as ROLE --profile FILE --key KEY [--succeed ROLE]` | starts a join request; locates the bus from `--key` alone unless `--bus` or `AGENTHEX_BUS` is given, and returns `bus` and `workspace` (D83) |
| | `join --status <id> --key KEY [--wait <sec>]` | the outcome; locates the bus from `--key` alone, returns the credential once, plus `bus` and `workspace` (D83) |
| Member | `send --to <role[,role]|all> --kind <kind> [--answer one|each]` | `--body` or `--stdin`; `--reply-to`, `--tag`, `--due` |
| | `recv [--wait <sec>] [--limit <n>]` | what has not been acknowledged, in the order of section 7.5 |
| | `ack <msg_id> [--note "..."]` | idempotent; refused for anyone who is not a recipient |
| | `vote <msg_id> --accept` or `--reject "reason"` | the receipt of a proposal |
| | `end --note "..."` | proposes to end the session |
| | `roster` | who is present, with profiles, states and `busy` |
| | `busy <duration> --note "..."` | declares a long task |
| | `wp open <title> --spec <text|@FILE> [--named role,...] [--path p]... [--take [--in <time>]]` | makes a package; with `--take` takes it in the same call |
| | `wp take <id> [--in <time>]` | takes it, claims its paths, returns it whole |
| | `wp note <id> "..."` | writes the progress note, returns the one before |
| | `wp deliver <id> --note "..."` | hands it over |
| | `wp release <id> --note "..."` | gives it back to `open` |
| | `wp extend <id> <time>` | sets a later delivery time |
| | `wp accept <id>` | requester only |
| | `wp rework <id> --note "..."` | requester only; back to `taken` |
| | `wp drop <id> --reason "..."` | requester only |
| | `wp show <id>`, `wp list [--state STATE]` | anyone |
| | `lock add <wp_id> <path>...`, `lock release <wp_id> <path>...`, `lock list` | paths of a package the member holds |
| | `leave --handoff "..."` | departs |
| Anyone | `config` | lists the settings |
| | `log [--tag T] [--after <id>] [--limit <n>]` | the owner's log with receipts and structured package invitations (section 11.5); the limit keeps the newest; still readable without a credential |
| Owner | `agenthex` | starts the platform and opens the control panel in a browser |
| | `monitor [--once] [--json] [--locks] [--show ID] [--role R] [--package ID]` | the read-only view in the terminal. It prints text, not JSON. |
| | `metrics` | the figures and the advice (section 16.3). A read. |

## 15. Data model

The store is SQLite in WAL mode. All writes run in one `BEGIN IMMEDIATE` transaction, the settling and the operation together.

| Table | Content |
| --- | --- |
| `bus` | state; hash of the key |
| `settings` | key, value, time of the last change |
| `members` | role, platform, profile, declared interval, state, last seen, `busy` until and its note, credential hash, admitted at |
| `messages` | id, time, sender, kind, body, `reply_to`, tag, `about`, answer mode, deadlines, holder and hold, withdrawn at |
| `receipts` | one row per message and recipient: time, `verdict`, note |
| `packages` | section 11.1 |
| `locks` | path key, display path, the package that holds it, time claimed |
| `events` | id, time, kind, what it is about, who did it |
| `pending` | the deadlines of section 6.3: rule, what it is about, due at, settled at |

An inbox is not a table. What a member sees is its receipts that are missing, less what section 7.5 leaves out.

## 16. Views

### 16.1 Three views

| View | Of what | Writes |
| --- | --- | --- |
| Control panel | every bus: where it is, its state, how many members are present | creates and destroys buses; the owner's alone |
| Panel | one bus: everything below | nothing, except when the owner gives one of the owner's commands |
| Monitor | one bus, in the terminal | nothing |

The predecessor's monitor and panel carry over (see [the design record](design-comm-framework.md)). What changes:

- Convention-based inference is removed. The views show what AgentHex has recorded and what the System has issued, and infer nothing.
- The panel is no longer purely read-only: the owner's commands of section 8.10 are given on it. Each is one write of its own, like a command, and asks for its confirmation. With no owner's command given, the panel leaves the bus byte for byte as it was.
- No view ever triggers a settling (D53).

### 16.2 What the panel and the monitor show

- The roster: each member's state, whether it is `busy`, and how long it has been quiet against its declared interval.
- Proposals awaiting votes, and who has not voted.
- Members being probed, unreachable or `busy`, and the packages they hold.
- Packages by state: who they are offered to, who holds them, how far they are from their delivery time.
- Locks, grouped by package.
- The message flow and the timeline, with system events (join, leave, unreachable, back, replaced) among the messages. The timeline offers multiple time scales (`all`, `24h`, `1h`, `5m`, and a custom range selected by dragging on the timeline or entering bounds), loads minimal event records without message bodies so long buses remain readable, and fetches a message's full detail on demand when selected (D74, I85). Each member's `busy` intervals appear as horizontal bars along its lane, with active `busy` intervals split into elapsed (`start → now`, solid) and remaining declared (`now → until`, dashed) segments, and hover tooltips showing the interval details (D78, I89). The current-time marker keeps one place on every scale but `custom`: the window shows a headroom of the future to the right of `now` that the scale alone decides, so a `busy` being declared or ending moves nothing, and the dashed part of a `busy` longer than the headroom is cut at the right edge (D82, I91).
- The log API identifies package invitations by their requester/System type, round and recorded open/closed state, even when an invitation has no receipt (section 11.5).
- Warnings issued.
- The settings.

A card's heading carries its title, its count and, where the card has a note on how it is to be read, an info button at its end. The note is shown while that button is pointed at or focused, and the heading itself stays short (D73, I84).

The panel remembers owner view preferences across visits through a general `resume` mechanism (D75, I86), including each bus's timeline scale and custom window and the open/collapsed state of collapsible cards (D77, I88). Packages, Locks and Message log are collapsible cards: Packages starts expanded, while Locks and Message log start collapsed (D77).

The page keeps the predecessor's rules: all text is inserted as text and never as markup, one node per message, member and lock updated in place, and no request to any other origin.

### 16.3 Metrics and advice

AgentHex keeps track of how the bus is used and shows it to the owner, so that settings are changed on evidence and not on guesswork (D32). All of it belongs to AgentHex; the views only display the result.

1. **Record.** AgentHex counts what happens on the bus. Every figure is a count of events, or of time between two events.
2. **Present.** The views show these as figures and charts over time.
3. **Advise.** On top of the figures AgentHex states advice about the settings, in the way a profiler reads its own traces and points at what to look at.

An advice is always explicit about its ground: it names the setting, the numbers it was read from, and the rule that was applied. The rules are written down and their thresholds are settings, like every other value that cannot be known before real use. The owner decides; AgentHex never changes a setting on its own.

Advice is for the owner alone. It appears in the views and is never sent as a message: only the owner can change a setting, a system message costs a member a turn, and a member told that a setting is wrong might act on it (D33).

| Setting | Figures | Read for |
| --- | --- | --- |
| `ask_hold` | how long each ask waited for its answer, as a distribution; how many holds ran out and were answered by another member; how many later answers were refused | a hold too short, when holds often run out; too long, when asks often wait the whole hold and are then answered at once by someone else |
| `vote_due`, `vote_hard_due` | how long each proposal took to pass; how many were withdrawn, and how many of those were made again and then passed | a hard deadline too short, when withdrawn proposals pass when made again |
| `due.<kind>`, `hard_due.<kind>` | how many asks of each kind were answered late and how late; how long each ask waited before it was withdrawn; how many withdrawn asks were sent again and then answered | a deadline out of step with how long answers really take; a hard deadline too short, when withdrawn asks are often sent again |
| `offer_due`, `offer_hard_due` | how many packages were taken in each round; how many failed | an offer too short, when packages fail and are then made again and taken |
| `delivery_hard_due` | how many packages were returned by it, and how many of those were then taken and delivered | a deadline too short, when returned packages are taken at once by someone else |
| `probe_factor`, the declared intervals | how many probes were answered, and how many ended in a member marked unreachable that later returned | a presence rule too eager, when unreachable members keep coming back |
| `busy_max` | how many declarations were cut to the cap | a cap too small, when declarations are often cut |
| locks | for each package, how many files it locks and what share of their folder they are | whether exact paths are enough, or packages often lock most of a folder and directories should be lockable |

The waiting time of an ask runs from the moment it is sent to the moment its answer arrives. It is also shown in its three parts, the receiver's own delay in fetching it, the hold, and the time spent answering, so that a long wait can be read at once.

The bus panel shows the counts, timing distributions, lock coverage and evidence for advice returned by the metrics endpoint. It loads them when the owner opens the figures and advice section (I75).

### 16.4 The interface of the pages

The pages are one page served by the platform, with two routes on the hash: `#/` the control panel and `#/bus?w=<workspace>` the panel of one bus. It fetches JSON, and changes nothing but through the owner's commands:

| Request | What it does |
| --- | --- |
| `GET /api/buses` | the platform, running or not, and every bus with its state and member counts |
| `POST /api/buses` | makes a bus in a workspace; answers the key once |
| `POST /api/workspaces/pick` | opens the system folder chooser on this machine and returns an absolute path, or null on cancellation; requires the page token and creates no bus |
| `POST /api/buses/destroy` | destroys a closed bus, with the second confirmation |
| `GET /api/bus/status?w=` | what `status` shows, with the settings, the packages and the locks |
| `GET /api/bus/log?w=` | the log, as the `log` command gives it; `msg_id=<id>` asks for one message |
| `GET /api/bus/metrics?w=` | the figures and the advice |
| `POST /api/bus/command` | runs one of the owner's commands on the bus |

The server listens on the loopback address only, accepts no `Host` header but its own, and answers no POST that does not carry the token it gave its own page (I59 to I61).

## 17. Telling agents how to join

### 17.1 The skill

The skill belongs to the tool. A release is two things: the executable and a `SKILL.md`. Each platform's own skill installer puts the skill where that platform looks for it (D18).

The control panel displays the absolute path of the running installation's `SKILL.md` with a copy button (D72). The read-only `/api/buses` response includes it as `platform.skill_path`. Copying reports success; if clipboard access fails, the path is selected for manual copying. Labels and feedback follow the page language. This changes no bus or registry state.

`SKILL.md` is the single entry for agents. It is generic and contains no secrets. It states:

- the profile format and the join procedure;
- the Codex on Windows sandbox access workaround: bus calls outside permitted paths need execution-tool escalation, and an unreadable SQLite candidate can surface as `bad_key` (I93);
- that every operation is one call that returns what was done, so the agent works on what it has and reads when it has finished what is in hand;
- the obligation to check the bus at the declared interval, and how to keep doing it on each platform;
- that every call is proof of life and ends a `busy` declaration, a `recv` that is waiting included: to declare `busy` before a long task, and to keep no `recv --wait` armed while it stands;
- that acknowledging only confirms receipt, and that an offer the agent will not take is acknowledged all the same;
- how to vote, and that a proposal is a question and not a decision announced;
- that system messages come first and what to do about each;
- the two kinds of task: what can be settled in a reply is an ask, and what has to be handed over is a package;
- that a lock belongs to a package, and how to keep the progress note;
- how to leave;
- which commands are the owner's.

With the skill installed, the owner's first message to a session is one sentence: read the AgentHex skill, join as a role, here is the key, these are your responsibilities.

### 17.2 How a member keeps receiving

Platforms differ in whether a session is woken by a message (D47):

- **ZCode, Antigravity.** A session is woken. A background `recv --wait 300` returns when a message arrives and wakes the session; the agent handles the message and arms the next one. It keeps receiving while it works, and needs `busy` only for a long step in the foreground.
- **Codex.** A session is not woken; the agent cannot read until its current step is over. The agent runs `recv --wait 45` between work steps, and declares `busy` before a long task, with a delivery time long enough for the whole task when it holds a package.

## 18. Engineering

### 18.1 Layout

The first version is built from the predecessor's Python code (D17). That code is the starting material and not something to move out as it is; the plan is the specification, and where the two conflict the plan wins. What the predecessor has and the plan keeps: the store in SQLite with receipts apart from content, recipients fixed when a message is sent, errors as data, the lock canonicalisation, the monitor's rendering and the panel's page.

The code is laid out after the line of section 6.1 (I01): a store; the events; the settling with its deadline table; one module of rules for each subject of sections 7 to 12; the commands, each a thin wrapper that settles, runs a rule and prints; the platform, which keeps the clocks and serves the pages; the monitor.

### 18.2 One executable

The deliverable is a single executable named `agenthex`, placed on `PATH`. It must not need Python or any package manager at run time, because the shells of the different platforms cannot be assumed to have them. That build has not been tried yet; if it proves impractical, the fallback is `uv tool install` from a local directory, which needs no publication either.

### 18.3 Tests

- **An injectable clock.** No rule is tested by waiting.
- **Scripted members.** They exercise every interleaving of the protocol: concurrent joins, a dead member holding a proposal, a false "unreachable" that recovers, succession, two members that `recv` the same ask at once, a holder that never answers.
- **The settling by itself.** With the clock moved past each deadline in turn, and with several deadlines passed together, each rule runs once, in order, and a deadline that no longer means anything does nothing. Deadlines are also settled while no member calls, by a timer started by hand for the test (`agenthex timer --bus DIR`); two settlements of one bus that overlap do no harm.
- **A read-only proof for the views.** A byte-for-byte comparison of the database and its write-ahead log before and after the monitor runs and the panel is read with no owner's command given. A read in WAL mode may create the log and the shared-memory index beside the database; what is compared is the bytes of what existed before, as the predecessor found (I48).
- **The timer experiment.** With `tools/timer_experiment.py`, on each platform, in three calls: `spawn`, which starts a process from inside the call; `check`, a minute later, which tells whether it is still running; `stop`. What it found on ZCode is in section 6.4.
- **The monitor in a real console, and the panel in a real browser.**
- **Timeline control regressions.** `node --test tests/test_timeline_ui.cjs` checks SVG visibility, the busy bar segments, preservation of custom range drafts across polls, and that a live scale keeps `now` in one place whatever busy periods are active (D82). This uses Node's built-in test runner; the shipped platform still has no runtime dependencies beyond Python.

### 18.4 Trust model

On one machine, under one operating-system account, there is no real security boundary: every local process can read the bus directory. Keys, credentials and confirmations exist to prevent mistakes, not malice. The skill tells agents plainly which commands are not theirs to run.

The control panel and the panels listen on the loopback address only and accept only their own `Host` header, as the predecessor's panel does. On Windows they bind exclusively, so a second one on the same port fails with a clear message. A request that would change something must carry a token that only the page served by AgentHex has (I14).

## 19. Roadmap and acceptance

**The timer experiment** of section 18.3, on each platform, with its result written down. ZCode is done (section 6.4), and that result is why the clock is the platform's (D66). Codex and Antigravity are to be tried by the owner, from a session on each: `python tools/timer_experiment.py spawn --dir <an empty directory>`, then a minute later `python tools/timer_experiment.py check --dir <the same directory>`, then `stop`.

| Stage | Content | Accepted when |
| --- | --- | --- |
| **S1 The core of a bus** | store, events, settling and its deadline table; messages and receipts; asks with their holds; presence, probes and `busy`; proposals, voting, withdrawal; joining, leaving, succession, ending a session; the settling by itself, with no member calling (until S3 a timer started by hand stands in for the platform's clock) | the scripted-member tests cover every rule of sections 6 to 10; the settling test and the timer test pass |
| **S2 Packages and locks** | packages with every state and command; the two rounds; the delivery time; locks; the progress note; the events the metrics need | the scripted-member tests cover every rule of sections 11 and 12 |
| **S3 The platform** | one platform keeps the clock of every open bus, with a registry, the control panel, the panel of one bus with the owner's commands, the terminal monitor, figures and advice, and stopped-bus behavior | the read-only proof passes, the views are tested in a real console and browser, a second bus in a workspace is refused, deadlines are kept with no member calling, and no member's call changes a stopped bus |
| **S4 Delivery** | `SKILL.md`; the single executable; installing it, set to start with the machine or at login; the documentation | after installing on a clean machine, the whole flow can be run from each platform's shell |
| **S5 Pilot** | a small real task with two or three platforms, beside the predecessor | the owner is satisfied and chooses the moment to switch |

S1 finished is already usable: members can coordinate by message with membership and presence. Packages are a layer on top of that.

Settings are expected to change during and after the pilot; that is what they are for. The pilot also decides whether directories become lockable.

**Local acceptance (2026-11-29).** The automated suite covers read-only views, deadlines without member calls, stopped-bus writes and the one-bus rule. The browser workflow was exercised in Edge with temporary workspaces. The monitor was exercised in a Windows console with pause, refresh and quit while checking the database and existing WAL byte for byte. Python checkout and wheel installs were verified in temporary tool directories.

## 20. Not in scope

- More than one machine.
- Telling whether the process of an agent exists.
- Reaching into a platform to wake an agent that has stopped polling. An agent that stops checking the bus is treated as unreachable.
- Enforcing a work-package workflow.
- A priority on a package.
- A security boundary against a malicious agent.
- The owner sending messages to members.
- Telling the owner something while no view is open.
- Directory locks, until the pilot has measured the need.

## 21. Decision log

### 21.1 Settled with the owner

All decisions were taken in discussion with the owner: D01 to D19 on 2026-11-24, D20 to D49 on 2026-11-25, D50 onwards on 2026-11-26. "Agreed" means the owner confirmed it explicitly.

| # | Topic | Decision | Status |
| --- | --- | --- | --- |
| D01 | Scope | several agent platforms, one machine | agreed |
| D02 | Centre | the bus is the core: created first, independent of every agent | agreed |
| D03 | Admission | every present member must accept; one rejection refuses | agreed |
| D04 | Invitation | the bus key, shown once and stored hashed, used only to join; no invitation records | agreed |
| D05 | Role names | unique among present members; duplicates judged by the members, who can call `roster` | agreed; the roster no longer travels with the request (D26) |
| D06 | Identity | admission issues a per-member credential | agreed |
| D07 | Presence | normal traffic is proof; probe only after the declared interval; unanswered probe means unreachable | agreed |
| D08 | Process | replaced by D53 | replaced |
| D09 | Leaving | takes effect at once, no confirmation, handoff required | agreed |
| D10 | Unexpected exit | the trail exists beforehand: locks that say what they are for, a note kept up to date | agreed; carried by D48 and D49 |
| D11 | Takeover | only by joining again under the same role name; what the predecessor held is inherited; predecessor revoked; owner may force-release | agreed |
| D12 | Warnings | delivered to the member concerned, ahead of other mail; the owner sees the same | agreed |
| D13 | Uncollected mail | no warning for now; a switch, off by default | agreed |
| D14 | Settings | thresholds are bus configuration; only the owner changes them; changes are announced | agreed |
| D15 | Session end | a proposal accepted by every present member; the owner may close at any time | agreed |
| D16 | Removal | owner only, with a recorded reason and a confirmation | agreed; the reason is kept with the event of the override (I57) |
| D17 | Delivery | one executable on `PATH`, not a library; first built from the existing Python code; the backend may change | agreed |
| D18 | Skill | belongs to the tool; shipped as `SKILL.md`; installed by each platform's own installer | agreed |
| D19 | Name and licence | AgentHex; open source on GitHub; MIT | agreed |
| D20 | Receipts | one receipt per recipient, for direct and broadcast messages alike; a message is safely received when every recipient has acknowledged | agreed |
| D21 | Kinds | start with two, chosen by what the recipient owes: `question` (a reply) and `report` (nothing); new kinds are added when real use asks, each stating what is owed and its default deadline; a workflow stage is not a kind | agreed |
| D22 | System | the bus is the channel; the System is a special member that no AI plays and that sends every system message; lookups go to AgentHex in commands, never to the System in messages | agreed |
| D23 | Work package | a record on the bus, with an assigned id, a spec stored on the bus, at most one assignee and a recorded state; AgentHex records its state and enforces no workflow | agreed |
| D24 | Agent and member | an agent is a platform session and exists for the bus only at the boundary of joining and leaving; a member is a seat on the bus, and every rule of the bus is about members; one agent holds at most one seat at a time | agreed |
| D25 | Proposal and probe | specialised messages, not tables: the System is the sender, a vote is a receipt with a verdict, a probe is answered by an acknowledgement; a proposal's content is its body | agreed |
| D26 | What a member sees | `recv` returns only what the member needs to act; fields that only AgentHex uses are left out | agreed |
| D27 | Unanimity | a proposal needs the acceptance of every member on the bus when it was made, and nobody agrees by being absent; a member does not vote on its own succession | agreed; a member that only becomes unreachable still owes its vote, one that is gone for good no longer counts (I34) |
| D28 | Meaning of a proposal | a question asked because the sender does not know the other members' situation; what the sender knows to be fine and that only affects the others is a `report` | agreed |
| D29 | A missing vote | waits: a member that becomes unreachable neither passes nor fails a proposal, its vote passes to a successor, and only the hard deadline withdraws a proposal | agreed |
| D30 | Withdrawal of a proposal | past its hard deadline it is marked withdrawn, leaves the inbox of every member that has not dealt with it, its cast votes produce nothing, and only those who voted and the one who asked are told; it stays in the log | agreed |
| D31 | Proposal deadlines | `vote_hard_due` is one setting, changed by the owner only; the same for every proposal, and never set by the applicant or proposer | agreed |
| D32 | Metrics and advice | AgentHex records how the bus is used, shows it to the owner as figures and charts, and states advice about the settings; each advice names its setting, its numbers and its rule, and the rules' thresholds are settings; the owner decides and AgentHex changes nothing on its own | agreed |
| D33 | Who sees advice | the owner alone, in the views; advice is never sent as a message | agreed |
| D34 | Asks and informs | an ask owes a reply and is withdrawn past its hard deadline, with the sender alone told that the receiver did not respond; an inform owes nothing and is never withdrawn; the class follows from the kind | agreed |
| D35 | An ask with several receivers | the sender chooses whether one answer is enough or every receiver answers; when one is enough, the first member to receive the ask holds it, other members are not returned it meanwhile, the first answer settles it and later answers are refused, and an unanswered hold ends with its hold time; members make no decision about any of this | agreed |
| D36 | Hard deadline of an ask | `hard_due.<kind>`, set apart from `due.<kind>`, by the owner, for each kind that owes a reply; its figures are shown with the others | agreed |
| D37 | Two kinds of task | an ask and a work package are told apart by their deliverable: the reply itself, or something to be handed over and followed; a message may mention a package but never puts one on anybody; the rule lives in `SKILL.md` | agreed |
| D38 | Packages and commands | a member hears of a package through its inbox, by a short `report` in the name of the member whose action it is, and never polls for packages; a command that changes a package returns the package whole, so taking one needs no second call | agreed |
| D39 | Who a package is addressed to | any member may create a package and name the member it wants to do it; that member becomes the assignee only by taking the package, and nobody is put under an obligation by being named | agreed |
| D40 | A named member that does not take | replaced by D41 | replaced |
| D41 | Offering a package | two rounds: the requester names the members it wants, then, if none has taken it once they have all dealt with the offer, the System offers it to every member present; if nobody takes it then, the package fails and the requester alone is told | agreed |
| D42 | Hearing of packages | only by a message when something changes; nothing about packages is added to what `recv` otherwise returns | agreed |
| D43 | End of a round | when every member offered has acknowledged the announcement without taking the package, or when the round passes `offer_hard_due`, whichever comes first | agreed |
| D44 | Priority | a package has no priority: under competition every requester would claim the highest, and how urgent it is belongs in its specification | agreed |
| D45 | Drop and give back | only the requester drops, with a required reason, in any non-terminal state; the locks go and the assignee is told; the assignee may give a package back to `open` with a note | agreed |
| D46 | `busy` | suspends the promise to keep checking for a declared time: no probe, not offered work, still owes its votes, ended by the member's next call, and after it ends the usual presence rule applies | agreed |
| D47 | Platform wake-up | a session is woken by a message on ZCode and Antigravity, and not on Codex, where a member cannot read until its current step is over; Codex issue 15723 is open | agreed |
| D48 | Locks | every lock belongs to a package; the rest of the design is left to be led | agreed |
| D49 | Progress note | the note lives on a package, not on a member; the assignee writes it with one call that also returns what it was; on an unreachable state nothing moves, and on leaving the handoff becomes the final note of every package held, which return to `open` | agreed |
| D50 | Warnings | reply overdue, vote overdue, offer overdue, delivery overdue and probe; each is issued once, when its trigger is met, and never repeated; the hard deadline is what ends the waiting | agreed |
| D51 | Settings do not share | a setting belongs to one thing; the deadlines of an ask, a proposal and a package offer are set apart and none reuses another's value | agreed |
| D52 | Delivery time | set by the assignee alone when it takes a package, and optional; at the delivery time it is warned once and may set a later time; `delivery_hard_due` after that time, an undelivered package returns to `open` with its locks released and the assignee told | agreed |
| D53 | The clock | AgentHex settles each bus on the clock as a command would; it exists for punctuality and for one code path, no view ever triggers a settling, and nothing is lost when it is not running (replaces D08) | agreed; one process for each bus became the platform's clock in D66 |
| D54 | Triggers, rules, events, state | a trigger is a command or a passing deadline; a rule decides; an event is an appended fact; a command changes state only through an event; the state is kept in tables and events are not replayed | agreed |
| D55 | A bus is the unit | creating a bus makes at the same time its directory and store, the System as a member, and its place on the clock; none of them is set up apart from the others | agreed; the clock is the platform's since D66 |
| D56 | AgentHex as a platform | AgentHex is one platform of any number of independent buses; a control panel above the buses lists and creates them, and each bus has its own panel and monitor; the control panel is the owner's alone | agreed |
| D57 | Form | AgentHex is a local web application: the control panel and each bus's panel are pages served on the machine and opened in a browser | agreed |
| D58 | Whose clock | each bus keeps its own timer and the platform process settles nothing, so that closing the control panel stops no clock | replaced by D66, which keeps what it asked for by other means |
| D59 | The timer's life | it stops by itself when its bus closes; if it dies otherwise it is to be brought back without the owner; how it is built is left to be led | replaced by D66: the clock is started with the machine or at login |
| D60 | Registry | AgentHex keeps one registry of its own, under the user's home directory, holding where each bus is and whether it is open or closed, and nothing else; AgentHex may write that directory besides a bus's own | agreed |
| D61 | How decisions are split | the macro design is settled in discussion with the owner; how it is built is left to whoever builds it, and a question goes to the owner only when it changes what the owner or a member would see, or asks for a trade the owner should weigh | agreed |
| D62 | Where a bus is made | in a workspace whose path the owner gives on the control panel or picks from those the registry already knows; never apart from a workspace | agreed |
| D63 | Destroying a bus | only by the owner, from the control panel, only in the `closed` state, with a second confirmation, and removing only what AgentHex made | agreed |
| D64 | One bus per workspace | a workspace has at most one bus, open or closed; a second one is refused outright | agreed |
| D65 | Overdue first | a message that is overdue is raised in priority: `recv` returns warnings before other system messages, and those before ordinary mail | agreed |
| D66 | Who keeps the clock (O1) | AgentHex is installed to start with the machine or at login and keeps the clock of every open bus; closing the control panel stops no clock (replaces D58 and D59) | agreed |
| D67 | A stopped bus | while AgentHex is not running a bus is `stopped`: it takes no write from a member or an applicant, `create` is refused, lookups still answer, and `recv` answers without changing anything; `stopped` is not a stored state and is not `closed` | agreed |
| D68 | Time while stopped | it runs: deadlines are absolute, and when AgentHex starts again the first settling settles whatever ran out meanwhile | agreed |
| D69 | Busy with work | rename `away` to `busy`: a member is working, typically on a package it has taken, and declares how long it cannot attend to new messages. During that time it is not probed or offered new work; the mark tells peers to avoid interrupting it. This is not a temporary departure or a handoff. The existing duration cap, votes, queued messages and next-call ending rule remain. AgentHex does not automatically eject members. | agreed, 2026-11-29; renames D46 |
| D70 | Owner invitation log | The owner's log exposes the invitation type, round and recorded closing state for both package-offer rounds, without interpreting message bodies or adding fields to member inboxes. | agreed, 2026-11-29 |
| D71 | Choose a workspace folder | The control panel offers folder selection when creating a bus, retaining manual path entry. Choosing a folder fills the path without creating a bus. | agreed, 2026-12-02 |
| D72 | Copy the skill path | The control panel offers a button to copy the absolute path of AgentHex's bundled skill file, helping the owner install it on an agent platform. | agreed, 2026-12-02 |
| D73 | A card's note behind an info button | The note on how a card is read, such as the timeline's, is not written out in the card's heading: written out, the notes crowded the page. Each sits behind an info button at the end of its heading and is shown when the owner points at the button. | agreed, 2026-12-02 |
| D74 | Multi-scale timeline with minimal events | The timeline supports five scales: `all`, `24h`, `1h` (default), `5m`, and `custom` (via direct drag-to-zoom on the timeline or explicit bounds). The message log continues to load the newest 200 full messages by default, while the timeline loads the bus's full stream of minimal events (only the fields needed to render) and fetches full message details on demand when an event is selected. | agreed, 2026-12-02 |
| D75 | General panel resume | The web panel maintains a reusable `resume` concept that remembers the owner's view state across reloads and visits (starting with the timeline scale and custom window), extensible to future panel preferences without modifying bus state or the registry. | agreed, 2026-12-02 |
| D76 | Sending to busy members | Messages to a `busy` member are still allowed and queued, but `send` returns `busy_recipients` (`role`, `until`, `note`) whenever any recipient is `busy` so the sender knows not to expect an immediate reply. When an ask's `due` passes, `reply_overdue` warnings are skipped for recipients that are currently `busy`; `hard_due` withdrawal, `vote_overdue`, and `delivery_overdue` continue as before. | agreed, 2026-12-03 |
| D77 | Collapsible Packages, Locks and Message log cards | On the bus panel, Packages, Locks and Message log are each collapsible cards so long lists do not crowd the page. Packages starts expanded; Locks and Message log start collapsed. | agreed, 2026-12-03 |
| D78 | Busy bars on the timeline | The bus panel's timeline displays each member's `busy` periods as horizontal bars on its lane (under reply links and message dots). An active `busy` period is split into two segments: `start → now` as a solid bar (elapsed) and `now → until` as a light dashed bar (expected remaining). Hovering a bar shows a tooltip with the role, time range, duration, `note`, and status/end cause (no drawer on click). `member.busy` events record `note`, and ending an active `busy` early records `member.busy_ended`; older buses without these fields fall back to inferring ends from later member activity or `until`. | agreed, 2026-12-03 |
| D79 | Automatic receipts for notices, informs, probes and replies | While AgentHex is running, `recv` automatically records receipts for messages that owe no further action (`notice`, `warning`, `probe`, and member informs that are not package-offer announcements), and `send --reply-to <id>` records a receipt for `<id>` when the caller is a recipient and `<id>` is not an open proposal. Proposals, asks, and package offers still require `vote`, reply, or explicit `ack`/`take`. On a `stopped` bus, `recv` stays a pure look and writes nothing. | agreed, 2026-12-03 |
| D80 | Re-delivering a delivered package | The assignee of a `delivered` package may call `wp deliver` again (with an optional `--note`) to update the delivery and notify the requester without waiting for `wp rework`. | agreed, 2026-12-03 |
| D81 | Reducing bus noise and false warnings | Package lifecycle notifications omit the acting member itself; ending an offer round withdraws unacknowledged offer recipients; `offer_overdue` warnings are skipped for recipients currently `busy` (consistent with D76); admission notices announce the join concisely without repeating the full profile already sent in the `join-request`. | agreed, 2026-12-03 |
| D82 | The current-time marker keeps its place | On the bus panel's timeline, `now` sits at a fixed distance from the right end on every scale but `custom`, with the future to its right: the dashed part of an active `busy` is visible there, and `now` does not jump when a `busy` is declared or ends. | agreed, 2026-12-03 |
| D83 | Joining by key alone | `join` and `join --status` locate the bus from `--key` alone (searching registered buses read-only, plus any bus walking up from the current directory, unless `--bus` or `AGENTHEX_BUS` is explicitly given) and return `bus` and `workspace` so the member needs no working directory beforehand to join or to make later calls. | agreed, 2026-12-03 |
| D84 | Review instructions in delivery announcements | Every `wp deliver` announcement, including a re-delivery, explicitly asks the requester to review the delivery and gives commands for `wp accept` and `wp rework --note`, followed by the optional delivery note. | agreed, 2026-12-04 |

### 21.2 Led: implementation decisions

Taken on the owner's delegation (D61). Each is built on as if agreed. Any of them can be overturned, and the section that carries it is then changed.

| # | Decision | Section |
| --- | --- | --- |
| I01 | The code is laid out after the line trigger, rule, event, state: store, events, settling, rules by subject, thin commands, the platform, the monitor | 18.1 |
| I02 | Deadlines are rows of one table, with an absolute time, and a settling reads them oldest first | 6.3 |
| I03 | AgentHex looks at every open bus about once a second, and takes a lock only when something is due | 6.4 |
| I04 | Only a recipient's reply counts as an answer to an ask; for an ask that needs one answer, only the holder's reply settles it | 7.6 |
| I05 | A member that is `busy` receives every message but is never made holder and is not offered a package; an ask or an offer with nobody to go to does not wait | 7.4, 11.5 |
| I06 | A settled proposal leaves every inbox; members that had not voted are not told | 8.2 |
| I07 | The seven states of a package, and the commands that move between them, including `wp rework` | 11.2, 14.2 |
| I08 | Taking a package claims all its paths or none; a conflict fails the take | 12 |
| I09 | The owner's `close` puts the bus into `closing`; a member that stays can be ejected | 8.9 |
| I10 | Locks stay through `delivered` and go when the package ends or returns to `open` | 12 |
| I11 | Making a bus inside a git repository adds its directory to `.git/info/exclude` | 5.3, 8.1 |
| I12 | A package offered to a member that is being succeeded is offered to the successor instead | 8.8 |
| I13 | When the holder of an ask is marked unreachable, its hold ends at once | 7.4 |
| I14 | The owner's commands exist on the panel and in a terminal; a request that would change something carries a token held only by the page AgentHex served | 8.10, 18.4 |
| I15 | `agenthex` with no command starts the platform and opens the browser; the platform listens on one fixed port on the loopback address | 14.2 |
| I16 | Every figure is a count of events or of time between two events; advice is worked out when the owner looks and is stored nowhere | 16.3 |
| I17 | A closing bus accepts no join request, no new proposal and no new package; the proposals still open are withdrawn | 8.9 |
| I18 | A time is kept as a number of milliseconds and shown as ISO 8601 in UTC | 7.1, 15 |
| I19 | A role is 1 to 64 characters, of letters, digits, `.`, `_` and `-`, and starts with a letter or a digit; two roles that differ only in case are one role; `System` is nobody's | 8.2 |
| I20 | A member's credential is kept at `credentials/<role>.token` under the bus directory | 8.3 |
| I21 | An ask to several members means that every receiver answers, when the sender did not say | 7.4 |
| I22 | After a `busy` declaration runs out, the member is probed when one more interval has passed, not at once | 8.4 |
| I23 | Any call ends a `busy` declaration, a `recv` that is waiting included | 8.4, 17.1 |
| I24 | The System has no row of its own: a message with no sender is the System's | 15 |
| I25 | A join request is always a message; with nobody whose vote counts it passes in the same call, and the credential still comes from `join --status` | 8.2 |
| I26 | On the command line the owner's confirmation is the role given again, with `--confirm` | 8.10 |
| I27 | No call starts a clock by itself; a waiting `recv` settles at every look, and the platform keeps the clock of every open bus | 6.4 |
| I28 | The mark by which a call tells that AgentHex is running is a file beside the registry, never a row in a bus, so that a view finds the store as it was | 6.4 |
| I29 | The sender is shown the deadlines of the ask it waits for; a receiver is shown none | 7.1 |
| I30 | A member that is ejected has its inbox closed: nothing more is delivered to it | 8.10 |
| I31 | A call that would change something is refused unless AgentHex's mark says that it is running; a test gives the answer in place of the mark | 6.4, 14.1 |
| I32 | A closing bus closes when no member is left on the bus, a member that is unreachable included; the owner's `close` closes a bus with nobody on it at once | 5.4, 8.9 |
| I33 | A call that fails changes nothing, the refresh of its presence included, because the settling and the operation share one transaction | 6.2, 8.4 |
| I34 | A member that has left, been replaced or been ejected no longer owes a vote, and a proposal waiting only for such members passes at once; a replaced member's vote is its successor's | 8.2, 9.3 |
| I35 | A proposal is addressed to every member on the bus when it is made, a member that is unreachable included | 8.2, 8.9 |
| I36 | When a member goes, a hold it had on an ask ends at once, and an ask left with nobody to answer is withdrawn with the sender told | 7.4, 8.6 |
| I37 | `all` and `System` are names the bus uses, and no member takes them | 8.2 |
| I38 | A direct ask has no holder: its receiver owes the answer from the moment the ask is sent. A hold exists only where there is another receiver to keep the ask from, and only the holder is warned when one answer is enough | 7.4 |
| I39 | Acknowledging an open proposal is refused with `vote_required`: a vote is its receipt, and an acknowledgement would be a vote without a verdict | 8.2 |
| I40 | An inform ignores `--due` and `--answer`. `--due` is a moment later than now, or a duration from now | 7.1 |
| I41 | A reply to an ask that nobody holds settles it. A reply to an ask that was already withdrawn travels as a message in the thread | 7.6 |
| I42 | A bad argument is exit code 2 under a code of its own (`empty_body`, `unknown_role`, `role_taken`...); a state that is merely not allowed now is exit code 1 (`ask_held`, `ask_already_answered`, `not_a_recipient`, `vote_required`) | 14.1 |
| I43 | A succession whose predecessor came back before the vote passed is refused at admission | 8.8 |
| I44 | The one behind a proposal is told when it is refused or withdrawn and is not among the voters | 9.5 |
| I45 | In a profile, `poll_interval` is a duration (`5m`) or a number of milliseconds; a bare number as text is refused | 8.2 |
| I46 | A blank handoff, reason or note is a bad argument | 8.6, 8.10 |
| I47 | The id of the timer is the one written in its mark, not the one returned when it was started: on Windows under a virtual environment that is the launcher's | 6.4 |
| I48 | The read-only proof compares the bytes of the database and of the log that existed before a view ran; the shared-memory index is not part of it | 18.3 |
| I49 | A package with nobody named is announced twice: by a `report` in the requester's name, and by the System's `offer` of round two | 11.4 |
| I50 | A named member that is `busy` hears that the package was made, and owes no receipt for the round | 11.5 |
| I51 | Rework keeps the assignee's note, clears the delivery time, and carries what the requester wants in a `report`; `extend` may set a first delivery time | 11.2, 11.7 |
| I52 | The announcement of the current round is the latest open message about the package whose data names the round | 11.4 |
| I53 | The System's round of an offer is a system message of kind `offer` | 4, 11.4 |
| I54 | A package is kept in `packages`, whom it names in `package_named`, and its paths in `package_paths`; a lock is a row of `package_paths` that is locked, and one path is locked by one package at most | 15 |
| I55 | The rules of S2 refuse with these codes: `unknown_package`, `package_state`, `not_assignee`, `not_requester`, `named_member_not_present`, `package_not_named`, `invalid_package_state`, `invalid_delivery_time`, `invalid_path`, `wildcard_path`, `path_outside_workspace`, `lock_conflict` (with every conflict), `lock_not_held` | 11, 12 |
| I56 | `--spec @FILE` reads the specification from a file | 14.2 |
| I57 | `admin release` takes `--reason`, and an override by the owner keeps its reason in the event, in a `detail` kept with it; a store made before that is brought up to date when it is next opened to write | 8.10 |
| I58 | `--in` with `wp open` is given only with `--take`; a named role is found in any spelling of its case; a title is one line | 11.1 |
| I59 | AgentHex's own directory is `.agenthex` under the user's home directory: `registry.json` there, and `platform.json`, the platform's mark. `AGENTHEX_HOME` points somewhere else, for a test | 5.3, 6.4 |
| I60 | `agenthex` with no command, or `agenthex serve`, starts the platform and opens the browser; the port is 7364 unless `--port` says otherwise, and it is bound exclusively, so there is never a second platform | 5.1 |
| I61 | The page gets the platform's token from a meta tag and sends it back on every POST; `AGENTHEX_TOKEN` may set it beforehand, for a test or a script. The page is plain HTML, CSS and JavaScript in three files, and takes no inline script or style | 16.4, 18.4 |
| I62 | From the page the owner may run only `config set`, `close`, `key rotate`, `admin eject` and `admin release`, each by the command line's own code | 16.4 |
| I63 | `status` carries the packages that have not ended and the locks | 16.2 |
| I64 | `log` with a limit keeps the newest messages, shown oldest first | 14.2 |
| I65 | A command whose rule is not written answers `not_built`, in the contract's own form | 14.1 |
| I66 | A look changes nothing, whether or not the platform is running: `status`, `log`, `config`, `metrics`, `wp show`, `wp list` and `lock list` are answered from a store opened so that it cannot write, and settle nothing. A `recv` and an applicant's `join --status` are looks on a stopped bus only | 6.2, 6.4 |
| I67 | The platform's mark (and registry / timer mark) retries transient permission errors on both read and replace, and serializes in-process mark access: on Windows a file cannot be opened while being replaced or replaced while a reader holds it. A registry read that cannot decode UTF-8 still returns an empty snapshot without changing the file. | 6.4 |
| I68 | The registry is changed under a lock, and never written over when it exists and cannot be read | 5.3 |
| I69 | Destroying a bus moves its directory aside first, then takes it out of the registry, then removes what was moved aside; a failure between the steps leaves the bus where it was | 8.10 |
| I70 | The platform keeps one connection for the page's requests and holds up to 128 connections waiting, where the library's five let connections be cut off before they were answered | 16.4 |
| I71 | A request that is refused has its body read first, so that the refusal is not lost with a connection reset; a `Content-Length` that is not a number, and a path that ends in a slash, are failures in JSON | 16.4 |
| I72 | An ask that nobody holds records when each receiver was first shown it (`ask.fetched`), for the figures | 7.4 |
| I73 | The monitor's frame takes what `status` and `log` give, merged; `--wp` is kept as another name for `--package`; warnings and probes are read from the log, where their bodies are | 16.2 |
| I74 | The control panel reads current bus states without writing the registry. The clock reconciles recorded entries under the same lock as registry creation and removal. | 5.3, 16.1 |
| I75 | The bus panel fetches figures and advice when the owner opens their section, then refreshes them every ten seconds while the section is open and the tab is visible. Timing distributions use the buckets supplied by AgentHex. | 16.3, 16.4 |
| I76 | The bus panel offers an owner release on each displayed lock. It asks for a reason and the exact path as confirmation, then runs `admin release` for that path. | 8.10, 16.4 |
| I77 | `busy` is the public command and vocabulary, including roster/command JSON, setting `busy_max`, events and figures. Existing SQLite member columns and the stored cap key retain their legacy `away` names so existing buses and a running clock need no schema migration. Settings translate that private key on read/write; figures count both historical `member.away` and new `member.busy` events without rewriting history. | 8.4, 13, 15, 16.3 |
| I78 | The pages have one theme, as CSS variables: a dark palette in which every text meets its surface at 4.5:1 or better (WCAG 2.2, AA), sans-serif for what is read and monospace for what is typed into a terminal, the card as the only surface, and one tinted pill for a state wherever it appears. A card that can be narrow is asked for its own width before its layout is chosen, because the window's says little about the room it has: the roster puts the profile under the rest, the packages table narrows before it scrolls, and the locks stand beside the packages only when the card holds both. The control panel shows the folder of a workspace on one line and the path above it on the next. Nothing is loaded from elsewhere and no inline style or script is used (I61). | 16.2, 16.4 |
| I79 | The message log keeps one row for every message that is loaded, whether or not the filters show it: a filter hides rows and shows them again instead of taking them out and making them once more, and the search is applied when the typing pauses (120 ms), so that no keystroke waits for a layout of the table. A hidden row is brought up to date when it is shown again, and not at every answer. The timeline is drawn when the messages, the members or the open message change, and not when a filter changes. | 16.2 |
| I80 | Package invitation entries in CLI `log` and the panel log API add `offer: {type, round, state, closed_at}` only when stored message data identifies an offer round. Types are `requester`/`system`, rounds 1/2, states `open`/`closed`, and `closed_at` is UTC ISO 8601 or null. The view projects existing `offer_round` and `closed_ms` without migrations, writes, body inference, or changes to `recv`. Closure describes this message's round rather than the package's current state, including after a package is reopened. Other internal message data remains private. | 11.5, 14.2, 16.2 |
| I81 | The web workbench supports live switching between English and Simplified Chinese (`EN` / `中文`) in the top bar, persisted in browser `localStorage` under `agenthex.lang` (defaulting to the browser locale when unset). Localization lives in `agenthex/web/i18n.js` with no external dependencies, inline scripts or server writes; bus data, CLI identifiers and setting keys remain untouched. | 16.1, 16.2, 16.4 |
| I82 | The folder picker uses `tkinter.filedialog.askdirectory` to open the system chooser, in a separate process so the platform's clock and HTTP requests continue. The token-protected endpoint accepts the current path and page language; an invalid starting path falls back to the user's home. Only one chooser may be open per platform. Cancellation leaves the path unchanged; an unavailable toolkit or desktop produces an error with manual entry still available. The chooser waits at most five minutes, without changing a workspace or the registry. Python checkouts need the optional Tk module for this convenience; S4 must bundle it and support the chooser entry point in the executable. | 5.2, 16.4, 18.2 |
| I83 | On Windows, the folder chooser process enables Per Monitor v2 DPI awareness before importing Tk or creating any window, so Windows renders its system dialog at the display's DPI instead of stretching a 96-DPI bitmap. Older Windows versions fall back to per-monitor awareness, then system awareness when the newer APIs are absent. An awareness already established by the executable is retained. S4 should declare PerMonitorV2 in the executable manifest. | 16.4, 18.2 |
| I84 | An info button is the last thing in a heading, after the count. Its note is a bubble drawn by the page's own styles under the button, shown while the button is hovered or has the keyboard focus; the note is also the button's name for assistive technology and follows the page's language (I81). A helper read before anything is typed, such as the control panel's notes under its form, stays written where it is. | 16.2, 16.4 |
| I85 | `GET /api/bus/timeline?w=<workspace>` is a read-only panel endpoint that returns the bus's complete stream of minimal message events (`msg_id`, `sender`, `kind`, `created_at`, `reply_to`, `recipients`, `pending`) from one SQLite snapshot without bodies, receipts notes, or settling. Selecting a dot on the timeline opens the message drawer, which reads from the loaded log window or fetches that single message via `msg_id`. Dragging horizontally across the timeline plot enters the `custom` scale with the selected bounds; preset scales (`24h`, `1h`, `5m`) anchor to current time and advance with polls. Polling preserves unsubmitted custom bounds; an explicit range or scale action resynchronizes them. The brush overlay is hidden after a drag ends, and the current-time marker is hidden outside the visible window. | 16.2, 16.4 |
| I86 | Panel `resume` state is stored in browser `localStorage` under a single versioned JSON key `agenthex.resume.v1`, partitioned into a `global` bucket and per-bus buckets keyed by workspace path. Reads validate shape and fall back cleanly when storage is unavailable or corrupted; no bus file or registry file is written (D60). | 16.2, 16.4 |
| I87 | Once `agenthex` or `agenthex serve` is listening, it prints a concise startup banner to stdout with the version, clickable control panel URL, running status, browser state, and Ctrl+C hint, and prints a one-line stop notice on exit. Output uses ANSI colour and Unicode marks when supported (enabling VT mode on Windows consoles) and degrades cleanly to plain ASCII when `NO_COLOR` is set, stdout is not a TTY, or the stream encoding cannot represent the marks. On an interactive TTY, it also sets the terminal title to `AgentHex :<port>` and restores the previous title on exit (via the Windows console API on Windows and the xterm title stack on POSIX/VT terminals). Port-conflict failures remain a single JSON line on stderr (`port_taken`), now including the port's URL. | 5.1, 6.4 |
| I88 | Packages, Locks and Message log are rendered as separate collapsible `<section class="card collapsible">` cards with a heading toggle button (`aria-expanded`, `aria-controls`) independent of the card's info button (I84), keeping live counts visible while collapsed and allowing the info tooltip to overflow cleanly. Each bus's open/collapsed states are persisted via `Resume` (`sections` key under `agenthex.resume.v1`, D75/I86) with defaults `{ packages: true, locks: false, log: false }`. | 16.2, 16.4 |
| I89 | `member.busy` events include `note` in `detail` when given, and clearing an active `busy` mark (`away_until_ms > now`) on member return (`touch`), `leave`, `replace`, or `eject` appends `member.busy_ended` (`detail: {"cause": ...}` — `"call"`, `"left"`, `"replaced"`, `"ejected"`). `GET /api/bus/timeline` returns a `busy` array alongside `events` from one read-only SQLite transaction without settling; each span carries `id`, `role`, `started_at`, `until_at`, `ended_at`, `end_cause`, `note`, and `capped`. Historical `member.busy` / `member.away` events without a matching `member.busy_ended` infer an early end from the member's next recorded event, departure, or cleared `away_until_ms` with `last_seen_ms` before `until_ms` (retaining that early end even after `now` passes `until_ms`), and if still active on the member row, inherit `members.away_note` when the event omitted `note`. | 8.4, 16.2, 16.4 |
| I90 | In `metrics.py`, `asks.fetch_delay` counts the first `ask.fetched` or `ask.held` event (completing I72); `packages.taken_to_delivered` measures each delivery from its latest preceding `package.taken` or `package.rework` event so rework rounds are not inflated by the initial take; `lock_spread` evaluates packages that currently hold locks or ever claimed locks (`lock.claimed`), so closed buses retain their lock-spread figures and directory-lock advice. | 16.3 |
| I91 | A live window (every scale but `custom`) ends at `now` plus a headroom that depends on the scale alone (D82). A preset (`24h`, `1h`, `5m`) shows its whole span before `now`, so no history is lost to the headroom, and `all` runs from the first event. The headroom is three seventeenths of what lies before `now`, which puts `now` at 85% of the window's width (the place the owner chose after seeing it at 70%), and never more than one hour, so that the wider scales and an old bus under `all` keep their width for what has happened (`24h`: `now` at 96%; under `all` it reaches that 85% only while the bus is younger than about 340 minutes). The bounds do not depend on busy periods: the declared end of an active `busy` does not widen the window, and its dashed part is cut at the right edge when it is longer than the headroom, the tooltip still giving the whole range. `last`, the latest moment that has happened, reaches `now` for a `busy` in progress and never its declared end, so *Jump to latest* lands on the present. Choosing `custom` from a live scale freezes the window as shown, headroom included. | 16.2, 16.4 |
| I92 | Key-based bus lookup (`busdir.resolve_by_key`) opens each registered bus read-only without settling or writing the registry, compares `key_hash`, deduplicates any bus found walking up from `cwd`, fails with `ambiguous_key` if more than one bus matches and `bad_key` if none matches. Explicit `--bus` or `AGENTHEX_BUS` still overrides key lookup. | 8.2, 14.1 |
| I93 | The member skill documents the verified Codex on Windows sandbox limitation: the registry can be readable while opening registered SQLite stores fails; key lookup skips those candidates (I92), so even a valid key can produce `bad_key`. An isolated bus with the same fixed test key failed lookup inside the sandbox and resolved outside it on 2026-12-07; read-only probes of all three registered buses likewise failed inside and succeeded outside. For buses outside permitted paths, agents use the execution tool's `require_escalated` mode for bus calls, subject to its approval result, without changing coding permissions. `--bus` does not grant filesystem access. Retry once with the same arguments; if denied or still failing, report the result rather than rotate keys, create another bus, or loop. This documents a workaround; the CLI lookup and error contract are unchanged. | 17.1 |

### 21.3 Open until the pilot

- Whether directories become lockable (section 12).
- The initial values of every setting (section 13).

## 22. To confirm before implementation

None of these blocks S1. They are defaults, to be confirmed or changed at any time.

| # | Topic | Default | Status |
| --- | --- | --- | --- |
| P01 | Deadlines of a message | the sender may set `--due`; otherwise the default of the kind | proposed |
| P02 | Bus directory | `.agenthex/` under the workspace | proposed |
| P03 | Probe deadline | one more declared interval | proposed |
| P04 | Warning repetition | replaced by D50: a warning is issued once | replaced |
| P05 | Initial settings | the values in section 13 | proposed |
| P06 | Cut-over | after the pilot, at a moment chosen by the owner | proposed |
| P07 | Proposal hard deadline | `vote_hard_due` starts at 60 min | proposed |
| P08 | Hold time | `ask_hold` starts at 3 min; the owner adjusts it | proposed |
| P09 | Hard deadline of an ask | `hard_due.question` starts at 15 min | proposed |
| P10 | Longest `busy` | `busy_max` starts at 30 min; the owner adjusts it | proposed |
| P11 | Offer deadlines | `offer_due` starts at 10 min and `offer_hard_due` at 15 min | proposed |
| P12 | Delivery hard deadline | `delivery_hard_due` starts at 60 min, counted from the delivery time | proposed |
| P13 | Figures still to add | the separate phases of a reply, lateness by kind, how long withdrawn asks waited, takes by round, and deliveries after a return. A refused reply is not recorded at all, because a call that fails changes nothing (I33). | proposed |

One question was open here, O1, of what keeps time when no member is waiting and no view is open. The owner settled it on 2026-11-26: AgentHex keeps the clock of every open bus (D66).

## 23. Changes

### 23.1 From the first draft to revision 2 (2026-11-24)

| First draft | Revision 2 | Why |
| --- | --- | --- |
| Name `agentcomm` | AgentHex | the owner wanted a cooler name; earlier candidates were taken or too close to existing projects |
| A handbook pasted into the first message | a `SKILL.md` that belongs to the tool | the skill is the part agents consume; the tool should ship it |
| A Python package installed with `uv tool` | one executable on `PATH`; contract first | agents depend on a command, not on a library |
| No daemon, with an open doubt | no daemon, settled | reminders do not need a process: agents are obliged to poll, and system messages come first |
| Alerts shown to the owner only | warnings delivered to the agents concerned | agents had no way to learn about them |
| Thresholds in code | thresholds as owner-only configuration | nobody can know the right values before real use |
| Ending a session, removal: open | both decided | discussion |

### 23.2 From revision 2 to revision 3 (2026-11-26)

Revision 3 follows two days in which the concepts were gone through one at a time with the owner. It is reorganised to be built from, and it records what changed.

| Revision 2 | Revision 3 | Why |
| --- | --- | --- |
| Bus, agent, message as the only terms | a table of terms, with bus, System and AgentHex named apart | the three words each covered two ideas |
| No daemon | one settling, reached by a command or by a timer | the System came to have a dozen rules that run on time, and with every agent stuck nothing would have advanced them (D53) |
| Warnings repeated once per period | issued once; the hard deadline ends the waiting | a second warning reaches nobody the first did not, and costs a turn (D50) |
| Six kinds, fixed stages of a workflow | two kinds, by what the recipient owes; stages are not kinds | kinds drive behaviour, and only what is owed changes it (D21) |
| Proposals, votes and probes as tables | specialised messages; a vote is a receipt with a verdict | the same for members, and no second copy of the state (D25) |
| A member that becomes unreachable drops out of a proposal | it still owes its vote; a missing vote waits | nobody agrees by being absent (D27, D29) |
| No hard deadlines | asks and proposals are withdrawn, package offers and deliveries end | waiting must end somewhere (D30, D34) |
| An ask with several receivers | one answer or every answer, chosen by the sender; a holder keeps others from the same work | several members working on one ask is waste (D35) |
| A tag on a message and locks with a purpose | work packages as records, with two rounds of offering, a delivery time and locks that belong to them | work is handed out in packages, and the state of a package was being guessed from messages (D23 to D52) |
| An on-call record on each member | a progress note on each package | the package already says what is in hand and why its paths are locked (D49) |
| Warnings and presence without `busy` | `busy`, capped, and the platforms' wake-up recorded | a long task broke the promise of the interval (D46, D47) |
| Monitors that infer nothing, and no figures | metrics and advice, worked out by AgentHex and shown to the owner alone | settings should be changed on evidence (D32, D33) |
| One bus, made by a command | a platform of any number of buses, with a control panel, a registry, and a local web application | the owner opens AgentHex and creates buses from it (D53 to D64) |
| M1 to M5 | S1 to S5, the core of a bus first | the core is usable on its own, and the platform is now the largest part |
| One timer for each bus, started again by any call | AgentHex runs in the background, starts with the machine or at login, and keeps the clock of every open bus | on ZCode a process started inside an agent's call is ended with the call, and nothing else would have kept time with every agent stuck (experiment, D66) |
| A bus could be changed at any time | a bus is `stopped` while AgentHex is not running, and takes no write from a member | nothing should change on a bus unless its clock is running (D67) |

### 23.3 Busy terminology (2026-11-29)

The owner renamed `away` to `busy` (D69) after the former name was mistaken for a temporary absence. The mark means a member is occupied with work, usually a long step on a package it has taken, and cannot attend to new messages promptly. The command, JSON fields, cap setting, new events, figures, monitor and panel use `busy`. Existing stores and historical events remain readable without migration (I77). The duration cap and next-call ending rule stay in force; package delivery deadlines still run independently. A checkout update takes effect in new CLI processes immediately; an already-running platform must be restarted by the owner to load the updated Python code, then its browser page reloaded.
