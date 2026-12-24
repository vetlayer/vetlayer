"""scripts/check_release_tag.py accepts exactly `v` plus the version in pyproject.toml."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_release_tag.py"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def check(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=ROOT
    )


def test_the_matching_tag_passes_with_one_line():
    result = check("--tag", f"v{VERSION}")
    assert result.returncode == 0
    assert result.stdout.count("\n") == 1 and VERSION in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    "tag",
    [
        VERSION,
        "v0.1.1",
        f"v{VERSION} ",
        f"V{VERSION}",
        f"v{VERSION}rc1",
        "",
        "--rehearsal",
        "--tag",
        f"-v{VERSION}",
    ],
)
def test_any_other_tag_fails_naming_both(tag):
    result = check("--tag", tag)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.count("\n") == 1
    assert f"v{VERSION}" in result.stderr
    assert tag.strip() in result.stderr


def test_a_long_tag_with_control_characters_is_one_short_line():
    tag = ("v1\n\x1b[31m\r\x07\t" * 100)[:500]
    result = check("--tag", tag)
    assert result.returncode == 1
    assert result.stderr.count("\n") == 1
    assert len(result.stderr) <= 200
    assert all(c.isprintable() for c in result.stderr.rstrip("\n"))
    assert "\x1b" not in result.stderr


def test_the_rehearsal_prints_the_version_and_passes():
    result = check("--rehearsal")
    assert result.returncode == 0
    assert VERSION in result.stdout and result.stdout.count("\n") == 1


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--tag",),
        ("--tag", "v0.1.0", "extra"),
        ("v0.1.0",),
        ("--rehearsal", "--rehearsal"),
        ("--rehearsal", "v0.1.0"),
        ("--other",),
    ],
)
def test_a_wrong_number_of_arguments_is_a_usage_error(args):
    result = check(*args)
    assert result.returncode == 2
    assert result.stderr.startswith("usage:")
    assert result.stdout == ""
