"""A server that stops reading its stdin: how the session ends when the client leaves, and what
the server still gets when it reads again. Every test but those of the last part runs with the
guard off and on.

A test has the client send until a write of the proxy to the server waits: `Held.waits` is set when
one does, and it goes on waiting, whatever a pipe holds on this machine, because the server,
`fixtures/proxy/pausing_upstream.py`, reads only when a test lets it.
"""

import contextlib
import errno
import fcntl
import json
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from guard_proxy_support import call, config, line, ping
from proxy_support import WAIT, assert_dead, kill_pid_file, read_pid, wait_until
from test_guard import Clock
from test_proxy_session_file import events

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Outcome, Timings

PAUSING = Path(__file__).resolve().parent / "fixtures" / "proxy" / "pausing_upstream.py"
BOUND = 60.0  # nothing that goes well comes near it
GRACE = 0.5
QUICK = Timings(grace=GRACE, kill_after=30.0, drain=5.0, recorder=30.0)
LONG = Timings(grace=30.0, kill_after=30.0, drain=5.0, recorder=30.0)
READER = "vetlayer-proxy-in"  # the thread that reads the client and writes to the server
CLIENTS = ["pipes", "non-blocking pipes", "sockets"]


def pings(count: int, size: int = 128) -> bytes:
    """`count` lines of `size` bytes each."""
    lines = [line(ping(number)) for number in range(count)]
    data = b"".join(text[:-1] + b" " * (size - len(text)) + b"\n" for text in lines)
    assert len(data) == size * count
    return data


def pipe_takes() -> int:
    """How many bytes a pipe takes in lines of 128, before anyone reads it."""
    source, sink = os.pipe()
    os.set_blocking(sink, False)
    count = 0
    try:
        while os.write(sink, bytes(128)) == 128:
            count += 128
    except BlockingIOError:
        pass
    finally:
        os.close(source)
        os.close(sink)
    return count


PIPE = max(65536, pipe_takes())  # on Linux it depends on the size of a page
MORE = pings(10_000 + 2 * PIPE // 128)  # so much that some of it stays in the client's pipe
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
        self.waits = threading.Event()  # a write of the proxy to the server has had to wait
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

    def push(self, data: bytes) -> int:
        """Send what the client's pipe takes now of `data`; how much that was."""
        try:
            count = os.write(self.open["in_w"], data)
        except BlockingIOError:
            return 0
        self.sent += data[:count]
        return count

    def send(self, data: bytes) -> None:
        """Send `data`, or as much of it as the client's pipe takes once the proxy waits."""
        rest = memoryview(data)

        def sent() -> bool:
            nonlocal rest
            waits = self.waits.is_set()  # asked first: what is sent after that stays unread
            count = self.push(rest) if rest else 0
            rest = rest[count:]
            return waits and (not rest or not count)

        wait_until(sent, BOUND, "a write to the server that must wait")
        self.read = len(self.sent) - self.unread_by_the_proxy()  # how much the proxy has read

    def fill(self) -> None:
        """Send line after line until the proxy waits, so that it has read all that was sent."""
        deadline = time.monotonic() + BOUND
        for text in MORE.splitlines(keepends=True):
            assert self.push(text) == len(text)
            while self.in_the_servers_pipe() != len(self.sent):
                if self.waits.is_set() and self.unread_by_the_proxy() == 0:
                    self.read = len(self.sent)
                    return
                assert time.monotonic() < deadline, "timed out waiting for the proxy to write"
                time.sleep(0)
        raise AssertionError("the server's pipe was not filled")

    def in_the_servers_pipe(self) -> int:
        return stdio._pipe_holds(self.relay.child.stdin.fileno())

    @property
    def begun(self) -> bytes:
        """What the proxy has begun to write or written, while a write waits: with the guard on
        up to the end of the line that waits, else all that it has read."""
        if self.guarded:
            return self.sent[: self.sent.find(b"\n", self.in_the_servers_pipe()) + 1]
        return self.sent[: self.read]

    @property
    def due(self) -> bytes:
        """What a server that reads to the end gets: all that was sent. With the guard on a last
        line without its newline is a line too: it is there when it is a whole message."""
        whole = self.sent.rfind(b"\n") + 1
        if self.guarded:
            try:
                json.loads(self.sent[whole:])
            except ValueError:
                return self.sent[:whole]
        return self.sent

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

    real = stdio._wait_writable

    def wait_writable(descriptor, seconds):
        if threading.current_thread().name == READER and made:
            made[-1].waits.set()
        real(descriptor, seconds)

    monkeypatch.setattr(stdio, "_wait_writable", wait_writable)

    def start(*steps: str, timings: Timings = QUICK, client: str = "pipes") -> Held:
        made.append(Held(tmp_path, request.param, list(steps), timings))
        made[-1].start(client)
        return made[-1]

    yield start
    for session in made:
        session.clean()


# The client leaves while a write to the server waits


@pytest.mark.parametrize("unread", [False, True], ids=["all read", "unread bytes"])
@pytest.mark.parametrize("client", CLIENTS)
def test_the_session_ends_by_the_grace_step_when_the_client_leaves(held, client, unread):
    session = held("stay", client=client)
    session.fill()
    if unread:
        session.send(MORE)
    assert (session.read < len(session.sent)) is unread
    started = time.monotonic()
    session.leave()
    outcome = session.ends()
    assert outcome.code == 128 + signal.SIGTERM
    assert time.monotonic() - started >= GRACE
    assert session.reason == "timeout"
    assert session.received == b""


@pytest.mark.parametrize("waits", [True, False], ids=["a write waits", "no write waits"])
def test_there_is_one_grace(held, waits):
    """Long enough that twice as long is told apart on a slow machine."""
    session = held("stay", timings=Timings(grace=6.0, kill_after=30.0, drain=5.0, recorder=30.0))
    if waits:
        session.fill()
    started = time.monotonic()
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM
    assert 6 <= time.monotonic() - started < 11.5


def test_a_server_that_ignores_sigterm_is_killed(held):
    session = held("ignore", "stay", timings=Timings(GRACE, 0.3, 5.0, 30.0))
    session.fill()
    session.leave()
    assert session.ends().code == 128 + signal.SIGKILL
    assert session.reason == "timeout"


def test_a_server_that_reads_the_rest_at_sigterm_gets_it(held):
    """What still waits in the client's pipe is read and written while the server ends."""
    session = held("term", "sigterm", "read")
    session.send(MORE)
    assert session.read < len(session.sent)
    session.leave()
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "timeout"


@pytest.mark.parametrize("waits", [True, False], ids=["a write waits", "no write waits"])
def test_a_server_that_exited_and_left_a_process_with_its_pipes_gives_its_own_code(held, waits):
    """The process is in the server's group, so it is ended; nothing timed out for the server.
    Only while a write waits does the process get the grace."""
    session = held("heir", timings=QUICK if waits else LONG)
    wait_until((session.gates / "child").exists, BOUND, "the server's child")
    if waits:
        session.fill()
    started = time.monotonic()
    session.leave()
    assert session.ends().code == 0
    assert (time.monotonic() - started >= session.timings.grace) is waits
    assert_dead(int((session.gates / "child").read_text()))
    assert session.reason == "close"


def test_every_line_that_was_read_is_recorded_or_counted_as_not_recorded(held):
    """The lines recorded are lines that were sent, in the order they were sent, each once; a
    line that is not recorded, such as one of a chunk the full queue to the recorder dropped
    with the guard off, is counted."""
    session = held("stay")
    session.fill()
    session.leave()
    outcome = session.ends()
    seen = [e["id"] for e in events(session.recording) if e["kind"] == "request"]
    sent = session.sent.count(b"\n")
    assert seen == sorted(set(seen)) and len(seen) > 0  # in order, each once
    assert set(seen) <= set(range(sent))
    assert len(seen) + outcome.dropped == sent
    if session.guarded:
        # With the guard on the client's lines are queued one by one, in a room of
        # QUEUE_CHUNKS * CHUNK bytes, far beyond what `fill` sends, so none is dropped.
        assert seen == list(range(len(seen)))


def test_a_process_that_left_the_servers_group_with_its_stdin_does_not_keep_the_session(held):
    session = held("child", "stay")
    wait_until((session.gates / "child").exists, BOUND, "the server's child")
    session.fill()
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM


def test_a_guarded_call_without_a_token_never_reaches_a_server_that_reads_again(held):
    """The call is among the last lines. Its answer has nobody to read it, so with the guard on
    the client is not read after it."""
    session = held("wait:go", "read", timings=LONG)
    guarded = line(call("delete_ticket", {"ticket_id": 7}, 5000))
    session.fill()
    before, after = session.sent, pings(2)
    assert session.push(guarded + after) == len(guarded + after)
    session.leave()
    session.let("go")
    outcome = session.ends()
    if session.guarded:
        assert session.received == before
        assert outcome.guard == GuardCounts(held=1)
    else:
        assert session.received == before + guarded + after


# The server reads again


LAST = line(ping(2))[:-1]
CUTS = {
    "inside the message": (LAST[:-1], False),
    "after the message": (LAST, True),
    "inside the spaces after it": (LAST + b" " * 5, True),
    "before the newline": (LAST + b" " * (127 - len(LAST)), True),
    "after the newline": (LAST + b"\n", True),
}


@pytest.mark.parametrize("held", [True], ids=["guard on"], indirect=True)
@pytest.mark.parametrize("cut", CUTS)
def test_a_last_line_without_its_newline_is_forwarded_when_it_is_a_whole_message(held, cut):
    """Wherever the client's stream ends, the server gets the bytes of whole messages only."""
    last, whole = CUTS[cut]
    session = held("read")
    assert session.push(pings(2) + last) == 256 + len(last)
    session.close("in_w")
    assert session.ends().code == 0
    assert session.received == session.due == pings(2) + (last if whole else b"")


@pytest.mark.parametrize("client", CLIENTS)
def test_a_server_that_reads_again_within_the_grace_gets_everything(held, client):
    session = held("wait:go", "read", timings=LONG, client=client)
    session.send(MORE)
    session.leave()
    session.let("go")
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


def test_a_few_bytes_taken_while_a_write_waits_start_the_grace_again(held):
    """They are fewer in the grace than make room for a write of the proxy."""
    timings = Timings(grace=3.0, kill_after=30.0, drain=5.0, recorder=30.0)
    session = held("wait:go", "trickle:0.5:4.5", "read", timings=timings)
    session.send(LONG_LINES)
    session.let("go")
    session.leave()
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


def test_the_grace_counts_from_the_last_byte_the_server_took(held):
    timings = Timings(grace=3.0, kill_after=30.0, drain=5.0, recorder=30.0)
    session = held("wait:go", "trickle:0.5:1.2", "stay", timings=timings)
    session.send(LONG_LINES)
    session.let("go")
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM
    assert time.monotonic() - float((session.gates / "last").read_text()) >= 3
    assert session.reason == "timeout"
    assert session.sent.startswith(session.received) and session.received


def test_the_end_of_the_input_starts_the_ordinary_grace_which_a_slow_reader_does_not_extend(held):
    """The server makes room for the last write, and is still reading what is left in its pipe
    when the grace is over."""
    session = held("wait:go", "take", "trickle:0.1:100")
    session.fill()
    count = len(session.sent) - 2048
    (session.gates / "count").write_text(str(count))
    session.let("go")
    wait_until(lambda: len(session.received) > count, BOUND, "the server to read slowly")
    session.leave()
    assert session.ends().code == 128 + signal.SIGTERM
    assert session.reason == "timeout"
    assert session.sent.startswith(session.received)
    assert len(session.received) < len(session.sent)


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
        rounds = polls.count(READER) / (time.monotonic() - started)
    assert rounds < 100
    session.let("go")
    if closed == "out_r":
        session.close("in_w")
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


# The other endings: a write that has begun goes on


ONE_LINE = (
    b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"pad":"' + b"p" * (PIPE + 40_000) + b'"}}\n'
)


@pytest.mark.parametrize("leaves", [False, True], ids=["stops reading", "leaves"])
@pytest.mark.parametrize("data", [ONE_LINE, MORE], ids=["one long line", "many lines"])
def test_a_line_of_the_server_that_nobody_reads_stops_the_reading_of_the_client(held, data, leaves):
    """What the proxy had begun to write arrives whole, and nothing after it."""
    session = held("wait:write", "write", "wait:read", "read", timings=LONG)
    session.send(data)
    begun = session.begun
    session.close("out_r")
    if leaves:
        session.close("in_w")
    session.let("write")
    assert session.relay.stop_in.wait(BOUND)
    time.sleep(GRACE)  # so that the proxy looks at its write again before the server reads
    session.let("read")
    assert session.ends().code == 0
    assert session.received == begun
    assert session.reason == "close"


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
    session.fill()
    session.let("go")
    assert session.ends().code == 0
    with pytest.raises(BrokenPipeError):
        os.write(session.open["in_w"], b"x")


# A write that waits a moment


def test_a_write_goes_on_as_soon_as_there_is_room(held):
    """The server's end of the pipe is read a hundred times, each time after a short pause in
    which the pipe fills up. Looking only every tenth of a second would take ten seconds."""
    session = held("stay")
    source, sink = os.pipe()
    os.set_blocking(sink, False)
    size = 100 * 65536
    got = 0

    def read() -> None:
        nonlocal got
        while got < size:
            time.sleep(0.002)
            got += len(os.read(source, 65536))

    reader = threading.Thread(target=read, daemon=True)
    try:
        started = time.monotonic()
        reader.start()
        assert session.relay._to_child(sink, bytes(size)) == "ok"
        assert time.monotonic() - started < 5
        reader.join(BOUND)
        assert got == size
    finally:
        os.close(sink)
        reader.join(BOUND)
        os.close(source)


# A fault in the looking


@pytest.mark.parametrize("fault", ["client left", "wait", "module"])
def test_a_fault_in_the_looking_does_not_hurt_a_client_that_is_there(held, monkeypatch, fault):
    """Whether the client has left, when there is room, or how much the pipe holds cannot be
    told. The proxy tries again, a few times a second, and all arrives."""
    session = held("wait:go", "read")
    session.send(MORE)
    looks = []
    real_wait, real_left = stdio._wait_writable, stdio._Relay._client_left

    def wait(descriptor, seconds):
        if fault == "wait" and threading.current_thread().name == READER:
            raise OSError(errno.EINVAL, "cannot tell")
        real_wait(descriptor, seconds)

    def left(relay):
        looks.append(relay)
        if fault == "client left":
            raise OSError(errno.EINVAL, "cannot tell")
        return real_left(relay)

    monkeypatch.setattr(stdio, "_wait_writable", wait)
    monkeypatch.setattr(stdio._Relay, "_client_left", left)
    if fault == "module":
        monkeypatch.setitem(sys.modules, "termios", None)
    started = time.monotonic()
    session.stays()
    assert looks and len(looks) / (time.monotonic() - started) < 100
    session.let("go")
    session.close("in_w")
    assert session.ends().code == 0
    assert session.received == session.due
    assert session.reason == "close"


def test_without_the_modules_that_tell_it_a_pipe_is_said_to_hold_nothing():
    """The module is imported all the same."""
    code = (
        "import os, sys, vetlayer.guard, vetlayer.record\n"
        "sys.modules['fcntl'] = sys.modules['termios'] = None\n"
        "from vetlayer.proxy import stdio\n"
        "r, w = os.pipe(); os.write(w, b'x'); print(stdio._pipe_holds(w))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=BOUND)
    assert (done.stdout, done.stderr) == (b"0\n", b"")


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


# Clients whose leaving is not seen

PROXY = """
import os, sys
from pathlib import Path
from guard_proxy_support import config
from vetlayer.proxy.stdio import Timings, relay_stdio
timings = Timings(grace=0.5, kill_after=30.0, drain=5.0, recorder=30.0)
outcome = relay_stdio(sys.argv[2:], 0, 1, Path(sys.argv[1]), timings=timings, guard=config())
sys.exit(outcome.code)
"""


def connect(kind: str, tmp_path: Path) -> tuple[list[int], list[int]]:
    """The client's two descriptors, to write and to read, and the proxy's stdin and stdout."""
    if kind == "tcp":
        with socket.create_server(("127.0.0.1", 0)) as server:
            client = socket.create_connection(server.getsockname())
            accepted = server.accept()[0]
        both = client.detach()
        theirs = accepted.detach()
        return [both, os.dup(both)], [theirs, os.dup(theirs)]
    if kind == "file as stdout":
        in_r, in_w = os.pipe()
        out_w = os.open(tmp_path / "out", os.O_WRONLY | os.O_CREAT, 0o600)
        return [in_w, os.open(tmp_path / "out", os.O_RDONLY)], [in_r, out_w]
    if kind == "/dev/null as stdout":
        in_r, in_w = os.pipe()
        return [in_w], [in_r, os.open(os.devnull, os.O_WRONLY)]
    ends = []
    for name in ("in", "out"):
        os.mkfifo(tmp_path / name)
        reader = os.open(tmp_path / name, os.O_RDONLY | os.O_NONBLOCK)
        ends.append((reader, os.open(tmp_path / name, os.O_WRONLY)))
        os.set_blocking(reader, True)
    (in_r, in_w), (out_r, out_w) = ends
    return [in_w, out_r], [in_r, out_w]


def more_than_a_pipe_holds() -> bytes:
    """By a few lines only, because a named pipe holds little."""
    return pings(pipe_takes() // 128 + 8)


def read_through(descriptor: int, last: bytes) -> bytes:
    """What arrives up to and with `last`."""
    data = b""
    deadline = time.monotonic() + WAIT
    while not data.endswith(last):
        assert time.monotonic() < deadline, "it did not arrive"
        if select.select([descriptor], [], [], 1)[0]:
            found = os.read(descriptor, 1)
            data += found
            if not found:  # the end of a file, so far
                time.sleep(0.01)
    return data


NAMED_PIPES = pytest.param(
    "named pipes",
    marks=pytest.mark.skipif(sys.platform != "darwin", reason="a limit of macOS"),
)


@contextlib.contextmanager
def left_unseen(tmp_path: Path, kind: str, before: bytes, *steps: str) -> Iterator:
    """The proxy as a process with the guard on, and the pid of its server, after the client has
    sent `before` and, as its last line, a call of a guarded tool without a token, and has left.
    That call never reaches the server."""
    gates, log, pid_file = tmp_path / "gates", tmp_path / "received", tmp_path / "pid"
    gates.mkdir()
    (gates / "count").write_text(str(len(before)))
    server = [sys.executable, str(PAUSING), str(log), str(gates), *steps]
    mine, theirs = connect(kind, tmp_path)
    proxy = subprocess.Popen(
        [sys.executable, "-c", PROXY, str(tmp_path / "recording"), *server],
        stdin=theirs[0],
        stdout=theirs[1],
        env={
            **os.environ,
            "PROXY_PID_FILE": str(pid_file),
            "PYTHONPATH": os.pathsep.join([str(PAUSING.parents[2]), *sys.path]),
        },
    )
    try:
        for descriptor in theirs:
            os.close(descriptor)
        if len(mine) == 2:
            read_through(mine[1], b"ready\n")
        pid = read_pid(pid_file)
        os.set_blocking(mine[0], False)
        rest = memoryview(before + line(call("delete_ticket", {"ticket_id": 7}, 9)))

        def sent() -> bool:
            nonlocal rest
            try:
                rest = rest[os.write(mine[0], rest) :]
            except BlockingIOError:
                pass
            return not rest

        wait_until(sent, WAIT, "the client's lines to be sent")
        if steps[0] in (
            "read",
            "take",
        ):  # the answer too, so that nothing is written to it after it left
            wait_until(lambda: log.read_bytes() == before, WAIT, "the server to read")
            if len(mine) == 2:
                assert b"Nothing was done." in read_through(mine[1], b"\n")
        while mine:
            os.close(mine.pop())
        yield proxy, pid
        assert_dead(pid)
        with pytest.raises(ProcessLookupError):
            os.killpg(pid, 0)
        assert log.read_bytes() and before.startswith(log.read_bytes())
    finally:
        for descriptor in mine:
            os.close(descriptor)
        proxy.kill()
        proxy.wait(WAIT)
        kill_pid_file(pid_file)


def stays_until_a_signal(proxy: subprocess.Popen, pid: int) -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        proxy.wait(4 * GRACE)
    os.kill(pid, 0)
    proxy.send_signal(signal.SIGTERM)
    assert proxy.wait(WAIT) == 128 + signal.SIGTERM


@pytest.mark.parametrize("reads", [True, False], ids=["server reads", "server does not read"])
@pytest.mark.parametrize("kind", ["tcp", NAMED_PIPES])
def test_a_client_whose_leaving_is_not_seen_leaves_a_session_that_a_signal_ends(
    tmp_path, kind, reads
):
    """The server does not end at the end of its input."""
    before = line(ping(1)) if reads else more_than_a_pipe_holds()
    steps = ["read", "stay"] if reads else ["term", "sigterm", "read"]
    with left_unseen(tmp_path, kind, before, *steps) as (proxy, pid):
        stays_until_a_signal(proxy, pid)


@pytest.mark.parametrize("writer", ["the server", "the proxy"])
@pytest.mark.parametrize("kind", ["tcp", NAMED_PIPES])
def test_a_line_written_to_a_client_that_left_unseen_starts_the_grace(tmp_path, kind, writer):
    """The proxy's line is its answer to the guarded call, which it reads once the server makes
    room for the lines before it."""
    if writer == "the server":
        before, steps = line(ping(1)), ["take", "wait:go", "write", "stay"]
    else:
        before, steps = more_than_a_pipe_holds(), ["wait:go", "read", "stay"]
    with left_unseen(tmp_path, kind, before, *steps) as (proxy, _):
        started = time.monotonic()
        (tmp_path / "gates" / "go").touch()
        assert proxy.wait(WAIT) == 128 + signal.SIGTERM
        assert time.monotonic() - started >= GRACE
    assert events(tmp_path / "recording")[-1]["reason"] == "timeout"


def test_a_client_whose_output_is_a_file_has_not_left_while_a_write_waits(tmp_path):
    steps = ["term", "sigterm", "read"]
    with left_unseen(tmp_path, "file as stdout", more_than_a_pipe_holds(), *steps) as session:
        stays_until_a_signal(*session)


@pytest.mark.parametrize("kind", ["file as stdout", "/dev/null as stdout"])
def test_a_line_written_to_a_file_does_not_end_the_session(tmp_path, kind):
    with left_unseen(tmp_path, kind, line(ping(1)), "read", "write", "stay") as (proxy, pid):
        stays_until_a_signal(proxy, pid)
    if kind == "file as stdout":
        assert (tmp_path / "out").read_bytes().endswith(b'"notifications/message"}\n')
