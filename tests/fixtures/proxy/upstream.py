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
  tail     write one response of 150 kB and exit
  late     read stdin to EOF, wait one second, answer, exit 0
  big      read stdin to EOF, then write one line of 2 MB
  canned   answer each stdin line with the next entry of the JSON list in PROXY_CANNED,
           then read stdin to EOF
  records  write what it reads from stdin to the file PROXY_RECEIVED until EOF, and answer each
           line with the next line of the file PROXY_ANSWERS, byte for byte
  closes   read one line, write `before`, close stdin, wait for the file PROXY_GATE_FILE,
           write `after`, exit 0
  flood    write 2 MB, then wait for a signal
  nostdin  close stdin, write `ready`, keep writing a line every 20 ms for a second, exit 5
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
    elif mode == "tail":
        data = b'{"jsonrpc":"2.0","id":1,"result":{"x":"' + b"a" * 150000 + b'"}}\n'
        view = memoryview(data)
        while view:
            view = view[os.write(1, view) :]
    elif mode == "late":
        while os.read(0, 65536):
            pass
        time.sleep(1.0)
        os.write(1, b"late-answer\n")
    elif mode == "big":
        while os.read(0, 65536):
            pass
        view = memoryview(b"x" * 2_000_000 + b"\n")
        while view:
            view = view[os.write(1, view) :]
    elif mode == "canned":
        import json

        answers = json.load(open(os.environ["PROXY_CANNED"]))
        buffer = b""
        for answer in answers:
            while b"\n" not in buffer:
                data = os.read(0, 65536)
                if not data:
                    return 0
                buffer += data
            _, _, buffer = buffer.partition(b"\n")
            if answer:
                os.write(1, answer.encode() + b"\n")
        while os.read(0, 65536):
            pass
    elif mode == "records":
        with open(os.environ["PROXY_ANSWERS"], "rb") as handle:
            answers = handle.read().splitlines(keepends=True)
        with open(os.environ["PROXY_RECEIVED"], "wb", buffering=0) as received:
            while data := os.read(0, 65536):
                received.write(data)
                count = data.count(b"\n")
                os.write(1, b"".join(answers[:count]))
                del answers[:count]
    elif mode == "closes":
        buffer = b""
        while b"\n" not in buffer:
            buffer += os.read(0, 65536)
        os.write(1, b'{"jsonrpc":"2.0","method":"notifications/before"}\n')
        os.close(0)
        deadline = time.monotonic() + 60
        while not os.path.exists(os.environ["PROXY_GATE_FILE"]) and time.monotonic() < deadline:
            time.sleep(0.01)
        os.write(1, b'{"jsonrpc":"2.0","method":"notifications/after"}\n')
    elif mode == "flood":
        view = memoryview(b"f" * 2_000_000)
        while view:
            view = view[os.write(1, view) :]
        while True:
            time.sleep(1)
    elif mode == "nostdin":
        os.close(0)
        os.write(1, b"ready\n")
        for _ in range(50):
            os.write(1, b"line\n")
            time.sleep(0.02)
        return 5
    elif mode == "lingers":
        os.close(1)
        while True:
            time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
