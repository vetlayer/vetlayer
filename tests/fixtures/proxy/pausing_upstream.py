"""A raw upstream that reads its stdin only when it is told to, and writes down what it reads.

    pausing_upstream.py LOG GATES STEP [STEP ...]

It writes its pid to the file named by PROXY_PID_FILE, then `ready` to stdout, and carries out
the steps in order. Every byte it reads is appended to the file LOG at once.

  wait:NAME            wait, bounded, for the file GATES/NAME
  write                write one line to stdout; that nobody reads it is no error
  trickle:STEP:TIME    read 10 bytes every STEP seconds for TIME seconds
  read                 read to the end of the input
  ignore               ignore SIGTERM from here on
  child                start a process in a session of its own that keeps the stdin open and does
                       not read it, and write its pid to GATES/child
  stay                 wait for a signal

It exits with code 0 after the last step.
"""

import contextlib
import os
import signal
import subprocess
import sys
import time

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
    os.write(1, b"ready\n")
    for step in sys.argv[3:]:
        name, *values = step.split(":")
        if name == "wait":
            wait_for(os.path.join(gates, values[0]))
        elif name == "write":
            with contextlib.suppress(BrokenPipeError):
                os.write(1, b'{"jsonrpc":"2.0","method":"notifications/message"}\n')
        elif name == "trickle":
            pause, seconds = map(float, values)
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                os.write(log, os.read(0, 10))
                time.sleep(pause)
        elif name == "read":
            while data := os.read(0, 65536):
                os.write(log, data)
        elif name == "ignore":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        elif name == "child":
            quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            wait = "import time, sys; time.sleep(float(sys.argv[1]))"
            command = [sys.executable, "-c", wait, str(BOUND), "pausing_upstream.py"]
            child = subprocess.Popen(command, start_new_session=True, **quiet)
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
