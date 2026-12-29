"""A recording that starts in the middle of a client's work, over HTTP: the guard held a call to
a tool that the client never listed in it. The call is written with its name, and the index and
the report count it under that name, and say nothing that is not so.
"""

import sqlite3
from pathlib import Path

import pytest
import recording
from index_sessions import OK
from report_sessions import SHOP_TOOLS, day, run
from test_report_guard import ask

from vetlayer.index import reindex
from vetlayer.record import UNLISTED
from vetlayer.report import make_report, render_text

GUARDED = ["delete_ticket", "retired_tool"]


def middle(directory: Path, number: int, *, transport="http"):
    """A session with the guard on that starts at a held call: no initialize, no tool list."""
    saved = recording.START
    recording.START = day(number)
    try:
        return recording.Session(
            directory,
            token_param="confirm_token",
            guarded_tools=GUARDED,
            transport=transport,
        )
    finally:
        recording.START = saved


def listed(directory: Path, number: int):
    session = middle(directory, number)
    session.list_tools(SHOP_TOOLS)
    return session


def shop(directory: Path) -> None:
    """Day 1: held, then confirmed, then a call nobody guards; no list. Day 2: the client listed."""
    one = middle(directory, 1)
    ask(one, "delete_ticket", {"ticket_id": 4}, "held")
    ask(one, "delete_ticket", {"ticket_id": 4}, "confirmed")
    ask(one, "retired_tool", {"subject": "bell"}, "held")
    run(one, "get_customers", {})
    one.close("close")
    two = listed(directory, 2)
    ask(two, "delete_ticket", {"ticket_id": 5}, "held")
    two.close("close")


def guard_of(directory: Path) -> dict:
    return make_report(directory).data["guard"]


def test_the_report_counts_the_calls_under_their_tool(tmp_path):
    shop(tmp_path)
    data = make_report(tmp_path).data
    guard = data["guard"]
    assert guard["tools"] == [
        {"tool": "delete_ticket", "held": 2, "confirmed": 1, "refused": 0},
        {"tool": "retired_tool", "held": 1, "confirmed": 0, "refused": 0},
    ]
    assert "held_unlisted" not in guard["never_confirmed"]
    assert guard["never_confirmed"]["tools"] == [
        {"tool": "delete_ticket", "held": 2, "never_confirmed": 1},
        {"tool": "retired_tool", "held": 1, "never_confirmed": 1},
    ]
    assert UNLISTED not in {row["tool"] for row in guard["tools"]}
    # a call nobody guards and no list names stays unlisted
    assert sorted(row["tool"] for row in data["tools"]) == [UNLISTED, "delete_ticket"]


def test_the_report_says_which_guarded_tools_no_list_names(tmp_path):
    shop(tmp_path)
    assert guard_of(tmp_path)["guarded_not_listed"] == {
        "sessions": 1,
        "sessions_without_tool_list": 1,
        "tools": [{"tool": "retired_tool", "sessions": 1}],
        "more_tools": 0,
    }


def test_the_report_text_for_a_recording_that_starts_in_the_middle(tmp_path):
    one = middle(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 4}, "held")
    ask(one, "delete_ticket", {"ticket_id": 4}, "confirmed")
    one.close("close")
    text = render_text(make_report(tmp_path).data)
    assert "delete_ticket" in text and "<unlisted>" not in text
    assert "Held calls never confirmed: 0 of 1" in text
    assert "counted together as <unlisted>" not in text
    assert "Sessions with the guard on and no recorded tool list: 1" in text


def test_a_call_that_a_list_came_after_is_the_same_tool_as_the_listed_one(tmp_path):
    one = middle(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 4}, "held")
    one.list_tools(SHOP_TOOLS)
    ask(one, "delete_ticket", {"ticket_id": 4}, "confirmed")
    one.close("close")
    guard = guard_of(tmp_path)
    assert guard["tools"] == [{"tool": "delete_ticket", "held": 1, "confirmed": 1, "refused": 0}]
    assert guard["never_confirmed"]["never_confirmed"] == 0
    assert guard["guarded_not_listed"]["tools"] == [{"tool": "retired_tool", "sessions": 1}]


def test_a_session_in_which_the_client_listed_counts_as_before(tmp_path):
    two = listed(tmp_path, 2)
    ask(two, "delete_ticket", {"ticket_id": 5}, "held")
    run(two, "get_customers", {})
    two.close("close")
    guard = guard_of(tmp_path)
    assert guard["tools"] == [{"tool": "delete_ticket", "held": 1, "confirmed": 0, "refused": 0}]
    assert guard["guarded_not_listed"]["tools"] == [{"tool": "retired_tool", "sessions": 1}]


def test_the_index_keeps_listed_apart_from_called_by_name(tmp_path):
    shop(tmp_path)
    reindex(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    try:
        seen = dict(
            connection.execute("SELECT name, listed FROM tools_seen WHERE name IN (?, ?)", GUARDED)
        )
        names = {name for _, name in connection.execute("SELECT session, name FROM session_tools")}
        guarded = sorted(connection.execute("SELECT session, name, listed FROM guarded_tools"))
    finally:
        connection.close()
    assert seen == {"delete_ticket": 1, "retired_tool": 0}  # a call gave the second
    assert names == {t["name"] for t in SHOP_TOOLS}
    assert [(name, flag) for _, name, flag in guarded] == [
        ("delete_ticket", 0),
        ("retired_tool", 0),
        ("delete_ticket", 1),
        ("retired_tool", 0),
    ]


def test_a_name_that_only_a_call_gave_is_not_listed_in_the_index(tmp_path):
    one = middle(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 4}, "held")
    one.close("close")
    reindex(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    try:
        row = connection.execute(
            "SELECT calls, listed FROM tools_seen WHERE name = 'delete_ticket'"
        ).fetchone()
        sessions = connection.execute("SELECT COUNT(*) FROM session_tools").fetchone()
    finally:
        connection.close()
    assert row == (1, 0) and sessions == (0,)


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_both_transports_write_the_same_names(tmp_path, transport):
    one = middle(tmp_path, 1, transport=transport)
    ask(one, "delete_ticket", {"ticket_id": 4}, "held")
    one.close("close")
    assert [e["tool"] for e in one.of_kind("request")] == ["delete_ticket"]
    assert [e["tool"] for e in one.of_kind("response")] == ["delete_ticket"]


def test_a_confirmed_answer_of_the_server_is_ok(tmp_path):
    one = middle(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 4}, "confirmed")
    one.close("close")
    assert one.of_kind("response")[0]["ok"] is (OK.get("isError") is not True)
