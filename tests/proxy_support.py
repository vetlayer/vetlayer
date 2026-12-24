"""Helpers for the proxy tests: run the proxy as a subprocess and wait for things boundedly."""

import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = ROOT / "tests" / "fixtures" / "proxy" / "upstream.py"
BIKESHOP = ROOT / "examples" / "bikeshop" / "server.py"
WAIT = 30.0


def upstream_command(mode: str) -> str:
    return shlex.join([sys.executable, str(UPSTREAM), mode])


def proxy_argv(command: str, directory: Path) -> list[str]:
    return [sys.executable, "-m", "vetlayer", "proxy", "--stdio", command, "--dir", str(directory)]


def start_proxy(
    command: str, directory: Path, *, env: dict[str, str] | None = None
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        proxy_argv(command, directory),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, **(env or {})},
    )


def run_proxy(
    command: str,
    directory: Path,
    data: bytes = b"",
    *,
    env: dict[str, str] | None = None,
    timeout: float = WAIT,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        proxy_argv(command, directory),
        input=data,
        capture_output=True,
        env={**os.environ, **(env or {})},
        timeout=timeout,
    )


def run_direct(mode: str, data: bytes, *, timeout: float = WAIT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(UPSTREAM), mode], input=data, capture_output=True, timeout=timeout
    )


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until(condition, timeout: float = WAIT, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.01)


def read_pid(path: Path) -> int:
    wait_until(lambda: path.exists() and path.read_text() != "", what="the upstream's pid file")
    return int(path.read_text())


def assert_dead(pid: int) -> None:
    wait_until(lambda: not alive(pid), what=f"process {pid} to be gone")


def read_line(stream, timeout: float = WAIT) -> bytes:
    """One line from a pipe, bounded: a reader thread would outlive a failed test."""
    import select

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
