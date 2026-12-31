"""The section "The guard" speaks of lost calls only when a session in scope gives a reason to,
whatever the transport of the session. There are four reasons, each with its own sentence: a call
lost and told by its word; a call lost with no word of the guard (a loss that `session_end`
counts and no event tells, or requests that an HTTP recording says it missed); a recording that
says its counts are not complete; a guarded session that has no closing line. A guarded report
that gives none of them has no word of any of it."""

import json
from datetime import UTC, datetime

import pytest
from recording import Session
from report_sessions import day
from test_index_guard import rewritten
from test_report_guard import ask, data_of, guarded

from vetlayer.index import SCHEMA_VERSION
from vetlayer.report import SENTENCES, render_text

KEYS = ("guard_lost", "guard_unsaid", "guard_incomplete", "guard_open")
LABELS = {
    "guard_lost": "Calls whose message was lost, told by their word",
    "guard_incomplete": "Sessions whose counts of guarded calls are not complete",
}


def said(directory) -> dict[str, bool]:
    text = " ".join(render_text(data_of(directory)).split())
    out = {key: " ".join(SENTENCES[key].split()) in text for key in KEYS}
    for key, label in LABELS.items():
        assert (label in text) == out[key], key
    return out


def told(session):
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.recorder.lost("client", guard="confirmed")


def unsaid(session):
    session.recorder.lost("client")


def missed(session):
    stopped = datetime(2026, 3, 1, 9, 31, tzinfo=UTC)
    session.recorder.note("recording_stopped")
    session.recorder.note("recording_started_again", stopped=stopped, missed=3)


def incomplete(session):
    session.recorder.guard_incomplete(2)


REASONS = {"told": told, "unsaid": unsaid, "missed": missed, "incomplete": incomplete}
# What a reason brings, and, for the first, when the session is left open
SAYS = {
    "told": {"guard_lost"},
    "unsaid": {"guard_unsaid"},
    "missed": {"guard_unsaid"},
    "incomplete": {"guard_incomplete"},
}


def make(directory, reasons=(), close=True, number=1):
    session = guarded(directory, number)
    ask(session, "delete_ticket", {"ticket_id": 9}, "held")
    for name in reasons:
        REASONS[name](session)
    if close:
        session.close()
    return session


def test_the_schema_is_eight():
    assert SCHEMA_VERSION == 8


def test_a_clean_guarded_report_has_no_word_of_lost_calls(tmp_path):
    make(tmp_path)
    assert said(tmp_path) == dict.fromkeys(KEYS, False)
    assert "<lost>" not in render_text(data_of(tmp_path))


@pytest.mark.parametrize("reason", list(REASONS))
def test_each_reason_says_its_own_sentence_alone(tmp_path, reason):
    make(tmp_path, [reason])
    assert said(tmp_path) == {key: key in SAYS[reason] for key in KEYS}


def test_a_session_without_a_closing_line_says_so_alone(tmp_path):
    make(tmp_path, close=False)
    assert said(tmp_path) == {**dict.fromkeys(KEYS, False), "guard_open": True}


@pytest.mark.parametrize("answered", [True, False])
def test_a_confirmed_call_without_a_response_may_not_have_been_sent(tmp_path, answered):
    session = make(tmp_path, close=False)
    ask(session, "delete_ticket", {"ticket_id": 9}, "confirmed")
    if not answered:
        params = {"name": "delete_ticket", "arguments": {"ticket_id": 9}}
        message = {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": params}
        session.recorder.message("client", message, guard="confirmed")
    session.close()
    data = data_of(tmp_path)
    assert data["guard"].get("confirmed_no_response") == (None if answered else 1)
    text = " ".join(render_text(data).split())
    assert (SENTENCES["guard_no_response"] in text) == (not answered)
    assert said(tmp_path) == dict.fromkeys(KEYS, False)


def test_the_sentence_is_true_of_a_response_that_cannot_be_matched(tmp_path):
    """The server answered the call, and the recording does not know which request that was for."""
    session = make(tmp_path, ["unsaid"], close=False)
    ask(session, "delete_ticket", {"ticket_id": 9}, "confirmed")
    session.close()
    last = session.events()[-2]
    assert (last["kind"], last["from"], last["unpaired"]) == ("response", "server", "gap")
    data = data_of(tmp_path)
    assert data["guard"]["confirmed_no_response"] == 1
    assert (
        "A confirmed call may not have been sent when the recording has no response that can be "
        "matched to it: the recording cannot tell."
    ) in " ".join(render_text(data).split())


def test_a_call_without_a_word_and_without_a_response_brings_no_sentence(tmp_path):
    session = make(tmp_path, close=False)
    params = {"name": "list_tickets", "arguments": {}}
    message = {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": params}
    session.recorder.message("client", message)
    session.close()
    data = data_of(tmp_path)
    assert data["totals"]["no_response"] == 1
    assert "confirmed_no_response" not in data["guard"]


def test_all_four_together(tmp_path):
    make(tmp_path, list(REASONS), number=1)
    make(tmp_path, [], close=False, number=2)
    assert said(tmp_path) == dict.fromkeys(KEYS, True)


def test_the_reasons_may_come_from_different_sessions(tmp_path):
    make(tmp_path, ["told"], number=1)
    make(tmp_path, ["unsaid"], number=2)
    make(tmp_path, [], close=False, number=3)
    assert said(tmp_path) == {
        "guard_lost": True,
        "guard_unsaid": True,
        "guard_incomplete": False,
        "guard_open": True,
    }


def test_a_reason_outside_the_window_is_no_reason(tmp_path):
    make(tmp_path, ["unsaid", "incomplete"], number=1)
    make(tmp_path, [], number=20)
    found = data_of(tmp_path, since="2026-03-10")["guard"]
    assert "lost" not in found and "incomplete_sessions" not in found
    assert "unsaid_sessions" not in found and "open_sessions" not in found


def test_a_session_without_the_guard_gives_no_reason(tmp_path):
    from report_sessions import started

    session = started(tmp_path, day(1))
    session.recorder.lost("client")
    session.recorder.lost("client")
    guarded_one = make(tmp_path, [], number=2)
    assert guarded_one is not None
    found = data_of(tmp_path)["guard"]
    assert "unsaid_sessions" not in found and "open_sessions" not in found


# The numbers in the data


def test_the_data_counts_the_sessions_of_each_reason(tmp_path):
    make(tmp_path, ["unsaid"], number=1)
    make(tmp_path, ["missed"], number=2)
    make(tmp_path, [], close=False, number=3)
    make(tmp_path, [], number=4)
    found = data_of(tmp_path)["guard"]
    assert found["unsaid_sessions"] == 2 and found["open_sessions"] == 1


def test_a_loss_that_events_tell_by_their_word_is_not_unsaid(tmp_path):
    session = guarded(tmp_path, 1)
    for word in ("held", "confirmed", "refused"):
        session.recorder.lost("client", guard=word, cause="used" if word == "refused" else None)
    session.close()
    found = data_of(tmp_path)["guard"]
    assert "unsaid_sessions" not in found and found["lost"]["confirmed"] == 1


def test_one_loss_without_a_word_beside_words_is_unsaid(tmp_path):
    session = guarded(tmp_path, 1)
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client")
    session.close()
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1


def test_a_loss_of_the_server_is_no_reason(tmp_path):
    session = guarded(tmp_path, 1)
    session.recorder.lost("server")
    session.close()
    assert "unsaid_sessions" not in data_of(tmp_path)["guard"]


def test_a_started_again_note_with_no_requests_missed_is_no_reason(tmp_path):
    session = guarded(tmp_path, 1)
    session.recorder.note("recording_started_again", stopped=day(1), missed=0)
    session.close()
    assert "unsaid_sessions" not in data_of(tmp_path)["guard"]


# A value that cannot be read is a reason to say it


def _end(value, name="guard_unsaid"):
    def edit(events):
        for event in events:
            if event.get("kind") == "session_end":
                if value is ABSENT:
                    event.pop(name, None)
                else:
                    event[name] = value

    return edit


ABSENT = object()


@pytest.mark.parametrize(
    "value",
    ["2", -1, True, 1.5, 10**30, None, [1, 2], {"a": 1}],
    ids=["text", "negative", "true", "float", "huge", "null", "list", "object"],
)
def test_an_unreadable_number_in_session_end_is_said(tmp_path, value):
    make(tmp_path)
    rewritten(tmp_path, _end(value))
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1
    assert said(tmp_path)["guard_unsaid"] is True


def test_a_number_above_zero_is_said_and_zero_is_not(tmp_path):
    make(tmp_path, number=1)
    rewritten(tmp_path, _end(0))
    assert "unsaid_sessions" not in data_of(tmp_path)["guard"]
    rewritten(tmp_path, _end(4))
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1


@pytest.mark.parametrize(
    "lost",
    [ABSENT, {}, {"server": 4}, {"client": 0, "server": 0}],
    ids=["absent", "empty", "server only", "zero"],
)
def test_a_recording_of_before_that_tells_no_loss_of_the_client_is_no_reason(tmp_path, lost):
    make(tmp_path)
    rewritten(tmp_path, _end(ABSENT))
    rewritten(tmp_path, _end(lost, "lost"))
    assert "unsaid_sessions" not in data_of(tmp_path)["guard"]


@pytest.mark.parametrize(
    "lost",
    [{"client": 2}, {"client": "2"}, [1], "lost", 7, None],
    ids=["two", "text", "list", "word", "seven", "null"],
)
def test_a_recording_of_before_with_a_loss_of_the_client_is_a_reason(tmp_path, lost):
    make(tmp_path)
    rewritten(tmp_path, _end(ABSENT))
    rewritten(tmp_path, _end(lost, "lost"))
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1


@pytest.mark.parametrize("missed_value", ["3", -1, None, True, 2.5, 10**12, [3]])
def test_an_unreadable_missed_count_is_said(tmp_path, missed_value):
    make(tmp_path, ["missed"])

    def edit(events):
        for event in events:
            if event.get("what") == "recording_started_again":
                event["missed"] = missed_value

    rewritten(tmp_path, edit)
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1


def test_a_started_again_note_without_a_missed_count_is_said(tmp_path):
    make(tmp_path, ["missed"])

    def edit(events):
        for event in events:
            if event.get("what") == "recording_started_again":
                event.pop("missed")

    rewritten(tmp_path, edit)
    assert data_of(tmp_path)["guard"]["unsaid_sessions"] == 1


# An old recording, written before words of lost calls were told


def test_an_old_recording_with_a_loss_in_its_session_end_says_it(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.recorder.lost("client", guard="confirmed")  # a word, then taken away
    session.recorder.lost("client")
    session.close()

    def edit(events):
        events[:] = [e for e in events if not (e.get("reason") == "lost" and "guard" in e)]
        for event in events:
            if event.get("kind") == "session_end":
                event.pop("guard_unwritten", None)

    rewritten(tmp_path, edit)
    found = data_of(tmp_path)["guard"]
    assert found["unsaid_sessions"] == 1 and "lost" not in found
    assert said(tmp_path) == {**dict.fromkeys(KEYS, False), "guard_unsaid": True}


def test_json_of_the_report_keeps_the_numbers(tmp_path):
    make(tmp_path, ["unsaid"], number=1)
    make(tmp_path, [], close=False, number=2)
    found = json.loads(json.dumps(data_of(tmp_path)["guard"]))
    assert found["unsaid_sessions"] == 1 and found["open_sessions"] == 1


# A message that the recorder could not write is told by its word, and counted as lost


def _message_without_room(directory, plain: int):
    """A recording whose budget gives room for its first events only (its start and its guard
    event), so the next message cannot be written."""
    asked = []

    def room(size: int) -> bool:
        asked.append(size)
        return len(asked) <= 2

    recording = Session(
        directory, token_param="confirm_token", guarded_tools=["delete_ticket"], room=room
    )
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "delete_ticket"}}
    recording.recorder.message("client", call, guard="confirmed")
    assert recording.recorder.no_room
    for _ in range(plain):
        recording.recorder.lost("client")
    recording.close()


def test_a_message_told_by_its_word_alone_is_no_loss_without_a_word(tmp_path):
    _message_without_room(tmp_path, 0)
    found = data_of(tmp_path)["guard"]
    assert found["lost"]["confirmed"] == 1 and "unsaid_sessions" not in found


def test_a_loss_without_a_word_beside_a_message_told_by_its_word_is_said(tmp_path):
    _message_without_room(tmp_path, 1)
    found = data_of(tmp_path)["guard"]
    assert found["lost"]["confirmed"] == 1 and found["unsaid_sessions"] == 1


# What the report reads in the index


def _stored(tmp_path, value):
    """The sessions of an index in which the `guard_unsaid` of a guarded session is `value`."""
    import sqlite3

    from test_report_guard import loose

    path = loose(tmp_path / "index.db", sessions=[("s_1", 1)])
    connection = sqlite3.connect(path)
    connection.execute("UPDATE sessions SET guard_unsaid = ?, ended = ?", (value, "2026-03-01"))
    connection.commit()
    connection.close()
    from test_report_guard import of

    return of(path)[0]["guard"]


@pytest.mark.parametrize(
    "value", ["x", 2.5, None, 3, b"1"], ids=["text", "float", "null", "3", "blob"]
)
def test_a_stored_number_that_is_not_an_integer_or_is_above_zero_is_a_reason(tmp_path, value):
    assert _stored(tmp_path, value)["unsaid_sessions"] == 1


def test_a_stored_zero_is_no_reason(tmp_path):
    assert "unsaid_sessions" not in _stored(tmp_path, 0)


def test_a_session_whose_closing_line_has_no_readable_reason_is_still_closed(tmp_path):
    make(tmp_path)
    rewritten(tmp_path, _end("zq-not-a-reason", "reason"))
    assert "open_sessions" not in data_of(tmp_path)["guard"]
