"""The recorder never raises, never prints, and bounds what it writes."""

import errno
import json
import os
import sys

import pytest
from recording import Session, tool

from vetlayer.record import Allowlist, Recorder

POSIX = sys.platform != "win32"


def deep(levels):
    value = []
    for _ in range(levels):
        value = [value]
    return value


def deep_object(levels):
    value = {}
    for _ in range(levels):
        value = {"k": value}
    return value


BIG = "x" * 10_000_000
NAN = float("nan")

FUZZ = [
    None,
    True,
    5,
    1.5,
    NAN,
    "",
    "text",
    BIG,
    b"bytes",
    object(),
    (1, 2),
    {1, 2},
    [],
    [[]],
    [None, 5, "x", {}],
    deep(10_000),
    {},
    {1: 2},
    {None: 1},
    {"jsonrpc": "2.0"},
    {"jsonrpc": "2.0", "method": BIG, "id": 1},
    {"jsonrpc": "2.0", "method": "tools/call", "id": BIG, "params": {"name": BIG}},
    {"jsonrpc": "2.0", "method": "tools/call", "id": deep(10_000), "params": {"name": "get_bike"}},
    {"jsonrpc": "2.0", "method": "tools/call", "id": 1, "params": 5},
    {"jsonrpc": "2.0", "method": "tools/call", "id": 1, "params": {"name": "get_bike"}},
    {"jsonrpc": "2.0", "method": "tools/call", "id": 1, "params": {"name": [], "arguments": []}},
    {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {"name": "get_bike", "arguments": {"bike_id": deep(10_000), "x": BIG}},
    },
    {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {"name": "get_bike", "arguments": {"bike_id": deep_object(10_000)}},
    },
    {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {"name": "get_bike", "arguments": {1: 2, None: 3, "bike_id": NAN}},
    },
    {"jsonrpc": "2.0", "method": "initialize", "id": 1, "params": {"capabilities": {1: 2}}},
    {"jsonrpc": "2.0", "method": "initialize", "id": 1, "params": {"clientInfo": deep(10_000)}},
    {"jsonrpc": "2.0", "id": 1, "result": deep(10_000)},
    {"jsonrpc": "2.0", "id": 1, "result": {"content": deep(10_000), "structuredContent": BIG}},
    {"jsonrpc": "2.0", "id": 1, "result": {"content": [deep(10_000), None, 5, {"type": BIG}]}},
    {"jsonrpc": "2.0", "id": 1, "error": deep_object(10_000)},
    {"jsonrpc": "2.0", "id": 1, "error": {"code": NAN, "message": BIG}},
    {"jsonrpc": "2.0", "id": 1, "error": {"code": 10**400, "message": "\ud800"}},
    {"jsonrpc": "2.0", "id": "\ud800", "result": {"tools": "nope"}},
    {"jsonrpc": "2.0", "id": 1, "result": {"tools": [deep_object(10_000), None, 5, "x"]}},
    {"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": BIG, "inputSchema": {}}]}},
    {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"tools": [{"name": "t", "inputSchema": {"properties": deep_object(10_000)}}]},
    },
    {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"tools": [{"name": "t", "inputSchema": {"properties": {1: 2, None: 3}}}]},
    },
]


@pytest.mark.parametrize("sender", ["client", "server", "nobody", None, 5])
def test_message_never_raises_whatever_it_is_given(tmp_path, capsys, sender):
    session = Session(
        tmp_path, Allowlist.parse(["*:args.bike_id", "*:error.message", "*:result.a"])
    )
    session.list_tools()
    for message in FUZZ:
        assert session.recorder.message(sender, message) is None
        session.recorder.message(sender, [message, message])
    session.list_tools()
    assert session.recorder.close() is None
    assert session.recorder.close("error") is None
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    for line in session.raw().decode("ascii").splitlines():
        json.loads(line)


def test_unwritable_after_the_handle_is_closed(tmp_path, capsys):
    session = Session(tmp_path)
    session.recorder._file.close()
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert session.recorder.close() is None
    assert session.recorder.dropped >= 2
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    assert [e["kind"] for e in session.events()] == ["session_start"]


class FullDisk:
    """A file whose writes fail, counting the attempts."""

    def __init__(self, fail_from=0):
        self.writes = 0
        self.fail_from = fail_from
        self.closed = False
        self.good = []

    def write(self, data):
        self.writes += 1
        if self.writes > self.fail_from:
            raise OSError(errno.ENOSPC, "No space left on device")
        self.good.append(bytes(data))
        return len(data)

    def close(self):
        self.closed = True


def test_after_the_first_failed_write_no_more_writes_are_tried(tmp_path, capsys):
    session = Session(tmp_path)
    disk = session.recorder._file = FullDisk()
    for number in range(5):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    assert disk.writes == 1
    session.close()
    assert disk.writes == 2  # the close is still tried once
    assert session.recorder.dropped == 6
    assert capsys.readouterr().out == ""


def test_a_successful_close_after_a_failure_is_written(tmp_path):
    session = Session(tmp_path)
    real = session.recorder._file
    disk = session.recorder._file = FullDisk()
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.recorder._file = real
    session.close()
    last = session.last()
    assert last["kind"] == "session_end" and last["dropped"] == 1
    assert disk.writes == 1


@pytest.mark.skipif(not POSIX or os.geteuid() == 0, reason="needs POSIX modes and no root")
def test_a_directory_that_cannot_be_written_does_not_raise(tmp_path, capsys):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    try:
        session = Session(locked / "vl")
        session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert session.recorder.close() is None
        assert session.recorder.dropped >= 2
        assert not session.recorder.path.exists()
        assert capsys.readouterr().err == ""
    finally:
        locked.chmod(0o700)


@pytest.mark.skipif(not POSIX or os.geteuid() == 0, reason="needs POSIX modes and no root")
def test_a_read_only_sessions_directory_does_not_raise(tmp_path):
    (tmp_path / "sessions").mkdir(mode=0o500)
    try:
        session = Session(tmp_path)
        session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        session.close()
        assert session.recorder.dropped >= 2
    finally:
        (tmp_path / "sessions").chmod(0o700)


def test_a_file_where_the_directory_should_be_does_not_raise(tmp_path):
    (tmp_path / "vl").write_text("a file")
    session = Session(tmp_path / "vl")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.close()
    assert session.recorder.dropped >= 2


def test_a_clock_that_raises_costs_the_event_only(tmp_path):
    session = Session(tmp_path)

    def broken():
        raise RuntimeError("no clock")

    session.recorder._clock = broken
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert session.recorder.dropped == 1
    session.recorder._clock = session.clock
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert len(session.of_kind("request")) == 1


# Size limits


def test_a_long_tools_event_is_replaced_by_its_size_marker(tmp_path):
    session = Session(tmp_path)
    session.list_tools([tool(f"t{i}", [f"p{j}" for j in range(60)]) for i in range(2100)])
    event = session.of_kind("tools")[0]
    assert event["tools"] == "<redacted:too-large>" and event["params"] == "<redacted:too-large>"
    assert event["kind"] == "tools" and event["seq"] == 3
    assert max(len(line) for line in session.raw().splitlines()) <= 64 * 1024


def test_a_long_request_or_result_is_replaced_by_its_size_marker(tmp_path):
    keys = [f"{i:03d}" + "k" * 100 for i in range(190)]
    paths = [f"*:result.{key}" for key in keys]
    session = Session(tmp_path, Allowlist.parse(paths))
    session.list_tools()
    request_id = session.call("get_bike", {})
    structured = {key: "v" * 256 for key in keys}
    session.result(request_id, {"content": [], "structuredContent": structured})
    response = session.of_kind("response")[-1]
    assert response["result"] == "<redacted:too-large>"
    assert response["ok"] is True and response["tool"] == "get_bike"
    assert all(len(line) <= 64 * 1024 for line in session.raw().splitlines())


def test_the_file_stops_growing_at_the_limit_with_one_truncated_event(tmp_path):
    session = Session(tmp_path, max_file_bytes=3000)
    for number in range(100):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    size = session.recorder.path.stat().st_size
    session.close()
    kinds = [e["kind"] for e in session.events()]
    assert kinds.count("truncated") == 1
    assert kinds[-1] == "session_end"
    assert kinds[-2] == "truncated"
    assert size <= 3000
    end = session.last()
    assert end["dropped"] > 50 and end["requests"] == 100
    assert [e["seq"] for e in session.events()] == list(range(len(kinds)))


def test_after_truncation_later_messages_are_only_counted(tmp_path):
    session = Session(tmp_path, max_file_bytes=1000)
    for number in range(50):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    size = session.recorder.path.stat().st_size
    for number in range(50):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    assert session.recorder.path.stat().st_size == size


def test_salt_is_still_required_when_the_directory_is_unusable(tmp_path):
    with pytest.raises(ValueError):
        Recorder(tmp_path / "x", salt=b"short")
    assert not (tmp_path / "x").exists()
