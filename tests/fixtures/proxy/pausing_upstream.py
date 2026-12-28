"""A raw upstream that reads its stdin only when it is told to, and writes down what it reads.

    pausing_upstream.py LOG GATES STEP [STEP ...]

It writes its pid to the file named by PROXY_PID_FILE, carries out the steps `ignore` and `term`
that come first, writes `ready` to stdout, and carries out the other steps in order. Every byte it
reads is appended to the file LOG at once.

  ignore               ignore SIGTERM
  term                 do not end at SIGTERM, but let `sigterm` see it
  wait:NAME            wait, bounded, for the file GATES/NAME
  write                write one line to stdout; that nobody reads it is no error
  take                 read as many bytes as the file GATES/count says
  trickle:STEP:TIME    read 10 bytes every STEP seconds for TIME seconds, or to the end of the
                       input, and write to GATES/last a moment just before the last read
  read                 read to the end of the input
  sigterm              wait for SIGTERM
  child                start a process in a session of its own that keeps the stdin open and does
                       not read it, and write its pid to GATES/child
  heir                 start one in this process's group that keeps the stdout open too
  stay                 wait for a signal

It exits with code 0 after the last step.
"""

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

BOUND = 120.0


def wait_for(path: str) -> None:
    deadline = time.monotonic() + BOUND
    while not os.path.exists(path):
        if time.monotonic() > deadline:
            sys.exit(9)
        time.sleep(0.005)


def main() -> int:
    log = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    gates = sys.argv[2]
    with open(os.environ["PROXY_PID_FILE"], "w") as handle:
        handle.write(str(os.getpid()))
    steps = sys.argv[3:]
    while steps and steps[0] in ("ignore", "term"):
        if steps.pop(0) == "ignore":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        else:
            signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    os.write(1, b"ready\n")
    for step in steps:
        name, *values = step.split(":")
        if name == "wait":
            wait_for(os.path.join(gates, values[0]))
        elif name == "write":
            with contextlib.suppress(BrokenPipeError):
                os.write(1, b'{"jsonrpc":"2.0","method":"notifications/message"}\n')
        elif name == "take":
            left = int(Path(gates, "count").read_text())
            while left and (data := os.read(0, left)):
                os.write(log, data)
                left -= len(data)
        elif name == "trickle":
            pause, seconds = map(float, values)
            end = time.monotonic() + seconds
            last = os.open(os.path.join(gates, "last"), os.O_WRONLY | os.O_CREAT, 0o600)
            while (moment := time.monotonic()) < end and (data := os.read(0, 10)):
                os.write(log, data)
                os.pwrite(last, f"{moment:020.6f}".encode(), 0)
                time.sleep(pause)
        elif name == "read":
            while data := os.read(0, 65536):
                os.write(log, data)
        elif name == "sigterm":
            signal.sigwait({signal.SIGTERM})
        elif name in ("child", "heir"):
            own = name == "child"
            quiet = {"stdout": subprocess.DEVNULL if own else None, "stderr": subprocess.DEVNULL}
            wait = "import time, sys; time.sleep(float(sys.argv[1]))"
            command = [sys.executable, "-c", wait, str(BOUND), "pausing_upstream.py"]
            child = subprocess.Popen(command, start_new_session=own, **quiet)
            with open(os.path.join(gates, "child"), "w") as handle:
                handle.write(str(child.pid))
        elif name == "stay":
            while True:
                signal.pause()
        else:
            raise SystemExit(f"no step {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
