"""A small raw upstream for the proxy tests; the first argument picks its behaviour.

Every mode writes its pid to the file named by PROXY_PID_FILE when that variable is set.

  echo     copy stdin to stdout byte for byte until EOF
  stderr   write a marker to stderr, then behave as `echo`
  silent   read stdin until EOF and write nothing
  exit3    write one line and exit with code 3 without reading stdin
  sleeper  write `ready`, then wait for a signal
  stubborn write `ready`, ignore SIGTERM and stdin EOF, and never exit by itself
  chatty   write a line every 20 ms until stdout is closed
  lingers  close stdout, then wait for a signal
"""

import os
import signal
import sys
import time

MARKER = b"upstream stderr marker 7f3a\n"


def write_pid() -> None:
    path = os.environ.get("PROXY_PID_FILE")
    if path:
        with open(path, "w") as handle:
            handle.write(str(os.getpid()))


def echo() -> None:
    while True:
        data = os.read(0, 65536)
        if not data:
            return
        os.write(1, data)


def main() -> int:
    mode = sys.argv[1]
    write_pid()
    if mode == "echo":
        echo()
    elif mode == "stderr":
        os.write(2, MARKER)
        echo()
    elif mode == "silent":
        while os.read(0, 65536):
            pass
    elif mode == "exit3":
        os.write(1, b"bye\n")
        return 3
    elif mode == "sleeper":
        os.write(1, b"ready\n")
        while True:
            time.sleep(1)
    elif mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        os.write(1, b"ready\n")
        while True:
            time.sleep(1)
    elif mode == "chatty":
        try:
            while True:
                os.write(1, b'{"jsonrpc":"2.0","method":"notifications/ping"}\n')
                time.sleep(0.02)
        except OSError:
            return 0
    elif mode == "lingers":
        os.close(1)
        while True:
            time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
