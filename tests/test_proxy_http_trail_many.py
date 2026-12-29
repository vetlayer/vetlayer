"""Many recordings are open at once. What is done for each of them must not keep the worker so long
that something else is lost: what the trail owes at the end is told before they are all closed, and
those that are idle are closed a few at a time. The disk is slow here because a test says so."""

import errno
import time

import pytest
from http_trail_support import Sync, answer, message

from vetlayer.proxy import http_trail
from vetlayer.record import Recorder

MANY = 10


def tcall(number: int = 1) -> bytes:
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def open_many(at: Sync) -> None:
    for number in range(MANY):
        at.ask(message(1), answer(1), caller=f"zq-{number}")


def owe(at: Sync) -> None:
    """A confirmed call of one client more, whose recording cannot be opened."""
    at.decide(tcall(), "confirmed", accepted=True, session="s-1", caller="b")
    assert at.trail._kept_words + sum(at.trail._incomplete.values()) == 1


def said(files) -> tuple[int, int]:
    """How often the word is told, and how many recordings say that they are not complete."""
    events = [event for one in files for event in one]
    told = sum(event.get("guard") == "confirmed" for event in events)
    return told, sum("guard_unwritten" in event for event in events)


def ends(files) -> list[int]:
    return [sum(event["kind"] == "session_end" for event in one) for one in files]


@pytest.fixture
def closes(monkeypatch):
    """What is called before each recording is closed."""
    before = []
    real = Recorder.close

    def close(recorder, *args, **options):
        for each in before:
            each()
        return real(recorder, *args, **options)

    monkeypatch.setattr(Recorder, "close", close)
    return before


@pytest.mark.parametrize(("room", "found"), [(1024, (1, 0)), (0, (0, 1))])
@pytest.mark.parametrize("shared", ["no", "first", "last"])
def test_what_is_owed_is_told_when_the_time_ends_among_the_closing(
    tmp_path, monkeypatch, closes, shared, room, found
):
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", room)
    at = Sync(tmp_path, monkeypatch, recordings=MANY + (shared != "no"))
    if shared == "first":
        at.ask(message(1), answer(1))
    open_many(at)
    if shared == "last":
        at.ask(message(1), answer(1))
    owe(at)
    count = [0]

    def time_is_up_at_the_fourth() -> None:
        count[0] += 1
        if count[0] == 4:
            at.trail._abandoned = True

    closes.append(time_is_up_at_the_fourth)
    files = at.close()
    assert said(files) == found
    assert sum(ends(files)) == 4 and max(ends(files)) == 1


def test_no_file_is_opened_when_the_time_ends_at_the_first_closing(tmp_path, monkeypatch, closes):
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    owe(at)
    closes.append(lambda: setattr(at.trail, "_abandoned", True))
    files = at.close()
    assert len(files) == MANY and sum(ends(files)) == 1


@pytest.mark.parametrize("shared", ["no", "first", "last"])
def test_every_recording_is_closed_once_and_the_word_is_told_once(tmp_path, monkeypatch, shared):
    at = Sync(tmp_path, monkeypatch, recordings=MANY + (shared != "no"))
    if shared == "first":
        at.ask(message(1), answer(1))
    open_many(at)
    if shared == "last":
        at.ask(message(1), answer(1))
    owe(at)
    files = at.close()
    assert said(files) == (1, 0) and ends(files) == [1] * (MANY + 1)


def test_the_recording_for_what_is_owed_has_the_file_of_one_that_was_closed(
    tmp_path, monkeypatch, closes
):
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    owe(at)
    free = [0]
    closes.append(lambda: free.__setitem__(0, free[0] + 1))
    real = Recorder._open

    def opened(recorder, folder) -> None:
        if not free[0]:
            raise OSError(errno.EMFILE, "zq")
        real(recorder, folder)

    monkeypatch.setattr(Recorder, "_open", opened)
    files = at.close()
    assert said(files) == (1, 0) and ends(files) == [1] * (MANY + 1)


def test_when_no_recording_opens_for_what_is_owed_the_last_one_says_so(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    owe(at)

    def no_file(recorder, folder) -> None:
        raise OSError(errno.EMFILE, "zq")

    monkeypatch.setattr(Recorder, "_open", no_file)
    files = at.close()
    assert said(files) == (0, 1) and ends(files) == [1] * MANY
    assert "guard_unwritten" in files[-1][-1]


def test_a_stop_while_it_is_told_closes_nothing_twice(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    owe(at)
    lose_word = at.trail._lose_word

    def and_stop(*args) -> None:
        lose_word(*args)
        at.trail._stop_recording("write_failed")

    at.trail._lose_word = and_stop
    files = at.close()
    assert max(ends(files)) == 1 and at.trail.failures == 0


def test_idle_recordings_are_closed_a_few_at_a_time(tmp_path, monkeypatch, closes):
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    at.mono.value += 30 * 60
    closes.append(lambda: time.sleep(http_trail.PASS / 2))
    at.trail._close_idle()
    assert 1 <= MANY - len(at.trail._groups) <= 3
    for _ in range(MANY):
        at.trail._close_idle()
    assert not at.trail._groups and ends(at.files()) == [1] * MANY


def test_idle_recordings_are_closed_at_once_when_the_disk_is_not_slow(tmp_path, monkeypatch):
    monkeypatch.setattr(http_trail, "PASS", 60.0)
    at = Sync(tmp_path, monkeypatch, recordings=MANY)
    open_many(at)
    at.mono.value += 30 * 60
    at.trail._close_idle()
    assert not at.trail._groups
