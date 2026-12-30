"""What the HTTP proxy asks of the recorder when a guarded call has to be recorded before it goes
on: whether the request itself is in the file, whole and with its word, and whether the file is on
the disk. What the recorder cannot do, it says."""

import errno
import os
import shutil

import pytest
from recording import Session, tool

from vetlayer import record
from vetlayer.record import MAX_LINE_BYTES, Allowlist

CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
}


def made(directory, **options) -> Session:
    options = {"token_param": "confirm_token", "guarded_tools": ["delete_ticket"], **options}
    return Session(directory, options.pop("allowlist", None), **options)


def tell(session: Session, message: object = CALL, guard: str | None = "confirmed") -> tuple:
    """Record a call that has to be written whole; what the recorder says of it."""
    session.recorder.message("client", message, guard=guard, lose_word=False, whole=True)
    return session.recorder.request_written, session.recorder.word_missing


def words(session: Session) -> list:
    return [event["guard"] for event in session.events()[1:] if "guard" in event]


# What is not the request with its word


class _Refuses:
    """A file that takes `takes` bytes and then no more."""

    def __init__(self, file, takes: int = 0) -> None:
        self.file, self.takes = file, takes

    def write(self, data) -> int:
        if not self.takes:
            raise OSError(errno.ENOSPC, "zq")
        count = self.file.write(bytes(data[: self.takes]))
        self.takes = 0
        return count

    def __getattr__(self, name):
        return getattr(self.file, name)


@pytest.mark.parametrize("takes", [0, 20])
def test_a_write_that_fails_is_no_request_in_the_file(tmp_path, takes):
    session = made(tmp_path)
    session.recorder._file = _Refuses(session.recorder._file, takes)
    assert tell(session) == (False, True)
    assert session.recorder.failed


def test_what_was_said_of_the_message_before_is_not_said_of_one_that_fails(tmp_path):
    session = made(tmp_path)
    assert tell(session) == (True, False)
    session.recorder._file = _Refuses(session.recorder._file)
    assert tell(session)[0] is False
    session.recorder.close()
    session.recorder.message("client", CALL, guard="confirmed", whole=True)
    assert session.recorder.request_written is False


def test_a_full_file_and_a_spent_room_are_no_request_in_the_file(tmp_path):
    full = made(tmp_path / "full", max_file_bytes=1500)
    while not full.recorder.full:
        full.client({"jsonrpc": "2.0", "id": 5, "method": "ping"})
    assert tell(full) == (False, True)
    spent = made(tmp_path / "spent", room=lambda size: size < 200)
    assert tell(spent) == (False, True)
    assert spent.recorder.no_room


def test_the_message_that_fills_the_file_is_not_in_it(tmp_path):
    session = made(tmp_path)
    session.recorder._max_file_bytes = session.recorder.written + 520
    assert tell(session) == (False, True)
    assert session.recorder.full and words(session) == []


def test_an_event_over_the_line_cap_is_not_written_with_a_part_missing(tmp_path):
    """Without `whole` it is written with a marker in place of the arguments, as before."""
    names = [f"note_{number}" for number in range(50)]
    arguments = {name: "\u00e9" * 256 for name in names}  # six characters each in the file
    message = {**CALL, "params": {"name": "delete_ticket", "arguments": arguments}}
    keep = Allowlist.parse([f"delete_ticket:args.{name}" for name in names])
    session = made(tmp_path, allowlist=keep)
    session.list_tools([tool("delete_ticket", names)])
    assert tell(session, message) == (False, True)
    assert words(session) == [] and not session.recorder.failed and not session.recorder.full
    session.recorder.message("client", message, guard="confirmed", lose_word=False)
    assert session.last()["args"] == record.TOO_LARGE and words(session) == ["confirmed"]
    assert session.recorder.request_written is False
    assert max(map(len, session.raw().splitlines())) <= MAX_LINE_BYTES


@pytest.mark.parametrize(
    "message",
    [
        {**CALL, "id": -1},
        {**CALL, "zq": 1},
        {**CALL, "params": {**CALL["params"], "Arguments": {}}},
        {name: value for name, value in CALL.items() if name != "id"},
        "zq",
        record.AMBIGUOUS,
    ],
)
def test_what_is_no_plain_request_is_not_written_with_the_word(tmp_path, message):
    session = made(tmp_path)
    assert tell(session, message) == (False, True)
    assert words(session) == []


def test_a_fault_in_the_recorder_is_no_request_in_the_file(tmp_path, monkeypatch):
    session = made(tmp_path)
    tell(session)

    def boom(*args):
        raise RuntimeError("zq")

    monkeypatch.setattr(record.Recorder, "_classify", boom)
    assert tell(session)[0] is False


def test_a_call_without_a_word_and_a_batch_say_nothing_of_a_request(tmp_path):
    session = made(tmp_path)
    assert tell(session, guard=None)[0] is False
    assert tell(session, [CALL])[0] is False


# The flush


def test_a_flush_that_fails_counts_as_a_failed_write(tmp_path, monkeypatch):
    session = made(tmp_path)
    tell(session)

    def fails(descriptor):
        raise OSError(errno.EIO, "zq")

    monkeypatch.setattr(os, "fsync", fails)
    assert session.recorder.flush() is False
    assert session.recorder.failed
    monkeypatch.undo()
    assert session.recorder.flush() is False, "what failed once is not known to be on the disk"
    session.close()
    assert session.last()["kind"] == "session_end"


def test_a_file_that_is_not_there_or_was_removed_is_not_on_the_disk(tmp_path):
    """A removed file is no fault of the disk: `removed` says it, and `failed` does not."""
    removed = made(tmp_path / "removed")
    tell(removed)
    removed.recorder.path.unlink()
    assert not removed.recorder.removed
    assert removed.recorder.flush() is False
    assert removed.recorder.removed and not removed.recorder.failed
    removed.close()
    (tmp_path / "file").write_text("")
    none = made(tmp_path / "file").recorder
    assert none.flush() is False and none.failed and not none.removed
    closed = made(tmp_path / "closed")
    closed.close()
    assert closed.recorder.flush() is False


def test_a_file_that_was_moved_or_replaced_is_no_recording_any_more(tmp_path):
    """What is written then is where no report looks. A folder that is reached through a symbolic
    link is the same folder."""
    for how in ("moved", "replaced", "a link", "folder moved", "folder removed"):
        session = made(tmp_path / how)
        tell(session)
        path = session.recorder.path
        if how == "moved":
            path.rename(tmp_path / how / "old.jsonl")
        if how == "replaced":
            (tmp_path / how / "new.jsonl").write_bytes(path.read_bytes())
            (tmp_path / how / "new.jsonl").replace(path)
        if how == "a link":  # the report reads no link
            path.rename(tmp_path / how / "old.jsonl")
            path.symlink_to(tmp_path / how / "old.jsonl")
        if how == "folder moved":
            path.parent.rename(tmp_path / how / "old")
        if how == "folder removed":
            shutil.rmtree(path.parent)
        assert session.recorder.flush() is False, how
        assert session.recorder.removed and not session.recorder.failed, how
        session.recorder.close()
    (tmp_path / "real").mkdir()
    (tmp_path / "linked").symlink_to(tmp_path / "real")
    linked = made(tmp_path / "linked")
    tell(linked)
    assert linked.recorder.flush() is True and not linked.recorder.removed


@pytest.mark.parametrize("left", [0, 1, 0.5, -1])
def test_a_file_that_was_emptied_or_cut_short_is_no_recording_any_more(tmp_path, left):
    """It has its name and is the same file, as after `: > file` or a tool that copies a log and
    empties it, but what was written is not in it. What is written later does not mend it."""
    session = made(tmp_path)
    session.list_tools()
    assert session.recorder.flush() is True
    path = session.recorder.path
    size = path.stat().st_size
    os.truncate(path, {0.5: size // 2, -1: size - 1}.get(left, left))
    tell(session)
    assert session.recorder.flush() is False
    assert session.recorder.removed and not session.recorder.failed
    session.recorder.close()


@pytest.mark.parametrize("more", [b"\n", b"{}\n", b"\0" * 5000])
def test_a_file_that_somebody_added_to_is_no_recording_any_more(tmp_path, more):
    """Somebody else writes in it, so what it says is not all the proxy's."""
    session = made(tmp_path)
    session.list_tools()
    assert session.recorder.flush() is True
    with session.recorder.path.open("ab") as file:
        file.write(more)
    tell(session)
    assert session.recorder.flush() is False
    assert session.recorder.removed and not session.recorder.failed
    session.recorder.close()


def test_a_file_that_was_filled_up_to_the_same_size_is_not_noticed(tmp_path):
    """The limit that the docs name: only the size is looked at, not what is in the file."""
    session = made(tmp_path)
    tell(session)
    path = session.recorder.path
    path.write_bytes(b"\n" * path.stat().st_size)
    assert session.recorder.flush() is True and not session.recorder.removed


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any directory")
def test_a_file_that_cannot_be_looked_for_counts_as_a_failed_write(tmp_path):
    session = made(tmp_path)
    tell(session)
    session.recorder.path.parent.chmod(0o600)
    try:
        assert session.recorder.flush() is False
        assert session.recorder.failed and not session.recorder.removed
    finally:
        session.recorder.path.parent.chmod(0o700)


# What is


@pytest.mark.parametrize("word", ["held", "confirmed", "refused"])
def test_a_request_that_is_written_whole_with_its_word(tmp_path, word):
    session = made(tmp_path)
    assert tell(session, guard=word) == (True, False)
    assert session.last()["kind"] == "request" and session.last()["guard"] == word


def test_a_flush_is_an_fsync_of_the_file_of_the_session(tmp_path, monkeypatch):
    session, seen, real = made(tmp_path), [], os.fsync

    def noted(descriptor):
        seen.append(os.fstat(descriptor).st_ino)
        real(descriptor)

    monkeypatch.setattr(os, "fsync", noted)
    tell(session)
    assert seen == []
    assert session.recorder.flush() is True
    assert seen == [session.recorder.path.stat().st_ino] and not session.recorder.failed


def test_the_file_is_the_same_with_and_without_asking_for_the_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "_ulid", lambda milliseconds: "0" * 26)
    raw = []
    for whole in (True, False):
        session = made(tmp_path / str(whole))
        session.list_tools()
        session.recorder.message("client", {**CALL, "id": 3}, guard="confirmed", whole=whole)
        session.close()
        raw.append(session.raw())
    assert raw[0] == raw[1]
