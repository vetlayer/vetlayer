"""Helpers for the proxy tests: run the proxy as a subprocess and wait for things boundedly.

Every wait has a bound, and every process a helper starts is killed in a `finally` from its
pid file, so a failing test leaves nothing behind. `STARTED` records the upstream pids the
helpers saw; the session fixture in `conftest.py` checks that none of them is alive at the end.
"""

import os
import re
import resource
import select
import shlex
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = ROOT / "tests" / "fixtures" / "proxy" / "upstream.py"
BIKESHOP = ROOT / "examples" / "bikeshop" / "server.py"
WAIT = 120.0

STARTED: dict[int, str] = {}  # pid -> a word of its command line, to tell it from a reused pid


def upstream_command(mode: str) -> str:
    return shlex.join([sys.executable, str(UPSTREAM), mode])


def proxy_argv(command: str, directory: Path) -> list[str]:
    return [sys.executable, "-m", "vetlayer", "proxy", "--stdio", command, "--dir", str(directory)]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_group(pid: int) -> None:
    """SIGKILL the process group `pid` leads, or just the process when it leads none."""
    for send in (lambda: os.killpg(pid, signal.SIGKILL), lambda: os.kill(pid, signal.SIGKILL)):
        try:
            send()
            return
        except (ProcessLookupError, PermissionError):
            continue


def register(pid: int, needle: str = "upstream.py") -> None:
    STARTED[pid] = needle


def is_ours(pid: int, needle: str) -> bool:
    """True when `pid` is alive and its command line holds `needle` (not a reused pid)."""
    if not alive(pid):
        return False
    shown = subprocess.run(
        ["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True
    ).stdout
    return needle in shown


def kill_pid_file(path: Path, needle: str = "upstream.py") -> None:
    """Kill the group of the process named in the pid file, if it is still that process."""
    try:
        text = path.read_text()
    except OSError:
        return
    if text.strip().isdigit():
        pid = int(text)
        register(pid, needle)
        if is_ours(pid, needle):
            kill_group(pid)


def wait_until(condition: Callable[[], object], timeout: float = WAIT, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.01)


def read_pid(path: Path, needle: str = "upstream.py") -> int:
    wait_until(lambda: path.exists() and path.read_text() != "", what="the upstream's pid file")
    pid = int(path.read_text())
    register(pid, needle)
    return pid


def assert_dead(pid: int) -> None:
    wait_until(lambda: not alive(pid), what=f"process {pid} to be gone")


def read_line(stream, timeout: float = WAIT) -> bytes:
    """One line from a pipe, bounded."""
    deadline = time.monotonic() + timeout
    data = b""
    while not data.endswith(b"\n"):
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            raise AssertionError("timed out waiting for a line")
        chunk = os.read(stream.fileno(), 1)
        if not chunk:
            break
        data += chunk
    return data


def read_all(stream, timeout: float = WAIT) -> bytes:
    """Everything up to EOF from a pipe, bounded."""
    deadline = time.monotonic() + timeout
    parts = []
    while True:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            raise AssertionError("timed out reading to EOF")
        chunk = os.read(stream.fileno(), 65536)
        if not chunk:
            return b"".join(parts)
        parts.append(chunk)


@contextmanager
def running_proxy(
    command: str, directory: Path, pid_file: Path, *, env: dict[str, str] | None = None
) -> Iterator[subprocess.Popen[bytes]]:
    """The proxy as a subprocess with all three pipes; killed with its upstream on exit."""
    proc = subprocess.Popen(
        proxy_argv(command, directory),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "PROXY_PID_FILE": str(pid_file), **(env or {})},
    )
    try:
        yield proc
    finally:
        proc.kill()
        proc.wait(timeout=WAIT)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()
        kill_pid_file(pid_file)


def run_proxy(
    command: str,
    directory: Path,
    data: bytes = b"",
    *,
    pid_file: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float = WAIT,
) -> subprocess.CompletedProcess[bytes]:
    pid_file = pid_file or directory.parent / f"{directory.name}.pid"
    try:
        return subprocess.run(
            proxy_argv(command, directory),
            input=data,
            capture_output=True,
            env={**os.environ, "PROXY_PID_FILE": str(pid_file), **(env or {})},
            timeout=timeout,
        )
    finally:
        kill_pid_file(pid_file)


def run_direct(mode: str, data: bytes, *, timeout: float = WAIT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(UPSTREAM), mode], input=data, capture_output=True, timeout=timeout
    )


# Driving the relay in-process over pipes


def argv_for(mode: str) -> list[str]:
    return [sys.executable, str(UPSTREAM), mode]


def unstyled(output: bytes) -> bytes:
    """`output` without the color codes, which Typer writes into a pipe too in GitHub Actions."""
    return re.sub(rb"\x1b\[[0-9;]*m", b"", output)


class Ended(NamedTuple):
    """What a run of the command left: the fields of `CompletedProcess` the tests look at."""

    returncode: int
    stdout: bytes
    stderr: bytes


class ProxyHere:
    """`vetlayer proxy WORDS` in this process, by the call that `python -m vetlayer` makes.

    stdout and stderr are read from the descriptors, where the proxy writes them. No server
    runs: `starts` holds the command of each process that is started, by `subprocess` or by one
    of the calls of `os`, and each is not found.
    """

    def __init__(self, monkeypatch, capfdbinary) -> None:
        self.starts: list[object] = []
        self._captured = capfdbinary

        def start(command="fork", *args, **options):
            self.starts.append(command)
            raise FileNotFoundError

        monkeypatch.setattr(subprocess, "Popen", start)
        for name in ("posix_spawn", "posix_spawnp", "fork", "system"):
            monkeypatch.setattr(os, name, start)
        # Typer puts its own in place when the application is called.
        monkeypatch.setattr(sys, "excepthook", sys.excepthook)

    def __call__(self, *words: str) -> Ended:
        import pytest

        from vetlayer.cli import app

        self._captured.readouterr()
        with pytest.raises(SystemExit) as ended:
            app(["proxy", *words], prog_name="vetlayer")
        out, err = self._captured.readouterr()
        assert type(ended.value.code) is int
        return Ended(ended.value.code, out, err)


class Driven(NamedTuple):
    outcome: object
    out: bytes
    written: bool  # the client's writes all completed
    sent: int  # bytes the client's writes took before the first failure
    failed_at: float | None  # seconds after the start when a client write failed
    elapsed: float


def high_fd(descriptor: int, number: int) -> int:
    """`descriptor` moved to the descriptor number `number`, or a skip when that is not allowed."""
    import pytest

    low, high = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = number + 10
    if high != resource.RLIM_INFINITY and high < wanted:
        pytest.skip("the descriptor limit does not allow a number above 1024")
    if low < wanted:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, high))
    os.dup2(descriptor, number)
    os.close(descriptor)
    return number


def drive_full(
    relay,
    argv: list[str],
    data: bytes,
    directory: Path,
    timings,
    *,
    eof: bool = True,
    pid_file: Path | None = None,
    read_delay: float = 0.0,
    read_pause: float = 0.0,
    pieces_pause: float = 0.0,
    nonblocking_in: bool = False,
    nonblocking_out: bool = False,
    close_reader_after: bytes | None = None,
    gate_after: bytes | None = None,
    signal_after: bytes | None = None,
    on_write_failed: Callable[[], None] | None = None,
    wide_descriptors: bool = False,
    watchdog: float = 120.0,
) -> Driven:
    """Send `data` (a `bytes`, or a list of pieces paused between) through `relay(...)`.

    The client's reader reads after `read_delay` and pauses `read_pause` after each read; with
    `signal_after` the reader sends this process SIGTERM once that marker has arrived (the
    relay then runs in the main thread, where it takes the signal); with `gate_after` the
    writer sends the second and later pieces only once that marker has arrived; with
    `close_reader_after` the reader closes its end once that marker has arrived,
    which is the client ceasing to read. With `eof` false the client stays connected until
    the relay has returned.
    A watchdog kills the upstream if the relay has not returned within `watchdog` seconds, and
    the call then fails.
    """
    if signal_after is not None:
        # The reader signals this process; only the main thread has the relay's handlers.
        assert threading.current_thread() is threading.main_thread()
    pid_file = pid_file or directory.parent / f"{directory.name}.pid"
    previous = os.environ.get("PROXY_PID_FILE")
    os.environ["PROXY_PID_FILE"] = str(pid_file)
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    if nonblocking_in:
        os.set_blocking(in_r, False)
    if nonblocking_out:
        os.set_blocking(out_w, False)
    if wide_descriptors:
        in_r = high_fd(in_r, 1100)
        out_w = high_fd(out_w, 1101)
    started = time.monotonic()
    received: list[bytes] = []
    fired = threading.Event()
    state: dict = {
        "written": False,
        "reader_closed": False,
        "signaled": False,
        "sent": 0,
        "failed_at": None,
    }

    def bark() -> None:
        fired.set()
        kill_pid_file(pid_file)

    timer = threading.Timer(watchdog, bark)
    timer.start()

    def read_out() -> None:
        time.sleep(read_delay)
        try:
            while chunk := os.read(out_r, 65536):
                received.append(chunk)
                if close_reader_after is not None and close_reader_after in b"".join(received):
                    state["reader_closed"] = True
                    os.close(out_r)
                    return
                if signal_after is not None and not state["signaled"]:
                    if signal_after in b"".join(received):
                        state["signaled"] = True
                        os.kill(os.getpid(), signal.SIGTERM)
                if read_pause:
                    time.sleep(read_pause)
        except OSError:
            pass

    def write_in() -> None:
        pieces = data if isinstance(data, list) else [data]
        try:
            for index, piece in enumerate(pieces):
                if gate_after is not None and index > 0:
                    wait_until(
                        lambda: gate_after in b"".join(received), what="the marker from the server"
                    )
                view = memoryview(piece)
                while view:
                    count = os.write(in_w, view)
                    state["sent"] += count
                    view = view[count:]
                if pieces_pause and index < len(pieces) - 1:
                    time.sleep(pieces_pause)
            state["written"] = True
        except OSError:
            state["failed_at"] = time.monotonic() - started
            if on_write_failed is not None:
                on_write_failed()
        if eof:
            os.close(in_w)

    helpers = [threading.Thread(target=read_out), threading.Thread(target=write_in)]
    started = time.monotonic()
    for thread in helpers:
        thread.start()
    try:
        outcome = relay(argv, in_r, out_w, directory, timings=timings)
    finally:
        elapsed = time.monotonic() - started
        timer.cancel()
        kill_pid_file(pid_file)
        os.close(out_w)
        if not eof:
            try:
                os.close(in_w)
            except OSError:
                pass
        for thread in helpers:
            thread.join(30)
        for descriptor in (in_r, out_r):
            if descriptor == out_r and state["reader_closed"]:
                continue
            try:
                os.close(descriptor)
            except OSError:
                pass
        if previous is None:
            os.environ.pop("PROXY_PID_FILE", None)
        else:
            os.environ["PROXY_PID_FILE"] = previous
    assert not fired.is_set(), "the relay did not return in time"
    wait_until(
        lambda: (
            not any(
                t.name in ("vetlayer-proxy-in", "vetlayer-proxy-out") and t.is_alive()
                for t in threading.enumerate()
            )
        ),
        timeout=10,
        what="the proxy's threads to end",
    )
    return Driven(
        outcome, b"".join(received), state["written"], state["sent"], state["failed_at"], elapsed
    )
