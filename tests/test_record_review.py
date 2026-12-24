"""Leaks found in review of the recorder, and the smaller channels beside them."""

from recording import Session, tool

from vetlayer.record import Allowlist


def allow(tmp_path, *entries):
    return Session(tmp_path, Allowlist.parse(list(entries)))


def test_an_allowlisted_error_message_that_is_an_array_is_a_marker(tmp_path):
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    message = [["SECRET" + str(i) + "x" * 240] for i in range(199)]
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": message}})
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.of_kind("response")[-1]["error"]["message"] == "<redacted:array:199>"


def test_an_allowlisted_argument_keeps_one_scalar_not_an_array_of_them(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools()
    session.call("search_tickets", {"status": ["SECRET-" + "a" * 249] * 198})
    session.close()
    assert b"SECRET" not in session.raw()


def test_an_entry_does_not_cover_a_declared_key_that_only_cleans_to_its_name(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools([tool("t", ["status", "status\u200b", "status\napi key"])])
    session.call("t", {"status\napi key": "SECRET-KEY", "status\u200b": "SECRET-ZW"})
    session.close()
    assert b"SECRET" not in session.raw()
    args = session.of_kind("request")[-1]["args"]
    assert args == {"<redacted:key>": 2}


def test_a_tool_entry_does_not_cover_a_tool_whose_name_only_cleans_to_it(tmp_path):
    session = allow(tmp_path, "search_tickets:args.query")
    session.list_tools([tool("search_tickets", ["query"]), tool("search_tickets\u200b", ["query"])])
    session.call("search_tickets\u200b", {"query": "SECRET"})
    session.close()
    assert b"SECRET" not in session.raw()


UNCLEAN_TWINS = [
    "status\napi key",
    "status\u200b",
    " status",
    "\u202estatus",
    "status\x1b[2K",
]


def test_every_unclean_twin_of_a_declared_key_is_counted_not_kept(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools([tool("t", ["status", *UNCLEAN_TWINS])])
    arguments = {twin: "SECRET-" + str(i) for i, twin in enumerate(UNCLEAN_TWINS)}
    session.call("t", {"status": "ok", **arguments})
    session.close()
    assert b"SECRET" not in session.raw()
    args = session.of_kind("request")[-1]["args"]
    assert args == {"status": "ok", "<redacted:key>": len(UNCLEAN_TWINS)}


def test_an_unclean_tool_is_not_registered_and_is_counted(tmp_path):
    session = allow(tmp_path, "get_bike:args.bike_id")
    session.list_tools([tool("get_bike", ["bike_id"]), tool("get_bike\u200b", ["bike_id"])])
    session.call("get_bike\u200b", {"bike_id": "SECRET"})
    session.close()
    assert b"SECRET" not in session.raw() and b"u200b" not in session.raw()
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"
    event = session.of_kind("tools")[0]
    assert event["tools"] == [{"name": "get_bike", "class": "read"}]
    assert event["unclean"] == 1
    assert list(event["params"]) == ["get_bike"]


def test_a_tools_event_without_unclean_names_has_no_unclean_field(session_):
    session_.list_tools()
    assert "unclean" not in session_.of_kind("tools")[0]
    assert "params_unclean" not in session_.of_kind("tools")[0]


def test_unclean_properties_are_counted_per_tool(session_):
    session_.list_tools([tool("t", ["ok", "bad\n", "\x00", "<x>"]), tool("u", ["fine"])])
    event = session_.of_kind("tools")[0]
    assert event["params"] == {"t": ["ok"], "u": ["fine"]}
    assert event["params_unclean"] == {"t": 3}


import pytest  # noqa: E402


@pytest.fixture
def session_(tmp_path):
    return Session(tmp_path)


MARKER_SPELLED = ["<unlisted>", "<redacted:5>", "a<b", "a>b", "<", ">"]


@pytest.mark.parametrize("name", MARKER_SPELLED)
def test_a_name_with_angle_brackets_is_never_listed(session_, name):
    session_.list_tools([tool(name, [name, "ok"])])
    session_.call(name, {name: "x", "ok": "y"})
    event = session_.of_kind("tools")[0]
    assert event["tools"] == [] and event["unclean"] == 1
    assert session_.of_kind("request")[-1]["tool"] == "<unlisted>"
    session_.list_tools([tool("t", [name, "ok"])])
    session_.call("t", {name: "x", "ok": "y"})
    assert session_.of_kind("request")[-1]["args"] == {"ok": "<redacted:1>", "<redacted:key>": 1}


def test_a_name_over_the_cap_is_unclean(session_):
    session_.list_tools([tool("a" * 200, ["p" * 200, "q" * 201]), tool("b" * 201)])
    event = session_.of_kind("tools")[0]
    assert [t["name"] for t in event["tools"]] == ["a" * 200]
    assert event["unclean"] == 1
    assert event["params"] == {"a" * 200: ["p" * 200]}


def test_a_bytes_name_is_not_listed(session_):
    session_.list_tools([{"name": b"get_bike", "inputSchema": {}}, tool("t", [])])
    schema = {"type": "object", "properties": {b"bike_id": {}, "ok": {}}}
    session_.list_tools([{"name": "u", "inputSchema": schema}])
    events = session_.of_kind("tools")
    assert [t["name"] for t in events[0]["tools"]] == ["t"]
    assert events[1]["params"] == {"u": ["ok"]}
    session_.call("u", {"ok": "a", "bike_id": "b"})
    assert session_.of_kind("request")[-1]["args"] == {"ok": "<redacted:1>", "<redacted:key>": 1}


def test_an_array_of_strings_at_the_leaf_is_one_marker_not_strings(tmp_path):
    session = allow(tmp_path, "*:args.ids")
    session.list_tools()
    session.call("search_tickets", {"ids": ["a", "b"]})
    assert session.of_kind("request")[-1]["args"] == {"ids": "<redacted:array:2>"}


def test_a_scalar_inside_an_array_is_never_kept(tmp_path):
    session = allow(tmp_path, "*:args.items", "*:args.items.sku")
    session.list_tools()
    session.call("search_tickets", {"items": ["SECRET", {"sku": "B-1"}, ["SECRET2"]]})
    session.close()
    assert b"SECRET" not in session.raw()
    args = session.of_kind("request")[-1]["args"]
    assert args == {"items": ["<redacted:6>", {"sku": "B-1"}, ["<redacted:7>"]]}


# Smaller channels

LONG_DIGITS = "1" * 64
PROTOCOLS = [
    ("2025-06-18", "2025-06-18"),
    ("1", "1"),
    ("1.2", "1.2"),
    ("1.2.3", "1.2.3"),
    ("9999.9999.9999", "9999.9999.9999"),
    ("12345", "other"),
    ("1.12345", "other"),
    ("1.2.3.4", "other"),
    (LONG_DIGITS, "other"),
    (LONG_DIGITS + ".1", "other"),
    ("20250-06-18", "other"),
    ("2025-06-180", "other"),
    ("2025-06-18.1", "other"),
]


@pytest.mark.parametrize(("sent", "written"), PROTOCOLS)
def test_protocol_shape_is_exact_and_short(session_, sent, written):
    session_.client(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": sent}}
    )
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": sent}})
    assert session_.of_kind("request")[-1]["protocol"] == written
    assert session_.of_kind("response")[-1]["protocol"] == written
    assert LONG_DIGITS.encode() not in session_.raw()


ID_CASES = [
    (0, 0),
    (1, 1),
    (2**31 - 1, 2**31 - 1),
    (2**31, "#0"),
    (2**53 - 1, "#0"),
    (-1, "#0"),
    (-(2**31), "#0"),
    (True, "#0"),
    (False, "#0"),
    (1.0, "#0"),
    ("1", "#0"),
    (None, "#0"),
    ([1], "#0"),
    ({"a": 1}, "#0"),
]


@pytest.mark.parametrize(("sent", "written"), ID_CASES)
def test_ids_are_small_non_negative_integers_or_numbered(session_, sent, written):
    session_.client({"jsonrpc": "2.0", "id": sent, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": sent, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": sent, "result": {}})
    session_.client({"jsonrpc": "2.0", "id": sent, "result": {}})
    session_.server({"jsonrpc": "2.0", "id": sent, "error": {"code": 1}})
    ids = [e["id"] for e in session_.events() if "id" in e]
    assert ids == [written] * 5
    assert all(type(i) is type(written) for i in ids)


ERROR_CODES = [
    (0, 0),
    (-32602, -32602),
    (100000, 100000),
    (-100000, -100000),
    (100001, "<redacted:number>"),
    (-100001, "<redacted:number>"),
    (2**60, "<redacted:number>"),
    (1.5, "<redacted:number>"),
    (True, "<redacted:bool>"),
    ("7", "<redacted:1>"),
    (None, "<redacted:null>"),
    ([1], "<redacted:array:1>"),
    ({"a": 1}, "<redacted:object:1>"),
]


@pytest.mark.parametrize(("code", "written"), ERROR_CODES)
def test_error_code_door(session_, code, written):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": "m"}})
    assert session_.of_kind("response")[-1]["error"]["code"] == written
    assert type(session_.of_kind("response")[-1]["error"]["code"]) is type(written)


def test_a_duplicate_pending_id_makes_its_response_unpaired(session_):
    session_.list_tools([tool("get_bike", ["bike_id"])])
    session_.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_bike", "arguments": {}},
        }
    )
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    secret = "TOOLNAME-SECRET"
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {"tools": [tool(secret)]}})
    response = session_.of_kind("response")[-1]
    assert "method" not in response and "tool" not in response and "ms" not in response
    assert len(session_.of_kind("tools")) == 1
    assert secret.encode() not in session_.raw()
    session_.call(secret, {})
    assert session_.of_kind("request")[-1]["tool"] == "<unlisted>"


def test_an_ambiguous_id_is_cleared_by_its_response(session_):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    first, second = session_.of_kind("response")
    assert "method" not in first and second["method"] == "ping"


def test_the_same_id_from_the_other_side_is_not_a_duplicate(session_):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    session_.client({"jsonrpc": "2.0", "id": 1, "result": {}})
    assert [e["method"] for e in session_.of_kind("response")] == ["ping", "ping"]


MARKER_LOOKALIKES = ["<redacted:5>", "<redacted", "<redacted:key> and more", "<unlisted>"]


@pytest.mark.parametrize("text", MARKER_LOOKALIKES)
def test_a_kept_string_never_looks_like_a_marker(tmp_path, text):
    session = allow(tmp_path, "*:args.status", "*:error.message")
    session.list_tools()
    session.call("search_tickets", {"status": text})
    args = session.of_kind("request")[-1]["args"]
    session.client({"jsonrpc": "2.0", "id": 90, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 90, "error": {"code": 1, "message": text}})
    assert args == {"status": f"<redacted:{len(text)}>"}
    assert session.of_kind("response")[-1]["error"]["message"] == f"<redacted:{len(text)}>"


def test_a_string_that_only_contains_a_marker_is_kept(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools()
    session.call("search_tickets", {"status": "x <redacted:5>"})
    assert session.of_kind("request")[-1]["args"] == {"status": "x <redacted:5>"}


@pytest.mark.parametrize("name", ["<redacted:5>", "<unlisted>", "<x", "a>"])
def test_an_identity_never_looks_like_a_marker(session_, name):
    session_.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": name, "version": name}},
        }
    )
    assert session_.of_kind("request")[-1]["client"] == {
        "name": f"<redacted:{len(name)}>",
        "version": f"<redacted:{len(name)}>",
    }


# Tool entries match exactly

SIMILAR_TOOLS = ["get_bike_owner", "Get_Bike", "get_bik", "get_bike_"]


@pytest.mark.parametrize("other", SIMILAR_TOOLS)
def test_a_tool_entry_matches_only_that_exact_name(tmp_path, other):
    session = allow(tmp_path, "get_bike:args.id")
    session.list_tools([tool("get_bike", ["id"]), tool(other, ["id"])])
    session.call("get_bike", {"id": "OWN"})
    session.call(other, {"id": "OTHER"})
    session.close()
    first, second = [e["args"] for e in session.of_kind("request")[-2:]]
    assert first == {"id": "OWN"}
    assert second == {"id": "<redacted:5>"} and b"OTHER" not in session.raw()


@pytest.mark.parametrize("other", SIMILAR_TOOLS)
def test_a_tool_entry_for_results_matches_only_that_exact_name(tmp_path, other):
    session = allow(tmp_path, "get_bike:error.message")
    session.list_tools([tool("get_bike"), tool(other)])
    for name in ("get_bike", other):
        request_id = session.call(name, {})
        session.server({"jsonrpc": "2.0", "id": request_id, "error": {"code": 1, "message": name}})
    first, second = [e["error"]["message"] for e in session.of_kind("response")[-2:]]
    assert first == "get_bike" and second == f"<redacted:{len(other)}>"


# The constructor and the clock


@pytest.mark.parametrize("name", ["a\x00b", "\x00", "x" * 5000])
def test_the_constructor_does_not_raise_for_an_unusable_path(tmp_path, name):
    from recording import SALT

    from vetlayer.record import Recorder

    recorder = Recorder(tmp_path / name, salt=SALT)
    recorder.message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert recorder.close() is None
    assert recorder.dropped >= 2


def test_a_short_salt_is_still_a_caller_error(tmp_path):
    from vetlayer.record import Recorder

    with pytest.raises(ValueError):
        Recorder(tmp_path / "a\x00b", salt=b"short")


class HalfWrite:
    """A file that writes half of each line and then fails, once."""

    def __init__(self, real):
        self.real = real
        self.failed = False

    def write(self, data):
        if not self.failed:
            self.failed = True
            self.real.write(bytes(data)[: len(data) // 2])
            raise OSError("disk went away")
        return self.real.write(data)

    def close(self):
        self.real.close()


def test_a_torn_line_stands_alone_and_the_last_line_is_session_end(session_):
    import json

    session_.recorder._file = HalfWrite(session_.recorder._file)
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session_.close()
    lines = session_.raw().decode().splitlines()
    bad = []
    for line in lines:
        try:
            json.loads(line)
        except ValueError:
            bad.append(line)
    assert len(bad) == 1
    assert json.loads(lines[-1])["kind"] == "session_end"
    assert lines[-2] == bad[0]


def test_a_clock_that_raises_gives_a_null_time_and_no_dropped_event(session_):
    def broken():
        raise RuntimeError("no clock")

    session_.recorder._clock = broken
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.recorder._clock = lambda: "not a time"
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session_.close()
    events = session_.events()
    assert [e["t"] for e in events[1:3]] == [None, None]
    assert [e["kind"] for e in events] == ["session_start", "request", "request", "session_end"]
    assert session_.recorder.dropped == 0
    assert events[-1]["t"] is None


def test_time_recovers_after_a_clock_failure(session_):
    good = session_.recorder._clock
    session_.recorder._clock = lambda: 1 / 0
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.recorder._clock = good
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    stamps = [e["t"] for e in session_.events()]
    assert stamps[2] is not None and stamps[1] is None


def test_a_monotonic_clock_that_raises_only_loses_ms(session_):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})

    def broken():
        raise RuntimeError("no clock")

    session_.recorder._monotonic = broken
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    response = session_.of_kind("response")[-1]
    assert response["method"] == "ping" and "ms" not in response


# Bounded work


def test_no_string_is_cleaned_or_classified_beyond_its_cap(session_, monkeypatch):
    import vetlayer.record as record

    seen = {"one_line": 0, "name": 0, "description": 0}
    clean = record.one_line
    classify = record.tool_class

    def watch_clean(text, limit=200):
        seen["one_line"] = max(seen["one_line"], len(text))
        return clean(text, limit)

    def watch_class(name, description, annotations=None):
        seen["name"] = max(seen["name"], len(name))
        seen["description"] = max(seen["description"], len(description))
        return classify(name, description, annotations)

    monkeypatch.setattr(record, "one_line", watch_clean)
    monkeypatch.setattr(record, "tool_class", watch_class)
    huge = "x" * 1_000_000
    session_.list_tools(
        [
            tool(huge, [huge]),
            tool("ok", [huge, "p" * 5000], description=huge),
            tool("ok_two", ["p"], description=huge),
        ]
    )
    session_.call(huge, {huge: huge})
    session_.call("ok", {huge: huge})
    assert seen["one_line"] <= 200
    assert seen["name"] <= 200
    assert seen["description"] <= 1000


# Oversized error events are shrunk


def test_an_oversized_error_event_is_shrunk_not_dropped(tmp_path, monkeypatch):
    import vetlayer.record as record

    monkeypatch.setattr(record, "MAX_LINE_BYTES", 400)
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "m" * 256}})
    response = session.of_kind("response")[-1]
    assert response["error"] == "<redacted:too-large>"
    assert response["ok"] is False and response["id"] == 1


# The descriptor is not leaked


def test_a_failing_fdopen_closes_the_descriptor(tmp_path, monkeypatch):
    import os

    from recording import SALT

    from vetlayer.record import Recorder

    opened, closed = [], []
    real_open, real_close = os.open, os.close

    def open_(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.append(descriptor)
        return descriptor

    def close_(descriptor):
        closed.append(descriptor)
        return real_close(descriptor)

    def fdopen(*args, **kwargs):
        raise OSError("no file object")

    monkeypatch.setattr(os, "open", open_)
    monkeypatch.setattr(os, "close", close_)
    monkeypatch.setattr(os, "fdopen", fdopen)
    recorder = Recorder(tmp_path, salt=SALT)
    recorder.message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    recorder.close()
    session_files = [d for d in opened if d in closed]
    assert session_files and set(opened) <= set(closed)


# The transport is a fixed choice


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_the_transport_is_written(tmp_path, transport):
    session = Session(tmp_path, transport=transport)
    assert session.events()[0]["transport"] == transport


def test_the_default_transport_is_stdio(session_):
    assert session_.events()[0]["transport"] == "stdio"


@pytest.mark.parametrize("transport", ["sse", "STDIO", "", None, 5, "stdio\n"])
def test_any_other_transport_is_refused(tmp_path, transport):
    from recording import SALT

    from vetlayer.record import Recorder

    with pytest.raises(ValueError):
        Recorder(tmp_path, salt=SALT, transport=transport)
    assert not (tmp_path / "sessions").exists()
