"""The upper end of the range of held calls never confirmed: in a session that is whole
(`sessions.guard_whole`) it is at most the held calls less the confirmed ones, for the guard
confirms a call by using up one call it held. In any other session a held call can be missing from
the record, and the difference would then be too small, so it is not used.

The first tests take one history: a call is held and later confirmed, on a line not recorded as a
request, and another call is held and never confirmed. One of two held calls was never confirmed.
In each of them the first held call is off the record for a reason of its own, so the record has
one held call and one confirmed call, and the difference, 0, would say that no held call is without
a confirmation. The sessions are made by the real recorder, told what a guard decided.
"""

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from index_sessions import table
from report_sessions import day
from test_index_guard_whole import edited, place
from test_report_guard import ask, guarded
from test_report_guard_count import flat, loose, of, outside
from test_report_never_confirmed_bound import (
    Made,
    never_confirmed,
    over_http,
    stated,
    without_the_difference,
)

from vetlayer import index
from vetlayer.index import open_index
from vetlayer.report import SENTENCES, Source, guard, make_report, render_text

ONE, TWO = {"ticket_id": 1}, {"ticket_id": 2}
LIMITED = "at_most_held_minus_confirmed"


def never_of(directory: Path, since: str | None = None) -> dict:
    return make_report(directory, since).data["guard"]["never_confirmed"]


def text_of(directory: Path) -> str:
    return flat(render_text(make_report(directory).data))


def is_whole(directory: Path) -> list[int]:
    make_report(directory)
    return [row["guard_whole"] for row in table(directory / "index.db", "sessions")]


def rest(session) -> None:
    """What follows the first held call: its confirmation, and the other held call."""
    outside(session, "delete_ticket", ONE, "confirmed")
    ask(session, "delete_ticket", TWO, "held")


# A held call that is off the record, a way for each condition


def http(directory, monkeypatch):
    """Over HTTP the call was held in another recording, which is not in this folder."""
    session = over_http(directory, 1)
    rest(session)
    session.close()


def no_end(directory, monkeypatch):
    """The word of the held call could not be written, and with no closing line nothing says so."""
    session = guarded(directory, 1)
    session.recorder.guard_incomplete(1)
    rest(session)


def unsaid(directory, monkeypatch):
    session = guarded(directory, 1)
    session.recorder.lost("client")
    rest(session)
    session.close()


def unwritten(directory, monkeypatch):
    session = guarded(directory, 1)
    session.recorder.guard_incomplete(1)
    rest(session)
    session.close()


def skipped_line(directory, monkeypatch):
    session = guarded(directory, 1)
    ask(session, "delete_ticket", ONE, "held")
    rest(session)
    session.close()
    path = session.recorder.path
    lines = path.read_text().splitlines()
    at = place([json.loads(text) for text in lines], "request", "held")
    lines[at] = lines[at][:-20]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def missing_line(directory, monkeypatch):
    session = guarded(directory, 1)
    ask(session, "delete_ticket", ONE, "held")
    rest(session)
    session.close()
    edited(directory, lambda events: events.pop(place(events, "request", "held")))


def past_the_bound(directory, monkeypatch):
    """The held call that is on record comes first, and the index takes one call of a session."""
    monkeypatch.setattr(index, "MAX_CALLS_PER_SESSION", 1)
    session = guarded(directory, 1)
    ask(session, "delete_ticket", TWO, "held")
    ask(session, "delete_ticket", ONE, "held")
    outside(session, "delete_ticket", ONE, "confirmed")
    session.close()


def started_again(directory, monkeypatch):
    """The call was held before the recording started again, and no request was missed."""
    session = guarded(directory, 1)
    session.recorder.note("recording_started_again", stopped=day(1), missed=0)
    rest(session)
    session.close()


def stopped(directory, monkeypatch):
    session = guarded(directory, 1)
    rest(session)
    session.recorder.note("recording_stopped")
    session.close()


def counted_nowhere(directory, monkeypatch):
    """The word stands on a request of another method."""
    session = guarded(directory, 1)
    ask(session, "delete_ticket", ONE, "held")
    rest(session)
    session.close()
    edited(
        directory,
        lambda events: events[place(events, "request", "held")].update(method="tools/list"),
    )


def unknown_word(directory, monkeypatch):
    session = guarded(directory, 1)
    outside(session, "delete_ticket", ONE, "held")
    rest(session)
    session.close()
    edited(directory, lambda events: events[place(events, "other", "held")].update(guard="Held"))


def more_than_the_guard_counted(directory, monkeypatch):
    """Both held calls are on record, and so is the confirmation, a second time."""
    session = guarded(directory, 1)
    ask(session, "delete_ticket", ONE, "held")
    rest(session)
    outside(session, "delete_ticket", ONE, "confirmed")
    session.close(guard_passed_on=1)


WAYS = [
    http,
    no_end,
    unsaid,
    unwritten,
    skipped_line,
    missing_line,
    past_the_bound,
    started_again,
    stopped,
    counted_nowhere,
    unknown_word,
    more_than_the_guard_counted,
]


@pytest.mark.parametrize("way", WAYS, ids=lambda way: way.__name__)
def test_the_difference_is_not_used_when_a_held_call_may_be_off_the_record(
    tmp_path, monkeypatch, way
):
    way(tmp_path, monkeypatch)
    held, never, not_known = stated(tmp_path)
    assert make_report(tmp_path).data["guard"]["confirmed"] >= held  # the difference says 0
    assert never <= 1 <= never + not_known  # in truth one held call was never confirmed
    assert (never, not_known) == (0, held)
    assert LIMITED not in never_of(tmp_path)
    for key in ("guard_never_at_most", "guard_never_exact"):
        assert flat(SENTENCES[key]) not in text_of(tmp_path)
    assert is_whole(tmp_path) == [0]


def test_a_call_held_in_one_recording_over_http_and_confirmed_in_another(tmp_path):
    """The second recording has one held and one confirmed call, of two calls."""
    one, two = over_http(tmp_path, 1), over_http(tmp_path, 2)
    ask(one, "delete_ticket", ONE, "held")
    rest(two)
    one.close()
    two.close()
    assert stated(tmp_path) == (2, 1, 1)
    assert LIMITED not in never_of(tmp_path)


def test_a_session_whole_and_one_not_do_not_share_their_calls(tmp_path):
    """Three held and none confirmed in one session, and one held and one confirmed in the other
    with a held call off its record: over both the difference would be 3 of 4, and in truth all
    four on record were never confirmed."""
    one = guarded(tmp_path, 1)
    for number in (1, 2, 3):
        ask(one, "delete_ticket", {"ticket_id": number}, "held")
    one.close()
    two = guarded(tmp_path, 2)
    two.recorder.lost("client")
    rest(two)
    two.close()
    assert sorted(is_whole(tmp_path)) == [0, 1]
    assert stated(tmp_path) == (4, 3, 1)


# A file that was changed by hand: a difference that cannot be is not used


def test_a_difference_below_the_lower_end_is_not_used(tmp_path):
    """A confirmed row that no call was held for: two held, two confirmed, and one held call that
    no confirmation on record can have settled."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", ONE, "held")
    ask(session, "delete_ticket", TWO, "held")
    ask(session, "delete_ticket", {"ticket_id": 9}, "confirmed")
    outside(session, "delete_ticket", ONE, "confirmed")
    session.close()
    assert is_whole(tmp_path) == [1]
    assert stated(tmp_path) == (2, 1, 1)
    assert LIMITED not in never_of(tmp_path)


def test_a_negative_difference_is_not_used(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", ONE, "held")
    for _ in range(3):
        outside(session, "delete_ticket", ONE, "confirmed")
    session.close()
    assert is_whole(tmp_path) == [1]
    assert stated(tmp_path) == (1, 0, 1)


def test_a_negative_difference_of_one_session_takes_nothing_from_another(tmp_path):
    one = guarded(tmp_path, 1)
    for _ in range(3):
        outside(one, "delete_ticket", ONE, "confirmed")
    one.close()
    two = guarded(tmp_path, 2)
    outside(two, "delete_ticket", ONE, "held")
    outside(two, "delete_ticket", TWO, "held")
    outside(two, "delete_ticket", ONE, "confirmed")
    two.close()
    assert stated(tmp_path) == (2, 0, 1)


@pytest.mark.parametrize(
    ("value", "not_known"),
    [(None, 1), (0, 1), (2, 1), (-1, 1), ("1", 1), (1.0, 1), (b"1", 1), (1, 0)],
)
def test_only_an_integer_1_in_the_index_says_that_a_session_is_whole(tmp_path, value, not_known):
    """The index can be changed by hand. A value it cannot hold leaves the row in use."""
    path = loose(tmp_path / "index.db", [("s1", 1, 1, 1, 1)])
    connection = sqlite3.connect(path)
    connection.execute("UPDATE sessions SET guard_whole = ?", (value,))
    connection.commit()
    connection.close()
    data, skipped = of(path)
    never = data["guard"]["never_confirmed"]
    assert (never["held"], never["never_confirmed"], skipped) == (1, 0, 0)
    assert never.get("confirmation_not_known", 0) == not_known


def two_held_one_confirmed_in_a_lost_message(directory: Path) -> Path:
    """The index of a whole session: in truth one of the two held calls was never confirmed."""
    made = Made(directory, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.hold("delete_ticket", TWO, "plain")
    made.confirm(0, "lost")
    made.close()
    assert is_whole(directory) == [1]
    assert stated(directory) == (2, 1, 0)
    return directory / "index.db"


@pytest.mark.parametrize(
    "edit", ["ok = 5", "is_write = 'x'", "guard = 'Held'", "session = 's_gone'"]
)
def test_no_difference_is_used_when_a_row_of_a_call_is_left_out(tmp_path, edit):
    """The index was changed by hand, and the row of a held call cannot be used, or is of no
    session. The session still says that it is whole, and the difference would be 0 of 1."""
    path = two_held_one_confirmed_in_a_lost_message(tmp_path)
    connection = sqlite3.connect(path)
    first = "(SELECT MIN(seq) FROM calls WHERE guard = 'held')"
    assert connection.execute(f"UPDATE calls SET {edit} WHERE seq = {first}").rowcount == 1
    connection.commit()
    connection.close()
    data, skipped = of(path)
    never = data["guard"]["never_confirmed"]
    assert skipped == 1
    assert (never["held"], never["never_confirmed"]) == (1, 0)
    assert never["never_confirmed_at_most"] == 1 and LIMITED not in never
    assert never == without_the_difference(tmp_path)
    text = flat(render_text(data))
    assert "Held calls never confirmed: at least 0 and at most 1 of 1" in text
    for key in ("guard_never_at_most", "guard_never_exact"):
        assert flat(SENTENCES[key]) not in text


def test_a_row_of_a_call_left_out_outside_the_window_changes_nothing_in_it(tmp_path):
    path = two_held_one_confirmed_in_a_lost_message(tmp_path)
    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO sessions SELECT 'old', started, ended, client, client_version, protocol,"
        " tool_calls, errors, end_reason, '2020-01-01T00:00:00.000Z', pairing_stopped_client,"
        " pairing_stopped_server, responses, unpaired, guard, tool_lists, guard_unwritten,"
        " guard_unsaid, guard_passed_on, 0, 0, guard_whole FROM sessions"
    )
    connection.execute("INSERT INTO calls (session, seq, tool, ok) VALUES ('old', 1, 't', 5)")
    connection.commit()
    connection.close()
    connection = open_index(path)
    try:
        found = guard(Source(connection, "2021-01-01T00:00:00.000Z"))["never_confirmed"]
        assert (found["held"], found["never_confirmed"], found[LIMITED]) == (2, 1, True)
        assert LIMITED not in guard(Source(connection))["never_confirmed"]
    finally:
        connection.close()


# Whole sessions


def four_held_three_confirmed(directory: Path, number: int = 1) -> Made:
    """One call confirmed as a request, two confirmed on lines not recorded as a request, and one
    never confirmed: the three held calls beside the first can each be one of the two."""
    made = Made(directory, number)
    made.hold("delete_ticket", {"ticket_id": 1}, "plain")
    made.hold("delete_ticket", {"ticket_id": 2}, "plain")
    made.hold("delete_ticket", {"ticket_id": 3}, "plain")
    made.hold("post_tickets", {"ticket_id": 1}, "plain")
    made.confirm(0, "plain")
    made.confirm(0, "id")
    made.confirm(1, "id")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 1
    return made


def test_four_held_and_three_confirmed_is_at_most_one_and_the_report_says_why(tmp_path):
    four_held_three_confirmed(tmp_path)
    assert is_whole(tmp_path) == [1]
    never = never_of(tmp_path)
    assert never == {
        "held": 4,
        "never_confirmed": 0,
        "without_hash": 0,
        "tools": [],
        "confirmation_not_known": 1,
        "never_confirmed_at_most": 1,
        LIMITED: True,
    }
    text = text_of(tmp_path)
    assert "Held calls never confirmed: at least 0 and at most 1 of 4" in text
    unknown, limit = (flat(SENTENCES[k]) for k in ("guard_never_unknown", "guard_never_at_most"))
    assert f"{unknown} {limit}" in text
    assert flat(SENTENCES["guard_never_exact"]) not in text


def test_a_session_where_every_held_call_was_confirmed_reads_as_an_exact_count(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.hold("post_tickets", TWO, "plain")
    made.confirm(0, "id")
    made.confirm(0, "lost")
    made.close()
    assert never_of(tmp_path) == {
        "held": 2,
        "never_confirmed": 0,
        "without_hash": 0,
        "tools": [],
        LIMITED: True,
    }
    text = text_of(tmp_path)
    exact, none = (flat(SENTENCES[key]) for key in ("guard_never_exact", "guard_never_none"))
    assert f"Held calls never confirmed: 0 of 2 {exact} {none}" in text
    said = text[text.index("Held calls never confirmed") :]
    assert "at least" not in said and "at most" not in said[: said.index(none)]
    for key in ("guard_never_unknown", "guard_never_at_most"):
        assert flat(SENTENCES[key]) not in text


def test_an_exact_count_above_zero_has_its_table_without_at_least(tmp_path):
    made = Made(tmp_path, 1)
    for number in range(1, 7):
        made.hold("delete_ticket", {"ticket_id": number}, "plain")
    made.confirm(5, "id")
    made.close()
    never = never_of(tmp_path)
    assert (never["held"], never["never_confirmed"]) == (6, 5)
    assert never["tools"] == [{"tool": "delete_ticket", "held": 6, "never_confirmed": 5}]
    assert not {"confirmation_not_known", "never_confirmed_at_most"} & set(never)
    assert never[LIMITED] is True
    exact = flat(SENTENCES["guard_never_exact"])
    assert (
        f"Held calls never confirmed: 5 of 6 {exact} Tool Never confirmed Held delete_ticket 5 6"
        in text_of(tmp_path)
    )


def test_a_closed_range_says_why_when_only_the_held_call_has_no_tool_on_record(tmp_path):
    """The confirmed call is a row, so the sentence cannot say that a confirmed call has none."""
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "id")
    made.confirm(0, "plain")
    made.close()
    assert make_report(tmp_path).data["guard"]["outside_requests"] == {"held": 1, "confirmed": 0}
    assert stated(tmp_path) == (1, 0, 0)
    assert never_of(tmp_path)[LIMITED] is True
    assert flat(SENTENCES["guard_never_exact"]) in text_of(tmp_path)


def test_a_closed_session_beside_one_that_lost_messages_speaks_of_whole_sessions_alone(tmp_path):
    """The other session has a held call that a lost message may have confirmed, and the report
    says so. The sentence on the closed range says exact of the whole sessions, not of the number
    over both."""
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.confirm(0, "id")
    made.close()
    other = guarded(tmp_path, 2)
    ask(other, "delete_ticket", TWO, "held")
    other.recorder.lost("client")
    other.close()
    never = never_of(tmp_path)
    assert (never["held"], never["never_confirmed"]) == (2, 1)
    assert never[LIMITED] is True and never["unsaid_may_confirm"] is True
    exact = flat(SENTENCES["guard_never_exact"])
    assert "In a session over stdio" in exact and exact.endswith("exact there.")
    text = text_of(tmp_path)
    assert f"Held calls never confirmed: 1 of 2 {exact}" in text
    assert flat(SENTENCES["guard_maybe_unsaid"]) in text


def test_a_closed_session_beside_one_with_a_range_leaves_the_sentence_of_a_range(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.confirm(0, "id")
    made.close()
    other = over_http(tmp_path, 2)
    rest(other)
    other.close()
    assert stated(tmp_path) == (2, 0, 1)
    assert never_of(tmp_path)[LIMITED] is True
    text = text_of(tmp_path)
    assert flat(SENTENCES["guard_never_at_most"]) in text
    assert flat(SENTENCES["guard_never_exact"]) not in text


@pytest.mark.parametrize("confirmed", [True, False])
def test_a_count_that_the_rows_make_exact_has_no_word_of_the_difference(tmp_path, confirmed):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.hold("delete_ticket", TWO, "plain")
    if confirmed:
        made.confirm(0, "plain")
    made.close()
    assert is_whole(tmp_path) == [1]
    assert LIMITED not in never_of(tmp_path)
    text = text_of(tmp_path)
    for key in ("guard_never_exact", "guard_never_at_most"):
        assert flat(SENTENCES[key]) not in text


@pytest.mark.parametrize("times", [2, 5])
def test_the_difference_never_adds_a_call_to_what_the_rows_say(tmp_path, times):
    """The same call held several times and confirmed once, each as a request: the confirmed call
    settles every one of them, and the difference is above the count, which stays exact."""
    made = Made(tmp_path, 1)
    for _ in range(times):
        made.hold("delete_ticket", ONE, "plain")
    made.confirm(0, "plain")
    made.close()
    assert is_whole(tmp_path) == [1]
    assert stated(tmp_path) == (times, 0, 0)
    assert "never_confirmed_at_most" not in never_of(tmp_path)


def test_the_same_call_held_twice_and_confirmed_once_stays_a_range(tmp_path):
    """The difference is the upper end alone: here it is 1, and no held call is without a later
    confirmed call."""
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "plain")
    made.hold("delete_ticket", ONE, "plain")
    made.confirm(0, "id")
    made.close()
    assert sum(never_confirmed(made.said).values()) == 0
    assert stated(tmp_path) == (2, 0, 1)
    assert never_of(tmp_path)[LIMITED] is True


def test_a_range_that_is_narrow_enough_without_the_difference_has_no_sentence_on_it(tmp_path):
    """The same call held twice, once outside the rows, and confirmed as a request: the range is
    the call held outside, and the difference is as large."""
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "id")
    made.hold("delete_ticket", ONE, "plain")
    made.confirm(1, "plain")
    made.close()
    assert stated(tmp_path) == (2, 0, 1)
    assert LIMITED not in never_of(tmp_path)
    assert flat(SENTENCES["guard_never_at_most"]) not in text_of(tmp_path)


def test_lost_held_and_lost_confirmed_calls_are_in_the_difference(tmp_path):
    """Three held calls, two of them lost, and two confirmed, one of them lost."""
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "lost")
    made.hold("delete_ticket", TWO, "lost")
    made.hold("post_tickets", ONE, "plain")
    made.confirm(0, "plain")
    made.confirm(0, "lost")
    made.close()
    assert is_whole(tmp_path) == [1]
    assert never_confirmed(made.said) == {"delete_ticket": 0, "post_tickets": 1}
    assert stated(tmp_path) == (3, 0, 1)
    assert never_of(tmp_path)[LIMITED] is True


def test_held_and_confirmed_calls_outside_the_rows_are_in_the_difference(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "id")
    made.hold("delete_ticket", TWO, "id")
    made.hold("post_tickets", ONE, "id")
    made.confirm(0, "id")
    made.confirm(0, "id")
    made.close()
    assert stated(tmp_path) == (3, 0, 1)


def test_a_session_with_no_row_of_a_call_has_the_difference_too(tmp_path):
    made = Made(tmp_path, 1)
    made.hold("delete_ticket", ONE, "id")
    made.confirm(0, "id")
    made.close()
    assert table_of_calls(tmp_path) == []
    assert stated(tmp_path) == (1, 0, 0)


def table_of_calls(directory: Path) -> list[dict]:
    make_report(directory)
    return table(directory / "index.db", "calls")


def test_two_tools_keep_their_lower_ends(tmp_path):
    """Two groups of each tool are held and a call of one is confirmed outside the rows. One group
    of each tool stays certain, and of the two others the difference leaves one open."""
    made = Made(tmp_path, 1)
    for name in ("delete_ticket", "post_tickets"):
        for number in (1, 2):
            made.hold(name, {"ticket_id": number}, "plain")
    made.confirm(0, "id")
    made.close()
    never = never_of(tmp_path)
    assert (never["never_confirmed"], never["never_confirmed_at_most"]) == (2, 3)
    assert never["tools"] == [
        {"tool": "delete_ticket", "held": 2, "never_confirmed": 1},
        {"tool": "post_tickets", "held": 2, "never_confirmed": 1},
    ]
    assert "Tool Never confirmed, at least Held" in text_of(tmp_path)


def test_a_session_whole_and_one_not_are_summed_each_by_its_own_end(tmp_path):
    """The first session is at most 1. The second, the same calls in a recording that lost a
    message with no word, is at most 3 as it was."""
    four_held_three_confirmed(tmp_path, 1)
    made = Made(tmp_path, 2)
    for name, number in (
        ("delete_ticket", 1),
        ("delete_ticket", 2),
        ("delete_ticket", 3),
        ("post_tickets", 1),
    ):
        made.hold(name, {"ticket_id": number}, "plain")
    made.confirm(0, "plain")
    made.confirm(0, "id")
    made.confirm(1, "id")
    made.session.recorder.lost("client")
    made.close()
    assert sorted(is_whole(tmp_path)) == [0, 1]
    assert stated(tmp_path) == (8, 0, 4)
    assert never_of(tmp_path)[LIMITED] is True


def test_since_selects_whole_sessions_so_no_held_call_is_cut_from_its_confirmation(tmp_path):
    """The first call is held days before the window, in a session whose last event is in it. The
    report counts that held call, so the difference of the session is the same as without it."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", ONE, "held")
    session.clock.now += timedelta(days=5)
    rest(session)
    session.close()
    assert is_whole(tmp_path) == [1]
    window = never_of(tmp_path, day(4).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert window == never_of(tmp_path)
    assert (window["held"], window["never_confirmed"]) == (2, 1)
    assert "confirmation_not_known" not in window
