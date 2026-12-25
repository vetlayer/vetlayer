"""What the index holds of the `guard` events: the table `guarded_tools`, and beside it
`sessions.tool_lists`, how many tool lists of the session are recorded by name.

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


def lists_of(directory) -> list[int]:
    return [row["tool_lists"] for row in table(directory / "index.db", "sessions")]


def test_the_table_is_one_of_this_version():
    assert SCHEMA_VERSION == 3
    assert TABLE_NAMES[-1] == "guarded_tools"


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


@pytest.mark.parametrize(
    "value", [7, None, "", "a\x00b", "red\x1b[31m", "n" * 201, "\ud800", ["x"], {"name": "x"}]
)
def test_a_value_that_is_no_tool_name_is_left_out(tmp_path, value):
    closed(tmp_path)
    rewritten(tmp_path, lambda events: events[1]["tools"].append(value))
    assert reindex(tmp_path).lines_skipped == 0
    assert names_of(tmp_path) == ["delete_ticket", "retired_tool"]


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
        {"session": name, "name": "delete_ticket"},
        {"session": name, "name": "retired_tool"},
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
