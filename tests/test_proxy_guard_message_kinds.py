"""Through the real stdio proxy, then `vetlayer reindex` and `vetlayer report`: a message has only
the keys of its kind, and every line refused for a key at its top is in the recording and the
report under its own cause.

A request or a notification has `jsonrpc`, `id`, `method` and `params`; an answer has `jsonrpc`,
`id`, `result` and `error`. A `tools/call` that also carries `result` or `error` is refused: one
SDK reads `tools/call` with `error` as an answer, so the guard cannot tell what a server makes of
it. Each test asserts what the upstream got, and that the recording and the report agree with it.
"""

import json
from pathlib import Path

import pytest
from guard_proxy_support import Session, call, config, line, ping, recorded, stub_line
from test_cli import invoke

from vetlayer import record
from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
PARTS = {"result": {"result": {}}, "error": {"error": {"code": 1, "message": "no"}}}


def calls_upstream(session: Session) -> list[dict]:
    """The `tools/call` requests the upstream got, as it read them."""
    found = []
    for text in session.upstream.splitlines():
        message = json.loads(text)
        if isinstance(message, dict) and message.get("method") == "tools/call":
            found.append(message)
    return found


def report_of(directory: Path) -> dict:
    result = invoke("reindex", "--dir", str(directory))
    assert result.exit_code == 0, result.stderr
    result = invoke("report", "--dir", str(directory), "--json")
    assert result.exit_code == 0 and result.stderr == ""
    return json.loads(result.stdout)


def refused_in_recording(session: Session) -> list[tuple[str, str]]:
    return [
        (event["kind"], event["cause"])
        for event in recorded(session)
        if event.get("guard") == "refused"
    ]


def assert_report(directory: Path, passed_on: int, held: int, confirmed: int, extra: int) -> None:
    data = report_of(directory)
    assert data["totals"]["tool_calls"] == passed_on
    guard = data["guard"]
    assert (guard["held"], guard["confirmed"]) == (held, confirmed)
    assert guard["never_confirmed"]["held"] == held
    assert guard["never_confirmed"]["never_confirmed"] == held - confirmed
    assert guard["refused_outside_calls"] == [{"cause": "extra_key", "count": extra}]
    assert guard["refused_by_cause"] == []


# Both lines carry a part of an answer


@pytest.mark.parametrize("part", PARTS)
def test_a_call_and_its_confirmation_both_with_a_part_of_an_answer(tmp_path, capfd, part):
    extra = PARTS[part]
    with Session(tmp_path, config()) as session:
        session.refused(line({**call("delete_ticket", ARGS, 1), **extra}), 1, "extra_key")
        confirming = call("delete_ticket", {**ARGS, "confirm_token": "never-issued"}, 2)
        session.refused(line({**confirming, **extra}), 2, "extra_key")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(refused=2)
    assert capfd.readouterr().err == ""
    assert refused_in_recording(session) == [("other", "extra_key"), ("other", "extra_key")]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, extra=2)


# One of the two lines carries it


@pytest.mark.parametrize("part", PARTS)
def test_a_plain_call_confirmed_with_a_part_of_an_answer(tmp_path, capfd, part):
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": token}, 2)
        session.refused(line({**confirming, **PARTS[part]}), 2, "extra_key")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(held=1, refused=1)
    assert refused_in_recording(session) == [("other", "extra_key")]
    assert_report(session.directory, passed_on=0, held=1, confirmed=0, extra=1)


@pytest.mark.parametrize("part", PARTS)
def test_a_call_with_a_part_of_an_answer_then_the_plain_call_and_its_confirmation(
    tmp_path, capfd, part
):
    with Session(tmp_path, config()) as session:
        session.refused(line({**call("delete_ticket", ARGS, 1), **PARTS[part]}), 1, "extra_key")
        token = session.held(line(call("delete_ticket", ARGS, 2)), 2)
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": token}, 3)),
            line(call("delete_ticket", ARGS, 3)),
            stub_line(3, "tools/call"),
        )
        outcome = session.finish()
    assert calls_upstream(session) == [call("delete_ticket", ARGS, 3)]
    assert outcome.guard == GuardCounts(held=1, confirmed=1, refused=1)
    assert refused_in_recording(session) == [("other", "extra_key")]
    assert_report(session.directory, passed_on=1, held=1, confirmed=1, extra=1)


def test_the_session_of_the_review_reaches_the_server_with_no_call(tmp_path, capfd):
    """Hold `delete_ticket`, confirm it with `"result": {}` added at the top, then call
    `get_tickets` with `"result": {}`."""
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": token}, 2)
        session.refused(line({**confirming, "result": {}}), 2, "extra_key")
        session.refused(line({**call("get_tickets", {}, 3), "result": {}}), 3, "extra_key")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(held=1, refused=2)
    assert refused_in_recording(session) == [("other", "extra_key"), ("other", "extra_key")]
    assert_report(session.directory, passed_on=0, held=1, confirmed=0, extra=2)


# Every kind of line refused for an extra key has its cause in the recording and the report

REQUEST = line({**ping(7), "x": 1})
CALL = line({**call("get_tickets", {"status": "open"}, 8), "x": 1})
NOTIFICATION = line({"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1})
ANSWER = line({"jsonrpc": "2.0", "id": "srv-1", "result": {}, "x": 1})
BATCH = line([{**ping(9), "x": 1}, ping(10)])


def five_kinds(tmp_path: Path) -> Session:
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.refused(REQUEST, 7, "extra_key")
        session.refused(CALL, 8, "extra_key")
        session.dropped(NOTIFICATION)
        session.dropped(ANSWER)
        session.dropped(BATCH)
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=2, dropped=3)
    return session


def test_each_kind_of_line_with_an_extra_key_is_recorded_with_its_cause(tmp_path, capfd):
    session = five_kinds(tmp_path)
    assert capfd.readouterr().err == DROPPED
    assert b'"x"' not in session.upstream
    assert refused_in_recording(session) == [("other", "extra_key")] * 5


def test_the_report_counts_each_of_them_under_its_cause(tmp_path, capfd):
    session = five_kinds(tmp_path)
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, extra=5)


def test_a_batch_with_a_plain_message_first_carries_the_cause_on_that_messages_event(
    tmp_path, capfd
):
    answer = {"jsonrpc": "2.0", "id": "srv-2", "result": {}}
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}
    with Session(tmp_path, config()) as session:
        session.dropped(line([ping(10), {**ping(9), "x": 1}]))
        session.dropped(line([answer, notification]))
        session.works(2)
        session.finish()
    assert refused_in_recording(session) == [("request", "extra_key"), ("response", "extra_key")]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, extra=2)


# An answer refused for `params` is a plain `response` event to the recorder, and carries the cause

ANSWERS_WITH_PARAMS = {
    "a result answer": {"jsonrpc": "2.0", "id": "srv-1", "result": {}, "params": {}},
    "an error answer": {
        "jsonrpc": "2.0",
        "id": "srv-2",
        "error": {"code": 1, "message": "no"},
        "params": {},
    },
    "a null id": {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": 1, "message": "no"},
        "params": {},
    },
}


@pytest.mark.parametrize("name", ANSWERS_WITH_PARAMS)
def test_an_answer_with_params_is_a_response_event_with_its_cause(tmp_path, capfd, name):
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.dropped(line(ANSWERS_WITH_PARAMS[name]))
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == DROPPED
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert refused_in_recording(session) == [("response", "extra_key")]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, extra=1)


def test_an_answer_with_params_first_in_a_batch_is_a_response_event_with_its_cause(tmp_path, capfd):
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.dropped(line([ANSWERS_WITH_PARAMS["a result answer"], notification]))
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == DROPPED
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert refused_in_recording(session) == [("response", "extra_key")]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, extra=1)


def test_the_recorders_description_says_which_event_an_answer_refused_for_params_gets():
    text = " ".join(record.__doc__.split())
    assert "since no such line is plain" not in text
    assert (
        "and of every single line it refused for a key at its top that does not belong to its "
        "kind of message (`extra_key`), but for one: an answer whose extra key is `params` is "
        "plain when the rest of it is, since the recorder reads the six keys and not the kinds, "
        "and its event is then a `response` event that carries the cause."
    ) in text
