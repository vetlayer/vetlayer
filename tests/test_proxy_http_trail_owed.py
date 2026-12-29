"""What the trail owes for a call that the guard decided about and that is in no file: its word,
told once, in a recording that is still open when it is told; a mark that the counts are not
complete only when there is no room for the word; and, at the end of the run, one recording for
all that is left. Every test runs the real trail on in-memory files."""

import json
from datetime import datetime, timedelta

import pytest
from http_trail_support import Sync, answer, message

from vetlayer import record
from vetlayer.proxy import http_trail
from vetlayer.record import Recorder

OPEN = {"session": "s-1", "caller": "a"}


def tcall(number: int = 1):
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def opened(at: Sync) -> None:
    at.ask(message(100), answer(100), gives="s-1", caller="a")


def words(files, word="confirmed") -> list[dict]:
    return [
        e
        for events in files
        for e in events
        if e.get("kind") == "other" and e.get("reason") == "lost" and e.get("guard") == word
    ]


def endings(files) -> list[dict]:
    return [events[-1] for events in files if events and events[-1]["kind"] == "session_end"]


def marks(files) -> int:
    return sum(end.get("guard_unwritten", 0) for end in endings(files))


class Once:
    """A file that refuses its next write after `after` good ones, once."""

    def __init__(self, file, after=0):
        self.file, self.after, self.done = file, after, False
        self.parts = file.parts

    def write(self, data):
        if self.after == 0 and not self.done:
            self.done = True
            raise OSError(28, "No space left on device")
        self.after = max(0, self.after - 1)
        return self.file.write(data)

    def close(self):
        pass


# 1. A confirmed call of a caller new to its recording, lost to a full queue


def lost_new_caller(at: Sync, status: int, word="confirmed", number=2) -> None:
    opened(at)
    at.refuse = {"request"}
    exchange = at.begin(tcall(number), withheld=True, session="s-1", caller="b")
    exchange.decided(word, accepted=False)
    at.refuse = set()
    exchange.answered(status, "json", session=at.key("session", "s-1"))
    exchange.part(answer(number))
    exchange.ended(whole=True)


def test_a_confirmed_call_of_a_new_caller_that_the_server_accepts_is_told_once(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    lost_new_caller(at, 200)
    assert len(words(at.close())) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
def test_a_confirmed_call_of_a_new_caller_that_the_server_refuses_owes_nothing(
    tmp_path, monkeypatch, status
):
    at = Sync(tmp_path, monkeypatch)
    lost_new_caller(at, status)
    files = at.close()
    assert not words(files) and marks(files) == 0


@pytest.mark.parametrize("word", ["held", "refused"])
def test_a_held_or_refused_call_of_a_new_caller_owes_nothing_for_the_server_never_gets_it(
    tmp_path, monkeypatch, word
):
    """Only a confirmed call goes on to the server, so only its caller can become one that the
    server accepts through it."""
    at = Sync(tmp_path, monkeypatch)
    lost_new_caller(at, 200, word)
    assert not words(at.close(), word)


def test_the_word_owed_is_told_once_when_the_exchange_is_answered_twice(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.refuse = {"request"}
    exchange = at.begin(tcall(2), withheld=True, session="s-1", caller="b")
    exchange.decided("confirmed", accepted=False)
    at.refuse = set()
    exchange.answered(200, "json", session=at.key("session", "s-1"))
    exchange.answered(200, "json", session=at.key("session", "s-1"))
    exchange.ended(whole=True)
    assert len(words(at.close())) == 1


# 2. What is left when the run ends


def leftovers(at: Sync, keys=3) -> None:
    for number in range(keys):
        at.decide(tcall(number), "confirmed", accepted=True, session=f"s-{number + 2}", caller="b")


def test_words_left_at_the_end_are_told_in_one_recording_for_all_the_keys(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    opened(at)
    leftovers(at)
    assert at.trail._kept_words == 3
    files = at.close()
    assert len(words(files)) == 3
    shared = [events for events in files if words([events])]
    assert len(shared) == 1 and shared[0][0].get("shared") is True
    assert at.trail._kept_words == 0 and not at.trail._untold_words


def test_marks_left_at_the_end_are_told_in_that_recording(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    opened(at)
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 0)
    leftovers(at, 2)
    assert sum(at.trail._incomplete.values()) == 2
    files = at.close()
    assert marks(files) == 2 and not at.trail._incomplete


def test_nothing_left_opens_no_file(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    files = at.close()
    assert len(files) == 1


def test_when_recording_is_stopped_no_file_is_opened_and_the_notes_say_it(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._stop_recording("budget_spent")
    leftovers(at)
    made = len(at.made)
    files = at.close()
    assert len(files) == made  # no file for the words
    assert any(e.get("what") == "recording_stopped" for events in files for e in events)


def test_an_abandoned_trail_does_nothing_at_the_end(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    opened(at)
    leftovers(at)
    made = len(at.made)
    at.trail._abandoned = True
    at.trail._finish()
    assert len(at.made) == made


# 4. A new recording that dies while it opens


@pytest.mark.parametrize("dies_after", [1, 2, 3])
def test_a_word_is_taken_off_only_when_it_was_told_in_a_recording_that_is_still_open(
    tmp_path, monkeypatch, dies_after
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._close(at.trail._groups[at.key("session", "s-1")])
    at.refuse = {"request"}
    for number in range(3):
        at.decide(tcall(number), "confirmed", accepted=True, **OPEN)
    at.go()
    assert at.trail._kept_words == 3
    real = Recorder._open

    def dying(self, folder):
        real(self, folder)
        # its start goes in; what comes after the first `dies_after` writes does not
        self._file = Once(self._file, after=dies_after)

    monkeypatch.setattr(Recorder, "_open", dying)
    at.refuse = set()
    at.ask(message(200), answer(200), **OPEN)
    assert at.trail._kept_words == 3  # none was told in a recording that is still open
    monkeypatch.setattr(Recorder, "_open", real)
    at.trail._stop.retry = 0.0
    at.ask(message(201), answer(201), **OPEN)
    assert len(words(at.close())) >= 3
    assert at.trail._kept_words == 0


def test_a_mark_is_taken_off_only_when_it_was_told_in_a_recording_that_is_still_open(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    key = at.key("session", "s-1")
    at.trail._close(at.trail._groups[key])
    at.trail._incomplete[key] = 2
    real = Recorder._open

    def dying(self, folder):
        real(self, folder)
        self._file = Once(self._file, after=1)

    monkeypatch.setattr(Recorder, "_open", dying)
    at.ask(message(200), answer(200), **OPEN)
    assert at.trail._incomplete.get(key) == 2
    monkeypatch.setattr(Recorder, "_open", real)
    at.trail._stop.retry = 0.0
    at.ask(message(201), answer(201), **OPEN)
    assert marks(at.close()) >= 2 and key not in at.trail._incomplete


# 8. No place for a recording


def test_a_call_with_no_place_for_a_recording_is_kept_by_its_word(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    opened(at)
    for number in range(3):
        at.decide(tcall(number), "confirmed", accepted=True, session="s-2", caller="b")
    assert at.trail._kept_words == 3 and not at.trail._incomplete
    at.trail._close(at.trail._groups[at.key("session", "s-1")])
    at.ask(message(9), answer(9), session="s-2", caller="b")
    files = at.close()
    assert len(words(files)) == 3 and marks(files) == 0


def test_a_mark_only_when_there_is_no_room_for_the_word(tmp_path, monkeypatch):
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 2)
    at = Sync(tmp_path, monkeypatch, recordings=1)
    opened(at)
    for number in range(3):
        at.decide(tcall(number), "confirmed", accepted=True, session="s-2", caller="b")
    assert at.trail._kept_words == 2 and sum(at.trail._incomplete.values()) == 1


# 9. Each call is counted once, in one place


def test_a_call_that_cannot_go_in_a_next_recording_has_its_word_in_the_full_file(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    group = at.trail._groups[at.key("session", "s-1")]
    group.recorder._max_file_bytes = group.recorder.written + 4096 + 520
    at.trail._open = lambda key: None
    at.decide(tcall(1), "confirmed", accepted=True, **OPEN)
    assert at.trail._kept_words == 0 and not at.trail._incomplete
    files = at.close()
    assert len(words(files)) == 1 and not marks(files)  # in the reserve of the file that was full


def test_a_word_that_the_recorder_could_not_write_is_not_also_a_mark_of_the_trail(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    group = at.trail._groups[at.key("session", "s-1")]
    group.recorder._file = Once(group.recorder._file)
    at.decide(tcall(1), "confirmed", accepted=True, **OPEN)
    assert not at.trail._incomplete and not at.trail._kept_words
    files = at.close()
    assert endings(files)[0].get("guard_unwritten") == 1


# 14. A mark without a key


def test_a_mark_without_a_key_is_told_to_the_open_recordings_too(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._tell_incomplete(http_trail._Drop(None, "client", True), 2)
    files = at.close()
    assert marks(files) >= 2
    assert at.trail._incomplete.get(None) == 2 or not at.trail._incomplete


def test_a_word_of_a_known_caller_is_told_once_though_the_exchange_was_not_called_accepted(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.refuse = {"request"}
    exchange = at.begin(tcall(2), withheld=True, **OPEN)
    exchange.decided("confirmed", accepted=False)
    at.refuse = set()
    exchange.answered(200, "json", session=at.key("session", "s-1"))
    exchange.part(answer(2))
    exchange.ended(whole=True)
    assert len(words(at.close())) == 1


def test_a_word_during_a_stop_is_counted_as_missed_and_kept(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._stop_recording("budget_spent")
    at.refuse = {"request"}
    at.decide(tcall(3), "confirmed", accepted=True, **OPEN)
    at.go()
    assert at.trail._stop.missed == 1 and at.trail._kept_words == 1


def test_a_word_is_told_after_what_was_put_before_it(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._put = 1  # a job that the worker has not done
    at.refuse = {"request"}
    at.decide(tcall(3), "confirmed", accepted=True, **OPEN)
    at.trail._tell_drops()
    assert not words(at.files())
    at.trail._done = 1
    at.trail._tell_drops()
    assert len(words(at.files())) == 1


def test_a_second_recording_of_a_key_does_not_repeat_a_mark_that_was_told(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    key = at.key("session", "s-1")
    at.trail._close(at.trail._groups[key])
    at.trail._incomplete[key] = 2
    at.ask(message(200), answer(200), **OPEN)
    at.trail._close(at.trail._groups[key])
    at.ask(message(201), answer(201), **OPEN)
    assert marks(at.close()) == 2


def test_a_mark_without_a_key_is_kept_for_the_recording_that_opens(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.trail._tell_incomplete(http_trail._Drop(None, "client", True), 3)
    opened(at)
    assert marks(at.close()) == 3


def test_there_is_room_for_a_fixed_number_of_marks(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, jobs=2)
    for number in range(6):
        key = at.key("session", f"s-{number}")
        at.trail._tell_incomplete(http_trail._Drop(key, "client", True), 1)
    assert len(at.trail._incomplete) <= 3  # two keys, and the one without a key
    assert sum(at.trail._incomplete.values()) == 6


def test_there_is_room_for_a_fixed_number_of_keys_of_words_that_were_not_kept(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, jobs=2)
    at.paused = True
    at.refuse = {"request"}
    for number in range(6):
        at.decide(tcall(number), "confirmed", accepted=True, session=f"s-{number}", caller="a")
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 0)
    for number in range(6):
        at.decide(tcall(number), "confirmed", accepted=True, session=f"s-{number}", caller="a")
    assert len(at.trail._overflow) <= 3
    assert sum(count for _, count in at.trail._overflow.values()) == 6


def test_the_word_of_a_lost_request_is_told_with_a_finish_so_no_exchange_is_left(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.refuse = {"request"}
    at.decide(tcall(3), "confirmed", accepted=True, **OPEN)
    at.go()
    group = at.trail._groups[at.key("session", "s-1")]
    assert group.recorder._exchanges == {}


def test_a_refusal_of_a_request_too_large_to_keep_is_told_with_its_cause(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, message=300)
    opened(at)
    big = message(5, "tools/call", name="delete_ticket", arguments={"note": "x" * 600})
    at.decide(big, "refused", "used", accepted=True, **OPEN)
    found = [
        (e.get("guard"), e.get("cause"))
        for events in at.close()
        for e in events
        if e.get("reason") == "lost" and e.get("guard")
    ]
    assert found == [("refused", "used")]


def test_a_recording_that_rolled_over_to_the_next_file_and_lost_nothing_says_nothing(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, options={"max_file_bytes": 3000})
    opened(at)
    for number in range(40):
        at.ask(message(number), answer(number), **OPEN)
    at.decide(tcall(500), "confirmed", accepted=True, answer=answer(500), **OPEN)
    files = at.close()
    assert len(files) >= 3
    assert [end["guard_unsaid"] for end in endings(files)] == [0] * len(files)
    assert not any(end.get("guard_unwritten") for end in endings(files))
    assert len(words(files)) == 0
    called = [e for events in files for e in events if e.get("guard") == "confirmed"]
    assert len(called) == 1  # told again in the next file, once


def test_a_batch_that_is_cut_and_not_told_again_is_counted(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, options={"max_file_bytes": 3000})
    opened(at)
    group = at.trail._groups[at.key("session", "s-1")]
    recorder = group.recorder
    recorder._max_file_bytes = recorder.written + record.TAIL_RESERVE + recorder._reserve + 200
    batch = json.dumps([json.loads(message(n)) for n in range(5)]).encode()
    at.ask(batch, answer(1), **OPEN)
    files = at.close()
    assert sum(end["guard_unsaid"] for end in endings(files)) >= 1


def test_a_refused_batch_of_which_a_part_is_in_the_full_file_is_told_once(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, options={"max_file_bytes": 3000})
    opened(at)
    recorder = at.trail._groups[at.key("session", "s-1")].recorder
    recorder._max_file_bytes = recorder.written + record.TAIL_RESERVE + recorder._reserve + 200
    batch = json.dumps([json.loads(message(n)) for n in range(3)]).encode()
    at.decide(batch, "refused", "batch", accepted=True, **OPEN)
    told = [e for events in at.close() for e in events if e.get("guard") == "refused"]
    assert len(told) == 1


@pytest.mark.parametrize("guard", [False, True])
def test_a_full_file_ends_at_the_moment_it_is_closed(tmp_path, monkeypatch, guard):
    """Not at the moment of the request that filled it, which can have waited for the worker."""
    at = Sync(tmp_path, monkeypatch, guard=guard, options={"max_file_bytes": 3000})
    opened(at)
    at.paused = True
    for number in range(40):
        at.ask(message(number), status=None, **OPEN)
    at.clock.now += timedelta(seconds=30)
    at.go()
    first = at.close()[0]
    asked, ended = (datetime.fromisoformat(first[i]["t"]) for i in (-3, -1))
    assert (ended - asked).total_seconds() >= 29


def test_without_a_guard_a_full_file_is_closed_before_the_next_is_opened(tmp_path, monkeypatch):
    """It owes nothing, and a process that may open no more files goes on recording."""
    at, open_files = Sync(tmp_path, monkeypatch, guard=False, options={"max_file_bytes": 3000}), []
    opening = Recorder._open

    def one_at_a_time(recorder, folder):
        assert all(made._closed for made in at.made), "two files are open"
        opening(recorder, folder)
        open_files.append(recorder)

    monkeypatch.setattr(Recorder, "_open", one_at_a_time)
    opened(at)
    for number in range(40):
        at.ask(message(number), status=None, **OPEN)
    assert len(open_files) >= 2
    kept = [e for events in at.close() for e in events if e["kind"] == "request"]
    assert len(kept) == 41


def test_a_mark_without_a_key_that_no_recording_heard_is_told_at_the_end(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._close(at.trail._groups[at.key("session", "s-1")])
    at.trail._tell_incomplete(http_trail._Drop(None, "client", True), 2)  # nobody is open
    assert marks(at.close()) == 2  # in the one recording that is opened for it


def test_a_mark_without_a_key_that_a_recording_heard_is_not_told_again_at_the_end(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    opened(at)
    at.trail._tell_incomplete(http_trail._Drop(None, "client", True), 2)  # the open one hears it
    assert marks(at.close()) == 2
