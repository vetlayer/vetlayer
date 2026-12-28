"""A directory with no recorded session is an error of `lint --from-recording`: one fixed
sentence on stderr, nothing on stdout and exit 2. `vetlayer report` gives its empty report for
the same directories."""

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
from vetlayer.index import CANNOT_READ, LOCKED, UNUSABLE, reindex
from vetlayer.report import NO_SESSION, ReportError, open_recordings_counted

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"
FORMATS = ("text", "json", "markdown", "html")
REFUSED = (2, "", f"vetlayer: {NO_SESSION}\n")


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


def outcome(result):
    return result.exit_code, result.stdout, result.stderr


def test_the_sentence_is_pinned():
    assert NO_SESSION == (
        "no recorded session was found; give the directory that has the sessions folder in it."
    )


# lint --from-recording


@each_kind
def test_lint_refuses_a_directory_with_no_recorded_session(tmp_path, kind):
    assert outcome(lint(kind(tmp_path / "rec"))) == REFUSED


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
    assert outcome(lint(kind(tmp_path / "rec"), "--stdio", command)) == REFUSED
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


# The other refusals come first


def absent(directory):
    return directory


def damaged(directory):
    (empty(directory) / "index.db").write_bytes(b"not a database" * 100)
    return directory


@pytest.mark.parametrize(
    ("kind", "sentence"), [(absent, CANNOT_READ), (damaged, UNUSABLE)], ids=["absent", "damaged"]
)
def test_lint_keeps_the_sentences_of_a_directory_and_an_index_that_cannot_be_used(
    tmp_path, kind, sentence
):
    assert outcome(lint(kind(tmp_path / "rec"))) == (2, "", f"vetlayer: {sentence}\n")


@pytest.fixture
def locked(tmp_path, monkeypatch):
    """A directory whose index has no rows and is held by another connection."""
    monkeypatch.setattr(report_module, "BUSY_WAIT_SECONDS", 0.05)
    directory = index_with_no_rows(tmp_path / "rec")
    holder = sqlite3.connect(directory / "index.db", isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    yield directory
    holder.close()


def test_lint_keeps_the_sentence_of_a_locked_index(locked):
    assert outcome(lint(locked)) == (2, "", f"vetlayer: {LOCKED}\n")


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


# vetlayer report


@each_kind
def test_report_gives_its_empty_report_for_the_same_directories(tmp_path, kind):
    directory = kind(tmp_path / "rec")
    folder = (directory / "sessions").resolve()
    result = invoke("report", "--dir", str(directory))
    assert outcome(result) == (0, f"No recorded sessions in {folder}.\n", "")
