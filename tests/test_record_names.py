"""Names that pass the tool-list door, the tools event, and exact matching of tool entries."""

import pytest
from recording import Session, tool

from vetlayer.record import Allowlist


def allow(tmp_path, *entries):
    return Session(tmp_path, Allowlist.parse(list(entries)))


@pytest.fixture
def session_(tmp_path):
    return Session(tmp_path)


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


NOT_ASCII = {
    "combining grapheme joiner": "\u034f",
    "variation selector": "\ufe0f",
    "variation selector supplement": "\U000e0100",
    "hangul filler": "\u3164",
    "hangul choseong filler": "\u115f",
    "braille blank": "\u2800",
    "combining acute": "e\u0301",
    "cyrillic a": "\u0430",
    "nfc e acute": "\u00e9",
    "nfd e acute": "e\u0301",
    "cjk": "\u4e2d",
    "no-break space": "\u00a0",
    "tab": "\t",
    "delete": "\x7f",
}


@pytest.mark.parametrize("char", list(NOT_ASCII.values()), ids=list(NOT_ASCII))
def test_a_name_with_a_non_ascii_or_invisible_character_is_unclean(session_, char):
    name = f"get{char}bike"
    session_.list_tools([tool(name, ["ok", name]), tool("get_bike", [name])])
    event = session_.of_kind("tools")[0]
    assert event["tools"] == [{"name": "get_bike", "class": "read"}]
    assert event["unclean"] == 1
    assert event["params"] == {"get_bike": []}
    assert event["params_unclean"] == {"get_bike": 1}
    session_.call(name, {})
    assert session_.of_kind("request")[-1]["tool"] == "<unlisted>"
    assert all(byte < 0x80 for byte in session_.raw())


@pytest.mark.parametrize("name", ["get bike", "Get-Bike.v2", "a", "~!#"])
def test_a_name_of_printable_ascii_is_clean(session_, name):
    session_.list_tools([tool(name, [name])])
    event = session_.of_kind("tools")[0]
    assert [t["name"] for t in event["tools"]] == [name]
    assert event["params"] == {name: [name]}


@pytest.mark.parametrize("name", ["get  bike", " get", "get ", "get\u2003bike", "", " "])
def test_spacing_that_is_not_a_single_space_is_unclean(session_, name):
    session_.list_tools([tool(name or "x", [name]), tool("ok")])
    event = session_.of_kind("tools")[0]
    assert event["params"].get(name or "x", []) == []


def test_every_entry_that_is_not_registered_is_counted(session_):
    session_.list_tools(
        [
            None,
            5,
            "get_bike",
            ["get_bike"],
            {"name": 7, "inputSchema": {}},
            {"name": "no_schema"},
            {"name": "get\u200bbike", "inputSchema": {}},
            tool("good"),
        ]
    )
    event = session_.of_kind("tools")[0]
    assert [t["name"] for t in event["tools"]] == ["good"]
    assert event["unclean"] == 7


def test_entries_past_the_tool_limit_are_counted(session_):
    session_.list_tools([tool(f"t{i}") for i in range(2100)])
    event = session_.of_kind("tools")[0]
    assert event["unclean"] == 100


def test_a_large_tools_event_is_never_lost_whole(session_):
    tools = [tool(f"{i:03d}" + "n" * 197, ["bad\n"]) for i in range(400)]
    session_.list_tools(tools)
    events = session_.of_kind("tools")
    assert len(events) == 1
    assert max(len(line) for line in session_.raw().splitlines()) <= 64 * 1024
    event = events[0]
    assert event["tools"] == "<redacted:array:400>" and event["params"] == "<redacted:too-large>"
    session_.call("000" + "n" * 197, {})
    assert session_.of_kind("request")[-1]["tool"] == "000" + "n" * 197


def test_the_first_step_drops_only_the_unclean_property_counts(session_):
    tools = [tool(f"{i:04d}" + "n" * 36, ["x\n"]) for i in range(500)]
    session_.list_tools(tools)
    event = session_.of_kind("tools")[0]
    assert len(event["tools"]) == 500 and "params_unclean" not in event
    assert event["params"] == {t["name"]: [] for t in tools}


def test_the_second_step_drops_the_property_lists(session_):
    tools = [tool(f"{i:04d}" + "n" * 36, []) for i in range(600)]
    session_.list_tools(tools)
    event = session_.of_kind("tools")[0]
    assert len(event["tools"]) == 600 and event["params"] == "<redacted:too-large>"


@pytest.mark.parametrize(
    ("value", "plain"),
    [
        ("", False),
        ("a", True),
        ("a" * 64, True),
        ("a" * 65, False),
        ("a\n", False),
        ("\na", False),
        (" a", False),
        ("a b.c_d/e+f(g)-h", True),
        ("caf\u00e9", False),
        (None, False),
        (5, False),
        (b"abc", False),
    ],
)
def test_is_plain_identity_says_whether_the_recorder_writes_a_name_unchanged(value, plain):
    from vetlayer.record import _identity, is_plain_identity

    assert is_plain_identity(value) is plain
    assert (_identity(value) == value) is plain


def test_is_plain_identity_refuses_a_str_subclass():
    from vetlayer.record import is_plain_identity

    class Name(str):
        pass

    assert is_plain_identity(Name("abc")) is False
