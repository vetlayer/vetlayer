"""The guarded relay and `tools/list`: which answer is the one to a request the proxy saw, and
what the client gets in its place."""

import copy
import json
import threading

import pytest
from guard_proxy_support import (
    Session,
    Spy,
    call,
    config,
    line,
    ping,
    recorded,
    refusal_line,
    stub_line,
)
from proxy_support import wait_until
from test_guard_tool_list import LEFT, A, B

from vetlayer.guard import Guard, serialize
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts

ARGS = {"ticket_id": 7}
TOKEN_PROPERTY = {"type": "string", "description": A}


def listing(request_id: object, **params: object) -> dict:
    message: dict = {"jsonrpc": "2.0", "id": request_id, "method": "tools/list"}
    if params:
        message["params"] = params
    return message


def tool(name: str, description: str | None = None, **properties: object) -> dict:
    entry: dict = {"name": name}
    if description is not None:
        entry["description"] = description
    entry["inputSchema"] = {"type": "object", "properties": dict(properties)}
    return entry


READ = tool("get_tickets", "Get tickets.", status={"type": "string"})
DELETE = tool("delete_ticket", "Delete ticket.", ticket_id={"type": "integer"})
POST = tool("post_tickets", None, problem={"type": "string"})


def answer(tools: list, request_id: object = 1, **result: object) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools, **result}}


def as_server(message: object) -> str:
    """A message as a server that puts spaces after its separators writes it."""
    return json.dumps(message, ensure_ascii=False)


def extended(message: dict) -> bytes:
    """The line the client gets for a server's answer whose guarded entries are all extended."""
    changed = copy.deepcopy(message)
    for entry in changed["result"]["tools"]:
        if entry["name"] in config().tools:
            entry["inputSchema"]["properties"]["confirm_token"] = TOKEN_PROPERTY
            entry["description"] = (
                entry["description"] + " " if "description" in entry else ""
            ) + B
    return serialize(changed)


def as_sent(message: object) -> bytes:
    return as_server(message).encode() + b"\n"


def asks(session: Session, request: dict, expected: bytes) -> None:
    """The client asks for the tool list and gets `expected`."""
    session.passes(line(request), expected)


# Refusals first: answers that are not touched


@pytest.mark.parametrize(
    "shape",
    [
        "the key oneOf",
        "no type",
        "properties null",
        "required has the token parameter",
        "properties, and required has the token parameter",
        "properties, and dependencies has a look-alike of it as a key",
        "the key const",
        "no inputSchema",
        "description null",
    ],
)
def test_an_entry_that_cannot_be_extended_safely_reaches_the_client_as_the_server_sent_it(
    tmp_path, shape
):
    message = answer([READ, LEFT[shape]])
    with Session(tmp_path, config(), answers={"1": as_server(message)}) as session:
        asks(session, listing(1), as_sent(message))
        session.held(line(call("delete_ticket", ARGS, 2)), 2)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, tools_left=1)


UNREADABLE = {
    "an error": {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "delete_ticket"}},
    "a result without tools": {"jsonrpc": "2.0", "id": 1, "result": {}},
    "tools that are no list": {"jsonrpc": "2.0", "id": 1, "result": {"tools": {"a": DELETE}}},
    "a result that is no object": {"jsonrpc": "2.0", "id": 1, "result": [DELETE]},
}


@pytest.mark.parametrize("what", UNREADABLE)
def test_an_answer_that_cannot_be_read_is_relayed_as_it_is_and_its_id_is_forgotten(tmp_path, what):
    """Whatever comes back under the id is the answer; a second line with that id is not."""
    first, later = UNREADABLE[what], answer([DELETE])
    answers = {"1": [as_server(first), as_server(later)]}
    with Session(tmp_path, config(), answers=answers) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        session.shown += [as_sent(first), as_sent(later)]
        assert [session.read_line(), session.read_line()] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_as_sent=1)


SERVER_REQUESTS = {
    "roots": {"jsonrpc": "2.0", "id": 1, "method": "roots/list"},
    "sampling": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "sampling/createMessage",
        "params": {"messages": [], "maxTokens": 10},
    },
    "elicitation": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "elicitation/create",
        "params": {"message": "Which ticket?", "requestedSchema": {"type": "object"}},
    },
    "a method and a result": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "roots/list",
        "result": {"tools": [DELETE]},
    },
    "a result and a method that is null": {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"tools": [DELETE]},
        "method": None,
    },
    "a notification that carries the id in a result": {
        "jsonrpc": "2.0",
        "method": "notifications/message",
        "id": 1,
        "result": {},
    },
}


@pytest.mark.parametrize("what", SERVER_REQUESTS)
def test_a_message_of_the_server_with_a_method_is_not_the_answer_and_the_id_stays_remembered(
    tmp_path, what
):
    """The two sides number their requests on their own, so a request of the server can carry
    the id of the client's `tools/list`: it is relayed as sent, twice here, and the answer that
    follows is extended."""
    request, real = SERVER_REQUESTS[what], answer([READ, DELETE])
    answers = {"1": [as_server(request), as_server(request), as_server(real), as_server(real)]}
    with Session(tmp_path, config(), answers=answers) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        session.shown += [as_sent(request), as_sent(request), extended(real), as_sent(real)]
        assert [session.read_line() for _ in range(4)] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=1)


def test_an_answer_over_the_cap_is_relayed_as_it_is_and_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 600)
    padded = tool("delete_ticket", "Delete ticket. " + "d" * 600, ticket_id={"type": "integer"})
    message = answer([padded])
    answers = {"1": as_server(message), "2": as_server(answer([DELETE], 2))}
    with Session(tmp_path, config(), answers=answers) as session:
        session.works(100)
        asks(session, listing(1), as_sent(message))
        asks(session, listing(2), extended(answer([DELETE], 2)))
        outcome = session.finish()
    assert len(as_sent(message)) > 600
    assert outcome.guard == GuardCounts(lists_as_sent=1, lists_extended=1)


def test_a_request_stays_remembered_after_a_server_line_over_the_cap(tmp_path, monkeypatch):
    """A line over the cap is not parsed, so whether it is the answer is not known: it is
    counted, and the answer that follows it is still the answer."""
    monkeypatch.setattr(stdio, "MAX_LINE", 600)
    long, real = as_server(answer([], text="t" * 700)), answer([DELETE])
    with Session(tmp_path, config(), answers={"1": [long, as_server(real)]}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        session.shown += [long.encode() + b"\n", extended(real)]
        assert [session.read_line(), session.read_line()] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_as_sent=1, lists_extended=1)


def test_a_line_over_the_cap_while_no_tool_list_is_awaited_is_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 600)
    long = as_server({"jsonrpc": "2.0", "id": 5, "result": {"text": "t" * 700}})
    with Session(tmp_path, config(), answers={"5": long}) as session:
        session.passes(line(ping(5)), long.encode() + b"\n")
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_an_answer_no_strict_reader_reads_is_not_counted_and_its_request_stays_remembered(
    tmp_path,
):
    """An object with a repeated key has no id for the proxy, so it answers no request."""
    message = answer([DELETE])
    repeated = as_server(message)[:-1] + ', "id": 1}'
    with Session(tmp_path, config(), answers={"1": [repeated, as_server(message)]}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        session.shown += [repeated.encode() + b"\n", extended(message)]
        assert [session.read_line(), session.read_line()] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=1)


def fails(*_: object) -> None:
    raise RuntimeError("the guard failed")


@pytest.mark.parametrize("what", ["the guard raises", "what the guard gives cannot be written"])
def test_a_tool_list_the_proxy_fails_on_is_relayed_as_sent_and_the_relay_lives_on(
    tmp_path, monkeypatch, what
):
    broken = fails if what == "the guard raises" else lambda *_: {"result": float("nan")}
    messages = [answer([DELETE]), answer([DELETE], 2)]
    answers = {"1": as_server(messages[0]), "2": as_server(messages[1])}
    with Session(tmp_path, config(), answers=answers) as session:
        with monkeypatch.context() as patched:
            patched.setattr(Guard, "tool_list_answer", broken)
            asks(session, listing(1), as_sent(messages[0]))
        session.works(100)
        asks(session, listing(2), extended(messages[1]))
        outcome = session.finish()
    assert outcome.failures == 0
    assert outcome.guard == GuardCounts(lists_extended=1)


@pytest.mark.parametrize("newline", ["with the line", "after the line"])
@pytest.mark.parametrize("length", [1024, 1025])
def test_the_cap_counts_the_bytes_of_a_server_line_without_its_newline(
    tmp_path, monkeypatch, length, newline
):
    """An answer of exactly the cap is read and extended, and one a byte longer is not, whether
    the relay reads the newline together with the line or alone."""
    monkeypatch.setattr(stdio, "MAX_LINE", 1024)
    spy = Spy(monkeypatch)
    text = as_server(answer([DELETE], pad="-"))
    text = text.replace('"pad": "-"', f'"pad": "{"p" * (length - len(text) + 1)}"')
    assert len(text) == length
    pieces = [text + "\n"] if newline == "with the line" else [text, "\n"]
    entry = {"pieces": pieces, "gates": str(tmp_path / "gates")}
    with Session(tmp_path, config(), answers={"1": entry}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        wait_until(lambda: spy.has_served(length), what="the relay to read the line")
        (session.gates / "go-0").touch()
        exact = length == 1024
        session.shown.append(extended(json.loads(text)) if exact else text.encode() + b"\n")
        assert session.read_line() == session.shown[0]
        outcome = session.finish()
    assert outcome.guard == (
        GuardCounts(lists_extended=1) if exact else GuardCounts(lists_as_sent=1)
    )


@pytest.mark.parametrize("request_id", [1.5, None, True, -1, "", [1], {"a": 1}], ids=repr)
def test_a_request_with_an_id_nobody_pairs_is_forwarded_and_not_remembered(
    tmp_path, monkeypatch, request_id
):
    """A line over the cap is counted as a possible tool list while any request is remembered."""
    monkeypatch.setattr(stdio, "MAX_LINE", 600)
    long = as_server({"jsonrpc": "2.0", "id": 5, "result": {"text": "t" * 700}})
    with Session(tmp_path, config(), answers={"5": long}) as session:
        session.passes(line(listing(request_id)), stub_line(request_id, "tools/list"))
        session.passes(line(ping(5)), long.encode() + b"\n")
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_a_request_that_repeats_an_id_makes_it_the_newest_of_those_remembered(
    tmp_path, monkeypatch
):
    """With room for two, the requests 1, 2, 1 and 3 leave 1 and 3."""
    monkeypatch.setattr(stdio, "MAX_LISTS", 2)
    messages = [answer([DELETE], number) for number in (1, 2, 3)]
    answers: dict = {"1": [], "2": [], "3": [], "200": [as_server(each) for each in messages]}
    with Session(tmp_path, config(), answers=answers) as session:
        requests = [line(listing(number)) for number in (1, 2, 1, 3)] + [line(ping(200))]
        session.send(b"".join(requests))
        session.forwarded += requests
        session.shown += [extended(messages[0]), as_sent(messages[1]), extended(messages[2])]
        assert [session.read_line() for _ in range(3)] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=2)


NOT_REMEMBERED = {
    "a notification": {"jsonrpc": "2.0", "method": "tools/list"},
    "an id nobody pairs": listing(1.5),
    "a null id": listing(None),
    "another method": {"jsonrpc": "2.0", "id": 1, "method": "Tools/List"},
    "a method that starts like it": {"jsonrpc": "2.0", "id": 1, "method": "tools/list/all"},
    "resources": {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
    "a batch": [listing(1)],
    "a response of the client": {"jsonrpc": "2.0", "id": 1, "result": {"method": "tools/list"}},
}


@pytest.mark.parametrize("what", NOT_REMEMBERED)
def test_an_answer_to_a_request_the_proxy_did_not_take_for_a_tool_list_is_not_touched(
    tmp_path, what
):
    """The upstream sends a tool list under the id 1 all the same, when the client pings."""
    message = answer([DELETE])
    with Session(tmp_path, config(), answers={"9": as_server(message)}) as session:
        session.send(line(NOT_REMEMBERED[what]))
        session.forwarded.append(line(NOT_REMEMBERED[what]))
        session.send(line(ping(9)))
        session.forwarded.append(line(ping(9)))
        got = session.read_line()
        while got != as_sent(message):
            session.shown.append(got)
            got = session.read_line()
        session.shown.append(got)
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_an_id_of_another_kind_or_value_is_not_the_answer(tmp_path):
    others = [answer([DELETE], "1"), answer([DELETE], 2), answer([DELETE], 1.0)]
    mine = answer([DELETE], 1)
    answers = {"1": [as_server(message) for message in [*others, mine, mine]]}
    with Session(tmp_path, config(), answers=answers) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        session.shown += [as_sent(message) for message in others] + [extended(mine), as_sent(mine)]
        assert [session.read_line() for _ in range(5)] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=1)


def test_no_line_of_the_server_is_parsed_while_no_tool_list_is_awaited(tmp_path, monkeypatch):
    parsed: list[bytes] = []
    real = stdio.parse_message

    def parse(text):
        if threading.current_thread().name == "vetlayer-proxy-out":
            parsed.append(bytes(text))
        return real(text)

    monkeypatch.setattr(stdio, "parse_message", parse)
    message = answer([DELETE], 2)
    with Session(tmp_path, config(), answers={"2": as_server(message)}) as session:
        for number in range(20):
            session.works(100 + number)
        asks(session, listing(2), extended(message))
        for number in range(20):
            session.works(200 + number)
        outcome = session.finish()
    assert parsed == [as_sent(message)]
    assert outcome.guard == GuardCounts(lists_extended=1)


def test_at_most_64_requests_are_remembered_and_the_oldest_goes(tmp_path):
    """65 requests go unanswered; then the answers come, and the one to the first is not
    touched."""
    answers: dict = {str(number): [] for number in range(1, 66)}
    answers["200"] = [as_server(answer([DELETE], number)) for number in range(1, 66)]
    with Session(tmp_path, config(), answers=answers) as session:
        for number in range(1, 66):
            session.send(line(listing(number)))
            session.forwarded.append(line(listing(number)))
        session.send(line(ping(200)))
        session.forwarded.append(line(ping(200)))
        session.shown.append(as_sent(answer([DELETE], 1)))
        session.shown += [extended(answer([DELETE], number)) for number in range(2, 66)]
        assert [session.read_line() for _ in range(65)] == session.shown
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=64)


# The extended answer


def test_an_answer_without_a_guarded_tool_is_relayed_as_the_servers_own_bytes(tmp_path):
    raw = (
        ' {"jsonrpc" : "2.0", "id":1, "result":{"tools":[ {"name":"get_tickets","inputSchema":'
        '{"type":"object","properties":{"limit":{"maximum":1.10,"title":"caf\\u00e9"}}}} ]}} \r'
    )
    with Session(tmp_path, config(), answers={"1": raw}) as session:
        asks(session, listing(1), raw.encode() + b"\n")
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_a_guarded_tool_gets_the_token_parameter_and_the_sentence_and_the_rest_is_the_servers(
    tmp_path,
):
    message = answer([READ, DELETE, POST], nextCursor="page-2", _meta={"n": 1.5, "t": "caf\u00e9"})
    with Session(tmp_path, config(), answers={"1": as_server(message)}) as session:
        asks(session, listing(1), extended(message))
        outcome = session.finish()
    got = json.loads(session.out)
    expected = copy.deepcopy(message)
    expected["result"]["tools"][1]["inputSchema"]["properties"]["confirm_token"] = TOKEN_PROPERTY
    expected["result"]["tools"][1]["description"] = "Delete ticket. " + B
    expected["result"]["tools"][2]["inputSchema"]["properties"]["confirm_token"] = TOKEN_PROPERTY
    expected["result"]["tools"][2]["description"] = B
    assert got == expected
    assert session.out.isascii() and b"caf\\u00e9" in session.out
    assert outcome.guard == GuardCounts(lists_extended=1)


@pytest.mark.parametrize("arguments", [None, {}, {"ticket_id": 7}])
def test_a_tool_without_properties_is_called_held_and_confirmed_with_the_parameter_it_got(
    tmp_path, arguments
):
    """The upstream gets the call without the token. The recording has the server's own list: what
    it says of the tools is what it says of them without a guard."""
    schema = {"type": "object", "additionalProperties": False}
    given = {"name": "delete_ticket", "description": "Delete ticket.", "inputSchema": schema}
    message = answer([READ, given])
    changed = copy.deepcopy(message)
    entry = changed["result"]["tools"][1]
    entry["inputSchema"]["properties"] = {"confirm_token": TOKEN_PROPERTY}
    entry["description"] = "Delete ticket. " + B
    recordings = []
    for name, guard in (("guarded", config()), ("plain", None)):
        (tmp_path / name).mkdir()
        with Session(tmp_path / name, guard, answers={"1": as_server(message)}) as session:
            asks(session, listing(1), as_sent(message) if guard is None else serialize(changed))
            if guard is not None:
                token = session.held(line(call("delete_ticket", arguments, 2)), 2)
                session.passes_rewritten(
                    line(call("delete_ticket", {**(arguments or {}), "confirm_token": token}, 3)),
                    line(call("delete_ticket", arguments or {}, 3)),
                    stub_line(3, "tools/call"),
                )
            outcome = session.finish()
        (tools,) = [event for event in recorded(session) if event["kind"] == "tools"]
        recordings.append({key: tools[key] for key in tools if key not in ("t", "session", "seq")})
        if guard is not None:
            assert outcome.guard == GuardCounts(held=1, confirmed=1, lists_extended=1)
    assert recordings[0] == recordings[1]


def test_a_tool_left_for_a_name_beside_its_properties_is_held_confirmed_and_forwarded_without_it(
    tmp_path,
):
    message = answer([READ, LEFT["properties, and required has the token parameter"]])
    with Session(tmp_path, config(), answers={"1": as_server(message)}) as session:
        asks(session, listing(1), as_sent(message))
        token = session.held(line(call("delete_ticket", ARGS, 2)), 2)
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": token}, 3)),
            line(call("delete_ticket", ARGS, 3)),
            stub_line(3, "tools/call"),
        )
        outcome = session.finish()
    (tools,) = [event for event in recorded(session) if event["kind"] == "tools"]
    assert outcome.guard == GuardCounts(held=1, confirmed=1, tools_left=1)
    assert len(tools["tools"]) == 2


def test_two_pages_are_each_extended(tmp_path):
    first = answer([READ, DELETE], 1, nextCursor="page-2")
    last = answer([POST], 2)
    answers = {"1": as_server(first), "2": as_server(last)}
    with Session(tmp_path, config(), answers=answers) as session:
        asks(session, listing(1), extended(first))
        asks(session, listing(2, cursor="page-2"), extended(last))
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, lists_extended=2)


def test_a_request_spelled_with_escapes_and_a_string_id_is_a_tool_list_request_too(tmp_path):
    raw = b' {"method":"tools\\/l\\u0069st","id":"list one","jsonrpc":"2.0"}\r\n'
    message = answer([DELETE], "list one")
    with Session(tmp_path, config(), answers={'"list one"': as_server(message)}) as session:
        session.passes(raw, extended(message))
        outcome = session.finish()
    assert outcome.guard == GuardCounts(lists_extended=1)


def test_an_extended_and_a_left_entry_in_one_answer(tmp_path):
    message = answer([DELETE, LEFT["the key anyOf"] | {"name": "post_tickets"}])
    with Session(tmp_path, config(), answers={"1": as_server(message)}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        got = session.read_line()
        session.shown.append(got)
        outcome = session.finish()
    tools = json.loads(got)["result"]["tools"]
    assert "confirm_token" in tools[0]["inputSchema"]["properties"]
    assert tools[1] == message["result"]["tools"][1]
    assert outcome.guard == GuardCounts(lists_extended=1, tools_left=1)


def test_the_tool_list_changes_nothing_about_what_is_held(tmp_path):
    """A tool on the list is held whatever the server's list says, also when it is not on it."""
    with Session(tmp_path, config(), answers={"1": as_server(answer([READ]))}) as session:
        asks(session, listing(1), as_sent(answer([READ])))
        session.held(line(call("delete_ticket", ARGS, 2)), 2)
        session.refused(
            line(call("delete_ticket", {**ARGS, "confirm_token": "zq-none"}, 3)),
            3,
            "unknown_token",
        )
        outcome = session.finish()
    assert refusal_line(3, "unknown_token") in session.out
    assert stub_line(2, "tools/call") not in session.out
    assert outcome.guard == GuardCounts(held=1, refused=1)
