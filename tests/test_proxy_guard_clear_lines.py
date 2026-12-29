"""Through the real stdio proxy: a line that is not clearly a message, or that has a key which
changes objects, reaches the server never while the guard is on, and as it came while it is off.

Each guarded test runs a whole session against an upstream that writes down every byte it
receives, and ends by comparing that log and the client's stream, byte for byte, with what it
expected. The session goes on after the line: a guarded call is held and its confirmation is
forwarded rewritten.
"""

import json

import pytest
from guard_proxy_support import (
    Session,
    call,
    config,
    line,
    ping,
    recorded,
    stub_line,
)
from proxy_support import argv_for, drive_full
from test_guard_clear_lines import CONSTRUCTOR, METHOD_LIST, NO_FORM, PROTO, STRING, carrying
from test_proxy_guard_jsonrpc_version import ANSWER, BATCH, CALL, NOTIFICATION, REQUEST
from test_proxy_guard_message_keys import ANSWERED as EXTRA_ANSWERED
from test_proxy_guard_message_keys import DROPPED_LINES as EXTRA_DROPPED

from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts, Outcome, Timings, relay_stdio

ARGS = {"ticket_id": 7}
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=5.0)

FIVE = {
    "__proto__ holding a call": (PROTO, "unsafe_key"),
    "constructor holding a prototype holding a call": (CONSTRUCTOR, "unsafe_key"),
    "a JSON string holding a call": (STRING, "not_a_message"),
    "a method that is a list holding tools/call": (METHOD_LIST, "not_a_message"),
    "an id and nothing else of a message": (NO_FORM, "not_a_message"),
}


def said(event: dict) -> tuple:
    words = [event["kind"], event.get("from"), event.get("guard"), event.get("cause")]
    return tuple(word for word in words if word is not None)


def confirm_after(session: Session, request_id: int) -> None:
    """A guarded call is held, and its confirmation reaches the upstream rewritten."""
    token = session.held(line(call("delete_ticket", ARGS, request_id)), request_id)
    confirming = line(call("delete_ticket", {**ARGS, "confirm_token": token}, request_id + 1))
    session.passes_rewritten(
        confirming,
        line(call("delete_ticket", ARGS, request_id + 1)),
        stub_line(request_id + 1, "tools/call"),
    )


@pytest.mark.parametrize("what", FIVE)
def test_each_of_the_five_lines_reaches_the_server_never(tmp_path, capfd, what):
    data, cause = FIVE[what]
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.dropped(data)
        session.works(101)
        confirm_after(session, 1)
        outcome = session.finish()
    assert data not in session.upstream
    assert b"__proto__" not in session.upstream and b"prototype" not in session.upstream
    assert outcome.guard == GuardCounts(held=1, confirmed=1, dropped=1)
    assert capfd.readouterr().err == DROPPED
    refused = [said(event) for event in recorded(session) if event.get("guard") == "refused"]
    assert [words[-2:] for words in refused] == [("refused", cause)]


NOT_MESSAGES = {
    "a bare number": b"7\n",
    "a bare string": b'"tools/call"\n',
    "null": b"null\n",
    "an empty batch": b"[]\n",
    "a batch with a number and an empty list": (
        b'[{"jsonrpc":"2.0","id":10,"method":"ping"}, 7, []]\n'
    ),
    "an object that is no message": b'{"name":"delete_ticket","arguments":{}}\n',
}


@pytest.mark.parametrize("what", NOT_MESSAGES)
def test_a_line_that_is_not_a_message_reaches_the_server_never(tmp_path, capfd, what):
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.dropped(NOT_MESSAGES[what])
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == DROPPED
    causes = [event.get("cause") for event in recorded(session) if event.get("cause")]
    assert causes == ["not_a_message"]


def test_a_request_with_a_changing_key_is_answered_with_the_refusal(tmp_path, capfd):
    data = line({**ping(7), "params": {"x": {"constructor": {"prototype": {"admin": True}}}}})
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.refused(data, 7, "unsafe_key")
        session.refused(line(call("get_tickets", {"<<": {"status": "open"}}, 8)), 8, "unsafe_key")
        confirm_after(session, 1)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1, refused=2)
    assert capfd.readouterr().err == ""
    causes = [event.get("cause") for event in recorded(session) if event.get("cause")]
    assert causes == ["unsafe_key", "unsafe_key"]


def test_all_five_lines_in_one_session_are_one_sentence_and_five_drops(tmp_path, capfd):
    with Session(tmp_path, config()) as session:
        for data, _ in FIVE.values():
            session.dropped(data)
        session.works(100)
        confirm_after(session, 1)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1, dropped=5)
    assert capfd.readouterr().err == DROPPED
    causes = [event.get("cause") for event in recorded(session) if event.get("cause")]
    assert causes == [cause for _, cause in FIVE.values()]


@pytest.mark.parametrize("what", ["__proto__", "constructor", "string"])
def test_a_token_inside_line_one_two_or_three_is_not_spent_and_confirms_afterward(
    tmp_path, capfd, what
):
    data = {"__proto__": PROTO, "constructor": CONSTRUCTOR, "string": STRING}[what]
    cause = "not_a_message" if what == "string" else "unsafe_key"
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.dropped(carrying(data, token))
        session.works(100)
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": token}, 2)),
            line(call("delete_ticket", ARGS, 2)),
            stub_line(2, "tools/call"),
        )
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1, dropped=1)
    assert capfd.readouterr().err == DROPPED
    causes = [event.get("cause") for event in recorded(session) if event.get("cause")]
    assert causes == [cause]


RECORDED_ON = {
    "a single line refused for its form": (NO_FORM, "other", "not_a_message"),
    "a JSON string": (STRING, "other", "not_a_message"),
    "an answer with both a result and an error": (
        line({"jsonrpc": "2.0", "id": 1, "result": {}, "error": {}}),
        "other",
        "not_a_message",
    ),
    "an answer with a changing key": (
        line({"jsonrpc": "2.0", "id": 5, "result": {"__proto__": {}}}),
        "response",
        "unsafe_key",
    ),
    "a notification with a changing key": (
        line({"jsonrpc": "2.0", "method": "notifications/x", "params": {"<<": 1}}),
        "notification",
        "unsafe_key",
    ),
    "a batch refused for its form, a notification first": (
        line([{"jsonrpc": "2.0", "method": "notifications/x"}, {"jsonrpc": "2.0", "id": 1}]),
        "notification",
        "not_a_message",
    ),
    "a batch refused for its form, an answer first": (
        line([{"jsonrpc": "2.0", "id": 4, "result": {}}, 5]),
        "response",
        "not_a_message",
    ),
    "an answer with an extra key": (
        line({"jsonrpc": "2.0", "id": 5, "result": {}, "x": 1}),
        "other",
        "extra_key",
    ),
    "a notification with an extra key": (
        line({"jsonrpc": "2.0", "method": "notifications/x", "x": 1}),
        "other",
        "extra_key",
    ),
    "a batch with an extra key, an answer first": (
        line(
            [
                {"jsonrpc": "2.0", "id": 4, "result": {}},
                {"jsonrpc": "2.0", "id": 5, "x": 1, "result": {}},
            ]
        ),
        "response",
        "extra_key",
    ),
    "a batch refused for its form, an unclear element first": (
        line([{"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "method": "notifications/x"}]),
        "other",
        "not_a_message",
    ),
}


@pytest.mark.parametrize("what", RECORDED_ON)
def test_the_event_that_carries_the_cause_is_the_one_the_recorder_says(tmp_path, what):
    data, kind, cause = RECORDED_ON[what]
    with Session(tmp_path, config()) as session:
        session.dropped(data)
        session.works(100)
        session.finish()
    carrying = [event for event in recorded(session) if event.get("guard") == "refused"]
    assert [(event["kind"], event["cause"]) for event in carrying] == [(kind, cause)]


def test_without_a_guard_the_five_lines_and_those_the_later_checks_refuse_pass_byte_for_byte(
    tmp_path, capfd
):
    """The lines with an extra key, and those with another `jsonrpc` or none."""
    data = b"".join(data for data, _ in FIVE.values())
    data += b"".join(data for data, _ in EXTRA_ANSWERED.values())
    data += b"".join(EXTRA_DROPPED.values())
    data += b"".join((REQUEST, CALL, NOTIFICATION, ANSWER, BATCH))
    data += b'{"jsonrpc":"1.0","id":1,"method":"tools/call","params":{"name":"delete_ticket"}}\n'
    driven = drive_full(
        lambda *args, **kwargs: relay_stdio(*args, guard=None, **kwargs),
        argv_for("echo"),
        data,
        tmp_path / "recording",
        FAST,
    )
    assert driven.out == data
    assert driven.outcome == Outcome(0)
    assert capfd.readouterr().err == ""
    assert json.loads(json.loads(STRING))["method"] == "tools/call"
