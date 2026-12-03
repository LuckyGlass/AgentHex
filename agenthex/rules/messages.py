"""Messages: sending, receiving and acknowledging; and the rules of an ask.

Plan sections 7.3 to 7.6. An ask owes a reply and can be withdrawn; an inform owes
nothing and never is. When one answer is enough, the first member whose `recv`
returns the ask holds it, and other members are not returned it meanwhile. The
member doing the work makes no decision about any of this.

Who owes an answer decides the rest. For an ask that every receiver answers, each
receiver owes its own answer until it gives it. For an ask that needs one answer,
the holder owes it: the others were kept from the ask, so they are not warned when
it is overdue, and their reply does not settle it. A hold exists only where there
is somebody to keep the ask from. A direct ask has no holder, and its one receiver
owes the answer from the moment the ask is sent.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from agenthex import clock as clockmod
from agenthex import events, identity, messaging, pending
from agenthex import settings as settingsmod
from agenthex import settling
from agenthex.errors import BadArgument, HexError
from agenthex.store import LIVE_STATES, Store

ALL = "all"
ANSWERED = "answered"
WITHDRAWN = "withdrawn"


def _bad(code: str, message: str, details: dict[str, Any] | None = None) -> BadArgument:
    """A bad argument that a member, a test and the skill can name by its code."""
    error = BadArgument(message, details)
    error.code = code
    return error


# ---- sending


def _addressed(store: Store, actor: sqlite3.Row, to: str) -> tuple[list[sqlite3.Row], str | None]:
    """The members a message is for, and the `to` it was sent to when that was `all`.

    `all` is every present member but the sender, and stands alone. A name is a
    member that is still on the bus, in any spelling of its case, and not the sender.
    Who is on the bus is looked up at this moment: the list never grows afterwards.
    """
    names = [part.strip() for part in str(to).split(",") if part.strip()]
    empty = _bad("empty_recipients", "The message has no recipient: name members, or `all`.")
    if not names:
        raise empty
    me = int(actor["id"])
    spec: str | None = None
    if names == [ALL]:
        found = [m for m in store.present_members() if int(m["id"]) != me]
        spec = ALL
    else:
        if ALL in names:
            raise _bad(
                "invalid_recipients",
                "`all` is every present member but the sender, and is not combined with names.",
                {"invalid": [ALL]},
            )
        live = store.live_members()
        on_bus = {identity.fold(m["role"]) for m in store.members()}
        found = []
        unknown: list[str] = []
        refused: list[str] = []
        for name in names:
            matches = [m for m in live if identity.fold(m["role"]) == identity.fold(name)]
            if matches and int(matches[0]["id"]) == me:
                refused.append(name)
            elif matches:
                found.extend(matches)
            elif identity.fold(name) in on_bus:
                # Left, replaced or ejected: a member that was, and is no longer.
                refused.append(name)
            else:
                unknown.append(name)
        if unknown:
            raise _bad(
                "unknown_role",
                f"No member of the bus is called {_listing(unknown)}. `roster` lists the names in use.",
                {"unknown": unknown},
            )
        if refused:
            raise _bad(
                "invalid_recipients",
                "A recipient is a member that is on the bus and is not the sender. These are not: "
                + _listing(refused),
                {"invalid": refused},
            )
    if not found:
        raise empty
    unique: dict[int, sqlite3.Row] = {}
    for member in found:
        unique.setdefault(int(member["id"]), member)
    return list(unique.values()), spec


def _answer_mode(answer: str | None, receivers: list[sqlite3.Row]) -> str:
    """One receiver needs one answer. Several need the sender to say which it means,
    and when it did not, every receiver answers (D35)."""
    mode = answer or (messaging.ONE_ANSWER if len(receivers) == 1 else messaging.EACH_ANSWER)
    if mode not in (messaging.ONE_ANSWER, messaging.EACH_ANSWER):
        raise BadArgument(
            f"--answer is {messaging.ONE_ANSWER} or {messaging.EACH_ANSWER}", {"answer": answer}
        )
    return str(mode)


def _deadlines(
    due: str | None, now: int, kind: str, settings: dict[str, Any]
) -> tuple[int | None, int | None]:
    """When the answer starts to be overdue, and when waiting ends.

    The due is the sender's to set, and otherwise the default of the kind (P01). The
    hard deadline is the owner's, by kind, and is never the sender's to set (D36).
    """
    default = settings.get(f"due.{kind}")
    due_ms = None if default is None else now + int(default)
    if due is not None:
        try:
            due_ms = clockmod.parse_moment(due, now)
        except ValueError as exc:
            raise BadArgument(f"--due is not a moment: {exc}", {"due": due}) from exc
        if due_ms <= now:
            raise BadArgument(
                "--due is later than now: a moment that has passed is no deadline", {"due": due}
            )
    hard = settings.get(f"hard_due.{kind}")
    return due_ms, None if hard is None else now + int(hard)


def send(
    store: Store,
    now: int,
    *,
    actor: sqlite3.Row,
    to: str,
    kind: str,
    body: str,
    reply_to: int | None = None,
    tag: str | None = None,
    due: str | None = None,
    answer: str | None = None,
) -> dict[str, Any]:
    """Put a message on the bus in the name of the caller (plan section 7.1).

    Returns what the sender needs: the id, the time, the recipients, and for an ask
    when it is due and when it will be withdrawn if nobody answers. Those two are
    the sender's alone: it is the one who waits.
    """
    if not body.strip():
        raise _bad("empty_body", "The body of the message is empty: say what you have to say.")
    if kind in messaging.SYSTEM_KINDS:
        raise _bad("not_member_kind", f"Only the System sends a {kind}.", {"kind": kind})
    settings = settingsmod.load(store)
    owes = settingsmod.owes_reply(settings, kind)
    if owes is None:
        raise _bad(
            "invalid_kind",
            f"{kind} is not a kind in use on this bus.",
            {"kind": kind, "kinds": sorted(settingsmod.kinds(settings))},
        )
    receivers, spec = _addressed(store, actor, to)
    if reply_to is not None and store.message(reply_to) is None:
        raise _bad(
            "unknown_reply_to", f"There is no message {reply_to} to reply to.", {"reply_to": reply_to}
        )
    ask = _reply_answers(store, actor, reply_to) if reply_to is not None else None

    # An inform owes nothing, so `--due` and `--answer` mean nothing to it: it has no
    # deadlines and is never withdrawn.
    mode = due_ms = hard_ms = None
    if owes:
        mode = _answer_mode(answer, receivers)
        due_ms, hard_ms = _deadlines(due, now, kind, settings)
    msg_id = messaging.post(
        store,
        now,
        kind=kind,
        body=body,
        recipient_ids=[int(m["id"]) for m in receivers],
        sender_member_id=int(actor["id"]),
        reply_to=reply_to,
        tag=tag or None,
        to_spec=spec,
        answer_mode=mode,
        due_ms=due_ms,
        hard_due_ms=hard_ms,
    )
    for rule, at in ((pending.ASK_DUE, due_ms), (pending.ASK_HARD_DUE, hard_ms)):
        if at is not None:
            pending.arm(store, rule, msg_id, at)
    out: dict[str, Any] = {
        "msg_id": msg_id,
        "created_at": clockmod.iso(now),
        "sender": actor["role"],
        "recipients": [str(m["role"]) for m in receivers],
        "kind": kind,
        "reply_to": reply_to,
        "tag": tag or None,
        "due_at": clockmod.iso(due_ms),
        "hard_due_at": clockmod.iso(hard_ms),
    }
    if mode is not None:
        out["answer"] = mode
    busy_recipients = [
        {
            "role": str(m["role"]),
            "until": clockmod.iso(int(m["away_until_ms"])),
            "note": m["away_note"],
        }
        for m in receivers
        if _busy(m, now)
    ]
    if busy_recipients:
        out["busy_recipients"] = busy_recipients
    if ask is not None and _settle_answer(store, now, actor, ask):
        out["settled"] = int(ask["id"])
    elif reply_to is not None:
        _ack_replied(store, now, actor, reply_to)
    return out


def _ack_replied(store: Store, now: int, actor: sqlite3.Row, reply_to: int) -> None:
    """Replying to a message is proof of receipt (D77). Open proposals still need a vote."""
    parent = store.message(reply_to)
    if parent is None:
        return
    if parent["kind"] in messaging.PROPOSAL_KINDS and parent["closed_ms"] is None:
        return
    me = int(actor["id"])
    if store.one("SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ?", (reply_to, me)) is not None:
        messaging.add_receipt(store, now, reply_to, me)


# ---- replying


def _answerers(store: Store, ask_id: int) -> set[int]:
    """Who has answered an ask. An answer is a reply that settled a part of the ask;
    an acknowledgement only says that the ask was received."""
    rows = store.all(
        "SELECT actor_member_id FROM events WHERE kind = ? AND ref = ?",
        (events.ASK_ANSWERED, f"msg:{ask_id}"),
    )
    return {int(row["actor_member_id"]) for row in rows if row["actor_member_id"] is not None}


def _owing(store: Store, ask: sqlite3.Row) -> list[int]:
    """The recipients that may still answer, in the order they were addressed: not
    withdrawn from the ask, and no answer given."""
    answered = _answerers(store, int(ask["id"]))
    return [
        int(row["member_id"])
        for row in store.recipients(int(ask["id"]))
        if row["withdrawn_ms"] is None and int(row["member_id"]) not in answered
    ]


def _reply_answers(store: Store, actor: sqlite3.Row, reply_to: int) -> sqlite3.Row | None:
    """The ask that this reply is the answer to, or None when it is only a message in
    the thread.

    Any member may answer in a thread; only a recipient's reply counts as the answer
    to an ask (I04). The reply is refused when it cannot be one.
    """
    ask = store.message(reply_to)
    assert ask is not None
    if ask["answer_mode"] is None:
        return None
    me = int(actor["id"])
    if store.one(
        "SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ?", (reply_to, me)
    ) is None:
        return None
    answerers = _answerers(store, reply_to)
    if me in answerers or (ask["closed_ms"] is not None and ask["outcome"] == ANSWERED):
        who = me if me in answerers else next(iter(answerers), me)
        role = store.member(who)
        assert role is not None
        raise HexError(
            "ask_already_answered",
            f"Message {reply_to} was already answered by {role['role']}.",
            {"answered_by": role["role"]},
        )
    if ask["closed_ms"] is not None:
        # Withdrawn before this member answered. The reply is late, and it is still
        # worth reading: it travels as a message in the thread.
        return None
    # An ask that is held is answered by its holder. An ask that nobody holds is free
    # to be taken, and the first answer from a recipient settles it.
    holder = ask["holder_member_id"]
    if ask["answer_mode"] == messaging.ONE_ANSWER and holder is not None and int(holder) != me:
        holding = store.member(int(holder))
        assert holding is not None
        raise HexError(
            "ask_held",
            f"Message {reply_to} is with {holding['role']}, which took it first. Its answer settles it.",
            {"holder": holding["role"]},
        )
    return ask


def _settle_answer(store: Store, now: int, actor: sqlite3.Row, ask: sqlite3.Row) -> bool:
    """Let the reply be the answer. Returns whether the ask is now over for everybody.

    A reply is proof of receipt, so the answerer's receipt is written with it. An
    ask that is over leaves every inbox, and nothing more is waited for.
    """
    ask_id = int(ask["id"])
    me = int(actor["id"])
    messaging.add_receipt(store, now, ask_id, me)
    events.record(store, now, events.ASK_ANSWERED, f"msg:{ask_id}", me)
    if ask["answer_mode"] != messaging.ONE_ANSWER and _owing(store, ask):
        return False
    messaging.close(store, now, ask_id, ANSWERED)
    for rule in (pending.ASK_DUE, pending.ASK_HOLD, pending.ASK_HARD_DUE):
        pending.cancel(store, rule, ask_id)
    return True


# ---- receiving


def _live(store: Store, member_id: int) -> bool:
    row = store.member(member_id)
    return row is not None and row["state"] in LIVE_STATES


def _busy(actor: sqlite3.Row, now: int) -> bool:
    until = actor["away_until_ms"]
    return until is not None and int(until) > now


_AUTO_ACK_SYSTEM_KINDS = ("notice", "warning", "probe")


def _is_offer_announcement(row: sqlite3.Row) -> bool:
    if row["kind"] == "offer":
        return True
    raw = row["data"]
    if not raw:
        return False
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return False
    return isinstance(data, dict) and "offer_round" in data


def _auto_ackable(row: sqlite3.Row) -> bool:
    """Messages that owe no further action are acknowledged on delivery by `recv` (D77).

    Proposals need a vote, asks need a reply, and package offers use explicit `ack` to
    decline a round (D43). Everything else (`notice`, `warning`, `probe`, and member
    informs) is acknowledged automatically when returned on a running bus.
    """
    kind = str(row["kind"])
    if kind in _AUTO_ACK_SYSTEM_KINDS:
        return True
    if kind in messaging.SYSTEM_KINDS:
        return False
    return row["answer_mode"] is None and not _is_offer_announcement(row)


def _free_ask(row: sqlite3.Row) -> bool:
    """An ask that needs one answer and that nobody holds: the next member to be
    returned it holds it."""
    return row["answer_mode"] == messaging.ONE_ANSWER and row["holder_member_id"] is None


def recv(
    store: Store,
    now: int,
    *,
    actor: sqlite3.Row,
    limit: int | None = None,
    after: int | None = None,
    hold: bool = True,
) -> dict[str, Any]:
    """What the member has not acknowledged and may see, in the order of section 7.5.

    Never acknowledges anything. The first unheld ask that needs one answer, when
    returned, makes the member its holder.
    """
    if limit is not None and limit <= 0:
        raise BadArgument("--limit must be greater than zero")
    me = int(actor["id"])
    # Three tiers, each by id (D65): warnings, the System's other messages, ordinary
    # mail. An ask held by another member is left out: it is not this member's to do.
    rows = store.all(
        """
        SELECT m.* FROM messages m
        JOIN recipients r ON r.msg_id = m.id AND r.member_id = ?
        LEFT JOIN receipts a ON a.msg_id = m.id AND a.member_id = ?
        WHERE a.member_id IS NULL
          AND m.closed_ms IS NULL
          AND r.withdrawn_ms IS NULL
          AND NOT (m.answer_mode = 'one' AND m.holder_member_id IS NOT NULL
                   AND m.holder_member_id <> ?)
          AND (? IS NULL OR m.id > ?)
        ORDER BY CASE WHEN m.kind = 'warning' THEN 0
                      WHEN m.sender_member_id IS NULL THEN 1
                      ELSE 2 END,
                 m.id
        """
        + ("" if limit is None else " LIMIT ?"),
        (me, me, me, after, after) if limit is None else (me, me, me, after, after, limit),
    )
    if _busy(actor, now):
        # A member that is busy is never made holder, and is not returned such an ask
        # (I05). Its next call ends the busy first (plan 8.4), so a member is hardly
        # ever busy here: this keeps the rule where the rule is.
        rows = [row for row in rows if not _free_ask(row)]
    if hold:
        for row in rows:
            # An ask that nobody holds is this member's from the moment it was sent, as
            # a direct ask is; there is no hold to record when it was first taken in
            # hand, so that is recorded here, once for each member. Not on a stopped
            # bus, where a recv is a look and writes nothing.
            if row["answer_mode"] is not None and row["holder_member_id"] is None:
                taken = store.one(
                    "SELECT 1 FROM events WHERE kind = ? AND ref = ? AND actor_member_id = ?",
                    (events.ASK_FETCHED, f"msg:{int(row['id'])}", me),
                )
                if taken is None:
                    events.record(store, now, events.ASK_FETCHED, f"msg:{int(row['id'])}", me)
            if _auto_ackable(row):
                messaging.add_receipt(store, now, int(row["id"]), me)
    if hold:
        _take_hold(store, now, me, rows)
    return {"role": actor["role"], "messages": [messaging.member_view(store, row) for row in rows]}


def _take_hold(store: Store, now: int, me: int, rows: list[sqlite3.Row]) -> None:
    """Make the member the holder of the first ask returned to it that needs one
    answer, that nobody holds, and that another receiver may answer as well.

    The hold keeps the ask from the others for `ask_hold`. One per `recv`: the rest
    are left for the rest of the members.
    """
    for row in rows:
        if not _free_ask(row):
            continue
        ask_id = int(row["id"])
        others = [
            r for r in store.recipients(ask_id) if r["withdrawn_ms"] is None and int(r["member_id"]) != me
        ]
        if not others:
            # Nobody to keep it from. The ask is this member's own from the moment it
            # was sent, like any direct ask: there is nothing to hold and nothing to end.
            continue
        hold_until = now + int(settingsmod.load(store)["ask_hold"])
        store.run(
            "UPDATE messages SET holder_member_id = ?, hold_until_ms = ? WHERE id = ?",
            (me, hold_until, ask_id),
        )
        pending.arm(store, pending.ASK_HOLD, ask_id, hold_until)
        events.record(store, now, events.ASK_HELD, f"msg:{ask_id}", me)
        return


# ---- acknowledging


def ack(
    store: Store, now: int, *, actor: sqlite3.Row, msg_id: int, note: str | None = None
) -> dict[str, Any]:
    """Record that the member received a message. Idempotent; refused for anyone else."""
    msg = store.message(msg_id)
    if msg is None:
        raise _bad("unknown_message", f"There is no message {msg_id}.", {"msg_id": msg_id})
    me = int(actor["id"])
    if store.one("SELECT 1 FROM recipients WHERE msg_id = ? AND member_id = ?", (msg_id, me)) is None:
        raise HexError(
            "not_a_recipient",
            f"{actor['role']} is not a recipient of message {msg_id}.",
            {"msg_id": msg_id},
        )
    receipt = store.one("SELECT * FROM receipts WHERE msg_id = ? AND member_id = ?", (msg_id, me))
    if receipt is not None:
        # The receipt of the first time is the one that stands: a vote is one (D25).
        return {
            "msg_id": msg_id,
            "role": actor["role"],
            "already_acked": True,
            "acked_at": clockmod.iso(int(receipt["acked_ms"])),
            "note": receipt["note"],
        }
    if msg["kind"] in messaging.PROPOSAL_KINDS and msg["closed_ms"] is None:
        # A vote is a receipt with a verdict (D25). Acknowledged as received, the
        # proposal would hold a receipt of this member without one, and the vote
        # could never be cast.
        raise HexError(
            "vote_required",
            f"Message {msg_id} is a proposal. Answer it with `agenthex vote {msg_id} --accept`,"
            " or with `--reject`.",
            {"msg_id": msg_id},
        )
    messaging.add_receipt(store, now, msg_id, me, note=note)
    return {
        "msg_id": msg_id,
        "role": actor["role"],
        "already_acked": False,
        "acked_at": clockmod.iso(now),
        "note": note,
    }


# ---- the deadline rules of an ask


def _open_ask(store: Store, ref: str) -> sqlite3.Row | None:
    """The ask a deadline is about, while its deadline still means anything. An ask
    that is over, answered or withdrawn, is left alone; an inform has no deadlines."""
    row = store.message(int(ref))
    if row is None or row["closed_ms"] is not None or row["answer_mode"] is None:
        return None
    return row


def member_gone(store: Store, now: int, member_id: int) -> None:
    """A member that has left, been replaced or been ejected owes no answer any more.

    A hold it had on an ask ends at once, so that the others may take the ask
    instead of waiting out the hold. It is withdrawn from every ask it still owed an
    answer to; an ask that is then left with nobody to answer is over, and the
    sender is told who did not answer.
    """
    from agenthex.rules import presence

    presence.release_holds(store, now, member_id, cause="holder_gone")
    asks = store.all(
        "SELECT * FROM messages WHERE answer_mode IS NOT NULL AND closed_ms IS NULL ORDER BY id"
    )
    if not asks:
        return
    store.run(
        "UPDATE recipients SET withdrawn_ms = ? WHERE member_id = ? AND withdrawn_ms IS NULL",
        (now, member_id),
    )
    for ask in asks:
        ask_id = int(ask["id"])
        if _owing(store, ask):
            continue
        # The member was owed an answer, or the ask would have been closed already.
        # So the ask ended with an answer it never got, whoever else answered.
        answered = bool(_answerers(store, ask_id))
        silent = [] if answered else [int(r["member_id"]) for r in store.recipients(ask_id)]
        messaging.close(store, now, ask_id, WITHDRAWN)
        for rule in (pending.ASK_DUE, pending.ASK_HOLD, pending.ASK_HARD_DUE):
            pending.cancel(store, rule, ask_id)
        if not answered:
            events.record(store, now, events.MESSAGE_WITHDRAWN, f"msg:{ask_id}")
        _tell_sender(store, now, ask, silent if silent else [member_id], len(store.recipients(ask_id)))


def _listing(roles: list[str]) -> str:
    if len(roles) > 1:
        return ", ".join(roles[:-1]) + " and " + roles[-1]
    return roles[0]


def _to_warn(store: Store, ask: sqlite3.Row) -> list[int]:
    """Who owes an answer to an open ask at this moment, and has not given it."""
    left = _owing(store, ask)
    if ask["answer_mode"] != messaging.ONE_ANSWER:
        return left
    holder = ask["holder_member_id"]
    if holder is not None and int(holder) in left:
        # The holder alone: the others were kept from the ask, and were not given it.
        return [int(holder)]
    # Nobody holds it, so nobody was given it. One receiver left is the exception:
    # it owes the answer as the receiver of a direct ask does, from the moment the
    # ask was sent.
    return left if len(left) == 1 else []


@settling.rule(pending.ASK_DUE)
def ask_due(store: Store, now: int, ref: str) -> None:
    """An ask is overdue: warn, once, each non-busy member that owes an answer and has not given it (D76)."""
    ask = _open_ask(store, ref)
    if ask is None:
        return
    ask_id = int(ask["id"])
    from_role = messaging.role_of(store, ask["sender_member_id"])
    for member_id in _to_warn(store, ask):
        member = store.member(member_id)
        if member is not None and member["state"] in LIVE_STATES and not _busy(member, now):
            messaging.warn(
                store,
                now,
                member_id,
                f"Your answer to message {ask_id} ({ask['kind']} from {from_role}) is overdue.",
                about=f"msg:{ask_id}",
                warning="reply_overdue",
            )


@settling.rule(pending.ASK_HOLD)
def ask_hold_ended(store: Store, now: int, ref: str) -> None:
    """The holder did not answer in time: the hold ends and the ask goes back to the others.

    Whoever `recv`s it next takes it. When no other recipient is left to answer,
    nothing more happens here: the hard deadline ends the ask.
    """
    ask = _open_ask(store, ref)
    if ask is None or ask["holder_member_id"] is None:
        return
    msg_id = int(ask["id"])
    store.run("UPDATE messages SET holder_member_id = NULL, hold_until_ms = NULL WHERE id = ?", (msg_id,))
    events.record(
        store,
        now,
        events.ASK_HOLD_ENDED,
        f"msg:{msg_id}",
        detail={"cause": "deadline", "holder_member_id": ask["holder_member_id"]},
    )


@settling.rule(pending.ASK_HARD_DUE)
def ask_hard_due(store: Store, now: int, ref: str) -> None:
    """Waiting is over: withdraw what is unanswered and tell the sender who did not respond.

    For an ask that needs one answer nobody has answered, and the whole ask is
    withdrawn. For an ask that every receiver answers, each receiver that has not
    is withdrawn from it, and the ask is over once nobody is left to answer.
    """
    ask = _open_ask(store, ref)
    if ask is None:
        return
    ask_id = int(ask["id"])
    silent = _owing(store, ask)
    recipient_rows = store.recipients(ask_id)
    for member_id in silent:
        store.run(
            "UPDATE recipients SET withdrawn_ms = ? WHERE msg_id = ? AND member_id = ?",
            (now, ask_id, member_id),
        )
    if silent:
        events.record(store, now, events.MESSAGE_WITHDRAWN, f"msg:{ask_id}")
    # Over for everybody. An ask that needs one answer is settled by its one answer or
    # by this; of an ask that every receiver answers, each has now answered or been
    # withdrawn from it. It ended by waiting out only if somebody was withdrawn.
    withdrawn = bool(silent) or any(row["withdrawn_ms"] is not None for row in recipient_rows)
    messaging.close(store, now, ask_id, WITHDRAWN if withdrawn else ANSWERED)
    pending.cancel(store, pending.ASK_DUE, ask_id)
    pending.cancel(store, pending.ASK_HOLD, ask_id)
    if silent:
        _tell_sender(store, now, ask, silent, len(recipient_rows))


def _tell_sender(
    store: Store, now: int, ask: sqlite3.Row, silent: list[int], recipient_count: int
) -> None:
    """The sender alone is told that nobody answered, or who did not (D34)."""
    sender = ask["sender_member_id"]
    if sender is None or not _live(store, int(sender)):
        return
    ask_id = int(ask["id"])
    to = _listing([str(row["role"]) for row in store.recipients(ask_id)])
    if ask["answer_mode"] == messaging.ONE_ANSWER or len(silent) == recipient_count:
        body = f"Nobody answered message {ask_id} ({ask['kind']} to {to}). It is withdrawn."
    else:
        silent_roles = []
        for member_id in silent:
            row = store.member(member_id)
            assert row is not None
            silent_roles.append(str(row["role"]))
        body = (
            f"{_listing(silent_roles)} did not answer message {ask_id}"
            f" ({ask['kind']} to {to}). It is closed."
        )
    messaging.notify(store, now, [int(sender)], body, about=f"msg:{ask_id}")
