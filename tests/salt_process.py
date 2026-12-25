"""Processes that make a salt and can be stopped at one point while they do.

Run as a script, this is `load_salt` or the proxy command with one change, named by STAGE:

    python salt_process.py STAGE READY GO load DIRECTORY [DIRECTORY ...]
    python salt_process.py STAGE READY GO proxy PROXY_ARGUMENT ...

A stage in `HOLDS` stops the process once, at that point of making the salt: it writes one byte
to the descriptor READY and then reads the descriptor GO, which ends when the last writer of
that pipe closes it. A stage in `FAILURES` makes one call of the salt's own steps fail instead,
and `free` changes nothing. `load` prints, per directory, the salt in hexadecimal or the name
of the exception; GO is then a comma list with one descriptor per directory. GO is an empty
word when nothing is held.
"""

import errno
import os
import select
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from vetlayer import record

SCRIPT = Path(__file__).resolve()
HOLDS = ("entry", "made", "half", "written", "linked")
FAILURES = {
    "link-fails": ("link", errno.EPERM),
    "write-fails": ("write", errno.ENOSPC),
    "fsync-fails": ("fsync", errno.EIO),
    "unlink-fails": ("unlink", errno.EACCES),
}


class Seam:
    """The `os` module as `record` sees it, with some functions replaced."""

    def __init__(self, **replaced: object) -> None:
        self.__dict__.update(replaced)

    def __getattr__(self, name: str) -> object:
        return getattr(os, name)


def failing(number: int) -> Callable[..., None]:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError(number, os.strerror(number))

    return fail


def held(stage: str, hold: Callable[[], None]) -> Seam:
    """The seam that calls `hold` when the file is made, half written, written or linked."""

    def make(path, flags, mode=0o777, **options):
        descriptor = os.open(path, flags, mode, **options)
        if flags & os.O_CREAT:
            hold()
        return descriptor

    def write_half(descriptor, data):
        written = os.write(descriptor, data[: max(1, len(data) // 2)])
        hold()
        return written

    def hold_then_link(source, target, **options):
        hold()
        os.link(source, target, **options)

    def link_then_hold(source, target, **options):
        os.link(source, target, **options)
        hold()

    return {
        "made": Seam(open=make),
        "half": Seam(write=write_half),
        "written": Seam(link=hold_then_link),
        "linked": Seam(link=link_then_hold),
    }[stage]


def _main(stage: str, ready: int, go: list[int], what: str, arguments: list[str]) -> None:
    def hold() -> None:
        if go:
            gate = go.pop(0)
            os.write(ready, b"r")
            os.read(gate, 1)

    load = record.load_salt
    seam = None
    if stage in FAILURES:
        name, number = FAILURES[stage]
        seam = Seam(**{name: failing(number)})
    elif stage in HOLDS and stage != "entry":
        seam = held(stage, hold)

    def load_salt(directory: Path) -> bytes:
        if stage == "entry":
            hold()
        if seam is None:
            return load(directory)
        record.os = seam
        try:
            return load(directory)
        finally:
            record.os = os

    if what == "proxy":
        from vetlayer.cli import app
        from vetlayer.proxy import stdio

        stdio.load_salt = load_salt
        sys.argv = ["vetlayer", "proxy", *arguments]
        app(prog_name="vetlayer")
        return
    for directory in arguments:
        try:
            print(load_salt(Path(directory)).hex(), flush=True)
        except Exception as error:
            print(type(error).__name__, flush=True)


class Gates:
    """The pipes that hold processes: `ready` counts who has arrived, `open` lets them go."""

    def __init__(self, count: int = 1) -> None:
        self.ready_r, self.ready_w = os.pipe()
        self.pipes = [os.pipe() for _ in range(count)]
        self.closed: set[int] = set()

    def argv(self, stage: str, what: str, *arguments: object) -> list[str]:
        go = ",".join(str(reader) for reader, _ in self.pipes)
        words = [stage, str(self.ready_w), go, what, *(str(a) for a in arguments)]
        return [sys.executable, str(SCRIPT), *words]

    def start(self, stage: str, what: str, *arguments: object, **options) -> subprocess.Popen:
        return subprocess.Popen(
            self.argv(stage, what, *arguments),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(self.ready_w, *(reader for reader, _ in self.pipes)),
            **options,
        )

    def wait_for(self, *processes: subprocess.Popen, timeout: float) -> None:
        """Return once each process has arrived; fail when one ends or `timeout` passes first."""
        deadline = time.monotonic() + timeout
        arrived = 0
        while arrived < len(processes):
            ended = any(process.poll() is not None for process in processes)
            if select.select([self.ready_r], [], [], 0 if ended else 0.1)[0]:
                arrived += len(os.read(self.ready_r, len(processes) - arrived))
                continue
            assert not ended, "a process ended before it came to the gate"
            assert time.monotonic() < deadline, "timed out waiting for a process at the gate"

    def open(self, index: int = 0) -> None:
        self._close(self.pipes[index][1])

    def _close(self, descriptor: int) -> None:
        if descriptor not in self.closed:
            self.closed.add(descriptor)
            os.close(descriptor)

    def close(self) -> None:
        for descriptor in (self.ready_r, self.ready_w, *(d for pair in self.pipes for d in pair)):
            self._close(descriptor)


@contextmanager
def gates(count: int = 1) -> Iterator[Gates]:
    made = Gates(count)
    try:
        yield made
    finally:
        made.close()


if __name__ == "__main__":
    _main(
        sys.argv[1],
        int(sys.argv[2]),
        [int(number) for number in sys.argv[3].split(",") if number],
        sys.argv[4],
        sys.argv[5:],
    )
