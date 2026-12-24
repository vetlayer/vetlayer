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
