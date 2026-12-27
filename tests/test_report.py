"""The report's sections, each on small hand-made indexes, and `--since`."""

import re
import sqlite3
from datetime import UTC, datetime

import pytest
from report_sessions import hand_index

import vetlayer.report as report_module
from vetlayer.report import (
    SinceError,
    Source,
    build_data,
    last_call_errors,
    never_called,
    pairing,
    parse_since,
    repeated_calls,
    sequences,
    tool_rows,
    totals,
    writes_without_read,
)

NOW = datetime(2026, 3, 10, 12, 30, 45, 678901, tzinfo=UTC)


def test_since_accepts_a_day_a_moment_and_a_span():
    assert parse_since("2026-03-04", NOW) == "2026-03-04T00:00:00.000Z"
    assert parse_since("2026-03-04T05:06:07Z", NOW) == "2026-03-04T05:06:07.000Z"
    assert parse_since("7d", NOW) == "2026-03-03T12:30:45.678Z"
    assert parse_since("36h", NOW) == "2026-03-09T00:30:45.678Z"
    assert parse_since("99999d", NOW) < "1753"
    assert parse_since("00005h", NOW) == "2026-03-10T07:30:45.678Z"


@pytest.mark.parametrize(
    "value",
    ["", "7x", "2026-13-40", "-3d", "0d", "000d", "100000d", "d", "7D", "2026-3-4", " 7d", "7d\n",
     "2026-03-04T05:06:07", "2026-03-04T25:06:07Z", "2026-03-04 05:06:07Z", "x" * 300, "٣d"],
)  # fmt: skip
def test_since_refuses_anything_else_without_echo(value):
    with pytest.raises(SinceError) as raised:
        parse_since(value, NOW)
    assert len(value.strip()) < 2 or value.strip() not in str(raised.value)
    assert "300" not in str(raised.value)


def test_since_of_a_naive_clock_is_taken_as_utc():
    assert parse_since("1h", NOW.replace(tzinfo=None)) == "2026-03-10T11:30:45.678Z"


OPENED: list = []


@pytest.fixture(autouse=True)
def close_connections():
    """The connections a test opens through `source` are closed when it ends."""
    yield
    for connection in OPENED:
        connection.close()
    OPENED.clear()


def source(tmp_path, since=None, **tables):
    path = hand_index(tmp_path / f"index{len(OPENED)}.db", **tables)
    connection = sqlite3.connect(path)
    OPENED.append(connection)
    return Source(connection, since)


def s(*ids):
    return [(sid, f"2026-03-0{n}T00:00:00.000Z") for n, sid in enumerate(ids, 1)]


def c(session, seq, tool, ok=1, is_write=None, args=None):
    return (session, seq, tool, ok, is_write, args)


def test_totals_count_sessions_calls_errors_and_missing_responses(tmp_path):
    calls = [c("a", 1, "x", 1), c("a", 2, "x", 0), c("b", 1, "y", None), c("b", 2, "y", 0)]
    assert totals(source(tmp_path, sessions=s("a", "b"), calls=calls)) == {
        "sessions": 2,
        "tool_calls": 4,
        "errors": 2,
        "no_response": 1,
        "calls_answered_by_guard": 0,
        "pairing_stopped": 0,
        "unpaired": 0,
        "first_session_start": "2026-03-01T00:00:00.000Z",
        "last_session_start": "2026-03-02T00:00:00.000Z",
    }


def test_totals_of_nothing_are_zero_and_null(tmp_path):
    assert totals(source(tmp_path)) == {
        "sessions": 0,
        "tool_calls": 0,
        "errors": 0,
        "no_response": 0,
        "calls_answered_by_guard": 0,
        "pairing_stopped": 0,
        "unpaired": 0,
        "first_session_start": None,
        "last_session_start": None,
    }


def test_a_session_with_no_start_is_in_the_report_and_outside_every_window(tmp_path):
    sessions = [("a", None), ("b", "2026-03-02T00:00:00.000Z")]
    calls = [c("a", 1, "x"), c("b", 1, "x")]
    everything = totals(source(tmp_path, sessions=sessions, calls=calls))
    assert (everything["sessions"], everything["tool_calls"]) == (2, 2)
    assert everything["first_session_start"] == "2026-03-02T00:00:00.000Z"
    inside = totals(source(tmp_path, "2000-01-01T00:00:00.000Z", sessions=sessions, calls=calls))
    assert (inside["sessions"], inside["tool_calls"]) == (1, 1)


def test_the_window_start_is_inclusive(tmp_path):
    calls = [c("a", 1, "x"), c("b", 1, "x"), c("b", 2, "x")]
    kept = totals(source(tmp_path, "2026-03-02T00:00:00.000Z", sessions=s("a", "b"), calls=calls))
    assert (kept["sessions"], kept["tool_calls"]) == (1, 2)
    later = totals(source(tmp_path, "2026-03-02T00:00:00.001Z", sessions=s("a", "b"), calls=calls))
    assert later["sessions"] == 0


def test_tools_are_ordered_by_calls_then_name_with_a_rate_from_answered_calls(tmp_path):
    calls = [
        c("a", 1, "b_tool", 0), c("a", 2, "b_tool", 1), c("a", 3, "b_tool", 1),
        c("a", 4, "a_tool", 1), c("a", 5, "a_tool", 1), c("a", 6, "a_tool", None),
        c("a", 7, "c_tool", None), c("a", 8, "d_tool", 0),
    ]  # fmt: skip
    assert tool_rows(source(tmp_path, sessions=s("a"), calls=calls)) == [
        {"tool": "a_tool", "calls": 3, "errors": 0, "no_response": 1, "error_rate_percent": 0.0},
        {"tool": "b_tool", "calls": 3, "errors": 1, "no_response": 0, "error_rate_percent": 33.3},
        {"tool": "c_tool", "calls": 1, "errors": 0, "no_response": 1, "error_rate_percent": None},
        {"tool": "d_tool", "calls": 1, "errors": 1, "no_response": 0, "error_rate_percent": 100.0},
    ]


def test_the_error_rate_rounds_half_up_to_one_decimal(tmp_path):
    calls = [c("a", n, "t", 0 if n <= 1 else 1) for n in range(1, 17)]  # 1 of 16 = 6.25
    assert tool_rows(source(tmp_path, sessions=s("a"), calls=calls))[0]["error_rate_percent"] == 6.3


def test_pairs_count_neighbours_in_seq_order_and_break_ties_by_name(tmp_path):
    calls = [
        c("a", 2, "y"), c("a", 1, "x"), c("a", 3, "z"),
        c("b", 1, "x"), c("b", 2, "y"),
        c("c", 1, "q"),
    ]  # fmt: skip
    assert sequences(source(tmp_path, sessions=s("a", "b", "c"), calls=calls), 2) == [
        {"tools": ["x", "y"], "count": 2},
        {"tools": ["y", "z"], "count": 1},
    ]


def test_triples_need_three_calls_and_unlisted_is_a_name_like_any_other(tmp_path):
    calls = [
        c("a", 1, "x"), c("a", 2, "<unlisted>"), c("a", 3, "x"),
        c("b", 1, "x"), c("b", 2, "<unlisted>"),
    ]  # fmt: skip
    found = sequences(source(tmp_path, sessions=s("a", "b"), calls=calls), 3)
    assert found == [{"tools": ["x", "<unlisted>", "x"], "count": 1}]
    assert sequences(source(tmp_path, sessions=s("a"), calls=calls[3:]), 3) == []


def test_only_the_ten_most_frequent_pairs_are_kept(tmp_path):
    calls = [c("a", n, f"t{n:02d}") for n in range(1, 14)]
    found = sequences(source(tmp_path, sessions=s("a"), calls=calls), 2)
    assert len(found) == 10
    assert found[0]["tools"] == ["t01", "t02"] and found[-1]["tools"] == ["t10", "t11"]


def test_last_calls_that_returned_an_error_are_counted_per_tool(tmp_path):
    calls = [
        c("a", 1, "x", 0), c("a", 2, "y", 0),
        c("b", 1, "y", 1), c("b", 2, "y", 0),
        c("c", 1, "x", 0), c("c", 2, "x", 1),
        c("d", 1, "x", None),
        c("e", 1, "x", 0),
    ]  # fmt: skip
    found = last_call_errors(
        source(tmp_path, sessions=s("a", "b", "c", "d", "e", "f"), calls=calls)
    )
    assert found == {
        "sessions_with_calls": 5,
        "ending_in_error": 3,
        "tools": [{"tool": "y", "count": 2}, {"tool": "x", "count": 1}],
    }


def test_last_calls_of_nothing(tmp_path):
    assert last_call_errors(source(tmp_path, sessions=s("a"))) == {
        "sessions_with_calls": 0,
        "ending_in_error": 0,
        "tools": [],
    }


def test_a_write_counts_only_when_no_read_came_before_it(tmp_path):
    calls = [
        c("a", 1, "w", 1, 1), c("a", 2, "r", 1, 0), c("a", 3, "w", 1, 1),
        c("b", 1, "r", 1, 0), c("b", 2, "w", 1, 1),
        c("c", 1, "w", 1, 1), c("c", 2, "w", 1, 1), c("c", 3, "v", 1, 1),
        c("d", 1, "n", 1, None), c("d", 2, "w", 1, 1),
        c("e", 1, "w", 1, 1), c("e", 2, "r", 1, 0),
    ]  # fmt: skip
    found = writes_without_read(source(tmp_path, sessions=s("a", "b", "c", "d", "e"), calls=calls))
    assert found == [
        {"tool": "w", "calls": 5, "sessions": 4},
        {"tool": "v", "calls": 1, "sessions": 1},
    ]


def test_a_read_after_the_write_does_not_excuse_it_and_nothing_is_empty(tmp_path):
    calls = [c("a", 1, "w", 1, 1), c("a", 2, "r", 1, 0)]
    assert len(writes_without_read(source(tmp_path, sessions=s("a"), calls=calls))) == 1
    assert writes_without_read(source(tmp_path, sessions=s("a"))) == []


def test_tools_listed_and_never_called_are_named_in_name_order(tmp_path):
    listings = [("a", "zeta"), ("a", "alpha"), ("a", "used"), ("b", "used")]
    calls = [c("a", 1, "used"), c("a", 2, "ghost")]
    found = never_called(source(tmp_path, sessions=s("a", "b"), calls=calls, listings=listings))
    assert found == {"listed": 3, "tools": ["alpha", "zeta"]}


def test_in_a_window_a_tool_is_listed_when_a_session_in_the_window_listed_it(tmp_path):
    listings = [("a", "old"), ("b", "new"), ("b", "called"), ("a", "called")]
    calls = [c("a", 1, "called"), c("b", 1, "called")]
    window = "2026-03-02T00:00:00.000Z"
    found = never_called(
        source(tmp_path, window, sessions=s("a", "b"), calls=calls, listings=listings)
    )
    assert found == {"listed": 2, "tools": ["new"]}


def test_a_tool_called_only_outside_the_window_is_never_called_in_it(tmp_path):
    listings = [("b", "t"), ("b", "u")]
    calls = [c("a", 1, "t"), c("b", 1, "u")]
    window = "2026-03-02T00:00:00.000Z"
    found = never_called(
        source(tmp_path, window, sessions=s("a", "b"), calls=calls, listings=listings)
    )
    assert found == {"listed": 2, "tools": ["t"]}
    whole = never_called(source(tmp_path, sessions=s("a", "b"), calls=calls, listings=listings))
    assert whole == {"listed": 2, "tools": []}


def test_a_session_open_for_days_lists_its_tools_in_a_short_window(tmp_path):
    sessions = [("long", "2026-02-20T00:00:00.000Z", "2026-03-04T08:00:00.000Z")]
    listings = [("long", f"t{n}") for n in range(9)]
    calls = [c("long", 1, "t0"), c("long", 2, "t1")]
    window = "2026-03-03T00:00:00.000Z"
    found = never_called(
        source(tmp_path, window, sessions=sessions, calls=calls, listings=listings)
    )
    assert found["listed"] == 9 and len(found["tools"]) == 7


def test_listings_of_a_session_with_no_row_are_left_out_rows(tmp_path):
    listings = [("a", "t"), ("ghost", "u")]
    left = source(tmp_path, sessions=s("a"), listings=listings)
    data = build_data(left, "/somewhere")
    assert data["never_called"] == {"listed": 1, "tools": ["t"]}
    assert left.skipped == 1


def test_repeats_are_calls_after_the_first_of_a_group_with_the_longest_consecutive_run(tmp_path):
    calls = [
        c("a", 1, "x", args="h"), c("a", 2, "x", args="h"), c("a", 3, "x", args="h"),
        c("a", 4, "x", args="g"), c("a", 5, "x", args="h"),
        c("b", 1, "x", args="h"), c("b", 2, "y", args="h"), c("b", 3, "x", args="h"),
        c("c", 1, "y", args="k"), c("c", 2, "y", args="k"),
    ]  # fmt: skip
    found = repeated_calls(source(tmp_path, sessions=s("a", "b", "c"), calls=calls))
    assert found == [
        {"tool": "x", "repeated_calls": 4, "sessions": 2, "longest_run": 3},
        {"tool": "y", "repeated_calls": 1, "sessions": 1, "longest_run": 2},
    ]


def test_a_repeat_split_by_another_call_has_a_run_of_one(tmp_path):
    calls = [c("a", 1, "x", args="h"), c("a", 2, "y", args="h"), c("a", 3, "x", args="h")]
    assert repeated_calls(source(tmp_path, sessions=s("a"), calls=calls)) == [
        {"tool": "x", "repeated_calls": 1, "sessions": 1, "longest_run": 1}
    ]


def test_calls_without_an_argument_hash_never_match(tmp_path):
    calls = [c("a", 1, "x"), c("a", 2, "x"), c("a", 3, "x", args="h"), c("a", 4, "x")]
    assert repeated_calls(source(tmp_path, sessions=s("a"), calls=calls)) == []


def test_the_same_arguments_in_two_sessions_are_not_a_repeat(tmp_path):
    calls = [c("a", 1, "x", args="h"), c("b", 1, "x", args="h")]
    assert repeated_calls(source(tmp_path, sessions=s("a", "b"), calls=calls)) == []


def test_a_session_is_chosen_by_its_last_event_and_kept_whole(tmp_path):
    sessions = [
        ("long", "2026-03-01T00:00:00.000Z", "2026-03-05T00:00:00.000Z"),
        ("old", "2026-03-01T00:00:00.000Z", "2026-03-02T23:59:59.999Z"),
        ("edge", "2026-03-01T00:00:00.000Z", "2026-03-03T00:00:00.000Z"),
        ("open", "2026-03-04T00:00:00.000Z", None),
    ]
    calls = [
        c("long", 1, "x"), c("long", 2, "y"), c("long", 3, "z"),
        c("old", 1, "x"), c("edge", 1, "q"), c("open", 1, "x"),
    ]  # fmt: skip
    window = "2026-03-03T00:00:00.000Z"
    inside = source(tmp_path, window, sessions=sessions, calls=calls)
    assert totals(inside)["sessions"] == 2 and totals(inside)["tool_calls"] == 4
    assert sequences(inside, 3) == [{"tools": ["x", "y", "z"], "count": 1}]
    everything = source(tmp_path, sessions=sessions, calls=calls)
    assert totals(everything)["sessions"] == 4


def test_a_call_belongs_to_the_report_only_through_a_session_row(tmp_path):
    calls = [c("a", 1, "x", 0), c("ghost", 1, "x"), c("ghost", 2, "y")]
    inside = source(tmp_path, sessions=s("a"), calls=calls)
    assert totals(inside)["tool_calls"] == 1
    assert last_call_errors(inside)["sessions_with_calls"] == 1
    build_data(inside, "/somewhere")
    assert inside.skipped == 2
    windowed = source(tmp_path, "2000-01-01T00:00:00.000Z", sessions=s("a"), calls=calls)
    assert totals(windowed)["tool_calls"] == 1
    build_data(windowed, "/somewhere")
    assert windowed.skipped == 2


def test_the_calls_are_read_once_for_all_sections(tmp_path):
    calls = [c("a", 1, "x", 1, 0, "h"), c("a", 2, "y", 0, 1, "h"), c("a", 3, "y", 0, 1, "h")]
    reading = source(tmp_path, sessions=s("a"), calls=calls, tools=[("z", None, 0, 1)])
    statements = []
    reading.connection.set_trace_callback(statements.append)
    build_data(reading, "/somewhere")
    assert sum("FROM calls AS c" in text and "ORDER BY" in text for text in statements) == 1


def test_only_the_first_distinct_sequences_are_counted_when_the_limit_is_reached(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(report_module, "MAX_SEQUENCES", 3)
    first = [c("a", n, f"t{n}") for n in range(1, 7)]
    second = [c("b", 1, "t1"), c("b", 2, "t2"), c("b", 3, "other")]
    limited = source(tmp_path, sessions=s("a", "b"), calls=first + second)
    data = build_data(limited, "/somewhere")
    assert data["sequence_limit_reached"] is True
    assert data["pairs"] == [
        {"tools": ["t1", "t2"], "count": 2},
        {"tools": ["t2", "t3"], "count": 1},
        {"tools": ["t3", "t4"], "count": 1},
    ]
    assert [row["tools"] for row in data["triples"]] == [
        ["t1", "t2", "t3"],
        ["t2", "t3", "t4"],
        ["t3", "t4", "t5"],
    ]
    assert data["triples"][0]["count"] == 1


def test_the_limit_is_not_reached_by_a_report_under_it(tmp_path):
    calls = [c("a", 1, "x"), c("a", 2, "y")]
    data = build_data(source(tmp_path, sessions=s("a"), calls=calls), "/somewhere")
    assert data["sequence_limit_reached"] is False


BANNED = (
    "agent", "model", "user", "gave up", "struggl", "confus", "frustrat", "tried", "tries",
    "wanted", "want", "need", "intend", "experience", "fail to understand", "hallucinat",
    "server", "attempt",
)  # fmt: skip


SIDES = ("client", "server")  # labels of the side a stop of pairing is recorded for


def without_side_labels(text):
    """The text without the side labels of section 8's table rows and of the JSON causes."""
    text = re.sub(r"(?m)^  (client|server)  +[a-z]+ +[0-9]+$", "", text)
    text = re.sub(r'"side": "(client|server)"', "", text)
    return re.sub(r'(?m)^( +)"(client|server)": ', r"\1", text)


def test_only_the_rows_of_the_cause_table_are_stripped_of_their_side_label():
    row = "  client  lost          1"
    assert without_side_labels(row) == ""
    assert banned_in(without_side_labels("  server did not report a tool")) == ["server"]
    assert banned_in(without_side_labels("  client  lost  and the server tried")) != []


def banned_in(text):
    """The banned words that start a word of `text`."""
    return [word for word in BANNED if re.search(r"\b" + re.escape(word), text.lower())]


def fixed_strings():
    """Every string constant of the module except docstrings."""
    import ast
    from pathlib import Path

    import vetlayer.report as module

    tree = ast.parse(Path(module.__file__).read_text())
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and not node.value.startswith(("SELECT", "PRAGMA", "(?1"))  # SQL is never printed
        and node.value not in SIDES
    ]


def test_the_checker_catches_sentences_about_what_a_program_does_or_wants():
    for sentence in (
        "The server does not report the tool.",
        "It tries again.",
        "More entries are needed.",
        "The agent wanted a list.",
        "An attempt was made.",
    ):
        assert banned_in(sentence), sentence
    assert banned_in("Calls per tool. Entries of the index left out.") == []


def test_the_report_says_only_what_the_recordings_show():
    from pathlib import Path

    golden = Path(__file__).parent / "fixtures" / "report"
    texts = [*fixed_strings()]
    for name in ("expected.txt", "expected_since.txt", "expected.json"):
        text = (golden / name).read_text()
        texts.append(without_side_labels(text))
    assert len(texts) > 50
    for text in texts:
        assert banned_in(text) == [], text


def test_pairing_counts_stopped_sessions_responses_and_causes(tmp_path):
    stops = {
        "a": ("keys", None, 5, 2),
        "b": ("lost", "lost", 3, 1),
        "c": (None, None, 2, 0),
    }
    found = pairing(source(tmp_path, sessions=s("a", "b", "c"), pairing=stops))
    assert found == {
        "sessions": 3,
        "sessions_stopped": 2,
        "responses": 10,
        "unpaired": 3,
        "causes": [
            {"side": "client", "cause": "keys", "sessions": 1},
            {"side": "client", "cause": "lost", "sessions": 1},
            {"side": "server", "cause": "lost", "sessions": 1},
        ],
        "stopped": [],  # the ids "a" and "b" are not in the recorder's format
    }


def test_causes_are_ordered_by_sessions_then_side_then_cause(tmp_path):
    stops = {"a": ("lost", "keys", 1, 0), "b": (None, "keys", 1, 0), "c": ("parse", None, 1, 0)}
    found = pairing(source(tmp_path, sessions=s("a", "b", "c"), pairing=stops))["causes"]
    assert [(row["side"], row["cause"], row["sessions"]) for row in found] == [
        ("server", "keys", 2),
        ("client", "lost", 1),
        ("client", "parse", 1),
    ]


def test_pairing_of_nothing_and_of_a_window_covers_the_chosen_sessions_only(tmp_path):
    empty = pairing(source(tmp_path))
    assert empty == {
        "sessions": 0, "sessions_stopped": 0, "responses": 0, "unpaired": 0, "causes": [],
        "stopped": [],
    }  # fmt: skip
    stops = {"a": ("lost", None, 4, 4), "b": (None, "keys", 6, 0)}
    window = "2026-03-02T00:00:00.000Z"
    found = pairing(source(tmp_path, window, sessions=s("a", "b"), pairing=stops))
    assert found["sessions"] == 1 and found["responses"] == 6 and found["unpaired"] == 0
    assert found["causes"] == [{"side": "server", "cause": "keys", "sessions": 1}]


def test_a_cause_outside_the_fixed_set_is_reported_as_other(tmp_path):
    stops = {"a": ("planted-text", None, 1, 0), "b": (None, "other", 1, 0)}
    found = pairing(source(tmp_path, sessions=s("a", "b"), pairing=stops))["causes"]
    assert found == [
        {"side": "client", "cause": "other", "sessions": 1},
        {"side": "server", "cause": "other", "sessions": 1},
    ]


def test_totals_carry_the_unpaired_count_and_the_sessions_in_which_pairing_stopped(tmp_path):
    stops = {"a": (None, None, 4, 3), "b": ("lost", "lost", 1, 1), "c": (None, "keys", 0, 0)}
    found = totals(source(tmp_path, sessions=s("a", "b", "c"), pairing=stops))
    assert found["unpaired"] == 4 and found["pairing_stopped"] == 2
    assert list(found).index("pairing_stopped") + 1 == list(found).index("unpaired")


def test_a_cause_of_other_counts_as_a_stop(tmp_path):
    stops = {"a": ("other", None, 1, 0), "b": (None, "other", 1, 0), "c": (None, None, 1, 0)}
    found = pairing(source(tmp_path, sessions=s("a", "b", "c"), pairing=stops))
    assert found["sessions_stopped"] == 2
    assert {row["side"] for row in found["causes"] if row["cause"] == "other"} == {
        "client",
        "server",
    }


def test_the_pairing_figures_follow_the_window_by_last_event(tmp_path):
    sessions = [
        ("long", "2026-02-20T00:00:00.000Z", "2026-03-04T00:00:00.000Z"),
        ("old", "2026-02-20T00:00:00.000Z", "2026-02-21T00:00:00.000Z"),
    ]
    stops = {"long": ("keys", None, 7, 2), "old": ("lost", None, 5, 5)}
    window = "2026-03-01T00:00:00.000Z"
    found = pairing(source(tmp_path, window, sessions=sessions, pairing=stops))
    assert found["sessions"] == 1 and found["responses"] == 7 and found["unpaired"] == 2
    assert found["causes"] == [{"side": "client", "cause": "keys", "sessions": 1}]


def sid(number):
    return f"s_{number:026d}"


def ids(*numbers):
    return [(sid(n), f"2026-03-0{n}T00:00:00.000Z") for n in numbers]


def test_the_stopped_list_has_one_entry_per_session_in_which_pairing_stopped(tmp_path):
    stops = {
        sid(3): (None, "keys", 4, 1),
        sid(1): ("lost", "lost", 3, 0),
        sid(2): (None, None, 9, 9),
        sid(4): ("planted-text", None, 2, 2),
    }
    found = pairing(source(tmp_path, sessions=ids(1, 2, 3, 4), pairing=stops))["stopped"]
    assert found == [
        {"session": sid(1), "client": "lost", "server": "lost", "responses": 3, "unpaired": 0},
        {"session": sid(3), "client": None, "server": "keys", "responses": 4, "unpaired": 1},
        {"session": sid(4), "client": "other", "server": None, "responses": 2, "unpaired": 2},
    ]
    assert list(pairing(source(tmp_path, sessions=ids(1)))) == [
        "sessions", "sessions_stopped", "responses", "unpaired", "causes", "stopped",
    ]  # fmt: skip


def test_the_stopped_list_of_nothing_is_empty(tmp_path):
    assert pairing(source(tmp_path))["stopped"] == []


def test_the_stopped_list_follows_the_window_by_last_event(tmp_path):
    sessions = [
        (sid(1), "2026-02-20T00:00:00.000Z", "2026-03-04T00:00:00.000Z"),
        (sid(2), "2026-02-20T00:00:00.000Z", "2026-02-21T00:00:00.000Z"),
    ]
    stops = {sid(1): ("keys", None, 7, 2), sid(2): ("lost", None, 5, 5)}
    window = "2026-03-01T00:00:00.000Z"
    found = pairing(source(tmp_path, window, sessions=sessions, pairing=stops))["stopped"]
    assert [row["session"] for row in found] == [sid(1)]


def test_a_stopped_session_whose_id_is_not_in_the_recorders_format_is_left_out_and_counted(
    tmp_path,
):
    stops = {"a": ("keys", None, 1, 0), sid(1): ("keys", None, 1, 0)}
    sessions = [("a", "2026-03-01T00:00:00.000Z"), *ids(1)]
    left = source(tmp_path, sessions=sessions, pairing=stops)
    found = pairing(left)
    assert [row["session"] for row in found["stopped"]] == [sid(1)]
    assert found["sessions_stopped"] == 2
    assert left.skipped == 0 and left.ids_left_out == 1


def test_the_session_id_pattern_accepts_exactly_the_recorders_alphabet(tmp_path):
    import string

    from vetlayer.record import _CROCKFORD
    from vetlayer.report import _SESSION_ID

    prefix, suffix = "s_" + "0" * 12, "0" * 13
    candidates = [*map(chr, range(128)), "a", "\u00c9", "\u0661"]
    accepted = {ch for ch in candidates if _SESSION_ID.fullmatch(prefix + ch + suffix)}
    assert accepted == set(_CROCKFORD)
    assert set(string.digits + string.ascii_uppercase) - set(_CROCKFORD) == set("ILOU")
    assert not _SESSION_ID.fullmatch(prefix + suffix)
    assert not _SESSION_ID.fullmatch("s_" + "0" * 27)


def test_the_id_of_a_session_made_by_the_recorder_matches_the_pattern(tmp_path):
    from report_sessions import started

    from vetlayer.report import _SESSION_ID

    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    session.close("close")
    assert _SESSION_ID.fullmatch(session.recorder.session_id)
