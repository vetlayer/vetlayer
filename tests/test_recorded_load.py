"""`read_recordings`: the rules' input, made from the index and the session files."""

import shutil
import sqlite3
from pathlib import Path

import pytest
from index_sessions import initialize
from recording import Session, tool
from report_sessions import shop_sessions

import vetlayer.recorded as recorded_module
from vetlayer.index import CANNOT_READ, MAX_COUNT, UNUSABLE
from vetlayer.record import MAX_NAME
from vetlayer.recorded import read_recordings
from vetlayer.report import NO_SESSION, ReportError
from vetlayer.rules import r8, r12, r14
from vetlayer.rules.recorded import Answer, ErrorFact

COMMITTED = Path(__file__).resolve().parent / "fixtures" / "sessions" / "bikeshop"


@pytest.fixture
def committed(tmp_path):
    """The four committed bike-shop sessions, copied so that the index is built in the copy."""
    shutil.copytree(COMMITTED / "sessions", tmp_path / "sessions")
    shutil.copy(COMMITTED / "config.toml", tmp_path / "config.toml")
    return tmp_path


def read(directory):
    with read_recordings(directory) as loaded:
        recorded = loaded.recorded
        return (
            list(recorded.sessions),
            list(recorded.answers),
            list(recorded.errors),
            loaded.skipped(),
        )


def test_the_committed_sessions_give_the_counts_the_index_holds(committed):
    sessions, answers, errors, skipped = read(committed)
    assert sessions == [5, 5, 3, 3]
    assert len(answers) == 16
    assert Answer("get_tickets", 1171) in answers
    assert Answer("<unlisted>", 82) in answers
    assert errors == [
        ErrorFact("get_ticket_by_id", 8, False, False),
        ErrorFact("<unlisted>", 3, False, None),
    ]
    assert skipped == 0


def test_the_input_is_the_index_rows_and_nothing_else(committed):
    sessions, answers, _, _ = read(committed)
    database = sqlite3.connect(committed / "index.db")
    assert sessions == [
        n for (n,) in database.execute("SELECT tool_calls FROM sessions ORDER BY id")
    ]
    rows = database.execute("SELECT tool, bytes FROM calls ORDER BY session, seq").fetchall()
    assert answers == [Answer(tool_, size) for tool_, size in rows]


def test_the_rules_over_the_committed_sessions(committed):
    with read_recordings(committed) as loaded:
        assert r12.check(loaded.recorded).findings == []
    with read_recordings(committed) as loaded:
        assert r14.check(loaded.recorded).findings == []
    with read_recordings(committed) as loaded:
        outcome = r8.check(loaded.recorded)
    assert outcome.checked is True and outcome.notes == (r8.NOT_IN_FULL,)
    assert [found.tool for found in outcome.findings] == ["<unlisted>", "get_ticket_by_id"]


def test_the_limits_move_the_findings_over_the_committed_sessions(committed):
    with read_recordings(committed) as loaded:
        (found,) = r12.check(loaded.recorded, limit=4).findings
    assert "2 of 4 recorded sessions" in found.message
    with read_recordings(committed) as loaded:
        found_all = r14.check(loaded.recorded, limit=700).findings
    assert {f.tool for f in found_all} == {
        "get_tickets",
        "put_ticket_by_id",
        "post_ticket_comments",
        "get_ticket_by_id",
    }


def test_a_directory_with_no_sessions_is_refused_and_nothing_is_written(tmp_path):
    with pytest.raises(ReportError) as refused:
        read(tmp_path)
    assert str(refused.value) == NO_SESSION
    assert list(tmp_path.iterdir()) == []


def test_an_empty_sessions_folder_is_refused(tmp_path):
    (tmp_path / "sessions").mkdir()
    with pytest.raises(ReportError) as refused:
        read(tmp_path)
    assert str(refused.value) == NO_SESSION


def test_a_missing_directory_is_refused_with_the_reports_sentence(tmp_path):
    with pytest.raises(ReportError) as refused:
        with read_recordings(tmp_path / "absent"):
            pass
    assert str(refused.value) == "the directory does not exist or cannot be read"


def test_shop_sessions_give_the_same_totals_as_the_report(tmp_path):
    shop_sessions(tmp_path)
    sessions, answers, _, _ = read(tmp_path)
    assert sum(sessions) == len(answers)
    assert max(sessions) == 6


def test_the_facts_of_an_error_come_with_its_tool(tmp_path):
    made = Session(tmp_path)
    initialize(made)
    made.list_tools([tool("delete_ticket", ["ticket_id"])])
    request = made.call("delete_ticket", {"ticket_id": "t1"})
    made.result(request, error={"code": -32000, "message": "not allowed"})
    made.close()
    _, _, errors, _ = read(tmp_path)
    assert errors == [ErrorFact("delete_ticket", 2, False, False)]


def test_a_value_of_the_wrong_type_in_the_index_is_left_out_and_counted(tmp_path):
    shop_sessions(tmp_path)
    read(tmp_path)
    database = sqlite3.connect(tmp_path / "index.db")
    database.execute("UPDATE calls SET bytes = 'big' WHERE rowid = 1")
    database.execute("UPDATE sessions SET tool_calls = 'many' WHERE rowid = 1")
    database.commit()
    database.close()
    # The tampered index is newer than the sessions, so it is read, not rebuilt.
    sessions, answers, _, skipped = read(tmp_path)
    assert skipped == 2
    assert all(isinstance(a.size, int | None) for a in answers)
    assert all(type(n) is int for n in sessions)


# Rows of the index that cannot be used, and the failures of the database


def tampered(directory, *statements):
    shop_sessions(directory)
    read(directory)
    database = sqlite3.connect(directory / "index.db")
    for statement in statements:
        database.execute(statement)
    database.commit()
    database.close()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE sessions SET tool_calls = -1 WHERE rowid = 1",
        f"UPDATE sessions SET tool_calls = {MAX_COUNT + 1} WHERE rowid = 1",
        "UPDATE sessions SET tool_calls = 1.5 WHERE rowid = 1",
        "UPDATE calls SET bytes = -5 WHERE rowid = 1",
        f"UPDATE calls SET bytes = {MAX_COUNT + 1} WHERE rowid = 1",
        "UPDATE calls SET tool = 'a' || char(1) || 'b' WHERE rowid = 1",
        "UPDATE calls SET tool = '' WHERE rowid = 1",
        f"UPDATE calls SET tool = '{'x' * (MAX_NAME + 1)}' WHERE rowid = 1",
    ],
)
def test_a_row_with_an_unusable_value_is_left_out_and_counted(tmp_path, statement):
    tampered(tmp_path, statement)
    sessions, answers, _, skipped = read(tmp_path)
    assert skipped == 1
    assert all(type(n) is int and 0 <= n <= MAX_COUNT for n in sessions)
    for answer in answers:
        assert answer.tool and answer.tool.isprintable() and len(answer.tool) <= MAX_NAME
        assert answer.size is None or 0 <= answer.size <= MAX_COUNT


@pytest.mark.parametrize(
    "statement",
    [
        f"UPDATE sessions SET tool_calls = {MAX_COUNT} WHERE rowid = 1",
        "UPDATE calls SET bytes = 0 WHERE rowid = 1",
        f"UPDATE calls SET bytes = {MAX_COUNT} WHERE rowid = 1",
        f"UPDATE calls SET tool = '{'x' * MAX_NAME}' WHERE rowid = 1",
        "UPDATE calls SET bytes = NULL WHERE rowid = 1",
    ],
)
def test_a_value_at_the_edge_of_what_is_usable_is_kept(tmp_path, statement):
    tampered(tmp_path, statement)
    assert read(tmp_path)[3] == 0


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE calls RENAME COLUMN bytes TO sizes",
        "ALTER TABLE sessions RENAME COLUMN tool_calls TO many",
    ],
)
def test_a_failure_of_the_database_is_the_fixed_refusal_and_not_a_traceback(tmp_path, statement):
    tampered(tmp_path, statement)
    with pytest.raises(ReportError) as refused:
        read(tmp_path)
    assert str(refused.value) == UNUSABLE


def test_an_error_stream_that_cannot_read_the_folder_is_the_fixed_refusal(tmp_path, monkeypatch):
    shop_sessions(tmp_path)

    def broken(directory):
        raise PermissionError("secret path /nowhere")
        yield

    monkeypatch.setattr("vetlayer.recorded.error_facts", broken)
    with pytest.raises(ReportError) as refused:
        read(tmp_path)
    assert str(refused.value) == CANNOT_READ


def test_the_connection_is_closed_when_the_block_ends_and_when_it_fails(tmp_path, monkeypatch):
    shop_sessions(tmp_path)
    closed = []
    real = recorded_module.open_recordings_counted

    class Spy:
        def __init__(self, connection):
            object.__setattr__(self, "connection", connection)

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def __setattr__(self, name, value):
            setattr(self.connection, name, value)

        def close(self):
            closed.append(True)
            self.connection.close()

    def spy(directory):
        connection, files = real(directory)
        return Spy(connection), files

    monkeypatch.setattr(recorded_module, "open_recordings_counted", spy)
    read(tmp_path)
    assert closed == [True]
    with pytest.raises(RuntimeError):
        with read_recordings(tmp_path):
            raise RuntimeError("inside the block")
    assert closed == [True, True]


def test_the_number_of_session_files_is_given(tmp_path):
    shop_sessions(tmp_path)
    with read_recordings(tmp_path) as loaded:
        assert loaded.files == len(list((tmp_path / "sessions").iterdir()))
