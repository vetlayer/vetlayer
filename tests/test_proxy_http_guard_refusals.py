"""The guard over HTTP refuses: every request below reaches no tool of the server, whatever the
client gets for it. What works is in the other files."""

import asyncio
import json
import re
import socket
import threading
import time

import pytest
from http_guard_support import (
    CAPABILITIES,
    FORMS,
    JSON,
    NEW,
    OTHER,
    QUESTION,
    RIDER,
    SESSION,
    VERSION,
    call,
    encoded,
    error_of,
    id_back,
    rig,
    rpc,
    send,
    text_of,
    token_of,
    with_answer,
    with_token,
)
from http_proxy_support import (
    LAST_CHUNK,
    WAIT,
    ask,
    chunk,
    closed_by_peer,
    everything,
    post,
    reply,
    request,
)

from vetlayer.guard import REFUSALS, Guard
from vetlayer.proxy import http, http_guard

DONE_NOTHING = "Nothing was done. "
SENTENCES = {
    "body": DONE_NOTHING + "VetLayer reads only plain JSON here: a request needs one Content-Type, "
    "application/json, with no charset or charset=utf-8, and no Content-Encoding.",
    "names": DONE_NOTHING + "The names in this message are too long: together they may have 65536 "
    "characters.",
    "message": DONE_NOTHING + "The body has to be one JSON-RPC message, or a list of them that is "
    "not empty: a request or a notification, which has a method, or an answer, which has an id and "
    "either a result or an error.",
    "keys": DONE_NOTHING + "This message has a key that some servers do not read as a name but "
    "as a change to the object it is in: __proto__, <<, json_class, or constructor with a "
    "prototype in it. Send it without that key.",
    "lines": DONE_NOTHING + "This message has line breaks, and a server that reads line by line "
    "could take one of its lines for a message. Send it on one line.",
    "query": DONE_NOTHING + "A name in the query or the cookies of this request is one of a "
    "message (jsonrpc, method, params), or __proto__, or constructor with prototype. Some servers "
    "read a message there. Send the message in the body only.",
    "values": DONE_NOTHING + "This message has too many values: a list or an object in it may hold "
    "many, but together they may be about 200000.",
    "headers": DONE_NOTHING + "A header that repeats a part of the message does not fit it: "
    "Mcp-Method, Mcp-Name or one that starts with Mcp-Param- is there twice, says something else "
    "than the message, or is not known for this tool. Or a header name has an underscore in place "
    "of a hyphen. List the tools again, then send the request with headers that fit.",
    "two_callers": DONE_NOTHING + "This request has more than one Authorization header or more "
    "than one session id, so VetLayer cannot tell who is asking. Tell the user.",
    "anonymous": DONE_NOTHING + "This request has no Authorization header and no session id, so "
    "VetLayer cannot tell who is asking, and it holds a guarded call only for somebody it can "
    "tell apart. Tell the user.",
    "not_accepted": DONE_NOTHING + "VetLayer asked the server whether it accepts this caller, and "
    "it did not say yes. Try again later. If that does not help, tell the user.",
    "full": DONE_NOTHING + "VetLayer holds calls for as many callers as it can. Try again in a "
    "few minutes.",
    "kept": DONE_NOTHING + "VetLayer keeps what the server had asked for while it holds a call, "
    "and it has no room for more of that now. Try again in a few minutes.",
    "declined": DONE_NOTHING + "The user did not agree to this call, and it is not held any more. "
    "Do not call the tool again unless the user asks for it.",
    "state": DONE_NOTHING + "VetLayer has no open question for this requestState: it was answered "
    "already, is too old, was given to another caller, or is from before a restart. Call the tool "
    "again without requestState and inputResponses, and the user is asked again.",
    "not_recorded": DONE_NOTHING + "VetLayer passes a guarded call on only when it can record it "
    "first, and this one could not be recorded, or too many calls were waiting for that. The call "
    "was not sent to the server. Try again later with a new call, without a confirmation token or "
    "an answer to a form: the user has to confirm it then. A call that is too large to be recorded "
    "whole is refused each time.",
    "misplaced": DONE_NOTHING + "This request carries a requestState of VetLayer, or an answer to "
    "a question of VetLayer, where it does not belong. Send it again without them.",
}
MISMATCH = -32020


def test_the_table_of_sentences_is_the_one_in_these_tests():
    assert dict(http_guard.SENTENCES) == SENTENCES


def test_the_limits_are_these():
    limits = http_guard.GuardLimits()
    assert (limits.callers, limits.names, limits.ask) == (10_000, 65_536, 5.0)
    assert limits.values == 200_000
    assert limits.sweep == 1.0 and limits.workers == 4


def test_the_docstring_says_who_waits_for_slow_bodies():
    text = " ".join(http_guard.__doc__.split())
    assert ("many slow bodies at once can still hold up the decisions of other callers") in text


def test_the_docstring_says_what_is_assumed_of_a_server():
    text = " ".join(http_guard.__doc__.split())
    assert "the server reads the body as one JSON message in UTF-8" in text
    assert "looks for a message inside a value of another one" in text


# The body


def test_a_guarded_call_is_held():
    with rig() as shop:
        shop.hold()
        assert shop.shop.ran == []


@pytest.mark.parametrize(
    "headers",
    [
        [],
        ["Content-Type:"],
        [JSON, JSON],
        [JSON, "content-type: text/plain"],
        ["Content-Type: text/plain"],
        ["Content-Type: application/json-rpc"],
        ["Content-Type: application/jsonx"],
        ["Content-Type: xapplication/json"],
        ["Content-Type: application/json, application/json"],
        ["Content-Type: application/json; charset=utf-7"],
        ["Content-Type: application/json; charset=utf-16"],
        ["Content-Type: application/json; charset=latin-1"],
        ["Content-Type: application/json; charset=utf8"],
        ["Content-Type: application/json; charset='utf-8'"],
        ['Content-Type: application/json; charset="utf-8'],
        ["Content-Type: application/json; charset=utf-8; charset=utf-7"],
        ["Content-Type: application/json; charset=utf-8; charset=utf-8"],
        ["Content-Type: application/json; boundary=x"],
        ["Content-Type: application/json;"],
        ["Content-Type: application/json charset=utf-8"],
        [JSON, "Content-Encoding: gzip"],
        [JSON, "Content-Encoding: identity"],
        [JSON, "Content-Encoding:"],
        [JSON, "Content_Encoding: gzip"],
        [JSON, "Content_Type: application/json; charset=utf-7"],
    ],
)
@pytest.mark.parametrize("message", [call(), rpc("ping")], ids=["guarded", "ping"])
def test_a_body_the_server_could_read_in_another_way_is_refused(headers, message):
    with rig() as shop:
        data = post("/mcp", RIDER, *headers, body=encoded(message))
        said = error_of(ask(shop.port, data))
        assert said == (None, -32600, SENTENCES["body"])
        assert shop.upstream.requests == []


NOT_ONE_MESSAGE = [
    b"not json",
    b"{",
    encoded(call()) + b"}",
    encoded(call()) + encoded(call()),
    encoded(call()).decode().encode("utf-16"),
    encoded(call()).decode().encode("utf-16-le"),
    b"\xef\xbb\xbf" + encoded(call()),
    b"\xff" + encoded(call()),
    b'{"method":"ping",' + encoded(call())[1:],
    encoded(call()).replace(b'"name"', b'"name":"get_ticket","name"'),
    encoded(call()).replace(b'"name"', b'"n\\u0061me":"get_ticket","name"'),
    encoded(call()).replace(b"7", b"NaN"),
    encoded(call()).replace(b"7", b"1e999"),
    encoded(call()).replace(b"7", b'"\\ud800"'),
]


@pytest.mark.parametrize("body", NOT_ONE_MESSAGE)
def test_a_body_that_two_readers_could_read_differently_is_refused(body):
    with rig() as shop:
        said = error_of(shop.send(body))
        assert said == (None, -32600, REFUSALS["unreadable"])
        assert shop.upstream.requests == []


@pytest.mark.parametrize(
    ("message", "cause"),
    [
        ([call()], "unreadable"),
        ([rpc("ping"), [call(name="get_ticket")]], "unreadable"),
        ({"jsonrpc": "2.0", "method": "tools/call", "params": call()["params"]}, "call_id"),
        (call(number=None), "call_id"),
        (call(number=True), "call_id"),
        (call(number=1.5, name="get_ticket"), "call_id"),
        (call(number="x" * 2000), "call_id_range"),
        (call(number=10**1100), "call_id_range"),
        ({"Method": "tools/call"}, "lookalike"),
    ],
)
def test_what_the_guard_drops_is_a_400_without_an_id(message, cause):
    with rig() as shop:
        assert error_of(shop.send(message)) == (None, -32600, REFUSALS[cause])
        assert shop.upstream.requests == []


# A refusal of the guard, whatever its row, of a message with an id that pairing does not accept
# and that is written back: the guard's own answer, with that id.
OUT_OF_RANGE_REFUSALS = {
    "arguments that are a list": (call([7]), "unreadable"),
    "a look-alike tool name": (call(name="DELETE_TICKET"), "lookalike"),
    "an extra key on a call": (call() | {"x": 1}, "extra_key"),
    "an extra key on a ping": (rpc("ping") | {"x": 1}, "extra_key"),
    "jsonrpc 1.0 on tools/list": (rpc("tools/list") | {"jsonrpc": "1.0"}, "jsonrpc_version"),
}


@pytest.mark.parametrize("number", [-1, 2**31, "", "caf\u00e9"])
@pytest.mark.parametrize("what", OUT_OF_RANGE_REFUSALS)
def test_a_refusal_of_any_row_with_an_id_out_of_range_is_answered_with_its_id(what, number):
    message, cause = OUT_OF_RANGE_REFUSALS[what]
    with rig() as shop:
        answer = shop.send(message | {"id": number})
        if message["method"] == "tools/call":
            assert text_of(answer) == REFUSALS[cause]
            written = json.loads(answer.body)["id"]
        else:
            written, code, said = error_of(answer, 200)
            assert (code, said) == (-32600, REFUSALS[cause])
        assert (type(written), written) == (type(number), number)
        assert shop.upstream.requests == []


# The layer's own refusals: how each comes about for a message with this id, its sentence, and the
# status of the answer, None for a tool result.


def _misplaced(shop, number):
    return shop.send(rpc("ping", {"inputResponses": {http_guard.ANSWER: {}}}, number))


def _unknown_state(shop, number):
    shop.hold()
    return shop.send(with_answer(call(number=number), "vetlayer-confirm:zq-none"))


def _declined(shop, number):
    state = shop.ask()
    return shop.send(with_answer(call(number=number, _meta=FORMS), state, {"action": "decline"}))


def _anonymous(shop, number):
    return shop.send(call(number=number), RIDER, who=OTHER)


def _mismatch(shop, number):
    return shop.send(call(number=number), "Mcp-Method: ping")


def _unsafe_key(shop, number):
    return shop.send(rpc("ping", {"__proto__": {}}, number))


OWN_REFUSALS = {
    "misplaced": (_misplaced, 200),
    "state": (_unknown_state, None),
    "declined": (_declined, None),
    "two_callers": (_anonymous, None),
    "headers": (_mismatch, 400),
    "keys": (_unsafe_key, 400),
}
OUT_OF_RANGE = [-1, 2**31, 2**63, "", " a", "x" * 129, "caf\u00e9"]


@pytest.mark.parametrize("number", [1, "a", *OUT_OF_RANGE])
@pytest.mark.parametrize("what", OWN_REFUSALS)
def test_a_refusal_of_the_layer_itself_has_the_id_as_one_of_the_guard_has(what, number):
    """So that the client does not wait, whoever of the two refused."""
    refuse, status = OWN_REFUSALS[what]
    with rig() as shop:
        answer = refuse(shop, number)
        if status is None:
            assert text_of(answer) == SENTENCES[what]
        else:
            assert error_of(answer, status)[2] == SENTENCES[what]
        written = json.loads(answer.body)["id"]
        assert (type(written), written) == (type(number), number)
        assert shop.shop.ran == shop.shop.others == []


@pytest.mark.parametrize("number", [None, True, 1.5, [1], "x" * 2000, 10**1100])
@pytest.mark.parametrize("what", OWN_REFUSALS)
def test_a_refusal_of_the_layer_itself_has_no_id_where_the_guard_answers_none(what, number):
    refuse, _ = OWN_REFUSALS[what]
    with rig() as shop:
        code = -32600 if what != "headers" else MISMATCH
        assert error_of(refuse(shop, number)) == (None, code, SENTENCES[what])
        assert shop.shop.ran == shop.shop.others == []


@pytest.mark.parametrize("number", [1, "a", 2**31])
@pytest.mark.parametrize(
    "rest", [{"result": {}}, {"error": {"code": 1, "message": "no"}}, {"method": 7}, {}]
)
def test_what_is_no_request_is_refused_without_its_id(rest, number):
    """The id of an answer of the client is one that the server gave. Written back, it could be
    taken for the answer to a request of the client with that number."""
    message = {"jsonrpc": "2.0", "id": number, **rest}
    with rig() as shop:
        out = shop.send(message, "Mcp-Method: ping")
        assert error_of(out) == (None, MISMATCH, SENTENCES["headers"])
        out = shop.send({**message, "__proto__": {}})
        assert error_of(out) == (None, -32600, SENTENCES["keys"])
        assert shop.upstream.requests == []


@pytest.mark.parametrize("number", [-1, 2**31, 2**63, "", " a", "x" * 129, "caf\u00e9"])
def test_a_guarded_call_with_an_id_out_of_range_is_answered_with_its_id(number):
    with rig() as shop:
        answer = shop.send(call(number=number))
        assert text_of(answer) == REFUSALS["call_id_range"]
        written = json.loads(answer.body)["id"]
        assert (type(written), written) == (type(number), number)
        assert shop.upstream.requests == []


@pytest.mark.parametrize(
    "message",
    [
        call(name="Delete_Ticket"),
        call(name="delete-ticket"),
        call(name="delete_ticket\u200b"),
        call(Arguments={}),
        call({"ticket_id": 7, "Confirm_Token": "x"}),
        rpc("tools/call", {"name": "delete_ticket", "arguments": [7]}),
        rpc("tools/call", {"name": ["delete_ticket"]}),
        rpc("tools/call"),
    ],
)
def test_a_call_that_is_not_clear_is_answered_and_not_forwarded(message):
    with rig() as shop:
        assert text_of(shop.send(message)) in (REFUSALS["lookalike"], REFUSALS["unreadable"])
        assert shop.shop.ran == []


def test_a_method_that_looks_like_a_call_gets_an_error_with_its_id():
    with rig() as shop:
        said = error_of(shop.send(rpc("tools/Call", call()["params"], "a")), 200)
        assert said == ("a", -32600, REFUSALS["lookalike"])
        assert shop.upstream.requests == []


def test_a_body_over_the_cap_is_refused_before_it_is_read():
    with rig(body=1000) as shop:
        assert shop.send(call({"note": "x" * 1000})).status == 413
        assert shop.upstream.requests == []


@pytest.mark.parametrize(
    "headers",
    [["Transfer-Encoding: chunked", "Content-Length: 5"], ["Transfer-Encoding: gzip, chunked"]],
)
def test_a_body_framed_in_two_ways_is_refused(headers):
    with rig() as shop:
        body = chunk(encoded(call())) + LAST_CHUNK
        assert ask(shop.port, request("POST", "/mcp", RIDER, JSON, *headers, body=body)).status in (
            400,
            501,
        )
        assert shop.upstream.requests == []


def test_an_answer_to_a_body_in_chunks_ends_the_connection():
    with rig() as shop:
        body = chunk(encoded(call())) + LAST_CHUNK
        data = request("POST", "/mcp", RIDER, JSON, "Transfer-Encoding: chunked", body=body)
        # What follows a body in chunks is never read, so there is one answer and then the end.
        got = everything(shop.port, data + post("/mcp", RIDER, JSON, body=encoded(call())))
        assert got.count(b"HTTP/1.1 ") == 1 and b"\r\nconnection: close\r\n" in got.lower()
        assert b"VetLayer is holding this call" in got
        assert shop.shop.ran == []


@pytest.mark.parametrize("place", ["message", "params", "arguments", "batch", "lookalike"])
def test_names_that_are_too_long_together_never_reach_the_guard(monkeypatch, place):
    seen = []
    real = Guard.decide
    monkeypatch.setattr(
        Guard, "decide", lambda guard, message: seen.append(1) or real(guard, message)
    )

    def message(size: int) -> object:
        names = {f"{number:08d}": 0 for number in range(size // 8)}
        return {
            "message": {**call(), **names},
            "params": call(**names),
            "arguments": call(names),
            "batch": [rpc("ping", {"arguments": names})],
            "lookalike": rpc("ping") | {"Params": {"Arguments": names}},
        }[place]

    with rig() as shop:
        said = error_of(shop.send(message(65_536)))
        assert said == (None, -32600, SENTENCES["names"])
        assert (seen, shop.upstream.requests) == ([], [])
        shop.send(message(65_400))
        assert seen


@pytest.mark.parametrize("unit", [b"{}", b"[]", b"1", b'"a"', b'{"a":1}'])
@pytest.mark.parametrize("batch", [True, False])
def test_a_message_of_too_many_values_is_refused_before_it_is_parsed(monkeypatch, unit, batch):
    parsed = []
    real = http_guard.parse_message
    monkeypatch.setattr(
        http_guard, "parse_message", lambda *given, **how: parsed.append(1) or real(*given, **how)
    )

    def body(values: int) -> bytes:
        many = b"[" + b",".join([unit] * (values // (2 if b"[" in unit or b"{" in unit else 1)))
        return many + b"]" if batch else encoded(rpc("ping", {"a": 0})).replace(b"0}", many + b"]}")

    with rig() as shop:
        said = error_of(shop.send(body(200_100)))
        assert said == (None, -32600, SENTENCES["values"])
        assert (parsed, shop.upstream.requests) == ([], [])
        shop.send(body(199_900))
        assert parsed


@pytest.mark.parametrize("text", ["a,", "[{", '\\",', "\\\\,", "\u00e9,"])
def test_what_stands_in_a_text_is_no_value(text):
    message = rpc("ping", {"note": text * 300_000})
    with rig() as shop:
        assert shop.send(message).status == 200
        assert len(shop.upstream.requests) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"," * 200_001 + b'"' + b'\\"' * 1_900_000 + b'"',
        b"," * 200_001 + b'"' + b'\\"' * 1_900_000,
        b"," * 200_001 + b'"' + b'\\"' * 1_900_000 + b"\\",
        b"," * 200_001 + b'"' * 3_900_001,
        b"," * 200_001 + b"\\" * 3_900_001,
    ],
    ids=["text", "open text", "open escape", "quotes", "backslashes"],
)
def test_the_values_are_counted_in_one_pass(body):
    began = time.process_time()
    http_guard._has_more_values_than(200_000, body)
    assert time.process_time() - began < 5  # it would be hours if each quote began a new search


# The path


@pytest.mark.parametrize(
    "target",
    [
        "/%6dcp",
        "/mcp/",
        "//mcp",
        "/MCP",
        "/mcp;x",
        "/./mcp",
        "/x/../mcp",
        "/.well-known/x",
        "/.well-known/../mcp",
        "/.well-known/..%2fmcp",
        "http://bikeshop.example/mcp",
        "http://bikeshop.example/%6dcp",
    ],
)
def test_a_call_to_another_path_is_refused(target):
    with rig() as shop:
        answer = ask(shop.port, post(target, RIDER, JSON, body=encoded(call())))
        assert answer.status in (400, 404)
        assert shop.upstream.requests == []


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "DELETE", "PUT", "PATCH", "post"])
def test_a_call_with_another_method_is_refused(method):
    with rig() as shop:
        body = encoded(call())
        data = request(method, "/mcp", RIDER, JSON, f"Content-Length: {len(body)}", body=body)
        assert ask(shop.port, data).status in (400, 405)
        assert shop.upstream.requests == []


# The headers that repeat the body

METHOD, NAME = "Mcp-Method: tools/call", "Mcp-Name: delete_ticket"
READ = rpc("resources/read", {"uri": "bike://caf\u00e9"})
PROMPT = rpc("prompts/get", {"name": "greet"})


@pytest.mark.parametrize(
    ("message", "headers"),
    [
        (call(), ["Mcp-Method: tools/list"]),
        (call(), ["Mcp-Method: Tools/Call"]),
        (call(), ["Mcp-Method:"]),
        (call(), [METHOD, METHOD]),
        (call(), [METHOD, "mcp-method: ping"]),
        (call(), ["Mcp-Name: get_ticket"]),
        (call(), ["Mcp-Name:"]),
        (call(), [NAME, NAME]),
        (call(), ["Mcp-Name: =?base64?Z2V0X3RpY2tldA==?="]),
        (call(), ["Mcp-Name: =?base64?!?="]),
        (call(name="get_ticket"), [METHOD, NAME]),
        (rpc("ping"), [METHOD]),
        (rpc("ping"), ["Mcp-Name: x", "Mcp-Name: x"]),
        (rpc("tools/call", {"arguments": {}}), [NAME]),
        (rpc("tools/call"), [NAME]),
        (READ, ["Mcp-Name: bike://cafe"]),
        (READ, ["Mcp-Name: bike://caf\u00c3\u00a9"]),
        (PROMPT, ["Mcp-Name: delete_ticket"]),
        (rpc("prompts/get", {"name": 1}), ["Mcp-Name: 1"]),
        ([rpc("ping")], ["Mcp-Method: ping"]),
        ([READ], ["Mcp-Name: bike://cafe"]),
        ({"jsonrpc": "2.0", "id": 1, "result": {}}, ["Mcp-Method: ping"]),
        (7, ["Mcp-Method: ping"]),
        (b" ", ["Mcp-Method: ping"]),
        (call(), ["Mcp_Method: ping"]),
        (call(), ["Mcp-Method: tools/call", "Mcp_Method: tools/call"]),
        (call(), ["mcp_name: delete_ticket"]),
        (rpc("ping"), ["mcp_param-x: 1"]),
        (rpc("ping"), ["Mcp_Param_X: 1"]),
        (rpc("ping"), ["Mcp-Param_X: 1"]),
        (rpc("ping"), ["Mcp_Session_Id: s"]),
        (rpc("ping"), ["Mcp-Session_Id: s"]),
    ],
)
def test_a_header_that_does_not_fit_the_body_is_refused(message, headers):
    with rig() as shop:
        said = error_of(shop.send(message, *headers))
        assert said == (id_back(message), MISMATCH, SENTENCES["headers"])
        assert shop.upstream.requests == []


@pytest.mark.parametrize(
    "headers",
    [
        ["Mcp-Param-Ticket: 7"],
        ["mcp-param-ticket_id: 7"],
        ["Mcp-Param-: 7"],
        ["Mcp-Param-Ticket: 7", "Mcp-Param-Ticket: 7"],
    ],
)
def test_a_parameter_header_of_a_tool_that_was_never_listed_is_refused(headers):
    with rig() as shop:
        said = error_of(shop.send(call(), *headers))
        assert said == (1, MISMATCH, SENTENCES["headers"])
        assert shop.upstream.requests == [], "the server was asked about a call that cannot be"


# Who is calling


NOBODY = [[], ["Authorization:"], ["Mcp-Session-Id:"], ["Cookie: sid=1"]]


@pytest.mark.parametrize("message", [call(), call(_meta=FORMS)], ids=["token", "form"])
def test_a_call_of_nobody_is_refused_also_when_the_server_accepts_it(message):
    with rig() as shop:
        for headers in NOBODY:
            assert text_of(shop.send(message, *headers, who=None)) == SENTENCES["anonymous"]
        assert len(shop.shop.questions) == len(NOBODY) and shop.shop.ran == []
        assert not shop.guard._callers and shop.secrets.made == []


@pytest.mark.parametrize(
    "headers",
    [
        [RIDER, RIDER],
        [RIDER, OTHER],
        [RIDER, "authorization:"],
        [SESSION, SESSION],
        [RIDER, SESSION, "Mcp-Session-Id: another"],
    ],
)
@pytest.mark.parametrize("anonymous", [False, True])
def test_a_call_of_two_callers_is_refused(headers, anonymous):
    with rig(allow_anonymous=anonymous) as shop:
        assert text_of(shop.send(call(), *headers, who=None)) == SENTENCES["two_callers"]
        assert shop.upstream.requests == []


def test_the_token_of_another_caller_is_unknown_and_stays_good_for_its_own():
    with rig() as shop:
        token = shop.hold()
        for who in (OTHER, "Mcp-Session-Id: Bearer rider-1", "Authorization: bearer rider-1"):
            assert (
                text_of(shop.send(with_token(call(), token), who=who))
                == (REFUSALS["unknown_token"])
            )
        assert text_of(shop.send(with_token(call(), token), who=None)) == SENTENCES["anonymous"]
        assert shop.shop.ran == []
        assert (
            text_of(shop.send(with_token(call({"ticket_id": 8}), token)))
            == (REFUSALS["other_arguments"])
        )


def test_a_restart_forgets_every_token():
    with rig() as shop:
        token = shop.hold()
    with rig() as shop:
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["unknown_token"]
        assert shop.shop.ran == []


# The confirmation


@pytest.mark.parametrize(
    ("changed", "cause"),
    [
        (call({"ticket_id": 8}), "other_arguments"),
        (call({"ticket_id": 7.0}), "other_arguments"),
        (call({"ticket_id": "7"}), "other_arguments"),
        (call({}), "other_arguments"),
        (call({"ticket_id": 7, "force": True}), "other_arguments"),
        (call(requestState="s-2"), "other_arguments"),
        (call(task={}), "other_arguments"),
        (call(name="post_tickets"), "other_tool"),
    ],
)
def test_a_changed_call_is_refused_and_its_token_is_spent(changed, cause):
    with rig(tools=("delete_ticket", "post_tickets")) as shop:
        token = shop.hold()
        assert text_of(shop.send(with_token(changed, token))) == REFUSALS[cause]
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["used"]
        assert shop.shop.ran == []


def test_a_changed_state_of_the_server_is_refused():
    with rig() as shop:
        token = shop.hold(call(requestState="s-1"))
        said = text_of(shop.send(with_token(call(requestState="s-2"), token)))
        assert said == REFUSALS["other_arguments"]
        assert shop.shop.ran == []


def test_an_expired_token_is_refused():
    with rig() as shop:
        token = shop.hold()
        shop.clock.now += 300.0
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["expired"]
        assert shop.shop.ran == []


@pytest.mark.parametrize("token", ["", "x", 1, None, True, ["x"], {"a": 1}])
def test_a_token_that_was_never_given_is_refused(token):
    with rig() as shop:
        shop.hold()
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["unknown_token"]
        assert shop.shop.ran == []


def test_a_token_that_any_other_message_presents_is_spent():
    with rig() as shop:
        for message in (
            with_token(call(name="get_ticket"), None),
            with_token(rpc("ping", {"arguments": {}}), None),
            [with_token(rpc("ping", {"arguments": {}}), None)],
        ):
            token = shop.hold()
            shop.send(json.loads(json.dumps(message).replace("null", json.dumps(token))))
            assert text_of(shop.send(with_token(call(), token))) == REFUSALS["used"]


@pytest.mark.parametrize(
    "headers", [["Mcp-Method: ping"], ["Mcp-Name: get_ticket"], ["Mcp-Param-X: 1"]]
)
def test_a_token_that_comes_with_headers_that_do_not_fit_is_spent(headers):
    with rig() as shop:
        token = shop.hold()
        assert error_of(shop.send(with_token(call(), token), *headers))[1] == MISMATCH
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["used"]
        assert shop.shop.ran == []


# The server is asked first


def questions(shop) -> list[tuple[str, dict]]:
    return [(seen.method, json.loads(seen.body)) for seen in shop.shop.questions]


@pytest.mark.parametrize("status", ["401 Unauthorized", "403 Forbidden"])
def test_a_caller_the_server_refuses_gets_that_answer(status):
    headers = ['WWW-Authenticate: Bearer resource_metadata="x"', "X-Bikeshop: 1", "X-Bikeshop: 2"]
    refused = reply(status, JSON, *headers, body=b'{"error":"zq"}')
    with rig() as shop:
        shop.shop.question = refused
        for _ in range(2):  # nothing is remembered
            answer = shop.send(call())
            assert answer.status == int(status[:3]) and answer.body == b'{"error":"zq"}'
            assert answer.all("www-authenticate") == ['Bearer resource_metadata="x"']
            assert answer.all("x-bikeshop") == ["1", "2"]
        assert len(shop.shop.questions) == 2 and shop.shop.ran == []


@pytest.mark.parametrize("who", [None, RIDER])
@pytest.mark.parametrize("message", [call(), call(_meta=FORMS)], ids=["token", "form"])
def test_a_call_in_a_session_that_has_ended_gets_the_servers_404(who, message):
    with rig() as shop:
        shop.shop.question = reply("404 Not Found", JSON, "X-Bikeshop: 1", body=b'{"error":"zq"}')
        for _ in range(2):  # nothing is remembered
            answer = shop.send(message, SESSION, who=who)
            assert (answer.status, answer.body) == (404, b'{"error":"zq"}')
            assert answer.all("x-bikeshop") == ["1"]
        assert len(shop.shop.questions) == 2 and shop.shop.ran == []
        assert not shop.guard._callers and shop.secrets.made == []


@pytest.mark.parametrize("headers", [[], ["Mcp-Session-Id:"]])
def test_a_404_without_a_session_is_not_accepted(headers):
    with rig() as shop:
        shop.shop.question = reply("404 Not Found", JSON, body=b'{"error":"zq"}')
        assert text_of(shop.send(call(), *headers)) == SENTENCES["not_accepted"]
        assert text_of(shop.send(call(), *headers, who=None)) == SENTENCES["anonymous"]
        assert not shop.guard._callers and shop.secrets.made == []


def test_a_404_that_is_too_long_is_a_502():
    with rig() as shop:
        shop.shop.question = reply("404 Not Found", body=b"x" * (1024 * 1024))
        assert shop.send(call(), who=SESSION).status == 404
        shop.shop.question = reply("404 Not Found", body=b"x" * (1024 * 1024 + 1))
        answer = shop.send(call(), who=SESSION)
        assert (answer.status, answer.body) == (502, http.ANSWERS[502])
        assert shop.shop.ran == []


def test_a_refusal_of_the_server_that_is_too_long_is_a_502():
    with rig() as shop:
        shop.shop.question = reply("401 Unauthorized", body=b"x" * (1024 * 1024))
        assert shop.send(call()).status == 401
        shop.shop.question = reply("401 Unauthorized", body=b"x" * (1024 * 1024 + 1))
        answer = shop.send(call())
        assert (answer.status, answer.body) == (502, http.ANSWERS[502])
        assert shop.shop.ran == []


NOT_ACCEPTED = [
    reply("500 Internal Server Error", body=b"zq"),
    reply("302 Found", "Location: /mcp"),
    reply("307 Temporary Redirect", "Location: /mcp"),
    reply("400 Bad Request"),
    reply("404 Not Found"),
    reply("429 Too Many Requests"),
    b"",
    b"HTTP/1.1 ",
    b"zq\r\n\r\n",
    b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 99\r\n\r\nx",
    b"HTTP/1.1 777 What\r\nContent-Length: 0\r\n\r\n",
]


@pytest.mark.parametrize("answer", NOT_ACCEPTED)
def test_a_caller_the_server_does_not_accept_is_refused(answer):
    with rig() as shop:
        shop.shop.question = answer
        assert text_of(shop.send(call())) == SENTENCES["not_accepted"]
        shop.shop.question = None
        shop.hold()
        assert len(shop.shop.questions) == 2, "a refused caller was remembered"
        assert shop.shop.ran == []


@pytest.mark.parametrize("answer", [*NOT_ACCEPTED, reply("202 Accepted")])
def test_a_call_of_nobody_that_the_server_does_not_refuse_gets_the_layers_sentence(answer):
    with rig() as shop:
        shop.shop.question = answer
        assert text_of(shop.send(call(), who=None)) == SENTENCES["anonymous"]
        assert len(shop.shop.questions) == 1 and shop.shop.ran == []
        assert not shop.guard._callers and shop.secrets.made == []


@pytest.mark.parametrize("status", ["401 Unauthorized", "403 Forbidden"])
def test_a_call_of_nobody_gets_the_servers_refusal_so_that_it_can_sign_in(status):
    challenge = 'WWW-Authenticate: Bearer resource_metadata="x"'
    with rig(limits={"callers": 1}) as shop:
        shop.hold()  # a full table is no reason not to ask: nobody gets a row in it
        shop.shop.question = reply(status, JSON, challenge, body=b'{"error":"zq"}')
        for headers in NOBODY:
            answer = shop.send(call(), *headers, who=None)
            assert (answer.status, answer.body) == (int(status[:3]), b'{"error":"zq"}')
            assert answer.all("www-authenticate") == ['Bearer resource_metadata="x"']
        assert len(shop.shop.questions) == 1 + len(NOBODY) and shop.shop.ran == []
        assert len(shop.guard._callers) == 1


def test_the_question_for_nobody_has_nothing_of_the_call():
    with rig() as shop:
        token, state = shop.hold(), "vetlayer-confirm:zqstate"
        for message in (with_token(call(), token), call(requestState=state)):
            assert text_of(shop.send(message, who=None)) == SENTENCES["anonymous"]
        asked = [seen.body for seen in shop.shop.questions[1:]]
        assert [json.loads(body)["method"] for body in asked] == ["ping", "ping"]
        assert shop.shop.ran == []


@pytest.mark.parametrize("begins", [b"", b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 9\r\n\r\n"])
def test_a_server_that_does_not_answer_the_question_in_time(begins):
    with rig(limits={"ask": 0.3}) as shop:

        def silent(seen, connection):
            connection.sendall(begins)
            closed_by_peer(connection)

        shop.shop.question = silent
        assert text_of(shop.send(call())) == SENTENCES["not_accepted"]
        assert text_of(shop.send(call(), who=None)) == SENTENCES["anonymous"]
        assert len(shop.shop.questions) == 2 and shop.shop.ran == []


def test_a_server_that_cannot_be_reached():
    with rig() as shop:
        shop.upstream.stop()
        try:
            assert text_of(shop.send(call())) == SENTENCES["not_accepted"]
        finally:
            shop.upstream.stop = lambda: None


def test_the_question_is_ping_in_the_old_style_and_has_the_callers_headers():
    with rig() as shop:
        shop.hold(call(_meta={"progressToken": 1}), SESSION, "X-Forwarded-For: 192.0.2.7")
        assert questions(shop) == [
            ("POST", {"jsonrpc": "2.0", "id": QUESTION, "method": "ping"}),
        ]
        (seen,) = shop.shop.questions
        assert seen.target == "/mcp" and seen.all("host") == ["localhost"]
        assert seen.all("authorization") == ["Bearer rider-1"]
        assert seen.all("mcp-session-id") == ["bikeshop-session-1"]
        assert seen.all("x-forwarded-for") == ["192.0.2.7"]
        assert seen.all("content-type") == ["application/json"]
        assert seen.all("mcp-method") == []
        assert seen.all("content-length") == [str(len(seen.body))]


def test_the_question_is_discover_in_the_new_style():
    with rig() as shop:
        version = "Mcp-Protocol-Version: 2026-07-28"
        shop.hold(call(_meta=NEW), METHOD, NAME, version)
        asked = {"jsonrpc": "2.0", "id": QUESTION, "method": "server/discover"}
        assert questions(shop) == [("POST", asked | {"params": {"_meta": NEW}})]
        (seen,) = shop.shop.questions
        assert seen.all("mcp-method") == ["server/discover"]
        assert seen.all("mcp-name") == []
        assert seen.all("mcp-protocol-version") == ["2026-07-28"]


def test_the_question_is_asked_once_for_each_caller():
    with rig() as shop:
        for who in (RIDER, RIDER, OTHER, SESSION, SESSION, RIDER):
            shop.hold(who=who)
        assert len(shop.shop.questions) == 3


def test_nothing_but_a_guarded_call_asks_the_server_anything():
    with rig() as shop:
        shop.send(rpc("tools/list"))
        shop.send(call(name="get_ticket"))
        shop.send(call(name="delete-ticket"))
        shop.send(rpc("initialize", {}))
        assert shop.shop.questions == []


# Many callers


def test_when_the_table_is_full_a_new_caller_is_refused_and_no_open_proposal_goes():
    with rig(limits={"callers": 2}) as shop:
        first = shop.hold(who=RIDER)
        shop.hold(who=OTHER)
        for _ in range(3):
            assert text_of(shop.send(call(), who=SESSION)) == SENTENCES["full"]
            shop.clock.now += 2.0
        assert len(shop.shop.questions) == 2, "the server was asked for a caller without room"
        assert (
            text_of(shop.send(with_token(call({}), first), who=RIDER))
            == (REFUSALS["other_arguments"])
        )
        # That caller has none open now, so there is room.
        shop.hold(who=SESSION)
        shop.clock.now += 2.0
        assert text_of(shop.send(call(), who=RIDER)) == SENTENCES["full"]
        assert shop.shop.ran == []


def test_expired_proposals_make_room_and_the_table_is_swept_once_a_second():
    with rig(limits={"callers": 1}) as shop:
        token = shop.hold(who=RIDER)
        shop.clock.now += 299.5
        assert text_of(shop.send(call(), who=OTHER)) == SENTENCES["full"]
        shop.clock.now += 0.75
        assert text_of(shop.send(call(), who=OTHER)) == SENTENCES["full"], "swept again too soon"
        shop.clock.now += 0.25
        shop.hold(who=OTHER)
        shop.clock.now += 1.0
        assert text_of(shop.send(call(), who=RIDER)) == SENTENCES["full"]
        said = text_of(shop.send(with_token(call(), token), who=RIDER))
        assert said == REFUSALS["unknown_token"]
        assert shop.shop.ran == []


def test_two_new_callers_at_once_do_not_get_the_same_room():
    both = threading.Barrier(2)

    def wait(seen, connection):
        both.wait(WAIT)
        connection.sendall(reply("200 OK"))

    with rig(limits={"callers": 1}) as shop:
        shop.shop.question = wait
        callers = iter((RIDER, OTHER))
        said = together(2, lambda: text_of(shop.send(call(), who=next(callers))))
        assert sorted(text == SENTENCES["full"] for text in said) == [False, True]
        assert len(shop.guard._callers) == 1


def test_a_caller_whose_message_is_being_decided_is_not_taken_out(monkeypatch):
    started, go = threading.Semaphore(0), threading.Event()
    slow_guard(monkeypatch, started, go)
    with rig(limits={"callers": 1}) as shop:
        shop.send(with_token(call({}), shop.hold()))  # it has none open now
        slow = threading.Thread(target=shop.send, args=(rpc("ping"),))
        slow.start()
        try:
            assert started.acquire(timeout=WAIT)
            assert text_of(shop.send(call(), who=OTHER)) == SENTENCES["full"]
        finally:
            go.set()
            slow.join(WAIT)
        shop.clock.now += 2.0
        shop.hold(who=OTHER)


def test_the_layer_ends_while_a_decision_runs_without_a_word(monkeypatch, capfd, caplog):
    """The thread is done after the event loop has gone, and has nobody to tell."""
    started, go, done = threading.Semaphore(0), threading.Event(), threading.Event()
    slow_guard(monkeypatch, started, go)
    real = http_guard._quietly

    def quietly(work, caller):
        try:
            return real(work, caller)
        finally:
            done.set()

    monkeypatch.setattr(http_guard, "_quietly", quietly)
    loops, decide = [], http_guard.HttpGuard.decide

    async def noted(*args, **options):
        loops.append(asyncio.get_running_loop())
        return await decide(*args, **options)

    monkeypatch.setattr(http_guard.HttpGuard, "decide", noted)
    with rig(shutdown=0) as shop:
        connection = socket.create_connection(("127.0.0.1", shop.port), timeout=WAIT)
        connection.sendall(post("/mcp", RIDER, JSON, body=encoded(rpc("ping"))))
        assert started.acquire(timeout=WAIT)
        done.clear()
        workers = shop.guard._workers
    connection.close()
    assert loops[0].is_closed()
    go.set()
    assert done.wait(WAIT)
    workers.shutdown(wait=True)
    assert capfd.readouterr() == ("", "")
    assert caplog.records == []


def test_a_caller_has_at_most_32_open_proposals():
    with rig() as shop:
        tokens = [shop.hold() for _ in range(33)]
        said = text_of(shop.send(with_token(call(), tokens[0])))
        assert said == REFUSALS["unknown_token"]
        assert text_of(shop.send(with_token(call({}), tokens[1]))) == REFUSALS["other_arguments"]


# Faults


def internal(answer) -> bool:
    return error_of(answer, 500) == (None, -32603, REFUSALS["internal"])


@pytest.mark.parametrize(
    "name", ["parse_message", "_names", "_routing_fits", "_guarded_tool", "_question"]
)
def test_a_fault_of_the_layer_is_a_refusal(monkeypatch, name):
    def fail(*args, **options):
        raise RuntimeError("zq")

    with rig() as shop:
        shop.hold()
        monkeypatch.setattr(http_guard, name, fail)
        assert internal(shop.send(call(), who=OTHER))
        assert shop.shop.ran == []


@pytest.mark.parametrize("error", [RuntimeError, MemoryError, RecursionError])
def test_a_fault_of_the_guard_is_a_refusal_and_reads_go_on(monkeypatch, error):
    def fail(guard, message):
        raise error("zq")

    with rig() as shop:
        monkeypatch.setattr(Guard, "decide", fail)
        assert internal(shop.send(call()))
        assert internal(shop.send(rpc("tools/list")))
        assert shop.shop.ran == shop.shop.others == []
        for method in ("GET", "HEAD", "OPTIONS", "DELETE"):
            assert ask(shop.port, request(method, "/mcp", RIDER)).status == 200


def test_a_clock_without_time_holds_everything():
    with rig() as shop:
        token = shop.hold()
        shop.clock.now = float("nan")
        assert text_of(shop.send(call())) == REFUSALS["internal"]
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["internal"]
        assert shop.shop.ran == []


@pytest.mark.parametrize("known", [False, True])
def test_a_guarded_call_that_is_taken_for_another_one_is_still_not_forwarded(monkeypatch, known):
    """The check that tells guarded calls apart is broken: what decides then neither holds nor
    confirms for the client."""
    with rig() as shop:
        token = shop.hold() if known else "x"
        monkeypatch.setattr(http_guard, "_guarded_tool", lambda config, message: None)
        assert internal(shop.send(call()))
        if known:
            assert internal(shop.send(with_token(call(), token)))
        else:
            assert text_of(shop.send(with_token(call(), token))) == REFUSALS["unknown_token"]
        assert shop.shop.ran == []


def test_a_decision_that_makes_no_sense_is_a_refusal(monkeypatch):
    from vetlayer.guard import Decision

    with rig() as shop:
        shop.hold()
        for decision in (
            None,
            Decision("forward"),
            Decision("rewrite", {}, "refused", None, "delete_ticket", b"{}\n"),
            Decision("rewrite", {}, "confirmed", None, "delete_ticket", None),
            Decision("answer"),
            Decision("other"),
        ):
            monkeypatch.setattr(Guard, "decide", lambda guard, message, given=decision: given)
            assert internal(shop.send(call())), decision
        assert shop.shop.ran == []


# Many at once


def together(count: int, work) -> list:
    """What `work` returns in each of `count` threads that start at the same moment."""
    gate, results = threading.Barrier(count), []

    def run() -> None:
        gate.wait(WAIT)
        results.append(work())

    threads = [threading.Thread(target=run) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
    assert len(results) == count
    return results


def test_one_token_on_two_connections_at_once_runs_the_call_at_most_once():
    with rig() as shop:
        for number in range(200):
            message = call({"ticket_id": number})
            confirmed = with_token(message, shop.hold(message))
            together(2, lambda sent=confirmed: send(shop.port, sent).status)
            assert len(shop.shop.ran) <= number + 1
        ran = [message["params"]["arguments"]["ticket_id"] for message in shop.shop.ran]
        assert len(ran) == len(set(ran))


def slow_guard(monkeypatch, started: threading.Semaphore, go: threading.Event) -> list:
    """A guard that waits for `go` on every message with the method `ping`; how many wait."""
    real, waiting = Guard.decide, []

    def decide(guard, message):
        if type(message) is dict and message.get("method") == "ping":
            waiting.append(1)
            started.release()
            go.wait(WAIT)
        return real(guard, message)

    monkeypatch.setattr(Guard, "decide", decide)
    return waiting


@pytest.mark.parametrize("known", [False, True])
def test_a_caller_with_many_slow_calls_takes_one_worker(monkeypatch, known):
    started, go = threading.Semaphore(0), threading.Event()
    waiting = slow_guard(monkeypatch, started, go)
    with rig() as shop:
        if known:
            shop.hold(who=OTHER)
        threads = [
            threading.Thread(target=shop.send, args=(rpc("ping"),), kwargs={"who": OTHER})
            for _ in range(20)
        ]
        for thread in threads:
            thread.start()
        try:
            assert started.acquire(timeout=WAIT)
            for who in (RIDER, SESSION, "Authorization: Bearer rider-3"):
                shop.hold(who=who)
                assert shop.send(rpc("tools/list"), who=who).status == 200
            assert waiting == [1]
        finally:
            go.set()
            for thread in threads:
                thread.join(WAIT)
        assert len(waiting) == 20


def test_a_client_that_leaves_does_not_give_its_turn_away_while_the_decision_runs(monkeypatch):
    started, go = threading.Semaphore(0), threading.Event()
    waiting = slow_guard(monkeypatch, started, go)
    with rig() as shop:
        shop.hold()
        with socket.create_connection(("127.0.0.1", shop.port), timeout=WAIT) as connection:
            connection.sendall(post("/mcp", RIDER, JSON, body=encoded(rpc("ping"))))
            assert started.acquire(timeout=WAIT)
        next_one = threading.Thread(target=shop.send, args=(rpc("ping"),))
        next_one.start()
        try:
            assert not started.acquire(timeout=0.5), "two decisions of one caller ran at once"
            assert waiting == [1]
        finally:
            go.set()
            next_one.join(WAIT)
        assert len(waiting) == 2
        assert [message["method"] for message in shop.shop.others] == ["ping"]


def test_a_client_that_leaves_while_it_waits_for_its_turn_is_not_decided(monkeypatch):
    started, go = threading.Semaphore(0), threading.Event()
    waiting = slow_guard(monkeypatch, started, go)
    with rig() as shop:
        first = threading.Thread(target=shop.send, args=(rpc("ping"),))
        first.start()
        assert started.acquire(timeout=WAIT)
        with socket.create_connection(("127.0.0.1", shop.port), timeout=WAIT) as connection:
            connection.sendall(post("/mcp", RIDER, JSON, body=encoded(rpc("ping"))))
            time.sleep(0.2)
        time.sleep(0.2)
        go.set()
        first.join(WAIT)
        shop.hold()  # its turn comes after that of the client that left
        assert len(waiting) == 1


def test_each_sentence_is_plain_text_with_no_place_for_a_value():
    for sentence in SENTENCES.values():
        assert "{" not in sentence and re.fullmatch(r"[ -~]+", sentence)
        assert sentence.startswith(DONE_NOTHING) and sentence.endswith(".")


CANARY = "canary7f3"


@pytest.mark.parametrize(
    ("message", "headers", "who"),
    [
        (rpc(CANARY, {"a": f"\n{CANARY}"}) | {"__proto__": CANARY}, [], RIDER),
        ({"id": 1, CANARY: CANARY}, [], RIDER),
        ({"jsonrpc": CANARY, "id": 1}, [], RIDER),
        ([rpc(CANARY), CANARY], [], RIDER),
        (rpc("ping", {CANARY: CANARY}), [f"Cookie: method={CANARY}"], RIDER),
        (rpc("ping", {CANARY: CANARY}), [f"Mcp-Method: {CANARY}"], RIDER),
        (rpc("ping", {CANARY: CANARY}), [f"Content-Encoding: {CANARY}"], RIDER),
        (rpc("Tools/Call", {CANARY: CANARY}), [], RIDER),
        (call({"confirm_token": CANARY}), [], RIDER),
        (call({"Confirm_Token": CANARY}), [], RIDER),
        (call({CANARY: CANARY}), [f"Mcp-Param-X: {CANARY}"], RIDER),
        (call({CANARY: CANARY}), [], None),
        (call({CANARY: CANARY}), [f"Mcp-Session-Id: {CANARY}"] * 2, None),
        (call({CANARY: CANARY}, name=f"Delete_Ticket\u200b{CANARY}"), [], RIDER),
        (call(requestState=f"vetlayer-confirm:{CANARY}"), [], RIDER),
    ],
    ids=lambda value: json.dumps(value)[:50],
)
@pytest.mark.parametrize("indent", [None, 1])
@pytest.mark.parametrize("known", [False, True])
def test_no_refusal_quotes_the_request(message, headers, who, indent, known):
    with rig() as shop:
        if known:
            shop.hold()
            shop.upstream.requests.clear()
        answer = shop.send(json.dumps(message, indent=indent).encode(), *headers, who=who)
        assert CANARY.encode() not in answer.body and shop.shop.ran == []
        assert not any(CANARY in value for _, value in answer.headers)
        said = answer.body.decode()
        assert any(
            json.dumps(text)[1:-1] in said for text in (*SENTENCES.values(), *REFUSALS.values())
        )
        assert all(
            seen.body != json.dumps(message, indent=indent).encode()
            for seen in shop.upstream.requests
        )


def test_a_form_is_not_asked_with_a_text_that_is_a_token():
    """A client that declares forms gets no token: `token_of` finds none in its answer."""
    with rig() as shop:
        answer = shop.send(call(_meta=FORMS))
        with pytest.raises((AssertionError, KeyError)):
            token_of(answer)
        assert shop.shop.ran == []


def test_a_message_without_an_object_of_capabilities_gets_the_token():
    with rig() as shop:
        for given in (None, 1, [], {"elicitation": None}, {"elicitation": {"url": {}}}):
            shop.hold(call(_meta={VERSION: "2026-07-28", CAPABILITIES: given}))
        for given in ({CAPABILITIES: FORMS[CAPABILITIES]}, FORMS | {VERSION: 1}):
            shop.hold(call(_meta=given))
        assert shop.shop.ran == []
