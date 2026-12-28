"""What the recorder has for the HTTP proxy: a recording that callers share, a way to see that
a file is full, and a body whose line breaks mean nothing."""

import pytest
from recording import SALT, Session

from vetlayer.record import AMBIGUOUS, BLANK, Recorder, parse_message

PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def test_a_shared_recording_says_so_at_its_start_and_any_other_has_no_such_key(tmp_path):
    shared = Session(tmp_path, transport="http", shared=True).events()[0]
    assert (shared["transport"], shared["shared"]) == ("http", True)
    for options in ({}, {"shared": False}, {"transport": "http"}):
        assert "shared" not in Session(tmp_path, **options).events()[0]


@pytest.mark.parametrize("value", [1, "yes", None, []])
def test_only_true_is_shared(tmp_path, value):
    assert "shared" not in Session(tmp_path, shared=value).events()[0]


def test_a_recording_is_full_once_its_file_reached_the_cap(tmp_path):
    session = Session(tmp_path, max_file_bytes=2000)
    seen = []
    while not session.of_kind("truncated"):
        seen.append(session.recorder.full)
        session.client(PING)
        assert len(seen) < 100
    assert set(seen) == {False}
    assert session.recorder.full is True
    session.close()
    assert session.recorder.full is True


def test_full_cannot_be_set(tmp_path):
    with pytest.raises(AttributeError):
        Session(tmp_path).recorder.full = True


def test_a_recording_that_cannot_be_written_is_not_full(tmp_path):
    (tmp_path / "file").write_text("")
    recorder = Recorder(tmp_path / "file", salt=SALT)
    recorder.message("client", PING)
    assert recorder.dropped and recorder.full is False


class NoRoom:
    """A file that takes nothing more, as on a full disk."""

    def write(self, data) -> int:
        raise OSError(28, "No space left on device")

    def close(self) -> None:
        pass


def test_a_recorder_says_that_a_write_failed(tmp_path):
    session = Session(tmp_path)
    session.client(PING)
    assert session.recorder.failed is False
    session.recorder._file.close()
    session.recorder._file = NoRoom()
    session.client(PING)
    assert session.recorder.failed is True
    with pytest.raises(AttributeError):
        session.recorder.failed = False


def test_a_recorder_without_a_file_says_so_at_once(tmp_path):
    (tmp_path / "file").write_text("")
    assert Recorder(tmp_path / "file", salt=SALT).failed is True


SPREAD = [
    '{\n  "jsonrpc": "2.0",\n  "id": 1,\n  "method": "ping"\n}',
    '{\r\n"jsonrpc":"2.0",\r\n"id":1,"method":"ping"}\r\n',
    '\n{"jsonrpc":"2.0",\r"id":1,"method":"ping"}\n\n',
]


@pytest.mark.parametrize("text", SPREAD)
def test_a_body_may_have_line_breaks_between_its_tokens_and_a_line_may_not(text):
    for form in (text, text.encode()):
        assert parse_message(form, line=False) == PING
        assert parse_message(form) is AMBIGUOUS
        assert parse_message(form, line=True) is AMBIGUOUS


@pytest.mark.parametrize(
    "text",
    [
        '{"a":1}\n{"b":2}',
        '{"a":"x\ny"}',
        '{"a":1,\n"a":2}',
        '{"a":\nNaN}',
        '\ufeff{"a":1}',
        '{"a":\n"\\ud800"}',
        "\n",
        b"\n\xff",
    ],
)
def test_the_rest_of_the_rules_hold_for_a_body(text):
    assert parse_message(text, line=False) is (BLANK if text == "\n" else AMBIGUOUS)
