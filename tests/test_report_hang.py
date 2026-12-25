"""A crafted index.db must not make the report run forever."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

LOOSE_SESSIONS = (
    "CREATE TABLE sessions (id, started, ended, client, client_version, protocol, tool_calls,"
    " errors, end_reason, last_event)"
)


def report(directory):
    return subprocess.run(
        [str(Path(sys.executable).parent / "vetlayer"), "report", "--dir", str(directory)],
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_a_view_named_calls_that_never_ends_is_refused(tmp_path):
    connection = sqlite3.connect(tmp_path / "index.db")
    connection.execute(LOOSE_SESSIONS)
    connection.execute("INSERT INTO sessions (id, tool_calls, errors) VALUES ('s', 0, 0)")
    connection.execute(
        "CREATE VIEW calls AS WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r)"
        " SELECT 's' AS session, n AS seq, 't' AS tool, 1 AS ok, 0 AS is_write,"
        " NULL AS args_hash FROM r"
    )
    connection.execute(
        "CREATE TABLE tools_seen (name, first_seen, last_seen, calls, errors, listed, is_write)"
    )
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()
    result = report(tmp_path)  # TimeoutExpired today
    assert result.returncode == 2 and "Traceback" not in result.stderr


def test_an_index_that_is_a_fifo_is_refused(tmp_path):
    os.mkfifo(tmp_path / "index.db")
    result = report(tmp_path)  # TimeoutExpired today: opening a FIFO blocks
    assert result.returncode == 2
