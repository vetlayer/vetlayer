"""The guard's own count of calls passed on, written in the closing `session_end` event.

A proxy with the guard on gives `Recorder.close` the number of `tools/call` lines its guard passed
on (`guard_passed_on`). The recorder writes it last in `session_end`, only when the session was
recorded with the guard on and the value is exactly an int from 0 to MAX_GUARD_PASSED_ON; any
other value is not written and is counted once in `dropped`. Nothing else of a session changes.
"""

import json

import pytest
from recording import Session

from vetlayer.record import MAX_GUARD_PASSED_ON


class IntSub(int):
    pass


def closing(session: Session) -> dict:
    (event,) = session.of_kind("session_end")
    return event


def guarded(tmp_path) -> Session:
    return Session(tmp_path, token_param="confirm_token", guarded_tools=["delete_ticket"])


# Refusals first


@pytest.mark.parametrize(
    "value",
    [-1, True, False, 1.0, 2.5, "3", [3], {"n": 3}, IntSub(3), MAX_GUARD_PASSED_ON + 1, 2**64],
)
def test_a_count_that_is_not_an_int_in_range_is_not_written_and_is_counted_dropped(tmp_path, value):
    session = guarded(tmp_path)
    session.recorder.close("close", guard_passed_on=value)
    event = closing(session)
    assert "guard_passed_on" not in event
    assert event["dropped"] == 1


def test_a_session_without_the_guard_writes_no_count(tmp_path):
    session = Session(tmp_path)
    session.recorder.close("close", guard_passed_on=3)
    event = closing(session)
    assert "guard_passed_on" not in event
    assert event["dropped"] == 1


def test_without_a_count_the_closing_event_is_as_it_was(tmp_path):
    """None is no count: the event has the fields it had before the count existed."""
    with_none = guarded(tmp_path / "a")
    with_none.recorder.close("close", guard_passed_on=None)
    plain = guarded(tmp_path / "b")
    plain.close()
    fields = ["t", "session", "seq", "kind", "reason", "requests", "responses", "dropped"]
    fields += ["pairing_stopped", "lost", "guard_unsaid"]
    for session in (with_none, plain):
        assert list(closing(session)) == fields
        assert closing(session)["dropped"] == 0


def test_the_count_ends_the_closing_event_after_the_fields_of_lost_words(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client")
    session.recorder.guard_incomplete(2)
    session.recorder.close("close", guard_passed_on=3)
    event = closing(session)
    assert list(event)[-4:] == ["lost", "guard_unsaid", "guard_unwritten", "guard_passed_on"]
    assert (event["guard_unsaid"], event["guard_unwritten"], event["guard_passed_on"]) == (1, 2, 3)


@pytest.mark.parametrize("value", [-1, True, 1.5, "3", 2**53])
def test_a_count_that_is_not_a_count_beside_the_fields_of_lost_words_adds_to_dropped(
    tmp_path, value
):
    session = guarded(tmp_path)
    session.recorder.guard_incomplete(2)
    session.recorder.close("close", guard_passed_on=value)
    event = closing(session)
    assert list(event)[-3:] == ["lost", "guard_unsaid", "guard_unwritten"]
    assert (event["dropped"], event["guard_unwritten"]) == (1, 2)


def test_a_later_close_writes_nothing(tmp_path):
    session = guarded(tmp_path)
    session.recorder.close("close", guard_passed_on=2)
    session.recorder.close("close", guard_passed_on=5)
    assert closing(session)["guard_passed_on"] == 2


# The count


@pytest.mark.parametrize("value", [0, 1, 7, MAX_GUARD_PASSED_ON])
def test_the_count_stands_last_in_the_closing_event(tmp_path, value):
    session = guarded(tmp_path)
    session.recorder.close("timeout", guard_passed_on=value)
    event = closing(session)
    assert list(event)[-1] == "guard_passed_on"
    assert type(event["guard_passed_on"]) is int and event["guard_passed_on"] == value
    assert event["reason"] == "timeout"
    assert event["dropped"] == 0
    line = session.raw().splitlines()[-1]
    assert line.endswith(b',"guard_passed_on":' + json.dumps(value).encode() + b"}")


def test_the_largest_count_is_one_json_numbers_say_exactly():
    assert MAX_GUARD_PASSED_ON == 2**53 - 1
