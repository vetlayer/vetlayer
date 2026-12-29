"""`vetlayer report`, `lint --from-recording` and `playbook test --dir` say on stderr how many
session files of the folder the index left out, as files that could not be read or that hold no
recording, in every run over such an index; and R8 does not say that no call returned an error
when it could not see every session file."""

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from index_sessions import OK, initialize
from recording import Session, tool
from test_cli import invoke

import vetlayer.report as report_module
from vetlayer.index import reindex
from vetlayer.record import Allowlist
from vetlayer.report import NO_SESSION, files_left_out_line, left_out_line, over_cap_line
from vetlayer.rules import r8
from vetlayer.rules.recorded import ErrorFact, Recorded

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP = ROOT / "tests" / "fixtures" / "bikeshop.json"
PLAYBOOK = ROOT / "examples" / "bikeshop" / "playbooks" / "triage-a-ticket.md"
KEEP = Allowlist.parse(["*:error.message"])


def report(directory):
    return invoke("report", "--dir", str(directory))


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


def playbook(directory):
    return invoke(
        "playbook", "test", str(PLAYBOOK), "--file", str(BIKESHOP), "--dir", str(directory)
    )


def report_json(directory):
    return invoke("report", "--dir", str(directory), "--json")


def lint_json(directory):
    return lint(directory, "--format", "json")


def playbook_json(directory):
    return invoke(
        "playbook",
        "test",
        str(PLAYBOOK),
        "--file",
        str(BIKESHOP),
        "--dir",
        str(directory),
        "--json",
    )


each_command = pytest.mark.parametrize(
    "command", [report, lint, playbook], ids=["report", "lint", "playbook"]
)


def erring(directory, message="denied now"):
    """A session whose one call is answered with an error, its message kept."""
    made = Session(directory, allowlist=KEEP)
    initialize(made)
    made.list_tools([tool("delete_ticket", ["ticket_id"])])
    made.result(
        made.call("delete_ticket", {"ticket_id": "t1"}),
        error={"code": -32000, "message": message},
    )
    made.close()
    return made.recorder.path


def plain(directory):
    """A session whose one call is answered without an error."""
    made = Session(directory)
    initialize(made)
    made.list_tools([tool("get_tickets", ["status"])])
    made.result(made.call("get_tickets", {"status": "open"}), OK)
    made.close()
    return made.recorder.path


def unreadable(path):
    """Take the read bit from `path`; skip the test when the process can read it anyway."""
    path.chmod(0)
    if os.access(path, os.R_OK):
        path.chmod(0o600)
        pytest.skip("files are readable whatever their mode here")


@pytest.fixture
def rebuilds(monkeypatch):
    seen = []

    def counted(directory):
        seen.append(directory)
        return reindex(directory)

    monkeypatch.setattr(report_module, "reindex", counted)
    return seen


@pytest.fixture
def one_unreadable(tmp_path):
    """Two sessions; the file of the one with the error cannot be read."""
    directory = tmp_path / "rec"
    plain(directory)
    path = erring(directory)
    unreadable(path)
    yield directory
    path.chmod(0o600)


# The line


def test_the_line_is_pinned():
    assert files_left_out_line(1, 2) == (
        "vetlayer: Session files left out of the index because they could not be read as a "
        "recording: 1 of 2."
    )


@pytest.mark.parametrize(
    "command",
    [report, lint, playbook, report_json, lint_json, playbook_json],
    ids=["report", "lint", "playbook", "report json", "lint json", "playbook json"],
)
def test_a_file_that_cannot_be_read_is_said_in_every_run(one_unreadable, command, rebuilds):
    first = command(one_unreadable)
    assert first.stderr == files_left_out_line(1, 2) + "\n"
    assert rebuilds == [one_unreadable]
    again = command(one_unreadable)
    assert again.stderr == files_left_out_line(1, 2) + "\n"
    assert again.stdout == first.stdout and again.exit_code == first.exit_code
    assert rebuilds == [one_unreadable]


@each_command
def test_a_file_made_unreadable_after_the_index_was_built_is_said(tmp_path, command):
    directory = tmp_path / "rec"
    plain(directory)
    path = erring(directory)
    assert command(directory).stderr == ""
    unreadable(path)
    try:
        result = command(directory)
    finally:
        path.chmod(0o600)
    assert result.stderr == files_left_out_line(1, 2) + "\n"


@each_command
def test_with_every_file_readable_nothing_is_said(tmp_path, command):
    directory = tmp_path / "rec"
    plain(directory)
    erring(directory)
    assert command(directory).stderr == ""
    assert command(directory).stderr == ""


@each_command
def test_a_file_that_holds_no_recording_is_counted_with_them(tmp_path, command):
    directory = tmp_path / "rec"
    plain(directory)
    erring(directory)
    (directory / "sessions" / "notes.jsonl").write_text("not a recording\n")
    (directory / "sessions" / "notes.txt").write_text("not a session file\n")
    assert command(directory).stderr == files_left_out_line(1, 3) + "\n"


@pytest.mark.parametrize("command", [report, lint], ids=["report", "lint"])
def test_past_the_cap_the_two_lines_do_not_count_a_file_twice(tmp_path, monkeypatch, command):
    directory = tmp_path / "rec"
    for _ in range(3):
        plain(directory)
    first = sorted((directory / "sessions").iterdir())[0]
    unreadable(first)
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    try:
        result = command(directory)
    finally:
        first.chmod(0o600)
    assert result.stderr == f"{over_cap_line(3, 2)}\n{files_left_out_line(1, 2)}\n"


def test_playbook_test_past_the_cap_counts_the_files_the_index_reads(tmp_path, monkeypatch):
    directory = tmp_path / "rec"
    for _ in range(3):
        plain(directory)
    first = sorted((directory / "sessions").iterdir())[0]
    unreadable(first)
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    try:
        result = playbook(directory)
    finally:
        first.chmod(0o600)
    assert result.stderr == files_left_out_line(1, 2) + "\n"


@each_command
def test_without_a_sessions_folder_nothing_is_said(tmp_path, command):
    directory = tmp_path / "rec"
    plain(directory)
    erring(directory)
    (directory / "sessions" / "notes.jsonl").write_text("not a recording\n")
    command(directory)
    for path in (directory / "sessions").iterdir():
        path.unlink()
    (directory / "sessions").rmdir()
    assert command(directory).stderr == ""


def test_lint_says_it_when_no_session_row_can_be_used_either(one_unreadable):
    lint(one_unreadable)
    database = sqlite3.connect(one_unreadable / "index.db")
    database.execute("UPDATE sessions SET tool_calls = 'many'")
    database.commit()
    database.close()
    result = lint(one_unreadable)
    assert "No recorded session was read, so R8, R12 and R14 were not checked." in result.stdout
    assert result.stderr == f"{files_left_out_line(1, 2)}\n{left_out_line(1)}\n"


@pytest.mark.parametrize("command", [report, playbook], ids=["report", "playbook"])
def test_the_line_comes_before_the_line_of_rows_left_out(one_unreadable, command):
    command(one_unreadable)
    database = sqlite3.connect(one_unreadable / "index.db")
    database.execute("UPDATE calls SET tool = X'0102'")
    database.commit()
    database.close()
    assert command(one_unreadable).stderr == f"{files_left_out_line(1, 2)}\n{left_out_line(1)}\n"


@each_command
def test_a_recording_under_a_name_that_is_not_its_own_is_counted(tmp_path, command):
    directory = tmp_path / "rec"
    path = plain(directory)
    shutil.copy(path, directory / "sessions" / "s_copy.jsonl")
    assert command(directory).stderr == (
        "vetlayer: Session files left out of the index because they could not be read as a "
        "recording: 1 of 2.\n"
    )


@pytest.mark.parametrize("command", [lint, playbook], ids=["lint", "playbook"])
def test_with_every_file_left_out_the_line_comes_before_the_refusal(tmp_path, command):
    directory = tmp_path / "rec"
    first = plain(directory)
    second = erring(directory)
    (directory / "sessions" / "notes.jsonl").write_text("not a recording\n")
    unreadable(first)
    second.chmod(0)
    try:
        result = command(directory)
    finally:
        first.chmod(0o600)
        second.chmod(0o600)
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == f"{files_left_out_line(3, 3)}\nvetlayer: {NO_SESSION}\n"


@pytest.mark.parametrize(
    "command",
    [lint, playbook, lint_json, playbook_json],
    ids=["lint", "playbook", "lint json", "playbook json"],
)
def test_with_every_file_left_out_past_the_cap_the_refusal_says_the_cap_first(
    tmp_path, monkeypatch, command
):
    directory = tmp_path / "rec"
    (directory / "sessions").mkdir(parents=True)
    for name in ("a", "b", "c"):
        (directory / "sessions" / f"{name}.jsonl").write_text("not a recording\n")
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    result = command(directory)
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == (
        f"{over_cap_line(3, 2)}\n{files_left_out_line(2, 2)}\nvetlayer: {NO_SESSION}\n"
    )


@pytest.mark.parametrize(
    "command",
    [lint, playbook, lint_json, playbook_json],
    ids=["lint", "playbook", "lint json", "playbook json"],
)
def test_with_every_file_left_out_at_the_cap_the_refusal_has_no_cap_line(
    tmp_path, monkeypatch, command
):
    directory = tmp_path / "rec"
    (directory / "sessions").mkdir(parents=True)
    for name in ("a", "b"):
        (directory / "sessions" / f"{name}.jsonl").write_text("not a recording\n")
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    result = command(directory)
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == f"{files_left_out_line(2, 2)}\nvetlayer: {NO_SESSION}\n"


GOOD_ERROR = (
    "No ticket has that ticket_id. Call get_tickets to list open tickets, then retry with one."
)


def tiles(markdown):
    rows = [line for line in markdown.splitlines() if line.startswith("| [R")]
    return {row.split("]")[0].lstrip("| ["): row.split("|")[3].strip() for row in rows}


def test_r8_that_ran_clean_with_files_left_out_is_clean_as_far_as_checked(tmp_path):
    directory = tmp_path / "rec"
    erring(directory, GOOD_ERROR)
    path = erring(directory, GOOD_ERROR)
    unreadable(path)
    try:
        text = lint(directory, "--format", "markdown").stdout
        html = lint(directory, "--format", "html").stdout
        verbose = lint(directory, "--verbose").stdout
    finally:
        path.chmod(0o600)
    assert tiles(text)["R8"] == "Clean as far as checked"
    assert tiles(text)["R12"] == tiles(text)["R14"] == "Clean"
    lead = "2 are clean, 1 is clean as far as checked, 9 need a tool list, and 2 need more"
    assert f"\n{lead}" in text and lead in html
    assert 'aria-label="R8, Errors are instructions: Clean as far as checked"' in html
    assert r8.DID_NOT_SEE_FILES in verbose and "3 of the 14 rules ran" in verbose


def test_the_help_of_report_says_the_line():
    out = " ".join(invoke("report", "--help").stdout.replace("\u2502", " ").split())
    assert (
        "When the index left out session files that could not be read as a recording, one line on "
        "stderr gives their number and the number of files the index reads."
    ) in out


# R8


def test_r8_does_not_say_there_were_no_errors_when_files_were_left_out(one_unreadable):
    text = lint(one_unreadable).stdout
    assert r8.NO_ERRORS not in text and r8.FILES_LEFT_OUT in text
    notes = json.loads(lint(one_unreadable, "--format", "json").stdout)["recordings"]["notes"]
    assert r8.NO_ERRORS not in notes and r8.FILES_LEFT_OUT in notes


def test_r8_runs_on_the_errors_it_read_and_says_it_did_not_see_every_file(tmp_path):
    directory = tmp_path / "rec"
    erring(directory)
    path = erring(directory)
    unreadable(path)
    try:
        text = lint(directory).stdout
        notes = json.loads(lint(directory, "--format", "json").stdout)["recordings"]["notes"]
    finally:
        path.chmod(0o600)
    assert "R8  Errors are instructions  (1 info)" in text
    assert r8.DID_NOT_SEE_FILES in text and r8.DID_NOT_SEE_FILES in notes


EXPECTED_ALONE = (
    "recordings: no tool list was read\n"
    "\n"
    "R1 to R7, R9 and R11 need a tool list, which this run did not read.\n"
    "R8 was not checked: the index left out session files that could not be read as a "
    "recording, and the files it read give no error message with a number of words.\n"
    "\n"
    "No findings. 2 of the 14 rules ran (--verbose lists the rest). "
    "Exit code 0: no finding is critical.\n"
)


def test_the_lint_report_over_a_folder_with_a_file_left_out_is_the_expected_one(one_unreadable):
    result = lint(one_unreadable)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0,
        EXPECTED_ALONE,
        files_left_out_line(1, 2) + "\n",
    )
    data = json.loads(lint(one_unreadable, "--format", "json").stdout)["recordings"]
    assert data["notes"] == [
        "R1 to R7, R9 and R11 need a tool list, which this run did not read.",
        r8.FILES_LEFT_OUT,
    ]
    assert data["rules_run"] == ["R12", "R14"]


def test_the_two_r8_sentences_are_pinned():
    assert r8.FILES_LEFT_OUT == (
        "R8 was not checked: the index left out session files that could not be read as a "
        "recording, and the files it read give no error message with a number of words."
    )
    assert r8.DID_NOT_SEE_FILES == (
        "R8 did not see every session file: the index left out session files that could not be "
        "read as a recording."
    )


def recorded(errors, files_left_out=0, left_out=0):
    return Recorded(
        sessions=[1], answers=[], errors=errors, left_out=left_out, files_left_out=files_left_out
    )


@pytest.mark.parametrize("left_out", [0, 3])
def test_r8_with_files_left_out_and_no_error_says_the_files(left_out):
    assert r8.check(recorded([], 1, left_out), indexed=0).notes == (r8.FILES_LEFT_OUT,)
    assert r8.check(recorded([], 0, left_out), indexed=0).notes in (
        (r8.NO_ERRORS,),
        (r8.NO_ERRORS_PASSED_ON,),
    )


def test_r8_with_files_left_out_and_no_word_count_says_the_files():
    errors = [ErrorFact("t", None)]
    assert r8.check(recorded(errors, 1), indexed=1).notes == (r8.FILES_LEFT_OUT,)
    assert r8.check(recorded(errors, 0), indexed=1).notes == (r8.NO_WORD_COUNT,)


def test_r8_with_errors_the_index_counts_and_files_left_out_keeps_not_read():
    assert r8.check(recorded([], 1), indexed=2).notes == (r8.NOT_READ,)


def test_r8_that_ran_with_files_left_out_says_so_last():
    errors = [ErrorFact("t", 3, False, False), ErrorFact("t", None)]
    outcome = r8.check(recorded(errors, 2), indexed=3)
    assert outcome.checked
    assert outcome.notes == (r8.NOT_IN_FULL, r8.DID_NOT_SEE, r8.DID_NOT_SEE_FILES)
    assert r8.check(recorded(errors[:1], 0), indexed=1).notes == ()
