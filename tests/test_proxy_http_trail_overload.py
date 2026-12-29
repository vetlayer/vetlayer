"""No call that the guard decided about is lost in silence when the trail is overloaded: for each
of the three words, a caller known to its recording or new to it, a request the server accepted
or not, room for a word free or full, and the queue free or full, the call is in a file, or its
word is, or a recording says its counts are not complete. The one exception is a held or refused
call of a caller with no place in any recording: it is in no file when its message is not lost
either."""

import itertools

import pytest
from http_trail_support import Sync, answer, message

from vetlayer.proxy import http_trail

OPEN = {"session": "s-1", "caller": "a"}


def tcall(number: int):
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def seen(files) -> int:
    """How many calls the files stand for: a call, a word, a mark, a count of the unsaid."""
    total = 0
    for events in files:
        for e in events:
            if e["kind"] == "request" and e.get("method") == "tools/call":
                total += 1
            elif e["kind"] == "other" and e.get("reason") == "lost" and e.get("guard"):
                total += 1
            elif e["kind"] == "session_end":
                total += e.get("guard_unwritten", 0) + e.get("guard_unsaid", 0)
    return total


CASES = list(
    itertools.product(
        ("held", "refused", "confirmed"),
        ("known", "new"),
        (False, True),
        ("free", "full"),
        ("free", "full"),
    )
)


@pytest.mark.parametrize(
    "word, caller, accepted, room, queue",
    CASES,
    ids=["-".join(str(part) for part in case) for case in CASES],
)
def test_no_call_is_lost_in_silence_whatever_the_overload(
    tmp_path, monkeypatch, word, caller, accepted, room, queue
):
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 1)
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(100), answer(100), gives="s-1", caller="a")
    before = 0
    if queue == "full":
        at.refuse = {"request"}
    if room == "full":
        # A call of the known caller that takes the one place for a word.
        filler = at.begin(tcall(1), withheld=True, **OPEN)
        filler.decided("confirmed", accepted=True)
        filler.ended(whole=True)
        before = 1
    who = {"session": "s-1", "caller": "a" if caller == "known" else "b"}
    exchange = at.begin(tcall(2), withheld=True, **who)
    exchange.decided(word, accepted=accepted)
    if word == "confirmed":
        exchange.answered(200, "json", session=at.key("session", "s-1"))
        exchange.part(answer(2))
    exchange.ended(whole=True)
    at.refuse = set()
    files = at.close()
    # Held and refused calls of a new caller are in no recording: they are not told when the
    # queue takes them, and nothing is owed when it does not.
    nothing = word != "confirmed" and caller == "new"
    # What the files stand for, but for the call told in the file by the recording itself.
    wanted = before + (0 if nothing else 1)
    assert seen(files) >= wanted, (word, files)


def test_a_confirmed_call_that_got_no_answer_is_counted_when_the_room_for_words_is_full(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 1)
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(100), answer(100), gives="s-1", caller="a")
    at.refuse = {"request"}
    for number in (1, 2, 3):
        exchange = at.begin(tcall(number), withheld=True, **OPEN)
        exchange.decided("confirmed", accepted=False)
        exchange.answered(502, "json")
        exchange.ended(whole=True)
    at.refuse = set()
    assert seen(at.close()) >= 3


@pytest.mark.parametrize("word", ["held", "refused"])
@pytest.mark.parametrize("queue", ["free", "full"])
def test_a_call_that_began_before_its_session_ended_keeps_its_word(
    tmp_path, monkeypatch, word, queue
):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(100), answer(100), gives="s-1", caller="a")
    exchange = at.begin(tcall(1), withheld=True, **OPEN)
    ending = at.begin(b"", method="DELETE", **OPEN)
    if queue == "full":
        at.refuse = {"request"}
    at.paused = True  # the worker does the request after the end of the session
    exchange.decided(word, accepted=True)
    exchange.ended(whole=True)
    ending.answered(200, "json")
    ending.ended(whole=True)
    # The loop hands jobs over in the order of its steps, which threads can disturb: the end
    # of the session is done first, though the request began before it.
    at.queue.sort(key=lambda job: job[0] == "request")
    at.paused = False
    at.refuse = set()
    files = at.close()
    told = [
        e
        for events in files
        for e in events
        if e["kind"] == "other" and e.get("reason") == "lost" and e.get("guard") == word
    ]
    assert len(told) == 1, files


# A stop while no recording is open


def stopped_notes(files) -> int:
    return sum(
        e.get("what") == "recording_stopped" for events in files for e in events if "what" in e
    )


@pytest.mark.parametrize("cause", ["disk_low", "budget_spent", "write_failed"])
def test_a_stop_with_no_recording_open_is_said_in_a_short_one_of_its_own(
    tmp_path, monkeypatch, cause
):
    at = Sync(tmp_path, monkeypatch)
    at.trail._stop_recording(cause)
    files = at.close()
    assert len(files) == 1 and stopped_notes(files) == 1
    assert files[0][-1]["kind"] == "session_end"  # and it is closed


@pytest.mark.parametrize("cause", ["disk_low", "budget_spent"])
def test_a_stop_is_said_once_not_at_each_try(tmp_path, monkeypatch, cause):
    at = Sync(tmp_path, monkeypatch)
    at.trail._stop_recording(cause)
    at.trail._stop_recording(cause)
    at.trail._stop_recording("budget_spent" if cause == "disk_low" else "disk_low")
    assert stopped_notes(at.close()) == 1


class Refusing:
    """A file that refuses every write while `refuses` says so."""

    def __init__(self, refuses):
        self.refuses, self.parts = refuses, []

    def write(self, data):
        if self.refuses():
            raise OSError(28, "No space left on device")
        self.parts.append(bytes(data))
        return len(data)

    def close(self):
        pass


def test_a_first_write_that_fails_after_clean_recordings_is_said_in_a_short_file(
    tmp_path, monkeypatch
):
    """The recordings of before are closed and say nothing, and the one that opens has no first
    line: without the short file the report would read as if all were counted."""
    at, bad = Sync(tmp_path, monkeypatch), [False]
    fails = [1]  # how many files refuse all that is written to them

    def open_in_memory(recorder, folder):
        refuses = bad[0] and fails[0] > 0
        fails[0] -= refuses
        recorder._file = Refusing(lambda: refuses)
        at.made.append(recorder)

    monkeypatch.setattr(http_trail.Recorder, "_open", open_in_memory)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.ask(method="DELETE", **OPEN)
    bad[0] = True
    at.decide(tcall(2), "confirmed", accepted=True, session="s-2", caller="b")
    files = at.close()
    assert [bool(events) for events in files] == [True, False, True]
    assert stopped_notes(files) == 1


@pytest.mark.parametrize("cause", ["disk_low", "budget_spent", "write_failed"])
def test_a_stop_that_could_not_be_said_is_tried_again_once_at_the_end(tmp_path, monkeypatch, cause):
    at, bad = Sync(tmp_path, monkeypatch), [True]

    def open_in_memory(recorder, folder):
        recorder._file = Refusing(lambda: bad[0])
        at.made.append(recorder)

    monkeypatch.setattr(http_trail.Recorder, "_open", open_in_memory)
    at.trail._stop_recording(cause)
    at.trail._stop_recording(cause)
    assert len(at.made) == 1  # a try that fails again is no new stop
    bad[0] = False
    files = at.close()
    assert len(files) == 2 and stopped_notes(files) == 1


def test_a_stop_without_a_guard_opens_no_file(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, guard=False)
    at.trail._stop_recording("disk_low")
    assert not at.close()


def test_a_stop_with_a_recording_open_opens_no_other_file(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.trail._stop_recording("disk_low")
    assert len(at.close()) == 1


def test_the_short_file_of_a_stop_does_not_ask_the_budget_for_room(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.trail._budget = 0
    at.trail._stop_recording("budget_spent")
    assert stopped_notes(at.close()) == 1
