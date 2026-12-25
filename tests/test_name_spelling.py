"""The product's name is written in two ways.

A person reads `VetLayer`, with a capital V and a capital L. A machine reads `vetlayer`: the
package, the command, the `.vetlayer` folder, the key in session files, the user agent, the domain,
the repository and the `VETLAYER_` variables. The spelling with a capital V and a small l is
neither, and no tracked file carries it, except `CLAUDE.md` and the files under `.claude/`, which
the maintainer edits.
"""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# The forbidden spelling, built from two pieces so that this file does not hold it.
FORBIDDEN = ("V" + "etlayer").encode()
EXEMPT_FILE = "CLAUDE.md"
EXEMPT_DIR = ".claude/"


def tracked_files(root: Path = ROOT) -> list[str]:
    done = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True, timeout=60
    )
    return [name.decode() for name in done.stdout.split(b"\0") if name]


def is_exempt(name: str) -> bool:
    return name == EXEMPT_FILE or name.startswith(EXEMPT_DIR)


def offenders(files: list[str], read) -> list[str]:
    """The files, outside the exempt ones, whose bytes hold the forbidden spelling."""
    return [name for name in files if not is_exempt(name) and FORBIDDEN in read(name)]


def test_the_check_finds_the_forbidden_spelling_and_only_that():
    texts = {
        "bad.md": b"# " + FORBIDDEN + b" report\n",
        "inside.txt": b"x-" + FORBIDDEN + b"-probe",
        "good.md": b"VetLayer vetlayer VETLAYER_HOME .vetlayer vetlayer.dev",
        "CLAUDE.md": FORBIDDEN,
        ".claude/agents/a.md": FORBIDDEN,
    }
    assert offenders(list(texts), texts.__getitem__) == ["bad.md", "inside.txt"]


def test_no_tracked_file_holds_the_forbidden_spelling():
    if shutil.which("git") is None:
        pytest.skip("git is not installed, so the tracked files cannot be listed")
    if not (ROOT / ".git").exists():
        pytest.skip("this is not a git checkout, so the tracked files cannot be listed")
    files = tracked_files()
    assert files, "git lists no tracked files"
    found = offenders(files, lambda name: (ROOT / name).read_bytes())
    assert not found, "the name is written VetLayer; these files hold the other spelling:\n" + (
        "\n".join(found)
    )


def test_the_command_a_machine_reads_stays_lowercase():
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts == {"vetlayer": "vetlayer.cli:app"}


def test_the_default_recording_folder_stays_lowercase():
    env = {**os.environ, "COLUMNS": "200", "NO_COLOR": "1"}
    done = subprocess.run(
        [sys.executable, "-m", "vetlayer", "report", "--help"],
        capture_output=True,
        env=env,
        timeout=60,
    )
    assert re.search(rb"\[default: \.vetlayer\]", done.stdout)
