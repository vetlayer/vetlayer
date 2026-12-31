"""`sessions.guard_whole`: whether every call the guard held or confirmed in a session is on its
record, so that the confirmed calls can be subtracted from the held ones.

A session recorded over stdio with the guard on, closed, with nothing lost without a word, is
whole. Each other test takes such a session and changes one thing. The sessions are made by the
real recorder, told what a guard decided; the hostile ones are those files with one thing changed.
"""

import json
import sqlite3
from pathlib import Path

import pytest
from index_sessions import table
from recording import START, Session
from test_index_guard_count import ARGS, call, guarded, outside

from vetlayer import index
from vetlayer.index import reindex

HELD = {"isError": True, "content": [{"type": "text", "text": "held"}]}


def whole(directory: Path) -> int:
    reindex(directory)
    (row,) = table(directory / "index.db", "sessions")
    assert type(row["guard_whole"]) is int
    return row["guard_whole"]


def calls(session: Session) -> Session:
    """A call held and confirmed as requests, one held and confirmed on lines not recorded as a
    request, and one held and confirmed in lost messages."""
    recorder = session.recorder
    recorder.message("client", call(1, "delete_ticket", ARGS), guard="held")
    recorder.message("proxy", {"jsonrpc": "2.0", "id": 1, "result": HELD})
    recorder.message("client", call(2, "delete_ticket", ARGS), guard="confirmed")
    recorder.message("server", {"jsonrpc": "2.0", "id": 2, "result": {}})
    for word in ("held", "confirmed"):
        outside(session, 5, word)
        recorder.lost("client", guard=word)
    return session


def edited(directory: Path, edit) -> None:
    """The file of the one session with `edit` applied to the list of its events."""
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines()]
    edit(events)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def place(events: list[dict], kind: str, word: str | None = None) -> int:
    return next(
        n for n, e in enumerate(events) if e["kind"] == kind and word in (None, e.get("guard"))
    )


def numbered(events: list[dict]) -> None:
    for number, event in enumerate(events):
        event["seq"] = number


# Not whole


def test_a_session_without_the_guard_is_not_whole(tmp_path):
    session = Session(tmp_path)
    session.recorder.message("client", call(1, "delete_ticket", ARGS))
    session.close()
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("value", [None, False, 1, "true"])
def test_a_session_that_does_not_say_plainly_that_the_guard_was_on_is_not_whole(tmp_path, value):
    session = guarded(tmp_path)
    for number, word in enumerate(("held", "confirmed")):
        session.recorder.message("client", call(number, "delete_ticket", ARGS), guard=word)
    session.close(guard_passed_on=1)
    assert whole(tmp_path) == 1
    edited(tmp_path, lambda events: events[0].update(guard=value))
    assert whole(tmp_path) == 0


def test_a_session_over_http_is_not_whole(tmp_path):
    calls(guarded(tmp_path, transport="http")).close(guard_passed_on=3)
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("transport", [None, "", "STDIO", "stdio ", "http", 1, True, ["stdio"]])
def test_a_transport_that_is_not_exactly_stdio_is_not_whole(tmp_path, transport):
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[0].update(transport=transport))
    assert whole(tmp_path) == 0


def test_a_session_that_names_no_transport_is_not_whole(tmp_path):
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[0].pop("transport"))
    assert whole(tmp_path) == 0


def test_a_session_with_no_closing_line_is_not_whole(tmp_path):
    calls(guarded(tmp_path))
    assert whole(tmp_path) == 0


def test_a_closing_line_whose_time_cannot_be_read_is_not_whole(tmp_path):
    """The report takes such a session for one with no closing line."""
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[-1].update(t="later"))
    assert whole(tmp_path) == 0


def test_a_session_that_lost_a_message_of_the_client_with_no_word_is_not_whole(tmp_path):
    session = calls(guarded(tmp_path))
    session.recorder.lost("client")
    session.close(guard_passed_on=3)
    assert whole(tmp_path) == 0


def test_a_session_that_could_not_write_a_word_is_not_whole(tmp_path):
    session = calls(guarded(tmp_path))
    session.recorder.guard_incomplete(1)
    session.close(guard_passed_on=3)
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("name", ["guard_unsaid", "guard_unwritten"])
@pytest.mark.parametrize("value", ["0", None, -1, False, 0.0, [0]])
def test_a_count_of_the_closing_line_that_cannot_be_read_is_not_whole(tmp_path, name, value):
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[-1].update({name: value}))
    assert whole(tmp_path) == 0


def test_a_closing_line_that_does_not_say_what_was_lost_with_no_word_is_not_whole(tmp_path):
    """A recording of before has no `guard_unsaid`, and says only in numbers what it lost: here,
    nothing."""
    session = guarded(tmp_path)
    for word in ("held", "confirmed"):
        outside(session, 5, word)
    session.close(guard_passed_on=1)
    assert whole(tmp_path) == 1
    edited(tmp_path, lambda events: events[-1].pop("guard_unsaid"))
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("line", ["{", "7", '{"kind": "new"}', "\x00", "x" * 1_100_000])
def test_a_session_with_a_line_the_index_left_out_is_not_whole(tmp_path, line):
    session = calls(guarded(tmp_path))
    session.close(guard_passed_on=3)
    lines = session.raw().decode().splitlines()
    lines.insert(4, line)
    session.recorder.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("last", ["request", "lost"])
def test_a_session_with_a_call_after_its_bound_of_calls_is_not_whole(tmp_path, monkeypatch, last):
    session = calls(guarded(tmp_path))
    monkeypatch.setattr(index, "MAX_CALLS_PER_SESSION", 4)
    if last == "request":
        session.recorder.message("client", call(7, "delete_ticket", ARGS), guard="held")
    else:
        session.recorder.lost("client", guard="held")
    session.close(guard_passed_on=3)
    assert whole(tmp_path) == 0
    monkeypatch.setattr(index, "MAX_CALLS_PER_SESSION", 5)
    assert whole(tmp_path) == 1


@pytest.mark.parametrize("kind", ["request", "other", "response", "guard", "session_start"])
def test_a_session_with_a_line_missing_is_not_whole(tmp_path, kind):
    """The recorder numbers its events without a gap, so a missing line shows. Without its first
    line a file is no session at all, so there the first number is changed."""
    calls(guarded(tmp_path)).close(guard_passed_on=3)

    def edit(events):
        if kind == "session_start":
            events[0]["seq"] = 1
        else:
            del events[place(events, kind)]

    edited(tmp_path, edit)
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_a_session_with_a_line_twice_is_not_whole(tmp_path, word):
    """A copied `other` event is counted outside the rows once more."""
    calls(guarded(tmp_path)).close(guard_passed_on=3)

    def edit(events):
        at = place(events, "other", word)
        events.insert(at, dict(events[at]))

    edited(tmp_path, edit)
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("seq", [None, "4", True, 4.0, -1])
def test_a_line_whose_number_cannot_be_read_is_not_whole(tmp_path, seq):
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[place(events, "other")].update(seq=seq))
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("what", ["recording_stopped", "recording_started_again"])
def test_a_session_that_is_a_part_of_a_recording_is_not_whole(tmp_path, what):
    """Also when no request was missed meanwhile: what came before is in another file."""
    session = guarded(tmp_path)
    more = {"stopped": START, "missed": 0} if what == "recording_started_again" else {}
    session.recorder.note(what, **more)
    calls(session).close(guard_passed_on=3)
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("word", ["held", "confirmed"])
@pytest.mark.parametrize(
    "change", [{"method": "tools/list"}, {"kind": "notification"}, {"from": "server"}]
)
def test_a_word_that_the_index_counts_nowhere_is_not_whole(tmp_path, word, change):
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[place(events, "request", word)].update(change))
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("form", ["request", "other"])
@pytest.mark.parametrize("word", ["Held", "paused", "", 1, True, ["held"]])
@pytest.mark.parametrize("count", [{}, {"guard_passed_on": 9}])
def test_a_word_of_the_guard_that_is_not_known_is_not_whole(tmp_path, form, word, count):
    """A request with such a word is a row the guard decided nothing about, one more call passed
    on; the count of the guard is absent or high enough to leave that no matter."""
    calls(guarded(tmp_path)).close(**count)
    assert whole(tmp_path) == 1
    edited(tmp_path, lambda events: events[place(events, form, "held")].update(guard=word))
    assert whole(tmp_path) == 0


@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_a_held_or_confirmed_row_without_a_hash_is_not_whole(tmp_path, word):
    """The recorder writes a hash on every call the guard holds or confirms."""
    calls(guarded(tmp_path)).close(guard_passed_on=3)
    edited(tmp_path, lambda events: events[place(events, "request", word)].pop("args_hash"))
    assert whole(tmp_path) == 0


@pytest.mark.parametrize(
    ("form", "word"), [("request", "confirmed"), ("request", None), ("other", "confirmed")]
)
def test_a_session_that_shows_more_calls_passed_on_than_the_guard_counted_is_not_whole(
    tmp_path, form, word
):
    """Every call passed on counts, one the guard decided nothing about too: here there is one
    beside the three confirmed calls, and the guard counted the four."""
    session = guarded(tmp_path)
    session.recorder.message("client", call(8, "list_tickets", {}))
    calls(session).close(guard_passed_on=4)
    assert whole(tmp_path) == 1

    def edit(events):
        at = next(n for n, e in enumerate(events) if e["kind"] == form and e.get("guard") == word)
        events.insert(at + 1, {**events[at], "id": 99})
        numbered(events)

    edited(tmp_path, edit)
    assert whole(tmp_path) == 0


# Whole


@pytest.mark.parametrize("count", [{}, {"guard_passed_on": 3}, {"guard_passed_on": 4}])
def test_a_closed_session_over_stdio_with_nothing_missing_is_whole(tmp_path, count):
    """Also when the guard passed on more than is recorded: a confirmed call that is missing
    makes the difference larger, never too small."""
    calls(guarded(tmp_path)).close(**count)
    assert whole(tmp_path) == 1


def test_a_lost_message_of_the_server_does_not_make_a_session_less_whole(tmp_path):
    session = calls(guarded(tmp_path))
    session.recorder.lost("server")
    session.close(guard_passed_on=3)
    assert whole(tmp_path) == 1


def test_a_full_file_is_whole_while_each_word_of_the_guard_fits_its_reserve(tmp_path):
    """After the `truncated` event a call that the guard held is told by its word."""
    session = guarded(tmp_path, max_file_bytes=8000)
    number = 0
    while not session.recorder.full:
        number += 1
        session.recorder.message("client", call(number, "delete_ticket", ARGS), guard="held")
    session.close(guard_passed_on=0)
    kinds = [event["kind"] for event in session.events()]
    assert "truncated" in kinds and kinds[-2] == "other"
    assert session.last()["dropped"] > 0
    assert whole(tmp_path) == 1


def test_a_full_file_is_not_whole_once_a_word_does_not_fit(tmp_path):
    session = guarded(tmp_path, max_file_bytes=8000)
    for number in range(1, 80):
        session.recorder.message("client", call(number, "delete_ticket", ARGS), guard="held")
    session.close(guard_passed_on=0)
    assert session.last()["guard_unwritten"] > 0
    assert whole(tmp_path) == 0


def test_the_column_stands_last_and_takes_no_null(tmp_path):
    reindex(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    try:
        *_, last = connection.execute("PRAGMA table_info(sessions)")
    finally:
        connection.close()
    assert (last[1], last[2], last[3]) == ("guard_whole", "INTEGER", 1)
