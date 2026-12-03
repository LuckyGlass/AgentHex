"""The command line: the contract that members depend on (plan section 14).

Every command prints UTF-8 JSON. Exit codes are 0 success, 1 failure and 2 bad
arguments, and a failure prints `{"ok": false, "error": {...}}`: errors are data.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, TextIO

from agenthex import busdir, identity, messaging, settling, timer
from agenthex import platform as platformmod
from agenthex.clock import Clock, SystemClock
from agenthex.errors import BadArgument, HexError
from agenthex.rules import locks, members, messages, owner, packages, presence
from agenthex.store import Store



class Parser(argparse.ArgumentParser):
    """An argparse that fails the way every command fails: in JSON, with exit code 2."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise BadArgument(message, {"usage": self.format_usage().strip()})


def _member(p: argparse.ArgumentParser) -> None:
    p.add_argument("--as", dest="member", required=True, metavar="ROLE")


def _member_optional(p: argparse.ArgumentParser) -> None:
    """`--as` on an action that may have been given before the action already."""
    p.add_argument("--as", dest="member", default=argparse.SUPPRESS, metavar="ROLE")


def _member_before(p: argparse.ArgumentParser) -> None:
    """Take `--as` before an action as well as after it.

    With SUPPRESS as the default, the value stays in place when the action's own
    `--as` is not given, and is replaced when it is.
    """
    p.add_argument("--as", dest="member", default=argparse.SUPPRESS, metavar="ROLE", help=argparse.SUPPRESS)


def _limits(p: argparse.ArgumentParser, *, wait: bool) -> None:
    if wait:
        p.add_argument("--wait", type=float, default=0.0, metavar="SEC")
        p.add_argument("--poll-ms", type=int, default=400, metavar="MS")
    p.add_argument("--after", type=int, default=None, metavar="MSG_ID")
    p.add_argument("--limit", type=int, default=None, metavar="N")


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog="agenthex", description="A bus that AI agents join.")
    parser.add_argument("--bus", metavar="DIR", help="the directory of the bus")
    # With no command, the platform starts: that is what the owner types.
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", required=False)

    p = sub.add_parser("serve", help="run the platform: the clock of every bus, and its pages")
    p.add_argument("--port", type=int, default=platformmod.DEFAULT_PORT)
    p.add_argument("--no-open", action="store_true", help="do not open the browser")

    # The owner.
    p = sub.add_parser("create", help="make a bus in a workspace; the key is shown once")
    p.add_argument("--workspace", type=Path, required=True)

    p = sub.add_parser("key", help="the bus key")
    key = p.add_subparsers(dest="key_command", metavar="ACTION", required=True)
    key.add_parser("rotate", help="a new key; the old one stops working")

    p = sub.add_parser("config", help="list the settings")
    p.add_argument("set", nargs="?", help=argparse.SUPPRESS)
    p.add_argument("key", nargs="?", help=argparse.SUPPRESS)
    p.add_argument("value", nargs="?", help=argparse.SUPPRESS)

    sub.add_parser("close", help="put the bus into closing")

    p = sub.add_parser("admin", help="the owner's overrides")
    admin = p.add_subparsers(dest="admin_command", metavar="ACTION", required=True)
    p = admin.add_parser("release", help="take the lock off paths, whichever package holds it")
    p.add_argument("paths", nargs="+")
    p.add_argument("--reason", required=True, help="why: it is recorded (D16)")
    p.add_argument("--confirm", help="the first path, given again")

    p = admin.add_parser("eject", help="remove a member")
    p.add_argument("role")
    p.add_argument("--reason", required=True)
    p.add_argument("--confirm", help="the role, given again")

    # Not for members: the process that settles one bus on the clock, until it closes.
    p = sub.add_parser("timer", help="internal: settle this bus on the clock until it closes")
    p.add_argument("--interval", type=float, default=timer.DEFAULT_INTERVAL_S, help=argparse.SUPPRESS)

    # An applicant.
    p = sub.add_parser("join", help="ask to join the bus, or ask how the request stands")
    # Not `_member`: an applicant holds the key and has no credential yet.
    p.add_argument("--as", dest="member", default=None, metavar="ROLE")
    p.add_argument("--profile", help="a JSON file: platform, characteristics, responsibilities, poll_interval")
    p.add_argument("--key", required=True, help="the bus key")
    p.add_argument("--succeed", metavar="ROLE", help="take the place of a member that is unreachable")
    p.add_argument("--status", type=int, metavar="REQUEST", help="how this request stands")
    p.add_argument("--wait", type=float, default=0.0, metavar="SEC", help="with --status: wait for the outcome")

    # A member.
    p = sub.add_parser("send", help="send a message")
    _member(p)
    p.add_argument("--to", required=True, metavar="ROLE[,ROLE]|all")
    p.add_argument("--kind", required=True)
    body = p.add_mutually_exclusive_group(required=True)
    body.add_argument("--body")
    body.add_argument("--stdin", action="store_true")
    p.add_argument("--reply-to", type=int, default=None, metavar="MSG_ID")
    p.add_argument("--tag")
    p.add_argument("--due", help="how long the answer may wait: 10m, or an ISO instant")
    p.add_argument("--answer", choices=("one", "each"), help="for an ask to several members")

    p = sub.add_parser("recv", help="what has not been acknowledged yet")
    _member(p)
    _limits(p, wait=True)

    p = sub.add_parser("ack", help="record that a message was received")
    _member(p)
    p.add_argument("--msg-id", type=int, required=True)
    p.add_argument("--note")

    p = sub.add_parser("vote", help="accept or reject a proposal")
    _member(p)
    p.add_argument("--msg-id", type=int, required=True)
    verdict = p.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--accept", action="store_true")
    verdict.add_argument("--reject", metavar="REASON")

    p = sub.add_parser("end", help="propose to end the session")
    _member(p)
    p.add_argument("--note", required=True)

    p = sub.add_parser("roster", help="who is on the bus and how it stands")
    _member(p)

    p = sub.add_parser("busy", help="declare time spent working without attending to new messages")
    _member(p)
    p.add_argument("duration", help="20m, 1h")
    p.add_argument("--note")

    p = sub.add_parser("leave", help="depart, with a handoff")
    _member(p)
    p.add_argument("--handoff", required=True)

    p = sub.add_parser("wp", help="work packages")
    _member_before(p)
    wp = p.add_subparsers(dest="wp_command", metavar="ACTION", required=True)

    def wp_command(name: str, help_: str) -> argparse.ArgumentParser:
        q = wp.add_parser(name, help=help_)
        if name not in ("show", "list"):
            _member_optional(q)
        return q

    q = wp_command("open", "make a package")
    q.add_argument("title")
    q.add_argument("--spec", required=True, help="what has to be handed over: text, or @FILE")
    q.add_argument("--named", default="", metavar="ROLE[,ROLE]", help="the members you want to do it")
    q.add_argument("--path", action="append", default=[], metavar="PATH", help="an exact path it is about")
    q.add_argument("--take", action="store_true", help="take it in the same call")
    q.add_argument("--in", dest="delivery", metavar="TIME", help="how long you will need, when taking")

    q = wp_command("take", "take a package; claims its paths and returns it whole")
    q.add_argument("wp_id", type=int)
    q.add_argument("--in", dest="delivery", metavar="TIME")

    q = wp_command("note", "write the progress note; returns the one before")
    q.add_argument("wp_id", type=int)
    q.add_argument("text")

    q = wp_command("deliver", "hand it over")
    q.add_argument("wp_id", type=int)
    q.add_argument("--note")

    q = wp_command("release", "give it back to open")
    q.add_argument("wp_id", type=int)
    q.add_argument("--note", required=True)

    q = wp_command("extend", "set a later delivery time")
    q.add_argument("wp_id", type=int)
    q.add_argument("delivery")

    for name in ("accept",):
        wp_command(name, "accept what was delivered").add_argument("wp_id", type=int)

    q = wp_command("rework", "send it back to be done again")
    q.add_argument("wp_id", type=int)
    q.add_argument("--note", required=True)

    q = wp_command("drop", "give the package up")
    q.add_argument("wp_id", type=int)
    q.add_argument("--reason", required=True)

    wp_command("show", "one package").add_argument("wp_id", type=int)
    wp_command("list", "the packages, by state when one is given").add_argument("--state")

    p = sub.add_parser("lock", help="the paths a package holds")
    _member_before(p)
    lk = p.add_subparsers(dest="lock_command", metavar="ACTION", required=True)
    for name, help_ in (("add", "lock paths for a package you hold"), ("release", "unlock paths")):
        q = lk.add_parser(name, help=help_)
        _member_optional(q)
        q.add_argument("wp_id", type=int)
        q.add_argument("paths", nargs="+")
    lk.add_parser("list", help="the locks there are").add_argument("--wp", type=int, dest="wp_id")

    # Anyone.
    p = sub.add_parser("monitor", help="the bus in the terminal: a read, for the owner")
    p.add_argument("rest", nargs="*", help=argparse.SUPPRESS)

    p = sub.add_parser("metrics", help="how the bus has been used, and what that says about the settings: a read")

    p = sub.add_parser("status", help="what is on the bus, at a glance: a read")

    p = sub.add_parser("log", help="the whole log with receipts")
    _limits(p, wait=False)
    p.add_argument("--tag")

    # `--bus` may also be written after the command. With SUPPRESS as its default, a
    # command that is not given it leaves the one given before the command in place.
    for choice in sub.choices.values():
        choice.add_argument("--bus", metavar="DIR", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    return parser


def _validate(args: argparse.Namespace) -> None:
    if args.command == "recv":
        if not math.isfinite(args.wait) or args.wait < 0:
            raise BadArgument("--wait must be a finite number of seconds, zero or more")
        if args.poll_ms < 50:
            raise BadArgument("--poll-ms must be 50 or more")
    if args.command in ("recv", "log") and args.limit is not None and args.limit <= 0:
        raise BadArgument("--limit must be greater than zero")


def _resolve_actor(store: Store, bus_dir: Path, role: str | None) -> int | None:
    """The member a call is made as, from the credential saved under its role."""
    if role is None:
        return None
    token = identity.read_credential(bus_dir, role)
    if token is None:
        raise HexError(
            "no_credential",
            f"No credential is saved for {role!r} under this bus.",
            {"role": role, "hint": "a member gets its credential once, from `join --status`"},
        )
    member = store.member_by_credential(identity.token_hash(token))
    if member is None:
        raise HexError(
            "credential_revoked",
            f"The credential of {role!r} is no longer valid: the member has left,"
            " been replaced or been ejected.",
            {"role": role},
        )
    return int(member["id"])


def _is_a_look(args: argparse.Namespace) -> bool:
    """A command that changes nothing, whether or not the platform is running.

    No command of a member, and nothing that shows a credential once.
    """
    if args.command in ("status", "log", "metrics"):
        return True
    if args.command == "config":
        return args.set is None
    if args.command == "wp":
        return args.wp_command in ("show", "list")
    if args.command == "lock":
        return args.lock_command == "list"
    return False


def _is_a_look_only_when_stopped(args: argparse.Namespace) -> bool:
    """What is a look on a stopped bus, and only there.

    `recv` is a member's call: while the platform runs, it refreshes the member's
    presence and may make it the holder of an ask. `join --status` shows an
    applicant its credential once, which is a change.
    """
    if args.command == "recv":
        return True
    return args.command == "join" and args.status is not None and getattr(args, "member", None) is None


def _execute(
    args: argparse.Namespace,
    store: Store,
    now: int,
    actor_id: int | None,
    *,
    pure: bool = False,
) -> dict[str, Any]:
    actor = store.member(actor_id) if actor_id is not None else None
    bus_dir = store.path.parent
    command = args.command
    if command == "send":
        assert actor is not None
        body = sys.stdin.read() if args.stdin else (args.body or "")
        return messages.send(
            store,
            now,
            actor=actor,
            to=args.to,
            kind=args.kind,
            body=body,
            reply_to=args.reply_to,
            tag=args.tag,
            due=args.due,
            answer=args.answer,
        )
    if command == "recv":
        assert actor is not None
        return messages.recv(store, now, actor=actor, limit=args.limit, after=args.after, hold=not pure)
    if command == "ack":
        assert actor is not None
        return messages.ack(store, now, actor=actor, msg_id=args.msg_id, note=args.note)
    if command == "vote":
        assert actor is not None
        return members.vote(
            store,
            now,
            actor=actor,
            msg_id=args.msg_id,
            verdict=messaging.ACCEPT if args.accept else messaging.REJECT,
            reason=args.reject,
        )
    if command == "end":
        assert actor is not None
        return members.end(store, now, actor=actor, note=args.note)
    if command == "roster":
        assert actor is not None
        return presence.roster(store, now, actor=actor)
    if command == "busy":
        assert actor is not None
        from agenthex.clock import parse_duration

        try:
            duration_ms = parse_duration(args.duration)
        except ValueError as exc:
            raise BadArgument(str(exc)) from exc
        return presence.busy(store, now, actor=actor, duration_ms=duration_ms, note=args.note)
    if command == "leave":
        assert actor is not None
        return members.leave(store, now, actor=actor, handoff=args.handoff)
    if command == "join":
        if args.status is not None:
            if pure:
                return members.join_status(store, now, request=args.status, key=args.key, may_show=False)
            return members.join_status(store, now, request=args.status, key=args.key)
        if not args.member:
            raise BadArgument("--as is required: the role you ask to join as")
        if not args.profile:
            raise BadArgument("--profile is required: the file that says who you are")
        try:
            profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BadArgument(f"--profile could not be read: {exc}") from exc
        if not isinstance(profile, dict):
            raise BadArgument("--profile must hold a JSON object")
        return members.join(
            store, now, role=args.member, profile=profile, key=args.key, succeed=args.succeed
        )
    if command == "key":
        return owner.rotate_key(store, now)
    if command == "config":
        if args.set is None:
            return owner.get_settings(store)
        if args.key is None or args.value is None:
            raise BadArgument("config set <key> <value>")
        return owner.set_setting(store, now, args.key, args.value)
    if command == "close":
        return owner.close_bus(store, now)
    if command == "admin" and args.admin_command == "eject":
        return owner.eject(store, now, role=args.role, reason=args.reason, confirm=args.confirm)
    if command == "metrics":
        from agenthex import metrics

        return {"figures": metrics.figures(store, now), "advice": metrics.advice(store, now)}
    if command == "status":
        from agenthex.rules import status

        return status.status(store, now)
    if command == "log":
        return owner.log(store, now, tag=args.tag, after=args.after, limit=args.limit)
    if command == "wp":
        return _wp(args, store, now, actor)
    if command == "lock":
        if args.lock_command == "list":
            # A look: anyone may, and it needs no member.
            return locks.listing(store, wp_id=args.wp_id)
        assert actor is not None
        if args.lock_command == "add":
            return locks.claim(store, now, wp_id=args.wp_id, actor=actor, paths=list(args.paths))
        return locks.release(store, now, wp_id=args.wp_id, actor=actor, paths=list(args.paths))
    if command == "admin" and args.admin_command == "release":
        if args.confirm != args.paths[0]:
            raise BadArgument("The confirmation is the first path, given again with --confirm.", {"confirm": args.paths[0]})
        if not args.reason.strip():
            raise BadArgument("--reason is required: why the lock is taken off")
        return locks.force_release(store, now, list(args.paths), reason=args.reason.strip())
    raise BadArgument(f"unknown command {command!r}")


def _wp(args: argparse.Namespace, store: Store, now: int, actor: sqlite3.Row | None) -> dict[str, Any]:
    """One work-package command, by the action named after `wp`."""
    wp_id = getattr(args, "wp_id", None)
    if args.wp_command == "show":
        return packages.show(store, now, wp_id=wp_id)
    if args.wp_command == "list":
        return packages.listing(store, now, state=args.state)
    assert actor is not None
    named = [n.strip() for n in (args.named or "").split(",") if n.strip()] if hasattr(args, "named") else []
    if args.wp_command == "open":
        return packages.create(
            store, now, actor=actor, title=args.title, spec=_spec(args.spec), named=named,
            paths=list(args.path), take=args.take, delivery=args.delivery,
        )
    if args.wp_command == "take":
        return packages.take(store, now, actor=actor, wp_id=wp_id, delivery=args.delivery)
    if args.wp_command == "note":
        return packages.note(store, now, actor=actor, wp_id=wp_id, text=args.text)
    if args.wp_command == "deliver":
        return packages.deliver(store, now, actor=actor, wp_id=wp_id, note=args.note)
    if args.wp_command == "release":
        return packages.give_back(store, now, actor=actor, wp_id=wp_id, note=args.note)
    if args.wp_command == "extend":
        return packages.extend(store, now, actor=actor, wp_id=wp_id, delivery=args.delivery)
    if args.wp_command == "accept":
        return packages.accept(store, now, actor=actor, wp_id=wp_id)
    if args.wp_command == "rework":
        return packages.rework(store, now, actor=actor, wp_id=wp_id, note=args.note)
    return packages.drop(store, now, actor=actor, wp_id=wp_id, reason=args.reason)


def _spec(text: str) -> str:
    """The specification as given, or read from a file named after `@`."""
    if not text.startswith("@"):
        return text
    try:
        return Path(text[1:]).read_text(encoding="utf-8")
    except OSError as exc:
        raise BadArgument(f"--spec could not be read: {exc}") from exc


def _split_monitor(argv: list[str]) -> tuple[str | None, list[str]] | None:
    """When `monitor` is the command: the bus it was pointed at, and its own arguments.

    `--bus DIR` may stand anywhere, as with every command; the monitor's own
    arguments are whatever else follows `monitor`.
    """
    rest: list[str] = []
    override: str | None = None
    i = 0
    while i < len(argv):
        if argv[i] == "--bus" and i + 1 < len(argv):
            override = argv[i + 1]
            i += 2
            continue
        rest.append(argv[i])
        i += 1
    if not rest or rest[0] != "monitor":
        return None
    return override, rest[1:]


def _takes_a_member(args: argparse.Namespace) -> bool:
    """Whether a command of `wp` or `lock` is one a member makes, and not a look.

    These are the commands whose `--as` argparse cannot require on its own, since it
    may have been given before the action.
    """
    if args.command == "wp":
        return args.wp_command not in ("show", "list")
    if args.command == "lock":
        return args.lock_command != "list"
    return False


def _needs_platform(args: argparse.Namespace) -> bool:
    """What may be done only while AgentHex is running (D67).

    A bus is `stopped` while AgentHex is not: nothing on it may be changed by a
    member or an applicant, and no bus is made. A look, `recv` and the lookups
    without a credential, still answers.
    """
    if args.command == "create":
        return True
    return getattr(args, "member", None) is not None and args.command != "recv"


def _recv_waiting(args: argparse.Namespace, store: Store, actor_id: int) -> dict[str, Any]:
    """`recv --wait`: look again and again, settling at every look, until mail comes.

    Every look is a settling, so a member that waits keeps the bus advancing while
    it does (plan section 6.2).
    """
    deadline = time.monotonic() + args.wait
    poll_s = args.poll_ms / 1000.0
    while True:
        with store.transaction():
            now = store.now
            settling.settle(store, now, actor_id=actor_id)
            actor = store.member(actor_id)
            assert actor is not None
            payload = messages.recv(store, now, actor=actor, limit=args.limit, after=args.after)
        payload["timed_out"] = not payload["messages"]
        if payload["messages"]:
            return payload
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return payload
        time.sleep(min(poll_s, remaining))


def _status_waiting(args: argparse.Namespace, store: Store) -> dict[str, Any]:
    """`join --status --wait`: look again and again until the request no longer waits.

    An applicant has no seat and triggers nothing; each look is still a settling, as
    any call is.
    """
    deadline = time.monotonic() + args.wait
    while True:
        with store.transaction():
            now = store.now
            settling.settle(store, now)
            payload = members.join_status(store, now, request=args.status, key=args.key)
        if payload["state"] != "pending" or time.monotonic() >= deadline:
            return payload
        time.sleep(min(0.4, max(0.0, deadline - time.monotonic())))


def run(
    argv: list[str] | None = None,
    *,
    clock: Clock | None = None,
    out: TextIO | None = None,
    agenthex_running: bool | None = None,
    start_platform: bool = True,
) -> int:
    """Run one command and print its JSON. Returns the exit code.

    `clock` is injectable, so that a test moves time instead of waiting. No command
    starts a process: keeping time is the platform's (plan section 6.4), and a test
    must leave nothing behind.

    `agenthex_running` stands in for the platform's mark (D67): a test gives the
    answer, and never depends on whether a platform is running on the machine.
    `start_platform` false is for a test, which must not start a server: with no
    command, or with `serve`, a command is then said to be missing.
    """
    out = out if out is not None else sys.stdout
    try:
        if hasattr(out, "reconfigure"):
            out.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        split = _split_monitor([str(a) for a in (argv or [])])
        if split is not None:
            # The monitor is a view and not a call: it prints text and parses its own
            # arguments, so everything after `monitor` is left to it.
            from agenthex import monitor

            override, after = split
            return monitor.main(after, bus_dir=busdir.resolve(Path.cwd(), override))
        args = build_parser().parse_args(argv)
        if args.command is None or args.command == "serve":
            # With no command the owner gets the platform: its pages in a new tab.
            if not start_platform:
                raise BadArgument(
                    "a command is required; with none, or with `serve`, the platform starts",
                    {"commands": sorted(name for name in build_parser()._subparsers._group_actions[0].choices if name != "timer")},
                )
            return platformmod.serve(
                port=args.port if args.command == "serve" else platformmod.DEFAULT_PORT,
                open_browser=(not args.no_open) if args.command == "serve" else True,
            )
        _validate(args)
        if _takes_a_member(args) and getattr(args, "member", None) is None:
            # `--as` may come before or after the action of `wp` and `lock`; it must come.
            raise BadArgument("--as is required: the member in whose name the call is made")
        running = agenthex_running if agenthex_running is not None else platformmod.is_running()
        if _needs_platform(args) and not running:
            raise HexError(
                "agenthex_not_running",
                "AgentHex is not running, and nothing can be changed on a bus while it is not."
                " Wait, and tell the owner, who starts it with `agenthex`.",
                {"hint": "a look still answers: recv, log, status, config"},
            )
        clock = clock or SystemClock()
        if args.command == "timer":
            timer.loop(busdir.resolve(Path.cwd(), args.bus), interval_s=args.interval)
            return 0
        if args.command == "create":
            bus_dir, key = busdir.create(args.workspace, clock=clock)
            payload: dict[str, Any] = {
                "bus": str(bus_dir),
                "workspace": str(bus_dir.parent),
                "key": key,
                "shown_once": True,
            }
        else:
            if args.command == "join":
                bus_dir = busdir.resolve_by_key(args.key, start=Path.cwd(), override=args.bus)
            else:
                bus_dir = busdir.resolve(Path.cwd(), args.bus)
            # A look changes nothing, whether or not the platform is running (D53: no
            # view ever triggers a settling): it is answered from a store opened so
            # that it cannot write, and nothing is settled. On a stopped bus a `recv`
            # and an applicant's `join --status` are looks too (D67): no presence is
            # refreshed and no ask is given a holder.
            looking = _is_a_look(args) or (not running and _is_a_look_only_when_stopped(args))
            store = Store.open(bus_dir, clock=clock, readonly=looking)
            try:
                # An applicant holds the key, not a credential: a join is nobody's call.
                actor_id = (
                    None
                    if args.command == "join"
                    else _resolve_actor(store, bus_dir, getattr(args, "member", None))
                )
                if looking:
                    payload = _execute(args, store, store.now, actor_id, pure=True)
                else:
                    settling.load_rules()
                    if args.command == "recv" and args.wait > 0:
                        payload = _recv_waiting(args, store, actor_id)
                    elif args.command == "join" and args.status is not None and args.wait > 0:
                        payload = _status_waiting(args, store)
                    else:
                        with store.transaction():
                            now = store.now
                            busy_end_cause = "left" if args.command == "leave" else "call"
                            settling.settle(
                                store, now, actor_id=actor_id, busy_end_cause=busy_end_cause
                            )
                            payload = _execute(args, store, now, actor_id)
                            # What the operation changed may end a round of offering: the
                            # last member offered acknowledging the announcement is not a
                            # deadline, and only this look sees it.
                            packages.check_rounds(store, now)
            finally:
                store.close()
    except HexError as exc:
        error: dict[str, Any] = {"code": exc.code, "message": exc.message}
        if exc.details is not None:
            error["details"] = exc.details
        _emit(out, {"ok": False, "error": error})
        return 2 if isinstance(exc, BadArgument) else 1
    except NotImplementedError:
        # A rule whose body is not written yet (stage S2, in another's hands): said
        # in the contract's own form, and not as a traceback.
        _emit(
            out,
            {"ok": False, "error": {"code": "not_built", "message": "That command is not built yet."}},
        )
        return 1
    except (sqlite3.Error, OSError) as exc:
        _emit(out, {"ok": False, "error": {"code": "storage_error", "message": str(exc)}})
        return 1
    _emit(out, {"ok": True, **payload})
    return 0


def _emit(out: TextIO, payload: dict[str, Any]) -> None:
    out.write(json.dumps(payload, ensure_ascii=False) + "\n")
    out.flush()


def main() -> int:
    try:
        return run(sys.argv[1:])
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
