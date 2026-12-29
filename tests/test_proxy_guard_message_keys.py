"""Through the real stdio proxy: a message with a key at its top beside `jsonrpc`, `id`,
`method`, `params`, `result` and `error` reaches the server never while the guard is on.

Each test runs a whole session against an upstream that writes down every byte it receives, and
ends by comparing that log and the client's stream, byte for byte, with what it expected.
"""

import pytest
from guard_proxy_support import Session, call, config, line, ping, recorded, stub_line

from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
REF = {
    "jsonrpc": "2.0",
    "id": 9,
    "method": "tools/call",
    "params": {"$ref": "1", "name": "get_tickets", "arguments": {}},
    "x": {"$id": "1", "name": "delete_ticket", "arguments": ARGS},
}


def causes(session: Session) -> list[tuple[str, str]]:
    return [
        (event["kind"], event["cause"])
        for event in recorded(session)
        if event.get("guard") == "refused"
    ]


ANSWERED = {
    "a ping": (line({**ping(7), "x": 1}), 7),
    "an unguarded call": (line({**call("get_tickets", {}, 7), "x": 1}), 7),
    "a guarded call without a token": (line({**call("delete_ticket", ARGS, 7), "x": 1}), 7),
    "the reference line, its target at the top": (line(REF), 9),
    "a ping with an empty key": (line({**ping(7), "": 1}), 7),
}


@pytest.mark.parametrize("what", ANSWERED)
def test_a_request_with_an_extra_key_is_answered_and_reaches_the_server_never(
    tmp_path, capfd, what
):
    data, request_id = ANSWERED[what]
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.refused(data, request_id, "extra_key")
        session.works(101)
        outcome = session.finish()
    assert data not in session.upstream
    assert b'"x"' not in session.upstream
    assert outcome.guard == GuardCounts(refused=1)
    assert capfd.readouterr().err == ""
    assert causes(session) == [("other", "extra_key")]


DROPPED_LINES = {
    "a notification": line({"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}),
    "an answer": line({"jsonrpc": "2.0", "id": 3, "result": {}, "x": 1}),
    "an error": line({"jsonrpc": "2.0", "id": 3, "error": {"code": 1, "message": "no"}, "x": 1}),
    "a batch": line([ping(5), {**ping(6), "x": 1}]),
    "a batch of a notification": line(
        [{"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}]
    ),
    "the reference line, its target at the top, without an id": line(
        {key: value for key, value in REF.items() if key not in ("jsonrpc", "id")}
    ),
}


@pytest.mark.parametrize("what", DROPPED_LINES)
def test_a_message_with_an_extra_key_that_cannot_be_answered_is_dropped(tmp_path, capfd, what):
    data = DROPPED_LINES[what]
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.dropped(data)
        session.works(101)
        outcome = session.finish()
    assert data not in session.upstream
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == DROPPED
    assert [cause for _, cause in causes(session)] == ["extra_key"]


def test_a_confirmation_with_an_extra_key_is_refused_and_spends_its_token(tmp_path, capfd):
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": token}, 2)
        session.refused(line({**confirming, "x": {"ticket_id": 8}}), 2, "extra_key")
        session.refused(line({**confirming, "id": 3}), 3, "used")
        session.works(100)
        outcome = session.finish()
    assert b"confirm_token" not in session.upstream
    assert outcome.guard == GuardCounts(held=1, refused=2)
    assert capfd.readouterr().err == ""


def test_a_confirmation_that_differs_only_in_jsonrpc_and_id_is_confirmed(tmp_path, capfd):
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        confirming = call("delete_ticket", {**ARGS, "confirm_token": token}, "other")
        confirming["jsonrpc"] = "1.0"
        session.passes_rewritten(
            line(confirming),
            line({**call("delete_ticket", ARGS, "other"), "jsonrpc": "1.0"}),
            stub_line("other", "tools/call"),
        )
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1)
    assert capfd.readouterr().err == ""
