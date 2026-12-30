"""The guarded tools that no recorded tool list of their session names, in the section "The
guard": which names, in how many sessions, and how many sessions had no tool list to look at.
"""

import json
import sqlite3
from pathlib import Path

import pytest
import recording
from index_sessions import FIRST_LIST
from recording import tool
from report_sessions import SHOP_TOOLS, day, shop_sessions
from test_index_guard import rewritten
from test_report_guard import data_of, flat, loose, of

from vetlayer import report as report_module
from vetlayer.report import SENTENCES, render_json, render_text

KEY = "guarded_not_listed"


def session(directory: Path, number: int, names, *lists, guard_on: bool = True):
    """A closed session on day `number` whose guard list is `names`, with these tool lists; with
    the guard on it ends with the guard's count, as the stdio proxy writes it."""
    saved = recording.START
    recording.START = day(number)
    try:
        options = {"token_param": "confirm_token", "guarded_tools": names} if guard_on else {}
        made = recording.Session(directory, **options)
    finally:
        recording.START = saved
    for listed in lists:
        made.list_tools(listed)
    made.close(**({"guard_passed_on": 0} if guard_on else {}))
    return made


def rows(*pairs) -> list[dict]:
    return [{"tool": name, "sessions": n} for name, n in pairs]


def guarded_index(path: Path, sessions, names) -> Path:
    """A database without constraints: sessions `(id, guard, tool_lists)` and rows of
    `guarded_tools`, `(session, name)` for a name that is not listed or `(session, name,
    listed)`."""
    loose(path, sessions=[(sid, flag) for sid, flag, _ in sessions])
    connection = sqlite3.connect(path)
    for sid, _, lists in sessions:
        connection.execute("UPDATE sessions SET tool_lists = ? WHERE id = ?", (lists, sid))
    connection.executemany(
        "INSERT INTO guarded_tools VALUES (?, ?, ?)", [(*row, 0)[:3] for row in names]
    )
    connection.commit()
    connection.close()
    return path


# What it does not say


def test_a_report_without_a_guarded_session_has_no_word_of_it(tmp_path):
    shop_sessions(tmp_path)
    data = data_of(tmp_path)
    assert KEY not in data["guard"]
    assert "guarded tool" not in flat(render_text(data)).lower()


def test_a_session_without_a_tool_list_says_nothing_and_is_counted(tmp_path):
    session(tmp_path, 1, {"retired_tool"})
    data = data_of(tmp_path)
    assert data["guard"][KEY] == {
        "sessions": 0,
        "sessions_without_tool_list": 1,
        "tools": [],
        "more_tools": 0,
    }
    text = render_text(data)
    assert "retired_tool" not in text
    assert "Sessions with the guard on and no recorded tool list: 1\n" in text
    assert SENTENCES["guard_names"] not in flat(text)
    assert SENTENCES["guard_names_none"] not in flat(text)


def test_a_session_without_the_guard_is_not_looked_at(tmp_path):
    path = guarded_index(
        tmp_path / "index.db",
        [("s1", 1, 1), ("s2", 0, 1), ("s3", None, 1)],
        [("s2", "retired_tool"), ("s3", "retired_tool")],
    )
    data, skipped = of(path)
    assert skipped == 0
    assert data["guard"][KEY]["tools"] == [] and data["guard"][KEY]["sessions"] == 1


@pytest.mark.parametrize("lists", ["1", -1, 0, None, 1.0, b"1"])
def test_a_count_of_tool_lists_that_is_no_positive_count_is_a_session_without_one(tmp_path, lists):
    path = guarded_index(tmp_path / "index.db", [("s1", 1, lists)], [("s1", "retired_tool")])
    data, _ = of(path)
    assert data["guard"][KEY] == {
        "sessions": 0,
        "sessions_without_tool_list": 1,
        "tools": [],
        "more_tools": 0,
    }


@pytest.mark.parametrize("name", [7, 1.5, None, b"retired_tool"])
def test_a_name_of_the_wrong_type_is_a_left_out_row(tmp_path, name):
    path = guarded_index(tmp_path / "index.db", [("s1", 1, 1)], [("s1", name), ("s1", "retired")])
    data, skipped = of(path)
    assert skipped == 1
    assert data["guard"][KEY]["tools"] == rows(("retired", 1))


@pytest.mark.parametrize("listed", [None, "1", "0", 0.0, 2, -1, b"1"])
def test_a_listed_value_that_is_not_one_of_the_two_is_a_left_out_row(tmp_path, listed):
    path = guarded_index(
        tmp_path / "index.db", [("s1", 1, 1)], [("s1", "ticket", listed), ("s1", "retired")]
    )
    data, skipped = of(path)
    assert skipped == 1
    assert data["guard"][KEY]["tools"] == rows(("retired", 1))


def test_a_name_without_a_session_row_is_a_left_out_row_and_a_repeated_row_counts_once(tmp_path):
    path = guarded_index(
        tmp_path / "index.db",
        [("s1", 1, 1)],
        [("ghost", "retired"), ("s1", "retired"), ("s1", "retired")],
    )
    data, skipped = of(path)
    assert skipped == 1
    assert data["guard"][KEY]["tools"] == rows(("retired", 1))


def test_a_name_is_printed_as_any_tool_name_is(tmp_path):
    names = ["red\x1b[31m\ntool", "n" * 80, "café"]
    path = guarded_index(tmp_path / "index.db", [("s1", 1, 1)], [("s1", name) for name in names])
    text = render_text(of(path)[0])
    assert "\x1b" not in text and "red?[31m?tool" in text and "caf?" in text
    assert "n" * 57 + "..." in text and "n" * 58 not in text


def test_a_guarded_name_of_a_file_reaches_the_text_without_its_control_characters(tmp_path):
    names = ["a\x00b", "red\x1b[31m", "line\nend\r\ttab", "\x7f\x9b31m"]
    session(tmp_path, 1, set(names), SHOP_TOOLS)
    data = data_of(tmp_path)
    assert data["guard"][KEY]["tools"] == rows(*((name, 1) for name in sorted(names)))
    text = render_text(data)
    assert text.isascii() and text.replace("\n", "").isprintable()
    for shown in ("a?b", "red?[31m", "line?end??tab", "??31m"):
        assert f"\n  {shown} " in text


def test_a_tool_listed_past_a_cap_of_the_index_is_not_said_to_be_missing(tmp_path):
    pages = [[tool(f"tool_{n}", []) for n in range(k, k + 700)] for k in (0, 700, 1400)]
    session(tmp_path, 1, {"delete_ticket"}, *pages, [tool("delete_ticket", [])])
    data = data_of(tmp_path)
    assert data["guard"][KEY] == {
        "sessions": 1,
        "sessions_without_tool_list": 0,
        "tools": [],
        "more_tools": 0,
    }
    assert SENTENCES["guard_names_none"] in flat(render_text(data))


# What it says


NBSP = "delete\u00a0ticket"


def test_a_guarded_name_with_a_no_break_space_is_named_when_the_list_has_an_underscore(tmp_path):
    session(tmp_path, 1, {NBSP}, SHOP_TOOLS)
    data = data_of(tmp_path)
    assert data["guard"][KEY]["tools"] == rows((NBSP, 1)) and data["guard"][KEY]["more_tools"] == 0
    text = render_text(data)
    assert "  Tool           Sessions\n  delete?ticket         1\n" in text
    assert SENTENCES["guard_names"] in flat(text)
    assert SENTENCES["guard_names_none"] not in flat(text)


def test_a_guarded_name_with_a_no_break_space_that_a_recorded_list_names_is_not_named(tmp_path):
    session(tmp_path, 1, {NBSP}, SHOP_TOOLS)
    rewritten(tmp_path, lambda events: events[-2]["tools"][0].update(name=NBSP))
    data = data_of(tmp_path)
    assert data["guard"][KEY]["tools"] == [] and data["guard"][KEY]["sessions"] == 1
    assert SENTENCES["guard_names_none"] in flat(render_text(data))


def test_names_of_every_kind_are_in_the_numbers(tmp_path):
    spaced = {f"old\u2003tool {n:02}" for n in range(12)}
    session(tmp_path, 1, spaced | {"delete_ticket"}, SHOP_TOOLS)
    session(tmp_path, 2, {"old\u2003tool 11", "a\x00b"}, SHOP_TOOLS)
    found = data_of(tmp_path)["guard"][KEY]
    assert found["tools"][:2] == rows(("old\u2003tool 11", 2), ("a\x00b", 1))
    assert len(found["tools"]) == report_module.TOP and found["more_tools"] == 3
    assert "\n  Further such tools: 3\n" in render_text(data_of(tmp_path))


def test_a_guarded_name_in_no_tool_list_of_its_session_is_named_with_its_sessions(tmp_path):
    session(tmp_path, 1, {"delete_ticket", "delete_tickets", "retired_tool"}, SHOP_TOOLS)
    session(tmp_path, 2, {"delete_ticket", "delete_tickets"}, SHOP_TOOLS)
    session(tmp_path, 3, {"delete_tickets"})
    session(tmp_path, 4, {"delete_tickets"}, SHOP_TOOLS, guard_on=False)
    data = data_of(tmp_path)
    assert data["guard"][KEY] == {
        "sessions": 2,
        "sessions_without_tool_list": 1,
        "tools": rows(("delete_tickets", 2), ("retired_tool", 1)),
        "more_tools": 0,
    }
    text = render_text(data)
    assert SENTENCES["guard_names"] in flat(text)
    assert (
        "  Sessions with the guard on and a recorded tool list: 2\n"
        "  Sessions with the guard on and no recorded tool list: 1\n"
        "\n"
        "  Tool            Sessions\n"
        "  delete_tickets         2\n"
        "  retired_tool           1\n"
    ) in text
    assert SENTENCES["guard_names_none"] not in flat(text)


def test_a_name_listed_in_another_session_only_is_still_named(tmp_path):
    session(tmp_path, 1, {"frobnicate"}, SHOP_TOOLS)
    session(tmp_path, 2, {"frobnicate"}, FIRST_LIST)
    assert data_of(tmp_path)["guard"][KEY]["tools"] == rows(("frobnicate", 1))


def test_a_name_in_any_tool_list_of_the_session_is_a_listed_one(tmp_path):
    session(tmp_path, 1, {"frobnicate", "delete_ticket"}, SHOP_TOOLS, FIRST_LIST)
    assert data_of(tmp_path)["guard"][KEY]["tools"] == []


def test_an_empty_tool_list_names_no_guarded_tool(tmp_path):
    session(tmp_path, 1, {"delete_ticket"}, [])
    assert data_of(tmp_path)["guard"][KEY]["tools"] == rows(("delete_ticket", 1))


def test_when_every_name_is_listed_one_sentence_says_so(tmp_path):
    session(tmp_path, 1, {"delete_ticket"}, SHOP_TOOLS)
    text = render_text(data_of(tmp_path))
    assert SENTENCES["guard_names_none"] in flat(text)
    assert SENTENCES["guard_names"] not in flat(text)
    assert "and no recorded tool list" not in text


def test_the_most_frequent_names_are_listed_and_the_rest_are_counted(tmp_path):
    names = [("s1", f"tool_{n:02}") for n in range(13)] + [("s2", "tool_12")]
    path = guarded_index(tmp_path / "index.db", [("s1", 1, 1), ("s2", 1, 1)], names)
    data, _ = of(path)
    found = data["guard"][KEY]
    assert found["tools"] == rows(("tool_12", 2), *((f"tool_{n:02}", 1) for n in range(9)))
    assert len(found["tools"]) == report_module.TOP and found["more_tools"] == 3
    assert "\n  Further such tools: 3\n" in render_text(data)


def test_the_names_follow_the_window(tmp_path):
    session(tmp_path, 1, {"old_tool"}, SHOP_TOOLS)
    session(tmp_path, 2, {"new_tool"}, SHOP_TOOLS)
    found = data_of(tmp_path, "2026-03-02")["guard"][KEY]
    assert found["sessions"] == 1 and found["tools"] == rows(("new_tool", 1))


def test_the_sentence_says_what_the_recordings_hold():
    sentence = SENTENCES["guard_names"]
    assert "no recorded tool list of the session names" in sentence
    assert "does not exist" not in sentence
    for key in ("guard_names", "guard_names_none"):
        assert SENTENCES[key].isascii() and not any(ch.isdigit() for ch in SENTENCES[key])


def test_the_json_has_the_same_numbers(tmp_path):
    session(tmp_path, 1, {"delete_ticket", "retired_tool"}, SHOP_TOOLS)
    data = data_of(tmp_path)
    assert json.loads(render_json(data))["guard"][KEY] == data["guard"][KEY]
    assert list(data["guard"])[-1] == KEY


def test_a_guarded_name_with_a_letter_of_another_script_is_one_that_no_list_names(tmp_path):
    """What `vetlayer.config` says of `d<U+0435>lete_ticket`: only section 9 shows a sign of it,
    and only of a session with a recorded tool list."""
    name = "d\u0435lete_ticket"
    session(tmp_path / "listed", 1, {name}, SHOP_TOOLS)
    data = data_of(tmp_path / "listed")
    assert data["guard"][KEY]["tools"] == rows((name, 1))
    assert "  Tool           Sessions\n  d?lete_ticket         1\n" in render_text(data)
    assert '"tool": "d\\u0435lete_ticket"' in render_json(data)
    session(tmp_path / "unlisted", 1, {name})
    data = data_of(tmp_path / "unlisted")
    assert data["guard"][KEY]["tools"] == []
    assert "lete_ticket" not in render_text(data) + render_json(data)
