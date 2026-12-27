"""A server that stops reading its stdin: how the session ends when the client leaves, and what
the server still gets when it reads again. Every test runs with the guard off and on.

A test has the client send more than the pipe to the server holds, so a write of the proxy to the
server must wait: what the proxy has read over `PIPE` bytes has no room in that pipe, and the
proxy reads no more until its write is done. The server is `fixtures/proxy/pausing_upstream.py`,
which reads only when a test lets it.
"""

import contextlib
import fcntl
import os
import select
import signal
import socket
import struct
import sys
import termios
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from guard_proxy_support import call, config, line, ping
from proxy_support import assert_dead, kill_pid_file, read_pid, wait_until
from test_guard import Clock
from test_proxy_session_file import events

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Outcome, Timings

PAUSING = Path(__file__).resolve().parent / "fixtures" / "proxy" / "pausing_upstream.py"
BOUND = 60.0  # nothing that goes well comes near it
PIPE = 65536  # what a pipe holds at most, on Linux and on macOS
GRACE = 0.5
QUICK = Timings(grace=GRACE, kill_after=30.0, drain=5.0, recorder=30.0)
LONG = Timings(grace=30.0, kill_after=30.0, drain=5.0, recorder=30.0)
CLIENTS = ["pipes", "non-blocking pipes", "sockets"]


def pings(count: int, size: int = 128) -> bytes:
    """`count` lines of `size` bytes each, a size of which whole lines fill the pages of a pipe."""
    lines = [line(ping(number)) for number in range(count)]
    data = b"".join(text[:-1] + b" " * (size - len(text)) + b"\n" for text in lines)
    assert len(data) == size * count
    return data


ALL_READ = pings(514)  # what fills the pipe, and two lines more that come in one piece
MORE = pings(10_000)  # so much that some of it stays in the client's pipe
LONG_LINES = pings(2_500, 512)  # each needs more room than `trickle` makes in three seconds


class Held:
    """One session, guarded or not, whose client is the test: `in_w` is the client's end of the
    proxy's stdin and `out_r` the one of the proxy's stdout."""

    def __init__(self, tmp_path: Path, guarded: bool, steps: list[str], timings: Timings) -> None:
        self.guarded = guarded
        self.log = tmp_path / "received"
        self.gates = tmp_path / "gates"
        self.gates.mkdir()
        self.recording = tmp_path / "recording"
        self.pid_file = tmp_path / "pid"
        self.argv = [sys.executable, str(PAUSING), str(self.log), str(self.gates), *steps]
        self.timings = timings
        self.outcome: Outcome | None = None
        self.sent = b""
        self.open: dict[str, int] = {}

    def start(self, client: str) -> None:
        if client == "sockets":
            pairs = [socket.socketpair(), socket.socketpair()]
            in_r, in_w, out_r, out_w = (end.detach() for pair in pairs for end in pair)
        else:
            in_r, in_w = os.pipe()
            out_r, out_w = os.pipe()
        self.open = {"in_w": in_w, "out_r": out_r, "out_w": out_w}
        self.in_r = in_r  # the relay may close it
        if client == "non-blocking pipes":
            os.set_blocking(in_r, False)
            os.set_blocking(out_w, False)
        os.set_blocking(in_w, False)
        common = (self.argv, in_r, out_w, self.recording, self.timings, NO_KEEP)
        if self.guarded:
            self.relay: stdio._Relay = stdio._GuardedRelay(
                *common, DEFAULT_MAX_FILE_BYTES, config(), Clock()
            )
        else:
            self.relay = stdio._Relay(*common, DEFAULT_MAX_FILE_BYTES)
        self.runner = threading.Thread(target=self._run, daemon=True)
        self.runner.start()
        assert os.read(out_r, 100) == b"ready\n"
        self.pid = read_pid(self.pid_file)

    def _run(self) -> None:
        self.outcome = self.relay.run()

    # The client

    def send(self, data: bytes) -> None:
        """Send what fills the server's pipe, then the rest, or as much of it as the client's
        pipe takes. Then the proxy waits in a write: it has read more than the pipe holds."""
        taken = 0

        def push(end: int) -> None:
            nonlocal taken
            with contextlib.suppress(BlockingIOError):
                taken += os.write(self.open["in_w"], data[taken:end]) if taken < end else 0

        def filled() -> bool:
            push(PIPE)
            return taken == PIPE and self.unread_by_the_proxy() == 0

        def waits() -> bool:
            push(len(data))
            unread = self.unread_by_the_proxy()
            return taken - unread > PIPE and (taken == len(data) or unread > 0)

        wait_until(filled, BOUND, "the proxy to read what fills the server's pipe")
        wait_until(waits, BOUND, "a write to the server that must wait")
        self.sent = data[:taken]
        self.read = taken - self.unread_by_the_proxy()  # how much the proxy has read

    @property
    def due(self) -> bytes:
        """What a server that reads to the end gets: all that was sent, and with the guard on
        without the unfinished last line, which is no JSON."""
        return self.sent[: self.sent.rfind(b"\n") + 1] if self.guarded else self.sent

    def unread_by_the_proxy(self) -> int:
        """How many bytes of the client wait in its pipe."""
        return struct.unpack("i", fcntl.ioctl(self.in_r, termios.FIONREAD, b"\0" * 4))[0]

    def close(self, name: str) -> None:
        os.close(self.open.pop(name))

    def leave(self) -> None:
        self.close("in_w")
        self.close("out_r")

    # The server

    def let(self, name: str) -> None:
        (self.gates / name).touch()

    @property
    def received(self) -> bytes:
        return self.log.read_bytes()

    # The end

    def ends(self, failures: int = 0) -> Outcome:
        """Wait for the end of the session, and check that nothing of it is left."""
        self.runner.join(BOUND)
        assert not self.runner.is_alive(), "the session did not end"
        assert_dead(self.pid)
        with pytest.raises(ProcessLookupError):
            os.killpg(self.pid, 0)
        wait_until(
            lambda: not any(thread.is_alive() for thread in self.relay.threads),
            BOUND,
            "the proxy's threads to end",
        )
        assert self.outcome is not None and self.outcome.failures == failures
        return self.outcome

    @property
    def reason(self) -> str:
        return events(self.recording)[-1]["reason"]

    def stays(self) -> None:
        """The session is there for much longer than the grace, the server too."""
        time.sleep(4 * GRACE)
        assert self.runner.is_alive()
        os.kill(self.pid, 0)
        assert not self.relay.child.returncode

    def clean(self) -> None:
        kill_pid_file(self.pid_file)
        kill_pid_file(self.gates / "child")
        runner = getattr(self, "runner", None)
        if runner is not None:
            runner.join(BOUND)
        for name in list(self.open):
            self.close(name)
        if hasattr(self, "relay") and not self.relay.in_closed.is_set():
            os.close(self.in_r)


@pytest.fixture(params=[False, True], ids=["guard off", "guard on"])
def held(request, tmp_path, monkeypatch) -> Iterator:
    """Starts a session with the steps of its server; it is ended whatever the test does."""
    made: list[Held] = []
    monkeypatch.setenv("PROXY_PID_FILE", str(tmp_path / "pid"))

    def start(*steps: str, timings: Timings = QUICK, client: str = "pipes") -> Held:
        made.append(Held(tmp_path, request.param, list(steps), timings))
        made[-1].start(client)
        return made[-1]

    yield start
    for session in made:
        session.clean()


# The client leaves while a write to the server waits


@pytest.mark.parametrize("data", [ALL_READ, MORE], ids=["all read", "unread bytes"])
@pytest.mark.parametrize("client", CLIENTS)
def test_the_session_ends_by_the_grace_step_when_the_client_leaves(held, client, data):
    session = held("stay", client=client)
    session.send(data)
    assert (session.read == len(session.sent)) is (data is ALL_READ)
    started = time.monotonic()
    session.leave()
    outcome = session.ends()
    assert outcome.code == 128 + signal.SIGTERM
    assert time.monotonic() - started >= GRACE
    assert session.reason == "timeout"
    assert session.received == b""


def test_a_server_that_ignores_sigterm_is_killed(held):
    session = held("ignore", "stay", timings=Timings(GRACE, 0.3, 5.0, 30.0))
    session.send(ALL_READ)
    session.leave()
    assert session.ends().code == 128 + signal.SIGKILL
    assert session.reason == "timeout"


def test_every_line_that_was_read_is_recorded_or_counted_as_not_recorded(held):
    session = held("stay")
    session.send(ALL_READ)
    session.leave()
    outcome = session.ends()
    assert session.read == len(ALL_READ)
    seen = [e["id"] for e in events(session.recording) if e["kind"] == "request"]
    assert seen == list(range(len(seen))) and len(seen) > 0
    assert len(seen) + outcome.dropped == ALL_READ.count(b"\n")


def test_a_process_that_left_the_servers_group_with_its_stdin_does_not_keep_the_session(held):
    session = held("child", "stay")
    wait_until((session.gates / "child").exists, BOUND, "the server's child")
    session.send(ALL_READ)
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM


def test_a_guarded_call_without_a_token_never_reaches_a_server_that_reads_again(held):
    """The call is among the last lines. Its answer has nobody to read it, so with the guard on
    the client is not read after it."""
    session = held("wait:go", "read", timings=LONG)
    guarded = line(call("delete_ticket", {"ticket_id": 7}, 5000))
    before, after = ALL_READ, pings(2)
    session.send(before + guarded + after)
    session.leave()
    session.let("go")
    outcome = session.ends()
    if session.guarded:
        assert session.received == before
        assert outcome.guard == GuardCounts(held=1)
    else:
        assert session.received == before + guarded + after


# The server reads again


@pytest.mark.parametrize("client", CLIENTS)
def test_a_server_that_reads_again_within_the_grace_gets_everything(held, client):
    session = held("wait:go", "read", timings=LONG, client=client)
    session.send(MORE)
    session.leave()
    session.let("go")
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


def test_a_server_that_reads_a_few_bytes_at_a_time_is_not_ended(held):
    """It takes fewer bytes in the grace than make room for a write of the proxy."""
    timings = Timings(grace=3.0, kill_after=30.0, drain=5.0, recorder=30.0)
    session = held("wait:go", "trickle:0.1:6", "read", timings=timings)
    session.send(LONG_LINES)
    session.let("go")
    session.leave()
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


def test_the_grace_counts_from_the_last_byte_the_server_took(held):
    timings = Timings(grace=3.0, kill_after=30.0, drain=5.0, recorder=30.0)
    session = held("wait:go", "trickle:0.1:3", "stay", timings=timings)
    session.send(LONG_LINES)
    started = time.monotonic()
    session.let("go")
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM
    assert time.monotonic() - started >= 3 + 3 - 0.5  # the last byte is taken before second 3
    assert session.reason == "timeout"
    assert session.sent.startswith(session.received) and session.received


# A client that has not left


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("closed", ["in_w", "out_r"], ids=["its stdin only", "its stdout only"])
def test_a_client_that_closed_one_of_its_streams_is_not_gone(held, monkeypatch, closed, client):
    """The proxy waits, without going round and round, until the server reads again; the server
    then gets everything."""
    session = held("wait:go", "read", client=client)
    session.send(MORE)
    session.close(closed)
    polls = []
    real = select.poll

    def poll():
        polls.append(threading.current_thread().name)
        return real()

    with monkeypatch.context() as patched:
        patched.setattr(select, "poll", poll)
        started = time.monotonic()
        session.stays()
        rounds = polls.count("vetlayer-proxy-in") / (time.monotonic() - started)
    assert rounds < 100
    session.let("go")
    if closed == "out_r":
        session.close("in_w")
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


# The other endings: a write that has begun goes on


def test_a_write_that_waits_goes_on_when_the_client_stops_reading(held):
    """The server writes a line nobody reads, which stops the reading of the client. What the
    proxy had begun to write, one long line, still arrives whole."""
    session = held("wait:write", "write", "wait:read", "read", timings=LONG)
    long = b'{"jsonrpc":"2.0","id":1,"method":"ping","pad":"' + b"p" * 100_000 + b'"}\n'
    session.send(long)
    session.close("out_r")
    session.let("write")
    assert session.relay.stop_in.wait(BOUND)
    time.sleep(GRACE)  # so that the proxy looks at its write again before the server reads
    session.let("read")
    assert session.ends().code == 0
    # Without the guard a write is a chunk, and the last one the proxy read arrives whole.
    assert session.received == long[: session.read]
    assert session.read == len(long) or not session.guarded


def test_a_signal_ends_the_session_at_once_while_a_write_waits(held):
    session = held("stay", timings=LONG)
    session.send(MORE)
    started = time.monotonic()
    session.relay.signals.append(signal.SIGTERM)  # as the handler of a signal does
    assert session.ends().code == 128 + signal.SIGTERM
    assert time.monotonic() - started < LONG.grace
    assert session.reason == "close"


def test_a_server_that_closes_its_stdin_ends_a_write_that_waits(held):
    """It exits, which closes it. The client gets a broken pipe, as on a direct connection."""
    session = held("wait:go", timings=LONG)
    session.send(ALL_READ)
    session.let("go")
    assert session.ends().code == 0
    with pytest.raises(BrokenPipeError):
        os.write(session.open["in_w"], b"x")


# The thread that reads the client fails


class Interrupt(BaseException):
    pass


@pytest.mark.parametrize("fault", [RuntimeError, Interrupt])
def test_a_fault_in_the_thread_that_reads_the_client_does_not_keep_the_session(
    held, monkeypatch, fault
):
    """Nothing reads the client after it. The server does not end at the end of its input."""

    def fails(*_):
        raise fault

    seen = []
    with monkeypatch.context() as patched:
        patched.setattr(threading, "excepthook", lambda args: seen.append(args.exc_type))
        session = held("wait:go", "read", "stay")
        patched.setattr(stdio._Relay, "_to_child", fails)
        os.write(session.open["in_w"], line(ping(1)))
        reader, _ = session.relay.threads
        wait_until(lambda: not reader.is_alive(), BOUND, "the thread to end")
        session.let("go")
        session.leave()
        outcome = session.ends(failures=1 if fault is RuntimeError else 0)
    assert outcome.code == 128 + signal.SIGTERM
    assert session.reason == "timeout"
    assert session.received == b""
    assert seen == ([Interrupt] if fault is Interrupt else [])
