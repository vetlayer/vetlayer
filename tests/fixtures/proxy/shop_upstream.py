"""A raw upstream that writes down every byte it receives and answers each request.

    shop_upstream.py LOG [ANSWERS]

Every chunk read from stdin is appended to the file LOG at once, as it came, so LOG is all the
upstream ever received. Each complete line that is a JSON object with an `id` and a `method`
is answered: with the entry of the JSON object in the file ANSWERS whose key is the id written
as JSON (`"7"` for the id 7, `"\\"a\\""` for the id "a"), else with a result that names the
method. An entry is one of:

  a string            written as one line
  a list of strings   each written as one line, in order
  {"hex": "..."}      the bytes the hexadecimal digits stand for, written as they are
  {"pieces": [...], "gates": DIR}
                      the pieces written as they are, without a newline added; after piece i
                      the file DIR/wrote-i is created and, but for the last piece, the
                      upstream waits, bounded, for DIR/go-i
  {"last": "...", "gates": DIR}
                      the text written as it is, without a newline added, as the last thing
                      the upstream writes: it then closes its output and answers nothing more.
                      With "gates", the file DIR/wrote-last is created after the text and the
                      upstream waits, bounded, for DIR/go-last before it closes its output

Other lines get no answer. It writes its pid to the file named by PROXY_PID_FILE, and it ends
at the end of its input.
"""

import json
import os
import sys
import time

BOUND = 120.0


def write(data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(1, view) :]


def wait_for(path: str) -> None:
    deadline = time.monotonic() + BOUND
    while not os.path.exists(path):
        if time.monotonic() > deadline:
            sys.exit(9)
        time.sleep(0.005)


def answer(entry: object) -> bool:
    """Write one answer; False when the upstream closed its output with it."""
    if isinstance(entry, str):
        write(entry.encode() + b"\n")
    elif isinstance(entry, list):
        for line in entry:
            write(line.encode() + b"\n")
    elif "hex" in entry:
        write(bytes.fromhex(entry["hex"]))
    elif "last" in entry:
        write(entry["last"].encode())
        if "gates" in entry:
            open(os.path.join(entry["gates"], "wrote-last"), "w").close()
            wait_for(os.path.join(entry["gates"], "go-last"))
        os.close(1)
        return False
    else:
        pieces, gates = entry["pieces"], entry["gates"]
        for index, piece in enumerate(pieces):
            write(piece.encode())
            open(os.path.join(gates, f"wrote-{index}"), "w").close()
            if index < len(pieces) - 1:
                wait_for(os.path.join(gates, f"go-{index}"))
    return True


def main() -> int:
    log = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    answers = {}
    if len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8") as handle:
            answers = json.load(handle)
    pid_file = os.environ.get("PROXY_PID_FILE")
    if pid_file:
        with open(pid_file, "w") as handle:
            handle.write(str(os.getpid()))
    buffer = b""
    writing = True
    while True:
        data = os.read(0, 65536)
        if not data:
            return 0
        os.write(log, data)
        buffer += data
        while b"\n" in buffer:
            line, _, buffer = buffer.partition(b"\n")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict) or "id" not in message or "method" not in message:
                continue
            if not writing:
                continue
            key = json.dumps(message["id"])
            if key in answers:
                writing = answer(answers[key])
            else:
                reply = {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {"stub": message["method"]},
                }
                write(json.dumps(reply).encode() + b"\n")


if __name__ == "__main__":
    sys.exit(main())
