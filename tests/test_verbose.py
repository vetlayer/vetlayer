"""`vetlayer lint --verbose`: the rules that were not run and what each needs."""

import shlex
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vetlayer.cli import app

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"

NOT_RUN_BLOCK = (
    "Not run: 5 of the 14 rules need more than a tool list.\n"
    "  R8  Errors are instructions: needs recorded sessions, to read the error results "
    "tools return\n"
    "  R10  The agent can never do more than the person behind it: needs the server's auth "
    "configuration and recorded sessions\n"
    "  R12  Cap tool calls per session: needs recorded sessions, to count the calls in each\n"
    "  R13  A playbook ships only if the plain-text version works: needs a playbook and "
    "recorded sessions to run it against\n"
    "  R14  Bound every result: needs recorded sessions, to measure result sizes\n"
    "\n"
)


def invoke(*args: str):
    env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")}
    env.update(NO_COLOR="1", TERM="dumb")
    return CliRunner().invoke(app, list(args), env=env)


def test_the_bad_bike_shop_with_verbose_is_the_expected_file():
    result = invoke("lint", "--file", str(BIKESHOP), "--verbose")
    assert result.exit_code == 1
    assert result.stdout == (FIXTURES / "text" / "bikeshop_verbose.txt").read_text("utf-8")


def test_verbose_adds_the_block_after_the_last_group_and_changes_the_summary():
    plain = invoke("lint", "--file", str(BIKESHOP)).stdout.splitlines(keepends=True)
    verbose = invoke("lint", "--file", str(BIKESHOP), "--verbose").stdout
    body = "".join(plain[:-1])
    summary = plain[-1].replace(" (--verbose lists the rest)", "")
    assert verbose == body + NOT_RUN_BLOCK + summary
    assert " 9 of the 14 rules ran. Exit code 1: " in summary


def test_a_clean_surface_with_verbose():
    result = invoke("lint", "--file", str(CLEAN), "--verbose")
    assert result.exit_code == 0
    assert result.stdout == (
        "bikeshop: 11 tools\n\n"
        + NOT_RUN_BLOCK
        + "No findings. 9 of the 14 rules ran. Exit code 0: no finding is critical.\n"
    )


def test_verbose_goes_to_output_too(tmp_path):
    out = tmp_path / "r.txt"
    shown = invoke("lint", "--file", str(CLEAN), "--verbose")
    wrote = invoke("lint", "--file", str(CLEAN), "--verbose", "--output", str(out))
    assert wrote.stdout == ""
    assert out.read_text("utf-8") == shown.stdout


@pytest.mark.parametrize(
    "format_args",
    [["--format", "json"], ["--format", "markdown"], ["--format", "html"], ["--json"]],
    ids=["json", "markdown", "html", "json-flag"],
)
def test_verbose_is_refused_for_every_other_format_before_anything_is_read(format_args, tmp_path):
    marker = tmp_path / "started"
    command = shlex.join([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"])
    result = invoke("lint", "--stdio", command, "--verbose", *format_args)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "--verbose applies to the text format only." in " ".join(
        result.stderr.replace("│", " ").split()
    )
    assert "Traceback" not in result.stderr
    assert not marker.exists()


def test_verbose_is_allowed_with_format_text():
    result = invoke("lint", "--file", str(CLEAN), "--format", "text", "--verbose")
    assert result.exit_code == 0
    assert "Not run: 5 of the 14 rules" in result.stdout


def test_the_help_names_the_flag():
    result = invoke("lint", "--help")
    flat = " ".join(result.stdout.replace("│", " ").split())
    assert "--verbose" in flat
    assert "rules that were not run" in flat
