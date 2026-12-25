"""Stand in front of a Python program and write down every byte it is sent.

    tee_stdin.py PID_FILE LOG PROGRAM [ARG ...]

This process writes its pid to PID_FILE and starts PROGRAM with its own stdout. Everything it
reads from stdin is appended to the file LOG, then written to the program, so LOG is all the
program ever received. At the end of its input it closes the program's input and ends with the
program's exit code. The program is in this process's group.
"""

import os
import subprocess
import sys

with open(sys.argv[1], "w") as handle:
    handle.write(str(os.getpid()))
log = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
child = subprocess.Popen([sys.executable, *sys.argv[3:]], stdin=subprocess.PIPE, bufsize=0)
assert child.stdin is not None
sink = child.stdin.fileno()
try:
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        os.write(log, data)
        view = memoryview(data)
        while view:
            view = view[os.write(sink, view) :]
except BrokenPipeError:
    pass
finally:
    child.stdin.close()
sys.exit(child.wait())
