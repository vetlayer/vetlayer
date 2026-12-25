"""The product's name is written in two ways.

A person reads `VetLayer`, with a capital V and a capital L. A machine reads `vetlayer`: the
package, the command, the `.vetlayer` folder, the key in session files, the user agent, the domain,
the repository and the `VETLAYER_` variables. The spelling with a capital V and a small l is
neither, and no tracked file carries it, except `CLAUDE.md` and the files under `.claude/`, which
the maintainer edits.
"""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from test_cli import invoke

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
    """The files, outside the exempt ones, whose path or bytes hold the forbidden spelling."""
    return [
        name
        for name in files
        if not is_exempt(name) and (FORBIDDEN in name.encode() or FORBIDDEN in read(name))
    ]


def test_the_check_finds_the_forbidden_spelling_and_only_that():
    texts = {
        "bad.md": b"# " + FORBIDDEN + b" report\n",
        "inside.txt": b"x-" + FORBIDDEN + b"-probe",
        "good.md": b"VetLayer vetlayer VETLAYER_HOME .vetlayer vetlayer.dev",
        "CLAUDE.md": FORBIDDEN,
        ".claude/agents/a.md": FORBIDDEN,
        "docs/CLAUDE.md": FORBIDDEN,
        "x/.claude/a.md": FORBIDDEN,
        "docs/" + FORBIDDEN.decode() + ".md": b"clean",
        ".claude/" + FORBIDDEN.decode() + ".md": b"clean",
    }
    assert offenders(list(texts), texts.__getitem__) == [
        "bad.md",
        "inside.txt",
        "docs/CLAUDE.md",
        "x/.claude/a.md",
        "docs/" + FORBIDDEN.decode() + ".md",
    ]


def git_files_or_skip() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("git is not installed, so the tracked files cannot be listed")
    if not (ROOT / ".git").exists():
        pytest.skip("this is not a git checkout, so the tracked files cannot be listed")
    return tracked_files()


def test_the_listing_covers_every_kind_of_file():
    files = git_files_or_skip()
    assert {
        "NOTICE",
        "pyproject.toml",
        "tests/golden/bikeshop.html",
        "tests/fixtures/report/expected.txt",
    } <= set(files)


def test_no_tracked_file_holds_the_forbidden_spelling():
    files = git_files_or_skip()
    assert files, "git lists no tracked files"
    found = offenders(files, lambda name: (ROOT / name).read_bytes())
    assert not found, "the name is written VetLayer; these files hold the other spelling:\n" + (
        "\n".join(found)
    )


def test_the_command_a_machine_reads_stays_lowercase():
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts == {"vetlayer": "vetlayer.cli:app"}


def test_the_default_recording_folder_stays_lowercase():
    done = invoke("report", "--help")
    assert done.exit_code == 0
    assert "[default: .vetlayer]" in done.stdout
