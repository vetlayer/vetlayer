"""What the index holds of the guard's own count and of the guard's words outside the calls:
`sessions.guard_passed_on`, `sessions.held_outside_calls` and `sessions.confirmed_outside_calls`.

The sessions are made by the real recorder, told what a guard decided; the hostile ones are
those files with one value changed. A call the recorder cannot read plainly, here one whose
params has a look-alike of `_meta`, is an `other` event that carries the guard's word.
"""

import json
import sqlite3
from pathlib import Path

import pytest
from index_sessions import table
from recording import Session
from test_cli import invoke

from vetlayer.index import SCHEMA, SCHEMA_VERSION, UNUSABLE, IndexUnavailable, open_index, reindex

ARGS = {"ticket_id": "t1"}
WORDS = ("held", "confirmed")
COUNT_COLUMNS = ["guard_passed_on", "held_outside_calls", "confirmed_outside_calls"]


def call(request_id: object, name: str, arguments: dict, **params: object) -> dict:
    inner = {"name": name, "arguments": arguments, **params}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": inner}


def guarded(directory: Path, **options: object) -> Session:
    options = {"token_param": "confirm_token", "guarded_tools": ["delete_ticket"], **options}
    return Session(directory, **options)


def outside(session: Session, request_id: int, word: str, side: str = "client") -> None:
    """A call the recorder writes as an `other` event, carrying `word`."""
    message = call(request_id, "delete_ticket", ARGS, _Meta={})
    session.recorder.message(side, message, guard=word)


def counts(directory: Path) -> tuple:
    reindex(directory)
    (row,) = table(directory / "index.db", "sessions")
    return tuple(row[name] for name in COUNT_COLUMNS)


def counts_in_place(directory: Path) -> list[tuple]:
    """The counts of the index as it stands, read through `open_index`."""
    connection = open_index(directory / "index.db")
    try:
        return connection.execute(f"SELECT {', '.join(COUNT_COLUMNS)} FROM sessions").fetchall()
    finally:
        connection.close()


def rewritten(directory: Path, edit) -> None:
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    edit(events)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def ended_with(value: object):
    def edit(events):
        assert events[-1]["kind"] == "session_end"
        events[-1]["guard_passed_on"] = value

    return edit


# Failure paths first.


@pytest.mark.parametrize(
    "value", ["3", -1, True, False, 3.0, None, [3], {"n": 3}, 2**53, 2**53 + 1, 2**64, "", 1e300]
)
def test_a_count_that_is_not_a_count_is_stored_as_unknown_and_the_line_still_counts(
    tmp_path, value
):
    session = guarded(tmp_path)
    session.close(guard_passed_on=2)
    rewritten(tmp_path, ended_with(value))
    assert reindex(tmp_path).lines_skipped == 0
    assert counts(tmp_path) == (None, 0, 0)
    (row,) = table(tmp_path / "index.db", "sessions")
    assert row["end_reason"] == "close" and row["ended"] is not None


def test_a_session_end_without_the_count_is_stored_as_unknown(tmp_path):
    guarded(tmp_path).close()
    assert counts(tmp_path) == (None, 0, 0)


def test_a_session_cut_off_before_its_end_has_no_count(tmp_path):
    session = guarded(tmp_path)
    outside(session, 5, "confirmed")
    session.close(guard_passed_on=1)

    def cut(events):
        del events[-1]

    rewritten(tmp_path, cut)
    assert counts(tmp_path) == (None, 0, 1)


def test_a_count_in_a_session_recorded_with_the_guard_off_is_not_stored(tmp_path):
    session = guarded(tmp_path)
    session.close(guard_passed_on=4)

    def off(events):
        del events[0]["guard"]

    rewritten(tmp_path, off)
    assert counts(tmp_path) == (None, 0, 0)


def test_words_in_a_session_recorded_with_the_guard_off_are_not_counted(tmp_path):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    outside(session, 6, "confirmed")
    session.close(guard_passed_on=1)

    def off(events):
        events[0]["guard"] = False

    rewritten(tmp_path, off)
    assert counts(tmp_path) == (None, 0, 0)


@pytest.mark.parametrize("word", ["allowed", "Held", "CONFIRMED", "confirmed ", "", 1, None])
def test_a_word_outside_the_guards_words_is_not_counted(tmp_path, word):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    session.close(guard_passed_on=0)

    def edit(events):
        (event,) = [event for event in events if event.get("guard") == "held"]
        event["guard"] = word

    rewritten(tmp_path, edit)
    assert counts(tmp_path) == (0, 0, 0)


@pytest.mark.parametrize("side", ["server", "proxy", None])
def test_a_word_on_an_event_that_is_not_of_the_client_is_not_counted(tmp_path, side):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    outside(session, 6, "confirmed")
    session.close(guard_passed_on=1)

    def edit(events):
        for event in events:
            if event.get("guard") in ("held", "confirmed"):
                if side is None:
                    del event["from"]
                else:
                    event["from"] = side

    rewritten(tmp_path, edit)
    assert counts(tmp_path) == (1, 0, 0)


def test_a_word_on_a_line_that_is_plainly_no_tool_call_is_not_counted(tmp_path):
    """The guard holds and confirms `tools/call` lines alone, so a word on a request of another
    method, a notification or an answer is not of a call."""
    session = guarded(tmp_path)
    message = session.recorder.message
    message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, guard="held")
    message("client", {"jsonrpc": "2.0", "method": "notifications/initialized"}, guard="held")
    message("client", {"jsonrpc": "2.0", "id": 9, "result": {}}, guard="confirmed")
    session.close(guard_passed_on=0)
    kinds = [event["kind"] for event in session.events() if event.get("guard") in WORDS]
    assert kinds == ["request", "notification", "response"]
    assert counts(tmp_path) == (0, 0, 0)


def test_a_word_after_the_session_end_is_skipped_and_not_counted(tmp_path):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    session.close(guard_passed_on=0)

    def edit(events):
        (event,) = [event for event in events if event.get("guard") == "held"]
        events.append({**event, "guard": "confirmed", "seq": 99})

    rewritten(tmp_path, edit)
    assert reindex(tmp_path).lines_skipped == 1
    assert counts(tmp_path) == (0, 1, 0)


def test_a_word_on_a_call_that_is_a_row_is_not_counted_outside(tmp_path):
    session = guarded(tmp_path)
    session.recorder.message("client", call(5, "delete_ticket", ARGS), guard="held")
    session.close(guard_passed_on=0)
    assert counts(tmp_path) == (0, 0, 0)
    (row,) = table(tmp_path / "index.db", "calls")
    assert row["guard"] == "held"


# An index of the versions before: 5, without the two columns of a lost message's word, and 6,
# without the three of the guard's count. Each is refused and rebuilt.

LOST_COLUMNS = ", guard_unwritten INTEGER NOT NULL, guard_unsaid INTEGER NOT NULL"
COUNT_SCHEMA = (
    ", guard_passed_on INTEGER, held_outside_calls INTEGER NOT NULL,"
    " confirmed_outside_calls INTEGER NOT NULL"
)
BEFORE = {
    5: tuple(statement.replace(LOST_COLUMNS, "") for statement in SCHEMA),
    6: tuple(statement.replace(COUNT_SCHEMA, "") for statement in SCHEMA),
}


def version_before(path: Path, version: int) -> None:
    connection = sqlite3.connect(path)
    for statement in BEFORE[version]:
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {version}")
    connection.commit()
    connection.close()


def test_the_version_is_seven_and_the_indexes_before_it_differ_only_by_the_new_columns():
    assert SCHEMA_VERSION == 7
    for version, schema in BEFORE.items():
        assert schema[1:] == SCHEMA[1:], version
        assert schema[0] != SCHEMA[0], version
    assert BEFORE[5][0].endswith("tool_lists INTEGER NOT NULL" + COUNT_SCHEMA + ")")
    assert BEFORE[6][0].endswith("tool_lists INTEGER NOT NULL" + LOST_COLUMNS + ")")


@pytest.mark.parametrize("version", [4, 5, 6])
def test_an_index_of_a_version_before_is_refused_with_the_sentence_that_names_reindex(
    tmp_path, version
):
    if version == 4:
        sqlite3.connect(tmp_path / "index.db").execute("PRAGMA user_version = 4").connection.close()
    else:
        version_before(tmp_path / "index.db", version)
    with pytest.raises(IndexUnavailable) as caught:
        open_index(tmp_path / "index.db")
    assert str(caught.value) == UNUSABLE


@pytest.mark.parametrize("version", sorted(BEFORE))
def test_reindex_replaces_an_index_of_a_version_before(tmp_path, version):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    session.recorder.lost("client")
    session.close(guard_passed_on=0)
    version_before(tmp_path / "index.db", version)
    reindex(tmp_path)
    connection = open_index(tmp_path / "index.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (7,)
        columns = ", ".join(["guard_unsaid", *COUNT_COLUMNS])
        found = connection.execute(f"SELECT {columns} FROM sessions").fetchall()
        assert found == [(1, 0, 1, 0)]
    finally:
        connection.close()


@pytest.mark.parametrize("version", sorted(BEFORE))
def test_the_report_rebuilds_an_index_of_a_version_before_beside_session_files(tmp_path, version):
    session = guarded(tmp_path)
    outside(session, 5, "held")
    session.close(guard_passed_on=0)
    version_before(tmp_path / "index.db", version)
    result = invoke("report", "--dir", str(tmp_path), "--json")
    assert result.exit_code == 0 and result.stderr == ""
    assert json.loads(result.stdout)["totals"]["sessions"] == 1
    assert counts_in_place(tmp_path) == [(0, 1, 0)]


@pytest.mark.parametrize("version", sorted(BEFORE))
def test_the_report_refuses_an_index_of_a_version_before_without_session_files(tmp_path, version):
    version_before(tmp_path / "index.db", version)
    result = invoke("report", "--dir", str(tmp_path))
    assert (result.exit_code, result.stdout) == (2, "")
    assert result.stderr == f"vetlayer: {UNUSABLE}\n"


# What a session with the guard on gives.


@pytest.mark.parametrize("value", [0, 1, 7, 2**53 - 1])
def test_the_guards_count_is_stored_as_it_was_written(tmp_path, value):
    guarded(tmp_path).close(guard_passed_on=value)
    assert counts(tmp_path) == (value, 0, 0)


def test_held_and_confirmed_calls_outside_the_rows_are_counted_and_refused_ones_stay_apart(
    tmp_path,
):
    session = guarded(tmp_path)
    session.recorder.message("client", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    outside(session, 5, "held")
    outside(session, 6, "confirmed")
    outside(session, 7, "held")
    outside(session, 8, "refused")
    session.recorder.message("client", call(9, "get_bike", {"bike_id": "b1"}, _Meta={}))
    session.close(guard_passed_on=2)
    words = [(event["kind"], event.get("guard")) for event in session.events()[3:-1]]
    assert words == [
        ("other", "held"),
        ("other", "confirmed"),
        ("other", "held"),
        ("other", "refused"),
        ("other", None),
    ]
    assert counts(tmp_path) == (2, 2, 1)
    (row,) = table(tmp_path / "index.db", "guard_other")
    assert (row["cause"], row["n"]) == ("other", 1)
    assert table(tmp_path / "index.db", "calls") == []


def test_the_columns_stand_last_in_the_sessions_table(tmp_path):
    reindex(tmp_path)
    connection = sqlite3.connect(tmp_path / "index.db")
    try:
        names = [row[1] for row in connection.execute("PRAGMA table_info(sessions)")]
        kinds = {
            row[1]: (row[2], row[3]) for row in connection.execute("PRAGMA table_info(sessions)")
        }
    finally:
        connection.close()
    assert names[-6:] == ["tool_lists", "guard_unwritten", "guard_unsaid", *COUNT_COLUMNS]
    assert kinds["guard_passed_on"] == ("INTEGER", 0)
    assert kinds["held_outside_calls"] == kinds["confirmed_outside_calls"] == ("INTEGER", 1)
