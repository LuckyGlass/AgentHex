"""Messages on the bus: sending, the order of `recv`, and acknowledging.

Every test drives the real command line, with a clock that moves only when told.
The members are put on the bus without a join, so that what is in their inboxes is
what the test put there. What a member is shown is read as a member reads it; what
only AgentHex keeps is read in the store.
"""

from __future__ import annotations

from typing import Any

from agenthex.clock import iso
from conftest import Bus, add_member, attempt

MINUTE = 60_000
# The interval every member declares: longer than any test here moves the clock, so
# that nobody is probed while mail is tested.
QUIET_MS = 12 * 60 * MINUTE


# ---- bringing members onto the bus, and reading what the bus did


def members(bus: Bus, *roles: str, polls: dict[str, int] | None = None) -> None:
    """Put members on the bus for a test about mail, and for nothing else.

    They come without a join: joining is tested in `test_membership.py`. Each
    declares an interval longer than any test here moves the clock, so that nobody
    is probed while mail is tested. `polls` names the roles that declare an
    interval of their own.
    """
    for role in roles:
        add_member(bus, role, poll_interval_ms=(polls or {}).get(role, QUIET_MS))


def drain(bus: Bus, role: str) -> None:
    """Read and acknowledge everything, so that what a test then sends is all there is."""
    for message in bus.inbox(role):
        bus.call("ack", "--as", role, "--msg-id", message["msg_id"])


def refused(bus: Bus, exit_code: int, code: str, *args: Any) -> dict[str, Any]:
    """Run a command that must fail: with this exit code, and this error code."""
    status, payload = attempt(bus, *args)
    assert status == exit_code, payload
    assert list(payload) == ["ok", "error"] and payload["ok"] is False, payload
    error = payload["error"]
    assert error["code"] == code, payload
    assert isinstance(error["message"], str) and error["message"], payload
    return error


def send_args(role: str = "planner", **fields: Any) -> list[Any]:
    """The arguments of a `send` that holds; any field may be replaced."""
    fields = {"to": "coder", "kind": "question", "body": "hello", **fields}
    args: list[Any] = ["send", "--as", role]
    for name, value in fields.items():
        args += [f"--{name.replace('_', '-')}", value]
    return args


def ids(messages: list[dict[str, Any]]) -> list[int]:
    return [message["msg_id"] for message in messages]


def kinds(messages: list[dict[str, Any]]) -> list[str]:
    return [message["kind"] for message in messages]


def at(bus: Bus, ms: int) -> str | None:
    """A moment so far from now, as the command line shows it."""
    return iso(bus.clock.now() + ms)


def about(msg_id: int) -> str:
    """How an event names a message."""
    return f"msg:{msg_id}"


def inbox(bus: Bus, role: str, **flags: Any) -> list[dict[str, Any]]:
    args: list[Any] = ["recv", "--as", role]
    for name, value in flags.items():
        args += [f"--{name.replace('_', '-')}", value]
    return bus.call(*args)["messages"]


def events(bus: Bus, kind: str, ref: str | None = None) -> list[tuple[str, int | None]]:
    """The events of one kind: what each is about, and who did it."""
    rows = bus.sql("SELECT ref, actor_member_id FROM events WHERE kind = ? ORDER BY id", kind)
    return [(str(row["ref"]), row["actor_member_id"]) for row in rows if ref in (None, row["ref"])]


def member_id(bus: Bus, role: str) -> int:
    return int(bus.sql("SELECT id FROM members WHERE role = ?", role)[0]["id"])


def recipients_of(bus: Bus, msg_id: int) -> list[str]:
    """Whom a message was addressed to, as it stands in the store."""
    rows = bus.sql(
        """
        SELECT m.role AS role FROM recipients r JOIN members m ON m.id = r.member_id
        WHERE r.msg_id = ? ORDER BY m.id
        """,
        msg_id,
    )
    return [row["role"] for row in rows]


def count(bus: Bus, what: str, msg_id: int | None = None) -> int:
    """How many rows there are: of a table, or of one message's rows in a table."""
    where = "" if msg_id is None else " WHERE msg_id = ?"
    params: tuple[Any, ...] = () if msg_id is None else (msg_id,)
    return int(bus.sql(f"SELECT COUNT(*) AS n FROM {what}{where}", *params)[0]["n"])


# ---- sending


def test_a_direct_ask_is_settled_by_its_receivers_reply(bus: Bus) -> None:
    members(bus, "planner", "coder")
    sent = bus.send("planner", "coder", "Where does the build fail?", tag="build")
    ask = sent["msg_id"]
    assert sent == {
        "ok": True,
        "msg_id": ask,
        "created_at": at(bus, 0),
        "sender": "planner",
        "recipients": ["coder"],
        "kind": "question",
        "reply_to": None,
        "tag": "build",
        "due_at": at(bus, 10 * MINUTE),
        "hard_due_at": at(bus, 15 * MINUTE),
        "answer": "one",
    }
    [shown] = bus.inbox("coder")
    assert shown == {
        "msg_id": ask,
        "created_at": at(bus, 0),
        "sender": "planner",
        "kind": "question",
        "body": "Where does the build fail?",
        "recipients": ["coder"],
        "tag": "build",
        "answer": "one",
    }
    reply = bus.send("coder", "planner", "In the linker.", kind="report", reply_to=ask)
    assert (reply["reply_to"], reply["settled"]) == (ask, ask)
    closed = bus.sql("SELECT outcome, closed_ms FROM messages WHERE id = ?", ask)[0]
    assert closed == {"outcome": "answered", "closed_ms": bus.clock.now()}
    assert bus.inbox("coder") == []
    assert ids(bus.inbox("planner")) == [reply["msg_id"]]


def test_an_inform_owes_nothing_and_is_sent_without_deadlines(bus: Bus) -> None:
    members(bus, "planner", "coder")
    sent = bus.send("planner", "coder", "The build log.", kind="report", due="5m", answer="each")
    assert "answer" not in sent
    assert (sent["due_at"], sent["hard_due_at"]) == (None, None)
    assert bus.sql("SELECT rule FROM pending WHERE rule LIKE 'ask.%'") == []


def test_a_broadcast_goes_to_every_present_member_but_the_sender(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    sent = bus.send("planner", "all", "Stand-up at nine.", kind="report")
    assert sent["recipients"] == ["coder", "reviewer"]
    assert ids(bus.inbox("coder")) == [sent["msg_id"]]
    assert ids(bus.inbox("reviewer")) == [sent["msg_id"]]
    assert bus.inbox("planner") == []


def test_recipients_are_fixed_when_the_message_is_sent(bus: Bus) -> None:
    members(bus, "planner", "coder")
    sent = bus.send("planner", "all", "Stand-up at nine.", kind="report")
    members(bus, "latecomer")
    assert sent["msg_id"] not in ids(bus.inbox("latecomer"))
    # `all` meant every present member at that moment, and it still means the same.
    assert recipients_of(bus, sent["msg_id"]) == ["coder"]


def test_a_role_is_matched_without_regard_to_its_case(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    sent = bus.send("planner", "Coder, REVIEWER, coder", "Hello both.", kind="report")
    assert sent["recipients"] == ["coder", "reviewer"]
    assert recipients_of(bus, sent["msg_id"]) == ["coder", "reviewer"]


# ---- receiving


def test_recv_returns_warnings_then_the_systems_mail_then_ordinary_mail(bus: Bus) -> None:
    members(bus, "planner", "coder")
    bus.send("planner", "coder", "Where does the build fail?")
    bus.tick(15 * MINUTE)  # Nobody answered: the sender alone is told, by a notice.
    report = bus.send("coder", "planner", "The build log.", kind="report")["msg_id"]
    asked = bus.send("coder", "planner", "Which target?")["msg_id"]
    bus.tick(10 * MINUTE)  # `asked` is overdue: a warning to planner.
    later = bus.send("coder", "planner", "And the test log.", kind="report")["msg_id"]
    mail = bus.inbox("planner")
    assert kinds(mail) == ["warning", "notice", "report", "question", "report"]
    assert [message["sender"] for message in mail] == ["System", "System", "coder", "coder", "coder"]
    warning, notice = mail[0], mail[1]
    assert ids(mail) == [warning["msg_id"], notice["msg_id"], report, asked, later]
    assert (warning["kind"], warning["about"]) == ("warning", about(asked))


def test_recv_takes_a_limit_and_an_after(bus: Bus) -> None:
    members(bus, "planner", "coder")
    asks = [bus.send("coder", "planner", f"Question {n}?")["msg_id"] for n in range(3)]
    bus.tick(10 * MINUTE)  # warnings to planner for each ask
    all_mail = inbox(bus, "planner", limit=1)
    assert len(all_mail) == 1
    assert all_mail[0]["kind"] == "warning"
    # The remaining two warnings plus the three questions are still unacked.
    after_first_ask = inbox(bus, "planner", after=asks[0])
    assert [m["msg_id"] for m in after_first_ask if m["kind"] == "question"] == asks[1:]
    # Questions stay unacked across recv calls, so limit/after continue to work on them.
    assert ids(inbox(bus, "planner", limit=2)) == asks[:2]
    assert ids(inbox(bus, "planner", after=asks[0], limit=1)) == [asks[1]]
    assert ids(inbox(bus, "planner", after=asks[-1])) == []
    refused(bus, 2, "invalid_argument", "recv", "--as", "planner", "--limit", 0)


def test_recv_auto_acknowledges_informs_and_notices_but_not_asks(bus: Bus) -> None:
    members(bus, "planner", "coder")
    report_id = bus.send("coder", "planner", "The build log.", kind="report")["msg_id"]
    ask_id = bus.send("coder", "planner", "Which target?")["msg_id"]
    assert ids(bus.inbox("planner")) == [report_id, ask_id]
    # Report was automatically acknowledged on recv; ask remains until answered or acked.
    assert count(bus, "receipts", report_id) == 1
    assert count(bus, "receipts", ask_id) == 0
    assert ids(bus.inbox("planner")) == [ask_id]
    # Replying to a message automatically acknowledges it too.
    bus.send("planner", "coder", "Build target A.", kind="report", reply_to=ask_id)
    assert count(bus, "receipts", ask_id) == 1
    assert bus.inbox("planner") == []


# ---- what a member is shown


def test_a_receiver_is_shown_only_what_it_needs_in_order_to_act(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    sent = bus.send("planner", "coder,reviewer", "Where does the build fail?")
    ask = sent["msg_id"]
    # The deadlines are the sender's alone: it is the one who waits (D26).
    assert (sent["due_at"], sent["hard_due_at"]) == (at(bus, 10 * MINUTE), at(bus, 15 * MINUTE))
    [shown] = bus.inbox("coder")
    assert set(shown) == {"msg_id", "created_at", "sender", "kind", "body", "recipients", "answer"}
    assert shown["recipients"] == ["coder", "reviewer"]

    bus.send("reviewer", "planner", "I can take it.", kind="report", reply_to=ask)
    [reply] = bus.inbox("planner")
    assert set(reply) == {"msg_id", "created_at", "sender", "kind", "body", "recipients", "reply_to"}

    bus.tick(10 * MINUTE)  # coder has not answered: a warning now waits in front of the ask.
    warning, again = bus.inbox("coder")
    assert set(warning) == {"msg_id", "created_at", "sender", "kind", "body", "recipients", "about"}
    assert (warning["sender"], warning["kind"], warning["about"]) == ("System", "warning", about(ask))
    assert again == shown


# ---- acknowledging


def test_ack_is_idempotent(bus: Bus) -> None:
    members(bus, "planner", "coder")
    msg_id = bus.send("planner", "coder", "The build log.", kind="report")["msg_id"]
    first = bus.call("ack", "--as", "coder", "--msg-id", msg_id, "--note", "seen")
    assert first == {
        "ok": True,
        "msg_id": msg_id,
        "role": "coder",
        "already_acked": False,
        "acked_at": at(bus, 0),
        "note": "seen",
    }
    bus.tick(MINUTE)
    again = bus.call("ack", "--as", "coder", "--msg-id", msg_id, "--note", "once more")
    assert again == {
        "ok": True,
        "msg_id": msg_id,
        "role": "coder",
        "already_acked": True,
        "acked_at": at(bus, -MINUTE),
        "note": "seen",
    }
    # The second call said what the first did, and changed nothing.
    assert events(bus, "message.acknowledged", about(msg_id)) == [(about(msg_id), member_id(bus, "coder"))]
    assert bus.inbox("coder") == []


def test_ack_is_refused_for_a_member_that_is_not_a_recipient(bus: Bus) -> None:
    members(bus, "planner", "coder", "reviewer")
    msg_id = bus.send("planner", "coder", "The build log.", kind="report")["msg_id"]
    for outsider in ("planner", "reviewer"):
        error = refused(bus, 1, "not_a_recipient", "ack", "--as", outsider, "--msg-id", msg_id)
        assert error["details"] == {"msg_id": msg_id}
    assert count(bus, "receipts", msg_id) == 0


def test_ack_is_refused_for_a_message_that_does_not_exist(bus: Bus) -> None:
    members(bus, "planner", "coder")
    error = refused(bus, 2, "unknown_message", "ack", "--as", "coder", "--msg-id", 10_000)
    assert error["details"] == {"msg_id": 10_000}


def test_an_open_proposal_is_answered_with_a_vote_and_never_with_an_ack(bus: Bus) -> None:
    members(bus, "planner", "coder")
    proposal = bus.call("end", "--as", "coder", "--note", "done for today")["request"]
    error = refused(bus, 1, "vote_required", "ack", "--as", "planner", "--msg-id", proposal)
    assert error["details"] == {"msg_id": proposal}
    assert count(bus, "receipts", proposal) == 0  # no receipt was written: the vote is still to be cast
    bus.call("vote", "--as", "planner", "--msg-id", proposal, "--accept")
    # The vote is the receipt (D25): to acknowledge again says so, and changes nothing.
    again = bus.call("ack", "--as", "planner", "--msg-id", proposal)
    assert again == {
        "ok": True,
        "msg_id": proposal,
        "role": "planner",
        "already_acked": True,
        "acked_at": at(bus, 0),
        "note": None,
    }


# ---- a send that does not hold


def test_a_send_with_nothing_to_say_or_no_kind_in_use_is_a_bad_argument(bus: Bus) -> None:
    members(bus, "planner", "coder")
    before = count(bus, "messages")
    refused(bus, 2, "empty_body", *send_args(body=" \t "))
    refused(bus, 2, "empty_body", *send_args(body=""))
    refused(bus, 2, "invalid_kind", *send_args(kind="rumour"))
    refused(bus, 2, "not_member_kind", *send_args(kind="warning"))
    refused(bus, 2, "not_member_kind", *send_args(kind="probe"))
    assert count(bus, "messages") == before


def test_a_send_to_nobody_is_a_bad_argument(bus: Bus) -> None:
    members(bus, "planner", "coder")
    before = count(bus, "messages")
    refused(bus, 2, "empty_recipients", *send_args(to=""))
    refused(bus, 2, "empty_recipients", *send_args(to=" , "))
    refused(bus, 2, "invalid_recipients", *send_args(to="all,coder"))
    # The sender is not its own recipient.
    refused(bus, 2, "invalid_recipients", *send_args(to="planner"))
    assert count(bus, "messages") == before


def test_a_send_to_a_role_nobody_has_is_a_bad_argument_that_names_it(bus: Bus) -> None:
    members(bus, "planner", "coder")
    error = refused(bus, 2, "unknown_role", *send_args(to="ghost,phantom"))
    assert error["details"] == {"unknown": ["ghost", "phantom"]}


def test_a_send_to_a_member_that_is_gone_is_a_bad_argument(bus: Bus) -> None:
    members(bus, "planner", "coder", "quitter")
    bus.call("leave", "--as", "quitter", "--handoff", "Gone for the day.")
    error = refused(bus, 2, "invalid_recipients", *send_args(to="quitter"))
    assert error["details"] == {"invalid": ["quitter"]}


def test_a_reply_to_a_message_that_does_not_exist_is_a_bad_argument(bus: Bus) -> None:
    members(bus, "planner", "coder")
    error = refused(bus, 2, "unknown_reply_to", *send_args(reply_to=10_000))
    assert error["details"] == {"reply_to": 10_000}


# ---- what is left behind


def test_sending_and_acknowledging_leave_their_events(bus: Bus) -> None:
    members(bus, "planner", "coder")
    msg_id = bus.send("planner", "coder", "The build log.", kind="report")["msg_id"]
    bus.inbox("coder")
    bus.call("ack", "--as", "coder", "--msg-id", msg_id)
    assert events(bus, "message.sent", about(msg_id)) == [(about(msg_id), member_id(bus, "planner"))]
    assert events(bus, "message.acknowledged", about(msg_id)) == [(about(msg_id), member_id(bus, "coder"))]
