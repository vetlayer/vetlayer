"""A `tools/call` request event carries the class of the tool, from the registry."""

from recording import Session, tool

READ = tool("get_bike", ["bike_id"])
WRITE = tool("delete_ticket", ["ticket_id"])


def call_events(session):
    return [e for e in session.of_kind("request") if e["method"] == "tools/call"]


def test_calls_to_listed_tools_carry_their_class(tmp_path):
    session = Session(tmp_path)
    session.list_tools([READ, WRITE])
    session.call("get_bike", {})
    session.call("delete_ticket", {})
    first, second = call_events(session)
    assert first["class"] == "read"
    assert second["class"] == "write"


def test_an_unlisted_call_has_no_class(tmp_path):
    session = Session(tmp_path)
    session.list_tools([READ])
    session.call("fly_to_the_moon", {})
    session.call("get_bike\nx", {})
    for event in call_events(session):
        assert event["tool"] == "<unlisted>"
        assert "class" not in event


def test_the_latest_listing_wins_when_a_class_flips(tmp_path):
    session = Session(tmp_path)
    session.list_tools([READ])
    session.call("get_bike", {})
    flipped = tool("get_bike", ["bike_id"], annotations={"destructiveHint": True})
    session.list_tools([flipped])
    session.call("get_bike", {})
    first, second = call_events(session)
    assert (first["class"], second["class"]) == ("read", "write")


def test_a_tool_that_leaves_a_later_list_keeps_its_last_class(tmp_path):
    session = Session(tmp_path)
    session.list_tools([WRITE])
    session.list_tools([READ])
    session.call("delete_ticket", {})
    assert call_events(session)[0]["class"] == "write"


def test_calls_carry_class_when_the_tools_event_shrank_to_a_size_marker(tmp_path):
    session = Session(tmp_path)
    many = [tool(f"get_item_{n:04d}_" + "x" * 120, ["a"]) for n in range(900)]
    many.append(WRITE)
    session.list_tools(many)
    assert session.of_kind("tools")[0]["params"] == "<redacted:too-large>"
    session.call("delete_ticket", {})
    session.call(many[0]["name"], {})
    first, second = call_events(session)
    assert (first["class"], second["class"]) == ("write", "read")


def test_the_class_is_always_a_fixed_string(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool("ping_thing", ["a"], description="read <redacted:9> SECRET")])
    session.call("ping_thing", {})
    assert call_events(session)[0].get("class") in {"read", "write", None}
