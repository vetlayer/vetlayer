"""What the index holds about the guard: `sessions.guard`, the guard columns of `calls`, and
the table `guard_other`.

The sessions are made by the real recorder, told what a guard decided; the hostile ones are
those files with one value changed.
"""

import json
import sqlite3
from pathlib import Path

import pytest
from index_sessions import FIRST_LIST, OK, connect, initialize, main_session, table
from recording import Session

from vetlayer.index import (
    SCHEMA,
    SCHEMA_VERSION,
    TABLE_NAMES,
    UNUSABLE,
    IndexUnavailable,
    open_index,
    reindex,
)
from vetlayer.record import GUARD_CAUSES

HELD = {"isError": True, "content": [{"type": "text", "text": "held"}]}
TOKEN = "zq-token"


def call(request_id: int, name: str, arguments: dict) -> dict:
    params = {"name": name, "arguments": arguments}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


def answer(request_id: int, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def guarded_session(directory: Path) -> Session:
    """A session with the guard on: a call held, confirmed, refused, let through, and three
    refused lines that are no calls."""
    session = Session(directory, token_param="confirm_token")
    initialize(session)
    session.list_tools(FIRST_LIST)
    recorder = session.recorder
    args = {"ticket_id": "t1"}
    recorder.message("client", call(10, "delete_ticket", args), guard="held")
    session.mono.value += 0.004
    recorder.message("proxy", answer(10, HELD))
    confirming = call(11, "delete_ticket", {**args, "confirm_token": TOKEN})
    recorder.message("client", confirming, guard="confirmed")
    session.mono.value += 0.2
    recorder.message("server", answer(11, OK))
    recorder.message("client", confirming | {"id": 12}, guard="refused", cause="used")
    recorder.message("proxy", answer(12, HELD))
    recorder.message("client", call(13, "search_tickets", {"status": "open"}))
    recorder.message("server", answer(13, OK))
    ping = {"jsonrpc": "2.0", "id": 14, "method": "ping"}
    recorder.message("client", [ping, 7], guard="refused", cause="unreadable")
    recorder.message("client", [8], guard="refused", cause="unreadable")
    recorder.message("client", {"jsonrpc": "2.0", "id": 15, "method": "ping"}, guard="refused")
    session.close()
    return session


def rewritten(directory: Path, edit) -> None:
    """The one session file of `directory` with its events changed by `edit`."""
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    edit(events)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def calls_of(directory: Path) -> list[tuple]:
    reindex(directory)
    return [
        (row["tool"], row["guarded"], row["confirmed"], row["guard"], row["guard_cause"])
        for row in table(directory / "index.db", "calls")
    ]


# Refusals first


def confirmed_with(directory: Path, sender: str, unpaired: bool = False) -> None:
    """One confirmed call, and an answer from this sender. With `unpaired` two requests have the
    id, so that nothing is known of whose answer it is."""
    session = Session(directory, token_param="confirm_token")
    session.list_tools(FIRST_LIST)
    for _ in range(1 + unpaired):
        session.recorder.message("client", call(10, "delete_ticket", {}), guard="confirmed")
    session.recorder.message(sender, answer(10, HELD))
    session.close()


def test_a_confirmed_call_that_the_proxy_answered_is_a_refused_one(tmp_path):
    """The proxy answers only what it did not send, so the server never got this call."""
    confirmed_with(tmp_path, "proxy")
    assert calls_of(tmp_path) == [("delete_ticket", 1, 0, "refused", "not_recorded")]


def test_a_confirmed_call_that_the_server_answered_or_whose_answer_is_not_known_stays(tmp_path):
    confirmed_with(tmp_path / "server", "server")
    assert calls_of(tmp_path / "server") == [("delete_ticket", 1, 1, "confirmed", None)]
    confirmed_with(tmp_path / "two", "proxy", unpaired=True)
    assert calls_of(tmp_path / "two") == 2 * [("delete_ticket", 1, 1, "confirmed", None)]


def test_the_version_is_seven():
    assert SCHEMA_VERSION == 7
    assert TABLE_NAMES == (
        "sessions",
        "calls",
        "tools_seen",
        "session_tools",
        "guard_other",
        "guarded_tools",
        "built_from",
    )


VERSION_TWO = (
    "CREATE TABLE sessions (id TEXT PRIMARY KEY, started TEXT, ended TEXT, client TEXT,"
    " client_version TEXT, protocol TEXT, tool_calls INTEGER NOT NULL, errors INTEGER NOT NULL,"
    " end_reason TEXT, last_event TEXT, pairing_stopped_client TEXT,"
    " pairing_stopped_server TEXT, responses INTEGER NOT NULL, unpaired INTEGER NOT NULL)",
    "CREATE TABLE calls (session TEXT NOT NULL, seq INTEGER NOT NULL, tool TEXT NOT NULL,"
    " ok INTEGER, ms INTEGER, bytes INTEGER, error_code INTEGER, is_write INTEGER,"
    " guarded INTEGER, confirmed INTEGER, args_hash TEXT, t TEXT, PRIMARY KEY (session, seq))",
    *SCHEMA[2:4],
)


def version_two(path: Path) -> None:
    connection = sqlite3.connect(path)
    for statement in VERSION_TWO:
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 2")
    connection.commit()
    connection.close()


def test_an_index_of_version_two_is_refused_with_the_sentence_that_names_reindex(tmp_path):
    version_two(tmp_path / "index.db")
    with pytest.raises(IndexUnavailable) as caught:
        open_index(tmp_path / "index.db")
    assert str(caught.value) == UNUSABLE and "vetlayer reindex" in UNUSABLE


@pytest.mark.parametrize("name", ["guard_other", "guarded_tools"])
def test_an_index_of_this_version_without_a_table_of_the_guard_is_refused(tmp_path, name):
    path = tmp_path / "index.db"
    connection = sqlite3.connect(path)
    for statement in SCHEMA:
        if f"TABLE {name} " not in statement:
            connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()
    connection.close()
    with pytest.raises(IndexUnavailable):
        open_index(path)


def test_reindex_replaces_an_index_of_version_two(tmp_path):
    guarded_session(tmp_path)
    version_two(tmp_path / "index.db")
    reindex(tmp_path)
    connection = open_index(tmp_path / "index.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (7,)
        assert connection.execute("SELECT count(*) FROM guard_other").fetchone() == (2,)
    finally:
        connection.close()


@pytest.mark.parametrize("value", [1, "true", "yes", None, [True], {"on": True}, 1.0, False])
def test_a_session_start_whose_guard_is_not_exactly_true_is_no_guarded_session(tmp_path, value):
    guarded_session(tmp_path)

    def edit(events):
        events[0]["guard"] = value

    rewritten(tmp_path, edit)
    reindex(tmp_path)
    (row,) = table(tmp_path / "index.db", "sessions")
    assert row["guard"] == 0


@pytest.mark.parametrize("word", ["Held", "", "allowed", 1, True, None, ["held"], {"held": 1}])
def test_a_guard_word_outside_the_set_is_no_guard_value(tmp_path, word):
    guarded_session(tmp_path)

    def edit(events):
        for event in events:
            if "guard" in event and event["kind"] != "session_start":
                event["guard"] = word

    rewritten(tmp_path, edit)
    rows = calls_of(tmp_path)
    assert [row[1:] for row in rows] == [(0, None, None, None)] * 4
    assert table(tmp_path / "index.db", "guard_other") == []


@pytest.mark.parametrize("cause", ["USED", "", "plantedmark4471", 7, True, ["used"], {"a": 1}])
def test_a_cause_outside_the_set_is_the_fixed_word_other(tmp_path, cause):
    guarded_session(tmp_path)

    def edit(events):
        for event in events:
            if "cause" in event:
                event["cause"] = cause

    rewritten(tmp_path, edit)
    rows = calls_of(tmp_path)
    assert rows[2] == ("delete_ticket", 1, 0, "refused", "other")
    session = rows and table(tmp_path / "index.db", "sessions")[0]["id"]
    assert table(tmp_path / "index.db", "guard_other") == [
        {"session": session, "cause": "other", "n": 3}
    ]
    assert b"plantedmark4471" not in (tmp_path / "index.db").read_bytes()


def test_a_cause_beside_a_word_that_is_not_refused_is_not_stored(tmp_path):
    guarded_session(tmp_path)

    def edit(events):
        for event in events:
            if event.get("guard") in ("held", "confirmed"):
                event["cause"] = "used"

    rewritten(tmp_path, edit)
    rows = calls_of(tmp_path)
    assert rows[0] == ("delete_ticket", 1, 0, "held", None)
    assert rows[1] == ("delete_ticket", 1, 1, "confirmed", None)


def test_a_refused_line_the_index_skips_is_not_counted(tmp_path):
    guarded_session(tmp_path)

    def edit(events):
        for event in events:
            if event["kind"] == "other":
                event["session"] = "s_another"

    rewritten(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.lines_skipped == 2
    rows = table(tmp_path / "index.db", "guard_other")
    assert [(row["cause"], row["n"]) for row in rows] == [("other", 1), ("unreadable", 1)]


@pytest.mark.parametrize("field", ["id", "method"])
def test_a_refused_request_the_index_skips_is_not_counted(tmp_path, field):
    session = Session(tmp_path, token_param="confirm_token")
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    session.recorder.message("client", ping, guard="refused", cause="cap")
    session.recorder.message("client", ping | {"id": 2}, guard="refused", cause="cap")
    session.close()

    def edit(events):
        events[1][field] = None

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1
    rows = table(tmp_path / "index.db", "guard_other")
    assert [(row["cause"], row["n"]) for row in rows] == [("cap", 1)]


@pytest.mark.parametrize("kind", ["notification", "response"])
def test_a_refused_event_after_the_session_end_is_skipped_and_not_counted(tmp_path, kind):
    session = Session(tmp_path, token_param="confirm_token")
    session.close()

    def edit(events):
        late = {**events[-1], "kind": kind, "from": "client", "id": 1, "method": "ping"}
        events.append({**late, "guard": "refused", "cause": "used"})

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1
    assert table(tmp_path / "index.db", "guard_other") == []


def test_held_and_confirmed_lines_that_are_no_calls_are_not_counted(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    session.recorder.message("client", ping, guard="held")
    session.recorder.message("client", ping | {"id": 2}, guard="confirmed")
    session.close()
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "guard_other") == []


# What a session with the guard on gives


def test_the_session_row_says_the_guard_was_on(tmp_path):
    session = guarded_session(tmp_path)
    reindex(tmp_path)
    (row,) = table(tmp_path / "index.db", "sessions")
    assert row["guard"] == 1
    assert list(row)[-7:-3] == ["guard", "tool_lists", "guard_unwritten", "guard_unsaid"]
    assert row["tool_calls"] == 4
    assert row["responses"] == len(session.of_kind("response")) == 6


def test_the_guard_columns_of_the_calls(tmp_path):
    guarded_session(tmp_path)
    assert calls_of(tmp_path) == [
        ("delete_ticket", 1, 0, "held", None),
        ("delete_ticket", 1, 1, "confirmed", None),
        ("delete_ticket", 1, 0, "refused", "used"),
        ("search_tickets", 0, None, None, None),
    ]


@pytest.mark.parametrize("cause", GUARD_CAUSES)
def test_every_cause_of_the_fixed_set_is_stored_as_it_is(tmp_path, cause):
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(FIRST_LIST)
    message = call(5, "delete_ticket", {"ticket_id": "t1"})
    session.recorder.message("client", message, guard="refused", cause=cause)
    session.recorder.message("client", 7, guard="refused", cause=cause)
    session.close()
    assert calls_of(tmp_path) == [("delete_ticket", 1, 0, "refused", cause)]
    (row,) = table(tmp_path / "index.db", "guard_other")
    assert (row["cause"], row["n"]) == (cause, 1)


def test_a_refused_call_without_a_cause_has_none(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(FIRST_LIST)
    message = call(5, "delete_ticket", {"ticket_id": "t1"})
    session.recorder.message("client", message, guard="refused")
    session.close()
    assert calls_of(tmp_path) == [("delete_ticket", 1, 0, "refused", None)]


def test_an_answer_of_the_proxy_attaches_to_its_call_as_a_servers_does(tmp_path):
    session = guarded_session(tmp_path)
    reindex(tmp_path)
    held, confirmed, refused, plain = table(tmp_path / "index.db", "calls")
    answers = [event for event in session.of_kind("response") if event["from"] == "proxy"]
    assert (held["ok"], held["ms"], held["bytes"]) == (0, 4, answers[0]["bytes"])
    assert (confirmed["ok"], confirmed["ms"]) == (1, 200)
    assert (refused["ok"], refused["bytes"]) == (0, answers[1]["bytes"])
    assert plain["ok"] == 1
    assert held["args_hash"] == confirmed["args_hash"] == refused["args_hash"]


def test_refused_lines_that_are_no_calls_are_counted_by_cause(tmp_path):
    session = guarded_session(tmp_path)
    reindex(tmp_path)
    name = session.recorder.session_id
    assert table(tmp_path / "index.db", "guard_other") == [
        {"session": name, "cause": "other", "n": 1},
        {"session": name, "cause": "unreadable", "n": 2},
    ]


def test_a_refused_line_is_counted_whatever_event_carries_the_word(tmp_path):
    """A `tools/call` without an id is a notification, and a refused batch without a call has
    the word on its first event, which can be a notification or a response of the client."""
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(FIRST_LIST)
    message = session.recorder.message
    lone = call(5, "delete_ticket", {"ticket_id": "t1"})
    del lone["id"]
    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    message("client", lone, guard="refused", cause="unreadable")
    message("client", [note, 7], guard="refused", cause="lookalike")
    message("client", [answer(3, {}), 7], guard="refused", cause="cap")
    session.close()
    words = [event["kind"] for event in session.events() if event.get("guard") == "refused"]
    assert words == ["notification", "notification", "response"]
    assert calls_of(tmp_path) == []
    rows = table(tmp_path / "index.db", "guard_other")
    assert [(row["cause"], row["n"]) for row in rows] == [
        ("cap", 1),
        ("lookalike", 1),
        ("unreadable", 1),
    ]


def test_a_file_without_a_word_of_the_guard_indexes_as_before(tmp_path):
    main_session(tmp_path)
    reindex(tmp_path)
    (row,) = table(tmp_path / "index.db", "sessions")
    assert row["guard"] == 0
    calls = table(tmp_path / "index.db", "calls")
    assert len(calls) == 7
    for found in calls:
        assert (found["guarded"], found["confirmed"]) == (0, None)
        assert (found["guard"], found["guard_cause"]) == (None, None)
    assert table(tmp_path / "index.db", "guard_other") == []


def test_the_columns(tmp_path):
    reindex(tmp_path)
    connection = connect(tmp_path / "index.db")
    try:
        columns = {
            name: [row[1] for row in connection.execute(f"PRAGMA table_info({name})")]
            for name in ("calls", "guard_other", "guarded_tools")
        }
        last = [row[1] for row in connection.execute("PRAGMA table_info(sessions)")][-7:-3]
    finally:
        connection.close()
    assert last == ["guard", "tool_lists", "guard_unwritten", "guard_unsaid"]
    assert columns == {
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
        "guard_other": ["session", "cause", "n"],
        "guarded_tools": ["session", "name", "listed"],
    }
