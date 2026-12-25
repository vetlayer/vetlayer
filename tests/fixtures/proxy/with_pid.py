"""Write this process's pid to the file argv[1], then become the Python program argv[2:].

The program keeps the pid, so the file names the server itself and a test can see it gone.
"""

import os
import sys

with open(sys.argv[1], "w") as handle:
    handle.write(str(os.getpid()))
os.execv(sys.executable, [sys.executable, *sys.argv[2:]])
