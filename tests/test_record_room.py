"""What the HTTP proxy tells a recording about itself: that recording stopped and went on, and how
much room there is for more of it."""

import errno
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone

import pytest
from recording import SALT, Session

from vetlayer.index import open_index, reindex
from vetlayer.record import Recorder

PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
WHEN = datetime(2026, 3, 4, 7, 6, 7, 89_999, tzinfo=timezone(timedelta(hours=2)))


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path, transport="http")


def notes(session) -> list[dict]:
    return [
        {key: value for key, value in event.items() if key not in ("t", "session", "seq", "kind")}
        for event in session.of_kind("note")
    ]


# The notes


class Number(int):
    pass


class Date(datetime):
    pass


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"stopped": WHEN},
        {"missed": 3},
        {"stopped": None, "missed": 3},
        *[{"stopped": WHEN, "missed": n} for n in (True, 3.0, "3", -1, Number(3), None, [3])],
        *[
            {"stopped": when, "missed": 3}
            for when in ("2026-03-04T05:06:07.000Z", "zq-planted", 5, Date(2026, 3, 4), [WHEN])
        ],
    ],
)
def test_a_start_without_a_time_and_a_number_of_its_own_is_not_written(session, more):
    session.recorder.note("recording_started_again", **more)
    assert notes(session) == [] and session.recorder.dropped == 1


@pytest.mark.parametrize("what", ["upstream_stdin_closed", "recording_stopped", "zq-planted", None])
@pytest.mark.parametrize("more", [{"stopped": WHEN}, {"missed": 0}, {"stopped": WHEN, "missed": 0}])
def test_no_other_note_takes_them(session, what, more):
    session.recorder.note(what, **more)
    assert notes(session) == [] and session.recorder.dropped == 1


def test_a_stop_and_a_start_are_written_with_what_the_proxy_knows(session):
    session.recorder.note("recording_stopped")
    session.recorder.note("recording_started_again", stopped=WHEN, missed=0)
    session.recorder.note("recording_started_again", stopped=WHEN.replace(tzinfo=None), missed=7)
    again = {"what": "recording_started_again"}
    assert notes(session) == [
        {"what": "recording_stopped"},
        again | {"stopped": "2026-03-04T05:06:07.089Z", "missed": 0},
        again | {"stopped": "2026-03-04T07:06:07.089Z", "missed": 7},
    ]


def test_the_index_skips_no_line_for_them(tmp_path, session):
    session.recorder.note("recording_started_again", stopped=datetime.now(UTC), missed=2)
    session.list_tools()
    session.result(session.call("get_bike", {}), {"content": []})
    session.recorder.note("recording_stopped")
    session.close()
    done = reindex(tmp_path)
    assert (done.sessions, done.files_skipped, done.lines_skipped, done.calls) == (1, 0, 0, 1)
    with closing(open_index(tmp_path / "index.db")) as connection:
        assert connection.execute("SELECT end_reason FROM sessions").fetchall()[0][0] == "close"


# The room


class Room:
    """Answers how much room there is; `asked` has the sizes."""

    def __init__(self, room: float = float("inf")) -> None:
        self.room, self.asked = room, []

    def __call__(self, size: int) -> bool:
        self.asked.append(size)
        return size <= self.room


def test_every_line_but_a_note_and_the_closing_one_is_asked_for_with_its_size(tmp_path):
    room = Room()
    session = Session(tmp_path, room=room)
    session.client(PING)
    session.recorder.lost("server")
    asked = [len(line) + 1 for line in session.raw().splitlines()]
    session.recorder.note("recording_stopped")
    session.close()
    assert room.asked == asked and len(asked) == 3
    assert session.recorder.no_room is False


def test_after_a_line_that_has_no_room_only_notes_and_the_closing_event_are_written(tmp_path):
    room = Room()
    session = Session(tmp_path, room=room)
    session.client(PING)
    assert session.recorder.no_room is False
    room.room = 0
    session.client(PING | {"id": 2})
    assert session.recorder.no_room is True
    asked = len(room.asked)
    room.room = float("inf")
    session.client([PING | {"id": 3}, PING | {"id": 4}])
    session.recorder.lost("client")
    session.recorder.note("recording_stopped")
    session.close()
    assert len(room.asked) == asked  # it is not asked again
    kinds = [event["kind"] for event in session.events()]
    assert kinds == ["session_start", "request", "note", "session_end"]
    assert session.last()["dropped"] == 4 and session.last()["seq"] == 3


def test_a_line_that_has_no_room_does_not_make_the_file_full(tmp_path):
    session = Session(tmp_path, room=(room := Room()), max_file_bytes=900)
    room.room = 0
    for number in range(20):
        session.client(PING | {"id": number})
    assert (session.recorder.full, session.recorder.no_room) == (False, True)


def test_a_room_that_raises_counts_what_it_was_asked_for_as_dropped(tmp_path):
    def broken(size: int) -> bool:
        raise RuntimeError("zq")

    session = Session(tmp_path, room=broken)
    session.client(PING)
    session.close()
    assert [event["kind"] for event in session.events()] == ["session_end"]
    assert session.last()["dropped"] == 2


@pytest.mark.parametrize(
    ("number", "out"), [(errno.EMFILE, True), (errno.ENFILE, True), (errno.ENOSPC, False)]
)
def test_a_recorder_that_got_no_file_says_whether_too_many_are_open(tmp_path, number, out):
    class Without(Recorder):
        def _open(self, directory) -> None:
            raise OSError(number, "zq-planted")

    recorder = Without(tmp_path, salt=SALT)
    assert (recorder.failed, recorder.out_of_files) == (True, out)
    with pytest.raises(AttributeError):
        recorder.out_of_files = True
    assert Recorder(tmp_path, salt=SALT).out_of_files is False


def test_written_is_the_size_of_the_file(tmp_path):
    session = Session(tmp_path, max_file_bytes=2000)
    for number in range(40):
        assert session.recorder.written == session.recorder.path.stat().st_size
        session.client(PING | {"id": number})
    session.close()
    assert session.recorder.written == session.recorder.path.stat().st_size
    (tmp_path / "file").write_text("")
    assert Recorder(tmp_path / "file", salt=SALT).written == 0
