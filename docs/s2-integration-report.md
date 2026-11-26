# S2 Integration Report

AgentHex's work-package and lock rules are implemented. The 33 targeted tests passed in the shared checkout with Prism's integration changes.

## What is built

| Function | Behavior |
| --- | --- |
| `view`, `views`, `show`, `listing` | Return the full package and its history. The default list and status show live packages. |
| `create`, `take` | Validate and announce a new package, assign it to the member taking it, and claim all its paths atomically. `create` also supports `--take`. |
| `note`, `deliver`, `extend` | Return the previous progress note when replacing it, hand over work while retaining locks, and replace delivery deadlines. |
| `give_back`, `accept`, `rework`, `drop` | Apply the requested transition. Give-back reopens the package, acceptance and drop end it, and rework returns it to the assignee with its locks. |
| `check_rounds`, `offer_due`, `offer_hard_due` | Advance an offer on its last receipt or hard deadline, warn each eligible recipient once per round, and tell the requester if the package fails. |
| `delivery_due`, `delivery_hard_due`, `_return_to_open` | Warn the assignee once per estimate, then reopen undelivered work and release its locks at the hard deadline. |
| `member_gone`, `pass_to` | Return an assignee's packages after departure or ejection, or transfer held packages and active offers to a successor. |
| `canonicalize` | Resolve exact paths against the workspace and case-fold lock keys. |
| `claim`, `release`, `listing` | Add or remove locks in atomic batches and list held locks, optionally by package. |
| `release_all`, `force_release` | Unlock every path of one package or release selected paths across packages as the owner. |

Owner release reason recording is still open. [Package rules](../agenthex/rules/packages.py) · [Lock rules](../agenthex/rules/locks.py)

## Test command and result

Run from `D:\workspace\AgentHex` in PowerShell.

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_ADDOPTS='-p no:cacheprovider'
& 'C:/Users/ysmao/.zcode/workspace/default/.venv/Scripts/python.exe' -m pytest tests/test_packages.py tests/test_locks.py -q
```

```text
.................................                                        [100%]
33 passed in 15.22s
```

## Error codes

| Code | Raised when |
| --- | --- |
| `unknown_package` | The package ID does not exist. |
| `package_state` | The current package state disallows the operation. |
| `not_assignee` | The caller is not the package's assignee. |
| `not_requester` | The caller is not the package's requester. |
| `named_member_not_present` | A named role is not present when the package is made. |
| `package_not_named` | An unnamed member tries to take a round-one package. |
| `invalid_package_state` | The package list filter names an unknown state. |
| `invalid_delivery_time` | The estimate is invalid, is not in the future, or fails to move an existing estimate later. |
| `invalid_argument` | Required text is blank, the title spans multiple lines, or `wp open --in` omits `--take`. |
| `bus_closing`, `bus_closed` | Package creation is attempted on a closing or closed bus, using existing codes. |
| `invalid_path` | A path is blank, contains a NUL character, or cannot be resolved. |
| `wildcard_path` | A path contains a wildcard. |
| `path_outside_workspace` | A path uses `..`, is drive-relative or root-relative, or resolves to the workspace root or outside it. |
| `lock_conflict` | Another package holds a requested path. `details.conflicts` lists each conflicting path, package ID and assignee. |
| `lock_not_held` | The package does not hold a path requested for release. |

## Specification interpretations

- Plan §11.4 lists a requester report for creation and a System offer for round two. An unnamed package sends both messages. A named member who is `away` receives the creation report and has no receipt due for the round. `announced_to` lists eligible recipients for the initial round.
- Rework keeps the assignee's progress note, clears the old delivery estimate, and sends the requester's instructions in a report. `extend` can set a first estimate.
- Becoming `unreachable` leaves package ownership and locks intact. An explicit delivery deadline stays armed under D52.

## Changes outside the four files

Prism connected the round checks in `settling.py` and `cli.py`, exposed package views through `status.py`, and routed `lock list` before the write commands' member check. The test run used those changes. [Settling](../agenthex/settling.py) · [CLI](../agenthex/cli.py) · [Status](../agenthex/rules/status.py)

D16 still needs an owner reason input on `admin release` in `cli.py` and a durable field for that reason in the audit record.

## Issues in the supplied contract

- Plan §8.10 requires a recorded reason for an owner override. The supplied `admin release` interface and handoff specify confirmation by repeating the path, and the rule receives only the paths.
- Plan §14.2 shows `wp list [state]`. The CLI and tests use `wp list --state STATE`.
