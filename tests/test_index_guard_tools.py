"""What the index holds of the `guard` events: the table `guarded_tools`, with whether a recorded
tool list of the session names the tool, and beside it `sessions.tool_lists`, how many tool lists
of the session are recorded by name.

The sessions are made by the real recorder; the hostile ones are those files with one value
changed.
"""

import pytest
from index_sessions import FIRST_LIST, initialize, main_session, table
from recording import Session, tool
from test_index_guard import rewritten

from vetlayer import config, index
from vetlayer.index import SCHEMA_VERSION, TABLE_NAMES, reindex

NAMES = frozenset({"delete_ticket", "retired_tool"})


def guarded(directory, names=NAMES) -> Session:
    session = Session(directory, token_param="confirm_token", guarded_tools=names)
    initialize(session)
    return session


def closed(directory, names=NAMES) -> Session:
    session = guarded(directory, names)
    session.close()
    return session


def names_of(directory) -> list[str]:
    return [row["name"] for row in table(directory / "index.db", "guarded_tools")]


def listed_of(directory) -> dict[str, int]:
    """For each guarded name, whether a recorded tool list of the session names it."""
    return {row["name"]: row["listed"] for row in table(directory / "index.db", "guarded_tools")}


def lists_of(directory) -> list[int]:
    return [row["tool_lists"] for row in table(directory / "index.db", "sessions")]


def test_the_table_is_one_of_this_version():
    assert SCHEMA_VERSION == 7
    assert TABLE_NAMES[-2:] == ("guarded_tools", "built_from")


# What a file cannot make the table hold


@pytest.mark.parametrize("value", [None, "delete_ticket", 7, {"delete_ticket": 1}, True])
def test_a_guard_event_without_a_list_is_a_skipped_line(tmp_path, value):
    closed(tmp_path)

    def edit(events):
        events[1]["tools"] = value

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1
    assert names_of(tmp_path) == []


def test_a_guard_event_without_the_field_is_a_skipped_line(tmp_path):
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events[1].pop("tools"))
    assert reindex(tmp_path).lines_skipped == 1
    assert names_of(tmp_path) == []


@pytest.mark.parametrize("value", [7, None, "", "n" * 201, "\ud800", ["x"], {"name": "x"}])
def test_a_value_that_is_no_text_of_a_name_is_left_out(tmp_path, value):
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events[1]["tools"].append(value))
    assert reindex(tmp_path).lines_skipped == 0
    assert names_of(tmp_path) == ["delete_ticket", "retired_tool"]


@pytest.mark.parametrize("value", ["a\x00b", "red\x1b[31m", "line\nend", "\x7f", "n" * 200])
def test_any_other_text_is_a_name_whatever_its_characters(tmp_path, value):
    """The name is in the file, so the index does not leave it out without a word."""
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events[1]["tools"].append(value))
    assert reindex(tmp_path).lines_skipped == 0
    assert names_of(tmp_path) == sorted(["delete_ticket", "retired_tool", value])


def test_a_quote_is_data_and_a_repeated_name_is_one_row(tmp_path):
    nasty = "x'); DROP TABLE calls; --"
    closed(tmp_path)

    def edit(events):
        events[1]["tools"] += [nasty, nasty, "delete_ticket"]
        events.insert(2, {**events[1], "seq": 2})

    rewritten(tmp_path, edit)
    reindex(tmp_path)
    assert names_of(tmp_path) == ["delete_ticket", "retired_tool", nasty]


def test_the_names_of_a_session_are_capped_and_the_line_past_the_cap_is_counted(
    tmp_path, monkeypatch
):
    assert index.MAX_SESSION_GUARDED == config.MAX_GUARD_TOOLS
    monkeypatch.setattr(index, "MAX_SESSION_GUARDED", 2)
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events[1]["tools"].extend(["one_more", "delete_ticket"]))
    assert reindex(tmp_path).lines_skipped == 1
    assert names_of(tmp_path) == ["delete_ticket", "retired_tool"]


def test_a_guard_event_after_the_session_end_is_skipped(tmp_path):
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events.append(events.pop(1)))
    assert reindex(tmp_path).lines_skipped == 1
    assert names_of(tmp_path) == []


def test_the_names_make_no_tool_seen_and_no_listing(tmp_path):
    """A name of the config is neither listed by a server nor called."""
    closed(tmp_path)
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "tools_seen") == []
    assert table(tmp_path / "index.db", "session_tools") == []


# What the table and the column hold


def test_the_rows_are_the_names_of_the_session(tmp_path):
    session = closed(tmp_path)
    assert reindex(tmp_path).lines_skipped == 0
    name = session.recorder.session_id
    assert table(tmp_path / "index.db", "guarded_tools") == [
        {"session": name, "name": "delete_ticket", "listed": 0},
        {"session": name, "name": "retired_tool", "listed": 0},
    ]


def test_names_that_take_several_events_are_all_there(tmp_path):
    names = {f"{n:04}" + "é" * 196 for n in range(config.MAX_GUARD_TOOLS)}
    session = closed(tmp_path, frozenset(names))
    assert len(session.of_kind("guard")) > 2
    assert reindex(tmp_path).lines_skipped == 0
    assert names_of(tmp_path) == sorted(names)


def test_a_session_without_the_guard_has_no_rows(tmp_path):
    main_session(tmp_path)
    reindex(tmp_path)
    assert names_of(tmp_path) == []
    assert lists_of(tmp_path) == [2]


def test_a_session_without_a_tool_list_has_a_count_of_zero(tmp_path):
    closed(tmp_path)
    reindex(tmp_path)
    assert lists_of(tmp_path) == [0]


def test_an_empty_tool_list_is_a_recorded_one(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([])
    session.close()
    reindex(tmp_path)
    assert lists_of(tmp_path) == [1]


def test_a_tool_list_that_shrank_to_a_size_marker_is_not_counted(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([tool(f"{n:04}" + "x" * 196, []) for n in range(500)])
    session.list_tools(FIRST_LIST)
    session.close()
    first, second = session.of_kind("tools")
    assert isinstance(first["tools"], str) and isinstance(second["tools"], list)
    reindex(tmp_path)
    assert lists_of(tmp_path) == [1]


# Whether a recorded tool list of the session names the tool

SPACES = [chr(n) for n in (0xA0, 0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000)]


def test_the_spaces_are_those_the_config_takes_and_a_printable_name_has_not():
    """The config takes a name with any of 16 space characters beside U+0020."""
    taken = [
        chr(n)
        for n in range(0x110000)
        if not chr(n).isprintable() and not 0xD800 <= n < 0xE000 and not config._unseen(chr(n))
    ]
    assert taken == SPACES and len(SPACES) == 16


@pytest.mark.parametrize("space", SPACES, ids=lambda space: f"U+{ord(space):04X}")
def test_a_guarded_name_with_a_space_of_any_kind_is_kept_and_is_listed_only_as_it_is(
    tmp_path, space
):
    name = f"delete{space}ticket"
    session = guarded(tmp_path, {name, "delete_ticket"})
    session.list_tools(FIRST_LIST)
    session.close()
    assert reindex(tmp_path).lines_skipped == 0
    assert listed_of(tmp_path) == {name: 0, "delete_ticket": 1}

    def edit(events):
        (listing,) = [event for event in events if event["kind"] == "tools"]
        listing["tools"][0]["name"] = name

    rewritten(tmp_path, edit)
    reindex(tmp_path)
    assert listed_of(tmp_path) == {name: 1, "delete_ticket": 1}
    assert name not in [row["name"] for row in table(tmp_path / "index.db", "session_tools")]


@pytest.mark.parametrize("entry", ["delete_ticket", ["delete_ticket"], 7, None, {"name": 7}, {}])
def test_an_entry_that_is_no_tool_lists_nothing(tmp_path, entry):
    session = guarded(tmp_path)
    session.list_tools([])
    session.close()
    rewritten(tmp_path, lambda events: events[-2]["tools"].append(entry))
    assert reindex(tmp_path).lines_skipped == 0
    assert listed_of(tmp_path) == {"delete_ticket": 0, "retired_tool": 0}


@pytest.mark.parametrize("name", ["Delete_ticket", "delete_ticket ", "delete_tickets", "delete"])
def test_a_name_that_is_not_exactly_the_guarded_one_does_not_list_it(tmp_path, name):
    session = guarded(tmp_path)
    session.list_tools([tool("x", [])])
    session.close()
    rewritten(tmp_path, lambda events: events[-2]["tools"][0].update(name=name))
    reindex(tmp_path)
    assert listed_of(tmp_path) == {"delete_ticket": 0, "retired_tool": 0}


def test_a_tool_listed_past_the_cap_on_the_names_of_a_session_is_listed(tmp_path):
    session = guarded(tmp_path)
    for start in range(0, index.MAX_SESSION_TOOLS, 500):
        session.list_tools([tool(f"tool_{n}", []) for n in range(start, start + 500)])
    session.list_tools([tool("one_more", []), tool("delete_ticket", [])])
    session.close()
    assert reindex(tmp_path).lines_skipped == 1  # the list with the names past the cap
    kept = [row["name"] for row in table(tmp_path / "index.db", "session_tools")]
    assert len(kept) == index.MAX_SESSION_TOOLS and "delete_ticket" not in kept
    assert listed_of(tmp_path) == {"delete_ticket": 1, "retired_tool": 0}


def test_an_entry_past_the_cap_on_the_tools_of_one_list_is_looked_at(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([])
    session.close()

    def edit(events):
        names = [f"t{n}" for n in range(index.MAX_TOOLS)] + ["delete_ticket"]
        events[-2]["tools"] = [{"name": name} for name in names]

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 0
    assert listed_of(tmp_path) == {"delete_ticket": 1, "retired_tool": 0}


def test_a_tool_the_index_has_no_room_to_total_is_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "MAX_DISTINCT_TOOLS", 1)
    session = guarded(tmp_path)
    session.list_tools([tool("get_bike", []), tool("delete_ticket", [])])
    session.close()
    reindex(tmp_path)
    assert listed_of(tmp_path) == {"delete_ticket": 1, "retired_tool": 0}


def test_names_that_stand_after_a_tool_list_are_compared_with_it_all_the_same(tmp_path):
    """The recorder writes the names before anything else; a file that was edited need not."""
    session = guarded(tmp_path)
    session.list_tools(FIRST_LIST)
    session.close()
    rewritten(tmp_path, lambda events: events.insert(-1, events.pop(1)))
    assert reindex(tmp_path).lines_skipped == 0
    assert listed_of(tmp_path) == {"delete_ticket": 1, "retired_tool": 0}
    assert lists_of(tmp_path) == [1]


def test_names_on_both_sides_of_a_tool_list_are_compared_with_it(tmp_path):
    session = guarded(tmp_path)
    session.list_tools(FIRST_LIST)
    session.call("delete_ticket", {"ticket_id": 1})
    session.close()

    def edit(events):
        late = {**events[1], "tools": ["get_bike", "retired_tool", "other_tool"]}
        events.insert(-1, late)
        events.insert(-1, {**events[1], "tools": 7})

    rewritten(tmp_path, edit)
    result = reindex(tmp_path)
    assert (result.lines_skipped, result.calls) == (1, 1)
    assert listed_of(tmp_path) == {
        "delete_ticket": 1,
        "get_bike": 1,
        "other_tool": 0,
        "retired_tool": 0,
    }


def test_names_after_a_tool_list_keep_the_cap_on_the_names_and_count_its_line_once(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(index, "MAX_SESSION_GUARDED", 3)
    session = guarded(tmp_path)
    session.list_tools(FIRST_LIST)
    session.close()

    def edit(events):
        events.insert(-1, {**events[1], "tools": ["get_bike", "frobnicate"]})

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1
    assert listed_of(tmp_path) == {"delete_ticket": 1, "get_bike": 1, "retired_tool": 0}


def test_a_tool_list_the_index_skips_lists_nothing(tmp_path):
    """A list after the end of the session, and one of another session."""
    session = guarded(tmp_path)
    session.list_tools(FIRST_LIST)
    session.close()

    def edit(events):
        listing = events.pop(-2)
        events.insert(-1, {**listing, "session": "s_other"})
        events.insert(-1, {**listing, "tools": []})
        events.insert(-1, events.pop(1))
        events.append(listing)

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 2
    assert listed_of(tmp_path) == {"delete_ticket": 0, "retired_tool": 0}
