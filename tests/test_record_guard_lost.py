"""A message of the client that the guard decided about and that could not be recorded is told as
lost with the guard's word, and with nothing of the message. The words have room of their own, in
the file and in the order, so the loss that took the message cannot take them. A word that still
cannot be written is counted in `session_end`, which says that the counts are not complete."""

import json

import pytest
from recording import Session

from vetlayer import record
from vetlayer.record import GUARD_CAUSES, GUARD_WORDS

CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7, "note": "zq-canary"}},
}


def guarded(directory, **options) -> Session:
    return Session(
        directory, token_param="confirm_token", guarded_tools=["delete_ticket"], **options
    )


def lost_events(session: Session) -> list[dict]:
    return [e for e in session.events() if e["kind"] == "other" and e.get("reason") == "lost"]


def shown(event: dict) -> tuple:
    return tuple(event.get(key) for key in ("from", "reason", "guard", "cause"))


# Refusals first: what is not a word, and what is written of the message


@pytest.mark.parametrize(
    "word", ["Held", "forward", "", "<redacted:4>", True, 1, b"held", ["held"]]
)
def test_a_word_outside_the_set_is_a_lost_message_without_a_word(tmp_path, word):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard=word)
    session.recorder.lost("client", guard=word)
    (event,) = lost_events(session)  # one for the side, then a count
    assert shown(event) == ("client", "lost", None, None)
    assert session.last()["kind"] == "other"


def test_a_recorder_without_a_token_parameter_writes_no_word(tmp_path):
    session = Session(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    (event,) = lost_events(session)
    assert "guard" not in event


@pytest.mark.parametrize("side", ["server", "proxy", "other", None])
def test_only_the_client_has_a_word(tmp_path, side):
    session = guarded(tmp_path)
    session.recorder.lost(side, guard="confirmed")  # type: ignore[arg-type]
    assert not [e for e in lost_events(session) if "guard" in e]


@pytest.mark.parametrize("cause", ["Used", "", "zq-cause", True, 0, b"used", ["used"]])
def test_a_cause_outside_the_set_is_not_written(tmp_path, cause):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="refused", cause=cause)
    (event,) = lost_events(session)
    assert event["guard"] == "refused" and "cause" not in event


@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_a_cause_beside_another_word_than_refused_is_not_written(tmp_path, word):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard=word, cause="used")
    (event,) = lost_events(session)
    assert "cause" not in event


def test_nothing_of_the_message_is_written_with_the_word(tmp_path):
    session = guarded(tmp_path)
    session.recorder.message("client", CALL, guard="confirmed", lose_word=False)
    session.recorder.lost("client", guard="confirmed", exchange=3)
    event = lost_events(session)[0]
    assert sorted(event) == ["from", "guard", "kind", "reason", "seq", "session", "t"]
    assert b"zq-canary" not in session.raw()


# The word


@pytest.mark.parametrize("word", GUARD_WORDS)
def test_each_word_is_written_for_each_lost_message(tmp_path, word):
    session = guarded(tmp_path)
    for _ in range(3):
        session.recorder.lost("client", guard=word)
    assert [shown(e) for e in lost_events(session)] == [("client", "lost", word, None)] * 3


@pytest.mark.parametrize("cause", GUARD_CAUSES)
def test_each_cause_of_a_refusal_is_written(tmp_path, cause):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="refused", cause=cause)
    assert shown(lost_events(session)[0]) == ("client", "lost", "refused", cause)


def test_lost_messages_without_a_word_are_as_before(tmp_path):
    session = guarded(tmp_path)
    for _ in range(4):
        session.recorder.lost("client")
        session.recorder.lost("server")
    assert [shown(e) for e in lost_events(session)] == [
        ("client", "lost", None, None),
        ("server", "lost", None, None),
    ]
    session.close()
    assert session.last()["lost"] == {"client": 4, "server": 4}
    assert "guard_unwritten" not in session.last()


def test_the_counts_of_session_end_count_each_report_whatever_it_says(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client")
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client", guard="refused", cause="used")
    session.close()
    assert session.last()["lost"] == {"client": 3, "server": 0}


def test_the_word_event_stops_pairing_as_a_lost_report_does(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "lost"


# Room of its own


def fill(session: Session) -> int:
    """Record calls until the file is full; the number that were written."""
    written = 0
    while not session.recorder.full:
        session.call("delete_ticket", {"ticket_id": written, "note": "x" * 50})
        written += 1
    return written


def test_the_word_is_written_into_a_file_that_is_full(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    assert session.recorder.full
    session.recorder.lost("client", guard="confirmed")
    assert [shown(e) for e in lost_events(session)] == [("client", "lost", "confirmed", None)]
    session.close()
    assert session.last()["kind"] == "session_end"
    assert len(session.raw()) <= 6000


def test_the_word_is_written_when_the_budget_says_there_is_no_room(tmp_path):
    session = guarded(tmp_path, room=lambda size: False)
    session.recorder.lost("client", guard="held")
    assert session.recorder.no_room
    session.recorder.lost("client", guard="confirmed")
    assert [e["guard"] for e in lost_events(session)] == ["held", "confirmed"]


def test_the_reserve_holds_a_fixed_number_and_the_rest_is_counted_not_written(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    for _ in range(500):
        session.recorder.lost("client", guard="confirmed")
    session.close()
    written = len(lost_events(session))
    end = session.last()
    assert 0 < written < 500
    assert end["guard_unwritten"] == 500 - written
    assert len(session.raw()) <= 6000
    assert end["lost"]["client"] == 500


def test_a_word_that_cannot_be_written_in_a_file_that_failed_is_counted(tmp_path):
    session = guarded(tmp_path)
    session.recorder._failed = True
    session.recorder.lost("client", guard="confirmed")
    assert session.recorder.guard_unwritten == 1


def test_a_recorder_can_be_told_that_its_counts_are_not_complete(tmp_path):
    session = guarded(tmp_path)
    session.recorder.guard_incomplete(3)
    session.recorder.guard_incomplete()
    session.close()
    assert session.last()["guard_unwritten"] == 4


@pytest.mark.parametrize("count", [0, -1, True, 1.5, "1", None])
def test_a_count_that_is_not_a_positive_number_is_not_taken(tmp_path, count):
    session = guarded(tmp_path)
    session.recorder.guard_incomplete(count)  # type: ignore[arg-type]
    session.close()
    assert "guard_unwritten" not in session.last()


def test_a_recorder_without_a_token_parameter_does_not_say_it(tmp_path):
    session = Session(tmp_path)
    session.recorder.guard_incomplete(2)
    session.close()
    assert "guard_unwritten" not in session.last()


# A message with a word that the recorder cannot write


def test_a_called_message_that_does_not_fit_is_told_as_lost_with_its_word(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    session.recorder.message("client", CALL, guard="confirmed")
    assert shown(lost_events(session)[-1]) == ("client", "lost", "confirmed", None)
    assert b"zq-canary" not in session.raw()


def test_the_caller_can_say_that_it_will_tell_the_message_again(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    session.recorder.message("client", CALL, guard="confirmed", lose_word=False)
    assert lost_events(session) == []


def test_a_refused_message_that_does_not_fit_keeps_its_cause(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    session.recorder.message("client", CALL, guard="refused", cause="expired")
    assert shown(lost_events(session)[-1]) == ("client", "lost", "refused", "expired")


def test_a_message_without_a_word_that_does_not_fit_is_dropped_as_before(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    before = session.recorder.dropped
    session.recorder.message("client", CALL)
    assert session.recorder.dropped == before + 1 and lost_events(session) == []


def test_each_call_of_a_batch_that_does_not_fit_has_its_word(tmp_path):
    session = guarded(tmp_path, max_file_bytes=6000)
    fill(session)
    batch = [CALL | {"id": 11}, CALL | {"id": 12}]
    session.recorder.message("client", batch, guard="refused", cause="unsafe_key")
    assert [shown(e) for e in lost_events(session)] == [
        ("client", "lost", "refused", "unsafe_key")
    ] * 2


def test_a_message_that_is_written_has_no_lost_event(tmp_path):
    session = guarded(tmp_path)
    session.recorder.message("client", CALL, guard="held")
    assert lost_events(session) == []
    assert session.of_kind("request")[0]["guard"] == "held"


# No guard: the files are as before


def test_a_file_without_a_guard_is_as_before(tmp_path):
    one, two = (
        Session(tmp_path / "a", max_file_bytes=3000),
        Session(tmp_path / "b", max_file_bytes=3000),
    )
    for session in (one, two):
        session.recorder.lost("client")
        session.recorder.lost("client", guard="confirmed")
        session.call("get_bike", {"bike_id": 1})
        session.close()
    first = [{k: v for k, v in e.items() if k not in ("t", "session")} for e in one.events()]
    second = [{k: v for k, v in e.items() if k not in ("t", "session")} for e in two.events()]
    assert first == second
    assert all("guard" not in e for e in first)
    assert json.dumps(first[-1], sort_keys=True).count("guard_unwritten") == 0


def test_the_reserve_is_a_constant_of_the_module():
    assert record.LOST_RESERVE > 0 and record.LOST_WORD_ROOM > 0
