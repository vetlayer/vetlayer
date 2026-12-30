"""Through the real stdio proxy, then `vetlayer reindex` and `vetlayer report`: a message without
`"jsonrpc": "2.0"` at its top is refused, and every such line is in the recording and the report
under its own cause, `jsonrpc_version`.

The recorder writes such a message as an `other` event, never as a request: a call that the
guard let through with it would be in the report as one that was not passed on. Each test
asserts what the upstream got, and that the recording and the report agree with it.
"""

import json
from pathlib import Path

import pytest
from guard_proxy_support import Session, call, config, line, ping, stub_line
from test_proxy_guard_message_kinds import calls_upstream, refused_in_recording, report_of

from vetlayer import record
from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
CAUSE = "jsonrpc_version"
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
ABSENT = "absent"
VERSIONS = {"1.0": "1.0", "the number 2": 2, "absent": ABSENT}


def with_version(message: dict, value: object) -> dict:
    changed = dict(message)
    if value == ABSENT:
        del changed["jsonrpc"]
    else:
        changed["jsonrpc"] = value
    return changed


def assert_report(
    directory: Path, passed_on: int, held: int, confirmed: int, refused: int, lines: int
) -> None:
    data = report_of(directory)
    assert data["totals"]["tool_calls"] == passed_on
    guard = data["guard"]
    assert (guard["held"], guard["confirmed"]) == (held, confirmed)
    assert guard["never_confirmed"]["held"] == held
    assert guard["never_confirmed"]["never_confirmed"] == held - confirmed
    assert guard["refused_outside_calls"] == [{"cause": "jsonrpc_version", "count": lines}]
    assert guard["refused_by_cause"] == ([{"cause": "used", "calls": refused}] if refused else [])


# Both lines carry another version


@pytest.mark.parametrize("version", VERSIONS)
def test_a_call_and_its_confirmation_both_with_another_version(tmp_path, capfd, version):
    value = VERSIONS[version]
    with Session(tmp_path, config()) as session:
        session.refused(line(with_version(call("delete_ticket", ARGS, 1), value)), 1, CAUSE)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": "never-issued"}, 2)
        session.refused(line(with_version(confirming, value)), 2, CAUSE)
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(refused=2)
    assert capfd.readouterr().err == ""
    assert refused_in_recording(session) == [("other", CAUSE), ("other", CAUSE)]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, refused=0, lines=2)


# One of the two lines carries it


@pytest.mark.parametrize("version", VERSIONS)
def test_a_plain_call_confirmed_with_another_version(tmp_path, capfd, version):
    """The confirmation is refused and has spent its token: the plain one after it is `used`."""
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": token}, 2)
        session.refused(line(with_version(confirming, VERSIONS[version])), 2, CAUSE)
        again = call("delete_ticket", {**ARGS, "confirm_token": token}, 3)
        session.refused(line(again), 3, "used")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(held=1, refused=2)
    assert refused_in_recording(session) == [("other", CAUSE), ("request", "used")]
    assert_report(session.directory, passed_on=0, held=1, confirmed=0, refused=1, lines=1)


@pytest.mark.parametrize("version", VERSIONS)
def test_a_call_with_another_version_then_the_plain_call_and_its_confirmation(
    tmp_path, capfd, version
):
    with Session(tmp_path, config()) as session:
        first = with_version(call("delete_ticket", ARGS, 1), VERSIONS[version])
        session.refused(line(first), 1, CAUSE)
        token = session.held(line(call("delete_ticket", ARGS, 2)), 2)
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": token}, 3)),
            line(call("delete_ticket", ARGS, 3)),
            stub_line(3, "tools/call"),
        )
        outcome = session.finish()
    assert calls_upstream(session) == [call("delete_ticket", ARGS, 3)]
    assert outcome.guard == GuardCounts(held=1, confirmed=1, refused=1)
    assert refused_in_recording(session) == [("other", CAUSE)]
    assert_report(session.directory, passed_on=1, held=1, confirmed=1, refused=0, lines=1)


# Every kind of line refused for its version has its cause in the recording and the report

REQUEST = line({**ping(7), "jsonrpc": "1.0"})
CALL = line(with_version(call("get_tickets", {"status": "open"}, 8), ABSENT))
NOTIFICATION = line({"method": "notifications/initialized"})
ANSWER = line({"jsonrpc": 2, "id": "srv-1", "result": {}})
BATCH = line([{**ping(9), "jsonrpc": "2"}, ping(10)])


def five_kinds(tmp_path: Path) -> Session:
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.refused(REQUEST, 7, CAUSE)
        session.refused(CALL, 8, CAUSE)
        session.dropped(NOTIFICATION)
        session.dropped(ANSWER)
        session.dropped(BATCH)
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=2, dropped=3)
    return session


def test_each_kind_of_line_with_another_version_is_recorded_with_its_cause(tmp_path, capfd):
    session = five_kinds(tmp_path)
    assert capfd.readouterr().err == DROPPED
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert refused_in_recording(session) == [("other", CAUSE)] * 5


def test_the_report_counts_each_of_them_under_its_cause(tmp_path, capfd):
    session = five_kinds(tmp_path)
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, refused=0, lines=5)


def test_a_batch_with_a_plain_message_first_carries_the_cause_on_that_messages_event(
    tmp_path, capfd
):
    with Session(tmp_path, config()) as session:
        session.dropped(line([ping(10), {**ping(9), "jsonrpc": "1.0"}]))
        session.works(2)
        session.finish()
    assert refused_in_recording(session) == [("request", CAUSE)]
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, refused=0, lines=1)


def test_the_recorders_description_says_which_event_a_line_refused_for_its_version_gets():
    text = " ".join(record.__doc__.split())
    assert (
        "which is the event of every single line the guard refused for its form "
        "(`not_a_message`), for its `jsonrpc` (`jsonrpc_version`) or for the id of a "
        "`tools/call` that has an `id` (`call_id`), none of them plain, of every call of a "
        "guarded tool it refused for an id that is a str or an int pairing does not accept "
        "(`call_id_range`), which is not plain either, "
        "and of every single line it refused for a key at its top"
    ) in text
    assert (
        "a batch refused for its form, for its `jsonrpc`, for a key that changes objects or for "
        "an extra key can have a `request`, a `notification`, a `response` or an `other` event "
        "first"
    ) in text
