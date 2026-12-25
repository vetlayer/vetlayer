"""Answer each stdin line with the next entry of the JSON list in argv[1], when told to.

Before answering line i it creates `<dir>/read-i` (dir is argv[2]), then waits, bounded, for
`<dir>/go-i` to exist. It writes its pid to the file named by PROXY_PID_FILE.
"""

import json
import os
import sys
import time

answers = json.load(open(sys.argv[1]))
gates = sys.argv[2]
pid_file = os.environ.get("PROXY_PID_FILE")
if pid_file:
    with open(pid_file, "w") as handle:
        handle.write(str(os.getpid()))
buffer = b""
for index, answer in enumerate(answers):
    while b"\n" not in buffer:
        data = os.read(0, 65536)
        if not data:
            sys.exit(0)
        buffer += data
    _, _, buffer = buffer.partition(b"\n")
    open(os.path.join(gates, f"read-{index}"), "w").close()
    deadline = time.monotonic() + 60
    while not os.path.exists(os.path.join(gates, f"go-{index}")):
        if time.monotonic() > deadline:
            sys.exit(9)
        time.sleep(0.01)
    if answer:
        os.write(1, answer.encode() + b"\n")
