"""Helpers for the proxy tests: run the proxy as a subprocess and wait for things boundedly.

Every wait has a bound, and every process a helper starts is killed in a `finally` from its
pid file, so a failing test leaves nothing behind. `STARTED` records the upstream pids the
helpers saw; the session fixture in `conftest.py` checks that none of them is alive at the end.
"""

import os
import select
import shlex
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = ROOT / "tests" / "fixtures" / "proxy" / "upstream.py"
BIKESHOP = ROOT / "examples" / "bikeshop" / "server.py"
WAIT = 30.0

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
