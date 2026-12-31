"""The index built from recorded sessions: every column of every table."""

import json
import os
import sqlite3
import stat

import pytest
from index_sessions import (
    OK,
    SECOND_LIST,
    connect,
    dump,
    event_of,
    initialize,
    main_session,
    table,
)
from recording import Session

import vetlayer.index as index_module
from vetlayer.index import (
    SCHEMA_VERSION,
    UNUSABLE,
    IndexUnavailable,
    ReindexError,
    open_index,
    reindex,
)


def build(tmp_path):
    result = reindex(tmp_path)
    return result, tmp_path / "index.db"


def by(rows, key):
    return {row[key]: row for row in rows}


def test_the_session_row(tmp_path):
    session = main_session(tmp_path)
    build(tmp_path)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row == {
        "id": session.recorder.session_id,
        "started": session.events()[0]["t"],
        "ended": session.events()[-1]["t"],
        "client": "bike-client",
        "client_version": "1.2",
        "protocol": "2025-06-18",
        "tool_calls": 7,
        "errors": 2,
        "end_reason": "close",
        "last_event": session.events()[-1]["t"],
        "pairing_stopped_client": None,
        "pairing_stopped_server": None,
        "responses": len(session.of_kind("response")),
        "unpaired": 0,
        "guard": 0,
        "tool_lists": 2,
        "guard_unwritten": 0,
        "guard_unsaid": 0,
        "guard_passed_on": None,
        "held_outside_calls": 0,
        "confirmed_outside_calls": 0,
        "guard_whole": 0,
    }


def test_the_calls_rows(tmp_path):
    session = main_session(tmp_path)
    build(tmp_path)
    rows = table(tmp_path / "index.db", "calls")
    assert [row["tool"] for row in rows] == [
        "search_tickets",
        "delete_ticket",
        "<unlisted>",
        "frobnicate",
        "get_bike",
        "get_bike",
        "get_invoice",
    ]
    read, write, unlisted, flagged, silent, flipped, gone = rows
    for row, tool_name, nth in (
        (read, "search_tickets", 0),
        (write, "delete_ticket", 0),
        (unlisted, "<unlisted>", 0),
        (flagged, "frobnicate", 0),
        (silent, "get_bike", 0),
        (flipped, "get_bike", 1),
        (gone, "get_invoice", 0),
    ):
        request = event_of(session, "request", tool_name, nth)
        assert row["session"] == session.recorder.session_id
        assert row["seq"] == request["seq"]
        assert row["t"] == request["t"]
        assert row["args_hash"] == request.get("args_hash")
        assert row["guarded"] == 0 and row["confirmed"] is None
    assert (read["ok"], read["ms"], read["error_code"], read["is_write"]) == (1, 123, None, 0)
    assert read["bytes"] == event_of(session, "response", "search_tickets")["bytes"]
    assert (write["ok"], write["ms"], write["error_code"], write["is_write"]) == (0, 50, -32000, 1)
    assert (unlisted["ok"], unlisted["error_code"], unlisted["is_write"]) == (1, None, None)
    assert (flagged["ok"], flagged["error_code"], flagged["is_write"]) == (0, None, None)
    assert (silent["ok"], silent["ms"], silent["bytes"], silent["error_code"]) == (
        None,
        None,
        None,
        None,
    )
    assert silent["is_write"] == 0
    assert flipped["is_write"] == 1 and flipped["ok"] == 1
    assert silent["args_hash"] == flipped["args_hash"] is not None
    assert gone["is_write"] == 0 and gone["ok"] == 1


def test_the_tools_seen_rows(tmp_path):
    session = main_session(tmp_path)
    build(tmp_path)
    rows = by(table(tmp_path / "index.db", "tools_seen"), "name")
    first, second = session.of_kind("tools")
    assert set(rows) == {
        "search_tickets",
        "delete_ticket",
        "get_bike",
        "get_invoice",
        "frobnicate",
        "list_parts",
        "<unlisted>",
    }

    def request_time(name, nth):
        return event_of(session, "request", name, nth)["t"]

    def expect(name, **columns):
        assert {key: rows[name][key] for key in columns} == columns, name

    expect("search_tickets", first_seen=first["t"], last_seen=second["t"], calls=1, errors=0)
    expect("search_tickets", listed=1, is_write=0)
    expect("delete_ticket", calls=1, errors=1, listed=1, is_write=1)
    expect("get_bike", first_seen=first["t"], last_seen=request_time("get_bike", 1), calls=2)
    expect("get_bike", errors=0, listed=1, is_write=1)
    expect("get_invoice", first_seen=first["t"], last_seen=request_time("get_invoice", 0))
    expect("get_invoice", calls=1, errors=0, listed=1, is_write=0)
    expect("frobnicate", calls=1, errors=1, listed=1, is_write=None)
    expect("list_parts", first_seen=first["t"], last_seen=second["t"], calls=0, errors=0)
    expect("list_parts", listed=1, is_write=0)
    expect("<unlisted>", first_seen=request_time("<unlisted>", 0), calls=1, errors=0)
    expect("<unlisted>", last_seen=request_time("<unlisted>", 0), listed=0, is_write=None)


def test_two_sessions_add_up_in_tools_seen(tmp_path):
    first = main_session(tmp_path)
    second = Session(tmp_path)
    second.clock.now = first.clock.now
    second.list_tools(SECOND_LIST)
    call = second.call("delete_ticket", {"ticket_id": "t9"})
    second.result(call, error={"code": -32001, "message": "no"})
    second.close("timeout")
    result, path = build(tmp_path)
    assert result.sessions == 2
    rows = by(table(path, "tools_seen"), "name")
    assert rows["delete_ticket"]["calls"] == 2 and rows["delete_ticket"]["errors"] == 2
    assert rows["delete_ticket"]["first_seen"] == first.of_kind("tools")[0]["t"]
    assert rows["delete_ticket"]["last_seen"] == event_of(second, "request", "delete_ticket")["t"]
    assert rows["list_parts"]["last_seen"] == second.of_kind("tools")[0]["t"]
    assert rows["get_invoice"]["is_write"] == 0
    sessions = by(table(path, "sessions"), "id")
    later = sessions[second.recorder.session_id]
    assert (later["tool_calls"], later["errors"], later["end_reason"]) == (1, 1, "timeout")
    assert (later["client"], later["client_version"], later["protocol"]) == (None, None, None)


def test_an_unpaired_response_is_never_attached(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SECOND_LIST)
    one = session.call("search_tickets", {}, request_id=7)
    session.call("search_tickets", {"status": "x"}, request_id=7)
    session.result(one, OK)
    session.close()
    assert "method" not in session.of_kind("response")[1]
    _, path = build(tmp_path)
    assert [row["ok"] for row in table(path, "calls")] == [None, None]


def test_a_response_is_not_attached_when_its_method_is_missing(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SECOND_LIST)
    call = session.call("search_tickets", {})
    session.result(call, OK)
    session.close()
    lines = session.raw().decode().splitlines()
    stripped = [
        line.replace('"method":"tools/call","tool":"search_tickets","ok"', '"ok"')
        if '"kind":"response"' in line and '"tool":"search_tickets"' in line
        else line
        for line in lines
    ]
    assert stripped != lines
    session.recorder.path.write_text("\n".join(stripped) + "\n")
    _, path = build(tmp_path)
    assert table(path, "calls")[0]["ok"] is None


def test_a_response_for_another_tool_is_not_attached(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SECOND_LIST)
    call = session.call("search_tickets", {})
    session.result(call, OK)
    session.close()
    text = session.raw().decode().replace('"tool":"search_tickets","ok"', '"tool":"get_bike","ok"')
    session.recorder.path.write_text(text)
    _, path = build(tmp_path)
    assert table(path, "calls")[0]["ok"] is None


def test_a_session_with_no_end_has_no_end_time(tmp_path):
    session = Session(tmp_path)
    initialize(session)
    _, path = build(tmp_path)
    [row] = table(path, "sessions")
    assert row["ended"] is None and row["end_reason"] is None
    assert (row["tool_calls"], row["errors"]) == (0, 0)


def test_a_marker_is_never_stored_as_a_name(tmp_path):
    session = Session(tmp_path)
    initialize(session, client={"name": "bad name!", "version": "x" * 70}, protocol="not a version")
    session.close()
    _, path = build(tmp_path)
    [row] = table(path, "sessions")
    assert (row["client"], row["client_version"], row["protocol"]) == (None, None, None)


def test_the_result_counts(tmp_path):
    main_session(tmp_path)
    result, _ = build(tmp_path)
    assert (result.sessions, result.files_skipped, result.lines_skipped) == (1, 0, 0)
    assert (result.calls, result.tools) == (7, 7)


def test_the_database_is_the_same_for_the_same_files(tmp_path):
    main_session(tmp_path)
    Session(tmp_path).close()
    _, path = build(tmp_path)
    first = dump(path)
    path.unlink()
    build(tmp_path)
    assert dump(path) == first
    assert len(first["sessions"]) == 2


# --- the file ---------------------------------------------------------------


def test_the_database_is_private_and_carries_its_version(tmp_path):
    main_session(tmp_path)
    _, path = build(tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    connection = open_index(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        assert connection.execute("SELECT count(*) FROM calls").fetchone() == (7,)
    finally:
        connection.close()


def test_the_schema_is_the_documented_one(tmp_path):
    main_session(tmp_path)
    _, path = build(tmp_path)
    connection = connect(path)
    try:
        columns = {
            name: [row[1] for row in connection.execute(f"PRAGMA table_info({name})")]
            for name in ("sessions", "calls", "tools_seen")
        }
    finally:
        connection.close()
    assert columns == {
        "sessions": [
            "id",
            "started",
            "ended",
            "client",
            "client_version",
            "protocol",
            "tool_calls",
            "errors",
            "end_reason",
            "last_event",
            "pairing_stopped_client",
            "pairing_stopped_server",
            "responses",
            "unpaired",
            "guard",
            "tool_lists",
            "guard_unwritten",
            "guard_unsaid",
            "guard_passed_on",
            "held_outside_calls",
            "confirmed_outside_calls",
            "guard_whole",
        ],
        "calls": [
            "session",
            "seq",
            "tool",
            "ok",
            "ms",
            "bytes",
            "error_code",
            "is_write",
            "guarded",
            "confirmed",
            "guard",
            "guard_cause",
            "args_hash",
            "t",
        ],
        "tools_seen": [
            "name",
            "first_seen",
            "last_seen",
            "calls",
            "errors",
            "listed",
            "is_write",
        ],
    }


def test_open_index_refuses_another_version(tmp_path):
    path = tmp_path / "index.db"
    connection = sqlite3.connect(path)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    connection.commit()
    connection.close()
    with pytest.raises(IndexUnavailable) as caught:
        open_index(path)
    assert str(caught.value) == UNUSABLE
    assert "vetlayer reindex" in UNUSABLE


@pytest.mark.parametrize("content", [b"", b"not a database at all" * 100, bytes(range(256)) * 40])
def test_open_index_refuses_a_file_that_is_not_a_database(tmp_path, content):
    path = tmp_path / "index.db"
    path.write_bytes(content)
    with pytest.raises(IndexUnavailable) as caught:
        open_index(path)
    assert str(caught.value) == UNUSABLE


def test_open_index_refuses_a_missing_file_and_never_creates_it(tmp_path):
    with pytest.raises(IndexUnavailable):
        open_index(tmp_path / "index.db")
    assert not (tmp_path / "index.db").exists()


def test_open_index_is_read_only(tmp_path):
    main_session(tmp_path)
    _, path = build(tmp_path)
    connection = open_index(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("DELETE FROM calls")
    finally:
        connection.close()


def leftovers(tmp_path):
    return sorted(entry.name for entry in tmp_path.iterdir() if entry.name != "sessions")


def test_a_successful_build_replaces_the_old_index_and_leaves_no_temporary_file(tmp_path):
    main_session(tmp_path)
    (tmp_path / "index.db").write_bytes(b"an old index")
    build(tmp_path)
    assert leftovers(tmp_path) == ["index.db"]
    assert len(table(tmp_path / "index.db", "sessions")) == 1


def test_a_failed_build_leaves_the_old_index_as_it_was(tmp_path, monkeypatch):
    main_session(tmp_path)
    Session(tmp_path).close()
    _, path = build(tmp_path)
    before = path.read_bytes()
    Session(tmp_path).close()
    real = index_module._insert_session
    calls = []

    def fail_on_the_second(connection, session):
        calls.append(session.id)
        if len(calls) == 2:
            raise sqlite3.OperationalError("disk is gone")
        real(connection, session)

    monkeypatch.setattr(index_module, "_insert_session", fail_on_the_second)
    with pytest.raises(ReindexError) as caught:
        reindex(tmp_path)
    assert len(calls) == 2
    assert str(caught.value) == index_module.CANNOT_WRITE
    assert path.read_bytes() == before
    assert leftovers(tmp_path) == ["index.db"]


def test_an_interrupt_during_the_build_leaves_the_old_index_and_no_file(tmp_path, monkeypatch):
    main_session(tmp_path)
    _, path = build(tmp_path)
    before = path.read_bytes()

    def interrupted(connection, session):
        raise KeyboardInterrupt

    monkeypatch.setattr(index_module, "_insert_session", interrupted)
    with pytest.raises(KeyboardInterrupt):
        reindex(tmp_path)
    assert path.read_bytes() == before
    assert leftovers(tmp_path) == ["index.db"]


def test_a_directory_that_cannot_be_written_is_a_fixed_error(tmp_path):
    main_session(tmp_path)
    tmp_path.chmod(0o500)
    try:
        if os.access(tmp_path, os.W_OK):
            pytest.skip("the directory is writable whatever its mode")
        with pytest.raises(ReindexError) as caught:
            reindex(tmp_path)
    finally:
        tmp_path.chmod(0o700)
    assert str(caught.value) == index_module.CANNOT_WRITE


def test_a_missing_directory_is_a_fixed_error(tmp_path):
    with pytest.raises(ReindexError) as caught:
        reindex(tmp_path / "nowhere")
    assert str(caught.value) == index_module.CANNOT_READ


def test_a_file_in_place_of_the_directory_is_a_fixed_error(tmp_path):
    (tmp_path / "file").write_text("x")
    with pytest.raises(ReindexError):
        reindex(tmp_path / "file")


def test_a_second_build_replaces_the_first(tmp_path):
    main_session(tmp_path)
    build(tmp_path)
    Session(tmp_path).close()
    result, path = build(tmp_path)
    assert result.sessions == 2 and len(table(path, "sessions")) == 2


def test_last_event_of_a_closed_session_is_its_end(tmp_path):
    main_session(tmp_path)
    build(tmp_path)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["last_event"] == row["ended"] is not None


def test_last_event_of_an_open_session_is_its_last_event(tmp_path):
    session = Session(tmp_path)
    initialize(session)
    session.list_tools(SECOND_LIST)
    build(tmp_path)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["ended"] is None
    assert row["last_event"] == session.events()[-1]["t"] > row["started"]


def test_last_event_ignores_a_torn_or_hostile_last_line(tmp_path):
    session = Session(tmp_path)
    initialize(session)
    session.list_tools(SECOND_LIST)
    last = session.events()[-1]["t"]
    other = session.events()[0]["session"]
    with session.recorder.path.open("a") as handle:
        handle.write('{"t":"2030-01-01T00:00:00.000Z","kind":"zzz","session":"' + other + '"}\n')
        handle.write('{"t":"2031-01-01T00:00:00.000Z","session":"s_x","kind":"other"}\n')
        handle.write('{"t":"2032-01-01T00:00:00.000Z","kind":"requ')
    build(tmp_path)
    [row] = table(tmp_path / "index.db", "sessions")
    assert row["last_event"] == last


def test_last_event_uses_only_a_timestamp_in_the_recorders_format(tmp_path):
    session = Session(tmp_path)
    initialize(session)
    good = session.events()[-1]["t"]
    other = session.events()[0]["session"]
    with session.recorder.path.open("a") as handle:
        for stamp in ("yesterday", "2030-01-01", 5, None, "2030-01-01T00:00:00Z"):
            handle.write(json.dumps({"t": stamp, "session": other, "kind": "other"}) + "\n")
    build(tmp_path)
    assert table(tmp_path / "index.db", "sessions")[0]["last_event"] == good


def test_last_event_is_null_without_a_usable_timestamp(tmp_path):
    session = Session(tmp_path)
    session.close()
    lines = session.raw().decode().splitlines()
    path = session.recorder.path
    path.write_text("\n".join(line.replace('"t":"2026', '"t":"x2026') for line in lines) + "\n")
    build(tmp_path)
    assert table(tmp_path / "index.db", "sessions")[0]["last_event"] is None
