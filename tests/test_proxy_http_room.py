"""When the HTTP proxy stops recording, for want of room or after a failed write, what it says of
that, and when it starts again. What the disk has is what each test says, never the real disk."""

import errno
import os
import threading
from datetime import timedelta

import pytest
from http_trail_support import (
    NOTICE,
    answer,
    desk,
    event,
    message,
    notes,
    ping,
    pong,
    recordings,
    refusal,
    said,
)
from proxy_support import wait_until
from recording import START

from vetlayer.index import reindex
from vetlayer.proxy import http_trail
from vetlayer.record import Recorder

MIB = 1024 * 1024
STOPPED = {"what": "recording_stopped"}
NOTE = ("note",)
LOW, ENOUGH = 512 * MIB - 1, 640 * MIB
WAIT = {"disk_low": 5, "budget_spent": 60, "write_failed": 60}  # before the next try


class NoRoom:
    """A file that takes nothing more."""

    def write(self, data) -> int:
        raise OSError(28, "No space left on device")

    def close(self) -> None:
        pass


def break_the_file(at, key: bytes) -> None:
    recorder = at.trail._groups[key].recorder
    recorder._file.close()
    recorder._file = NoRoom()


def ends(at) -> list[str | None]:
    """The reason in the last line of each recording."""
    return [events[-1].get("reason") for events in at.files()]


def ask(at, *numbers: int, **who) -> None:
    for number in numbers:
        at.ask(message(number), answer(number), **who)
    at.settle()


def stop(at, cause: str, **who) -> None:
    """Make the next message of `who`, who has a recording, the one that stops recording."""
    if cause == "disk_low":
        at.disk.free = 0
        at.mono.value += 5
    elif cause == "budget_spent":
        at.disk.files = 10 * 1024 * MIB
        at.mono.value += 300
    else:
        ((kind, name),) = who.items()
        break_the_file(at, at.key(kind, name))


def mend(at) -> None:
    at.disk.free, at.disk.files = 2**40, 0


# What a stop leaves in the files


@pytest.mark.parametrize("cause", WAIT)
def test_every_open_recording_says_that_recording_stopped_and_is_closed(tmp_path, cause):
    with desk(tmp_path) as at:
        for who in ({"caller": "a"}, {"session": "s"}, {}):
            ask(at, 1, **who)
        stop(at, cause, caller="a")
        ask(at, 2, 3, caller="a")
        ask(at, 2, session="s")
        assert at.told == [cause]
        # The one that cannot be written has no last line either.
        assert ends(at) == [None if cause == "write_failed" else "close", "close", "close"]
        first, *others = at.files()
        assert notes(first) == ([] if cause == "write_failed" else [STOPPED])
        assert [notes(events) for events in others] == [[STOPPED]] * 2
        assert [said(events)[:2] for events in at.files()] == [[ping(1), pong(1)]] * 3
        for events in others:
            assert [event["kind"] for event in events[-2:]] == ["note", "session_end"]
        at.trail.close()
        assert len(at.files()) == 3 and at.told == [cause]
    assert reindex(tmp_path).lines_skipped == 0


@pytest.mark.parametrize("cause", WAIT)
def test_the_first_one_after_it_says_since_when_and_how_many_are_missing(tmp_path, cause):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        stop(at, cause, caller="a")
        ask(at, 2, 3, caller="a")
        ask(at, 1, caller="b")
        ask(at, 1, session="s")
        stopped = max(event["t"] for events in at.files() for event in events[-2:-1])
        mend(at)
        at.mono.value += WAIT[cause] - 0.1
        ask(at, 2, caller="b")
        assert len(at.files()) == 1 and at.told == [cause]
        at.mono.value += 0.1
        ask(at, 3, caller="b")
        assert at.told == [cause, "recording_on"]
        after = at.files()[1]
        assert [event["kind"] for event in after[:3]] == ["session_start", "note", "request"]
        (note,) = notes(after)
        assert note.pop("what") == "recording_started_again" and note.pop("missed") == 5
        assert note.keys() == {"stopped"}
        if cause != "write_failed":  # else the note could not be written in that file
            assert note["stopped"] == stopped
        assert at.files()[0][0]["t"] < note["stopped"] < after[0]["t"]
        at.trail.close()
    assert reindex(tmp_path).lines_skipped == 0


def test_so_does_the_next_one_of_each_who_had_one_and_only_the_next(tmp_path):
    with desk(tmp_path, idle=100.0) as at:
        ask(at, 1, caller="a")
        ask(at, 1, session="s")
        ask(at, 1, caller="c")
        stop(at, "disk_low")
        ask(at, 2, caller="a")
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="new")
        ask(at, 3, session="s")
        ask(at, 3, caller="a")
        ask(at, 3, caller="newer")
        *_, new, s, a, newer = at.files()
        assert notes(new) == notes(s) == notes(a) and notes(new)[0]["missed"] == 1
        assert notes(newer) == [] and at.told == ["disk_low", "recording_on"]
        at.mono.value += 200
        wait_until(lambda: list(at.trail._groups) == [at.key("session", "s")], what="the end")
        at.ask(b"", method="DELETE", session="s")
        for who in ({"caller": "new"}, {"session": "s"}, {"caller": "a"}):
            ask(at, 4, **who)
        assert [notes(events) for events in at.files()[7:]] == [[]] * 3


def test_who_does_not_come_back_until_after_the_next_stop_is_told_of_both(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        ask(at, 1, caller="b")
        for missed in (2, 3):
            stop(at, "disk_low")
            for number in range(missed):
                ask(at, number, caller="b")
            mend(at)
            at.mono.value += 5
            ask(at, 9, caller="b")
        ask(at, 9, caller="a")
        first, second, late = (notes(events)[0] for events in at.files()[2:])
        assert (first["missed"], second["missed"], late["missed"]) == (2, 3, 5)
        assert late["stopped"] == first["stopped"] < second["stopped"]


def test_who_is_the_first_after_the_second_stop_is_told_of_both_too(tmp_path):
    """Also when a try for that one failed before."""
    for tries in (0, 1):
        with desk(tmp_path / f"{tries}") as at:
            ask(at, 1, caller="a")
            ask(at, 1, caller="b")
            stop(at, "disk_low")
            ask(at, 2, caller="b")
            mend(at)
            at.mono.value += 5
            ask(at, 3, caller="b")
            stop(at, "disk_low")
            ask(at, 4, caller="b")
            mend(at)
            sessions, aside = at.directory / "sessions", at.directory / "aside"
            if tries:
                sessions.rename(aside)
                sessions.write_text("a file")
                at.mono.value += 5
                ask(at, 5, caller="a")
                sessions.unlink()
                aside.rename(sessions)
                at.mono.value += 60
                ask(at, 6, caller="b")
            else:
                at.mono.value += 5
            ask(at, 7, caller="a")
            files = at.files()
            (first,), (last,) = notes(files[2])[:1], notes(files[-1])
            assert first["missed"] == 1 and last["missed"] == 2 + tries
            assert last["stopped"] == first["stopped"]


def test_only_what_would_have_been_recorded_is_missed(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, session="s", caller="alice")
        stop(at, "disk_low")
        at.ask(message(2), refusal(2), status=500, session="s", caller="alice")
        at.ask(message(2), status=None, session="s", caller="alice")
        at.ask(message(2, text="x" * (17 * MIB)), answer(2), caller="b")
        at.ask(b"no message", caller="b", form=None)
        for status in (401, 403, 404, 500):
            at.ask(message(2), refusal(2), status=status, session="s", caller="mallory")
            at.ask(message(2), refusal(2), status=status, caller="nobody")
        at.ask(b"\n", caller="b")
        at.ask(b"", method="GET", form="events", session="s", caller="alice")
        at.settle()
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="b")
        assert notes(at.files()[1])[0]["missed"] == 4


class Hanging:
    """The free space of a disk that does not answer while `gate` is closed."""

    def __init__(self, at) -> None:
        self.gate, self.asked = threading.Event(), threading.Event()
        self.gate.set()
        self.real, at.trail._free = at.trail._free, self.free

    def free(self, directory) -> int:
        self.asked.set()
        assert self.gate.wait(60)
        return self.real(directory)


def counted(at) -> tuple[int, list[dict]]:
    """How many requests the files have, and what those say that were not closed by a stop."""
    files = at.files()
    return sum(events[-1]["requests"] for events in files), [events[-1]["lost"] for events in files]


@pytest.mark.parametrize("jobs", [6, 40])
@pytest.mark.parametrize("many", [False, True])
def test_what_a_full_queue_dropped_during_a_stop_is_missed_and_not_lost(tmp_path, jobs, many):
    """The worker waits for the disk; then recording stops, before all that was dropped."""
    with desk(tmp_path, jobs=jobs) as at:
        disk = Hanging(at)
        ask(at, 0, caller="a")
        disk.gate.clear()
        disk.asked.clear()
        stop(at, "disk_low")
        at.ask(message(1), answer(1), caller="a")
        assert disk.asked.wait(60)
        for number in range(200):
            at.ask(message(number), answer(number), caller=f"{number}" if many else "a")
        assert at.trail._put - at.trail._done < 200  # so most were dropped
        disk.gate.set()
        at.settle()
        wait_until(lambda: not at.trail._dropped, what="the drops to be told")
        assert at.trail._stop.missed == 201 and at.trail._untold == {}
        mend(at)
        at.mono.value += 5
        ask(at, 5, caller="b")
        ask(at, 6, caller="a")
        at.trail.close()
        assert [notes(events)[0]["missed"] for events in at.files()[1:]] == [201, 201]
        assert counted(at) == (3, [{"client": 0, "server": 0}] * 3)


def test_a_drop_during_a_stop_counts_only_what_would_have_been_recorded(tmp_path):
    with desk(tmp_path, jobs=6) as at:
        disk = Hanging(at)
        ask(at, 0, session="s", caller="alice")
        disk.gate.clear()
        disk.asked.clear()
        stop(at, "disk_low")
        late = at.begin(message(1), session="s", caller="alice")
        late.answered(200, "events")
        assert disk.asked.wait(60)
        for _ in range(20):  # the queue takes the first of these
            late.part(event(NOTICE))
        for _ in range(3):
            at.ask(message(2), refusal(2), status=500, session="s", caller="alice")
        for _ in range(5):
            at.ask(message(2), refusal(2), status=500, session="s", caller="mallory")
            at.ask(message(2), refusal(2), status=404, caller="mallory")
        disk.gate.set()
        at.settle()
        wait_until(lambda: not at.trail._dropped, what="the drops to be told")
        assert at.trail._stop.missed == 1 + 3


def test_what_was_dropped_before_a_stop_is_lost_and_not_missed(tmp_path, monkeypatch):
    gate, entered = threading.Event(), threading.Event()

    class Slow(Recorder):
        def message(self, side, message, **options) -> None:
            entered.set()
            assert gate.wait(60)
            super().message(side, message, **options)

    monkeypatch.setattr(http_trail, "Recorder", Slow)
    with desk(tmp_path, jobs=2) as at:
        at.ask(message(1), answer(1), caller="a")
        assert entered.wait(60)
        for _ in range(9):
            at.ask(message(2), answer(2), caller="b")
        gate.set()
        at.settle()
        wait_until(lambda: not at.trail._dropped, what="the drops to be told")
        stop(at, "disk_low")
        ask(at, 3, caller="a")
        mend(at)
        at.mono.value += 5
        ask(at, 4, caller="b")
        (note,) = notes(at.files()[1])
        assert note["missed"] == 1
        assert said(at.files()[1])[1:3] == [
            ("other", side, "lost") for side in ("client", "server")
        ]


def test_a_request_that_is_missed_has_no_answer_that_is_lost(tmp_path):
    """Its request was read during the stop, and its answer was dropped after that ended."""
    with desk(tmp_path, jobs=2) as at:
        ask(at, 1, caller="a")
        stop(at, "disk_low")
        late = at.begin(message(2), caller="a")
        late.answered(200, "events")
        at.settle()
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="a")
        disk = Hanging(at)
        disk.gate.clear()
        disk.asked.clear()
        at.mono.value += 5
        at.ask(message(4), answer(4), caller="a")
        assert disk.asked.wait(60)
        for _ in range(9):
            late.part(event(NOTICE))
        assert at.trail._dropped
        disk.gate.set()
        at.settle()
        wait_until(lambda: not at.trail._dropped, what="the drops to be told")
        ask(at, 5, caller="a")
        at.trail.close()
        assert notes(at.files()[1])[0]["missed"] == 1
        assert at.files()[1][-1]["lost"] == {"client": 0, "server": 0}


@pytest.mark.parametrize("kind", ["answer", "stream"])
def test_only_a_request_starts_recording_again(tmp_path, kind):
    """What comes on an exchange that began before the stop does not."""
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        late = at.begin(message(2), caller="a") if kind == "answer" else None
        late = late or at.begin(method="GET", caller="a")
        late.answered(200, "events")
        at.settle()
        stop(at, "disk_low")
        ask(at, 3, caller="b")
        mend(at)
        at.mono.value += 5
        late.part(event(NOTICE, answer(2)))
        at.settle()
        assert at.told == ["disk_low"] and len(at.files()) == 1
        ask(at, 4, caller="b")
        assert at.told == ["disk_low", "recording_on"]
        late.ended(whole=True)
        at.settle()
        assert [said(events) for events in at.files()[1:]] == [[NOTE, ping(4), pong(4)]]


@pytest.mark.parametrize("when", ["before", "during"])
def test_an_answer_after_the_start_is_recorded_only_if_its_request_was(tmp_path, when):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        if when == "during":
            stop(at, "disk_low")
        late = at.begin(message(2), caller="a")
        late.answered(200, "events")
        at.settle()
        if when == "before":
            stop(at, "disk_low")
        ask(at, 3, caller="a")
        mend(at)
        at.mono.value += 5
        ask(at, 4, caller="a")
        late.part(event(answer(2)))
        late.ended(whole=True)
        ask(at, 5, caller="a")
        found = [entry for entry in said(at.files()[1]) if entry != NOTE]
        others = [entry for entry in found if entry not in (ping(4), pong(4), ping(5), pong(5))]
        assert len(others) == (1 if when == "before" else 0)
        assert notes(at.files()[1])[0]["missed"] == (1 if when == "before" else 2)


def test_a_run_that_never_starts_again_has_no_other_note(tmp_path):
    with desk(tmp_path, disk={"free": LOW}) as at:
        for hours in range(3):
            at.mono.value += 3600 * hours
            ask(at, 1, 2, caller=f"{hours}")
        at.trail.close()
        assert at.told == ["disk_low"] and not (tmp_path / "sessions").exists()


def test_a_request_that_was_under_way_is_not_answered_in_the_next_recording(tmp_path):
    """Its answer comes after the start; the request is in the first file, or in none."""
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        stop(at, "disk_low")
        late = at.begin(message(2), caller="a")
        late.answered(200, "events")
        at.settle()
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="b")
        late.part(event(NOTICE, answer(2)))
        late.ended(whole=True)
        at.settle()
        ask(at, 4, caller="a")
        assert [said(events) for events in at.files()[1:]] == [
            [NOTE, ping(3), pong(3)],
            [NOTE, ping(4), pong(4)],
        ]


def test_a_session_that_ends_during_a_stop_gets_no_recording_from_its_old_streams(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, session="s")
        listening = at.begin(method="GET", session="s")
        listening.answered(200, "events")
        at.settle()
        stop(at, "disk_low")
        ask(at, 2, session="s")
        at.ask(b"", method="DELETE", session="s")
        at.settle()
        mend(at)
        at.mono.value += 5
        listening.part(event(NOTICE))
        listening.ended(whole=True)
        at.settle()
        assert len(at.files()) == 1


def test_who_had_a_recording_is_remembered_for_so_many_only(tmp_path):
    with desk(tmp_path, jobs=8) as at:
        for turn in range(5):
            for number in range(4):
                ask(at, 1, caller=f"{turn}-{number}")
            stop(at, "disk_low")
            ask(at, 2, caller="b")
            mend(at)
            at.mono.value += 5
            ask(at, 3, caller="b")
        assert len(at.trail._away) == 8
        ask(at, 2, caller="0-0")
        ask(at, 2, caller="4-3")
        assert [len(notes(events)) for events in at.files()[-2:]] == [0, 1]


# The free space


def test_it_stops_below_512_mib_and_starts_again_at_640(tmp_path):
    with desk(tmp_path, disk={"free": 512 * MIB}) as at:
        ask(at, 1, caller="a")
        at.disk.free = LOW
        at.mono.value += 5
        ask(at, 2, caller="a")
        assert at.told == ["disk_low"]
        for free in (512 * MIB, ENOUGH - 1):
            at.disk.free = free
            at.mono.value += 5
            ask(at, 3, caller="a")
        assert at.told == ["disk_low"] and len(at.files()) == 1
        at.disk.free = ENOUGH
        at.mono.value += 5
        ask(at, 4, caller="a")
        assert at.told == ["disk_low", "recording_on"]
        at.disk.free = 512 * MIB  # that is enough for a recording that is written
        at.mono.value += 5
        ask(at, 5, caller="a")
        ask(at, 5, caller="b")
        assert at.told == ["disk_low", "recording_on"]
        at.disk.free = LOW
        at.mono.value += 5
        ask(at, 6, caller="a")
        assert at.told == ["disk_low", "recording_on", "disk_low"]


def test_the_room_is_looked_at_for_each_new_recording_and_every_few_seconds(tmp_path):
    with desk(tmp_path) as at:
        ask(at, *range(50), caller="a")
        assert at.disk.looked == 1
        ask(at, 1, caller="b")
        assert at.disk.looked == 2
        at.mono.value += 4.9
        ask(at, 2, caller="a")
        assert at.disk.looked == 2
        at.mono.value += 0.2
        ask(at, 3, caller="a")
        assert at.disk.looked == 3
        stop(at, "disk_low")
        ask(at, *range(50), caller="a")
        assert at.disk.looked == 4


def test_a_disk_that_cannot_be_read_counts_as_having_room(tmp_path):
    with desk(tmp_path, disk={"free": None, "files": None}) as at:
        ask(at, 1)
        at.mono.value += 400
        ask(at, 2)
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]] and at.told == []


# The budget


def size_of_all(directory) -> int:
    return sum(path.stat().st_size for path in (directory / "sessions").iterdir())


@pytest.mark.parametrize("before", [0, 700 * 1024])
def test_the_files_never_have_more_than_the_budget_with_all_their_ends(tmp_path, before):
    """Many are open, so the notes and the last events need room too."""
    options = {"max_total_bytes": MIB}
    with desk(tmp_path, options, disk={"files": before}) as at:
        number = 0
        while at.told == [] and number < 20_000:
            number += 1
            at.ask(message(number), answer(number), caller=f"{number % 60}")
            if number % 100 == 0:
                at.settle()
        at.settle()
        assert at.told == ["budget_spent"]
        files = at.files()
        assert len(files) == 60 and all(notes(events) == [STOPPED] for events in files)
        assert all(events[-1]["kind"] == "session_end" for events in files)
        assert 0.8 * (MIB - before) < size_of_all(tmp_path) <= MIB - before
        at.trail.close()
        assert size_of_all(tmp_path) <= MIB - before


def test_a_message_of_many_events_stops_where_the_budget_is_reached(tmp_path):
    many = b"[" + b",".join(message(n) for n in range(1000)) + b"]"
    with desk(tmp_path, {"max_total_bytes": 60_000}) as at:
        ask(at, 1)
        at.ask(many, answer(1))
        at.settle()
        assert at.told == ["budget_spent"] and 50_000 < size_of_all(tmp_path) <= 60_000
        (events,) = at.files()
        assert notes(events) == [STOPPED] and events[-1]["dropped"] > 500


def test_a_file_of_the_budget_or_more_at_the_start_leaves_no_room(tmp_path):
    with desk(tmp_path, {"max_total_bytes": 20 * MIB}, disk={"files": 20 * MIB}) as at:
        ask(at, 1)
        assert at.told == ["budget_spent"] and not (tmp_path / "sessions").exists()
        for files, more in ((19 * MIB + 1, False), (19 * MIB, True)):  # 5 % are 1 MiB
            at.disk.files = files
            at.mono.value += 60
            ask(at, 2)
            assert (tmp_path / "sessions").exists() is more
        assert at.told == ["budget_spent", "recording_on"]


@pytest.mark.parametrize(("budget", "margin"), [(MIB, MIB), (2 * MIB, MIB), (100 * MIB, 5 * MIB)])
def test_the_margin_is_a_twentieth_and_1_mib_at_least(tmp_path, budget, margin):
    with desk(tmp_path, {"max_total_bytes": budget}, disk={"files": budget}) as at:
        ask(at, 1)
        at.disk.files = budget - margin + 1
        at.mono.value += 60
        ask(at, 2)
        assert at.told == ["budget_spent"]
        at.disk.files = budget - margin
        at.mono.value += 60
        ask(at, 3)
        assert at.told == ["budget_spent", "recording_on"]


def test_the_folder_is_counted_at_the_start_every_5_minutes_and_before_a_start(tmp_path):
    with desk(tmp_path, {"max_total_bytes": 50 * MIB}) as at:
        for _ in range(3):
            ask(at, *range(20), caller="a")
            ask(at, 1, caller="b")
        assert at.disk.counted == 1
        at.disk.files = 50 * MIB  # another proxy wrote them
        at.mono.value += 299
        ask(at, 1, caller="a")
        assert at.disk.counted == 1 and at.told == []
        at.mono.value += 5
        ask(at, 1, caller="a")
        assert at.disk.counted == 2 and at.told == ["budget_spent"]
        ask(at, *range(50), caller="a")
        assert at.disk.counted == 2
        at.mono.value += 60
        ask(at, *range(50), caller="a")
        assert at.disk.counted == 3


def test_what_is_in_an_open_file_is_counted_once(tmp_path):
    with desk(tmp_path, {"max_total_bytes": 200_000}, look=1.0, recount=10.0) as at:
        for number in range(200):
            ask(at, number, caller="a")
            if number % 20 == 0:
                at.disk.files = size_of_all(tmp_path)
                at.mono.value += 10
        assert at.told == [] and at.disk.counted == 11
        assert at.trail._total == size_of_all(tmp_path) > 50_000
        at.trail.close()
        assert at.trail._total == size_of_all(tmp_path)


def test_a_full_file_is_followed_by_the_next_only_while_there_is_room(tmp_path):
    options = {"max_file_bytes": 3000, "max_total_bytes": 20_000}
    with desk(tmp_path, options) as at:
        for number in range(200):
            ask(at, number, session="s")
        files = at.files()
        assert at.told == ["budget_spent"] and 5 < len(files) < 9
        assert size_of_all(tmp_path) <= 20_000
        assert not any(notes(events) for events in files[:-1])


def test_nothing_is_ever_deleted(tmp_path):
    (tmp_path / "sessions").mkdir()
    old = tmp_path / "sessions" / "old.jsonl"
    old.write_bytes(b"x" * 5000)
    with desk(tmp_path, {"max_total_bytes": 9000}, disk={"files": 5000}) as at:
        for number in range(50):
            at.ask(message(number), answer(number))
        at.settle()
        before = sorted(path.name for path in (tmp_path / "sessions").iterdir())
        at.mono.value += 60
        ask(at, 1)
        assert at.told == ["budget_spent"] and len(before) == 2
        assert sorted(path.name for path in (tmp_path / "sessions").iterdir()) == before
    assert old.read_bytes() == b"x" * 5000


def test_the_size_of_the_folder_is_that_of_its_regular_files(tmp_path):
    assert http_trail.folder_size(tmp_path) == 0
    sessions = tmp_path / "sessions"
    (sessions / "more").mkdir(parents=True)
    assert http_trail.folder_size(tmp_path) == 0
    (sessions / "a.jsonl").write_bytes(b"x" * 1000)
    (sessions / "b").write_bytes(b"x" * 30)
    (sessions / "more" / "c").write_bytes(b"x" * 7)
    (tmp_path / "index.db").write_bytes(b"x" * 9999)
    (sessions / "link").symlink_to(tmp_path / "index.db")
    (sessions / "nowhere").symlink_to(tmp_path / "nothing")
    os.mkfifo(sessions / "pipe")
    assert http_trail.folder_size(tmp_path) == 1030


# A failed write


def test_a_write_that_fails_stops_all_and_is_tried_again_every_60_seconds(tmp_path, monkeypatch):
    made = []

    class Counted(Recorder):
        def __init__(self, *args, **options) -> None:
            made.append(1)
            super().__init__(*args, **options)

    monkeypatch.setattr(http_trail, "Recorder", Counted)
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        sessions, aside = tmp_path / "sessions", tmp_path / "aside"
        stop(at, "write_failed", caller="a")
        ask(at, *range(20), caller="b")
        ask(at, *range(20), caller="a")
        assert len(made) == 2 and at.told == ["write_failed"]  # "b" got one before it
        sessions.rename(aside)
        sessions.write_text("a file")
        for tries in range(1, 4):
            at.mono.value += 60
            ask(at, *range(20), caller="b")
            assert len(made) == 2 + tries
        assert at.told == ["write_failed"]
        sessions.unlink()
        at.mono.value += 60
        ask(at, 1, caller="b")
        assert at.told == ["write_failed", "recording_on"]
        assert notes(at.files()[0])[0]["missed"] == 20 + 3 * 20


def test_a_try_that_fails_at_its_first_message_is_the_same_stop(tmp_path, monkeypatch):
    class Small(Recorder):
        """As on a disk with room for a few short lines only."""

        broken = False

        def message(self, *args, **options) -> None:
            if Small.broken:
                self._file.close()
                self._file = NoRoom()
            super().message(*args, **options)

    monkeypatch.setattr(http_trail, "Recorder", Small)
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        Small.broken = True
        for _ in range(4):
            ask(at, 2, caller="a")
            at.mono.value += 60
        assert at.told == ["write_failed"]
        Small.broken = False
        ask(at, 3, caller="a")
        assert at.told == ["write_failed", "recording_on"]
        assert notes(at.files()[-1])[0]["missed"] == 4


def test_who_failed_at_the_first_message_after_the_note_is_still_told_of_both_stops(
    tmp_path, monkeypatch
):
    class Fragile(Recorder):
        broken = False

        def message(self, *args, **options) -> None:
            if Fragile.broken:
                self._file.close()
                self._file = NoRoom()
            super().message(*args, **options)

    monkeypatch.setattr(http_trail, "Recorder", Fragile)
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        ask(at, 1, caller="b")
        stop(at, "disk_low")
        ask(at, 2, caller="b")
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="b")
        stop(at, "disk_low")
        ask(at, 4, caller="b")
        mend(at)
        at.mono.value += 5
        Fragile.broken = True
        ask(at, 5, caller="a")
        Fragile.broken = False
        tried = at.files()[-1]
        assert len(notes(tried)) == 1 and said(tried) == [NOTE]
        at.mono.value += 60
        ask(at, 6, caller="b")
        ask(at, 7, caller="a")
        first, last = notes(at.files()[2])[0], notes(at.files()[-1])[0]
        assert last["missed"] == 1 + 2 and last["stopped"] == first["stopped"]


def test_a_write_that_fails_once_leaves_a_last_line_that_says_error(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        ask(at, 1, caller="b")
        recorder = at.trail._groups[at.key("caller", "a")].recorder
        whole = recorder._file

        class Once(NoRoom):
            def write(self, data) -> int:
                recorder._file = whole
                raise OSError(5, "Input/output error")

        recorder._file = Once()
        ask(at, 2, caller="a")
        assert ends(at) == ["error", "close"] and at.told == ["write_failed"]


def test_a_loss_that_waits_for_a_recording_waits_for_one_that_can_be_written(tmp_path):
    with desk(tmp_path) as at:
        wait_until(lambda: (tmp_path / "salt").exists(), what="the salt")
        at.trail._untold[at.key("caller", "a")] = {"client"}
        (tmp_path / "sessions").write_text("a file")
        ask(at, 1, caller="a")
        assert at.told == ["write_failed"]
        (tmp_path / "sessions").unlink()
        at.mono.value += 60
        ask(at, 2, caller="a")
        assert at.said() == [[NOTE, ("other", "client", "lost"), ping(2), pong(2)]]


def test_a_worker_that_was_left_behind_writes_no_note(tmp_path, monkeypatch):
    gate, entered = threading.Event(), threading.Event()

    class Slow(Recorder):
        def message(self, side, message, **options) -> None:
            if message.get("id") == 2:
                entered.set()
                assert gate.wait(60)
                self._failed = True
            super().message(side, message, **options)

    monkeypatch.setattr(http_trail, "Recorder", Slow)
    with desk(tmp_path, finish=0.05) as at:
        ask(at, 1, caller="a")
        ask(at, 1, caller="b")
        before = at.files()
        at.ask(message(2), answer(2), caller="a")
        assert entered.wait(60)
        at.trail.close()
        gate.set()
        at.trail._worker.join(60)
        assert at.files() == before and at.told == []


# No file can be opened


class Files(Recorder):
    """While `none` is set, too many files are open for one more."""

    none, tried = False, 0

    def _open(self, directory) -> None:
        Files.tried += 1
        if Files.none:
            raise OSError(errno.EMFILE, "Too many open files")
        super()._open(directory)


@pytest.fixture
def files(monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", Files)
    monkeypatch.setattr(Files, "none", False)
    monkeypatch.setattr(Files, "tried", 0)
    return Files


def test_without_a_file_only_that_recording_is_left_out(tmp_path, files):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        files.none = True
        for later in (0, 3599, 1):
            at.mono.value += later
            for caller in ("b", "c"):
                ask(at, 1, 2, caller=caller)
            assert at.told == ["files_full"] * (1 if later != 1 else 2)
        ask(at, 2, session="s")
        ask(at, 2, caller="d")
        files.none = False
        ask(at, 3, caller="b")  # there is no wait, since nothing has stopped
        assert at.trail._stop is None and len(at.told) == 2
        assert at.said() == [[ping(1), pong(1)], [ping(3), pong(3)]]
        assert ends(at) == ["close"] * 2


def test_an_open_recording_goes_on_while_another_gets_no_file(tmp_path, files):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        files.none = True
        ask(at, 1, caller="b")
        ask(at, 2, caller="a")
        assert at.told == ["files_full"]
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


def test_no_file_during_a_stop_is_a_try_that_waits_for_the_next(tmp_path, files):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        stop(at, "budget_spent")
        ask(at, 2, caller="a")
        mend(at)
        files.none = True
        at.mono.value += 60
        ask(at, *range(20), caller="a")
        assert files.tried == 2 and at.told == ["budget_spent", "files_full"]
        files.none = False
        ask(at, 3, caller="a")
        at.mono.value += 60
        ask(at, 4, caller="a")
        assert at.told == ["budget_spent", "files_full", "recording_on"]
        assert notes(at.files()[1])[0]["missed"] == 1 + 20 + 1


# Two reasons


def test_another_reason_during_a_stop_is_said_and_is_the_same_stop(tmp_path):
    with desk(tmp_path, {"max_total_bytes": 40 * MIB}) as at:
        ask(at, 1, caller="a")
        stop(at, "disk_low")
        ask(at, 2, caller="a")
        at.disk.free, at.disk.files = ENOUGH, 40 * MIB
        for _ in range(3):
            at.mono.value += 60
            ask(at, 3, caller="a")
        assert at.told == ["disk_low", "budget_spent"]
        at.disk.files = 0
        at.mono.value += 60
        ask(at, 4, caller="a")
        assert at.told == ["disk_low", "budget_spent", "recording_on"]
        (note,) = notes(at.files()[1])
        assert note["missed"] == 4 and note["stopped"] == at.files()[0][-2]["t"]


# Who removes recordings


def test_a_recording_that_has_ended_can_be_removed_while_the_proxy_runs(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, session="s")
        at.ask(b"", method="DELETE", session="s")
        ask(at, 1, caller="a")
        (ended,) = [events for events in at.files() if events[-1]["kind"] == "session_end"]
        (tmp_path / "sessions" / f"{ended[0]['session']}.jsonl").unlink()
        ask(at, 2, caller="a")
        ask(at, 2, session="s")
        assert at.told == [] and at.trail.failures == 0
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)], [ping(2), pong(2)]]


def test_one_that_is_open_is_gone_with_what_it_would_have_got_and_the_rest_goes_on(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        ask(at, 1, caller="b")
        path = at.trail._groups[at.key("caller", "a")].recorder.path
        path.unlink()
        ask(at, 2, caller="a")
        ask(at, 2, caller="b")
        assert at.told == [] and at.trail.failures == 0 and not path.exists()
        at.mono.value += 1801
        wait_until(lambda: not at.trail._groups, what="the end of both")
        ask(at, 3, caller="a")
        ask(at, 3, caller="b")
        whole = [ping(1), pong(1), ping(2), pong(2)]
        assert at.said()[0] == whole and at.said()[1:] == [[ping(3), pong(3)]] * 2
        assert at.told == []


def test_the_whole_folder_can_be_removed_too(tmp_path):
    with desk(tmp_path) as at:
        ask(at, 1, session="s")
        at.ask(b"", method="DELETE", session="s")
        at.settle()
        (path,) = (tmp_path / "sessions").iterdir()
        path.unlink()
        path.parent.rmdir()
        ask(at, 2, caller="a")
        assert at.said() == [[ping(2), pong(2)]] and at.told == []


def test_the_time_of_a_stop_is_the_time_it_happened(tmp_path):
    """And not the time at which the request that met it had come."""
    with desk(tmp_path) as at:
        ask(at, 1, caller="a")
        late = at.begin(message(2), caller="a")
        at.clock.now = START + timedelta(hours=1)
        stop(at, "disk_low")
        late.answered(200, "json")
        late.ended(whole=False)
        at.settle()
        at.clock.now = START + timedelta(hours=2)
        mend(at)
        at.mono.value += 5
        ask(at, 3, caller="a")
        first, second = recordings(tmp_path)
        assert first[-2]["t"].startswith("2026-03-04T06:06:07.")
        assert notes(second)[0]["stopped"] == first[-2]["t"]
        assert second[0]["t"].startswith("2026-03-04T07:06:07.")
