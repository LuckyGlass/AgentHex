"""Asks: the hold, the answer, the deadlines and the withdrawal.

Plan sections 7.3 to 7.6. The clock moves with `tick`, which lets the timer settle
what is due, and once by hand, to show that a command settles the same.
The scaffolding is shared with `test_messages.py`: `tests/conftest.py` is not this
module's to change.
"""

from __future__ import annotations

import json
from typing import Any

from agenthex.rules import messages, presence
from agenthex.store import Store
from conftest import Bus
from test_messages import about, at, drain, events, ids, inbox, kinds, member_id, members, refused, send_args

MINUTE = 60_000
CODER = "coder"


def ask_row(bus: Bus, msg_id: int) -> dict[str, Any]:
    return bus.sql("SELECT * FROM messages WHERE id = ?", msg_id)[0]


def closed(bus: Bus, msg_id: int) -> dict[str, Any]:
    return bus.sql("SELECT outcome, closed_ms FROM messages WHERE id = ?", msg_id)[0]


def holder(bus: Bus, msg_id: int) -> str | None:
    """Who holds an ask, by role; None when nobody does."""
    row = bus.sql(
        """
        SELECT m.role AS role FROM messages x LEFT JOIN members m ON m.id = x.holder_member_id
        WHERE x.id = ?
        """,
        msg_id,
    )[0]
    return row["role"]


def deadlines(bus: Bus) -> list[tuple[str, int]]:
    """The deadlines of asks that are still open, in the order they were set."""
    rows = bus.sql(
        "SELECT rule, ref FROM pending WHERE rule LIKE 'ask.%' AND settled_ms IS NULL ORDER BY id"
    )
    return [(row["rule"], int(row["ref"])) for row in rows]


def set_setting(bus: Bus, key: str, value: Any) -> None:
    bus.call("config", "set", key, value if isinstance(value, str) else json.dumps(value))


# ---- what the sender decides, and who owes the answer


def test_one_receiver_needs_one_answer_and_several_need_the_sender_to_say_which(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    direct = bus.send("planner", "coder", "Which target?")["msg_id"]
    alone = bus.send("planner", "coder", "Which target, exactly?", answer="each")["msg_id"]
    bus.inbox(CODER)
    # With one receiver there is nobody to keep the ask from: it has no holder.
    assert (holder(bus, direct), holder(bus, alone)) == (None, None)
    # Several receivers, and the sender did not say: every receiver answers (D35).
    assert bus.send("planner", "coder,reviewer", "Who reviews?")["answer"] == "each"
    assert bus.send("planner", "coder,reviewer", "Who reviews?", answer="one")["answer"] == "one"


def test_a_direct_ask_is_owed_by_its_receiver_from_the_moment_it_is_sent(bus: Bus) -> None:
    members(bus, "planner", "coder")
    ask = bus.send("planner", "coder", "Where does the build fail?")["msg_id"]
    bus.tick(10 * MINUTE)  # coder has not called since the ask was sent
    mail = inbox(bus, CODER)
    assert kinds(mail) == ["warning", "question"]
    assert (mail[0]["about"], mail[1]["msg_id"]) == (about(ask), ask)
    assert holder(bus, ask) is None


# ---- one answer is enough


def test_an_ask_that_needs_one_answer_is_held_by_whoever_receives_it_first(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    assert ids(bus.inbox(CODER)) == [ask]
    assert ask_row(bus, ask)["hold_until_ms"] == bus.clock.now() + 3 * MINUTE
    assert deadlines(bus) == [("ask.due", ask), ("ask.hard_due", ask), ("ask.hold", ask)]
    # While it is held, nobody else is returned it, and goes on with what else it has.
    assert bus.inbox("reviewer") == []

    bus.tick(3 * MINUTE)  # coder did not answer in time: the ask goes back to the others.
    assert holder(bus, ask) is None
    assert ask_row(bus, ask)["hold_until_ms"] is None
    assert deadlines(bus) == [("ask.due", ask), ("ask.hard_due", ask)]
    assert ids(bus.inbox("reviewer")) == [ask]
    assert holder(bus, ask) == "reviewer"

    reply = bus.send("reviewer", "planner", "I can.", kind="report", reply_to=ask)
    assert reply["settled"] == ask
    now = bus.clock.now()
    assert closed(bus, ask) == {"outcome": "answered", "closed_ms": now}
    # It leaves every inbox, and nothing more is waited for.
    assert bus.inbox(CODER) == []
    assert bus.inbox("reviewer") == []
    assert deadlines(bus) == []
    # A reply is proof of receipt: the answerer's receipt is written with it, once.
    assert bus.sql("SELECT acked_ms FROM receipts WHERE msg_id = ?", ask) == [{"acked_ms": now}]
    coder, reviewer = member_id(bus, CODER), member_id(bus, "reviewer")
    assert events(bus, "ask.held", about(ask)) == [(about(ask), coder), (about(ask), reviewer)]
    assert events(bus, "ask.hold_ended", about(ask)) == [(about(ask), None)]
    assert events(bus, "ask.answered", about(ask)) == [(about(ask), reviewer)]


def test_a_reply_from_a_member_that_does_not_hold_the_ask_is_refused_and_names_the_holder(
    bus: Bus,
) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    bus.inbox(CODER)
    late = send_args("reviewer", to="planner", kind="report", body="I can, too.", reply_to=ask)
    error = refused(bus, 1, "ask_held", *late)
    assert error["details"] == {"holder": CODER}
    # Nothing was sent, and the ask stands as it was.
    assert bus.sql("SELECT COUNT(*) AS n FROM messages WHERE reply_to = ?", ask)[0]["n"] == 0
    assert holder(bus, ask) == CODER


def test_a_later_answer_is_refused_and_names_who_answered(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    bus.inbox("reviewer")
    bus.send("reviewer", "planner", "I can.", kind="report", reply_to=ask)
    for late in (CODER, "reviewer"):
        again = send_args(late, to="planner", kind="report", body="Me too.", reply_to=ask)
        error = refused(bus, 1, "ask_already_answered", *again)
        assert error["details"] == {"answered_by": "reviewer"}
    assert bus.sql("SELECT COUNT(*) AS n FROM messages WHERE reply_to = ?", ask)[0]["n"] == 1


def test_an_answer_to_an_ask_that_nobody_holds_settles_it(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    bus.inbox(CODER)
    bus.tick(3 * MINUTE)  # coder let go of it without answering: nobody holds it
    assert holder(bus, ask) is None
    # The first answer settles it (D35), from whoever gives it.
    answer = bus.send(CODER, "planner", "I can, after all.", kind="report", reply_to=ask)
    assert answer["settled"] == ask
    assert closed(bus, ask)["outcome"] == "answered"


def test_one_recv_holds_one_ask_and_leaves_the_others_to_the_others(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    first = bus.send("planner", "coder,reviewer", "First.", answer="one")["msg_id"]
    second = bus.send("planner", "coder,reviewer", "Second.", answer="one")["msg_id"]
    assert ids(bus.inbox(CODER)) == [first, second]
    assert (holder(bus, first), holder(bus, second)) == (CODER, None)
    # The second was returned to coder as well, and is still free for reviewer.
    assert ids(bus.inbox("reviewer")) == [second]
    assert holder(bus, second) == "reviewer"


def test_an_ask_nobody_answered_is_withdrawn_and_the_sender_alone_is_told(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    # No member calls and the timer does not run: the next command settles what ran out.
    bus.clock.advance(15 * MINUTE)
    assert ask_row(bus, ask)["outcome"] is None
    [notice] = inbox(bus, "planner")
    assert (notice["kind"], notice["sender"]) == ("notice", "System")
    assert notice["body"] == (
        f"Nobody answered message {ask} (question to coder and reviewer). It is withdrawn."
    )
    assert (notice["recipients"], notice["about"]) == (["planner"], about(ask))
    assert closed(bus, ask) == {"outcome": "withdrawn", "closed_ms": bus.clock.now()}
    assert events(bus, "message.withdrawn", about(ask)) == [(about(ask), None)]
    # It left the inbox of everybody that had not answered, and nobody else is told.
    assert bus.inbox(CODER) == []
    assert bus.inbox("reviewer") == []
    assert deadlines(bus) == []


# ---- every receiver answers


def test_when_every_receiver_answers_each_settles_its_own_part(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Does the parser build for you?")["msg_id"]
    assert ids(bus.inbox(CODER)) == [ask]
    assert ids(bus.inbox("reviewer")) == [ask]

    first = bus.send(CODER, "planner", "Mine does.", kind="report", reply_to=ask)
    assert "settled" not in first
    assert bus.inbox(CODER) == []  # coder's part is settled
    assert ids(bus.inbox("reviewer")) == [ask]  # reviewer still owes its own
    assert ask_row(bus, ask)["outcome"] is None
    again = send_args(CODER, to="planner", kind="report", body="Mine really does.", reply_to=ask)
    error = refused(bus, 1, "ask_already_answered", *again)
    assert error["details"] == {"answered_by": CODER}

    last = bus.send("reviewer", "planner", "Mine too.", kind="report", reply_to=ask)
    assert last["settled"] == ask
    assert closed(bus, ask)["outcome"] == "answered"
    assert deadlines(bus) == []
    coder, reviewer = member_id(bus, CODER), member_id(bus, "reviewer")
    assert events(bus, "ask.answered", about(ask)) == [(about(ask), coder), (about(ask), reviewer)]


def test_at_the_hard_deadline_those_that_did_not_answer_are_withdrawn_and_the_sender_is_told_who(
    bus: Bus,
) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Does the parser build for you?")["msg_id"]
    bus.inbox(CODER)
    bus.send(CODER, "planner", "Mine does.", kind="report", reply_to=ask)
    bus.tick(10 * MINUTE)  # reviewer's answer is overdue: it is warned, once
    mail = inbox(bus, "reviewer")
    assert kinds(mail) == ["warning", "question"]
    warning = mail[0]
    assert warning["about"] == about(ask)

    bus.tick(5 * MINUTE)  # waiting is over
    rows = bus.sql(
        """
        SELECT m.role AS role, r.withdrawn_ms AS withdrawn_ms
        FROM recipients r JOIN members m ON m.id = r.member_id
        WHERE r.msg_id = ? ORDER BY m.id
        """,
        ask,
    )
    assert [(row["role"], row["withdrawn_ms"] is None) for row in rows] == [
        (CODER, True),
        ("reviewer", False),
    ]
    assert closed(bus, ask) == {"outcome": "withdrawn", "closed_ms": bus.clock.now()}
    assert events(bus, "message.withdrawn", about(ask)) == [(about(ask), None)]
    # The ask has left reviewer's inbox, and the warning was auto-acknowledged on recv (D77).
    assert ids(inbox(bus, "reviewer")) == []
    # The sender is told who did not respond, ahead of the answer it did get.
    mail = inbox(bus, "planner")
    assert kinds(mail) == ["notice", "report"]
    notice = mail[0]
    assert (notice["recipients"], notice["about"]) == (["planner"], about(ask))
    assert notice["body"] == (
        f"reviewer did not answer message {ask} (question to coder and reviewer). It is closed."
    )


# ---- the deadlines of an ask


def test_the_member_that_owes_an_answer_is_warned_once_when_it_is_overdue(bus: Bus) -> None:
    members(bus, "planner", "coder")
    ask = bus.send("planner", "coder", "Where does the build fail?")["msg_id"]
    bus.inbox(CODER)
    bus.tick(10 * MINUTE)  # the due: a warning goes ahead of the ask
    mail = inbox(bus, CODER)
    assert kinds(mail) == ["warning", "question"]
    warning = mail[0]
    assert (warning["sender"], warning["about"]) == ("System", about(ask))
    assert warning["body"] == f"Your answer to message {ask} (question from planner) is overdue."
    bus.tick(4 * MINUTE)  # it is still overdue, and the System says it once (D50)
    # The first warning was auto-acknowledged on recv (D77); no second warning is issued.
    assert kinds(inbox(bus, CODER)) == ["question"]
    assert events(bus, "warning.issued") == [(about(warning["msg_id"]), None)]
    # The warning ends nothing: the answer is still worth giving.
    answer = bus.send(CODER, "planner", "In the linker.", kind="report", reply_to=ask)
    assert answer["settled"] == ask


def test_nobody_is_warned_when_nobody_holds_an_ask_that_more_than_one_member_may_answer(
    bus: Bus,
) -> None:
    members(bus, "planner", "coder", "reviewer")
    bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")
    bus.inbox(CODER)  # coder takes it
    bus.tick(10 * MINUTE)  # its hold ended at three minutes: at the due nobody holds the ask
    # Neither was given it at that moment, so neither is told that it is overdue.
    assert bus.sql("SELECT COUNT(*) AS n FROM messages WHERE kind = 'warning'")[0]["n"] == 0
    assert kinds(inbox(bus, "reviewer")) == ["question"]


def test_the_holder_is_warned_while_it_still_holds_the_ask_at_its_due(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")
    bus.tick(8 * MINUTE)
    bus.inbox(CODER)  # coder takes it again, with three minutes to the due
    bus.tick(2 * MINUTE)
    assert kinds(inbox(bus, CODER)) == ["warning", "question"]


def test_the_sender_may_set_the_due_and_never_the_hard_deadline(bus: Bus) -> None:
    members(bus, "planner", "coder")
    sent = bus.send("planner", "coder", "Where does the build fail?", due="4m")
    assert sent["due_at"] == at(bus, 4 * MINUTE)
    assert sent["hard_due_at"] == at(bus, 15 * MINUTE)  # the owner's, by kind (D36)
    bus.tick(4 * MINUTE)
    assert kinds(inbox(bus, CODER))[0] == "warning"

    bus.tick(MINUTE)
    instant = at(bus, MINUTE)  # an instant says the same thing as a duration
    sent = bus.send("planner", "coder", "And the tests?", due=instant)
    assert sent["due_at"] == instant
    refused(bus, 2, "invalid_argument", *send_args(due="soon"))
    refused(bus, 2, "invalid_argument", *send_args(due=at(bus, -MINUTE)))


def test_a_kind_without_a_due_has_no_warning_and_still_a_hard_deadline(bus: Bus) -> None:
    members(bus, "planner", "coder")
    set_setting(
        bus,
        "kinds",
        {
            "question": {"reply": True},
            "report": {"reply": False},
            "review": {"reply": True},
            "check": {"reply": True},
        },
    )
    set_setting(bus, "hard_due.review", "20m")
    for role in ("planner", CODER):  # every change is announced
        drain(bus, role)

    sent = bus.send("planner", "coder", "Look at the parser.", kind="review")
    ask = sent["msg_id"]
    assert sent["answer"] == "one"  # it owes a reply, so it is an ask
    assert (sent["due_at"], sent["hard_due_at"]) == (None, at(bus, 20 * MINUTE))
    bus.tick(10 * MINUTE)
    assert kinds(inbox(bus, CODER)) == ["review"]  # nothing says that it is overdue
    assert deadlines(bus) == [("ask.hard_due", ask)]
    bus.tick(10 * MINUTE)
    assert closed(bus, ask)["outcome"] == "withdrawn"

    # A kind with neither deadline waits for its answer, for as long as it takes.
    sent = bus.send("planner", "coder", "Say when you are done.", kind="check")
    assert (sent["due_at"], sent["hard_due_at"]) == (None, None)
    bus.tick(60 * MINUTE)
    assert ids(inbox(bus, CODER)) == [sent["msg_id"]]
    assert deadlines(bus) == []


def test_an_inform_is_never_withdrawn_and_has_no_deadlines(bus: Bus) -> None:
    members(bus, "planner", "coder")
    sent = bus.send("planner", "coder", "The build log.", kind="report", due="5m")
    msg_id = sent["msg_id"]
    assert (sent["due_at"], sent["hard_due_at"]) == (None, None)
    bus.tick(60 * MINUTE)
    assert ids(inbox(bus, CODER)) == [msg_id]
    assert ask_row(bus, msg_id)["outcome"] is None
    assert deadlines(bus) == []
    assert events(bus, "warning.issued") == []
    assert events(bus, "message.withdrawn") == []


def test_acknowledging_an_ask_is_not_answering_it(bus: Bus) -> None:
    members(bus, "planner", "coder")
    ask = bus.send("planner", "coder", "Where does the build fail?")["msg_id"]
    assert ids(bus.inbox(CODER)) == [ask]
    bus.call("ack", "--as", CODER, "--msg-id", ask)
    assert inbox(bus, CODER) == []  # it leaves the inbox
    assert ask_row(bus, ask)["outcome"] is None  # and the answer is owed all the same
    bus.tick(15 * MINUTE)
    assert closed(bus, ask)["outcome"] == "withdrawn"
    assert kinds(inbox(bus, "planner")) == ["notice"]
    assert kinds(inbox(bus, CODER)) == ["warning"]  # it was warned, after it acknowledged


# ---- the holder and presence


def test_the_hold_ends_at_once_when_the_holder_is_marked_unreachable(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer", polls={CODER: MINUTE})
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    bus.inbox(CODER)  # coder holds it, for three minutes
    bus.tick(MINUTE)  # coder is quiet for longer than it declared: it is probed
    bus.tick(MINUTE)  # the probe is not answered: coder is unreachable, and its hold ends at once (I13)
    assert holder(bus, ask) is None
    assert ask_row(bus, ask)["hold_until_ms"] is None
    assert events(bus, "ask.hold_ended", about(ask)) == [(about(ask), None)]
    # First what the System says about coder; then the ask, which is free again.
    notice, freed = inbox(bus, "reviewer")
    assert (notice["kind"], notice["about"]) == ("notice", f"member:{member_id(bus, CODER)}")
    assert freed["msg_id"] == ask
    assert holder(bus, ask) == "reviewer"


def test_a_member_that_is_busy_is_not_made_holder(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    ask = bus.send("planner", "coder,reviewer", "Who can review the parser?", answer="one")["msg_id"]
    # A member's next call ends its busy declaration (plan 8.4), so no command reaches `recv` with
    # the member still busy. The rule is run the way a command runs it (I05).
    with Store.open(bus.dir, clock=bus.clock) as store, store.transaction():
        coder = store.member_by_role(CODER)
        presence.busy(store, store.now, actor=coder, duration_ms=10 * MINUTE, note="compiling")
        shown = messages.recv(store, store.now, actor=store.member_by_role(CODER))
    assert shown["messages"] == []
    assert holder(bus, ask) is None


# ---- a reply in a thread


def test_only_a_recipients_reply_is_an_answer(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer", "observer")
    ask = bus.send("planner", "coder", "Where does the build fail?")["msg_id"]
    # Any member may answer in a thread. It settles an ask only from a recipient (I04).
    bus.send("observer", "planner", "I saw that too.", kind="report", reply_to=ask)
    no_rush = bus.send("planner", "coder", "No rush.", kind="report", reply_to=ask)["msg_id"]
    assert ask_row(bus, ask)["outcome"] is None
    assert events(bus, "ask.answered", about(ask)) == []
    # A reply is a message in its own right: it can be an ask, with deadlines of its own.
    asked = bus.send(CODER, "planner", "Which target?", reply_to=no_rush)
    assert (asked["answer"], asked["due_at"]) == ("one", at(bus, 10 * MINUTE))


def test_a_late_answer_to_a_withdrawn_ask_travels_as_a_message(bus: Bus) -> None:
    members(bus, "planner", "coder")
    ask = bus.send("planner", "coder", "Where does the build fail?")["msg_id"]
    bus.tick(15 * MINUTE)
    late = bus.send(CODER, "planner", "In the linker.", kind="report", reply_to=ask)
    assert "settled" not in late
    # The ask is over; the words are still worth reading.
    assert kinds(inbox(bus, "planner")) == ["notice", "report"]


def test_sending_to_a_busy_member_reports_busy_recipients_without_blocking(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    plain = bus.send("planner", "coder", "Ready?")
    assert "busy_recipients" not in plain

    busy_info = bus.call("busy", "--as", CODER, "20m", "--note", "implementing package 1")
    expected = [{"role": CODER, "until": busy_info["busy_until"], "note": "implementing package 1"}]

    sent_q = bus.send("planner", CODER, "Can you check this?", kind="question")
    assert sent_q["busy_recipients"] == expected

    sent_all = bus.send("planner", "all", "Heads up.", kind="report")
    assert sent_all["busy_recipients"] == expected

    # Once the busy window has passed, senders are no longer told the member is busy.
    bus.tick(20 * MINUTE)
    after = bus.send("planner", CODER, "Back yet?", kind="report")
    assert "busy_recipients" not in after


def test_a_busy_member_is_not_warned_when_an_ask_is_overdue(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    bus.call("busy", "--as", CODER, "20m", "--note", "implementing package 1")
    ask = bus.send("planner", "coder,reviewer", "Does the parser build for you?")["msg_id"]

    bus.tick(10 * MINUTE)  # due passes while coder is busy and reviewer is not
    reviewer_mail = inbox(bus, "reviewer")
    assert kinds(reviewer_mail) == ["warning", "question"]
    assert reviewer_mail[0]["about"] == about(ask)
    # Only reviewer was warned; coder was busy so no reply_overdue warning was issued for it (D76).
    assert len(events(bus, "warning.issued")) == 1

    bus.tick(5 * MINUTE)  # hard_due still withdraws the unanswered ask and tells the sender
    assert closed(bus, ask)["outcome"] == "withdrawn"
    assert kinds(inbox(bus, "planner")) == ["notice"]
    # When coder returns after the ask was withdrawn, no stale reply_overdue warning sits in its inbox.
    assert inbox(bus, CODER) == []
