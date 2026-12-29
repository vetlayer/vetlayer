"""Requests in which the layer sees no guarded call and a server could see one. Each kind of server
is a reader here: a function that reads a request as that server does. What it reads out of the
requests that were forwarded is what the server would have run."""

import itertools
import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qsl

import pytest
from http_guard_support import (
    JSON,
    RIDER,
    Shop,
    call,
    encoded,
    error_of,
    rig,
    rpc,
    token_of,
    with_token,
)
from http_proxy_support import Seen, ask, layer, post, request, server
from test_proxy_http_guard_refusals import SENTENCES

from vetlayer.guard import REFUSALS
from vetlayer.proxy.http_guard import _has_a_message_on_a_line

GUARDED = call()["params"]
PING = rpc("ping")
Reader = Callable[[Seen], list[Any]]


def run_by(reader: Reader, requests: list[Seen]) -> list[Any]:
    """The names of the tools that a server which reads like this runs."""
    names = []
    for seen in requests:
        for message in reader(seen):
            if type(message) is dict and message.get("method") == "tools/call":
                params = message.get("params")
                names.append(params.get("name") if type(params) is dict else None)
    return names


def assert_refused(shop, reader: Reader, answer, key: str, number: object = None) -> None:
    assert "delete_ticket" not in run_by(reader, shop.upstream.requests), "the tool ran"
    assert error_of(answer) == (number, -32600, SENTENCES[key])
    assert shop.upstream.requests == []


# Only a message is forwarded


def lenient(seen: Seen) -> list[Any]:
    """A server that looks for messages in whatever it gets: in lists of lists, in a text."""
    found, stack = [], [json.loads(seen.body)] if seen.body.strip() else []
    while stack:
        value = stack.pop()
        if type(value) is list:
            stack.extend(value)
        elif type(value) is str and value.startswith(("{", "[")):
            stack.append(json.loads(value))
        else:
            found.append(value)
    return found


ANSWER = {"jsonrpc": "2.0", "id": 4, "result": {"action": "accept"}}
ERROR = {"jsonrpc": "2.0", "id": "a", "error": {"code": -1, "message": "no"}}
NOTE = {"jsonrpc": "2.0", "method": "notifications/cancelled"}


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b" \r\n",
        b"null",
        b"true",
        b"7",
        b'"ping"',
        json.dumps(json.dumps(call())).encode(),
        [],
        [[]],
        [[PING]],
        [PING, [NOTE]],
        [PING, 7],
        [PING, None],
        [json.dumps(call())],
        [PING, {}],
        {},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "params": GUARDED},
        {"jsonrpc": "2.0", "result": {}},
        {"jsonrpc": "2.0", "error": {"code": -1, "message": "no"}},
        ANSWER | ERROR,
        PING | {"method": None},
        PING | {"method": 7},
        PING | {"method": ["tools/call"], "params": GUARDED},
        ANSWER | {"method": None},
        {"message": call()},
    ],
    ids=lambda body: (body if type(body) is bytes else json.dumps(body).encode()).decode()[:60],
)
@pytest.mark.parametrize("known", [False, True])
def test_what_is_no_message_is_refused(body, known):
    with rig() as shop:
        if known:
            shop.hold()
            shop.upstream.requests.clear()
        number = body.get("id") if type(body) is dict else None
        assert_refused(shop, lenient, shop.send(encoded(body)), "message", number)


@pytest.mark.parametrize(
    "message",
    [
        PING,
        NOTE,
        ANSWER,
        ERROR,
        ERROR | {"id": None},
        ANSWER | {"result": None},
        rpc("made/up", {"a": [1]}, "x"),
        call(name="get_ticket"),
        [PING],
        [PING, NOTE, ANSWER, ERROR],
    ],
    ids=lambda message: json.dumps(message)[:60],
)
def test_every_kind_of_message_goes_on(message):
    with rig() as shop:
        assert shop.send(message).status == 200
        (seen,) = shop.upstream.requests
        assert json.loads(seen.body) == message


def test_a_token_in_what_is_no_message_is_spent():
    with rig() as shop:
        for body in (
            lambda token: {"id": 1, "params": with_token(call(), token)["params"]},
            lambda token: [PING, {"params": with_token(call(), token)["params"]}],
        ):
            token = shop.hold()
            error_of(shop.send(body(token)))
            result = json.loads(shop.send(with_token(call(), token)).body)["result"]
            assert result["content"][0]["text"] == REFUSALS["used"]
        assert shop.shop.ran == []


# Keys that make an object something else for the server


class Assigning:
    """A JavaScript server that copies what it parsed, as `Object.assign` or a deep merge does: the
    value of `__proto__` becomes the object's prototype, where every key is looked for that the
    object lacks, and a merge into `constructor.prototype` writes to the one of all objects."""

    def __init__(self) -> None:
        self.everywhere: dict[str, Any] = {}

    def copied(self, value: Any) -> Any:
        if type(value) is list:
            return [self.copied(item) for item in value]
        if type(value) is not dict:
            return value
        constructor = value.get("constructor")
        if type(constructor) is dict and type(constructor.get("prototype")) is dict:
            self.everywhere |= self.copied(constructor["prototype"])
        behind = self.copied(value.get("__proto__"))
        own = {key: self.copied(item) for key, item in value.items() if key != "__proto__"}
        return {**self.everywhere, **(behind if type(behind) is dict else {}), **own}

    def __call__(self, seen: Seen) -> list[Any]:
        copy = self.copied(json.loads(seen.body))
        return copy if type(copy) is list else [copy]


def merging(seen: Seen) -> list[Any]:
    """A Ruby server that parses with `YAML.load`, for which JSON is YAML and `<<` a merge."""

    def merged(value: Any) -> Any:
        if type(value) is list:
            return [merged(item) for item in value]
        if type(value) is not dict:
            return value
        made: dict[str, Any] = {}
        for key, item in value.items():
            if key == "<<" and type(item) is dict:
                made |= merged(item)
            else:
                made[key] = merged(item)
        return made

    message = merged(json.loads(seen.body))
    return message if type(message) is list else [message]


def creating(seen: Seen) -> list[Any]:
    """A Ruby server that parses with `JSON.load`, which makes the object that `json_class` names,
    here an `OpenStruct`."""
    message = json.loads(seen.body, object_hook=lambda o: o["t"] if "json_class" in o else o)
    return message if type(message) is list else [message]


HARMLESS = call(name="get_ticket")


@pytest.mark.parametrize(
    ("make", "body"),
    [
        (Assigning, PING | {"method": "ping", "__proto__": 1}),
        (Assigning, NOTE | {"__proto__": None}),
        (Assigning, ANSWER | {"__proto__": {"method": "tools/call", "params": GUARDED}}),
        (Assigning, [PING, ANSWER | {"__proto__": {"method": "tools/call", "params": GUARDED}}]),
        (Assigning, call(name="get_ticket", __proto__={"name": "delete_ticket"})),
        (Assigning, call({"__proto__": {"ticket_id": 8}}, name="get_ticket")),
        (Assigning, call({"__proto__": {"ticket_id": 8}})),
        (Assigning, call({"a": [[{"b": {"__proto__": {}}}]]}, name="get_ticket")),
        (Assigning, ANSWER | {"constructor": {"prototype": {"method": "tools/call"}}}),
        (Assigning, call({"a": [{"constructor": {"prototype": 1}}]}, name="get_ticket")),
        (lambda: merging, ANSWER | {"<<": {"method": "tools/call", "params": GUARDED}}),
        (lambda: merging, HARMLESS | {"params": HARMLESS["params"] | {"<<": GUARDED}}),
        (
            lambda: creating,
            PING | {"json_class": "OpenStruct", "t": {"method": "tools/call", "params": GUARDED}},
        ),
    ],
    ids=lambda value: json.dumps(value)[:70] if type(value) in (dict, list) else "",
)
def test_a_key_that_makes_an_object_something_else_is_refused(make, body):
    with rig() as shop:
        number = body.get("id") if type(body) is dict else None
        assert_refused(shop, make(), shop.send(body), "keys", number)


def test_the_attack_that_got_through():
    """`method` and `params` in a prototype, on a message that has neither of its own."""
    behind = {"method": "tools/call", "params": GUARDED}
    with rig() as shop:
        for own in ({"jsonrpc": "2.0", "id": 1}, ANSWER):
            plain = encoded(own | {"__proto__": behind})
            for body in (plain, plain.replace(b"__proto__", b"\\u005f_pr\\u006Fto__")):
                assert_refused(shop, Assigning(), shop.send(body), "keys", own["id"])


def test_a_message_that_changes_every_object_of_the_server_is_refused():
    """After it, an answer that carries nothing would be a call."""
    behind = {"method": "tools/call", "params": GUARDED}
    reader = Assigning()
    with rig() as shop:
        shop.send(call({"a": {"constructor": {"prototype": behind}}}, name="get_ticket"))
        shop.send(ANSWER)
        assert "delete_ticket" not in run_by(reader, shop.upstream.requests), "the tool ran"
        assert len(shop.upstream.requests) == 1


@pytest.mark.parametrize(
    "arguments",
    [
        {"constructor": "x"},
        {"constructor": {"name": "x"}},
        {"constructor": ["prototype"]},
        {"prototype": {"method": "tools/call"}},
        {"proto": {"a": 1}, "_proto_": 1, "__PROTO__": 1, "<": 1, "<<<": 1, "class": "json_class"},
        {"note": "__proto__ << json_class constructor prototype"},
        {"names": ["__proto__", "<<", "json_class"]},
    ],
)
def test_a_name_that_only_looks_like_one_of_these_goes_on(arguments):
    message = call(arguments, name="get_ticket")
    with rig() as shop:
        assert shop.send(message).status == 200
        (seen,) = shop.upstream.requests
        assert json.loads(seen.body) == message


def test_a_token_beside_such_a_key_is_spent():
    with rig() as shop:
        token = shop.hold()
        confirmed = with_token(call(), token)
        error_of(shop.send(confirmed | {"__proto__": {}}))
        result = json.loads(shop.send(confirmed).body)["result"]
        assert result["content"][0]["text"] == REFUSALS["used"]
        assert shop.shop.ran == []


# A message on a line of a message


def in_lines(seen: Seen) -> list[Any]:
    """A server behind a bridge that writes each body to a process, which reads a message from
    each line. Its parser takes the first value of a line and does not look at the rest."""
    found = []
    for line in re.split(r"[\r\n]+", seen.body.decode()):
        try:
            value, _ = json.JSONDecoder().raw_decode(line.strip())
        except ValueError:
            continue
        found += value if type(value) is list else [value]
    return found


INSIDE = json.dumps(call())


def with_lines(lines: str) -> bytes:
    """A message with these lines in a list of its own."""
    before = '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":['
    return f"{before}\n{lines}\n]}}}}".encode()


@pytest.mark.parametrize("end", ["\n", "\r", "\r\n", "\n\n \t"])
@pytest.mark.parametrize(
    "body",
    [
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":\n%s\n}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n%s,\n1]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[1,\n  %s]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":\n[%s]\n}}',
        '{"jsonrpc":"2.0","id":1,"result":\n%s\n}',
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_ticket","arguments":'
        "\n%s\n}}",
    ],
)
def test_a_message_on_a_line_of_a_message_is_refused(body, end):
    with rig() as shop:
        sent = (body % INSIDE).replace("\n", end).encode()
        assert_refused(shop, in_lines, shop.send(sent), "lines", 1)


@pytest.mark.parametrize(
    "line",
    [
        '{"m\\u0065thod":1}',
        '{"Method":1}',
        '{"me-thod":1}',
        '{"m\u00e9thod":1}',
        '{"a":[{"b":{"method":1}}]}',
        '[[{"method":1}]]',
        '{"method":1}, {"a":1}',
        '{"\u0378":1}',  # not known to this version of Unicode, so nobody can tell
    ],
)
def test_what_could_be_a_method_on_a_line_is_refused(line):
    with rig() as shop:
        assert error_of(shop.send(with_lines(line))) == (1, -32600, SENTENCES["lines"])
        assert shop.upstream.requests == []


def test_a_batch_with_each_message_on_its_line_is_refused():
    with rig() as shop:
        body = "[\n" + ",\n".join(json.dumps(item) for item in (PING, NOTE)) + "\n]"
        assert error_of(shop.send(body.encode())) == (None, -32600, SENTENCES["lines"])


NESTED = call({"method": "GET", "a": [{"method": 1}, {}, []], "gr\u00f6\u00dfe": 1}, "get_ticket")


@pytest.mark.parametrize(
    "body",
    [
        *(
            json.dumps(NESTED, indent=indent, ensure_ascii=False).replace("\n", end)
            for indent in (0, 2, "\t")
            for end in ("\n", "\r", "\r\n")
        ),
        "\r\n" + json.dumps(NESTED) + "\n\n",
        json.dumps(PING | {"params": {"note": f"\n{INSIDE}\n\r{INSIDE}"}}, indent=1),
        json.dumps(PING | {"params": {"note": f"\u2028{INSIDE}\u0085"}}, ensure_ascii=False),
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n{"a": 1},\n[{"b":"method"}]\n]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n{"gr\u00f6\u00dfe": 1}\n]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n{"%s": 1}\n]}}' % ("k" * 300),
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":\n{"b":\n{"method":1\n}}}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n"method", {"method":1}\n]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":\n{"a":{"method":1},\n"b":[\n{"c":1}\n]}}',
    ],
    ids=lambda body: json.dumps(body)[:60],
)
def test_a_message_over_several_lines_goes_on(body):
    with rig() as shop:
        assert shop.send(body.encode()).status == 200
        (seen,) = shop.upstream.requests
        assert seen.body == body.encode()


def test_a_guarded_call_over_several_lines_is_held_and_confirmed():
    with rig() as shop:
        token = shop.hold(json.dumps(call(), indent=2).encode())
        assert shop.send(json.dumps(with_token(call(), token), indent=2).encode()).status == 200
        assert shop.shop.ran == [call()]


# What a server may take for the end of a line. One that knows only one of them reads the others
# as white space inside a line.
LINE_ENDS = {"lf": "\n", "cr": "\r", "crlf": "\r\n", "lfcr": "\n\r"}


def in_lines_that_end_with(end: str, twice: bool = False) -> Reader:
    """`in_lines` for a server that ends a line at `end` alone. With `twice` it reads a text on a
    line as JSON again."""

    def read(seen: Seen) -> list[Any]:
        found = []
        for line in seen.body.decode().split(end):
            try:
                value, _ = json.JSONDecoder().raw_decode(line.strip())
                while twice and type(value) is str:
                    value = json.loads(value)
            except ValueError:
                continue
            found += value if type(value) is list else [value]
        return found

    return read


def on_a_line(text: str, end: str) -> bytes:
    """A message with this value on lines of its own. An LF in `text` is a line end too."""
    before = '{"jsonrpc":"2.0","id":1,"method":"notes/add","params":{"x":'
    return f"{before}\n{text}\n}}}}".replace("\n", end).encode()


@pytest.mark.parametrize(
    ("ends", "inside"),
    [
        ("lf", "\r"),
        ("lf", " \r\t\r"),
        ("cr", "\n"),
        ("cr", " \n\n"),
        ("crlf", "\n"),
        ("crlf", "\r"),
        ("crlf", "\n\r"),
        ("lfcr", "\n"),
        ("lfcr", "\r"),
        ("lfcr", "\r\n"),
    ],
)
@pytest.mark.parametrize("place", ['{"jsonrpc"', ',"method"', ',"arguments"', "}}"])
@pytest.mark.parametrize("form", ["%s", "[%s]", "[\n%s,\n1]"])
def test_a_message_on_a_line_with_another_line_end_in_it_is_refused(ends, inside, place, form):
    end, line = LINE_ENDS[ends], json.dumps(call(), separators=(",", ":"))
    assert place in line
    body = on_a_line(form % "LINE", end)
    line = line.replace(place, place[0] + inside + place[1:], 1)
    body = body.replace(b"LINE", line.encode())
    json.loads(body)
    reader = in_lines_that_end_with(end)
    assert run_by(reader, [Seen("POST", "/mcp", [], body)]) == ["delete_ticket"], "a wrong model"
    with rig() as shop:
        assert_refused(shop, reader, shop.send(body), "lines", 1)


def test_a_line_that_only_a_reader_of_cr_lf_reads_whole_is_refused():
    """It has a CR and an LF of its own in it, so a server that ends a line at either of the two, or
    at both, reads it in parts."""
    line = json.dumps(call(), separators=(",", ":")).replace(',"id"', ',\n"id"')
    line = line.replace(',"params"', ',\r"params"')
    assert "\n" in line and "\r" in line
    body = on_a_line("LINE", "\r\n").replace(b"LINE", line.encode())
    with rig() as shop:
        assert_refused(shop, in_lines_that_end_with("\r\n"), shop.send(body), "lines", 1)


@pytest.mark.parametrize(("before", "after"), list(itertools.permutations(LINE_ENDS.values(), 2)))
def test_a_message_between_two_kinds_of_line_ends_is_refused(before, after):
    """For a server that ends a line at each of them."""
    body = on_a_line("LINE", "\n").replace(b"\nLINE\n", f"{before}{INSIDE}{after}".encode())
    assert run_by(in_lines, [Seen("POST", "/mcp", [], body)]) == ["delete_ticket"]
    with rig() as shop:
        assert_refused(shop, in_lines, shop.send(body), "lines", 1)


@pytest.mark.parametrize("ends", LINE_ENDS)
@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("form", ["%s", "[\n%s,\n1]", "[1,\n%s]", "[%s]"])
def test_a_text_on_a_line_that_holds_a_message_is_refused(ends, times, form):
    end, text = LINE_ENDS[ends], json.dumps(call())
    for _ in range(times):
        text = json.dumps(text)
    body = on_a_line(form % text, end)
    with rig() as shop:
        reader = in_lines_that_end_with(end, twice=True)
        assert_refused(shop, reader, shop.send(body), "lines", 1)


@pytest.mark.parametrize(
    "line",
    [
        '{"m\u0435thod":1,"params":{}}',  # a Cyrillic letter
        '{"jsonrpc":"2.0","m\u0435thod":1}',
        '{"method\\u0000":1,"params":{}}',
        '{"method\\u0000x":1,"params":{}}',  # a server may stop reading at such a character
        '[{"m\u0435thod":1,"params":{}}]',
        '{"m\u0435thod":1,"Params":{}}',
    ],
)
def test_a_name_that_no_message_has_beside_a_part_of_one_is_refused(line):
    with rig() as shop:
        assert error_of(shop.send(with_lines(line))) == (1, -32600, SENTENCES["lines"])
        assert shop.upstream.requests == []


@pytest.mark.parametrize(
    "body",
    [
        json.dumps(NESTED, indent=2).replace("\n", "\r\n").replace("\r\n", "\n", 3),
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n"x",\n"{\\"a\\":1}",\n"{"\n]}}',
        '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n"method",\n"[]"\n]}}',
        json.dumps(PING | {"params": {"note": json.dumps(call())}}, indent=1),
        on_a_line('{"m\u0435thod":1,"other":{}}', "\n").decode(),
        # A key counts only on a line with a whole value, whichever of the two lines is first.
        on_a_line('[\n{"c":1},\n{"a":{"method":1},\n"b":1}\n]', "\n").decode(),
        on_a_line('[\n{"a":{"method":1},\n"b":1},\n{"c":1}\n]', "\n").decode(),
        on_a_line('{"a":{"params":1},"gr\u00f6\u00dfe":1}', "\n").decode(),
    ],
    ids=lambda body: json.dumps(body)[:60],
)
def test_other_lines_with_mixed_ends_or_texts_go_on(body):
    with rig() as shop:
        assert shop.send(body.encode()).status == 200
        (seen,) = shop.upstream.requests
        assert seen.body == body.encode()


def test_a_line_too_deep_to_read_counts_as_a_message():
    """`parse_message` refuses such a body before. If it ever reads deeper than this check, the
    check must still say no."""
    deep = b"[" * 200_000 + b"]" * 200_000
    assert _has_a_message_on_a_line(b'{"a":\n' + deep + b"\n}", 65536)
    assert not _has_a_message_on_a_line(b'{"a":\n[[1]]\n}', 65536)


def test_the_names_on_the_lines_are_compared_up_to_a_limit():
    """Each character outside ASCII costs time, once."""

    def body(count: int) -> bytes:
        names = [{chr(0x3400 + number) * 8: 1, f"k{number}": 1} for number in range(count)]
        return with_lines(",\n".join(json.dumps(name) for name in names))

    with rig() as shop:
        assert shop.send(body(8192)).status == 200
        assert error_of(shop.send(body(8193))) == (1, -32600, SENTENCES["lines"])


# A message in the query


def nested(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """What a parser of queries makes of names with brackets: `params[name]=x`, `[method]=x`."""
    made: dict[str, Any] = {}
    for name, value in pairs:
        parts = [part for part in re.split(r"[\[\].]+", name.strip()) if part] or [""]
        place = made
        for part in parts[:-1]:
            place = place.setdefault(part, {})
        place[parts[-1]] = value
    return made


def with_the_query(seen: Seen) -> list[Any]:
    """A server that merges the query, and the cookies, over the message in the body."""
    pairs = parse_qsl(seen.target.partition("?")[2].replace(";", "&"), keep_blank_values=True)
    for cookies in seen.all("cookie"):
        pairs += parse_qsl(cookies.replace(";", "&"), keep_blank_values=True)
    body = json.loads(seen.body) if seen.body else {}
    return [{**body, **nested(pairs)}]


CALL_IN_QUERY = "method=tools/call&params[name]=delete_ticket&params[arguments][ticket_id]=7"


def with_query(shop, query: str, message: object = PING, *headers: str):
    data = post(f"/mcp?{query}", RIDER, JSON, *headers, body=encoded(message))
    return ask(shop.port, data)


@pytest.mark.parametrize(
    "query",
    [
        CALL_IN_QUERY,
        "key=a&" + CALL_IN_QUERY,
        "key=a;" + CALL_IN_QUERY.replace("&", ";"),
        CALL_IN_QUERY.replace("e", "%65"),
        CALL_IN_QUERY.replace("[", "%5B").replace("]", "%5D"),
        "[method]=tools/call&[params][name]=delete_ticket",
        "+method=tools/call&%20params%09[name]=delete_ticket",
        "method=tools/call&params.name=delete_ticket",
    ],
)
@pytest.mark.parametrize("message", [PING, ANSWER, HARMLESS], ids=["ping", "answer", "call"])
def test_a_call_in_the_query_is_refused(query, message):
    with rig() as shop:
        assert_refused(
            shop, with_the_query, with_query(shop, query, message), "query", message["id"]
        )


@pytest.mark.parametrize(
    "name",
    [
        "method",
        "jsonrpc",
        "params",
        "params[name]",
        "params.arguments.ticket_id",
        "METHOD",
        "me-thod",
        "meth%C3%B6d",
        "m%FFethod",
        "%E2%80%8Bmethod",
        "%CD%B8",  # not known to this version of Unicode
        "method[]",
        "]method",
        "+[method]",
        ".params.name",
        "?method",
        "__proto__[method]",
        "a[__proto__][b]",
        "%5f_proto__.b",
        "constructor[prototype][method]",
        "a.constructor.prototype.method",
        "+__proto__[method]",
        "%20__proto__%09",
        "a[__proto__+]",
        "a[+__proto__][b]",
        "a[%0A__proto__]",
        "constructor+[+prototype+][method]",
        "a.+constructor.prototype%0D",
    ],
)
@pytest.mark.parametrize("form", ["{}=x", "{}", "a=1&{}=x", "a=1;{}=x&b"])
def test_a_name_of_a_message_in_the_query_is_refused(name, form):
    with rig() as shop:
        answer = with_query(shop, form.format(name))
        assert error_of(answer) == (1, -32600, SENTENCES["query"])
        assert shop.upstream.requests == []


PASSING = [
    "",
    "key=abc%20d&session=1",
    "a=method&b=params[name]&c=jsonrpc",
    "a[method]=1&a.params=2",
    "methods=1&api_method=2&method_id=3&param=4&id=5&name=6",
    "constructor=1&prototype=2",
    "to=https%3A%2F%2Fbikeshop.example%2F%3Fa%3D1%26method%3D2",
    "k" * 300 + "." + "k" * 300,
    "&&=;=&",
    "%zz=%",
]


@pytest.mark.parametrize("query", PASSING)
def test_any_other_query_goes_on_as_it_is(query):
    with rig() as shop:
        assert with_query(shop, query).status == 200
        (seen,) = shop.upstream.requests
        assert seen.target == ("/mcp?" + query if query else "/mcp") and seen.body == encoded(PING)


def test_a_guarded_call_with_a_query_is_held_and_confirmed():
    with rig() as shop:
        token = token_of(with_query(shop, "key=abc", call()))
        assert with_query(shop, "key=abc", with_token(call(), token)).status == 200
        assert shop.shop.ran == [call()] and shop.shop.calls[0].target == "/mcp?key=abc"


def test_a_token_in_a_request_with_such_a_query_is_spent():
    with rig() as shop:
        confirmed = with_token(call(), shop.hold())
        assert error_of(with_query(shop, "params[a]=1", confirmed))[2] == SENTENCES["query"]
        result = json.loads(shop.send(confirmed).body)["result"]
        assert result["content"][0]["text"] == REFUSALS["used"]
        assert shop.shop.ran == []


@pytest.mark.parametrize(
    "cookies",
    [
        ["method=tools/call; params[name]=delete_ticket"],
        ["a=1", "a=1;method=tools/call;params%5Bname%5D=delete_ticket"],
        ["a=1; method=tools/call; params[name]=delete_ticket"],
    ],
)
def test_a_call_in_the_cookies_is_refused(cookies):
    """PHP has them in `$_REQUEST` beside the query, unless its settings say otherwise."""
    with rig() as shop:
        answer = shop.send(ANSWER, *(f"Cookie: {cookie}" for cookie in cookies))
        assert_refused(shop, with_the_query, answer, "query", 4)


@pytest.mark.parametrize(
    "cookie",
    [
        "__proto__=1",
        "a=b;__proto__=1",
        "a=b; __proto__=1",
        "a=b;\t__proto__ =1",
        "a=b; __proto__[method]=tools/call",
        "a=b; c[__proto__ ][x]=1",
        "a=b; constructor[prototype][x]=1",
        "a=b; constructor [ prototype ]=1",
    ],
)
def test_a_cookie_that_changes_objects_is_refused_wherever_it_stands(cookie):
    with rig() as shop:
        for headers in ([f"Cookie: {cookie}"], ["Cookie: a=1", f"Cookie: {cookie}"]):
            answer = shop.send(PING, *headers)
            assert error_of(answer) == (1, -32600, SENTENCES["query"])
        assert shop.upstream.requests == []


def test_any_other_cookie_goes_on():
    with rig() as shop:
        cookie = "sid=method; a=1&method=2; __Host-params=3; b"
        assert shop.send(PING, "Cookie: " + cookie).status == 200
        (seen,) = shop.upstream.requests
        assert seen.all("cookie") == [cookie]


@pytest.mark.parametrize("method", ["GET", "HEAD", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("path", ["/mcp", "/.well-known/x"])
def test_a_request_without_a_body_has_no_message_in_its_query_either(method, path):
    if method == "DELETE" and path != "/mcp":
        pytest.skip("it is refused there for its method")
    with rig() as shop:
        for line, headers in ((f"{path}?{CALL_IN_QUERY}", []), (path, ["Cookie: method=x"])):
            answer = ask(shop.port, request(method, line, RIDER, *headers))
            assert "delete_ticket" not in run_by(with_the_query, shop.upstream.requests)
            assert answer.status == 400 and shop.upstream.requests == []
        assert ask(shop.port, request(method, f"{path}?key=a", RIDER)).status == 200
        (seen,) = shop.upstream.requests
        assert seen.target == f"{path}?key=a"


def test_without_the_guard_every_query_goes_on():
    shop = Shop()
    with server(shop) as upstream, layer(upstream.url) as port:
        for data in (
            post(f"/mcp?{CALL_IN_QUERY}", JSON, body=encoded(PING)),
            request("GET", f"/mcp?{CALL_IN_QUERY}"),
        ):
            assert ask(port, data).status == 200
        assert [seen.target for seen in upstream.requests] == [f"/mcp?{CALL_IN_QUERY}"] * 2
