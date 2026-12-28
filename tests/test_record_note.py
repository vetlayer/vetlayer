"""`Recorder.note`: one event of the recorder's own, from a fixed set of strings."""

from recording import Session
from test_record_failures import FullDisk

from vetlayer import record


def test_the_set_of_notes_is_fixed():
    words = {"upstream_stdin_closed", "recording_stopped", "recording_started_again"}
    assert record.NOTES == frozenset(words)


def test_a_note_is_one_exact_line(tmp_path):
    session = Session(tmp_path)
    session.recorder.note("upstream_stdin_closed")
    line = session.raw().decode().splitlines()[-1]
    event = session.last()
    start = session.events()[0]
    assert event["t"] > start["t"] and event["t"].startswith("2026-03-04T05:06:07.")
    sid = session.recorder.session_id
    seq = start["seq"] + 1
    assert line == (
        f'{{"t":"{event["t"]}","session":"{sid}","seq":{seq},'
        '"kind":"note","what":"upstream_stdin_closed"}'
    )
    assert set(event) == {"t", "session", "seq", "kind", "what"}
    assert event["kind"] == "note" and event["what"] == "upstream_stdin_closed"
    assert event["seq"] == session.events()[-2]["seq"] + 1


def test_a_note_that_is_not_in_the_set_is_counted_and_not_written(tmp_path):
    session = Session(tmp_path)
    before = session.recorder.dropped
    for what in ("upstream_stdin_closed ", "other", "", None, 3, b"x", ["upstream_stdin_closed"]):
        session.recorder.note(what)  # type: ignore[arg-type]
    session.recorder.note("x" * (10 * 1024 * 1024))
    assert session.recorder.dropped == before + 8
    assert [e["kind"] for e in session.events()] == ["session_start"]
    assert b"xxxx" not in session.raw()


def test_a_note_after_close_is_ignored(tmp_path):
    session = Session(tmp_path)
    session.close()
    count = len(session.events())
    session.recorder.note("upstream_stdin_closed")
    assert len(session.events()) == count


def test_a_note_after_a_write_failure_is_counted_and_never_raises(tmp_path):
    session = Session(tmp_path)
    disk = session.recorder._file = FullDisk()
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    writes = disk.writes
    dropped = session.recorder.dropped
    session.recorder.note("upstream_stdin_closed")
    assert disk.writes == writes
    assert session.recorder.dropped == dropped + 1


def test_a_note_respects_the_file_cap(tmp_path):
    session = Session(tmp_path, max_file_bytes=1000)
    for _ in range(50):
        session.recorder.note("upstream_stdin_closed")
    assert len(session.raw()) <= 1000
    assert session.of_kind("truncated")
