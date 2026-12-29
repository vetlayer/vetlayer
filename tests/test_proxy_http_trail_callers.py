"""A caller whom the server accepted in a session is a caller of the recording of that session, also
when the request that showed it was lost to the queue, or its recording is not open yet. Every test
runs the real trail on in-memory files."""

import threading

from http_trail_support import Sync, answer, message

from vetlayer.proxy import http_trail

OPEN = {"session": "s-1", "caller": "a"}


def tcall(number: int):
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def counted(files, word: str) -> int:
    """How many calls with this word the files hold, as a request or as a word alone."""
    return sum(
        e.get("guard") == word and e["kind"] in ("request", "other")
        for events in files
        for e in events
    )


def held_by(at: Sync, caller: str, session: str = "s-1", queue: bool = True) -> None:
    if not queue:
        at.refuse = {"request"}
    exchange = at.begin(tcall(9), withheld=True, session=session, caller=caller)
    exchange.decided("held", accepted=False)
    exchange.ended(whole=True)
    at.refuse = set()


def test_a_caller_whose_accepted_request_the_queue_lost_is_known_to_its_recording(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c")  # the server accepts c; nothing of it
    at.refuse = set()
    held_by(at, "c")
    assert counted(at.close(), "held") == 1


def test_the_same_when_the_word_of_that_call_is_lost_too(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c")
    held_by(at, "c", queue=False)
    assert counted(at.close(), "held") == 1


def test_a_caller_whose_request_was_lost_before_its_recording_opened_is_known_to_it(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c", gives="s-1")
    at.refuse = set()
    held_by(at, "c")
    assert counted(at.close(), "held") == 1


def test_a_caller_whose_recording_could_not_open_is_known_when_it_opens(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=1, spare=60)
    at.ask(message(1), answer(1), session="s-2", caller="x", gives="s-2")  # takes the one place
    at.ask(message(2), answer(2), session="s-1", caller="c", gives="s-1")  # no place for this
    held_by(at, "c")
    assert counted(at.close(), "held") == 1


def test_a_caller_the_server_did_not_accept_is_not_known(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    at.ask(message(2), status=401, form=None, session="s-1", caller="c")
    at.refuse = set()
    held_by(at, "c")
    assert counted(at.close(), "held") == 0


def test_the_callers_remembered_for_a_session_are_bounded(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, callers=2)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    for number, caller in enumerate("bcd", start=2):
        at.ask(message(number), answer(number), session="s-1", caller=caller)
    assert len(at.trail._left[at.key("session", "s-1")]) <= 2


def test_a_caller_whose_confirmed_call_was_accepted_after_its_request_was_lost_is_known(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    exchange = at.begin(tcall(2), withheld=True, session="s-1", caller="c")
    exchange.decided("confirmed", accepted=False)  # lost; its word is owed
    exchange.answered(200, "json")  # now the server has accepted it
    exchange.ended(whole=True)
    held_by(at, "c", queue=False)
    assert counted(at.close(), "held") == 1


def test_the_end_of_a_session_forgets_the_callers_heard_before_it(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.paused = True
    ending = at.begin(b"", method="DELETE", session="s-1", caller="a")
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c")  # heard, and lost, before the end
    ending.answered(200, "json")
    ending.ended(whole=True)
    at.refuse = set()
    at.paused = False
    at.go()
    assert at.trail._left == {}


def test_the_end_of_a_session_keeps_the_callers_heard_after_it(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.paused = True
    ending = at.begin(b"", method="DELETE", session="s-1", caller="a")
    ending.answered(200, "json")
    ending.ended(whole=True)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c")  # heard, and lost, after the end
    at.refuse = set()
    at.paused = False
    at.go()
    assert list(at.trail._left.get(at.key("session", "s-1"), {})) == [at.key("caller", "c")]


def test_a_caller_heard_after_the_end_is_kept_when_the_recording_of_before_closes(
    tmp_path, monkeypatch
):
    """The recording that the end closes has the caller too, from before the end: what was heard
    of it later counts."""
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.paused = True
    ending = at.begin(b"", method="DELETE", **OPEN)
    ending.answered(200, "json")
    ending.ended(whole=True)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), **OPEN)
    at.refuse = set()
    at.paused = False
    at.go()
    assert list(at.trail._left.get(at.key("session", "s-1"), {})) == [at.key("caller", "a")]


def test_a_request_that_outlives_its_session_does_not_bring_the_caller_back(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    slow = at.begin(message(2), **OPEN)
    slow.answered(200, "json")
    at.ask(b"", method="DELETE", **OPEN)
    slow.ended(whole=False)
    assert at.trail._left == {}
    held_by(at, "a")  # with the id of the session that is over
    assert len(at.close()) == 1


def test_a_caller_who_is_only_remembered_is_known_after_a_rollover_too(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, options={"max_file_bytes": 3000})
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    at.refuse = {"request"}
    at.ask(message(2), answer(2), session="s-1", caller="c")
    at.refuse = set()
    number = 10
    while len(at.made) == 1:  # requests of the first caller without an answer fill the file
        at.ask(message(number), status=None, **OPEN)
        number += 1
    held_by(at, "c")
    assert counted(at.close(), "held") == 1


def test_the_worker_waits_for_a_caller_that_is_being_remembered(tmp_path, monkeypatch):
    """`remember` takes the callers of a session out and puts them back: nobody may look between."""
    at = Sync(tmp_path, monkeypatch)
    key, caller = at.key("session", "s-1"), at.key("caller", "a")
    at.trail.remember(key, caller, 1)
    what, found = http_trail._Drop(key, "client", False, caller), []
    with at.trail._lock:
        callers = at.trail._left.pop(key)
        worker = threading.Thread(target=lambda: found.append(at.trail._left_by(what)))
        worker.start()
        worker.join(0.2)
        assert found == []
        at.trail._left[key] = callers
    worker.join(5)
    assert found == [True]


def test_a_word_kept_for_a_known_caller_is_marked_when_there_is_no_room_for_it(
    tmp_path, monkeypatch
):
    """The caller is known only by what was heard of it: the word that has no room is a mark, and
    the mark is for a request that has a place."""
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", 0)
    at = Sync(tmp_path, monkeypatch, recordings=1, spare=60)
    at.ask(message(1), answer(1), session="s-2", caller="x", gives="s-2")  # takes the one place
    at.ask(message(2), answer(2), session="s-1", caller="c", gives="s-1")  # heard: no place
    held_by(at, "c")
    files = at.close()
    assert sum(e.get("guard_unwritten", 0) for events in files for e in events) == 1


def test_a_plain_message_that_cannot_be_written_is_one_that_the_closing_line_counts(
    tmp_path, monkeypatch
):
    class Once:
        def __init__(self, file):
            self.file, self.done, self.parts = file, False, file.parts

        def write(self, data):
            if not self.done:
                self.done = True
                raise OSError(28, "No space left on device")
            return self.file.write(data)

        def close(self):
            pass

    at = Sync(tmp_path, monkeypatch)
    at.ask(message(1), answer(1), gives="s-1", **OPEN)
    group = next(iter(at.trail._groups.values()))
    group.recorder._file = Once(group.recorder._file)
    at.ask(message(2, "tools/call", name="get_bike"), answer(2), session="s-1", caller="a")
    files = at.close()
    assert files[0][-1]["kind"] == "session_end" and files[0][-1]["guard_unsaid"] == 1


def test_a_request_too_large_for_the_queue_is_kept_by_its_word_when_no_recording_is_open(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, message=200)
    at.trail._stop_recording("write_failed")  # nothing is open; a stop that opens no file
    at.trail._stop.retry = 1e9
    exchange = at.begin(
        message(5, "tools/call", name="delete_ticket", arguments={"x": "y" * 400}),
        withheld=True,
        session="s-1",
        caller="a",
    )
    exchange.decided("held", accepted=True)  # larger than the limit: it goes by its word
    exchange.ended(whole=True)
    assert at.trail._kept_words == 1
