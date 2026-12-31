"""Through the real stdio proxy, then `vetlayer reindex` and `vetlayer report`: a `tools/call`
without an id that is a str or an int is refused, and every such line is in the recording and the
report under its own cause, `call_id`.

Such a call has no id that is written back, so the proxy drops it and says so on stderr. The
recorder writes it as a `notification` event when it has no id and as an `other` event when it has
one, never as a request, so the report counts it among the lines refused outside calls. Each test
asserts what the upstream got, and that the recording and the report agree with it.
"""

import json
from pathlib import Path

from guard_proxy_support import Session, call, config, line, stub_line
from test_proxy_guard_message_kinds import calls_upstream, refused_in_recording, report_of

from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
CAUSE = "call_id"
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"


def without_id(message: dict) -> dict:
    return {key: value for key, value in message.items() if key != "id"}


def assert_report(
    directory: Path, passed_on: int, held: int, confirmed: int, refused: int, lines: int
) -> None:
    data = report_of(directory)
    assert data["totals"]["tool_calls"] == passed_on
    guard = data["guard"]
    assert (guard["held"], guard["confirmed"]) == (held, confirmed)
    assert guard["refused_outside_calls"] == [{"cause": CAUSE, "count": lines}]
    assert guard["refused_by_cause"] == ([{"cause": "used", "calls": refused}] if refused else [])


def unguarded_calls(tmp_path: Path) -> Session:
    """An unguarded call as a notification, and one with the id null, between two pings."""
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.dropped(line(without_id(call("get_tickets", {"status": "open"}, 0))))
        session.dropped(line(call("get_tickets", {"status": "open"}, None)))
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=2)
    return session


def test_an_unguarded_call_as_a_notification_or_with_the_id_null_reaches_no_server(tmp_path, capfd):
    session = unguarded_calls(tmp_path)
    assert capfd.readouterr().err == DROPPED
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert calls_upstream(session) == []
    assert refused_in_recording(session) == [("notification", CAUSE), ("other", CAUSE)]


def test_the_report_counts_them_among_the_lines_refused_outside_calls(tmp_path, capfd):
    session = unguarded_calls(tmp_path)
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, refused=0, lines=2)


def test_a_guarded_call_without_such_an_id_is_not_held(tmp_path, capfd):
    with Session(tmp_path, config()) as session:
        session.dropped(line(without_id(call("delete_ticket", ARGS, 0))))
        session.dropped(line(call("delete_ticket", ARGS, 1.5)))
        session.dropped(line(call("delete_ticket", ARGS, True)))
        session.works(1)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(dropped=3)
    assert refused_in_recording(session) == [("notification", CAUSE)] + [("other", CAUSE)] * 2
    assert_report(session.directory, passed_on=0, held=0, confirmed=0, refused=0, lines=3)


def test_a_confirmation_with_the_id_null_spends_its_token_and_nothing_runs(tmp_path, capfd):
    """The confirmation is dropped and has spent its token: the one with an id after it is
    `used`."""
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.dropped(line(call("delete_ticket", {**ARGS, "confirm_token": token}, None)))
        session.refused(line(call("delete_ticket", {**ARGS, "confirm_token": token}, 3)), 3, "used")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(held=1, refused=1, dropped=1)
    assert refused_in_recording(session) == [("other", CAUSE), ("request", "used")]
    assert_report(session.directory, passed_on=0, held=1, confirmed=0, refused=1, lines=1)


def test_an_unguarded_call_with_an_id_pairing_does_not_accept_goes_on(tmp_path, capfd):
    """Any int and any str pass: the call is passed on as the client's bytes."""
    with Session(tmp_path, config()) as session:
        for request_id in (-1, 2**31, ""):
            sent = line(call("get_tickets", {}, request_id))
            session.passes(sent, stub_line(request_id, "tools/call"))
        outcome = session.finish()
    assert [call["id"] for call in calls_upstream(session)] == [-1, 2**31, ""]
    assert outcome.guard == GuardCounts()
    assert refused_in_recording(session) == []
