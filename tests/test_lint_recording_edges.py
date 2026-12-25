"""`lint --from-recording` at its edges: the default limits, the file cap, rows left out, sorting
and a folder that cannot be read."""

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from index_sessions import initialize
from recording import Session, tool
from test_cli import invoke

from vetlayer.index import CANNOT_READ, OVER_CAP
from vetlayer.report import left_out_line
from vetlayer.rules import Finding, sort_findings

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
BIKESHOP = FIXTURES / "bikeshop.json"


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


@pytest.fixture
def recordings(tmp_path):
    directory = tmp_path / "rec"
    directory.mkdir()
    shutil.copytree(COMMITTED / "sessions", directory / "sessions")
    shutil.copy(COMMITTED / "config.toml", directory / "config.toml")
    return directory


def calls_session(directory, count):
    made = Session(directory)
    initialize(made)
    made.list_tools([tool("get_ticket", ["ticket_id"])])
    for _ in range(count):
        made.result(made.call("get_ticket", {"ticket_id": "t1"}), {"content": []})
    made.close()


def answer_session(directory, size):
    """A session with one answer whose recorded `bytes` is exactly `size`."""

    def record(padding):
        made = Session(directory)
        initialize(made)
        made.list_tools([tool("get_ticket", ["ticket_id"])])
        request = made.call("get_ticket", {"ticket_id": "t1"})
        made.result(request, {"content": [{"type": "text", "text": "x" * padding}]})
        made.close()
        return made

    probe = record(0)
    recorded = [e for e in probe.events() if e["kind"] == "response" and "bytes" in e][-1]["bytes"]
    probe.recorder.path.unlink()
    made = record(size - recorded)
    assert [e["bytes"] for e in made.events() if e.get("tool") and "bytes" in e] == [size]


# The default limits


@pytest.mark.parametrize(("count", "found"), [(100, False), (101, True)])
def test_the_default_limit_of_calls_is_100_and_exactly_100_is_clean(tmp_path, count, found):
    calls_session(tmp_path, count)
    assert ("R12  Cap tool calls per session" in lint(tmp_path).stdout) is found


@pytest.mark.parametrize(("size", "found"), [(50_000, False), (50_001, True)])
def test_the_default_limit_of_bytes_is_50000_and_exactly_that_is_clean(tmp_path, size, found):
    answer_session(tmp_path, size)
    assert ("R14  Bound every result" in lint(tmp_path).stdout) is found


# The file cap


def test_past_the_cap_the_report_line_is_printed_with_both_counts(tmp_path, monkeypatch):
    for _ in range(3):
        calls_session(tmp_path, 1)
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    result = lint(tmp_path)
    assert result.stderr == f"vetlayer: {OVER_CAP} (3 in the folder, 2 read)\n"
    assert "of the 14 rules ran" in result.stdout


def test_within_the_cap_nothing_is_said_on_stderr(tmp_path):
    calls_session(tmp_path, 1)
    assert lint(tmp_path).stderr == ""


# Rows left out


def test_rows_of_the_index_that_cannot_be_used_are_counted_on_stderr(recordings):
    lint(recordings)
    database = sqlite3.connect(recordings / "index.db")
    database.execute("UPDATE calls SET bytes = 'big' WHERE rowid = 1")
    database.execute("UPDATE sessions SET tool_calls = 'many' WHERE rowid = 1")
    database.commit()
    database.close()
    result = lint(recordings)
    assert result.stderr == left_out_line(2) + "\n"
    assert result.exit_code == 0


# A folder or an index that fails


def test_a_failure_of_the_database_is_the_fixed_refusal(recordings):
    lint(recordings)
    database = sqlite3.connect(recordings / "index.db")
    database.execute("ALTER TABLE calls RENAME COLUMN bytes TO sizes")
    database.commit()
    database.close()
    result = lint(recordings)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr.startswith("vetlayer: the index is missing, damaged")


def test_a_sessions_folder_that_cannot_be_listed_is_the_fixed_refusal(recordings, monkeypatch):
    def broken(directory):
        raise PermissionError("secret path")
        yield

    monkeypatch.setattr("vetlayer.recorded.error_words", broken)
    result = lint(recordings)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {CANNOT_READ}\n"


# Order


def test_beside_a_file_the_findings_are_in_the_order_the_rules_sort_them(recordings):
    out = lint(
        recordings, "--file", str(BIKESHOP), "--max-calls", "4", "--max-result-bytes", "700",
        "--json",
    ).stdout  # fmt: skip
    found = [Finding.model_validate(item) for item in json.loads(out)["findings"]]
    assert {f.rule for f in found} >= {"R1", "R9", "R12", "R14"}
    assert found == sort_findings(found)
