"""`playbook test --dir` over a folder with more session files than the index reads: the line
that says so on stderr, as `report` and `lint --from-recording` print it, and nothing else of
the run changed."""

import json
import shutil
import sqlite3

import pytest
from test_cli import invoke
from test_report_left_out_files import (
    BIKESHOP,
    PLAYBOOK,
    lint,
    plain,
    playbook,
    playbook_json,
    report,
    unreadable,
)

from vetlayer.report import files_left_out_line, left_out_line, over_cap_line

CAP = 2
each_output = pytest.mark.parametrize("command", [playbook, playbook_json], ids=["text", "json"])


@pytest.fixture
def cap(monkeypatch):
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", CAP)


def sessions(directory, count):
    """`count` sessions in `directory`, each with one call that returns no error; their files
    in name order."""
    for _ in range(count):
        plain(directory)
    return sorted((directory / "sessions").iterdir())


@each_output
def test_past_the_cap_the_line_is_said_and_the_run_is_that_of_the_files_read(
    tmp_path, cap, command
):
    over = tmp_path / "over"
    files = sessions(over, CAP + 1)
    read = tmp_path / "read"
    (read / "sessions").mkdir(parents=True)
    for path in files[:CAP]:
        shutil.copy(path, read / "sessions" / path.name)
    result = command(over)
    alone = command(read)
    assert result.stderr == over_cap_line(CAP + 1, CAP) + "\n"
    assert alone.stderr == ""
    assert (result.exit_code, result.stdout) == (alone.exit_code, alone.stdout)
    assert command(over).stderr == result.stderr


def test_past_the_cap_the_json_report_is_json_alone_and_counts_the_sessions_read(tmp_path, cap):
    directory = tmp_path / "rec"
    sessions(directory, CAP + 1)
    result = playbook_json(directory)
    assert json.loads(result.stdout)["sessions"]["total"] == CAP


@each_output
def test_the_cap_line_comes_before_the_files_left_out_and_the_rows_left_out(tmp_path, cap, command):
    directory = tmp_path / "rec"
    first = sessions(directory, CAP + 1)[0]
    unreadable(first)
    try:
        command(directory)
        database = sqlite3.connect(directory / "index.db")
        database.execute("UPDATE calls SET tool = X'0102'")
        database.commit()
        database.close()
        result = command(directory)
    finally:
        first.chmod(0o600)
    assert result.stderr == (
        f"{over_cap_line(CAP + 1, CAP)}\n{files_left_out_line(1, CAP)}\n{left_out_line(1)}\n"
    )


@each_output
@pytest.mark.parametrize("count", [CAP, CAP - 1], ids=["at the cap", "under the cap"])
def test_at_the_cap_and_under_it_nothing_is_said(tmp_path, cap, command, count):
    directory = tmp_path / "rec"
    sessions(directory, count)
    result = command(directory)
    assert (result.exit_code, result.stderr) == (0, "")


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_without_dir_nothing_is_said(tmp_path, cap, flags):
    sessions(tmp_path / "rec", CAP + 1)
    result = invoke("playbook", "test", str(PLAYBOOK), "--file", str(BIKESHOP), *flags)
    assert (result.exit_code, result.stderr) == (0, "")


def test_the_three_commands_print_the_same_cap_line_over_the_same_folder(tmp_path, cap):
    directory = tmp_path / "rec"
    sessions(directory, CAP + 1)
    lines = {command(directory).stderr for command in (report, lint, playbook)}
    assert lines == {over_cap_line(CAP + 1, CAP) + "\n"}


def test_the_help_of_playbook_test_says_the_line_as_that_of_report_does():
    sentence = (
        "When the folder holds more session files than the index reads, one line on stderr "
        "gives both counts."
    )
    for command in (["report"], ["playbook", "test"]):
        out = " ".join(invoke(*command, "--help").stdout.replace("\u2502", " ").split())
        assert sentence in out


def test_the_help_of_playbook_test_says_the_files_left_out_after_the_cap_as_report_does():
    cap = (
        "When the folder holds more session files than the index reads, one line on stderr "
        "gives both counts."
    )
    left_out = (
        "When the index left out session files that could not be read as a recording, one line "
        "on stderr gives their number and the number of files the index reads."
    )
    for command in (["report"], ["playbook", "test"]):
        out = " ".join(invoke(*command, "--help").stdout.replace("\u2502", " ").split())
        assert f"{cap} {left_out}" in out
