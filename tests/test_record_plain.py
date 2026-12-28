"""A message is plain or it is not. Only plain messages are tracked and paired; anything else
is written as an `other` event that carries nothing from it and stops pairing for its sender.
"""

import copy
import json
import sys
import unicodedata

import pytest
from recording import Session, tool

import vetlayer.record as record
from vetlayer.record import AMBIGUOUS, BLANK, Allowlist, parse_message

TOOLS = [tool("list_products", ["q"]), tool("get_customer", ["customer_id"])]
PLANTED = "PLANTED_SECRET"


def named(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["list_products:result.name"]))
    session.list_tools(TOOLS)
    return session


def feed(session, side, line):
    """What a caller does with a line: parse it, record what it gives."""
    session.recorder.message(side, parse_message(line))


def call_bytes(request_id, name, arguments=b"{}"):
    return (
        b'{"jsonrpc":"2.0","id":%d,"method":"tools/call","params":{"name":"%s","arguments":%s}}'
        % (request_id, name.encode(), arguments)
    )


def answer_message(request_id, value=PLANTED):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {"content": [], "structuredContent": {"name": value}},
    }


def answer_bytes(request_id, value=PLANTED):
    return json.dumps(answer_message(request_id, value)).encode()


def call_message(request_id, name="list_products", **params):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": {}, **params},
    }


# The reviewer's three


def test_a_request_a_lenient_utf8_reader_serves_is_not_plain(tmp_path):
    session = named(tmp_path)
    feed(session, "client", call_bytes(5, "list_products"))
    feed(session, "client", call_bytes(5, "get_customer", b'{"customer_id":"\xff"}'))
    feed(session, "server", answer_bytes(5, "Jane Doe SECRET"))
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "parse"


def test_a_case_variant_of_name_in_params_is_not_plain(tmp_path):
    session = named(tmp_path)
    session.client(call_message(5, NAME="get_customer"))
    session.server(answer_message(5, "Jane Doe SECRET"))
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "lookalike"


def test_a_response_with_a_case_variant_id_key_is_not_plain(tmp_path):
    session = named(tmp_path)
    session.client(call_message(5, "list_products"))
    session.client(call_message(6, "get_customer"))
    session.server({**answer_message(5, "Jane Doe SECRET"), "Id": 6})
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.last()["pairing_stopped"]["server"]["cause"] == "keys"


# The table of messages that are not plain

BASE = call_message(5, "get_customer")


def with_key(**extra):
    return {**BASE, **extra}


def without(key):
    return {k: v for k, v in BASE.items() if k != key}


def params(**changes):
    return {**BASE, "params": {**BASE["params"], **changes}}


class StrSub(str):
    pass


class IntSub(int):
    pass


class DictSub(dict):
    pass


class ListSub(list):
    pass


NOT_PLAIN_LINES = {
    "invalid utf-8 in a string": (call_bytes(5, "get_customer", b'{"x":"\xff"}'), "parse"),
    "invalid utf-8 in a key": (call_bytes(5, "get_customer", b'{"\xff":1}'), "parse"),
    "lone continuation byte": (call_bytes(5, "get_customer", b'{"x":"\x80"}'), "parse"),
    "overlong encoding": (call_bytes(5, "get_customer", b'{"x":"\xc0\xaf"}'), "parse"),
    "byte order mark": (b"\xef\xbb\xbf" + call_bytes(5, "get_customer"), "parse"),
    "utf-16 bytes": (json.dumps(call_message(5, "get_customer")).encode("utf-16"), "parse"),
    "trailing comma": (b'{"jsonrpc":"2.0","method":"ping","id":5,}', "parse"),
    "single quotes": (b"{'jsonrpc':'2.0','method':'ping','id':5}", "parse"),
    "a comment": (b'{"jsonrpc":"2.0","method":"ping","id":5} // x', "parse"),
    "a comment inside": (b'{"jsonrpc":"2.0",/*x*/"method":"ping","id":5}', "parse"),
    "trailing data": (b'{"jsonrpc":"2.0","method":"ping","id":5} {}', "parse"),
    "NaN": (b'{"jsonrpc":"2.0","method":"ping","id":5,"params":{"x":NaN}}', "parse"),
    "a float that overflows": (b'{"jsonrpc":"2.0","method":"ping","id":5,"params":1e999}', "parse"),
    "a duplicate key": (b'{"jsonrpc":"2.0","method":"ping","id":5,"id":6}', "parse"),
    "a banner": (b"Server started", "parse"),
    "a bare word": (b"hello", "parse"),
    "a literal tab in a string": (b'{"jsonrpc":"2.0","method":"p\tg","id":5}', "parse"),
    "deep nesting": (b"[" * 100000 + b"]" * 100000, "parse"),
}

NOT_PLAIN_OBJECTS = {
    "extra key": (with_key(extra=1), "keys"),
    "upper case ID": (with_key(ID=6), "keys"),
    "mixed case Id": (with_key(Id=6), "keys"),
    "id with a NUL": (with_key(**{"id\u0000": 6}), "keys"),
    "fullwidth id": (with_key(**{"\uff49\uff44": 6}), "keys"),
    "id with a space": (with_key(**{"id ": 6}), "keys"),
    "Method": (with_key(Method="ping"), "keys"),
    "id null on a notification": (
        {"jsonrpc": "2.0", "method": "notifications/initialized", "id": None},
        "id",
    ),
    "method and result": (with_key(result={}), "shape"),
    "method and error": (with_key(error={"code": 1}), "shape"),
    "result and error": (
        {"jsonrpc": "2.0", "id": 5, "result": {}, "error": {"code": 1}},
        "shape",
    ),
    "neither result nor error": ({"jsonrpc": "2.0", "id": 5}, "shape"),
    "no jsonrpc": (without("jsonrpc"), "shape"),
    "jsonrpc 2": (with_key(jsonrpc="2"), "shape"),
    "jsonrpc 2.0 as a number": (with_key(jsonrpc=2.0), "shape"),
    "jsonrpc 1.0": (with_key(jsonrpc="1.0"), "shape"),
    "method that is not a string": (with_key(method=["tools/call"]), "shape"),
    "a bare scalar": ("text", "shape"),
    "a number": (5, "shape"),
    "null": (None, "shape"),
    "an empty batch": ([], "shape"),
    "a float id": (with_key(id=5.0), "id"),
    "a negative id": (with_key(id=-1), "id"),
    "id 2**31": (with_key(id=2**31), "id"),
    "a bool id": (with_key(id=True), "id"),
    "a null id": (with_key(id=None), "id"),
    "a container id": (with_key(id=[5]), "id"),
    "an accented id": (with_key(id="caf\u00e9"), "id"),
    "an empty id": (with_key(id=""), "id"),
    "a long id": (with_key(id="x" * 129), "id"),
    "a lone surrogate id": (with_key(id="a\ud800"), "id"),
    "a string id after an int id": (with_key(id="abc"), "kind"),
    "params that is a list": (with_key(params=[1]), "shape"),
    "params that is a string": (with_key(params="x"), "shape"),
    "params NAME": (params(NAME="x"), "lookalike"),
    "params Name": (params(Name="x"), "lookalike"),
    "params with a zero width space": (params(**{"na\u200bme": "x"}), "lookalike"),
    "params name with a NUL": (params(**{"name\u0000": "x"}), "lookalike"),
    "params fullwidth name": (params(**{"\uff4e\uff41\uff4d\uff45": "x"}), "lookalike"),
    "params ARGUMENTS": (params(ARGUMENTS={}), "lookalike"),
    "params _META": (params(_META={}), "lookalike"),
    "params Arguments with a hyphen": (params(**{"argu-ments": {}}), "lookalike"),
    "initialize PROTOCOLVERSION": (
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "PROTOCOLVERSION": "x"},
        },
        "lookalike",
    ),
    "initialize clientinfo": (
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "initialize",
            "params": {"clientInfo": {"name": "a"}, "clientinfo": {"name": "b"}},
        },
        "lookalike",
    ),
    "initialize Capabilities": (
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "initialize",
            "params": {"capabilities": {}, "Capabilities": {}},
        },
        "lookalike",
    ),
    "clientInfo NAME": (
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "initialize",
            "params": {"clientInfo": {"name": "a", "NAME": "b"}},
        },
        "lookalike",
    ),
    "clientInfo Version": (
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "initialize",
            "params": {"clientInfo": {"version": "a", "Version": "b"}},
        },
        "lookalike",
    ),
    "a str subclass as jsonrpc": (with_key(jsonrpc=StrSub("2.0")), "shape"),
    "a str subclass as method": (with_key(method=StrSub("tools/call")), "shape"),
    "an int subclass as id": (with_key(id=IntSub(5)), "id"),
    "a str subclass as id": (with_key(id=StrSub("abc")), "id"),
    "a dict subclass as the message": (DictSub(BASE), "shape"),
    "a dict subclass as params": (with_key(params=DictSub(BASE["params"])), "shape"),
    "a list subclass as the batch": (ListSub([BASE]), "shape"),
}


def run_not_plain(tmp_path, side, message):
    """An outstanding request from `side`, the message, a later request, the later answers."""
    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    if side == "server":
        session.server({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    before = len(session.events())
    if isinstance(message, bytes):
        feed(session, side, message)
    else:
        session.recorder.message(side, copy.copy(message))
    return session, before


@pytest.mark.parametrize(
    ("message", "cause"),
    list(NOT_PLAIN_LINES.values()) + list(NOT_PLAIN_OBJECTS.values()),
    ids=list(NOT_PLAIN_LINES) + list(NOT_PLAIN_OBJECTS),
)
def test_a_message_that_is_not_plain_is_written_bare_and_stops_pairing(tmp_path, message, cause):
    session, before = run_not_plain(tmp_path, "client", message)
    events = session.events()[before:]
    assert [e["kind"] for e in events] == ["other"]
    assert set(events[0]) == {"t", "session", "seq", "kind", "from"}
    assert events[0]["from"] == "client"
    # (c) the earlier outstanding request and a later one are not read through their doors
    session.server(answer_message(1, f"{PLANTED}-a"))
    session.client(call_message(2, "list_products"))
    session.server(answer_message(2, f"{PLANTED}-b"))
    # (d) a tool list answered later registers nothing
    session.client({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    session.server({"jsonrpc": "2.0", "id": 3, "result": {"tools": [tool("planted_tool", ["a"])]}})
    session.call("planted_tool", {}, request_id=4)
    session.close()
    raw = session.raw()
    assert PLANTED.encode() not in raw
    assert b"planted_tool" not in raw.replace(b'"tool":"<unlisted>"', b"")
    stopped = session.last()["pairing_stopped"]["client"]
    assert stopped is not None and stopped["cause"] == cause
    assert session.last()["pairing_stopped"]["server"] is None


@pytest.mark.parametrize("extra", [7, [BASE], "x", None])
def test_a_batch_item_that_is_not_a_plain_message_is_written_bare_and_stops_pairing(
    tmp_path, extra
):
    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    before = len(session.events())
    session.recorder.message("client", [call_message(2, "get_customer"), extra])
    assert [e["kind"] for e in session.events()[before:]] == ["request", "other"]
    session.server(answer_message(1, PLANTED))
    session.close()
    assert PLANTED.encode() not in session.raw()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "batch"


def test_a_batch_item_that_is_a_dict_but_not_plain_has_that_items_cause(tmp_path):
    session = named(tmp_path)
    session.recorder.message("client", [call_message(2), with_key(extra=1), call_message(3)])
    kinds = [e["kind"] for e in session.events() if e["kind"] in ("request", "other")]
    assert kinds[-3:] == ["request", "other", "request"]
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "keys"


@pytest.mark.parametrize(
    ("message", "cause"),
    [
        (b"Server started", "parse"),
        (with_key(extra=1), "keys"),
        (with_key(jsonrpc="1.0"), "shape"),
    ],
    ids=["banner", "extra key", "jsonrpc"],
)
def test_a_server_message_that_is_not_plain_does_not_touch_the_clients_pairing(
    tmp_path, message, cause
):
    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    if isinstance(message, bytes):
        feed(session, "server", message)
    else:
        session.server(message)
    session.server(answer_message(1, "Widget"))
    session.close()
    assert b"Widget" in session.raw()
    ended = session.last()["pairing_stopped"]
    assert ended["client"] is None and ended["server"]["cause"] == cause


def test_a_server_that_is_not_plain_ends_pairing_of_its_own_requests(tmp_path):
    session = named(tmp_path)
    feed(session, "server", b"Server started")
    session.server({"jsonrpc": "2.0", "id": 8, "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": 8, "result": {}})
    assert session.of_kind("response")[-1]["unpaired"] == "gap"


NESTED_RESULTS = {
    "tools/list Tools": ("tools/list", {"tools": [], "Tools": [tool("planted_tool", ["a"])]}),
    "tools/list TOOLS only": ("tools/list", {"TOOLS": [tool("planted_tool", ["a"])]}),
    "initialize serverinfo": (
        "initialize",
        {"serverInfo": {"name": "ok"}, "serverinfo": {"name": PLANTED}},
    ),
    "initialize serverInfo Name": (
        "initialize",
        {"serverInfo": {"name": "ok", "Name": PLANTED}},
    ),
    "initialize PROTOCOLVERSION": (
        "initialize",
        {"protocolVersion": "2025-06-18", "PROTOCOLVERSION": "x"},
    ),
    "initialize Capabilities": ("initialize", {"capabilities": {}, "Capabilities": {}}),
    "tools/call STRUCTUREDCONTENT": (
        "tools/call",
        {"structuredContent": {"name": "a"}, "STRUCTUREDCONTENT": {"name": PLANTED}},
    ),
    "tools/call Content": ("tools/call", {"content": [], "Content": []}),
    "tools/call iserror": ("tools/call", {"isError": False, "iserror": True}),
}


@pytest.mark.parametrize("case", list(NESTED_RESULTS), ids=list(NESTED_RESULTS))
def test_a_result_with_a_lookalike_key_is_written_as_an_unpaired_response(tmp_path, case):
    method, result = NESTED_RESULTS[case]
    session = named(tmp_path)
    if method == "tools/call":
        session.client(call_message(7, "list_products"))
    else:
        session.client({"jsonrpc": "2.0", "id": 7, "method": method})
    before = len(session.of_kind("tools"))
    session.server({"jsonrpc": "2.0", "id": 7, "result": result})
    session.call("planted_tool", {}, request_id=9)
    session.close()
    event = session.of_kind("response")[-1]
    assert event["unpaired"] == "ambiguous"
    assert "method" not in event and "tool" not in event
    assert len(session.of_kind("tools")) == before
    assert PLANTED.encode() not in session.raw()
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}


def test_a_result_without_lookalikes_is_still_paired(tmp_path):
    session = named(tmp_path)
    session.client(call_message(7, "list_products"))
    session.server(
        {"jsonrpc": "2.0", "id": 7, "result": {"structuredContent": {"name": "Widget"}, "x": 1}}
    )
    assert session.of_kind("response")[-1]["method"] == "tools/call"


@pytest.mark.parametrize("key", ["task", "progressToken", "futureField", "_vendor"])
def test_an_unknown_extra_key_in_tools_call_params_keeps_pairing(tmp_path, key):
    session = named(tmp_path)
    session.client(call_message(5, "list_products", **{key: {"a": 1}}))
    session.server(answer_message(5, "Widget"))
    session.close()
    assert b"Widget" in session.raw()
    assert session.last()["pairing_stopped"]["client"] is None


def test_the_normalization_is_one_definition():
    assert record.fold("NA-me\u200b ") == "name"
    assert record.fold("\uff4e\uff41\uff4d\uff45") == "name"
    assert record.fold("_Meta") == "_meta"
    assert record.fold("protocol_Version") == "protocol_version"


# BLANK


@pytest.mark.parametrize("line", [b"", b"   ", b"\r", b"\t\n", b" \r\n\t ", "", "\n"])
def test_a_blank_line_is_ignored_and_pairing_goes_on(tmp_path, line):
    assert parse_message(line) is BLANK
    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    count = len(session.events())
    before = session.recorder.dropped
    session.recorder.message("client", parse_message(line))
    session.recorder.message("server", parse_message(line))
    assert len(session.events()) == count
    assert session.recorder.dropped == before
    session.server(answer_message(1, "Widget"))
    session.close()
    assert b"Widget" in session.raw()
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}
    assert session.last()["requests"] == 2  # tools/list and the call; the blank counted for nothing


def test_the_sentinels_are_distinct_and_have_names():
    assert AMBIGUOUS is not BLANK
    assert repr(BLANK) == "BLANK"
    assert not isinstance(BLANK, dict | list | str)


# lost


@pytest.mark.parametrize("side", ["client", "server"])
def test_lost_writes_one_event_and_stops_pairing_for_that_side(tmp_path, side):
    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    session.server({"jsonrpc": "2.0", "id": 4, "method": "ping"})
    before = len(session.events())
    session.recorder.lost(side)
    events = session.events()[before:]
    assert [e["kind"] for e in events] == ["other"]
    assert events[0]["from"] == side and events[0]["reason"] == "lost"
    session.server(answer_message(1, f"{PLANTED}"))
    session.client({"jsonrpc": "2.0", "id": 4, "result": {}})
    session.close()
    ended = session.last()
    assert ended["pairing_stopped"][side]["cause"] == "lost"
    other = "server" if side == "client" else "client"
    assert ended["pairing_stopped"][other] is None
    assert ended["lost"][side] == 1
    if side == "client":
        assert PLANTED.encode() not in session.raw()
        assert session.of_kind("response")[-2]["unpaired"] == "gap"
    else:
        assert session.of_kind("response")[-1]["unpaired"] == "gap"


def test_many_losses_write_one_event_and_are_counted(tmp_path):
    session = named(tmp_path)
    for _ in range(50):
        session.recorder.lost("client")
    session.close()
    assert len(session.of_kind("other")) == 1
    assert session.last()["lost"] == {"client": 50, "server": 0}


@pytest.mark.parametrize("bad", ["other", "", None, 3, StrSub("client"), ["client"]])
def test_lost_with_a_bad_side_is_counted_and_never_raises(tmp_path, bad):
    session = named(tmp_path)
    before = session.recorder.dropped
    session.recorder.lost(bad)
    assert session.recorder.dropped == before + 1
    assert session.of_kind("other") == []
    assert session.recorder.lost.__name__ == "lost"


def test_lost_after_close_does_nothing(tmp_path):
    session = named(tmp_path)
    session.close()
    count = len(session.events())
    session.recorder.lost("client")
    assert len(session.events()) == count


def test_lost_after_a_write_failure_never_raises_and_still_stops_pairing(tmp_path):
    from test_record_failures import FullDisk

    session = named(tmp_path)
    session.client(call_message(1, "list_products"))
    session.recorder._file = FullDisk()
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session.recorder.lost("client")
    session.server(answer_message(1, PLANTED))
    assert session.recorder._requested["client"].gap["cause"] == "lost"


# Exact types


def test_a_note_that_only_looks_like_a_member_is_not_written(tmp_path):
    class Pretender(str):
        def __eq__(self, other):
            return True

        def __hash__(self):
            return hash("upstream_stdin_closed")

    session = Session(tmp_path)
    before = session.recorder.dropped
    session.recorder.note(Pretender("PLANTED_SECRET"))
    assert session.recorder.dropped == before + 1
    assert [e["kind"] for e in session.events()] == ["session_start"]


def test_a_method_that_is_a_str_subclass_is_not_written_by_name(tmp_path):
    session = Session(tmp_path)
    session.recorder.message("client", {"jsonrpc": "2.0", "method": StrSub("ping")})
    assert [e["kind"] for e in session.events()][-1] == "other"


def test_parse_message_takes_only_text(tmp_path):
    for bad in (None, 5, [], bytearray(b"{}"), memoryview(b"{}")):
        with pytest.raises(TypeError):
            parse_message(bad)


HIDDEN = (
    '{"jsonrpc":"2.0","method":"notifications/progress","params":\r'
    '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
    '"params":{"name":"get_customer","arguments":{"customer_id":"c1"}}}\r}'
)


def test_a_request_hidden_behind_a_carriage_return_does_not_pair_with_a_visible_one(tmp_path):
    session = named(tmp_path)
    session.client(call_message(5, "list_products"))
    feed(session, "client", HIDDEN.encode())
    session.server(answer_message(5, "Jane Doe SECRET"))
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "parse"


@pytest.mark.parametrize("raw", [" 5", "5 ", "   ", " "])
def test_a_string_id_with_a_space_at_either_end_is_not_canonical(tmp_path, raw):
    session = Session(tmp_path)
    session.client({"jsonrpc": "2.0", "id": "first", "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": raw, "method": "ping"})
    session.close()
    assert session.last()["kind"] == "session_end"
    assert [e["kind"] for e in session.events()][-2] == "other"
    assert session.last()["pairing_stopped"]["client"]["cause"] == "id"


def test_ids_with_inner_spaces_are_canonical_and_pair(tmp_path):
    session = Session(tmp_path)
    session.client({"jsonrpc": "2.0", "id": "a b", "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": "a b", "result": {}})
    assert session.of_kind("response")[-1]["method"] == "ping"


def test_two_ids_that_differ_by_a_space_never_cross_pair(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["list_products:result.name"]))
    session.list_tools(TOOLS, request_id="t")
    session.client(call_message("5", "list_products"))
    session.client(call_message(" 5", "get_customer"))
    session.server(answer_message("5", "Widget SECRET"))
    session.close()
    assert b"SECRET" not in session.raw()


# Look-alikes: every key the recorder reads, against every character a case or compatibility
# mapping sends to one of its letters.

READ_KEYS = [
    "name",
    "arguments",
    "_meta",
    "protocolVersion",
    "clientInfo",
    "capabilities",
    "version",
    "tools",
    "serverInfo",
    "structuredContent",
    "content",
    "isError",
]


def mapped(char):
    """What the case and compatibility mappings make of `char`."""
    compatible = unicodedata.normalize("NFKC", char)
    upper = compatible.upper()
    return {
        char.upper(),
        char.lower(),
        char.casefold(),
        compatible,
        compatible.casefold(),
        upper,
        upper.casefold(),
    }


def substitutes():
    """For each letter of the read keys, every other character that a mapping sends to it."""
    variants = {
        letter: {letter, letter.upper(), letter.lower()}
        for letter in {c for key in READ_KEYS for c in key if c.isalpha()}
    }
    wanted = {}
    for code in range(sys.maxunicode + 1):
        if 0xD800 <= code <= 0xDFFF:
            continue
        char = chr(code)
        found = mapped(char) - {char}
        for letter, forms in variants.items():
            if not forms.isdisjoint(found):
                wanted.setdefault(letter, set()).add(char)
    return wanted


def test_every_one_character_substitute_of_a_read_key_looks_like_it():
    wanted = substitutes()
    missed = []
    for key in READ_KEYS:
        for index, letter in enumerate(key):
            for char in wanted.get(letter, ()):
                twin = key[:index] + char + key[index + 1 :]
                if record.fold(twin) != record.fold(key):
                    missed.append((key, twin))
    assert not missed, missed[:5]


def test_a_dotless_i_in_a_door_key_is_a_lookalike(tmp_path):
    session = named(tmp_path)
    session.client(call_message(5, "list_products"))
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "initialize",
            "params": {"cl\u0131entInfo": {"name": PLANTED}},
        }
    )
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] in ("lookalike",)
    assert session.of_kind("request")[-1]["method"] != "initialize"


@pytest.mark.parametrize(
    ("method", "result"),
    [
        ("tools/call", {"structuredContent": {"name": "a"}, "\u0131sError": True}),
        ("initialize", {"serverInfo": {"name": "a", "vers\u0131on": PLANTED}}),
        ("initialize", {"capab\u0131l\u0131t\u0131es": {}, "capabilities": {}}),
        ("initialize", {"protocolVers\u0131on": "x", "protocolVersion": "y"}),
    ],
)
def test_a_dotless_i_in_a_result_key_is_a_lookalike(tmp_path, method, result):
    session = named(tmp_path)
    if method == "tools/call":
        session.client(call_message(7, "list_products"))
    else:
        session.client({"jsonrpc": "2.0", "id": 7, "method": method})
    session.server({"jsonrpc": "2.0", "id": 7, "result": result})
    assert session.of_kind("response")[-1]["unpaired"] == "ambiguous"


# Exact types for the sender and the reason


class Always(str):
    def __eq__(self, other):
        return True

    def __hash__(self):
        return hash("client")


def test_a_sender_that_only_looks_like_a_side_is_counted_and_not_written(tmp_path):
    session = Session(tmp_path)
    before = session.recorder.dropped
    session.recorder.message(Always("HOSTILE_SIDE"), call_message(1))
    session.recorder.message(Always("HOSTILE_SIDE"), AMBIGUOUS)
    assert session.recorder.dropped == before + 2
    session.close()
    assert b"HOSTILE_SIDE" not in session.raw()
    assert [e["kind"] for e in session.events()] == ["session_start", "session_end"]


def test_a_reason_that_only_looks_like_a_reason_closes_with_the_fallback(tmp_path):
    session = Session(tmp_path)
    session.recorder.close(Always("HOSTILE_REASON"))  # type: ignore[arg-type]
    assert b"HOSTILE_REASON" not in session.raw()
    assert session.last()["reason"] == "error"
