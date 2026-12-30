"""The guard in the report: what the totals leave out, and the section "The guard".

The sessions are made by the real recorder, told what a guard decided, and indexed by the real
index; the hostile rows are written into a database without constraints.
"""

import json
import sqlite3
from pathlib import Path

import pytest
import recording
from index_sessions import OK
from report_sessions import SHOP_TOOLS, day, run, shop_sessions, started
from test_report_hostile import LOOSE

from vetlayer import guard as guard_module
from vetlayer import report as report_module
from vetlayer.index import MAX_COUNT, OTHER, SCHEMA_VERSION, open_index, reindex
from vetlayer.report import (
    GUARD_CAUSE_MEANINGS,
    SENTENCES,
    Source,
    build_data,
    guard,
    make_report,
    render_json,
    render_text,
)

HELD = {"isError": True, "content": [{"type": "text", "text": "held"}]}
TOKEN = "zq-token"


def guarded(directory: Path, number: int):
    """A session of the shop recorded with the guard on, stamped on day `number`."""
    saved = recording.START
    recording.START = day(number)
    try:
        session = recording.Session(directory, token_param="confirm_token")
    finally:
        recording.START = saved
    session.list_tools(SHOP_TOOLS)
    return session


def ask(session, name: str, arguments: dict, word: str | None = None, cause: str | None = None):
    """One call as the guard decided it, with the answer of whoever answered."""
    request_id = next(session.ids)
    if word == "confirmed":
        arguments = {**arguments, "confirm_token": TOKEN}
    params = {"name": name, "arguments": arguments}
    message = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}
    decided = {} if word is None else {"guard": word, "cause": cause}
    session.recorder.message("client", message, **decided)
    answer = {"jsonrpc": "2.0", "id": request_id}
    if word in ("held", "refused"):
        session.recorder.message("proxy", {**answer, "result": HELD})
    else:
        session.recorder.message("server", {**answer, "result": OK})


def guard_sessions(directory: Path) -> None:
    """Two sessions with the guard on, each ending with the guard's count of calls passed on as
    the stdio proxy writes it, and one without."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    ask(one, "delete_ticket", {"ticket_id": 1}, "confirmed")
    ask(one, "delete_ticket", {"ticket_id": 1}, "refused", "used")
    ask(one, "delete_ticket", {"ticket_id": 2}, "held")
    ask(one, "post_tickets", {"subject": "bell"}, "held")
    ask(one, "post_tickets", {"subject": "bell"}, "refused", "expired")
    ask(one, "put_ticket_by_id", {"ticket_id": 1})
    ask(one, "put_ticket_by_id", {"ticket_id": 2})
    one.recorder.message("client", 7, guard="refused", cause="unreadable")
    one.close(guard_passed_on=4)

    two = guarded(directory, 2)
    ask(two, "delete_ticket", {"ticket_id": 1}, "held")
    ask(two, "delete_ticket", {"ticket_id": 3}, "refused", "used")
    ask(two, "delete_ticket", {"ticket_id": 3}, "refused", "unknown_token")
    ask(two, "post_ticket_comments", {"ticket_id": 1})
    two.recorder.message("client", 7, guard="refused", cause="unreadable")
    two.recorder.message("client", [8], guard="refused", cause="lookalike")
    two.close(guard_passed_on=1)

    three = started(directory, day(3))
    run(three, "put_ticket_by_id", {"ticket_id": 1})
    run(three, "delete_ticket", {"ticket_id": 1})
    three.close()


def data_of(directory: Path, since: str | None = None) -> dict:
    return make_report(directory, since).data


@pytest.fixture
def shop(tmp_path):
    guard_sessions(tmp_path)
    return tmp_path


def loose(path: Path, sessions=(), calls=(), others=()) -> Path:
    """A database without constraints: sessions `(id, guard)`, calls `(session, seq, tool,
    is_write, guard, guard_cause, args_hash)`, and rows of `guard_other`."""
    connection = sqlite3.connect(path)
    for statement in LOOSE:
        connection.execute(statement)
    for sid, flag in sessions:
        connection.execute(
            "INSERT INTO sessions (id, started, last_event, tool_calls, errors, responses,"
            " unpaired, guard, held_outside_calls, confirmed_outside_calls)"
            " VALUES (?, ?, ?, 0, 0, 0, 0, ?, 0, 0)",
            (sid, "2026-03-01T00:00:00.000Z", "2026-03-01T00:00:00.000Z", flag),
        )
    for row in calls:
        connection.execute(
            "INSERT INTO calls (session, seq, tool, ok, is_write, guard, guard_cause, args_hash)"
            " VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
            row,
        )
    for row in others:
        connection.execute("INSERT INTO guard_other VALUES (?, ?, ?)", row)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    return path


def of(path: Path) -> tuple[dict, int]:
    connection = open_index(path)
    try:
        source = Source(connection)
        return build_data(source, path.parent), source.skipped
    finally:
        connection.close()


# Refusals first: what a hostile index cannot make the report say


@pytest.mark.parametrize("word", ["Held", "allowed", "", 7, 1.5, b"held"])
def test_a_call_whose_guard_value_is_not_one_of_the_three_words_is_a_left_out_row(tmp_path, word):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1)],
        calls=[("s1", 1, "delete_ticket", 1, word, None, "h"), ("s1", 2, "x", 0, None, None, "h")],
    )
    data, skipped = of(path)
    assert skipped == 1
    assert data["totals"]["tool_calls"] == 1 and data["totals"]["calls_answered_by_guard"] == 0
    assert data["guard"]["tools"] == []


@pytest.mark.parametrize("cause", ["USED", "plantedmark4471\x1b[31m", "", "other"])
def test_a_cause_outside_the_fixed_set_is_printed_as_other_and_never_as_stored(tmp_path, cause):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1)],
        calls=[("s1", 1, "delete_ticket", 1, "refused", cause, "h")],
        others=[("s1", cause, 2)],
    )
    data, skipped = of(path)
    assert skipped == 0
    assert data["guard"]["refused_by_cause"] == [{"cause": OTHER, "calls": 1}]
    assert data["guard"]["refused_outside_calls"] == [{"cause": OTHER, "count": 2}]
    text = render_text(data) + render_json(data)
    assert "plantedmark" not in text and "USED" not in text and "\x1b" not in text


@pytest.mark.parametrize("cause", [7, 1.5, b"used"])
def test_a_cause_of_the_wrong_type_leaves_the_row_out(tmp_path, cause):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1)],
        calls=[("s1", 1, "delete_ticket", 1, "refused", cause, "h")],
        others=[("s1", cause, 2)],
    )
    data, skipped = of(path)
    assert skipped == 2
    assert data["guard"]["refused"] == 0 and data["guard"]["refused_outside_calls"] == []


@pytest.mark.parametrize("count", [-1, 0, "3", 1.5, None, 2**60])
def test_a_count_of_guard_other_that_is_no_plain_count_leaves_the_row_out(tmp_path, count):
    path = loose(tmp_path / "index.db", sessions=[("s1", 1)], others=[("s1", "used", count)])
    data, skipped = of(path)
    assert skipped == 1 and data["guard"]["refused_outside_calls"] == []


def test_the_sum_of_the_counts_of_a_cause_stays_a_plain_count(tmp_path):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1), ("s2", 1)],
        others=[("s1", "used", MAX_COUNT), ("s2", "used", MAX_COUNT), ("s2", "cap", 1)],
    )
    data, skipped = of(path)
    assert skipped == 0
    assert data["guard"]["refused_outside_calls"] == [
        {"cause": "used", "count": MAX_COUNT},
        {"cause": "cap", "count": 1},
    ]


def test_a_row_of_guard_other_without_a_session_row_is_a_left_out_row(tmp_path):
    path = loose(
        tmp_path / "index.db", sessions=[("s1", 1)], others=[("ghost", "used", 4), ("s1", "cap", 1)]
    )
    data, skipped = of(path)
    assert skipped == 1
    assert data["guard"]["refused_outside_calls"] == [{"cause": "cap", "count": 1}]


@pytest.mark.parametrize("flag", ["1", 2, -1, 1.0, b"1"])
def test_a_session_whose_guard_flag_is_no_flag_is_not_counted_as_guarded(tmp_path, flag):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", flag)],
        calls=[("s1", 1, "delete_ticket", 1, None, None, "h")],
    )
    data, skipped = of(path)
    assert data["guard"]["sessions"] == 0
    assert skipped == 1 and data["totals"]["tool_calls"] == 0
    assert SENTENCES["guard_none"] in render_text(data)


def test_a_session_whose_guard_flag_is_null_is_one_without_the_guard(tmp_path):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", None)],
        calls=[("s1", 1, "delete_ticket", 1, None, None, "h")],
    )
    data, skipped = of(path)
    assert skipped == 0 and data["guard"]["sessions"] == 0
    assert data["guard"]["writes_not_guarded"]["guard_off"] == [
        {"tool": "delete_ticket", "calls": 1}
    ]


def test_a_tool_name_of_a_guard_row_is_printed_as_any_name_is(tmp_path):
    name = "red\x1b[31m\ntool"
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1)],
        calls=[("s1", 1, name, 1, "held", None, None), ("s1", 2, name, 1, None, None, None)],
    )
    data, _ = of(path)
    text = render_text(data)
    assert "\x1b" not in text and "red?[31m?tool" in text


# The sections above count what was sent to the server


def test_held_and_refused_calls_are_in_no_count_of_the_sections_above(shop):
    data = data_of(shop)
    assert data["totals"]["tool_calls"] == 7
    assert data["totals"]["calls_answered_by_guard"] == 8
    assert data["totals"]["errors"] == 0 and data["totals"]["no_response"] == 0
    assert {row["tool"]: row["calls"] for row in data["tools"]} == {
        "put_ticket_by_id": 3,
        "delete_ticket": 2,
        "list_tickets": 1,
        "post_ticket_comments": 1,
    }
    assert data["repeated_calls"] == []
    assert data["sessions_ending_in_error"]["ending_in_error"] == 0
    assert {"tools": ["list_tickets", "delete_ticket"], "count": 1} in data["pairs"]


def test_a_tool_whose_calls_were_all_held_is_not_listed_as_never_called(shop):
    data = data_of(shop)
    assert "post_tickets" not in data["never_called"]["tools"]
    assert "get_customers" in data["never_called"]["tools"]
    assert all(row["tool"] != "post_tickets" for row in data["tools"])


def test_the_totals_say_how_many_calls_the_guard_answered_only_when_there_are_any(shop, tmp_path):
    text = render_text(data_of(shop))
    assert "  Tool calls held or refused by the guard and not passed on: 8\n" in text
    assert "  Tool calls passed on: 7\n" in text
    plain = tmp_path / "plain"
    plain.mkdir()
    shop_sessions(plain)
    data = data_of(plain)
    assert data["totals"]["calls_answered_by_guard"] == 0
    text = render_text(data)
    assert "by the guard" not in text and "passed on" not in text


def flat(text: str) -> str:
    return " ".join(text.split())


def test_a_session_with_only_a_held_call_is_not_said_to_have_no_recorded_call(tmp_path):
    """The call is recorded and was not passed on, and each section says which of the two it
    counts."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.close()
    data = data_of(tmp_path)
    assert data["sessions_ending_in_error"] == {
        "sessions_with_calls": 0,
        "ending_in_error": 0,
        "tools": [],
    }
    text = render_text(data)
    assert "No tool calls are recorded." not in text
    assert "recorded tool call" not in text and "Tool calls: " not in text
    assert (
        "2. Tools\n  No tool call was passed on.\n"
        "\n"
        "3. Pairs and triples of calls\n  No session has two tool calls passed on.\n"
        "\n"
        "  No session has three tool calls passed on.\n"
        "\n"
        "4. Sessions whose last tool call passed on returned an error\n"
        "  0 of 0 sessions with a tool call passed on.\n"
        "\n"
        "  In no session did the last tool call passed on return an error.\n"
    ) in text
    assert flat(text[text.index("5. Calls") : text.index("6. Tools")]).endswith(
        "No call passed on to a tool VetLayer classes as a write came without an earlier call "
        "passed on to a tool it classes as a read."
    )
    assert (
        "7. Repeated identical calls\n"
        "  No call passed on was repeated with the same tool and the same arguments in a session.\n"
    ) in text


def test_a_refused_batch_is_not_said_to_have_got_an_answer(tmp_path):
    session = guarded(tmp_path, 1)
    params = {"name": "delete_ticket", "arguments": {"ticket_id": 1}}
    message = {"jsonrpc": "2.0", "id": 50, "method": "tools/call", "params": params}
    session.recorder.message("client", [message], guard="refused", cause="unreadable")
    session.close()
    text = flat(render_text(data_of(tmp_path)))
    assert "answered by the guard" not in text and "a refused call got a refusal" not in text
    assert "Tool calls held or refused by the guard and not passed on: 1" in text
    assert "a refused call was not passed on, and got a refusal where the proxy could" in text


def test_the_section_does_not_say_that_held_calls_are_in_no_other_section(shop):
    """The totals count them, a tool that was only held was called, and the proxy's answers
    are among the responses."""
    text = flat(render_text(data_of(shop)))
    assert "in no section above" not in text
    assert "The responses include the proxy's own answers to calls it held or refused." in text
    assert "A tool call that was passed on and whose response was not paired" in text


def test_the_sentences_of_the_sections_with_calls_say_what_is_counted(tmp_path):
    """Each figure is of the calls passed on, and the held calls between them are not in it."""
    session = guarded(tmp_path, 1)
    for _ in range(2):
        ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
        ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    ask(session, "list_tickets", {"status": "open"})
    failed = session.call("list_tickets", {"status": "x"})
    session.result(failed, error={"code": -32000, "message": "refused"})
    session.close()
    text = flat(render_text(data_of(tmp_path)))
    for sentence in (
        "Tool calls passed on, per tool; calls the guard held or refused are left out. Err rate is",
        "Two calls that follow one another among the tool calls passed on in a session: most",
        "Three calls that follow one another among the tool calls passed on in a session: most",
        "1 of 1 sessions with a tool call passed on. How often each tool's call was the last one "
        "passed on in such a session.",
        "Calls passed on to a tool VetLayer classes as a write from its tool list entry, with no "
        "call passed on to a tool it classes as a read earlier in the same session.",
        "Tools a tool list named that no recorded call used; calls the guard held or refused "
        "count as calls here.",
        "Identical means the same tool and the same arguments, the confirmation token left out. "
        "Only calls passed on are looked at.",
        "Calls passed on that returned an error: 1",
        "Calls passed on with no recorded response: 0",
    ):
        assert sentence in text, sentence


def test_the_token_sentence_says_what_the_recorder_does(shop):
    text = flat(render_text(data_of(shop)))
    assert "never recorded" not in text
    assert "the value of a call's token parameter is not recorded." in text


def test_every_guarded_sentence_stands_for_one_of_a_report_without_a_guard():
    assert set(report_module.GUARDED_SENTENCES) < set(SENTENCES)
    assert set(report_module.GUARDED_HEADINGS) < set(report_module.HEADINGS)
    for text in report_module.GUARDED_SENTENCES.values():
        assert text.isascii() and not any(letter.isdigit() for letter in text)


# The section


def test_the_counts_per_tool_and_in_total(shop):
    found = data_of(shop)["guard"]
    assert (found["sessions"], found["held"], found["confirmed"], found["refused"]) == (2, 4, 1, 4)
    assert found["tools"] == [
        {"tool": "delete_ticket", "held": 3, "confirmed": 1, "refused": 3},
        {"tool": "post_tickets", "held": 1, "confirmed": 0, "refused": 1},
    ]


def test_the_section_says_that_a_lost_call_is_not_counted(tmp_path):
    """Two calls were confirmed and passed on, and the second did not fit in the recording."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    session.recorder.lost("client")
    session.close()
    text = render_text(data_of(tmp_path))
    assert "  Calls confirmed: 1\n" in text
    section = flat(text[text.index("9. The guard") :])
    counts, sentence = "Calls refused: 0", SENTENCES["guard_unsaid"]
    assert "lost" in sentence and "not counted" in sentence and "let through" in sentence
    assert f"{counts} {sentence}" in section, "it does not stand beside the counts"


def test_refusals_are_counted_by_cause_most_frequent_first_then_by_name(shop):
    found = data_of(shop)["guard"]
    assert found["refused_by_cause"] == [
        {"cause": "used", "calls": 2},
        {"cause": "expired", "calls": 1},
        {"cause": "unknown_token", "calls": 1},
    ]
    assert found["refused_outside_calls"] == [
        {"cause": "unreadable", "count": 2},
        {"cause": "lookalike", "count": 1},
    ]


def test_a_refused_call_without_an_id_is_in_the_report(tmp_path):
    session = guarded(tmp_path, 1)
    lone = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "delete_ticket"}}
    session.recorder.message("client", lone, guard="refused", cause="unreadable")
    session.close()
    data = data_of(tmp_path)
    assert data["guard"]["refused"] == 0
    assert data["guard"]["refused_outside_calls"] == [{"cause": "unreadable", "count": 1}]


def test_a_held_call_is_never_confirmed_without_a_later_confirmed_call_of_the_same_hash(shop):
    assert data_of(shop)["guard"]["never_confirmed"] == {
        "held": 4,
        "never_confirmed": 3,
        "without_hash": 0,
        "tools": [
            {"tool": "delete_ticket", "held": 3, "never_confirmed": 2},
            {"tool": "post_tickets", "held": 1, "never_confirmed": 1},
        ],
    }


def test_a_confirmed_call_before_the_held_one_or_in_another_session_does_not_confirm_it(tmp_path):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1), ("s2", 1)],
        calls=[
            ("s1", 1, "delete_ticket", 1, "confirmed", None, "h"),
            ("s1", 2, "delete_ticket", 1, "held", None, "h"),
            ("s2", 1, "delete_ticket", 1, "confirmed", None, "h"),
            ("s2", 2, "post_tickets", 1, "held", None, "h"),
            ("s2", 3, "delete_ticket", 1, "confirmed", None, "other-hash"),
        ],
    )
    data, _ = of(path)
    assert data["guard"]["never_confirmed"]["never_confirmed"] == 2


def test_a_held_call_without_a_hash_is_never_confirmed_and_counted_apart(tmp_path):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 1)],
        calls=[
            ("s1", 1, "delete_ticket", 1, "held", None, None),
            ("s1", 2, "delete_ticket", 1, "confirmed", None, None),
            ("s1", 3, "delete_ticket", 1, "held", None, "h"),
            ("s1", 4, "delete_ticket", 1, "confirmed", None, "h"),
        ],
    )
    data, _ = of(path)
    found = data["guard"]["never_confirmed"]
    assert (found["held"], found["never_confirmed"], found["without_hash"]) == (2, 1, 1)
    assert "1 of them has no recorded argument hash" in " ".join(render_text(data).split())


def together(tmp_path, *steps) -> tuple[dict, str]:
    """The report's data and its section 9, over one session with no tool list whose calls are
    `steps`, `(tool, what the guard decided)`, all with the same arguments."""
    session = recording.Session(tmp_path, token_param="confirm_token")
    for name, word in steps:
        ask(session, name, {"id": 1}, word)
    session.close()
    data = data_of(tmp_path)
    text = flat(render_text(data))
    return data, text[text.index("9. The guard") :]


def test_held_tools_the_recording_does_not_name_are_said_to_be_counted_together(tmp_path):
    """remove_bike was held and never confirmed, and the recording cannot tell it from the
    tool that was: both are `<unlisted>`, with the same arguments."""
    steps = [("remove_tire", "held"), ("remove_bike", "held"), ("remove_tire", "confirmed")]
    data, section = together(tmp_path, *steps)
    assert data["guard"]["never_confirmed"] == {
        "held": 2,
        "never_confirmed": 0,
        "without_hash": 0,
        "tools": [],
        "held_unlisted": 2,
    }
    assert (
        "Held calls never confirmed: 0 of 2 Tools the recording does not name are counted "
        "together as <unlisted>, so a confirmed call of one also counts for another with the "
        "same arguments, and a call held before the recording named its tool and confirmed after "
        "that counts as never confirmed."
    ) in section
    assert SENTENCES["guard_never_none"] not in section


def test_the_sentence_stands_beside_the_tools_that_were_never_confirmed(tmp_path):
    data, section = together(tmp_path, ("remove_tire", "held"))
    assert data["guard"]["never_confirmed"]["held_unlisted"] == 1
    assert data["guard"]["never_confirmed"]["tools"] == [
        {"tool": "<unlisted>", "held": 1, "never_confirmed": 1}
    ]
    assert SENTENCES["guard_never_unlisted"] in section
    assert "Tool Never confirmed Held <unlisted> 1 1" in section


def test_a_call_held_before_its_tool_was_named_and_confirmed_after_that_is_told(tmp_path):
    session = recording.Session(tmp_path, token_param="confirm_token")
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.list_tools(SHOP_TOOLS)
    ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    session.close()
    data = data_of(tmp_path)
    assert [(row["tool"], row["confirmed"]) for row in data["guard"]["tools"]] == [
        ("<unlisted>", 0),
        ("delete_ticket", 1),
    ]
    text = flat(render_text(data))
    assert "Held calls never confirmed: 1 of 1" in text
    assert (
        "a call held before the recording named its tool and confirmed after that counts as "
        "never confirmed."
    ) in text


def test_a_tool_that_leaves_a_later_list_keeps_its_name(tmp_path):
    """So no call is held under a name and confirmed as `<unlisted>`: the recorder forgets no
    tool in a session."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.list_tools([recording.tool("get_tickets", ["status"])])
    session.list_tools([])
    ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    session.close()
    found = data_of(tmp_path)["guard"]
    assert [(row["tool"], row["held"], row["confirmed"]) for row in found["tools"]] == [
        ("delete_ticket", 1, 1)
    ]
    assert found["never_confirmed"]["never_confirmed"] == 0


def test_without_a_held_call_of_an_unnamed_tool_nothing_is_said_of_them(tmp_path):
    """Neither when all held tools are named nor when such a tool was only refused."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    ask(session, "remove_bike", {"id": 1}, "refused", "unreadable")
    session.close()
    data = data_of(tmp_path)
    assert "held_unlisted" not in data["guard"]["never_confirmed"]
    text = flat(render_text(data))
    assert SENTENCES["guard_never_none"] in text
    assert SENTENCES["guard_never_unlisted"] not in text


def test_long_names_that_differ_only_at_their_end_are_two_tools(tmp_path):
    """The recorder writes a whole name or the marker, and the report cuts a name only where it
    prints it, so no other pair of tools shares a name here."""
    first, second = "remove_" + "x" * 193, "remove_" + "x" * 192 + "y"
    session = recording.Session(tmp_path, token_param="confirm_token")
    session.list_tools([recording.tool(name, ["id"]) for name in (first, second)])
    ask(session, first, {"id": 1}, "held")
    ask(session, second, {"id": 1}, "held")
    ask(session, first, {"id": 1}, "confirmed")
    session.close()
    data = data_of(tmp_path)
    assert data["guard"]["never_confirmed"]["tools"] == [
        {"tool": second, "held": 1, "never_confirmed": 1}
    ]


def test_write_calls_that_are_not_guarded_are_split_by_whether_the_guard_was_on(shop):
    assert data_of(shop)["guard"]["writes_not_guarded"] == {
        "guard_on": [
            {"tool": "put_ticket_by_id", "calls": 2},
            {"tool": "post_ticket_comments", "calls": 1},
        ],
        "guard_off": [
            {"tool": "delete_ticket", "calls": 1},
            {"tool": "put_ticket_by_id", "calls": 1},
        ],
    }


def test_only_the_ten_tools_with_the_most_such_calls_are_listed(tmp_path):
    calls = [
        ("s1", seq, f"post_{seq % 12:02d}", 1, None, None, None)
        for seq in range(1, 12 * 3)
        if seq % 12 < 11 or seq < 12
    ]
    path = loose(tmp_path / "index.db", sessions=[("s1", 1)], calls=calls)
    data, _ = of(path)
    rows = data["guard"]["writes_not_guarded"]["guard_on"]
    assert len(rows) == report_module.TOP
    assert "post_11" not in [row["tool"] for row in rows]


def test_the_section_follows_the_window(shop):
    found = data_of(shop, "2026-03-02")["guard"]
    assert (found["sessions"], found["held"], found["refused"]) == (1, 1, 2)
    assert found["refused_outside_calls"] == [
        {"cause": "lookalike", "count": 1},
        {"cause": "unreadable", "count": 1},
    ]
    found = data_of(shop, "2026-03-03")["guard"]
    assert found["sessions"] == 0 and found["tools"] == []


def test_every_cause_has_a_phrase_and_no_phrase_is_without_a_cause():
    assert set(GUARD_CAUSE_MEANINGS) == set(guard_module.CAUSES) | {
        "declined",
        "unknown_caller",
        "not_recorded",
        OTHER,
    }
    assert GUARD_CAUSE_MEANINGS["declined"] == "a person was asked and did not agree to the call"
    assert GUARD_CAUSE_MEANINGS["unknown_caller"] == (
        "the proxy could not tell who was asking, or the upstream did not accept them"
    )
    assert GUARD_CAUSE_MEANINGS["not_recorded"] == (
        "the call could not be recorded first, which require_recording in the config asks for"
    )
    assert "caller" not in GUARD_CAUSE_MEANINGS
    for phrase in GUARD_CAUSE_MEANINGS.values():
        assert phrase and phrase.isascii() and not phrase.endswith(".")


def test_the_phrases_of_the_two_causes_about_names_hold_for_every_name_they_are_given_for():
    """`lookalike` is given for a key at the top or in `params`, the method, a tool name and an
    argument name; `token_param_taken` also for a parameter that is only like the token's."""
    assert GUARD_CAUSE_MEANINGS["lookalike"] == (
        "a key, the method or a name looked like another one without being it, or could not be "
        "compared safely (too long, or with a character that may be read in more than one way)"
    )
    assert GUARD_CAUSE_MEANINGS["token_param_taken"] == (
        "the tool has a parameter of its own that the guard cannot tell from the confirmation "
        "token parameter"
    )


def test_the_causes_shown_are_explained_and_the_others_are_not(shop):
    text = render_text(data_of(shop))
    section = text[text.index("9. The guard") :]
    for cause in ("used", "expired", "unknown_token", "unreadable", "lookalike"):
        assert f"    {cause}: " in section
    for cause in ("cap", "internal", "other_tool", "token_param_taken"):
        assert f"    {cause}: " not in section


def test_without_a_guarded_session_the_section_is_one_sentence(tmp_path):
    shop_sessions(tmp_path)
    data = data_of(tmp_path)
    assert data["guard"]["sessions"] == 0
    text = render_text(data)
    assert text.endswith("9. The guard\n  " + SENTENCES["guard_none"] + "\n")


def test_a_guarded_session_without_a_guarded_call_prints_the_section(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.close()
    data = data_of(tmp_path)
    text = render_text(data)
    assert data["guard"]["sessions"] == 1
    assert SENTENCES["guard_none"] not in text
    assert "  Sessions recorded with the guard on: 1 of 1\n" in text
    assert SENTENCES["guard_tools_empty"] in text


def test_a_guard_value_in_a_session_without_the_flag_prints_the_section(tmp_path):
    path = loose(
        tmp_path / "index.db",
        sessions=[("s1", 0)],
        calls=[("s1", 1, "delete_ticket", 1, "held", None, "h")],
    )
    data, _ = of(path)
    text = render_text(data)
    assert SENTENCES["guard_none"] not in text and "  Calls held: 1\n" in text


def test_the_text_of_the_section_is_ascii_within_the_width_and_has_no_session_id(shop):
    reindex(shop)
    text = render_text(data_of(shop))
    section = text[text.index("9. The guard") :]
    assert section.isascii() and all(len(line) <= 100 for line in section.splitlines())
    assert "s_0" not in section
    assert list(json.loads(render_json(data_of(shop)))["guard"]) == [
        "sessions",
        "held",
        "confirmed",
        "refused",
        "tools",
        "refused_by_cause",
        "refused_outside_calls",
        "never_confirmed",
        "writes_not_guarded",
        "guarded_not_listed",
    ]


def test_the_section_function_reads_the_calls_once_with_the_others(shop):
    reindex(shop)
    connection = open_index(shop / "index.db")
    try:
        source = Source(connection)
        first = guard(source)
        assert guard(source) == first and source.skipped == 0
    finally:
        connection.close()


def test_the_help_of_report_names_the_guard_section():
    from test_cli import invoke

    helped = " ".join(invoke("report", "--help").stdout.split())
    assert "what the guard held, confirmed and refused" in helped
