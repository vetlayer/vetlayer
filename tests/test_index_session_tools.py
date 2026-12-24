"""`session_tools`: which tool names each session listed."""

from index_sessions import FIRST_LIST, SECOND_LIST, main_session, table
from recording import Session, tool
from test_index_hostile import of_kind, planted_copy

import vetlayer.index as index_module
from vetlayer.index import reindex


def pairs(tmp_path):
    return [(row["session"], row["name"]) for row in table(tmp_path / "index.db", "session_tools")]


def test_a_session_has_a_row_for_each_tool_it_listed(tmp_path):
    session = main_session(tmp_path)
    reindex(tmp_path)
    sid = session.recorder.session_id
    assert pairs(tmp_path) == sorted((sid, t["name"]) for t in FIRST_LIST)


def test_two_sessions_with_different_lists(tmp_path):
    first = Session(tmp_path)
    first.list_tools([tool("a_tool"), tool("b_tool")])
    first.close()
    second = Session(tmp_path)
    second.list_tools([tool("b_tool"), tool("c_tool")])
    second.close()
    reindex(tmp_path)
    one, two = first.recorder.session_id, second.recorder.session_id
    assert pairs(tmp_path) == sorted(
        [(one, "a_tool"), (one, "b_tool"), (two, "b_tool"), (two, "c_tool")]
    )


def test_a_tool_listed_twice_in_a_session_is_one_row(tmp_path):
    session = main_session(tmp_path)
    reindex(tmp_path)
    names = [name for sid, name in pairs(tmp_path) if name == "get_bike"]
    assert names == ["get_bike"]
    assert len(session.of_kind("tools")) == 2 and "get_bike" in [t["name"] for t in SECOND_LIST]


def test_a_mid_session_list_that_adds_a_tool(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool("a_tool")])
    session.list_tools([tool("a_tool"), tool("late_tool")])
    session.close()
    reindex(tmp_path)
    sid = session.recorder.session_id
    assert pairs(tmp_path) == [(sid, "a_tool"), (sid, "late_tool")]


def test_a_size_marker_list_adds_no_rows(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool(f"filler_{n:04d}_" + "x" * 180) for n in range(500)])
    session.call("filler_0001_" + "x" * 180)
    session.close()
    assert isinstance(session.of_kind("tools")[0]["tools"], str)
    reindex(tmp_path)
    assert pairs(tmp_path) == []


def test_hostile_names_add_no_rows_and_a_quote_is_data(tmp_path):
    nasty = "x'); DROP TABLE calls; --"

    def edit(events):
        entries = of_kind(events, "tools")[0]["tools"]
        entries += [
            {"name": nasty, "class": "read"},
            {"name": "n" * 10_000, "class": "read"},
            {"name": "a\x00b", "class": "read"},
            {"name": 5},
            "text",
        ]

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    names = [name for _, name in pairs(tmp_path)]
    assert nasty in names
    assert len(names) == len(FIRST_LIST) + 1


def test_the_names_of_a_session_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_SESSION_TOOLS", 3)
    session = Session(tmp_path)
    session.list_tools([tool(f"t{n}") for n in range(5)])
    session.close()
    result = reindex(tmp_path)
    assert [name for _, name in pairs(tmp_path)] == ["t0", "t1", "t2"]
    assert result.lines_skipped == 1
    rows = table(tmp_path / "index.db", "tools_seen")
    assert [row["name"] for row in rows] == ["t0", "t1", "t2"]


def test_tools_seen_listed_agrees_with_session_tools(tmp_path):
    main_session(tmp_path)
    for n in range(6):
        session = Session(tmp_path)
        session.list_tools([tool(f"tool_{n}"), tool(f"tool_{n % 2}")] if n % 3 else [])
        if n % 2:
            session.call(f"tool_{n}")
            session.call("never_listed")
        session.close()
    reindex(tmp_path)
    listed = {row["name"] for row in table(tmp_path / "index.db", "tools_seen") if row["listed"]}
    assert listed == {name for _, name in pairs(tmp_path)}


def test_a_session_without_a_tools_event_has_no_rows(tmp_path):
    Session(tmp_path).close()
    reindex(tmp_path)
    assert pairs(tmp_path) == []
