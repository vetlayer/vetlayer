"""The sender `proxy`: a response the proxy wrote to the client in the server's place.

It pairs against the client's requests as a server's response does and is written with `from`
`proxy`. It never gives identity and never registers tools, and a message of the proxy that is
not a plain response is an `other` event that stops nobody's pairing.
"""

import json

import pytest
from recording import Session, tool

from vetlayer.record import AMBIGUOUS, BLANK, Allowlist

TOKEN = "zqTokenMark001Qx7_Kd-n4Vw_Zn4Vw_Zn4Vw_Zn4Vw_Z"
HELD_TEXT = (
    "Nothing was done. VetLayer is holding this call until it is confirmed.\n\nProposal:\n"
    "  Tool: delete_ticket\n\nConfirmation token: " + TOKEN + "\n"
)


def call(request_id: object, name: str = "delete_ticket") -> dict:
    params = {"name": name, "arguments": {"ticket_id": 7}}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


def answer(request_id: object, text: str = HELD_TEXT) -> dict:
    """What the guard answers a call it holds or refuses with."""
    result = {"content": [{"type": "text", "text": text}], "isError": True}
    result["resultType"] = "complete"
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


@pytest.fixture
def session(tmp_path):
    made = Session(tmp_path)
    made.list_tools()
    return made


def proxy(session: Session, message: object) -> None:
    session.recorder.message("proxy", message)


def pieces(text: str, size: int = 8) -> list[bytes]:
    return [text[start : start + size].encode() for start in range(len(text) - size + 1)]


# Refusals first


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "delete_ticket"}},
        {"jsonrpc": "2.0", "id": 5, "method": "ping"},
        {"jsonrpc": "2.0", "method": "notifications/progress"},
        AMBIGUOUS,
        [answer(1)],
        [],
        7,
        "text",
        None,
        {"jsonrpc": "2.0", "id": 1, "result": {}, "error": {}},
        {"jsonrpc": "2.0", "id": 1, "result": {}, "extra": 1},
        {"jsonrpc": "1.0", "id": 1, "result": {}},
    ],
    ids=[
        "a call",
        "a request",
        "a notification",
        "AMBIGUOUS",
        "a batch",
        "an empty batch",
        "a number",
        "a string",
        "null",
        "a result and an error",
        "an unknown key",
        "another version",
    ],
)
def test_a_message_of_the_proxy_that_is_not_a_plain_response_is_one_other_event(session, message):
    session.client(call(1))
    count = len(session.events())
    proxy(session, message)
    events = session.events()[count:]
    assert events == [{**events[0], "kind": "other", "from": "proxy"}]
    assert set(events[0]) == {"t", "session", "seq", "kind", "from"}
    session.server(answer(1, "done"))
    assert session.last()["method"] == "tools/call" and "unpaired" not in session.last()
    session.close()
    end = session.last()
    assert end["pairing_stopped"] == {"client": None, "server": None}
    assert end["requests"] == 2 and end["lost"] == {"client": 0, "server": 0}


def test_a_blank_line_of_the_proxy_writes_nothing(session):
    before = session.raw()
    proxy(session, BLANK)
    assert session.raw() == before


def test_an_answer_of_the_proxy_for_an_id_with_no_request_is_unpaired(session):
    proxy(session, answer(41))
    event = session.last()
    assert event["kind"] == "response" and event["from"] == "proxy"
    assert event["unpaired"] == "unknown" and event["id"] == 41
    assert "method" not in event and "tool" not in event and "content" not in event
    assert event["ok"] is True  # nothing says it answers a call, so `isError` is not read


def test_an_answer_of_the_proxy_is_unpaired_once_the_clients_pairing_stopped(session):
    session.client(call(1))
    session.client(AMBIGUOUS)
    proxy(session, answer(1))
    event = session.last()
    assert event["from"] == "proxy" and event["unpaired"] == "gap"
    assert "method" not in event and "tool" not in event


def test_an_answer_of_the_proxy_on_an_id_two_requests_share_is_unpaired(session):
    session.client(call(1))
    session.client(call(1))
    proxy(session, answer(1))
    assert session.last()["unpaired"] == "ambiguous" and session.last()["from"] == "proxy"


def test_an_answer_of_the_proxy_with_a_look_alike_key_is_unpaired(session):
    session.client(call(1))
    message = answer(1)
    message["result"]["IsError"] = False
    proxy(session, message)
    assert session.last()["unpaired"] == "ambiguous" and session.last()["from"] == "proxy"


def test_an_answer_of_the_proxy_never_gives_identity(tmp_path):
    session = Session(tmp_path)
    initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    session.client(initialize)
    result = {"serverInfo": {"name": "zq-proxy", "version": "9"}, "protocolVersion": "2025-06-18"}
    proxy(session, {"jsonrpc": "2.0", "id": 1, "result": result})
    event = session.last()
    assert event["from"] == "proxy" and event["method"] == "initialize"
    assert "server" not in event and "protocol" not in event
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    meta = {"io.modelcontextprotocol/serverInfo": {"name": "zq-proxy", "version": "9"}}
    proxy(session, {"jsonrpc": "2.0", "id": 2, "result": {"_meta": meta}})
    assert "server" not in session.last()
    session.client({"jsonrpc": "2.0", "id": 3, "method": "ping"})
    meta = {"io.modelcontextprotocol/serverInfo": {"name": "shop", "version": "1"}}
    session.server({"jsonrpc": "2.0", "id": 3, "result": {"_meta": meta}})
    assert session.last()["server"] == {"name": "shop", "version": "1"}
    assert b"zq-proxy" not in session.raw()


def test_an_answer_of_the_proxy_never_registers_tools_and_writes_no_tools_event(tmp_path):
    session = Session(tmp_path)
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    proxy(session, {"jsonrpc": "2.0", "id": 1, "result": {"tools": [tool("delete_ticket")]}})
    assert session.last()["kind"] == "response" and session.last()["from"] == "proxy"
    assert session.of_kind("tools") == []
    session.client(call(2))
    assert session.last()["tool"] == "<unlisted>"


# What is written


def test_the_answer_to_a_held_call_is_a_response_from_the_proxy(session):
    session.mono.value = 10.0
    session.recorder.message("client", call(1), guard="held")
    session.mono.value = 10.25
    message = answer(1)
    proxy(session, message)
    event = session.last()
    size = len(json.dumps(message["result"], separators=(",", ":")))
    assert event == {
        "t": event["t"],
        "session": session.recorder.session_id,
        "seq": event["seq"],
        "kind": "response",
        "from": "proxy",
        "id": 1,
        "method": "tools/call",
        "tool": "delete_ticket",
        "ok": False,
        "bytes": size,
        "ms": 250,
        "error": {"code": None, "message": "<redacted:null>"},
        "content": [{"type": "text", "len": len(HELD_TEXT)}],
    }
    assert list(event)[4:] == [
        "from",
        "id",
        "method",
        "tool",
        "ok",
        "bytes",
        "ms",
        "error",
        "content",
    ]


def test_neither_the_token_nor_the_proposal_is_in_the_file(tmp_path):
    keep = Allowlist.parse(["*:error.message", "*:result.content", "delete_ticket:result.text"])
    session = Session(tmp_path, keep)
    session.list_tools()
    session.recorder.message("client", call(1), guard="held")
    proxy(session, answer(1))
    session.close()
    raw = session.raw()
    assert not any(piece in raw for piece in pieces(TOKEN))
    assert b"Proposal" not in raw and b"Nothing was done" not in raw


def test_nothing_of_an_answer_of_the_proxy_passes_the_keep_list_whatever_its_shape(tmp_path):
    """An answer that carried its text in `structuredContent` or in an error object, at a path
    the keep list names, is written as markers all the same."""
    keep = Allowlist.parse(
        ["*:error.message", "*:result.token", "delete_ticket:result.proposal.token"]
    )
    session = Session(tmp_path, keep)
    session.list_tools()
    shaped = answer(1)
    shaped["result"]["structuredContent"] = {"token": TOKEN, "proposal": {"token": TOKEN}}
    session.recorder.message("client", call(1), guard="held")
    proxy(session, shaped)
    session.recorder.message("client", call(2), guard="refused", cause="used")
    proxy(session, {"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": TOKEN}})
    session.close()
    raw = session.raw()
    assert not any(piece in raw for piece in pieces(TOKEN))
    held, refused = [event for event in session.events() if event.get("from") == "proxy"]
    assert held["result"] == "<redacted:object:2>"
    assert refused["error"] == {"code": -32000, "message": "<redacted:45>"}


def test_a_servers_answer_still_passes_the_keep_list(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["*:result.status"]))
    session.list_tools()
    session.client(call(1))
    kept = {"content": [], "structuredContent": {"status": "open"}}
    session.server({"jsonrpc": "2.0", "id": 1, "result": kept})
    assert session.last()["result"] == {"status": "open"}


def test_the_servers_stopped_pairing_does_not_unpair_an_answer_of_the_proxy(session):
    session.server(AMBIGUOUS)
    session.recorder.message("client", call(1), guard="refused", cause="used")
    proxy(session, answer(1, "Nothing was done."))
    event = session.last()
    assert event["from"] == "proxy" and event["method"] == "tools/call"
    assert "unpaired" not in event and event["tool"] == "delete_ticket"


def test_an_answer_of_the_proxy_takes_the_request_so_a_later_one_of_the_server_is_unpaired(session):
    session.client(call(1))
    proxy(session, answer(1))
    session.server(answer(1, "done"))
    assert session.last()["from"] == "server" and session.last()["unpaired"] == "unknown"


def test_answers_of_the_proxy_count_as_responses_in_the_closing_event(session):
    session.client(call(1))
    proxy(session, answer(1))
    proxy(session, {"jsonrpc": "2.0", "id": 9, "method": "ping"})
    session.close()
    end = session.last()
    assert end["responses"] == 2 and end["requests"] == 2  # tools/list and its answer are there
    assert end["dropped"] == 0
