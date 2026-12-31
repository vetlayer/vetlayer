"""Through the real stdio proxy: a line that the guard refuses for any cause, whose id is an int or
a str that pairing does not accept and whose `method` is a str, is answered with its id written
back, so the client does not wait and goes on. Nothing reaches the server, and no token is made.

The recorder writes such a line as an `other` event with the guard's word and cause, for its id is
none it pairs; the proxy's answer is an unpaired response with the id written as `"#k"`, and the
`other` line stops the pairing of the client's requests after it.
"""

import json
from pathlib import Path

from guard_proxy_support import Session, call, config, line, stub_line
from test_proxy_guard_call_id_range import recorded_events
from test_proxy_guard_message_kinds import calls_upstream, refused_in_recording

from vetlayer.proxy.stdio import GuardCounts

ARGS = {"ticket_id": 7}
# A line refused by a row other than 12a, and its cause: each is answered with the id 1 too.
REFUSED = [
    ({"jsonrpc": "2.0", "method": "ping", "x": 1}, "extra_key"),
    ({"jsonrpc": "1.0", "method": "tools/list"}, "jsonrpc_version"),
    (call("DELETE_TICKET", ARGS), "lookalike"),
    (call("delete_ticket", [7]), "unreadable"),
    ({**call("get_tickets", {}), "x": 1}, "extra_key"),
    (call("get_tickets", {"Confirm_Token": "x"}), "lookalike"),
]
IDS = (-1, 2**31, "", "caf\u00e9")


def answered_lines(tmp_path: Path) -> tuple[Session, list[tuple[object, str, dict]]]:
    """Each refused line with each id, between two pings."""
    sent = [
        (request_id, cause, {**message, "id": request_id})
        for message, cause in REFUSED
        for request_id in IDS
    ]
    with Session(tmp_path, config()) as session:
        session.works(1)
        for request_id, cause, message in sent:
            session.refused(line(message), request_id, cause)
        session.works(2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=len(sent))
    return session, sent


def test_the_client_gets_each_answer_with_its_id_and_the_server_gets_none(tmp_path, capfd):
    session, sent = answered_lines(tmp_path)
    assert capfd.readouterr().err == ""
    assert [json.loads(text)["id"] for text in session.upstream.splitlines()] == [1, 2]
    assert calls_upstream(session) == []
    for (request_id, _, _), shown in zip(sent, session.shown[1:-1], strict=True):
        answer = json.loads(shown)
        assert (type(answer["id"]), answer["id"]) == (type(request_id), request_id)


def test_the_recording_has_each_line_refused_with_its_cause_and_each_answer_unpaired(
    tmp_path, capfd
):
    session, sent = answered_lines(tmp_path)
    assert refused_in_recording(session) == [("other", cause) for _, cause, _ in sent]
    responses = [e for e in recorded_events(session) if e["kind"] == "response"]
    found = [(e["from"], e["id"], e.get("unpaired")) for e in responses]
    # `"#k"` counts the distinct such ids of the session, in order of first appearance.
    proxy = [("proxy", f"#{IDS.index(request_id)}", "gap") for request_id, _, _ in sent]
    assert found == [("server", 1, None), *proxy, ("server", 2, "gap")]


def test_a_call_at_the_cap_with_an_id_out_of_range_is_answered(tmp_path, capfd):
    with Session(tmp_path, config(max_calls=1)) as session:
        session.passes(line(call("get_tickets", {}, 1)), stub_line(1, "tools/call"))
        session.refused(line(call("get_tickets", {}, 2**31)), 2**31, "cap")
        session.works(3)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)
    assert refused_in_recording(session) == [("other", "cap")]
