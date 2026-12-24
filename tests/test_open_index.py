"""`open_index` is safe on any file, whatever it holds or is."""

import os
import socket
import sqlite3
import threading
import time

import pytest
from index_sessions import main_session

import vetlayer.index as index_module
from vetlayer.index import (
    LOCKED,
    SCHEMA,
    SCHEMA_VERSION,
    UNUSABLE,
    IndexLocked,
    IndexUnavailable,
    open_index,
    reindex,
)


def valid(path, schema=SCHEMA, extra=()):
    connection = sqlite3.connect(path)
    for statement in (*schema, *extra):
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    return path


def refused(path, **options):
    with pytest.raises(IndexUnavailable) as caught:
        open_index(path, **options)
    assert type(caught.value) is IndexUnavailable
    assert str(caught.value) == UNUSABLE


def test_a_valid_index_opens(tmp_path):
    connection = open_index(valid(tmp_path / "index.db"))
    connection.close()


def test_a_path_with_odd_characters_opens(tmp_path):
    connection = open_index(valid(tmp_path / "we?ird #1%2f.db"))
    assert connection.execute("SELECT count(*) FROM calls").fetchone() == (0,)
    connection.close()


def test_a_named_pipe_is_refused_without_blocking(tmp_path):
    path = tmp_path / "index.db"
    os.mkfifo(path)
    outcome: list[BaseException | None] = []

    def attempt():
        try:
            open_index(path)
            outcome.append(None)
        except BaseException as error:
            outcome.append(error)

    thread = threading.Thread(target=attempt, daemon=True)
    thread.start()
    thread.join(5)
    hung = thread.is_alive()
    if hung:
        release = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.close(release)
        thread.join(2)
    assert not hung
    assert isinstance(outcome[0], IndexUnavailable) and str(outcome[0]) == UNUSABLE


def test_a_directory_is_refused(tmp_path):
    (tmp_path / "index.db").mkdir()
    refused(tmp_path / "index.db")


def test_a_symlink_to_a_valid_index_is_refused(tmp_path):
    target = valid(tmp_path / "real.db")
    (tmp_path / "index.db").symlink_to(target)
    refused(tmp_path / "index.db")


def test_a_socket_is_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind("sock")
        refused(tmp_path / "sock")


def test_an_empty_file_and_a_file_that_is_not_a_database_are_refused(tmp_path):
    (tmp_path / "a").write_bytes(b"")
    (tmp_path / "b").write_bytes(b"not sqlite " * 500)
    refused(tmp_path / "a")
    refused(tmp_path / "b")


def test_a_path_with_a_nul_is_refused(tmp_path):
    refused(str(tmp_path / "a\x00b"))


def test_a_missing_file_is_refused_and_not_created(tmp_path):
    refused(tmp_path / "index.db")
    assert list(tmp_path.iterdir()) == []


def test_a_locked_database_gives_the_locked_exception_in_bounded_time(tmp_path):
    path = valid(tmp_path / "index.db")
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        began = time.monotonic()
        with pytest.raises(IndexLocked) as caught:
            open_index(path, busy_wait_s=0.2)
        assert time.monotonic() - began < 5
    finally:
        holder.close()
    assert str(caught.value) == LOCKED
    assert isinstance(caught.value, IndexUnavailable)
    assert LOCKED != UNUSABLE and "try again" in LOCKED


def test_a_view_named_like_a_table_is_refused(tmp_path):
    schema = [s for s in SCHEMA if "TABLE calls" not in s]
    view = "CREATE VIEW calls AS SELECT 1 AS session"
    refused(valid(tmp_path / "index.db", schema, [view]))


def test_a_recursive_view_under_another_name_is_refused(tmp_path):
    view = (
        "CREATE VIEW loopy AS WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r) "
        "SELECT x FROM r"
    )
    refused(valid(tmp_path / "index.db", SCHEMA, [view]))


def test_a_trigger_is_refused(tmp_path):
    trigger = "CREATE TRIGGER t AFTER INSERT ON sessions BEGIN SELECT 1; END"
    refused(valid(tmp_path / "index.db", SCHEMA, [trigger]))


def test_a_missing_table_is_refused(tmp_path):
    for name in ("sessions", "calls", "tools_seen", "session_tools"):
        schema = [s for s in SCHEMA if f"TABLE {name} " not in s]
        assert len(schema) == len(SCHEMA) - 1
        refused(valid(tmp_path / f"{name}.db", schema))


def test_a_virtual_table_in_place_of_a_table_is_refused(tmp_path):
    schema = [s for s in SCHEMA if "TABLE calls" not in s]
    refused(valid(tmp_path / "index.db", schema, ["CREATE VIRTUAL TABLE calls USING fts5(a)"]))


def test_an_extra_harmless_table_is_accepted(tmp_path):
    open_index(valid(tmp_path / "index.db", SCHEMA, ["CREATE TABLE extra (a)"])).close()


def test_a_calls_table_with_wrong_columns_is_accepted(tmp_path):
    schema = [s for s in SCHEMA if "TABLE calls" not in s]
    columns = ", ".join(f"c{n} BLOB" for n in range(10))
    connection = open_index(
        valid(tmp_path / "index.db", schema, [f"CREATE TABLE calls ({columns})"])
    )
    connection.close()


def test_the_version_is_still_checked(tmp_path):
    path = valid(tmp_path / "index.db")
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    connection.commit()
    connection.close()
    refused(path)


def test_a_query_that_never_ends_is_aborted(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_QUERY_STEPS", 200_000)
    connection = open_index(valid(tmp_path / "index.db"))
    began = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        connection.execute(
            "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r) SELECT count(*) FROM r"
        ).fetchall()
    assert time.monotonic() - began < 20
    connection.close()


def test_a_real_index_is_still_queryable_under_the_bound(tmp_path):
    main_session(tmp_path)
    reindex(tmp_path)
    connection = open_index(tmp_path / "index.db")
    assert connection.execute("SELECT count(*) FROM calls").fetchone() == (7,)
    connection.close()


def test_extension_loading_is_off(tmp_path):
    connection = open_index(valid(tmp_path / "index.db"))
    with pytest.raises((sqlite3.OperationalError, sqlite3.NotSupportedError, AttributeError)):
        connection.load_extension("nothing")
    connection.close()
