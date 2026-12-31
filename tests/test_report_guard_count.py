"""The report counts a call the guard held or confirmed whatever kind of event the recorder wrote
for it, and compares the calls it counts as passed on with the guard's own count.

A call the recorder cannot read plainly is an `other` event that carries the guard's word and
no tool; here it is one whose params has a look-alike of `_meta`. The sessions are made by the
real recorder, told what a guard decided, and indexed by the real index; the hostile rows are
written into a database without constraints.

The expected sections in `tests/fixtures/report/guard_count_*.txt` are written by running this
file, `uv run python tests/test_report_guard_count.py`, never by hand.
"""

import json
import sqlite3
from pathlib import Path

import pytest
import recording
from index_sessions import OK
from report_sessions import day, run, started
from test_report_guard import HELD, TOKEN, ask, guarded
from test_report_hostile import LOOSE

from vetlayer.index import MAX_COUNT, SCHEMA_VERSION, open_index, reindex
from vetlayer.record import MAX_GUARD_PASSED_ON
from vetlayer.report import SENTENCES, Source, build_data, make_report, render_text

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "report"
DELETE = {"ticket_id": 1}


def outside(session, name: str, arguments: dict, word: str | None = None) -> None:
    """One call the recorder writes as an `other` event, as the guard decided it, with the
    answer of whoever answered."""
    request_id = next(session.ids)
    if word == "confirmed":
        arguments = {**arguments, "confirm_token": TOKEN}
    params = {"name": name, "arguments": arguments, "_Meta": {}}
    message = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}
    session.recorder.message("client", message, **({} if word is None else {"guard": word}))
    answer = {"jsonrpc": "2.0", "id": request_id}
    if word == "held":
        session.recorder.message("proxy", {**answer, "result": HELD})
    else:
        session.recorder.message("server", {**answer, "result": OK})


def data_of(directory: Path) -> dict:
    return make_report(directory, None).data


def section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def flat(text: str) -> str:
    return " ".join(text.split())


def loose(path: Path, rows: list[tuple]) -> Path:
    """A database without constraints holding sessions `(id, guard, guard_passed_on,
    held_outside_calls, confirmed_outside_calls)`."""
    connection = sqlite3.connect(path)
    for statement in LOOSE:
        connection.execute(statement)
    for row in rows:
        connection.execute(
            "INSERT INTO sessions (id, started, last_event, tool_calls, errors, responses,"
            " unpaired, guard, tool_lists, guard_passed_on, held_outside_calls,"
            " confirmed_outside_calls) VALUES (?, ?, ?, 0, 0, 0, 0, ?, 0, ?, ?, ?)",
            (row[0], "2026-03-01T00:00:00.000Z", "2026-03-01T00:00:00.000Z", *row[1:]),
        )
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


def rewritten(directory: Path, edit) -> None:
    for path in (directory / "sessions").glob("*.jsonl"):
        events = [json.loads(text) for text in path.read_text().splitlines() if text]
        edit(events)
        path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


# Sessions, each as a proxy with the guard on would have it recorded.


def held_and_confirmed(directory: Path, form: str, number: int = 1, count: int | None = 1):
    """One guarded call held and then confirmed; `form` names which of the two lines the
    recorder could not read plainly."""
    session = guarded(directory, number)
    first = outside if form in ("both", "first") else ask
    second = outside if form in ("both", "confirmation") else ask
    first(session, "delete_ticket", DELETE, "held")
    second(session, "delete_ticket", DELETE, "confirmed")
    session.close(**({} if count is None else {"guard_passed_on": count}))
    return session


def outside_section_sessions(directory: Path) -> None:
    """Session 1: a call held and confirmed on lines not recorded as requests, a call held and
    never confirmed, and an unguarded call. Session 2: a call held, and its confirmation on a
    line not recorded as a request. Session 3: a call held and never confirmed. Each ends with
    the guard's count, which agrees with the recording."""
    one = guarded(directory, 1)
    outside(one, "delete_ticket", DELETE, "held")
    outside(one, "delete_ticket", DELETE, "confirmed")
    ask(one, "post_tickets", {"subject": "bell"}, "held")
    ask(one, "list_tickets", {"status": "open"})
    one.close(guard_passed_on=2)
    two = guarded(directory, 2)
    ask(two, "delete_ticket", {"ticket_id": 2}, "held")
    outside(two, "delete_ticket", {"ticket_id": 2}, "confirmed")
    two.close(guard_passed_on=1)
    three = guarded(directory, 3)
    ask(three, "put_ticket_by_id", {"ticket_id": 3}, "held")
    three.close(guard_passed_on=0)


def difference_sessions(directory: Path) -> None:
    """Session 1: the guard passed on three calls and the recording shows two, for one was on a
    line the recorder could not read plainly and the guard decided nothing about. Session 2: the
    recording shows a call passed on and the guard counted none."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    outside(one, "get_tickets", {"status": "open"})
    ask(one, "delete_ticket", DELETE, "held")
    ask(one, "delete_ticket", DELETE, "confirmed")
    one.close(guard_passed_on=3)
    two = guarded(directory, 2)
    ask(two, "list_tickets", {"status": "closed"})
    two.close(guard_passed_on=0)


def missing_sessions(directory: Path) -> None:
    """Session 1 ends with the guard's count, session 2 ends without it, session 3 never ends;
    a fourth session is recorded without the guard."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    one.close(guard_passed_on=1)
    two = guarded(directory, 2)
    ask(two, "list_tickets", {"status": "open"})
    two.close()
    three = guarded(directory, 3)
    ask(three, "get_tickets", {"status": "open"})
    ask(three, "get_tickets", {"status": "closed"})
    four = started(directory, day(4))
    run(four, "list_tickets", {"status": "open"})
    four.close()


def partial_sessions(directory: Path) -> None:
    """Session 1: the guard passed on two calls and the recording shows one, for one was on a
    line the recorder could not read plainly. Session 2: a call passed on, and the session ends
    without the guard's count."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    outside(one, "get_tickets", {"status": "open"})
    one.close(guard_passed_on=2)
    two = guarded(directory, 2)
    ask(two, "list_tickets", {"status": "closed"})
    two.close()


def mixed_sessions(directory: Path) -> None:
    """The events of both kinds that are no request in one folder. Session 1: an unguarded call;
    a call held and confirmed on lines not recorded as requests; a call held; a confirmed and a
    held call lost and told by their word. Session 2: an unguarded call passed on and lost with
    no word. Session 3: a call held, in a recording that says its counts are not complete."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    outside(one, "delete_ticket", DELETE, "held")
    outside(one, "delete_ticket", DELETE, "confirmed")
    ask(one, "post_tickets", {"subject": "bell"}, "held")
    one.recorder.lost("client", guard="confirmed")
    one.recorder.lost("client", guard="held")
    one.close(guard_passed_on=3)
    two = guarded(directory, 2)
    ask(two, "list_tickets", {"status": "closed"})
    two.recorder.lost("client")
    two.close(guard_passed_on=2)
    three = guarded(directory, 3)
    ask(three, "put_ticket_by_id", {"ticket_id": 3}, "held")
    three.recorder.guard_incomplete(1)
    three.close(guard_passed_on=0)


MIXED = "guard_count_lost_mixed_report.txt"  # the whole report, not a section

SECTIONS = {
    "guard_count_outside_section.txt": outside_section_sessions,
    "guard_count_difference_section.txt": difference_sessions,
    "guard_count_missing_section.txt": missing_sessions,
    "guard_count_partial_section.txt": partial_sessions,
}


def section_of(make, directory: Path) -> str:
    make(directory)
    return section(render_text(data_of(directory)))


# Failure paths first: what a hostile index or recording cannot make the report say.


@pytest.mark.parametrize("value", ["3", -1, 2.5, MAX_GUARD_PASSED_ON + 1, MAX_COUNT + 1, b"\x01"])
def test_a_count_of_the_guard_that_cannot_be_used_leaves_the_row_out(tmp_path, value):
    data, skipped = of(loose(tmp_path / "index.db", [("s1", 1, value, 0, 0)]))
    assert skipped == 1
    assert "guard_count" not in data["guard"]
    assert "count of calls passed on" not in render_text(data)


def test_the_largest_count_of_the_guard_is_used(tmp_path):
    data, skipped = of(loose(tmp_path / "index.db", [("s1", 1, MAX_GUARD_PASSED_ON, 0, 0)]))
    assert skipped == 0
    assert data["guard"]["guard_count"]["passed_on_by_guard"] == MAX_GUARD_PASSED_ON


@pytest.mark.parametrize("column", [1, 2])
@pytest.mark.parametrize("value", [None, "1", -1, 1.5, MAX_COUNT + 1, b"\x01"])
def test_a_count_outside_the_calls_that_cannot_be_used_leaves_the_row_out(tmp_path, column, value):
    row = [0, 1, 1]
    row[column] = value
    data, skipped = of(loose(tmp_path / "index.db", [("s1", 1, *row)]))
    assert skipped == 1
    assert (data["guard"]["held"], data["guard"]["confirmed"]) == (0, 0)
    assert data["totals"]["tool_calls"] == 0 and "outside_requests" not in data["guard"]


def test_the_counts_of_a_session_without_the_guard_flag_are_not_read(tmp_path):
    data, skipped = of(loose(tmp_path / "index.db", [("s1", 0, 4, 2, 3), ("s2", None, 4, 2, 3)]))
    assert skipped == 0
    assert data["guard"]["sessions"] == 0 and data["totals"]["tool_calls"] == 0
    assert SENTENCES["guard_none"] in render_text(data)


def test_a_session_that_ended_without_the_guards_count_is_said_to_have_none(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    outside(session, "get_tickets", {"status": "open"})
    session.close()
    found = data_of(tmp_path)["guard"]
    assert found["guard_count"] == {
        "sessions_with_count": 0,
        "sessions_without_count": 1,
        "passed_on_by_guard": 0,
        "passed_on_recorded": 0,
        "not_recorded": 0,
        "recorded_beyond": 0,
    }
    text = flat(render_text(data_of(tmp_path)))
    assert "Sessions with the guard's count of calls passed on: 0 of 1" in text
    assert flat(SENTENCES["guard_count_missing"]) in text
    assert "not recorded as a call" not in text


def test_a_session_cut_off_before_its_end_has_no_count_and_no_difference(tmp_path):
    held_and_confirmed(tmp_path, "both", count=5)

    def cut(events):
        assert events[-1]["kind"] == "session_end"
        del events[-1]

    rewritten(tmp_path, cut)
    data = data_of(tmp_path)
    assert data["guard"]["guard_count"]["sessions_without_count"] == 1
    assert data["guard"]["guard_count"]["not_recorded"] == 0
    assert (data["totals"]["tool_calls"], data["guard"]["held"]) == (1, 1)


def test_a_word_on_an_event_of_the_server_is_not_counted(tmp_path):
    held_and_confirmed(tmp_path, "both", count=0)

    def edit(events):
        for event in events:
            if event.get("guard") in ("held", "confirmed"):
                event["from"] = "server"

    rewritten(tmp_path, edit)
    data = data_of(tmp_path)
    assert data["totals"]["tool_calls"] == 0
    assert (data["guard"]["held"], data["guard"]["confirmed"]) == (0, 0)
    assert "outside_requests" not in data["guard"] and "guard_count" not in data["guard"]
    assert SENTENCES["guard_tools_empty"] in render_text(data)


def test_words_of_a_recording_made_with_the_guard_off_are_not_counted(tmp_path):
    held_and_confirmed(tmp_path, "both")

    def edit(events):
        del events[0]["guard"]

    rewritten(tmp_path, edit)
    data = data_of(tmp_path)
    assert data["guard"]["sessions"] == 0 and data["totals"]["tool_calls"] == 0
    assert SENTENCES["guard_none"] in render_text(data)


def test_a_word_outside_the_guards_words_is_not_counted(tmp_path):
    held_and_confirmed(tmp_path, "both", count=0)

    def edit(events):
        for event in events:
            if event.get("guard") in ("held", "confirmed"):
                event["guard"] = "allowed"

    rewritten(tmp_path, edit)
    data = data_of(tmp_path)
    assert (data["totals"]["tool_calls"], data["guard"]["held"]) == (0, 0)


# What the report says of calls on lines not recorded as a request.


@pytest.mark.parametrize("form", ["both", "first", "confirmation"])
def test_a_call_held_and_confirmed_by_any_form_is_passed_on_once_held_once_confirmed_once(
    tmp_path, form
):
    held_and_confirmed(tmp_path, form)
    data = data_of(tmp_path)
    found = data["guard"]
    assert data["totals"]["tool_calls"] == 1
    assert data["totals"]["calls_answered_by_guard"] == 1
    assert (found["held"], found["confirmed"], found["refused"]) == (1, 1, 0)
    expected = {"both": (1, 1), "first": (1, 0), "confirmation": (0, 1)}[form]
    assert (found["outside_requests"]["held"], found["outside_requests"]["confirmed"]) == expected
    assert found["never_confirmed"]["never_confirmed"] == 0
    assert "confirmation_not_known" not in found["never_confirmed"]  # one held, one confirmed
    assert "guard_count" not in found
    text = render_text(data)
    assert "  Tool calls passed on: 1\n" in text
    assert "  Held calls never confirmed: 0 of 1\n" in text
    assert SENTENCES["guard_never_none"] in text


def test_the_table_and_the_line_outside_it_add_up_to_the_counts(tmp_path):
    outside_section_sessions(tmp_path)
    data = data_of(tmp_path)
    found = data["guard"]
    assert found["outside_requests"] == {"held": 1, "confirmed": 2}
    assert (found["held"], found["confirmed"]) == (4, 2)
    assert sum(row["held"] for row in found["tools"]) + 1 == found["held"]
    assert sum(row["confirmed"] for row in found["tools"]) + 2 == found["confirmed"]
    assert data["totals"]["tool_calls"] == 3
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 2
    text = render_text(data)
    assert "  Of them, on lines not recorded as a request for a tool call: 2\n" in text
    assert "  Calls on lines not recorded as a request, tool not known: held 1, confirmed 2\n" in (
        text
    )
    assert flat(SENTENCES["guard_outside_calls"]) in flat(text)


def test_a_held_call_whose_confirmation_may_be_outside_is_not_said_to_be_never_confirmed(
    tmp_path,
):
    outside_section_sessions(tmp_path)
    never = data_of(tmp_path)["guard"]["never_confirmed"]
    # Session 1: post_tickets is held with a confirmation outside in its session, and the call
    # held outside has no tool; session 2: the held call has its confirmation outside; session
    # 3: put_ticket_by_id is held and nothing in its session was confirmed outside. In session 1 two
    # calls were held and one was confirmed, so one of the two is open, and in session 2 one and
    # one, so none is.
    assert never == {
        "held": 4,
        "never_confirmed": 1,
        "without_hash": 0,
        "tools": [{"tool": "put_ticket_by_id", "held": 1, "never_confirmed": 1}],
        "confirmation_not_known": 1,
        "never_confirmed_at_most": 2,
        "at_most_held_minus_confirmed": True,
    }
    text = flat(render_text(data_of(tmp_path)))
    assert "Held calls never confirmed: at least 1 and at most 2 of 4" in text
    assert "Tool Never confirmed, at least Held put_ticket_by_id 1 1" in text
    assert flat(SENTENCES["guard_never_unknown"]) in text
    assert SENTENCES["guard_never_none"] not in text


def test_each_section_of_the_rows_says_how_many_calls_passed_on_are_not_among_them(tmp_path):
    outside_section_sessions(tmp_path)
    data = data_of(tmp_path)
    assert data["totals"]["tool_calls_not_recorded_as_request"] == 2
    text = render_text(data)
    scope = (
        "  This section counts the calls recorded as requests. 2 calls passed on (section 1) are "
        "not among\n  them.\n\n"
    )
    assert text.count(scope) == 5
    assert flat(SENTENCES["outside_scope"]) in flat(text)


SCOPE = "This section counts the calls recorded as requests."
LINES = f"{SCOPE} Lines not recorded as a request are not among them (section 9):"
OUTSIDE_FORMS = {
    (1, 0): "1 line of a held call.",
    (2, 0): "2 lines of held calls.",
    (0, 1): "1 line of a confirmed call.",
    (0, 2): "2 lines of confirmed calls.",
    (1, 1): "1 line of a held call and 1 of a confirmed call.",
    (1, 2): "1 line of a held call and 2 of confirmed calls.",
    (2, 1): "2 lines of held calls and 1 of a confirmed call.",
    (2, 2): "2 lines of held calls and 2 of confirmed calls.",
}


@pytest.mark.parametrize(("held", "confirmed"), OUTSIDE_FORMS)
def test_section_6_names_the_held_and_the_confirmed_lines_not_among_its_calls(
    tmp_path, held, confirmed
):
    session = guarded(tmp_path, 1)
    for number in range(held):
        outside(session, "delete_ticket", {"ticket_id": number}, "held")
    for number in range(confirmed):
        outside(session, "post_tickets", {"ticket_id": number}, "confirmed")
    session.close(guard_passed_on=confirmed)
    text = flat(render_text(data_of(tmp_path)))
    assert text.count(SCOPE) == (6 if confirmed else 1)
    assert f"6. Tools listed and never called {LINES} {OUTSIDE_FORMS[held, confirmed]} " in text
    assert text.count(f"{SCOPE} {confirmed} call") == (5 if confirmed else 0)
    key, other = ("outside_scope", "outside_scope_held")[:: 1 if confirmed else -1]
    assert flat(SENTENCES[key]) in text and flat(SENTENCES[other]) not in text


UNRECORDED_ONE = "1 call passed on by the guard and not recorded as a call passed on"
UNRECORDED_TWO = "2 calls passed on by the guard and not recorded as calls passed on"
UNRECORDED_FORMS = {
    (0, 0, 1): f"{SCOPE} {UNRECORDED_ONE} (section 9) is not among them.",
    (0, 0, 2): f"{SCOPE} {UNRECORDED_TWO} (section 9) are not among them.",
    (1, 0, 1): f"{LINES} 1 line of a held call. Nor is {UNRECORDED_ONE}.",
    (0, 2, 2): f"{LINES} 2 lines of confirmed calls. Nor are {UNRECORDED_TWO}.",
    (
        2,
        1,
        2,
    ): f"{LINES} 2 lines of held calls and 1 of a confirmed call. Nor are {UNRECORDED_TWO}.",
}
WRITES = {
    1: (
        "This is judged from the calls recorded as requests. 1 call the guard passed on is not "
        "recorded as a call passed on and is not judged here; it may be a call to a tool VetLayer "
        "classes as a write that the guard does not guard."
    ),
    2: (
        "This is judged from the calls recorded as requests. 2 calls the guard passed on are not "
        "recorded as calls passed on and are not judged here; among them may be calls to tools "
        "VetLayer classes as a write that the guard does not guard."
    ),
}


PAIRING = {
    1: (
        "whether it returned an error is not known. The 1 call the guard passed on that is not "
        "recorded as a call passed on is not counted there: whether it was answered is not known. "
        "The responses include"
    ),
    2: (
        "whether it returned an error is not known. The 2 calls the guard passed on that are not "
        "recorded as calls passed on are not counted there: whether they were answered is not "
        "known. The responses include"
    ),
}


@pytest.mark.parametrize(("held", "confirmed", "unrecorded"), UNRECORDED_FORMS)
def test_calls_the_guard_passed_on_and_not_recorded_are_named_in_each_form(
    tmp_path, held, confirmed, unrecorded
):
    session = guarded(tmp_path, 1)
    for number in range(held):
        outside(session, "delete_ticket", {"ticket_id": number}, "held")
    for number in range(confirmed):
        outside(session, "post_tickets", {"ticket_id": number}, "confirmed")
    session.close(guard_passed_on=confirmed + unrecorded)
    data = data_of(tmp_path)
    assert data["guard"]["guard_count"]["not_recorded"] == unrecorded
    text = flat(render_text(data))
    passed = confirmed + unrecorded
    among = (
        "1 call passed on (section 1) is"
        if passed == 1
        else f"{passed} calls passed on (section 1) are"
    )
    assert text.count(f"{SCOPE} {among} not among them.") == 5
    assert (
        f"6. Tools listed and never called {UNRECORDED_FORMS[held, confirmed, unrecorded]} " in text
    )
    assert text.count(SCOPE) == 6
    line = (
        f"Calls passed on by the guard's count and not recorded as a call passed on: {unrecorded}"
    )
    assert f"{line} (section 9)" in text
    assert flat(SENTENCES["outside_scope_unrecorded"]) in text
    assert flat(SENTENCES["outside_scope"]) not in text
    assert WRITES[unrecorded] in text
    assert PAIRING[unrecorded] in text


def test_the_sentence_on_calls_not_recorded_follows_the_table_of_writes(tmp_path):
    """A call to a write tool the guard did not decide, recorded as a request, so the table of
    such calls prints; and a call the guard passed on that the recording does not show."""
    session = guarded(tmp_path, 1)
    ask(session, "post_tickets", {"subject": "bell"})
    session.close(guard_passed_on=2)
    data = data_of(tmp_path)
    assert data["guard"]["writes_not_guarded"]["guard_on"] == [{"tool": "post_tickets", "calls": 1}]
    assert data["guard"]["guard_count"]["not_recorded"] == 1
    nine = render_text(data).split("\n9. ", 1)[1]
    parts = [flat(part) for part in nine.split("\n\n")]
    place = parts.index(flat(SENTENCES["guard_writes_on"]))
    assert parts[place + 1] == "Tool Calls post_tickets 1"
    assert parts[place + 2] == WRITES[1]


MAY_HAVE_MORE = "A session without the guard's count (section 9) may have more."


@pytest.mark.parametrize("count", [None, 1], ids=["without the count", "with the count"])
def test_a_scope_line_says_a_session_without_the_count_may_have_more(tmp_path, count):
    """A call confirmed on a line not recorded as a request, and nothing the count would add."""
    session = guarded(tmp_path, 1)
    outside(session, "post_tickets", {"ticket_id": 1}, "confirmed")
    session.close(**({} if count is None else {"guard_passed_on": count}))
    data = data_of(tmp_path)
    assert data["guard"].get("guard_count", {}).get("not_recorded", 0) == 0
    text = flat(render_text(data))
    more = "" if count else f" {MAY_HAVE_MORE}"
    passed = f"{SCOPE} 1 call passed on (section 1) is not among them.{more}"
    assert text.count(passed + " ") == 5
    six = f"6. Tools listed and never called {LINES} 1 line of a confirmed call.{more} "
    assert six in text
    assert text.count(MAY_HAVE_MORE) == (0 if count else 6)


def test_a_session_recorded_without_the_guard_does_not_say_a_session_may_have_more(tmp_path):
    """The sentence is about sessions recorded with the guard on: a session recorded without
    the guard has no count by design, and does not make the scope lines say it."""
    session = guarded(tmp_path, 1)
    outside(session, "post_tickets", {"ticket_id": 1}, "confirmed")
    session.close(guard_passed_on=1)
    plain = started(tmp_path, day(2))
    run(plain, "list_tickets", {"status": "open"})
    plain.close()
    data = data_of(tmp_path)
    assert (data["totals"]["sessions"], data["guard"]["sessions"]) == (2, 1)
    assert "guard_count" not in data["guard"]
    text = flat(render_text(data))
    passed = f"{SCOPE} 1 call passed on (section 1) is not among them. "
    assert text.count(passed) == 5
    assert f"6. Tools listed and never called {LINES} 1 line of a confirmed call. " in text
    assert MAY_HAVE_MORE not in text


@pytest.mark.parametrize("count", [None, 0], ids=["without the count", "with the count"])
def test_section_6_held_only_says_a_session_without_the_count_may_have_more(tmp_path, count):
    session = guarded(tmp_path, 1)
    outside(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.close(**({} if count is None else {"guard_passed_on": count}))
    text = flat(render_text(data_of(tmp_path)))
    more = "" if count is not None else f" {MAY_HAVE_MORE}"
    assert f"6. Tools listed and never called {LINES} 1 line of a held call.{more} " in text
    assert text.count(SCOPE) == 1
    assert text.count(MAY_HAVE_MORE) == (0 if count is not None else 1)


def test_no_scope_line_no_sentence_on_sessions_without_the_count(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.close()
    text = render_text(data_of(tmp_path))
    assert SCOPE not in text and "may have more" not in text


def test_a_held_call_without_a_hash_is_never_confirmed_beside_a_confirmation_outside(tmp_path):
    """No later call can be matched with a held call that has no hash, so a call confirmed on a
    line not recorded as a request cannot have settled it either."""
    path = loose(tmp_path / "index.db", [("s1", 1, 1, 0, 1)])
    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO calls (session, seq, tool, ok, is_write, guard, guard_cause, args_hash)"
        " VALUES ('s1', 1, 'delete_ticket', 0, 1, 'held', NULL, NULL)"
    )
    connection.commit()
    connection.close()
    data, skipped = of(path)
    never = data["guard"]["never_confirmed"]
    assert skipped == 0
    assert (never["never_confirmed"], never["without_hash"]) == (1, 1)
    assert "confirmation_not_known" not in never


def test_with_nothing_held_confirmed_or_refused_the_section_says_so_and_only_then(tmp_path):
    session = guarded(tmp_path / "a", 1)
    ask(session, "list_tickets", {"status": "open"})
    session.close(guard_passed_on=1)
    assert SENTENCES["guard_tools_empty"] in render_text(data_of(tmp_path / "a"))
    session = guarded(tmp_path / "b", 1)
    outside(session, "delete_ticket", DELETE, "held")
    session.close(guard_passed_on=0)
    text = render_text(data_of(tmp_path / "b"))
    assert SENTENCES["guard_tools_empty"] not in text
    assert "  Calls on lines not recorded as a request, tool not known: held 1, confirmed 0\n" in (
        text
    )


def test_refused_lines_outside_the_calls_stay_as_they_are(tmp_path):
    session = guarded(tmp_path, 1)
    outside(session, "delete_ticket", DELETE, "refused")
    session.close(guard_passed_on=0)
    found = data_of(tmp_path)["guard"]
    assert found["refused"] == 0 and "outside_requests" not in found
    assert found["refused_outside_calls"] == [{"cause": "other", "count": 1}]
    text = render_text(data_of(tmp_path))
    assert "recorded as requests" not in text


# The guard's own count.


def test_the_guards_count_and_the_recording_agree_and_nothing_is_said(tmp_path):
    held_and_confirmed(tmp_path, "both", count=1)
    text = render_text(data_of(tmp_path))
    assert "guard's count" not in text


COUNT_SENTENCE = (
    "When a session recorded with the guard on ends, the proxy writes how many tool calls its "
    "guard passed on, the calls it neither held nor refused, which is what the counts above count "
    "as passed on. A call the guard passed on that the recording does not show as passed on was "
    "recorded on a line that is not a request for a tool call, was lost with no word of the "
    "guard or with a word that could not be written, or is on a line the index left out."
)
UNRECORDED_SENTENCE = (
    "Sections 2 to 7 are about the calls recorded as requests. A call passed on that is not "
    "among them, because its line was written as another kind of event, was lost with no word of "
    "the guard or with a word that could not be written, or was left out by the index, has no "
    "tool and no arguments in what the report reads, and is not counted there."
)


def test_the_count_sentence_names_a_call_lost_with_no_word_as_a_cause_of_a_difference(tmp_path):
    """A call lost with a word that was written is a row of `<lost>`, recorded as passed on: of
    the lost calls, only one lost with no word or with a word that could not be written can make
    the guard's count differ from the recording's."""
    assert SENTENCES["guard_count"] == COUNT_SENTENCE
    difference_sessions(tmp_path)
    assert COUNT_SENTENCE in flat(render_text(data_of(tmp_path)))


def test_a_call_whose_word_could_not_be_written_is_named_as_a_cause_of_a_difference(tmp_path):
    """The recorder lost a call the guard passed on and could not write its word: the session
    says that its counts are not complete, it lost nothing with no word, and the guard's count
    has the call. Both sentences that give the causes of the difference name this one."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.guard_incomplete(1)
    session.close(guard_passed_on=2)
    data = data_of(tmp_path)
    found = data["guard"]
    assert "unsaid_sessions" not in found and found["incomplete_sessions"] == 1
    assert found["guard_count"]["not_recorded"] == 1
    assert SENTENCES["outside_scope_unrecorded"] == UNRECORDED_SENTENCE
    text = render_text(data)
    totals = flat(text[: text.index("2. Tools\n")])
    assert UNRECORDED_SENTENCE in totals
    assert COUNT_SENTENCE in flat(section(text))


def test_a_difference_is_stated_with_both_counts(tmp_path):
    difference_sessions(tmp_path)
    found = data_of(tmp_path)["guard"]
    assert found["guard_count"] == {
        "sessions_with_count": 2,
        "sessions_without_count": 0,
        "passed_on_by_guard": 3,
        "passed_on_recorded": 3,
        "not_recorded": 1,
        "recorded_beyond": 1,
    }
    text = flat(render_text(data_of(tmp_path)))
    assert "Calls passed on by the guard's count, in the sessions with the count: 3" in text
    assert "Calls passed on as the recording shows them, in the sessions with the count: 3" in text
    assert "Calls passed on by the guard and not recorded as a call passed on: 1" in text
    assert "Calls recorded as passed on beyond the guard's count: 1" in text
    assert flat(SENTENCES["guard_count"]) in text
    assert flat(SENTENCES["guard_count_beyond"]) in text
    assert flat(SENTENCES["guard_lost"]) not in text  # no message was lost


def test_the_totals_of_the_count_are_of_the_sessions_with_the_count(tmp_path):
    partial_sessions(tmp_path)
    data = data_of(tmp_path)
    assert data["totals"]["tool_calls"] == 2
    assert data["guard"]["guard_count"] == {
        "sessions_with_count": 1,
        "sessions_without_count": 1,
        "passed_on_by_guard": 2,
        "passed_on_recorded": 1,
        "not_recorded": 1,
        "recorded_beyond": 0,
    }
    text = flat(render_text(data))
    assert "Sessions with the guard's count of calls passed on: 1 of 2" in text
    assert "Calls passed on by the guard's count, in the sessions with the count: 2" in text
    assert "Calls passed on as the recording shows them, in the sessions with the count: 1" in text
    assert flat(SENTENCES["guard_count_missing"]) in text
    assert flat(SENTENCES["guard_count_beyond"]) not in text


def test_only_the_sessions_in_scope_are_compared(tmp_path):
    difference_sessions(tmp_path)
    data = make_report(tmp_path, "2026-03-02").data
    assert data["guard"]["guard_count"]["not_recorded"] == 0
    assert data["guard"]["guard_count"]["recorded_beyond"] == 1


# Beside the lost messages told by their word: a confirmed one is a call passed on in the
# recording, a held or refused one is not, and a call lost with no word is not in the recording.


def lost_sessions(directory: Path) -> None:
    """Session 1: an unguarded call, a call held, its confirmation lost and told by its word, a
    call held and lost, and a refusal lost. Session 2: a call confirmed on a line not recorded as
    a request beside a lost confirmed call. Both end with the guard's count, which agrees."""
    one = guarded(directory, 1)
    ask(one, "list_tickets", {"status": "open"})
    ask(one, "delete_ticket", DELETE, "held")
    one.recorder.lost("client", guard="confirmed")
    one.recorder.lost("client", guard="held")
    one.recorder.lost("client", guard="refused", cause="used")
    one.close(guard_passed_on=2)
    two = guarded(directory, 2)
    outside(two, "delete_ticket", DELETE, "confirmed")
    two.recorder.lost("client", guard="confirmed")
    two.close(guard_passed_on=2)


def test_a_lost_confirmed_call_is_recorded_as_passed_on_and_held_or_refused_ones_are_not(
    tmp_path,
):
    lost_sessions(tmp_path)
    data = data_of(tmp_path)
    assert "guard_count" not in data["guard"]
    assert data["totals"]["tool_calls"] == 4
    text = render_text(data)
    assert "guard's count" not in text


@pytest.mark.parametrize(("count", "not_recorded", "beyond"), [(1, 0, 1), (3, 1, 0)])
def test_a_lost_confirmed_call_counts_once_in_a_difference(tmp_path, count, not_recorded, beyond):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="confirmed")
    session.close(guard_passed_on=count)
    compared = data_of(tmp_path)["guard"]["guard_count"]
    assert (compared["passed_on_by_guard"], compared["passed_on_recorded"]) == (count, 2)
    assert (compared["not_recorded"], compared["recorded_beyond"]) == (not_recorded, beyond)


def test_an_unguarded_call_lost_with_no_word_is_on_one_side_of_the_difference_alone(tmp_path):
    """The guard passed it on and counted it; the recorder lost its message and could write no
    word for it, so the recording does not show it as passed on."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client")
    session.close(guard_passed_on=2)
    found = data_of(tmp_path)
    assert found["guard"]["guard_count"] == {
        "sessions_with_count": 1,
        "sessions_without_count": 0,
        "passed_on_by_guard": 2,
        "passed_on_recorded": 1,
        "not_recorded": 1,
        "recorded_beyond": 0,
    }
    assert found["totals"]["tool_calls"] == 1
    assert found["guard"]["unsaid_sessions"] == 1
    assert "lost" not in found["guard"]


UNSAID_COUNT = (
    "A call that was lost with no word of the guard is not counted in the recording's counts, here "
    "or above, so a call that was confirmed or let through can be missing from them; the guard's "
    "own count below has it when it was a call passed on in a session with the count."
)


def test_a_call_lost_with_no_word_is_said_to_be_missing_and_the_guards_count_has_it(tmp_path):
    """The sentence that a call can be missing from the counts stands before the guard's own
    count, which has that call: the recording's counts leave it out, the guard's has it, and the
    sentence says both."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client")
    session.close(guard_passed_on=2)
    text = render_text(data_of(tmp_path))
    assert "  Tool calls passed on: 1\n" in text
    assert (
        "  Calls passed on by the guard's count and not recorded as a call passed on: 1 "
        "(section 9)\n" in text
    )
    guard = section(text)
    assert SENTENCES["guard_unsaid_count"] == UNSAID_COUNT
    assert UNSAID_COUNT in flat(guard) and flat(SENTENCES["guard_unsaid"]) not in flat(guard)
    unsaid = guard.index(" ".join(UNSAID_COUNT.split()[:6]))
    count = guard.index("  Calls passed on by the guard and not recorded as a call passed on: 1\n")
    assert unsaid < count
    assert flat(SENTENCES["guard_count"]) in flat(guard)


def test_the_count_is_promised_only_by_a_session_that_lost_a_message_and_has_the_count(tmp_path):
    """Session 1 lost a message with no word and has no count; session 2 has the count and a
    difference, from an unguarded call written as an `other` event. The count below does not
    cover the session that lost the message, so the sentence does not promise it."""
    one = guarded(tmp_path, 1)
    ask(one, "list_tickets", {"status": "open"})
    one.recorder.lost("client")
    one.close()
    two = guarded(tmp_path, 2)
    ask(two, "list_tickets", {"status": "closed"})
    outside(two, "list_tickets", {"status": "open"})
    two.close(guard_passed_on=2)
    found = data_of(tmp_path)["guard"]
    compared = found["guard_count"]
    assert (compared["sessions_with_count"], compared["sessions_without_count"]) == (1, 1)
    assert compared["not_recorded"] == 1
    guard = flat(section(render_text(data_of(tmp_path))))
    assert flat(SENTENCES["guard_unsaid"]) in guard and UNSAID_COUNT not in guard
    assert "Sessions with the guard's count of calls passed on: 1 of 2" in guard


def test_the_count_is_promised_only_for_the_sessions_that_have_it(tmp_path):
    """Session 1 lost a message with no word and has no count; session 2 lost one too, has the
    count and a difference. The sentence promises the guard's count for a call of a session with
    the count, which is true of session 2's call and promises nothing for session 1's."""
    one = guarded(tmp_path, 1)
    ask(one, "list_tickets", {"status": "open"})
    one.recorder.lost("client")
    one.close()
    two = guarded(tmp_path, 2)
    ask(two, "list_tickets", {"status": "closed"})
    two.recorder.lost("client")
    outside(two, "list_tickets", {"status": "open"})
    two.close(guard_passed_on=2)
    found = data_of(tmp_path)["guard"]
    assert (found["unsaid_sessions"], found["unsaid_sessions_with_count"]) == (2, 1)
    assert found["guard_count"]["not_recorded"] == 1
    guard = flat(section(render_text(data_of(tmp_path))))
    assert UNSAID_COUNT in guard and flat(SENTENCES["guard_unsaid"]) not in guard
    assert guard.index(UNSAID_COUNT) < guard.index(
        "Sessions with the guard's count of calls passed on: 1 of 2"
    )


@pytest.mark.parametrize("count", [1, None])
def test_without_a_difference_stated_a_call_lost_with_no_word_is_said_not_to_be_counted(
    tmp_path, count
):
    """The lost message was no call the guard passed on (the count agrees), or the session has
    no count: no difference is stated, and the sentence says flat that such a call is not
    counted."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client")
    session.close(**({} if count is None else {"guard_passed_on": count}))
    found = data_of(tmp_path)["guard"]
    assert not found.get("guard_count", {}).get("not_recorded")
    guard = flat(section(render_text(data_of(tmp_path))))
    assert flat(SENTENCES["guard_unsaid"]) in guard and UNSAID_COUNT not in guard


LOST_SECTION_2 = (
    "This section counts the calls recorded as requests and, as <lost>, the confirmed calls told "
    "by their word alone."
)
LOST_SECTION_1 = (
    "A confirmed call told by the guard's word alone, whose message was lost, has no tool and no "
    "arguments in the recording. Sections 2 and 4 count such calls, section 2 as <lost>, which is "
    "no tool; sections 3, 5, 6 and 7 do not."
)


@pytest.mark.parametrize("unrecorded", [False, True])
def test_with_lost_confirmed_calls_the_scope_lines_say_which_sections_count_them(
    tmp_path, unrecorded
):
    session = guarded(tmp_path, 1)
    outside(session, "delete_ticket", DELETE, "held")
    outside(session, "delete_ticket", DELETE, "confirmed")
    session.recorder.lost("client", guard="confirmed")
    if unrecorded:
        session.recorder.lost("client")
    session.close(guard_passed_on=2 + unrecorded)
    text = flat(render_text(data_of(tmp_path)))
    assert flat(LOST_SECTION_1) in text
    among = "2 calls passed on (section 1) are" if unrecorded else "1 call passed on (section 1) is"
    assert f"{LOST_SECTION_2} {among} not among them." in text
    four = "This section counts the calls recorded as requests and the confirmed calls told by"
    assert f"{four} their word alone. {among} not among them." in text
    more = (
        "3 calls passed on (section 1) are" if unrecorded else "2 calls passed on (section 1) are"
    )
    assert text.count(f"This section counts the calls recorded as requests. {more} not among") == 3
    assert text.count(LOST_SECTION_2) == 1


def test_lost_held_calls_alone_change_no_scope_line_but_that_of_section_6(tmp_path):
    """A held call was not passed on: sections 2 to 5 and 7 do not count it. Section 6 counts
    held and refused calls, and a lost one has no tool on record, so its line names them."""
    session = guarded(tmp_path, 1)
    outside(session, "delete_ticket", DELETE, "confirmed")
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client", guard="refused", cause="used")
    session.close(guard_passed_on=1)
    text = flat(render_text(data_of(tmp_path)))
    assert flat(LOST_SECTION_1) not in text and LOST_SECTION_2 not in text
    assert text.count("This section counts the calls recorded as requests. 1 call passed on") == 5
    assert (
        f"{LINES} 1 line of a confirmed call. Nor are 2 calls told by the guard's word alone: "
        "their tools are not on record, so a tool listed here may have been called." in text
    )


def test_lost_confirmed_calls_without_calls_outside_the_rows_are_named_where_left_out(tmp_path):
    """Sections 2 and 4 count the lost confirmed call and have no scope line; sections 3, 5 and
    7 leave it out and say so, and section 1 says which do which (the cases are in
    `test_report_guard_lost_scope`)."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="confirmed")
    session.close(guard_passed_on=2)
    text = flat(render_text(data_of(tmp_path)))
    assert "Sections 2 to 7" not in text and LOST_SECTION_2 not in text
    assert flat(LOST_SECTION_1) in text
    assert text.count(f"{SCOPE} 1 call passed on (section 1) is not among them.") == 3


# The text as a whole, and the JSON.


def test_the_report_of_both_kinds_of_events_that_are_no_request_is_the_expected_text(tmp_path):
    mixed_sessions(tmp_path)
    assert render_text(data_of(tmp_path)) == (FIXTURES / MIXED).read_text()


@pytest.mark.parametrize("name", SECTIONS)
def test_the_section_is_the_expected_text(tmp_path, name):
    assert section_of(SECTIONS[name], tmp_path) == (FIXTURES / name).read_text()


def test_the_json_keys_of_the_part_outside_the_calls_are_there_only_when_needed(tmp_path):
    outside_section_sessions(tmp_path / "a")
    keys = list(data_of(tmp_path / "a")["guard"])
    assert keys[-2:] == ["guarded_not_listed", "outside_requests"]
    missing_sessions(tmp_path / "b")
    assert list(data_of(tmp_path / "b")["guard"])[-1] == "guard_count"
    session = guarded(tmp_path / "c", 1)
    ask(session, "list_tickets", {"status": "open"})
    session.close(guard_passed_on=1)
    data = data_of(tmp_path / "c")
    assert "outside_requests" not in data["guard"] and "guard_count" not in data["guard"]
    assert "confirmation_not_known" not in data["guard"]["never_confirmed"]
    assert "tool_calls_not_recorded_as_request" not in data["totals"]


def test_the_section_is_ascii_within_the_width(tmp_path):
    for place, make in enumerate(SECTIONS.values()):
        text = section_of(make, tmp_path / str(place))
        assert text.isascii() and all(len(line) <= 100 for line in text.splitlines())
        assert "s_0" not in text


def test_reindex_gives_the_same_report(tmp_path):
    outside_section_sessions(tmp_path)
    first = render_text(data_of(tmp_path))
    reindex(tmp_path)
    assert render_text(data_of(tmp_path)) == first


if __name__ == "__main__":
    import tempfile

    for name, make in SECTIONS.items():
        with tempfile.TemporaryDirectory() as folder:
            saved = recording.START
            (FIXTURES / name).write_text(section_of(make, Path(folder)), encoding="utf-8")
            assert recording.START == saved
        print(f"wrote {FIXTURES / name}")
    with tempfile.TemporaryDirectory() as folder:
        mixed_sessions(Path(folder))
        (FIXTURES / MIXED).write_text(render_text(data_of(Path(folder))), encoding="utf-8")
    print(f"wrote {FIXTURES / MIXED}")
