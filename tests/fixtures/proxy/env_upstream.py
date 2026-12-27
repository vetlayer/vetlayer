"""An upstream that writes down what it was started with, then copies stdin to stdout.

    env_upstream.py OUT [ARG ...]

The file OUT gets a JSON object with `argv`, the whole command line of this process, and `env`,
its whole environment. It writes its pid to the file named by PROXY_PID_FILE and ends at the end
of its input.
"""

import json
import os
import sys

with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump({"argv": sys.orig_argv, "env": dict(os.environ)}, handle)
pid_file = os.environ.get("PROXY_PID_FILE")
if pid_file:
    with open(pid_file, "w") as handle:
        handle.write(str(os.getpid()))
while True:
    data = os.read(0, 65536)
    if not data:
        break
    os.write(1, data)
