"""Through the real stdio proxy, then `vetlayer reindex` and `vetlayer report`: a guarded
`tools/call` whose id is a str or an int that pairing does not accept is refused, cause
`call_id_range`, and answered with its id written back, so the client does not wait. Nothing
reaches the server, and no token is made.

The recorder writes such a call as an `other` event that carries the guard's word and cause, for
its id is none it pairs, so the report counts it among the lines refused outside calls. The
proxy's answer is an unpaired response with the id written as `"#k"`, and the `other` line stops
the pairing of the client's requests after it. An id that cannot be written back within the bound
is dropped with the same cause.
"""

import json
from pathlib import Path

from guard_proxy_support import Session, call, config, line, refusal_line
from test_proxy_guard_message_kinds import calls_upstream, refused_in_recording, report_of

from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
CAUSE = "call_id_range"
OUT_OF_RANGE = (-1, 2**31, 2**63, "", " a", "x" * 129, "caf\u00e9")
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"


def recorded_events(session: Session) -> list[dict]:
    (path,) = (session.directory / "sessions").glob("*.jsonl")
    return [json.loads(text) for text in path.read_text().splitlines()]


def answered_calls(tmp_path: Path) -> Session:
    """A guarded call with each id out of range, between two pings."""
    with Session(tmp_path, config()) as session:
        session.works(1)
        for request_id in OUT_OF_RANGE:
            session.refused(line(call("delete_ticket", ARGS, request_id)), request_id, CAUSE)
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=len(OUT_OF_RANGE))
    return session


def test_the_client_gets_each_answer_with_its_id_and_the_server_gets_nothing(tmp_path, capfd):
    session = answered_calls(tmp_path)
    assert capfd.readouterr().err == ""
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert calls_upstream(session) == []
    for request_id, shown in zip(OUT_OF_RANGE, session.shown[1:-1], strict=True):
        answer = json.loads(shown)
        assert (type(answer["id"]), answer["id"]) == (type(request_id), request_id)
        assert shown == refusal_line(request_id, CAUSE, "tools/call")


def test_the_recording_has_each_call_with_its_cause_and_the_answer_without_its_id(tmp_path, capfd):
    """The recorder writes an id it does not accept as `"#k"`, and an `other` line of the client
    stops the pairing of the client's requests: each answer of the proxy is an unpaired
    response, and so is the answer to the ping after them."""
    session = answered_calls(tmp_path)
    assert refused_in_recording(session) == [("other", CAUSE)] * len(OUT_OF_RANGE)
    responses = [e for e in recorded_events(session) if e["kind"] == "response"]
    found = [(e["from"], e["id"], e.get("unpaired")) for e in responses]
    proxy = [("proxy", f"#{number}", "gap") for number in range(len(OUT_OF_RANGE))]
    assert found == [("server", 1, None), *proxy, ("server", 2, "gap")]


def test_the_report_counts_them_among_the_lines_refused_outside_calls(tmp_path, capfd):
    session = answered_calls(tmp_path)
    data = report_of(session.directory)
    assert data["totals"]["tool_calls"] == 0
    guard = data["guard"]
    assert (guard["held"], guard["confirmed"], guard["refused"]) == (0, 0, 0)
    assert guard["refused_outside_calls"] == [{"cause": CAUSE, "count": len(OUT_OF_RANGE)}]
    assert guard["refused_by_cause"] == []


def test_a_confirmation_with_an_id_out_of_range_spends_its_token_and_nothing_runs(tmp_path, capfd):
    """The confirmation is answered and has spent its token: the one with a good id after it is
    `used`."""
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = {**ARGS, "confirm_token": token}
        session.refused(line(call("delete_ticket", confirming, 2**31)), 2**31, CAUSE)
        session.refused(line(call("delete_ticket", confirming, 3)), 3, "used")
        session.works(100)
        outcome = session.finish()
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(held=1, refused=2)
    assert refused_in_recording(session) == [("other", CAUSE), ("request", "used")]


def test_an_id_too_long_to_write_back_is_dropped_with_the_same_cause(tmp_path, capfd):
    with Session(tmp_path, config()) as session:
        session.dropped(line(call("delete_ticket", ARGS, "x" * 2000)))
        session.dropped(line(call("delete_ticket", ARGS, 10**1100)))
        session.works(1)
        outcome = session.finish()
    assert capfd.readouterr().err == DROPPED
    assert calls_upstream(session) == []
    assert outcome.guard == GuardCounts(dropped=2)
    assert refused_in_recording(session) == [("other", CAUSE)] * 2
