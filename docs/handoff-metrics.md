# Handoff: figures and advice

This is the brief for the engineer who builds the figures and the advice of plan section 16.3. It is written so that nothing has to be discussed to start: the boundary is exact, the interface already exists in the code, and the rules are listed here.

## 1. The boundary

Several people are working in this checkout at the same time. The line between them is by file.

| | Yours | Not yours |
| --- | --- | --- |
| Product code | `agenthex/metrics.py` | everything else under `agenthex/` |
| Tests | `tests/test_metrics.py` | everything else under `tests/` |
| Documents | none | `docs/`, `AGENTS.md`, `README.md` |

- You change only your two files. If another file must change for your work to be right, do not change it: write down in your report exactly what, and why, and work around it inside your own files until then.
- Do not run any git command that changes state. Whoever integrates commits.
- The full suite may be red while the others work. Run your test file; that it passes is what is asked. If a test outside your file fails, say which in the report.
- Leave no process running. Create no file outside your two. Do not touch `C:/Users/ysmao/.gemini/`.

## 2. Read first

1. `AGENTS.md`: the terms and the rules. The words are used exactly as plan section 4 defines them.
2. `docs/plan.md` section 16.3, and in the decision log D32 and D33. **Where the plan and this document disagree, the plan wins.** Say so in the report.
3. The file you are to fill: `agenthex/metrics.py`. Its signatures and docstrings are the interface, and the shape of what each returns is written there. It is already called from `agenthex/cli.py` (`agenthex metrics`) and `agenthex/platform.py` (`GET /api/bus/metrics`).
4. Where the figures come from: `agenthex/events.py` (the names of the facts; `record` and its `ref` and `detail`), `agenthex/settings.py` (the `advice.*` settings and how they are read), and the rules that write the events: `agenthex/rules/messages.py`, `members.py`, `packages.py`, `presence.py`.
5. `tests/conftest.py`: the `Bus` helper (`call`, `join`, `tick`, `sql`, `inbox`, `send`) and the fixtures `bus`, `clock`, `two`, `workspace`.

## 3. The interface

It is in the stub. Three functions:

- `figures(store, now) -> dict`. A read. Every value a plain number, a string, or a list, so that a page can show it without knowing the rules. A distribution is a spread, as the docstring shows.
- `advice(store, now) -> list[dict]`. A read. What the figures say about the settings, each item naming the setting, the verdict, the samples, the share, the line, the figures it read, the rule, and `says`: one or two sentences in English for the owner.
- `lock_spread(store) -> list[dict]`. A read of the workspace, and nothing more.

They are called whenever the owner looks, also by the page about every second and a half. So they must be quick on a bus with many events: count with SQL over `events`, and do not load what you need not.

## 4. What the events say

Every figure is a count of events or of time between two events. An event has `at_ms`, `kind`, `ref` (`msg:12`, `member:3`, `package:7`, `bus`), `actor_member_id`, and `detail`, a JSON object when there is one. The facts are named in `agenthex/events.py`. The rules also record `package.reassigned` and `package.offer_passed`, which are not used here.

How each figure in the stub is read:

| Figure | Read from |
| --- | --- |
| `asks.sent`, `by_kind[k].answered`, `.late`, `.withdrawn` | `message.sent` whose message is an ask (`answer_mode` is set); `ask.answered`; `message.withdrawn` whose `ref` names an ask. Late: answered after the message's `due_ms`. By the message's `kind`. |
| `asks.wait` | `ask.answered` minus the ask's `created_ms`, per ask |
| `asks.fetch_delay` | `ask.held` minus the ask's `created_ms`, per ask held |
| `asks.holds`, `holds_ran_out` | `ask.held`; `ask.hold_ended`, of which only those with `detail.cause` of `deadline` ran out. The others ended early: `holder_unreachable`, `holder_gone`. The event names the holder in `detail.holder_member_id`. |
| `answered_by_holder_after_the_hold` | a `ask.hold_ended` after which the ask's next `ask.answered` has the member that `ask.held` names as its actor |
| `answered_by_another_after_the_hold` | the same, with any other member |
| `by_kind[k].withdrawn_then_sent_again_and_answered` | a withdrawn ask after which the same sender sent an ask with the same body to the same recipients, which was answered. Say in the module's docstring that this is how "sent again" is read. |
| `proposals.*` | `message.sent` of kind `join-request` or `end-proposal`; `proposal.passed`, `.refused`, `.withdrawn`. `withdrawn_then_made_again_and_passed`: a withdrawn join request after which a `join-request` with the same `role` in its `data` passed; for an end proposal, one with the same proposer. `time_to_pass`: passed minus sent. |
| `packages.*` | `package.made`, `.taken`, `.delivered`, `.accepted`, `.rework`, `.dropped`, `.failed`. `package.returned` carries `detail.cause`: `delivery_deadline` is `returned_late`, and `detail.assignee_member_id` says who held it then. `returned_then_taken_by_another`: a `package.returned` after which the next `package.taken` of that package has another member as its actor. `failed_then_made_again_and_taken`: a `package.failed` after which the same requester made a package with the same title that was taken. `made_to_taken`: the first taken minus made. `taken_to_delivered`: delivered minus the taken before it. |
| `presence.*` | `probe.sent`; a probe message that has a receipt is answered; `member.unreachable`; `member.back`; `member.busy` (including historical `member.away`), with `detail.capped` true for `busy_cut_to_cap` |
| `warnings.*` | `warning.issued`, by `detail.warning`: `reply_overdue`, `vote_overdue`, `offer_overdue`, `delivery_overdue` |

A spread's buckets are yours to choose; keep them few and rising, and say in the docstring which they are.

## 5. The rules of the advice

A rule speaks only when it has `advice.min_samples` cases, and when its share crosses its line. The settings and their first values are in `agenthex/settings.py`.

| Setting | Verdict | Samples | Share | Line |
| --- | --- | --- | --- | --- |
| `ask_hold` | `too_short` | holds that ran out | answered by the holder after the hold | `advice.too_short_share` |
| `ask_hold` | `too_long` | holds that ran out | answered by another member after the hold | `advice.too_long_share` |
| `vote_hard_due` | `too_short` | proposals withdrawn | made again and passed | `advice.too_short_share` |
| `due.<kind>`, for each kind that owes a reply | `out_of_step` | asks of the kind answered | answered late | `advice.late_share` |
| `hard_due.<kind>`, for each kind that owes a reply | `too_short` | asks of the kind withdrawn | sent again and answered | `advice.too_short_share` |
| `offer_due`, `offer_hard_due` | `too_short` | packages failed | made again and taken | `advice.too_short_share` |
| `delivery_hard_due` | `too_short` | packages returned by their deadline | taken by another member at once | `advice.too_short_share` |
| `probe_factor` | `too_eager` | members marked unreachable | that came back | `advice.came_back_share` |
| `busy_max` | `too_small` | busy declarations | cut to the cap | `advice.too_short_share` |
| locks | `directories` | packages that hold locks | whose locks cover `advice.folder_share` of their folder or more | `advice.folder_share` |

When both verdicts on `ask_hold` cross the line, give the one with the larger share only. Each item's `says` is a sentence the owner can act on without reading anything else, for example: "`ask_hold` looks too short: of 3 holds that ran out, 2 were answered by the holder after all."

`lock_spread` reads the workspace to tell what share of a folder a package's locks are: the files the package locks among the files directly in the folder it locks most in. It reads and nothing else. When a folder cannot be read, the package is counted and has no share.

## 6. Tests to write

In `tests/test_metrics.py`, through the command line with the `Bus` helper and `bus.tick(ms)` to move the clock, reading `agenthex metrics` with `bus.call("metrics")`. At least:

1. A bus where nothing happened: the figures are there and all zero, and no advice.
2. Asks answered in time and late; withdrawn; with one answer and with every answer; held and not held; a hold that runs out and is then answered by the holder, and one answered by another.
3. Proposals passed, refused, withdrawn; one withdrawn and made again and passed.
4. Packages taken, delivered, accepted, reworked, dropped, failed, returned by the delivery deadline and then taken by another, failed and made again and taken.
5. Presence: probes sent and answered, a member marked unreachable and coming back, an busy cut to the cap.
6. Each of the four warnings counted apart.
7. Each rule: it is silent below `advice.min_samples`, silent under its line, and speaks above it, with the right `setting`, `verdict`, `samples`, `share` and `line`. Change a line with `config set` and see the advice follow.
8. A spread: its count, median, buckets rising, `null` last; empty when there is nothing.
9. The figures change nothing: with nothing due, `metrics` leaves `bus.sqlite3` byte for byte as it was. (A read may create `bus.sqlite3-wal` and `-shm` beside it: compare what existed before.)
10. `lock_spread` on a workspace made for the test: the share is what the files give; a folder that cannot be read leaves no share.

## 7. Running

From `D:\workspace\AgentHex`, with this interpreter and no other:

```
/c/Users/ysmao/.zcode/workspace/default/.venv/Scripts/python.exe -m pytest tests/test_metrics.py -q -p no:cacheprovider
```

Standard library only. Code, comments and docstrings in English, in the style of the modules around yours.

## 8. The report

It is read by whoever integrates, not by the owner. Keep it factual:

- what is built, and what is not;
- the exact test command and its last lines;
- where the plan or this document was ambiguous, and how you resolved it;
- any change you need in a file that is not yours;
- anything that looks wrong in what you were given.
