"""A directory with no recorded session is an error of `lint --from-recording` and of `playbook
test --dir`: one fixed sentence on stderr, nothing on stdout and exit 2. `vetlayer report` gives
its empty report for the same directories."""

import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
from index_sessions import make_session_rows_unusable
from report_sessions import day, started
from test_cli import invoke

import vetlayer.cli as cli_module
import vetlayer.report as report_module
from vetlayer.index import (
    CANNOT_READ,
    CANNOT_WRITE,
    LOCKED,
    UNUSABLE,
    ReindexError,
    is_session_file,
    reindex,
)
from vetlayer.playbook import PLAYBOOK_ERRORS
from vetlayer.report import NO_SESSION, ReportError, files_left_out_line, open_recordings_counted

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"
PLAYBOOK = FIXTURES.parent.parent / "examples/bikeshop/playbooks/triage-a-ticket.md"
FORMATS = ("text", "json", "markdown", "html")
REFUSED = (2, "", f"vetlayer: {NO_SESSION}\n")


def refused(directory):
    """The refusal for `directory`: the line of the session files the index left out, when its
    sessions folder holds any, and then the sentence."""
    sessions = directory / "sessions"
    count = (
        len([p for p in sessions.iterdir() if is_session_file(p.name)]) if sessions.is_dir() else 0
    )
    line = f"{files_left_out_line(count, count)}\n" if count else ""
    return (2, "", f"{line}vetlayer: {NO_SESSION}\n")


def empty(directory):
    directory.mkdir()
    return directory


def empty_sessions_folder(directory):
    (directory / "sessions").mkdir(parents=True)
    return directory


def files_that_are_no_session(directory):
    """Among them a real session under a name that is not its own, which the index skips."""
    sessions = empty_sessions_folder(directory) / "sessions"
    (sessions / "notes.txt").write_text("Call the shop.\n")
    (sessions / "blank.jsonl").write_text("")
    (sessions / "words.jsonl").write_text("not a session\n")
    shutil.copy(next((COMMITTED / "sessions").glob("*.jsonl")), sessions / "renamed.jsonl")
    return directory


def sessions_folder_itself(directory):
    shutil.copytree(COMMITTED, directory)
    return directory / "sessions"


def sessions_that_is_a_file(directory):
    empty(directory)
    (directory / "sessions").write_text("")
    return directory


def index_with_no_rows(directory):
    reindex(empty_sessions_folder(directory))
    (directory / "sessions").rmdir()
    assert (directory / "index.db").is_file()
    return directory


KINDS = (
    empty,
    empty_sessions_folder,
    files_that_are_no_session,
    sessions_folder_itself,
    sessions_that_is_a_file,
    index_with_no_rows,
)
each_kind = pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.__name__)


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


def playbook(directory, *args, file=PLAYBOOK, source=("--file", str(BIKESHOP))):
    return invoke("playbook", "test", str(file), *source, "--dir", str(directory), *args)


def outcome(result):
    return result.exit_code, result.stdout, result.stderr


each_command = pytest.mark.parametrize("command", [lint, playbook], ids=["lint", "playbook"])


def test_the_sentence_is_pinned():
    assert NO_SESSION == (
        "no recorded session could be read; give the directory that has the sessions folder "
        "in it, and check that its files can be read."
    )


# lint --from-recording


@each_kind
def test_lint_refuses_a_directory_with_no_recorded_session(tmp_path, kind):
    directory = kind(tmp_path / "rec")
    assert outcome(lint(directory)) == refused(directory)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("beside", [[], ["--file", str(BIKESHOP)], ["--file", str(CLEAN)]])
def test_lint_refuses_it_in_every_format_and_beside_a_file(tmp_path, fmt, beside):
    directory = empty(tmp_path / "rec")
    assert outcome(lint(directory, *beside, "--format", fmt)) == REFUSED
    assert list(directory.iterdir()) == []


@each_kind
def test_lint_refuses_it_before_a_server_is_started(tmp_path, kind):
    marker = tmp_path / "started"
    command = f"{sys.executable} -c \"open({str(marker)!r}, 'w').close()\""
    directory = kind(tmp_path / "rec")
    assert outcome(lint(directory, "--stdio", command)) == refused(directory)
    assert not marker.exists()


def test_lint_refuses_it_before_a_url_is_contacted(tmp_path, monkeypatch):
    def contacted(*args, **kwargs):
        raise AssertionError("the server was contacted")

    monkeypatch.setattr(cli_module, "load_url", contacted)
    directory = empty(tmp_path / "rec")
    assert outcome(lint(directory, "--url", "https://example.invalid/mcp")) == REFUSED


@pytest.mark.parametrize("fmt", FORMATS)
def test_lint_that_refuses_it_leaves_the_output_file_alone(tmp_path, fmt):
    directory = empty(tmp_path / "rec")
    out = tmp_path / "report.out"
    assert outcome(lint(directory, "--format", fmt, "--output", str(out))) == REFUSED
    assert not out.exists()
    out.write_text("the last report")
    assert outcome(lint(directory, "--format", fmt, "--output", str(out))) == REFUSED
    assert out.read_text() == "the last report"


def test_lint_takes_a_session_with_no_tool_call_for_a_session(tmp_path):
    started(tmp_path, day(5)).close("close")
    result = lint(tmp_path)
    assert result.exit_code == 0 and result.stderr == ""
    assert "1 of the 14 rules ran" in result.stdout


def test_lint_takes_a_session_whose_row_cannot_be_used_for_a_session(tmp_path):
    started(tmp_path, day(5)).close("close")
    make_session_rows_unusable(tmp_path)
    result = lint(tmp_path)
    assert result.exit_code == 0 and NO_SESSION not in result.stderr


# playbook test --dir


@each_kind
@pytest.mark.parametrize("args", [[], ["--json"]], ids=["text", "json"])
def test_playbook_test_refuses_a_directory_with_no_recorded_session(tmp_path, kind, args):
    directory = kind(tmp_path / "rec")
    assert outcome(playbook(directory, *args)) == refused(directory)


def test_playbook_test_that_refuses_it_writes_nothing_into_an_empty_directory(tmp_path):
    directory = empty(tmp_path / "rec")
    assert outcome(playbook(directory)) == REFUSED
    assert list(directory.iterdir()) == []


def test_playbook_test_refuses_it_when_the_playbook_has_a_critical_finding(tmp_path):
    book = tmp_path / "p.md"
    book.write_text("---\ntools: [close_ticket]\n---\n")
    assert outcome(playbook(empty(tmp_path / "rec"), file=book)) == REFUSED


def test_playbook_test_reads_the_playbook_and_the_server_before_the_directory(tmp_path):
    directory = empty(tmp_path / "rec")
    book = tmp_path / "p.md"
    book.write_text("no front matter\n")
    refused = playbook(directory, file=book)
    assert outcome(refused) == (2, "", PLAYBOOK_ERRORS["no_front_matter"] + "\n")
    no_server = playbook(directory, source=("--file", str(tmp_path / "absent.json")))
    alone = invoke("lint", "--file", str(tmp_path / "absent.json"))
    assert no_server.exit_code == 2 and NO_SESSION not in no_server.stderr
    assert outcome(no_server) == outcome(alone)


def test_playbook_test_takes_a_session_with_no_tool_call_for_a_session(tmp_path):
    started(tmp_path, day(5)).close("close")
    result = playbook(tmp_path)
    assert result.exit_code == 0 and result.stderr == ""
    assert "0 of 1 recorded session called the listed tools" in result.stdout


# The other refusals come first


def absent(directory):
    return directory


def damaged(directory):
    (empty(directory) / "index.db").write_bytes(b"not a database" * 100)
    return directory


@pytest.mark.parametrize(
    ("kind", "sentence"), [(absent, CANNOT_READ), (damaged, UNUSABLE)], ids=["absent", "damaged"]
)
@each_command
def test_the_sentences_of_a_directory_and_an_index_that_cannot_be_used_come_first(
    tmp_path, command, kind, sentence
):
    assert outcome(command(kind(tmp_path / "rec"))) == (2, "", f"vetlayer: {sentence}\n")


@pytest.fixture
def locked(tmp_path, monkeypatch):
    """A directory whose index has no rows and is held by another connection."""
    monkeypatch.setattr(report_module, "BUSY_WAIT_SECONDS", 0.05)
    directory = index_with_no_rows(tmp_path / "rec")
    holder = sqlite3.connect(directory / "index.db", isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    yield directory
    holder.close()


@each_command
def test_the_sentence_of_a_locked_index_comes_first(locked, command):
    assert outcome(command(locked)) == (2, "", f"vetlayer: {LOCKED}\n")


# The connection


class Spy:
    """A connection that notes when it is closed."""

    def __init__(self, connection):
        self.connection = connection
        self.closed = False

    def execute(self, *args):
        return self.connection.execute(*args)

    def close(self):
        self.closed = True
        self.connection.close()


def spy_on(monkeypatch):
    spies = []
    real = report_module.open_index

    def opened(*args, **kwargs):
        spies.append(Spy(real(*args, **kwargs)))
        return spies[-1]

    monkeypatch.setattr(report_module, "open_index", opened)
    return spies


def test_the_connection_is_closed_when_the_index_has_no_session(tmp_path, monkeypatch):
    directory = index_with_no_rows(tmp_path / "rec")
    spies = spy_on(monkeypatch)
    with pytest.raises(ReportError) as refused:
        open_recordings_counted(directory)
    assert str(refused.value) == NO_SESSION
    assert [spy.closed for spy in spies] == [True]


def test_a_failure_while_looking_for_a_session_is_the_sentence_of_the_index(tmp_path, monkeypatch):
    directory = index_with_no_rows(tmp_path / "rec")

    def broken(self, *args):
        raise sqlite3.OperationalError("secret path /nowhere")

    monkeypatch.setattr(Spy, "execute", broken)
    spies = spy_on(monkeypatch)
    with pytest.raises(ReportError) as refused:
        open_recordings_counted(directory)
    assert str(refused.value) == UNUSABLE
    assert [spy.closed for spy in spies] == [True]


# An index with no rows that is newer than the session files


def make_older(directory):
    """Give the sessions folder and its files a time before that of the index."""
    sessions = directory / "sessions"
    then = (directory / "index.db").stat().st_mtime_ns - 3600 * 10**9
    for path in (*sessions.iterdir(), sessions):
        os.utime(path, ns=(then, then))
    return directory


def sessions_older_than_the_index(directory):
    reindex(empty_sessions_folder(directory))
    shutil.copytree(COMMITTED / "sessions", directory / "sessions", dirs_exist_ok=True)
    return make_older(directory)


def junk_older_than_the_index(directory):
    reindex(files_that_are_no_session(directory))
    return make_older(directory)


def no_file_older_than_the_index(directory):
    reindex(empty_sessions_folder(directory))
    return make_older(directory)


@pytest.fixture
def rebuilds(monkeypatch):
    """The directories the index is rebuilt for, in order."""
    seen = []

    def counted(directory):
        seen.append(directory)
        return reindex(directory)

    monkeypatch.setattr(report_module, "reindex", counted)
    return seen


@each_command
def test_sessions_older_than_an_index_with_no_rows_are_found(tmp_path, command, rebuilds):
    fresh = tmp_path / "fresh"
    shutil.copytree(COMMITTED, fresh)
    expected = outcome(command(fresh))
    assert expected[0] == 0
    rebuilds.clear()
    directory = sessions_older_than_the_index(tmp_path / "rec")
    assert outcome(command(directory)) == expected
    assert outcome(command(directory)) == expected
    assert rebuilds == [directory]


@each_command
def test_one_session_older_than_an_index_with_no_rows_is_found(tmp_path, command, rebuilds):
    one = min((COMMITTED / "sessions").glob("*.jsonl"))
    fresh = empty_sessions_folder(tmp_path / "fresh")
    shutil.copy(one, fresh / "sessions")
    expected = outcome(command(fresh))
    assert expected[0] == 0
    rebuilds.clear()
    directory = tmp_path / "rec"
    reindex(empty_sessions_folder(directory))
    shutil.copy(one, directory / "sessions")
    make_older(directory)
    assert outcome(command(directory)) == expected
    assert rebuilds == [directory]


@each_command
def test_junk_older_than_the_index_is_refused_after_one_rebuild(tmp_path, command, rebuilds):
    directory = junk_older_than_the_index(tmp_path / "rec")
    assert outcome(command(directory)) == refused(directory)
    assert rebuilds == [directory]


@each_command
@pytest.mark.parametrize("kind", [no_file_older_than_the_index, index_with_no_rows])
def test_with_no_session_file_nothing_is_rebuilt(tmp_path, command, kind, rebuilds):
    assert outcome(command(kind(tmp_path / "rec"))) == REFUSED
    assert rebuilds == []


@each_command
def test_a_second_look_whose_rebuild_fails_gives_its_sentence(tmp_path, command, monkeypatch):
    def failing(directory):
        raise ReindexError(CANNOT_WRITE)

    directory = sessions_older_than_the_index(tmp_path / "rec")
    monkeypatch.setattr(report_module, "reindex", failing)
    spies = spy_on(monkeypatch)
    assert outcome(command(directory)) == (2, "", f"vetlayer: {CANNOT_WRITE}\n")
    assert [spy.closed for spy in spies] == [True]


@each_command
def test_an_index_damaged_at_the_second_look_gives_its_sentence(tmp_path, command, monkeypatch):
    def damaging(directory):
        reindex(directory)
        (directory / "index.db").write_bytes(b"not a database" * 100)

    directory = sessions_older_than_the_index(tmp_path / "rec")
    monkeypatch.setattr(report_module, "reindex", damaging)
    assert outcome(command(directory)) == (2, "", f"vetlayer: {UNUSABLE}\n")


@each_command
def test_an_index_locked_at_the_second_look_gives_its_sentence(tmp_path, command, monkeypatch):
    holders = []

    def locking(directory):
        reindex(directory)
        holders.append(sqlite3.connect(directory / "index.db", isolation_level=None))
        holders[-1].execute("BEGIN EXCLUSIVE")

    directory = sessions_older_than_the_index(tmp_path / "rec")
    monkeypatch.setattr(report_module, "BUSY_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(report_module, "reindex", locking)
    try:
        assert outcome(command(directory)) == (2, "", f"vetlayer: {LOCKED}\n")
    finally:
        for holder in holders:
            holder.close()
    assert len(holders) == 1


def one_junk_file_older_than_the_index(directory):
    empty_sessions_folder(directory)
    (directory / "sessions" / "words.jsonl").write_text("not a session\n")
    reindex(directory)
    return make_older(directory)


@each_command
def test_one_junk_file_older_than_the_index_is_refused_after_one_rebuild(
    tmp_path, command, rebuilds
):
    directory = one_junk_file_older_than_the_index(tmp_path / "rec")
    assert outcome(command(directory)) == refused(directory)
    assert rebuilds == [directory]


@each_command
def test_an_index_damaged_at_the_second_look_for_a_session_row_gives_its_sentence(
    tmp_path, command, monkeypatch
):
    def damaging(directory):
        reindex(directory)
        (directory / "index.db").write_bytes(b"not a database" * 100)

    directory = junk_older_than_the_index(tmp_path / "rec")
    monkeypatch.setattr(report_module, "reindex", damaging)
    assert outcome(command(directory)) == (2, "", f"vetlayer: {UNUSABLE}\n")


@each_command
def test_an_index_locked_at_the_second_look_for_a_session_row_gives_its_sentence(
    tmp_path, command, monkeypatch
):
    holders = []

    def locking(directory):
        reindex(directory)
        holders.append(sqlite3.connect(directory / "index.db", isolation_level=None))
        holders[-1].execute("BEGIN EXCLUSIVE")

    directory = junk_older_than_the_index(tmp_path / "rec")
    monkeypatch.setattr(report_module, "BUSY_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(report_module, "reindex", locking)
    try:
        assert outcome(command(directory)) == (2, "", f"vetlayer: {LOCKED}\n")
    finally:
        for holder in holders:
            holder.close()
    assert len(holders) == 1


def test_both_connections_are_closed_when_the_second_look_finds_no_session(tmp_path, monkeypatch):
    directory = junk_older_than_the_index(tmp_path / "rec")
    spies = spy_on(monkeypatch)
    with pytest.raises(ReportError) as refused:
        open_recordings_counted(directory)
    assert str(refused.value) == NO_SESSION
    assert [spy.closed for spy in spies] == [True, True]


def test_the_first_connection_is_closed_when_the_second_look_finds_a_session(tmp_path, monkeypatch):
    directory = sessions_older_than_the_index(tmp_path / "rec")
    spies = spy_on(monkeypatch)
    connection, files = open_recordings_counted(directory)
    assert files == 4 and connection is spies[1]
    assert [spy.closed for spy in spies] == [True, False]
    connection.close()


@each_command
def test_sessions_whose_files_cannot_be_read_are_refused(tmp_path, command):
    directory = tmp_path / "rec"
    shutil.copytree(COMMITTED, directory)
    files = list((directory / "sessions").iterdir())
    for path in files:
        path.chmod(0)
    try:
        if os.access(files[0], os.R_OK):
            pytest.skip("files are readable whatever their mode here")
        result = command(directory)
    finally:
        for path in files:
            path.chmod(0o600)
    assert outcome(result) == refused(directory)


# vetlayer report


def test_report_reads_sessions_older_than_an_index_with_no_rows(tmp_path, rebuilds):
    directory = sessions_older_than_the_index(tmp_path / "rec")
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and "Sessions: 4\n" in result.stdout
    assert rebuilds == [directory]


@each_kind
def test_report_gives_its_empty_report_for_the_same_directories(tmp_path, kind):
    directory = kind(tmp_path / "rec")
    folder = (directory / "sessions").resolve()
    result = invoke("report", "--dir", str(directory))
    # Three of those files cannot be read as a recording, and the report says so on stderr.
    said = f"{files_left_out_line(3, 3)}\n" if kind is files_that_are_no_session else ""
    assert outcome(result) == (0, f"No recorded sessions in {folder}.\n", said)
