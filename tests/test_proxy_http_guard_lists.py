"""The tool list over HTTP with the guard on: what is added to it, what is learned from it, and the
parameter headers a guarded call may have after it."""

import gzip
import itertools
import json
import re

import pytest
from http_guard_support import (
    FORMS,
    JSON,
    NEW,
    OTHER,
    TOOLS,
    call,
    error_of,
    rig,
    rpc,
    text_of,
    tool,
    with_answer,
    with_token,
)
from http_proxy_support import (
    LAST_CHUNK,
    STREAM_HEAD,
    chunk,
    post,
    read_answer,
    reply,
    sent,
)
from http_trail_support import recordings
from proxy_support import wait_until
from test_proxy_http_guard_refusals import MISMATCH, SENTENCES, internal

from vetlayer.guard import GUARDED_TOOL_SENTENCE, REFUSALS, TOKEN_PARAM_SENTENCE
from vetlayer.proxy import http, http_guard, stdio

LIST = rpc("tools/list")


def listed(tools: object = TOOLS, number: object = 1, **more) -> bytes:
    result = {"tools": tools, **more}
    return json.dumps({"jsonrpc": "2.0", "id": number, "result": result}).encode()


def serve(shop, body: bytes, *headers: str) -> None:
    shop.shop.answers["tools/list"] = reply("200 OK", JSON, *headers, body=body)


def stream(shop, *parts: bytes) -> None:
    shop.shop.answers["tools/list"] = STREAM_HEAD + b"".join(map(chunk, parts)) + LAST_CHUNK


def extended(entry: dict) -> dict:
    """The entry of a guarded tool as the client gets it."""
    schema = entry["inputSchema"]
    token = {"type": "string", "description": TOKEN_PARAM_SENTENCE}
    properties = {**schema["properties"], "confirm_token": token}
    text = entry["description"] + " " + GUARDED_TOOL_SENTENCE
    return {**entry, "description": text, "inputSchema": {**schema, "properties": properties}}


GIVEN = [TOOLS[0], extended(TOOLS[1])]


def tools_of(body: bytes) -> list[dict]:
    return json.loads(body)["result"]["tools"]


def test_a_list_has_the_same_limit_as_over_stdio():
    assert http_guard.GuardLimits().list == stdio.MAX_LINE


# The list the client gets


def test_the_entry_of_a_guarded_tool_gets_the_token_parameter():
    with rig() as shop:
        etags = ["ETag: a", "Digest: b", "Content-Digest: c", "Repr-Digest: d", "Content-MD5: e"]
        serve(shop, listed(nextCursor="n"), *etags, "X-Bikeshop: 1")
        answer = shop.send(LIST)
        assert answer.status == 200 and answer.whole
        assert tools_of(answer.body) == GIVEN
        assert json.loads(answer.body)["result"]["nextCursor"] == "n"
        assert answer.all("content-length") == [str(len(answer.body))]
        assert answer.all("content-type") == ["application/json"]
        assert answer.all("x-bikeshop") == ["1"]
        for name in ("etag", "digest", "content-digest", "repr-digest", "content-md5"):
            assert answer.all(name) == [], name


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"",
        listed(number=2),
        listed(number=1.0),
        listed(number="1"),
        listed(tools={}),
        listed([TOOLS[0]]),
        listed()[:-1] + b',"method":"ping"}',
        listed()[:-1] + b',"id":1}',
        b"[" + listed() + b"]",
        json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "x"}}).encode(),
        listed([tool("delete_ticket") | {"inputSchema": {"type": "object", "properties": []}}]),
    ],
)
def test_a_list_that_is_not_read_or_not_changed_is_as_the_server_sent_it(body):
    with rig() as shop:
        serve(shop, body, "ETag: a", "Content-Digest: c")
        answer = shop.send(LIST)
        assert (answer.status, answer.body, answer.whole) == (200, body, True)
        assert answer.all("etag") == ["a"] and answer.all("content-digest") == ["c"]
        assert answer.all("content-length") == [str(len(body))]
        shop.hold()


def test_a_compressed_list_is_as_the_server_sent_it_and_the_tool_is_held():
    with rig() as shop:
        packed = gzip.compress(listed(), mtime=0)
        serve(shop, packed, "Content-Encoding: gzip")
        answer = shop.send(LIST)
        assert (answer.body, answer.all("content-encoding")) == (packed, ["gzip"])
        shop.hold()


def test_a_list_that_only_says_it_is_compressed_is_as_the_server_sent_it():
    with rig() as shop:
        serve(shop, listed(), "Content-Encoding: gzip")
        answer = shop.send(LIST)
        assert (answer.body, answer.all("content-encoding")) == (listed(), ["gzip"])
        shop.hold()


@pytest.mark.parametrize("status", ["404 Not Found", "500 Internal Server Error"])
def test_a_list_with_a_status_that_is_no_success_is_as_the_server_sent_it(status):
    with rig() as shop:
        shop.shop.answers["tools/list"] = reply(status, JSON, body=listed())
        answer = shop.send(LIST)
        assert (answer.status, answer.body) == (int(status[:3]), listed())


@pytest.mark.parametrize("over", [0, 1])
def test_a_list_over_the_limit_is_as_the_server_sent_it(over):
    body = listed()
    with rig(limits={"list": len(body) - over}) as shop:
        serve(shop, body)
        answer = shop.send(LIST)
        assert answer.whole
        assert (answer.body == body) == bool(over)
        # In a stream, the parts after the limit go on as they come.
        event = b"data: " + body + b"\n\n"
        shop.guard.limits = http_guard.GuardLimits(list=len(event) - over)
        stream(shop, event[:20], event[20:], b": more\n\n")
        answer = shop.send(LIST)
        assert answer.whole and answer.body.endswith(b": more\n\n")
        assert (answer.body == event + b": more\n\n") == bool(over)


def test_a_list_that_breaks_off_breaks_off_for_the_client_too():
    with rig() as shop:
        body = listed()
        head = f"HTTP/1.1 200 OK\r\n{JSON}\r\nContent-Length: {len(body) + 9}\r\n\r\n".encode()
        shop.shop.answers["tools/list"] = head + body
        answer = shop.send(LIST)
        assert (answer.status, answer.body, answer.whole) == (200, body, False)
        # A stream has no length that would tell.
        shop.shop.answers["tools/list"] = STREAM_HEAD + chunk(b": hello\n\n")
        answer = shop.send(LIST)
        assert (answer.status, answer.body, answer.whole) == (200, b": hello\n\n", False)


def test_a_client_that_takes_forms_gets_the_list_as_the_server_sent_it():
    with rig() as shop:
        serve(shop, listed(), "ETag: a")
        answer = shop.send(rpc("tools/list", {"_meta": FORMS}))
        assert answer.body == listed() and answer.all("etag") == ["a"]
        body = listed([tool("delete_ticket", confirm_token={})])
        serve(shop, body, "ETag: a")
        answer = shop.send(rpc("tools/list", {"_meta": FORMS}))
        assert answer.body == body and answer.all("etag") == ["a"]
        # But it was read.
        assert text_of(shop.send(call(_meta=FORMS))) == REFUSALS["token_param_taken"]


def test_a_new_client_without_forms_gets_the_token_parameter():
    with rig() as shop:
        assert tools_of(shop.send(rpc("tools/list", {"_meta": NEW})).body) == GIVEN


# In an event stream

NOTICE = b'{"jsonrpc":"2.0","method":"notifications/progress","params":{}}'


@pytest.mark.parametrize("end", [b"\n", b"\r\n", b"\r"])
@pytest.mark.parametrize("cut", [1, 7, 10_000])
def test_only_the_event_with_the_answer_changes(end, cut):
    before = b"\xef\xbb\xbf: hello" + end + b"id: 1" + end + b"data:" + end + end
    before += b"event: message" + end + b"data: " + NOTICE + end + end
    before += b"event: other" + end + b"data: " + listed() + end + end
    body = json.dumps(json.loads(listed()), indent=1).encode()
    lines = [b"data:" + line for line in body.split(b"\n")]
    odd = b"id: 2" + end + lines[0] + end + b"retry: 9" + end + end.join(lines[1:]) + end + end
    after = b"data: " + listed() + end + end + b"data: " + NOTICE + end + end
    whole = before + odd + after
    with rig() as shop:
        stream(shop, *(whole[at : at + cut] for at in range(0, len(whole), cut)))
        answer = shop.send(LIST)
    assert answer.whole and answer.all("content-type") == ["text/event-stream"]
    assert answer.body.startswith(before + b"id: 2" + end + b"data: ")
    changed = answer.body.removeprefix(before + b"id: 2" + end + b"data: ")
    data, rest = changed.split(end, 1)
    assert tools_of(data) == GIVEN
    # A comment stands for each further line of data, so that the line ends stay as they were.
    assert rest == b"retry: 9" + end + (b":" + end) * (len(lines) - 1) + end + after


def events_of(body: bytes) -> list[bytes]:
    """The data of each event, read as the standard says: a line ends at CR LF, LF or CR."""
    found, data = [], []
    for line in re.split(rb"\r\n|\n|\r", body)[:-1]:
        name, _, value = line.partition(b":")
        if name == b"data":
            data.append(value.removeprefix(b" "))
        elif not line:
            found += [b"\n".join(data)] if data else []
            data = []
    return found


@pytest.mark.parametrize("ends", list(itertools.product([b"\n", b"\r", b"\r\n"], repeat=4)))
def test_a_stream_with_mixed_line_ends_keeps_its_events(ends):
    """A line that is left out must not join the CR before it to the LF after it."""
    first, second, third, blank = ends
    body = listed()
    cut = body.index(b",") + 1
    odd = b"data: " + body[:cut] + first + b"data: " + body[cut:] + second
    odd += b"data: " + third + blank
    after = b"data: " + NOTICE + b"\n\n"
    # A CR and then an LF are one line end, so here the server itself has sent no blank line.
    if third + blank == b"\r\n":
        odd += b"\n"
    assert len(events_of(odd + after)) == 2
    with rig() as shop:
        stream(shop, odd + after)
        answer = shop.send(LIST)
    changed, notice = events_of(answer.body)
    assert tools_of(changed) == GIVEN and notice == NOTICE


def test_an_answer_that_is_the_first_line_of_a_stream():
    with rig() as shop:
        stream(shop, b"\xef\xbb\xbfdata: " + listed() + b"\n\n")
        body = shop.send(LIST).body
        assert body.startswith(b"\xef\xbb\xbfdata: ") and body.endswith(b"\n\n")
        assert tools_of(body[len(b"\xef\xbb\xbfdata: ") :]) == GIVEN


@pytest.mark.parametrize(
    "parts", [[b"data: " + NOTICE + b"\n\n"], [], [b"data: " + listed()], [b"data: x\n\n"]]
)
def test_a_stream_without_the_answer_is_as_the_server_sent_it(parts):
    with rig() as shop:
        stream(shop, *parts)
        answer = shop.send(LIST)
        assert (answer.body, answer.whole) == (b"".join(parts), True)


def test_a_stream_that_stays_open_after_the_answer_does_not_keep_the_list():
    from http_proxy_support import closed_by_peer

    with rig() as shop:

        def stays(seen, connection):
            connection.sendall(STREAM_HEAD + chunk(b"data: " + listed() + b"\n\n"))
            closed_by_peer(connection)

        shop.shop.answers["tools/list"] = stays
        with sent(shop.port, post("/mcp", JSON, body=json.dumps(LIST).encode())) as connection:
            got = b""
            while b"\n\n" not in got.partition(b"\r\n\r\n")[2]:
                got += connection.recv(65536)
            assert GUARDED_TOOL_SENTENCE.encode() in got


def test_a_stream_with_a_length_gets_none_when_it_changes_and_goes_on():
    with rig() as shop:
        body = b"data: " + listed() + b"\n\n"
        shop.shop.answers["tools/list"] = reply(
            "200 OK", "Content-Type: text/event-stream", body=body
        )
        with sent(shop.port, post("/mcp", JSON, body=json.dumps(LIST).encode())) as connection:
            answer = read_answer(connection, "POST")
        assert answer.whole and tools_of(answer.body.removeprefix(b"data: ")) == GIVEN


# What is learned


def test_a_tool_with_the_token_parameter_is_refused_for_every_caller_from_then_on():
    with rig() as shop:
        token, state = shop.hold(), shop.ask()
        serve(shop, listed([tool("delete_ticket", Confirm_Token={})]))
        shop.send(LIST, who=None)
        serve(shop, listed())
        shop.send(LIST, who=None)
        for message, who in (
            (call(), OTHER),
            (call(_meta=FORMS), OTHER),
            (with_token(call(), token), None),
            (with_answer(call(_meta=FORMS), state), None),
        ):
            given = {} if who is None else {"who": who}
            assert text_of(shop.send(message, **given)) == REFUSALS["token_param_taken"]
        assert shop.shop.ran == []


@pytest.mark.parametrize("break_it", ["parse_message", "names_token_param"])
def test_a_fault_while_a_list_is_read_gives_the_servers_own(monkeypatch, break_it):
    with rig() as shop:
        real = getattr(http_guard, break_it)

        def fail(given, *args, **options):
            if break_it == "parse_message" and b"result" not in given:
                return real(given, *args, **options)
            raise RuntimeError("zq")

        monkeypatch.setattr(http_guard, break_it, fail)
        assert shop.send(LIST).body == listed_as_the_shop_does()
        assert shop.shop.ran == []


def listed_as_the_shop_does() -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"tools": TOOLS}}).encode()


def test_a_guarded_name_that_is_not_listed_is_said_once_after_the_whole_list():
    with rig(tools=("delete_ticket", "delete_tickets")) as shop:
        serve(shop, listed([TOOLS[0]], nextCursor="n"))
        shop.send(LIST)
        assert shop.said == []
        serve(shop, listed([TOOLS[1]]))
        shop.send(rpc("tools/list", {"cursor": "n"}))
        wait_until(lambda: shop.said)
        assert shop.said == ["guarded_not_listed"]
        for _ in range(2):
            shop.send(LIST)
        assert shop.said == ["guarded_not_listed"]


def test_the_sentence_waits_for_somebody_to_read_stderr():
    with rig(tools=("delete_tickets",)) as shop:
        said, full = [], [True]
        shop.guard._say = lambda key: said.append(key) or not full[0]
        for times in (1, 2, 3):
            full[0] = times < 3
            shop.send(LIST)
            # The client has its list before the sentence is said.
            wait_until(lambda times=times: len(said) == times)
        shop.send(LIST)
        assert said == ["guarded_not_listed"] * 3


def test_nothing_is_said_when_every_guarded_name_is_listed():
    with rig() as shop:
        shop.send(LIST)
        assert shop.said == []


def test_the_sentence_is_the_one_of_stdio():
    assert http.DIAGNOSTICS["guarded_not_listed"] == stdio.DIAGNOSTICS["guarded_not_listed"]


def test_the_servers_own_list_is_recorded(tmp_path):
    with rig(tmp_path) as shop:
        assert tools_of(shop.send(LIST).body) == GIVEN
        stream(shop, b"data: " + listed() + b"\n\n")
        shop.send(LIST)
    text = b"".join(path.read_bytes() for path in tmp_path.rglob("*.jsonl"))
    kinds = [event["kind"] for events in recordings(tmp_path) for event in events]
    assert kinds.count("response") == 2 and b"get_ticket" in text
    assert b"confirm_token" not in text


# The parameter headers

SCHEMA = {
    "type": "object",
    "properties": {
        "ticket_id": {"type": "integer", "x-mcp-header": "Ticket"},
        "note": {"type": "string", "x-mcp-header": "Note"},
        "force": {"type": "boolean", "x-mcp-header": "Force"},
        "where": {
            "type": "object",
            "properties": {"shop": {"type": "string", "x-mcp-header": "shop_name"}},
        },
        "plain": {"type": "string"},
        "key": {"type": "string", "x-mcp-header": "Key"},
    },
}
MARKED = {"name": "delete_ticket", "description": "Delete.", "inputSchema": SCHEMA}
FULL = {"ticket_id": 7, "note": "caf\u00e9", "force": True, "where": {"shop": "north"}}
FITTING = [
    "Mcp-Param-Ticket: 7",
    "mcp-param-note: =?base64?Y2Fmw6k=?=",
    "MCP-PARAM-FORCE: true",
    "Mcp-Param-Shop_Name: north",
]


def test_parameter_headers_that_fit_go_on_with_the_confirmed_call():
    with rig() as shop:
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        token = shop.hold(call(FULL), *FITTING)
        assert shop.send(with_token(call(FULL), token), *FITTING).status == 200
        (seen,) = shop.shop.calls
        assert seen.all("mcp-param-ticket") == ["7"]
        assert seen.all("mcp-param-note") == ["=?base64?Y2Fmw6k=?="]
        assert seen.all("mcp-param-shop_name") == ["north"]


@pytest.mark.parametrize(
    "headers",
    [
        ["Mcp-Param-Ticket: 8"],
        ["Mcp-Param-Ticket: 7.0"],
        ["Mcp-Param-Ticket: 07"],
        ["Mcp-Param-Ticket:"],
        ["Mcp-Param-Ticket: =?base64?Nw==?="],
        ["Mcp-Param-Ticket: 7", "mcp-param-TICKET: 7"],
        ["Mcp-Param-Ticket: 7", "Mcp-Param-Ticket: 8"],
        ["Mcp-Param-Note: caf\u00e9"],
        ["Mcp-Param-Note: =?base64?!?="],
        ["Mcp-Param-Force: True"],
        ["Mcp-Param-Force: 1"],
        ["Mcp-Param-Plain: x"],
        ["Mcp-Param-ticket_id: 7"],
        ["Mcp-Param-Shop-Name: north"],
        ["Mcp-Param-Key: x"],
        ["Mcp-Param-Confirm_Token: x"],
        ["Mcp-Param-: 7"],
    ],
)
def test_a_parameter_header_that_does_not_fit_is_refused(headers):
    with rig() as shop:
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        said = error_of(shop.send(call(FULL), *headers))
        assert said == (1, MISMATCH, SENTENCES["headers"])
        assert shop.shop.questions == shop.shop.ran == []


@pytest.mark.parametrize(
    "entry",
    [
        tool("delete_ticket"),
        {"name": "delete_ticket"},
        {**MARKED, "inputSchema": {**SCHEMA, "anyOf": [{"x-mcp-header": "Other"}]}},
        {**MARKED, "name": "delete_tickets"},
    ],
)
def test_a_schema_that_declares_no_header_or_wrong_ones_lets_none_pass(entry):
    with rig() as shop:
        serve(shop, listed([entry]))
        shop.send(LIST)
        assert error_of(shop.send(call(), "Mcp-Param-Ticket: 7"))[1] == MISMATCH


def test_the_last_list_is_the_one_that_counts():
    with rig() as shop:
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        shop.hold(call(), "Mcp-Param-Ticket: 7")
        serve(shop, listed([TOOLS[0]]))  # another page says nothing about the tool
        shop.send(LIST)
        shop.hold(call(), "Mcp-Param-Ticket: 7")
        serve(shop, listed())
        shop.send(LIST)
        assert error_of(shop.send(call(), "Mcp-Param-Ticket: 7"))[1] == MISMATCH


def test_the_headers_of_a_tool_that_is_not_guarded_are_the_servers_business():
    with rig(tools=("post_tickets",)) as shop:
        assert shop.send(call(), "Mcp-Param-Ticket: 8", "Mcp-Param-Ticket: 9").status == 200


# The idempotency argument

KEYED = {"idempotency": {"delete_ticket": "key"}}


@pytest.mark.parametrize("way", ["token", "form"])
def test_the_argument_the_guard_adds_gets_its_header(way):
    with rig(config=KEYED) as shop:
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        if way == "token":
            shop.send(with_token(call(), shop.hold()), "Mcp-Param-Ticket: 7")
        else:
            message = call(_meta=FORMS)
            shop.send(with_answer(message, shop.ask()), "Mcp-Param-Ticket: 7")
        (seen,) = shop.shop.calls
        key = json.loads(seen.body)["params"]["arguments"]["key"]
        assert len(key) == 32 and seen.all("mcp-param-key") == [key]
        assert seen.all("mcp-param-ticket") == ["7"]


def test_an_argument_of_the_client_or_without_a_header_adds_none():
    with rig(config=KEYED) as shop:
        shop.send(with_token(call(), shop.hold()))  # no list was seen
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        for given in ("mine", None):
            message = call({"ticket_id": 7, "key": given})
            shop.send(with_token(message, shop.hold(message)))
        serve(shop, listed())
        shop.send(LIST)
        shop.send(with_token(call(), shop.hold()))
        keys = [json.loads(seen.body)["params"]["arguments"]["key"] for seen in shop.shop.calls]
        assert keys[1:3] == ["mine", None] and len(keys[0]) == len(keys[3]) == 32
        assert [seen.all("mcp-param-key") for seen in shop.shop.calls] == [[]] * 4


def test_a_fault_while_a_header_is_compared_is_a_refusal(monkeypatch):
    def fail(*args):
        raise RuntimeError("zq")

    with rig() as shop:
        serve(shop, listed([MARKED]))
        shop.send(LIST)
        monkeypatch.setattr(http_guard, "mcp_param_headers", fail)
        assert internal(shop.send(call(), "Mcp-Param-Ticket: 7"))
        assert shop.shop.ran == []
