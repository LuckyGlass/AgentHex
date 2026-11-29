# Handoff: S2, work packages and locks

This is the brief for the engineer who builds stage S2. It is written so that nothing has to be discussed to start: the boundary is exact, the interface already exists in the code, and the specification is in the plan.

## 1. The boundary

Two people are working in this checkout at the same time. The line between them is by file.

| | Yours | Not yours |
| --- | --- | --- |
| Product code | `agenthex/rules/packages.py`, `agenthex/rules/locks.py` | everything else under `agenthex/` |
| Tests | `tests/test_packages.py`, `tests/test_locks.py` | everything else under `tests/` |
| Documents | none | `docs/`, `AGENTS.md`, `README.md` |

- You change only your four files. If another file must change for your work to be right, do not change it: write down in your report exactly what, and why, and work around it inside your own files until then.
- Do not run any git command that changes state: no commit, checkout, stash, reset or add. Whoever integrates commits.
- The full test suite may be red while the other work is in flight. Run your two test files; that they pass is what is asked. If a test outside your files fails, say which in the report.
- Do not touch `C:/Users/ysmao/.gemini/` except to read the one function named in section 6. Leave no process running. Create no file outside your four.

## 2. Read first

1. `AGENTS.md`: the terms, the rules the implementation keeps, and how work proceeds. The words are used exactly as plan section 4 defines them.
2. `docs/plan.md`: sections 4, 6, 7.7, 8.6 to 8.10, 11, 12, 13. In the decision log (section 21): D23, D37 to D45, D48, D52, and the led decisions I05 to I09, I12, I13, I17, I34, I36. **Where the plan and this document disagree, the plan wins.** Say so in the report.
3. The two files you are to fill: `agenthex/rules/packages.py` and `agenthex/rules/locks.py`. Their signatures and docstrings are the interface. They are already called from elsewhere by these names.
4. What your code runs on: `agenthex/store.py` (the tables `packages`, `package_named`, `package_paths`), `agenthex/pending.py` (the deadline rules and what their `ref` names), `agenthex/events.py` (the facts to record), `agenthex/messaging.py` (`post`, `notify`, `add_receipt`, `close`), `agenthex/clock.py`, `agenthex/errors.py`.
5. How a module of rules is written here, in the same style: `agenthex/rules/messages.py` and `agenthex/rules/members.py`. In particular how a command validates and raises, and how a rule of a deadline checks that its deadline still means anything before it acts.
6. What already calls you: `agenthex/cli.py` (`_wp`, `lock`, `admin release`), `agenthex/settling.py` (`check_rounds`), `agenthex/rules/members.py` (`after_member_gone`, `_replace`), `agenthex/rules/status.py` through `views`.
7. `tests/conftest.py`: the `Bus` helper (`call`, `join`, `tick`, `sql`, `inbox`, `send`), `add_member`, and the fixtures `bus`, `clock`, `two`, `workspace`.

## 3. The interface

The signatures are in the two files. What is settled beyond them:

- **A package view** is what `view` returns (its docstring shows the shape). Every command that changes a package returns `{"package": view, ...}`: the member gets the whole package, spec and note included, in the same call, and never needs a second one (D38).
- **Announcements** (plan section 11.4). Round one is announced by a `report` posted in the requester's name, to the named members. Round two is announced by the System, as a system message of kind `offer`, to every present member that is not `busy`. Both carry `about = "package:<id>"`. The other changes (taken, delivered, accepted, dropped, given back, failed) are announced as section 11.4's table says: by a `report` in the name of the member whose action it is, except that a package that fails is told to the requester by the System.
- **A round ends** when every member offered has acknowledged that round's announcement without taking the package, or when the round passes `offer_hard_due`, whichever comes first (D43). The first is not a deadline: `check_rounds` looks for it, and the settling calls `check_rounds` after the deadlines. A recipient that has left the bus has its recipient row withdrawn, and counts as having answered.
- **Who is told** is in the table in plan section 11.4.
- **The workspace root** for paths is `store.bus()["workspace"]`.
- **Error codes** are yours to choose: names in snake_case that say what was wrong. List them in the report, because the skill will name them.

## 4. What to build

The rules are in plan sections 11 and 12, and the stubs say which each function carries. The list below is the same content as a checklist, with the places where the plan is silent and what is meant.

**States** (plan 11.2): `offered`, `open`, `taken`, `delivered`, `accepted`, `dropped`, `failed`. The last three end a package.

**Making a package.** Any member may. With names it is `offered`; with none, `open` at once. A named member must be present. A path that could not be locked is refused when the package is made. On a closing bus no package is made (I17).

**Taking.** In `offered` only a named member may; in `open` any present member, the requester included. Taking claims every path of the package at once; one conflict fails the whole take and leaves the member not the assignee (I08).

**Delivery time** (plan 11.7): the assignee's own, optional. `extend` sets a later one and ends the deadlines of the old.

**Giving back, dropping** (plan 11.8): the assignee gives back with a note that is required; the requester drops with a reason that is required, in any state but an ended one.

**Locks** (plan 12): exact paths only. A directory is not locked as a whole, only the files named. The store's index `package_paths_one_holder` is what keeps a path in the hands of one package; a claim must still check first, so that the answer can list every conflict. Locks stay through `delivered` (I10). Nobody takes a lock from a package but the owner.

**A member that is gone** (plan 8.6, 8.10, 12): one that leaves or is ejected gives its packages back to `open`, with the handoff (when there is one) as the final note of each. One that is unreachable keeps everything. One that is replaced passes everything to its successor, a package in round one that named it included (I12).

## 5. Tests to write

Through the command line, with the `Bus` helper: `bus.call("wp", "open", "--as", "planner", "A title", "--spec", "what has to be handed over", "--named", "coder", "--path", "src/a.py")`, and so on. Use `bus.tick(ms)` to move the clock; use `bus.sql` to look at the store. No real waiting. At least:

1. Making: with names, and without; with `--take`; the announcements and who receives them; a named member that is not present is refused; a path that escapes the workspace is refused; on a closing bus it is refused.
2. Taking: by a named member and by one that is not; by the requester itself; the whole package comes back in the same call; a take that conflicts on one path changes nothing and lists every conflict; the requester is told.
3. The rounds: round one ends when every named member has acknowledged without taking, and also at `offer_hard_due`; round two starts with the System's `offer` to every present member that is not `busy`; a package nobody takes in round two fails, and only the requester is told; a package with nobody to be offered to fails at once; a member that has not taken what it was offered is warned once.
4. The delivery time: none, and no deadline; one, and a single warning when it passes; a later one by `extend`; `delivery_hard_due` after it, and the package is back in `open` with its locks released and the assignee told.
5. Delivering, accepting, rework: who may and who may not; the locks go on `accept` and stay on `rework`; the note of a rework is required.
6. Giving back and dropping: by the right member and by the wrong one; the note and the reason are required; the locks go; who is told.
7. Locks: a relative path and an absolute one are one path; two spellings of case are one path on Windows; `..`, a wildcard and the root itself are refused; a path held by another package is refused and the conflict names the holder; `lock add` and `lock release` by the assignee only; `lock list`; the owner's `admin release <path> --confirm <path>` takes a lock off whichever package holds it, and refuses without the repeated path.
8. A member that is gone: one that leaves gives its `taken` and `delivered` packages back with the handoff as the final note; one that is ejected gives them back and the note stands; one that is unreachable keeps them; a successor receives them, and is named in place of the predecessor in round one.
9. `wp show`, `wp list` and `status` show what is expected; every change leaves its event.

## 6. The one thing to read outside this repository

The predecessor's lock code is the starting point for `canonicalize`. Read only this function, and copy nothing else:

```
C:/Users/ysmao/.gemini/antigravity/worktrees/WuyaForge/strict_automation_review/.agent_comm/bus.py
  _canonicalize_lock_path
```

That directory is a live system in production use. Do not run anything in it, change nothing there, and copy nothing out but the idea of that one function.

## 7. Running

From `D:\workspace\AgentHex`, with this interpreter and no other:

```
/c/Users/ysmao/.zcode/workspace/default/.venv/Scripts/python.exe -m pytest tests/test_packages.py tests/test_locks.py -q
```

Standard library only in product code. Code, comments and docstrings in English, in the style of the modules around yours: short functions, and comments that say why.

## 8. The report

It is read by whoever integrates, not by the owner. Keep it factual:

- what is built, function by function, and what is not;
- the exact test command and its last lines;
- every error code you chose, with one line on when it is raised;
- where the plan or this document was ambiguous, and how you resolved it;
- any change you need in a file that is not yours;
- anything that looks wrong in what you were given.
