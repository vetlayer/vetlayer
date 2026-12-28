"""Each door of the recorder, with the edges that decide whether outside text gets through."""

import math

import pytest
from recording import BIKESHOP_TOOLS, Session, tool

from vetlayer.record import Allowlist

KEY = "<redacted:key>"


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path)


def allow(tmp_path, *entries):
    return Session(tmp_path, Allowlist.parse(entries))


def call_args(session, arguments, name="search_tickets"):
    session.list_tools()
    session.call(name, arguments)
    return session.of_kind("request")[-1].get("args")


# Door 1: method

METHODS = [
    ("tools/call", "tools/call"),
    ("tools/list", "tools/list"),
    ("initialize", "initialize"),
    ("ping", "ping"),
    ("sampling/createMessage", "sampling/createMessage"),
    ("tools/call\n", "other"),
    ("TOOLS/CALL", "other"),
    ("my/private/method", "other"),
    ("", "other"),
    (7, "other"),
    (None, "other"),
    (["tools/call"], "other"),
    ({"a": 1}, "other"),
]


@pytest.mark.parametrize(("sent", "written"), METHODS)
def test_method_door_for_requests(session, sent, written):
    session.client({"jsonrpc": "2.0", "id": 1, "method": sent})
    events = session.of_kind("request")
    if isinstance(sent, str):
        assert events[-1]["method"] == written
    else:
        assert session.of_kind("other") and not events


@pytest.mark.parametrize(("sent", "written"), [m for m in METHODS if isinstance(m[0], str)])
def test_method_door_for_notifications(session, sent, written):
    session.server({"jsonrpc": "2.0", "method": sent})
    assert session.of_kind("notification")[-1]["method"] == written


def test_method_door_for_a_response_is_the_door_of_the_request(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "secret/method"})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    assert session.of_kind("response")[-1]["method"] == "other"


# Door 2: id

IDS = [
    (0, 0),
    (7, 7),
    (-3, "#0"),
    (2**31 - 1, 2**31 - 1),
    (-(2**53 - 1), "#0"),
    (2**31, "#0"),
    (-(2**53), "#0"),
    (10**40, "#0"),
    ("abc", "#0"),
    ("", "#0"),
    (1.5, "#0"),
    (1.0, "#0"),
    (True, "#0"),
    (False, "#0"),
    (None, "#0"),
    ({"a": 1}, "#0"),
    ([1, 2], "#0"),
    (math.nan, "#0"),
]


@pytest.mark.parametrize(("sent", "written"), IDS)
def test_id_door(session, sent, written):
    session.server({"jsonrpc": "2.0", "id": sent, "result": {}})
    assert session.of_kind("response")[-1]["id"] == written
    assert type(session.of_kind("response")[-1]["id"]) is type(written)
    if type(sent) is int and 0 <= sent < 2**31:
        session.client({"jsonrpc": "2.0", "id": sent, "method": "ping"})
        assert session.of_kind("request")[-1]["id"] == written


def test_non_integer_ids_are_numbered_in_order_and_pair(session):
    session.client({"jsonrpc": "2.0", "id": "first", "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": "second", "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": "first", "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": "second", "result": {}})
    session.server({"jsonrpc": "2.0", "id": 1.5, "result": {}})
    ids = [event["id"] for event in session.events() if event["kind"] in ("request", "response")]
    assert ids == ["#0", "#1", "#0", "#1", "#2"]
    assert session.of_kind("response")[0]["method"] == "ping"


def test_an_id_that_is_true_is_not_the_integer_one(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": True, "result": {}})
    assert session.of_kind("request")[-1]["id"] == 1
    assert session.of_kind("response")[-1]["id"] == "#0"
    assert session.of_kind("response")[-1]["unpaired"] == "unknown"


# Door 3: tool


def test_unlisted_tool_is_written_as_unlisted(session):
    session.call("search_tickets", {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"


def test_tool_listed_after_the_call_is_unlisted_for_that_call(session):
    session.call("search_tickets", {})
    session.list_tools()
    session.call("search_tickets", {})
    assert [e["tool"] for e in session.of_kind("request") if e["method"] == "tools/call"] == [
        "<unlisted>",
        "search_tickets",
    ]


def test_tool_listed_by_the_client_does_not_count(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    session.client({"jsonrpc": "2.0", "id": 1, "result": {"tools": [tool("get_bike")]}})
    session.call("get_bike", {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"


def test_a_tools_result_that_answers_nothing_does_not_list(session):
    session.server({"jsonrpc": "2.0", "id": 9, "result": {"tools": [tool("get_bike")]}})
    session.call("get_bike", {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"
    assert not session.of_kind("tools")


def test_a_tools_error_does_not_list(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": -1, "message": "x"}})
    assert not session.of_kind("tools")


def test_a_name_that_cleaning_would_change_is_not_listed_by_name(session):
    session.list_tools([tool("get\x1b[2K_bike\nsecond line"), tool("get_bike")])
    session.call("get\x1b[2K_bike\nsecond line", {})
    session.call("get_bike\nsecond line", {})
    session.call("get_bike", {})
    calls = [e for e in session.of_kind("request") if e["method"] == "tools/call"]
    assert [e["tool"] for e in calls] == ["<unlisted>", "<unlisted>", "get_bike"]
    event = session.of_kind("tools")[0]
    assert [t["name"] for t in event["tools"]] == ["get_bike"] and event["unclean"] == 1


def test_a_tool_name_over_200_characters_is_not_listed(session):
    session.list_tools([tool("a" * 300), tool("a" * 200)])
    assert [t["name"] for t in session.of_kind("tools")[0]["tools"]] == ["a" * 200]
    session.call("a" * 300, {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"


@pytest.mark.parametrize("name", [None, 5, ["get_bike"], {"a": 1}, "", "nope"])
def test_a_tool_name_that_is_not_a_listed_string(session, name):
    session.list_tools()
    session.call(name, {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"


def test_tools_event_has_name_class_and_params_never_descriptions(session):
    secret = "Deletes everything for ZQDESCQZ"
    session.list_tools(
        [
            tool("search_tickets", ["query"], description=secret),
            tool("delete_ticket", ["ticket_id"], annotations={"readOnlyHint": True}),
            tool("ticket_things", ["x"]),
        ]
    )
    event = session.of_kind("tools")[0]
    assert event["tools"] == [
        {"name": "search_tickets", "class": "read"},
        {"name": "delete_ticket", "class": "read"},
        {"name": "ticket_things", "class": None},
    ]
    assert event["params"] == {
        "search_tickets": ["query"],
        "delete_ticket": ["ticket_id"],
        "ticket_things": ["x"],
    }
    assert b"ZQDESCQZ" not in session.raw()


def test_tools_limits_without_the_size_fallback(session):
    session.list_tools([tool(f"t{i}", [f"p{j}" for j in range(60)]) for i in range(30)])
    event = session.of_kind("tools")[0]
    assert all(len(v) == 50 for v in event["params"].values())
    session.list_tools([tool("n" * 200, ["q" * 200])])
    event = session.of_kind("tools")[1]
    assert event["params"] == {"n" * 200: ["q" * 200]}


def test_at_most_2000_tools_are_listed_or_remembered(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool(f"t{i}") for i in range(2100)])
    session.call("t1999", {})
    session.call("t2000", {})
    calls = [e["tool"] for e in session.of_kind("request") if e["method"] == "tools/call"]
    assert calls == ["t1999", "<unlisted>"]


def test_a_tool_that_is_not_valid_is_not_listed(session):
    session.list_tools([{"name": "get_bike"}, "get_bike", None, tool("search_tickets")])
    assert [t["name"] for t in session.of_kind("tools")[0]["tools"]] == ["search_tickets"]


# Door 4: argument keys


def test_declared_keys_are_kept_and_undeclared_are_counted(session):
    args = call_args(session, {"query": "q1", "status": 2, "bogus": 1, "other bogus": [1]})
    assert args == {"query": "<redacted:2>", "status": "<redacted:number>", KEY: 2}


def test_a_key_declared_for_another_tool_only_is_counted(session):
    args = call_args(session, {"ticket_id": "t", "query": "q"}, name="search_tickets")
    assert args == {"query": "<redacted:1>", KEY: 1}
    args = call_args(session, {"ticket_id": "t", "query": "q"}, name="delete_ticket")
    assert args == {"ticket_id": "<redacted:1>", KEY: 1}


def test_an_unlisted_tool_has_no_keys_at_all(session):
    session.call("never_listed", {"a": 1, "b": 2})
    assert session.of_kind("request")[-1]["args"] == {KEY: 2}


def test_a_declared_key_that_cleaning_would_change_is_not_declared(session):
    session.list_tools([tool("get_bike", ["bike\nid"])])
    session.call("get_bike", {"bike\nid": "xx", "bike": "yyy"})
    assert session.of_kind("request")[-1]["args"] == {KEY: 2}


def test_a_declared_name_that_cleans_to_nothing_is_not_declared(session):
    session.list_tools([tool("get_bike", ["\x00", "\n", "bike_id"])])
    session.call("get_bike", {"\x00": "a", "\n": "b", "bike_id": "c"})
    assert session.of_kind("request")[-1]["args"] == {"bike_id": "<redacted:1>", KEY: 2}
    assert session.of_kind("tools")[0]["params"] == {"get_bike": ["bike_id"]}
    assert session.of_kind("tools")[0]["params_unclean"] == {"get_bike": 2}


def test_no_declared_properties_means_no_keys(session):
    session.list_tools([tool("get_bike")])
    session.call("get_bike", {"anything": 1})
    assert session.of_kind("request")[-1]["args"] == {KEY: 1}


def test_a_declared_name_equal_to_the_marker_key_is_never_kept(session):
    session.list_tools([tool("get_bike", [KEY, "bike_id"])])
    session.call("get_bike", {KEY: "x", "bike_id": "y"})
    args = session.of_kind("request")[-1]["args"]
    assert args == {"bike_id": "<redacted:1>", KEY: 1}


def test_arguments_that_are_not_an_object_are_a_marker(session):
    session.list_tools()
    session.call("search_tickets", ["a", "b"])
    session.call("search_tickets", "text")
    session.call("search_tickets", 5)
    assert [e["args"] for e in session.of_kind("request")[-3:]] == [
        "<redacted:array:2>",
        "<redacted:4>",
        "<redacted:number>",
    ]


def test_missing_arguments_are_an_empty_object(session):
    session.list_tools()
    session.call("search_tickets")
    assert session.of_kind("request")[-1]["args"] == {}


# Door 5: values

VALUES = [
    ("secret", "<redacted:6>"),
    ("", "<redacted:0>"),
    ("é中", "<redacted:2>"),
    (12, "<redacted:number>"),
    (1.5, "<redacted:number>"),
    (True, "<redacted:bool>"),
    (None, "<redacted:null>"),
    ({"a": 1, "b": 2}, "<redacted:object:2>"),
    ([1, 2, 3], "<redacted:array:3>"),
    ({}, "<redacted:object:0>"),
    ([], "<redacted:array:0>"),
]


@pytest.mark.parametrize(("value", "marker"), VALUES)
def test_values_are_markers_with_an_empty_allowlist(session, value, marker):
    assert call_args(session, {"query": value}) == {"query": marker}


KEPT = [
    ("open", "open"),
    ("", ""),
    ("x" * 256, "x" * 256),
    ("x" * 257, "<redacted:257>"),
    ("a\x00b\u202e\u2028", "a\x00b\u202e\u2028"),
    (0, 0),
    (-4, -4),
    (2**31 - 1, 2**31 - 1),
    (2**53, "<redacted:number>"),
    (10**30, "<redacted:number>"),
    (1.25, 1.25),
    (math.nan, "<redacted:number>"),
    (math.inf, "<redacted:number>"),
    (-math.inf, "<redacted:number>"),
    (True, True),
    (False, False),
    (None, None),
    ({"a": 1}, "<redacted:object:1>"),
    ([1, 2], "<redacted:array:2>"),
]


@pytest.mark.parametrize(("value", "written"), KEPT)
def test_an_allowlisted_scalar_is_kept_within_its_limits(tmp_path, value, written):
    session = allow(tmp_path, "*:args.status")
    args = call_args(session, {"status": value, "query": value})
    assert args["status"] == written
    assert type(args["status"]) is type(written)
    assert args["query"] != written or isinstance(written, str) and written.startswith("<")


def test_a_lone_surrogate_in_a_kept_string_is_written_as_an_escape(tmp_path):
    session = allow(tmp_path, "*:args.status")
    args = call_args(session, {"status": "a\ud800b\udfffc"})
    assert args == {"status": "a\ud800b\udfffc"}
    assert b"\\ud800" in session.raw()
    assert all(byte < 0x80 for byte in session.raw())


def test_an_allowlist_for_one_tool_does_not_cover_another(tmp_path):
    session = allow(tmp_path, "search_tickets:args.limit", "delete_ticket:args.confirm")
    session.list_tools()
    session.call("search_tickets", {"query": "q", "limit": 5})
    session.call("delete_ticket", {"ticket_id": "t", "confirm": True, "limit": 5})
    one, two = session.of_kind("request")[-2:]
    assert one["args"] == {"query": "<redacted:1>", "limit": 5}
    assert two["args"] == {"ticket_id": "<redacted:1>", "confirm": True, KEY: 1}


def test_an_allowlisted_path_does_not_unlock_an_undeclared_key(tmp_path):
    session = allow(tmp_path, "*:args.sneaky")
    assert call_args(session, {"sneaky": "yes", "query": "q"}) == {"query": "<redacted:1>", KEY: 1}


def test_a_container_is_descended_only_along_allowlisted_paths(tmp_path):
    session = allow(tmp_path, "*:args.filter.state", "*:args.filter.owner.name")
    args = call_args(
        session,
        {
            "filter": {
                "state": "open",
                "owner": {"name": "Pat", "email": "pat@example.invalid", "id": 4},
                "tags": ["a", "b"],
                "note": "secret",
            }
        },
    )
    assert args == {"filter": {"state": "open", "owner": {"name": "Pat", KEY: 2}, KEY: 2}}


def test_a_container_at_an_allowlisted_path_is_not_kept_whole(tmp_path):
    session = allow(tmp_path, "*:args.filter")
    args = call_args(session, {"filter": {"a": "secret"}, "items": ["x", "y"]})
    assert args == {"filter": "<redacted:object:1>", "items": "<redacted:array:2>"}


def test_arrays_are_traversed_transparently(tmp_path):
    session = allow(tmp_path, "*:args.items.sku", "*:args.items.qty")
    args = call_args(
        session,
        {
            "items": [
                {"sku": "B-1", "qty": 2, "note": "private"},
                {"sku": "B-2"},
                ["nested", {"sku": "B-3", "x": 1}],
                "loose string",
                7,
            ]
        },
    )
    assert args == {
        "items": [
            {"sku": "B-1", "qty": 2, KEY: 1},
            {"sku": "B-2"},
            ["<redacted:6>", {"sku": "B-3", KEY: 1}],
            "<redacted:12>",
            "<redacted:number>",
        ]
    }


def test_an_array_at_an_allowlisted_leaf_is_its_marker(tmp_path):
    session = allow(tmp_path, "*:args.ids")
    assert call_args(session, {"ids": [1, "a", None, [2], {"k": 1}]}) == {
        "ids": "<redacted:array:5>"
    }


def chain(length, leaf):
    """{"k1": {"k2": ... {"k<length>": leaf}}}"""
    value = leaf
    for level in range(length, 0, -1):
        value = {f"k{level}": value}
    return value


def dotted(length):
    return ".".join(f"k{level}" for level in range(1, length + 1))


def test_a_scalar_at_depth_eight_is_kept(tmp_path):
    # args is depth 0, `filter` depth 1, and the value of k<n> is depth n + 1.
    session = allow(tmp_path, f"*:args.filter.{dotted(7)}")
    assert call_args(session, {"filter": chain(7, "leaf")}) == {"filter": chain(7, "leaf")}


def test_a_scalar_at_depth_nine_is_a_marker(tmp_path):
    session = allow(tmp_path, f"*:args.filter.{dotted(8)}")
    args = call_args(session, {"filter": chain(8, "leaf")})
    assert args == {"filter": chain(7, {"k8": "<redacted:4>"})}


def test_an_object_at_depth_nine_is_a_marker_and_not_entered(tmp_path):
    session = allow(tmp_path, f"*:args.filter.{dotted(9)}")
    args = call_args(session, {"filter": chain(9, "leaf")})
    assert args == {"filter": chain(7, {"k8": "<redacted:object:1>"})}
    assert b"leaf" not in session.raw()


def test_node_201_is_a_marker(tmp_path):
    session = allow(tmp_path, "*:args.items.sku")
    args = call_args(session, {"items": [{"sku": f"s{i}"} for i in range(150)]})
    items = args["items"]
    kept = [item for item in items if isinstance(item, dict) and "sku" in item]
    # args (1) + items (2) + 2 nodes per element: 99 whole elements fit
    assert len(kept) == 99
    assert items[99] == "<redacted:array:51>"
    assert len(items) == 100


def test_a_mapping_with_many_keys_is_counted_not_listed(tmp_path):
    session = allow(tmp_path, "*:args.filter.a")
    args = call_args(session, {"filter": {f"k{i}": i for i in range(1000)} | {"a": "kept"}})
    assert args == {"filter": {"a": "kept", KEY: 1000}}


# Results and errors


def test_a_tool_call_result_has_content_lengths_and_redacted_structure(tmp_path):
    session = allow(tmp_path, "search_tickets:result.total", "*:result.rows.state")
    session.list_tools()
    request_id = session.call("search_tickets", {"query": "q"})
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": [
                    {"type": "text", "text": "hello there"},
                    {"type": "image", "data": "AAAA", "mimeType": "image/png"},
                    {"type": "weird", "text": "no"},
                    {"type": "audio", "data": "abcdef"},
                    {"type": "resource", "resource": {"uri": "x://y"}},
                    {"type": "resource_link", "uri": "x://y"},
                    "garbage",
                ],
                "structuredContent": {
                    "total": 3,
                    "rows": [{"state": "open", "who": "Pat"}, {"state": "done"}],
                    "secret": "s",
                },
            },
        }
    )
    event = session.of_kind("response")[-1]
    assert event["tool"] == "search_tickets"
    assert event["ok"] is True
    assert event["content"] == [
        {"type": "text", "len": 11},
        {"type": "image", "len": 4},
        {"type": "other", "len": 2},
        {"type": "audio", "len": 6},
        {"type": "resource", "len": 0},
        {"type": "resource_link", "len": 0},
        {"type": "other", "len": 0},
    ]
    assert event["result"] == {
        "total": 3,
        "rows": [{"state": "open", KEY: 1}, {"state": "done"}],
        KEY: 1,
    }


def test_content_is_capped_at_twenty_blocks(session):
    session.list_tools()
    request_id = session.call("get_bike", {})
    session.result(request_id, {"content": [{"type": "text", "text": "ab"}] * 25})
    event = session.of_kind("response")[-1]
    assert len(event["content"]) == 20
    assert event["content_more"] == 5


def test_structured_content_that_is_not_an_object_is_left_out(session):
    session.list_tools()
    request_id = session.call("get_bike", {})
    session.result(request_id, {"content": [], "structuredContent": [1, 2]})
    assert "result" not in session.of_kind("response")[-1]


def test_is_error_makes_the_response_not_ok(session):
    session.list_tools()
    request_id = session.call("get_bike", {})
    session.result(request_id, {"content": [{"type": "text", "text": "bad"}], "isError": True})
    event = session.of_kind("response")[-1]
    assert event["ok"] is False
    facts = {"words": 1, "names_tool": False, "names_param": False, "names_called_tool": False}
    assert event["error"] == {"code": None, "message": "<redacted:null>", **facts}
    assert event["content"] == [{"type": "text", "len": 3}]


def test_is_error_must_be_exactly_true(session):
    session.list_tools()
    request_id = session.call("get_bike", {})
    session.result(request_id, {"content": [], "isError": "true"})
    assert session.of_kind("response")[-1]["ok"] is True


def test_jsonrpc_error_has_code_and_redacted_message(session):
    session.list_tools()
    request_id = session.call("get_bike", {})
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32602, "message": "bad bike", "data": {"x": "secret"}},
        }
    )
    event = session.of_kind("response")[-1]
    assert event["ok"] is False
    facts = {"words": 2, "names_tool": False, "names_param": False, "names_called_tool": False}
    assert event["error"] == {"code": -32602, "message": "<redacted:8>", **facts}
    assert "content" not in event and b"secret" not in session.raw()


@pytest.mark.parametrize("error", ["ZQTEXTQZ", 5, [1], {}, {"message": ["ZQTEXTQZ"]}])
def test_error_shapes_never_leak(session, error):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": error})
    assert session.of_kind("response")[-1]["ok"] is False
    assert b"ZQTEXTQZ" not in session.raw()


def test_a_null_error_beside_a_result_is_not_plain(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": None, "result": {}})
    assert session.of_kind("response") == []
    assert session.last()["kind"] == "other"


def test_a_null_error_alone_is_a_response_that_is_ok(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": None})
    assert session.of_kind("response")[-1]["ok"] is True


def test_error_message_allowlisted_for_one_tool_only(tmp_path):
    session = allow(tmp_path, "get_bike:error.message")
    session.list_tools()
    for name in ("get_bike", "search_tickets"):
        request_id = session.call(name, {})
        session.server(
            {"jsonrpc": "2.0", "id": request_id, "error": {"code": 1, "message": "not found"}}
        )
    one, two = session.of_kind("response")[-2:]
    assert one["error"]["message"] == "not found"
    assert two["error"]["message"] == "<redacted:9>"


def test_error_message_for_every_tool_covers_other_methods_too(tmp_path):
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "nope"}})
    assert session.of_kind("response")[-1]["error"]["message"] == "nope"


def test_the_error_message_is_kept_only_when_short(tmp_path):
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "m" * 257}})
    assert session.of_kind("response")[-1]["error"]["message"] == "<redacted:257>"


def test_error_data_is_never_written(tmp_path):
    session = allow(tmp_path, "*:error.message", "*:result.data")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server(
        {"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "m", "data": "ZQDATAQZ"}}
    )
    assert b"ZQDATAQZ" not in session.raw()


def test_result_paths_are_tool_specific(tmp_path):
    session = allow(tmp_path, "get_bike:result.frame")
    session.list_tools()
    for name in ("get_bike", "search_tickets"):
        request_id = session.call(name, {})
        session.result(request_id, {"structuredContent": {"frame": "M"}, "content": []})
    one, two = session.of_kind("response")[-2:]
    assert one["result"] == {"frame": "M"}
    assert two["result"] == "<redacted:object:1>"


# Door 6: names and versions

NAMES = [
    ("claude-code", "claude-code"),
    ("Acme Agent (beta) 2.1+x/y_z", "Acme Agent (beta) 2.1+x/y_z"),
    ("1.2.3", "1.2.3"),
    ("a" * 64, "a" * 64),
    ("a" * 65, "<redacted:65>"),
    ("-leading", "<redacted:8>"),
    (" space", "<redacted:6>"),
    ("trailing\n", "<redacted:9>"),
    ("bad\x1b[2K", "<redacted:7>"),
    ("evil;rm", "<redacted:7>"),
    ("ünï", "<redacted:3>"),
    ("", "<redacted:0>"),
    (5, "<redacted:number>"),
    (None, "<redacted:null>"),
    ({"a": 1}, "<redacted:object:1>"),
]


@pytest.mark.parametrize(("sent", "written"), NAMES)
def test_client_and_server_names_and_versions(session, sent, written):
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": sent, "version": sent}},
        }
    )
    session.server(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"serverInfo": {"name": sent, "version": sent}},
        }
    )
    assert session.of_kind("request")[-1]["client"] == {"name": written, "version": written}
    assert session.of_kind("response")[-1]["server"] == {"name": written, "version": written}


PROTOCOLS = [
    ("2025-06-18", "2025-06-18"),
    ("2024-11-05", "2024-11-05"),
    ("1", "1"),
    ("1.2", "1.2"),
    ("1.2.3", "1.2.3"),
    ("1.2.3.4", "other"),
    ("2025-6-18", "other"),
    ("2025-06-18\n", "other"),
    ("\u0662\u0660\u0662\u0665-06-18", "other"),
    ("latest", "other"),
    (20250618, "other"),
    (None, "other"),
]


@pytest.mark.parametrize(("sent", "written"), PROTOCOLS)
def test_protocol_door(session, sent, written):
    session.client(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": sent}}
    )
    session.server({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": sent}})
    assert session.of_kind("request")[-1]["protocol"] == written
    assert session.of_kind("response")[-1]["protocol"] == written


def test_capabilities_are_filtered_and_sorted(session):
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "capabilities": {
                    "sampling": {"secret": 1},
                    "roots": {},
                    "ZQCAPQZ": {},
                    "elicitation": None,
                    "Roots": 1,
                }
            },
        }
    )
    event = session.of_kind("request")[-1]
    assert event["capabilities"] == ["elicitation", "roots", "sampling"]
    assert event["capabilities_other"] == 2
    assert b"ZQCAPQZ" not in session.raw()


def test_capabilities_without_unknown_names_has_no_count(session):
    params = {"capabilities": {"roots": {}}}
    session.client({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params})
    assert "capabilities_other" not in session.of_kind("request")[-1]


@pytest.mark.parametrize("capabilities", [None, [], "roots", 5, ["roots"]])
def test_capabilities_that_are_not_an_object(session, capabilities):
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"capabilities": capabilities},
        }
    )
    assert session.of_kind("request")[-1]["capabilities"] == []


@pytest.mark.parametrize("params", [{"clientInfo": "x"}, {"clientInfo": [1]}, {}])
def test_initialize_with_odd_params_does_not_crash(session, params):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params})
    event = session.of_kind("request")[-1]
    assert event["method"] == "initialize"
    assert event["capabilities"] == []


@pytest.mark.parametrize("params", [None, [], "x", 5])
def test_initialize_with_params_that_are_not_an_object_is_not_plain(session, params):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params})
    assert session.of_kind("request") == []
    assert session.last()["kind"] == "other"


# Door 7: content types are covered with the tool call result above.


def test_bike_tools_constant_is_used():
    assert [t["name"] for t in BIKESHOP_TOOLS] == ["search_tickets", "delete_ticket", "get_bike"]
