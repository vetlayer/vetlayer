"""The stdio proxy: relays a client's MCP stream to a child process and records it.

The relay moves bytes. It reads whatever is available from the client and writes it to the
child at once, and does the same from the child to the client; it never splits, decodes,
parses or re-encodes, and it has no size limit. The proxy itself never writes to the client.
The child's stderr is the proxy's stderr, and the child inherits the environment and the
working directory.

Recording is beside the relay. After a chunk is relayed, a reference to it goes to a bounded
queue; a full queue drops the event and counts it, so the relay never waits for the recorder.
One worker thread keeps the order in which chunks were relayed across both directions, cuts
each direction into lines, parses each line as JSON and hands it to the `Recorder`. A line
that is not UTF-8 JSON, or is longer than `MAX_LINE`, is handed over as a non-message, which
the recorder writes as an `other` event. Every exception from parsing, from the recorder and
from the worker is swallowed and counted.

A session ends in one of these ways, each ending with the child gone and the recorder closed
exactly once:

- the client closes its stdin: the child's stdin is closed, its output is relayed until it
  ends, and a child still running after `Timings.grace` is terminated, then killed after
  `Timings.kill_after` (the recorder's reason is then `timeout`);
- the child exits or closes its stdout: what is left is relayed, the client is no longer read,
  and a child that lingers is ended the same way;
- the client stops reading its stdout: the same, with the child's pipes closed;
- SIGTERM, SIGINT or SIGHUP: the child is terminated at once, then killed after
  `Timings.kill_after`, and the exit code is 128 plus the signal;
- the command cannot be started: nothing is recorded and the exit code is 127 (not found)
  or 126 (not runnable).

The exit code is the child's, as a shell reports it: 128 plus the signal for a child that
died of a signal. Diagnostics on stderr are the fixed sentences of `DIAGNOSTICS`, never text
from the client, the upstream, the command line or an exception.

The relay uses `select` on pipe descriptors, so it runs on POSIX systems only.
"""

import json
import os
import queue
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from vetlayer.record import Allowlist, Recorder, load_salt

__all__ = [
    "DIAGNOSTICS",
    "MAX_LINE",
    "OVERSIZE",
    "LineSplitter",
    "Outcome",
    "Timings",
    "relay_stdio",
]

MAX_LINE = 16 * 1024 * 1024
CHUNK = 64 * 1024
QUEUE_CHUNKS = 256
POLL = 0.02

DIAGNOSTICS: Final = {
    "recording_off": ("vetlayer proxy: recording is off: the session directory cannot be used."),
    "not_found": "vetlayer proxy: the upstream command was not found.",
    "not_runnable": "vetlayer proxy: the upstream command could not be run.",
    "internal": "vetlayer proxy: the relay stopped because of an internal error.",
    "usage": (
        "vetlayer proxy: give --stdio once, with the whole command as one word, and "
        "optionally --dir once; nothing else is accepted."
    ),
    "streams_closed": "vetlayer proxy: standard input and standard output must be open.",
    "not_posix": "vetlayer proxy: this command needs a POSIX system.",
}

Sender = Literal["client", "server"]
OVERSIZE: Final = object()


@dataclass(frozen=True)
class Timings:
    """Bounds, in seconds, on how long the proxy waits at the end of a session."""

    grace: float = 5.0  # a child may run this long after its input ended
    kill_after: float = 2.0  # from terminate to kill
    drain: float = 2.0  # output still readable after the child exited
    recorder: float = 3.0  # the worker may take this long to finish its queue


@dataclass(frozen=True)
class Outcome:
    """The exit code of a session, and how many recording events were dropped or failed."""

    code: int
    dropped: int = 0
    failures: int = 0


class LineSplitter:
    """Cuts a byte stream into lines, holding at most `cap` bytes of an unfinished line.

    `feed` returns the complete lines (without the newline) and `OVERSIZE` in place of a line
    longer than `cap`, whose bytes are discarded as they arrive.
    """

    def __init__(self, cap: int | None = None) -> None:
        self._cap = MAX_LINE if cap is None else cap
        self._buffer = bytearray()
        self._skipping = False
        self._oversize = False

    @property
    def buffered(self) -> bytes:
        return bytes(self._buffer)

    def resync(self) -> None:
        """Forget the unfinished line and ignore the stream up to the next newline."""
        self._buffer.clear()
        self._skipping = True
        self._oversize = False

    def feed(self, data: bytes) -> list[object]:
        lines: list[object] = []
        start = 0
        while True:
            end = data.find(b"\n", start)
            if end < 0:
                self._hold(data[start:])
                return lines
            part = data[start:end]
            start = end + 1
            if self._skipping:
                if self._oversize:
                    lines.append(OVERSIZE)
                self._skipping = self._oversize = False
                self._buffer.clear()
            elif len(self._buffer) + len(part) > self._cap:
                self._buffer.clear()
                lines.append(OVERSIZE)
            else:
                lines.append(bytes(self._buffer) + part if self._buffer else part)
                self._buffer.clear()

    def flush(self) -> list[object]:
        """The unfinished line at the end of the stream, if there is one."""
        lines: list[object] = []
        if self._skipping:
            if self._oversize:
                lines.append(OVERSIZE)
        elif self._buffer:
            lines.append(bytes(self._buffer))
        self._buffer.clear()
        self._skipping = self._oversize = False
        return lines

    def _hold(self, tail: bytes) -> None:
        if self._skipping or not tail:
            return
        if len(self._buffer) + len(tail) > self._cap:
            self._buffer.clear()
            self._skipping = self._oversize = True
        else:
            self._buffer += tail


def _say(key: str) -> None:
    try:
        sys.stderr.write(DIAGNOSTICS[key] + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def _exit_code(returncode: int) -> int:
    return 128 - returncode if returncode < 0 else returncode


def _write_all(descriptor: int, data: bytes) -> bool:
    """Write every byte; False when the other end is gone."""
    view = memoryview(data)
    try:
        while view:
            view = view[os.write(descriptor, view) :]
    except OSError:
        return False
    return True


def _make_recorder(directory: Path) -> Recorder | None:
    try:
        return Recorder(directory, salt=load_salt(directory), allowlist=Allowlist.empty())
    except Exception:
        _say("recording_off")
        return None


class _Relay:
    def __init__(
        self,
        argv: list[str],
        client_in: int,
        client_out: int,
        directory: Path,
        timings: Timings,
    ) -> None:
        self.argv = argv
        self.client_in = client_in
        self.client_out = client_out
        self.directory = Path(directory)
        self.timings = timings
        self.client_eof = threading.Event()
        self.client_gone = threading.Event()
        self.out_done = threading.Event()
        self.stop_in = threading.Event()
        self.wake = threading.Event()
        self.signals: list[int] = []
        self.reason: Literal["close", "timeout", "error"] = "close"
        self.child: subprocess.Popen[bytes]
        self.recorder: Recorder | None = None
        self.closed = False
        self.queue: queue.Queue[tuple[Sender, bytes]] = queue.Queue(maxsize=QUEUE_CHUNKS)
        self.finish = threading.Event()
        self.lost: dict[str, int] = {"client": 0, "server": 0}
        self.dropped = 0
        self.failures = 0
        self.threads: list[threading.Thread] = []
        self.worker: threading.Thread | None = None
        self.wake_r, self.wake_w = os.pipe()

    # Running

    def run(self) -> Outcome:
        try:
            with self._handling_signals():
                try:
                    self.child = subprocess.Popen(
                        self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
                    )
                except FileNotFoundError:
                    _say("not_found")
                    return Outcome(127)
                except (OSError, ValueError):
                    _say("not_runnable")
                    return Outcome(126)
                code = self._session()
        finally:
            for descriptor in (self.wake_r, self.wake_w):
                if not any(thread.is_alive() for thread in self.threads):
                    try:
                        os.close(descriptor)
                    except OSError:
                        pass
        return Outcome(code, self.dropped, self.failures)

    def _session(self) -> int:
        code = 1
        try:
            self.recorder = _make_recorder(self.directory)
            self._start()
            code = self._supervise()
        except Exception:
            self.reason = "error"
            _say("internal")
        finally:
            self._end_child()
            self._stop_threads()
            self._close_recorder()
        return code

    @contextmanager
    def _handling_signals(self) -> Iterator[None]:
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        names = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
        previous = {}
        for number in names:
            previous[number] = signal.signal(number, lambda n, _frame: self.signals.append(n))
        try:
            yield
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)

    def _start(self) -> None:
        if self.recorder is not None:
            self.worker = threading.Thread(target=self._work, daemon=True)
            self.worker.start()
        for target in (self._pump_in, self._pump_out):
            thread = threading.Thread(target=target, daemon=True)
            self.threads.append(thread)
            thread.start()

    # The relay

    def _pump_in(self) -> None:
        stdin = self.child.stdin
        assert stdin is not None
        sink = stdin.fileno()
        try:
            while not self.stop_in.is_set():
                select.select([self.client_in, self.wake_r], [], [])
                if self.stop_in.is_set():
                    break
                try:
                    data = os.read(self.client_in, CHUNK)
                except OSError:
                    data = b""
                if not data:
                    self.client_eof.set()
                    break
                if not _write_all(sink, data):
                    break
                self._record("client", data)
        finally:
            try:
                stdin.close()
            except OSError:
                pass
            self.wake.set()

    def _pump_out(self) -> None:
        stdout = self.child.stdout
        assert stdout is not None
        source = stdout.fileno()
        try:
            while True:
                try:
                    data = os.read(source, CHUNK)
                except OSError:
                    break
                if not data:
                    break
                if not _write_all(self.client_out, data):
                    self.client_gone.set()
                    break
                self._record("server", data)
        finally:
            try:
                stdout.close()
            except OSError:
                pass
            self.out_done.set()
            self.wake.set()

    def _stop_input(self) -> None:
        self.stop_in.set()
        try:
            os.write(self.wake_w, b"x")
        except OSError:
            pass

    # Recording

    def _record(self, sender: Sender, data: bytes) -> None:
        if self.worker is None:
            return
        try:
            self.queue.put_nowait((sender, data))
        except queue.Full:
            self.lost[sender] += 1
            self.dropped += 1

    def _work(self) -> None:
        splitters = {"client": LineSplitter(), "server": LineSplitter()}
        seen = {"client": 0, "server": 0}
        while True:
            try:
                sender, data = self.queue.get(timeout=POLL)
            except queue.Empty:
                if self.finish.is_set():
                    break
                continue
            try:
                splitter = splitters[sender]
                if self.lost[sender] != seen[sender]:
                    seen[sender] = self.lost[sender]
                    splitter.resync()
                lines = splitter.feed(data)
            except Exception:
                self.failures += 1
                continue
            for line in lines:
                self._hand(sender, line)
        for sender, splitter in splitters.items():
            try:
                lines = splitter.flush()
            except Exception:
                self.failures += 1
                continue
            for line in lines:
                self._hand(sender, line)

    def _hand(self, sender: str, line: object) -> None:
        try:
            message: object = None
            if isinstance(line, bytes) and line.strip():
                try:
                    message = json.loads(line.decode("utf-8"))
                except Exception:
                    message = None
            elif isinstance(line, bytes):
                return
            if self.recorder is not None:
                self.recorder.message(sender, message)  # type: ignore[arg-type]
        except Exception:
            self.failures += 1

    def _close_recorder(self) -> None:
        recorder = self.recorder
        if recorder is None or self.closed:
            return
        self.closed = True
        self.finish.set()
        worker = self.worker
        if worker is not None:
            worker.join(self.timings.recorder)
        reason = self.reason
        closer = threading.Thread(target=lambda: self._close(recorder, reason), daemon=True)
        closer.start()
        closer.join(self.timings.recorder)

    def _close(self, recorder: Recorder, reason: Literal["close", "timeout", "error"]) -> None:
        try:
            recorder.close(reason)
        except Exception:
            self.failures += 1

    # Ending

    def _supervise(self) -> int:
        while True:
            if self.signals:
                return self._signalled()
            if self.client_gone.is_set() or self.out_done.is_set():
                return self._graceful(stop_reading=True)
            if self.child.poll() is not None:
                return self._graceful(stop_reading=True)
            if self.client_eof.is_set():
                return self._graceful(stop_reading=False)
            self.wake.wait(POLL)
            self.wake.clear()

    def _graceful(self, *, stop_reading: bool) -> int:
        if stop_reading:
            self._stop_input()
        deadline = time.monotonic() + self.timings.grace
        while self.child.poll() is None:
            if self.signals:
                return self._signalled()
            if time.monotonic() >= deadline:
                self.reason = "timeout"
                self._end_child()
                break
            self.wake.wait(POLL)
            self.wake.clear()
        if not self.client_gone.is_set():
            self._wait_for(self.out_done, self.timings.drain)
        return _exit_code(self.child.returncode)

    def _signalled(self) -> int:
        number = self.signals[0]
        self._end_child()
        return 128 + number

    def _wait_for(self, event: threading.Event, seconds: float) -> None:
        event.wait(seconds)

    def _end_child(self) -> None:
        """Terminate the child, kill it after `kill_after`, and reap it; a no-op once gone."""
        child = self.child
        if child.poll() is not None:
            return
        try:
            child.terminate()
        except OSError:
            pass
        try:
            child.wait(self.timings.kill_after)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            child.kill()
        except OSError:
            pass
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            pass

    def _stop_threads(self) -> None:
        self._stop_input()
        for thread in self.threads:
            thread.join(0.5)


def relay_stdio(
    argv: list[str],
    client_in: int,
    client_out: int,
    directory: Path,
    *,
    timings: Timings = Timings(),
) -> Outcome:
    """Run `argv` as an MCP stdio server between two client-side descriptors.

    `client_in` and `client_out` are the client's side of the stream (the proxy's own stdin
    and stdout when run as a command); they are not closed. Sessions are recorded under
    `directory`. Returns the exit code the proxy should use; never prints a traceback.
    """
    return _Relay(argv, client_in, client_out, Path(directory), timings).run()
