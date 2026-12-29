"""A request of the client that the guard decided about, and that the trail could not record, is
told as lost with the guard's word and nothing of the request, in the recording it belongs to.
Every way to lose one is here: the queue, a message over the limit, a call kept for the server
that does not fit, a file that is full, a recorder that cannot write, and no place for a recording.
The words wait in a room of their own that has a fixed number, and past it the recording is told
that its counts are not complete. The trail alone, with its worker done in the calling thread."""

import json

import pytest
from http_trail_support import Sync, answer, message

from vetlayer.proxy.http_trail import TrailLimits
from vetlayer.record import GUARD_WORDS, LOST_WORD_ROOM

HELD = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": []}}).encode()
OPEN = {"session": "s-1", "caller": "a"}
CANARY = "zq-canary"


def call(number: int = 1, **arguments) -> bytes:
    arguments = {"ticket_id": 7, "note": CANARY, **arguments}
    return message(number, "tools/call", name="delete_ticket", arguments=arguments)


@pytest.fixture
def sync(tmp_path, monkeypatch):
    def make(**limits) -> Sync:
        at = Sync(tmp_path, monkeypatch, guard=True, **limits)
        return at

    return make


def opened(at) -> None:
    """A recording of session s-1 that has the caller a."""
    at.ask(message(100), answer(100), gives="s-1", caller="a")


def lost(files: list[list[dict]]) -> list[tuple]:
    return [
        (e.get("guard"), e.get("cause"))
        for events in files
        for e in events
        if e["kind"] == "other" and e.get("reason") == "lost" and e.get("from") == "client"
    ]


def ends(files: list[list[dict]]) -> list[dict]:
    return [events[-1] for events in files if events[-1]["kind"] == "session_end"]


# Refusals first: whose words are told


def test_a_caller_nobody_accepted_has_no_recording_for_its_lost_words(sync):
    at = sync()
    at.trail.submit = lambda job, always: False
    for number in range(20):
        at.decide(call(number), "confirmed", answer=HELD, session="s-9", caller="x")
    assert at.close() == []


def test_a_request_without_a_word_is_lost_as_before(sync):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    at.ask(message(5), answer(5), **OPEN)
    files = at.close()
    assert lost(files) == [(None, None)]


def test_nothing_of_the_request_is_in_the_file(sync):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    at.decide(call(7), "confirmed", **OPEN)
    files = at.close()
    assert lost(files) == [("confirmed", None)]
    assert CANARY not in json.dumps(files)
    found = [e for e in files[0] if e.get("reason") == "lost"][0]
    assert sorted(found) == ["from", "guard", "kind", "reason", "seq", "session", "t"]


def test_a_stop_counts_the_request_as_missed_and_the_next_recording_tells_its_word(sync):
    at = sync()
    opened(at)
    at.trail._stop_recording("budget_spent")
    at.refuse = {"request"}
    at.decide(call(7), "confirmed", accepted=True, **OPEN)
    at.refuse = set()
    at.trail._stop.retry = 0.0
    at.ask(message(8), answer(8), **OPEN)
    files = at.close()
    # Its word is kept, and told by the recording that starts again; nothing is marked.
    assert lost(files) == [("confirmed", None)]
    assert [end.get("guard_unwritten") for end in ends(files)] == [None, None]
    assert [e["missed"] for e in files[1] if e.get("what") == "recording_started_again"] == [1]


# Every way to lose one: the queue


@pytest.mark.parametrize("word", GUARD_WORDS)
def test_the_queue_that_is_full_loses_the_message_and_not_the_word(sync, word):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    cause = "used" if word == "refused" else None
    for number in range(4):
        at.decide(call(number), word, cause, **OPEN)
    assert lost(at.close()) == [(word, cause)] * 4


def test_with_the_waiting_limit_full_n_confirmed_calls_have_n_words(sync):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    for number in range(9):
        at.decide(call(number), "confirmed", answer=HELD, **OPEN)
    files = at.close()
    assert lost(files) == [("confirmed", None)] * 9
    assert ends(files)[0].get("guard_unwritten") is None


def test_a_recording_that_is_not_open_yet_gets_the_words_when_it_opens(sync):
    at = sync()
    at.refuse = {"request"}
    for number in range(3):
        at.decide(call(number), "held", accepted=True, session="s-2", caller="b")
    at.refuse = set()
    at.ask(message(100), answer(100), gives="s-2", caller="b")
    files = at.close()
    assert lost(files) == [("held", None)] * 3


# Every way to lose one: the message is over the limit or does not fit the room for kept calls


def test_a_message_over_the_limit_is_told_with_its_word(sync):
    at = sync(message=100)
    opened(at)
    at.decide(call(3, note="x" * 400), "confirmed", **OPEN)
    assert lost(at.close()) == [("confirmed", None)]


def test_a_kept_call_that_does_not_fit_is_told_with_its_word_when_the_server_accepts_it(sync):
    at = sync(held=100)
    exchange = at.begin(call(2, note="x" * 400), withheld=True, session="s-1", caller="b")
    exchange.decided("confirmed", accepted=False)
    exchange.answered(200, "json", session=at.key("session", "s-1"))
    exchange.ended(whole=True)
    assert lost(at.close()) == [("confirmed", None)]


# Every way to lose one: the file


def fill(at) -> None:
    for number in range(2000):
        at.decide(call(number), "held", accepted=True, answer=HELD, **OPEN)
        if len(at.made) > 1:
            return
    raise AssertionError("the file did not fill")


def test_a_call_that_fills_the_file_is_told_again_in_the_next_and_has_one_word(sync):
    at = sync(options={"max_file_bytes": 4000})
    opened(at)
    fill(at)
    files = at.close()
    assert lost(files) == []
    ids = [e["id"] for events in files for e in events if e["kind"] == "request" and "guard" in e]
    assert len(ids) == len(set(ids))  # nothing twice, nothing missing


@pytest.mark.parametrize("cap", [1100, 1300])
def test_a_call_that_does_not_fit_an_empty_file_either_is_told_with_its_word(sync, cap):
    at = sync(options={"max_file_bytes": cap})
    for number in range(6):
        at.decide(call(number), "confirmed", accepted=True, answer=HELD, **OPEN)
    files = at.close()
    words = [e["id"] for events in files for e in events if e["kind"] == "request"]
    assert len(lost(files)) + len(words) == 6  # each is there once, as a call or as a word
    assert lost(files) and set(lost(files)) == {("confirmed", None)}
    assert CANARY not in json.dumps(files)


def test_a_recorder_that_cannot_write_says_that_its_counts_are_not_complete(sync):
    at = sync()
    opened(at)
    group = next(iter(at.trail._groups.values()))
    group.recorder._failed = True
    at.decide(call(3), "confirmed", answer=HELD, **OPEN)
    at.trail._groups.clear()
    assert group.recorder.guard_unwritten == 1


# Every way to lose one: no place for a recording


def test_no_place_for_a_recording_is_told_by_the_next_one_of_its_key(sync, monkeypatch):
    at = sync(recordings=1)
    opened(at)
    # The only place is taken by a session that is not idle long enough to give it up.
    at.decide(call(3), "confirmed", accepted=True, session="s-2", caller="b")
    at.trail._groups.pop(at.key("session", "s-1")).recorder.close()
    at.ask(message(100), answer(100), gives="s-2", caller="b")
    files = at.close()
    assert any(end.get("guard_unwritten") for end in ends(files)) or lost(files)


# A flood


def test_a_flood_of_lost_calls_uses_a_fixed_room_and_the_recording_says_it_is_not_complete(sync):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    count = LOST_WORD_ROOM + 300
    for number in range(count):
        at.decide(call(number), "confirmed", accepted=True, **OPEN)
        assert len(at.trail._words) <= LOST_WORD_ROOM
    files = at.close()
    assert len(lost(files)) == LOST_WORD_ROOM
    assert ends(files)[0]["guard_unwritten"] == 300


# No guard


def test_without_a_guard_a_lost_request_is_as_before(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, guard=False)
    at.ask(message(100), answer(100), gives="s-1", caller="a")
    at.refuse = {"request"}
    at.ask(message(5), answer(5), **OPEN)
    files = at.close()
    assert lost(files) == [(None, None)]
    assert all("guard_unwritten" not in end for end in ends(files))


def test_the_limits_have_no_new_field():
    assert "words" not in TrailLimits.__dataclass_fields__


def test_the_memory_of_a_flood_does_not_grow_with_its_size(sync):
    import tracemalloc

    at = sync()
    opened(at)
    at.refuse = {"request"}
    body = call(1)

    def flood(count: int) -> None:
        for _ in range(count):
            at.decide(body, "confirmed", **OPEN)

    flood(LOST_WORD_ROOM * 3)
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        flood(LOST_WORD_ROOM * 20)
        grown = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert grown < 256 * 1024
    assert len(at.trail._words) <= LOST_WORD_ROOM and len(at.trail._overflow) <= 1
