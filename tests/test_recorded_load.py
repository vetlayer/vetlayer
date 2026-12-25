"""`read_recordings`: the rules' input, made from the index and the session files."""

import shutil
import sqlite3
from pathlib import Path

import pytest
from index_sessions import initialize
from recording import Session, tool
from report_sessions import shop_sessions

from vetlayer.record import Allowlist
from vetlayer.recorded import read_recordings
from vetlayer.report import ReportError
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
    assert errors == [("get_ticket_by_id", None), ("<unlisted>", None)]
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
        assert r12.check(loaded.recorded) == []
    with read_recordings(committed) as loaded:
        assert r14.check(loaded.recorded) == []
    with read_recordings(committed) as loaded:
        outcome = r8.check(loaded.recorded)
    assert outcome.checked is False and outcome.findings == []


def test_the_limits_move_the_findings_over_the_committed_sessions(committed):
    with read_recordings(committed) as loaded:
        (found,) = r12.check(loaded.recorded, limit=4)
    assert "2 of 4 recorded sessions" in found.message
    with read_recordings(committed) as loaded:
        found_all = r14.check(loaded.recorded, limit=700)
    assert {f.tool for f in found_all} == {
        "get_tickets",
        "put_ticket_by_id",
        "post_ticket_comments",
        "get_ticket_by_id",
    }


def test_a_directory_with_no_sessions_gives_nothing_and_writes_nothing(tmp_path):
    assert read(tmp_path) == ([], [], [], 0)
    assert list(tmp_path.iterdir()) == []


def test_an_empty_sessions_folder_is_not_an_error(tmp_path):
    (tmp_path / "sessions").mkdir()
    assert read(tmp_path) == ([], [], [], 0)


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


def test_kept_error_messages_are_counted_in_words_for_the_tool(tmp_path):
    made = Session(tmp_path, allowlist=Allowlist.parse(["*:error.message"]))
    initialize(made)
    made.list_tools([tool("delete_ticket", ["ticket_id"])])
    request = made.call("delete_ticket", {"ticket_id": "t1"})
    made.result(request, error={"code": -32000, "message": "not allowed"})
    made.close()
    _, _, errors, _ = read(tmp_path)
    assert errors == [ErrorFact("delete_ticket", 2)]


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
