"""The constructor, the transport choice, failed writes, the clocks and the descriptor."""

import pytest
from recording import Session

from vetlayer.record import Allowlist


def allow(tmp_path, *entries):
    return Session(tmp_path, Allowlist.parse(list(entries)))


@pytest.fixture
def session_(tmp_path):
    return Session(tmp_path)


@pytest.mark.parametrize("name", ["a\x00b", "\x00", "x" * 5000])
def test_the_constructor_does_not_raise_for_an_unusable_path(tmp_path, name):
    from recording import SALT

    from vetlayer.record import Recorder

    recorder = Recorder(tmp_path / name, salt=SALT)
    recorder.message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert recorder.close() is None
    assert recorder.dropped >= 2


def test_a_short_salt_is_still_a_caller_error(tmp_path):
    from vetlayer.record import Recorder

    with pytest.raises(ValueError):
        Recorder(tmp_path / "a\x00b", salt=b"short")


class HalfWrite:
    """A file that writes half of each line and then fails, once."""

    def __init__(self, real):
        self.real = real
        self.failed = False

    def write(self, data):
        if not self.failed:
            self.failed = True
            self.real.write(bytes(data)[: len(data) // 2])
            raise OSError("disk went away")
        return self.real.write(data)

    def close(self):
        self.real.close()


def test_a_torn_line_stands_alone_and_the_last_line_is_session_end(session_):
    import json

    session_.recorder._file = HalfWrite(session_.recorder._file)
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session_.close()
    lines = session_.raw().decode().splitlines()
    bad = []
    for line in lines:
        try:
            json.loads(line)
        except ValueError:
            bad.append(line)
    assert len(bad) == 1
    assert json.loads(lines[-1])["kind"] == "session_end"
    assert lines[-2] == bad[0]


def test_a_clock_that_raises_gives_a_null_time_and_no_dropped_event(session_):
    def broken():
        raise RuntimeError("no clock")

    session_.recorder._clock = broken
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.recorder._clock = lambda: "not a time"
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session_.close()
    events = session_.events()
    assert [e["t"] for e in events[1:3]] == [None, None]
    assert [e["kind"] for e in events] == ["session_start", "request", "request", "session_end"]
    assert session_.recorder.dropped == 0
    assert events[-1]["t"] is None


def test_time_recovers_after_a_clock_failure(session_):
    good = session_.recorder._clock
    session_.recorder._clock = lambda: 1 / 0
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.recorder._clock = good
    session_.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    stamps = [e["t"] for e in session_.events()]
    assert stamps[2] is not None and stamps[1] is None


def test_a_monotonic_clock_that_raises_only_loses_ms(session_):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})

    def broken():
        raise RuntimeError("no clock")

    session_.recorder._monotonic = broken
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    response = session_.of_kind("response")[-1]
    assert response["method"] == "ping" and "ms" not in response


def test_a_failing_fdopen_closes_the_descriptor(tmp_path, monkeypatch):
    import os

    from recording import SALT

    from vetlayer.record import Recorder

    opened, closed = [], []
    real_open, real_close = os.open, os.close

    def open_(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.append(descriptor)
        return descriptor

    def close_(descriptor):
        closed.append(descriptor)
        return real_close(descriptor)

    def fdopen(*args, **kwargs):
        raise OSError("no file object")

    monkeypatch.setattr(os, "open", open_)
    monkeypatch.setattr(os, "close", close_)
    monkeypatch.setattr(os, "fdopen", fdopen)
    recorder = Recorder(tmp_path, salt=SALT)
    recorder.message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    recorder.close()
    session_files = [d for d in opened if d in closed]
    assert session_files and set(opened) <= set(closed)


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_the_transport_is_written(tmp_path, transport):
    session = Session(tmp_path, transport=transport)
    assert session.events()[0]["transport"] == transport


def test_the_default_transport_is_stdio(session_):
    assert session_.events()[0]["transport"] == "stdio"


@pytest.mark.parametrize("transport", ["sse", "STDIO", "", None, 5, "stdio\n"])
def test_any_other_transport_is_refused(tmp_path, transport):
    from recording import SALT

    from vetlayer.record import Recorder

    with pytest.raises(ValueError):
        Recorder(tmp_path, salt=SALT, transport=transport)
    assert not (tmp_path / "sessions").exists()
