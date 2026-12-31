"""What the index says about a session's pairing: where it stopped and what went unpaired."""

import re
import sqlite3

import pytest
from index_sessions import FIRST_LIST, OK, connect, main_session, table
from recording import Session
from test_index_hostile import PLANTED, of_kind, planted_copy

import vetlayer.index as index_module
import vetlayer.record as record_module
from vetlayer.index import SCHEMA, SCHEMA_VERSION, UNUSABLE, IndexUnavailable, open_index, reindex

GAP = {"jsonrpc": "2.0", "id": 1}  # a response-shaped message with neither result nor error


def session_row(tmp_path):
    [row] = table(tmp_path / "index.db", "sessions")
    return row


def drive(directory, client_gap=False, server_gap=False, close=True):
    session = Session(directory)
    session.list_tools(FIRST_LIST)
    if client_gap:
        session.client(GAP)
    if server_gap:
        session.server(GAP)
    for _ in range(2):
        session.result(session.call("search_tickets", {}), OK)
    session.server({"jsonrpc": "2.0", "id": 4242, "result": {}})
    if close:
        session.close()
    return session


def expected_side(session, side):
    ends = of_kind(session.events(), "session_end")
    if not ends:
        return None
    stopped = ends[0]["pairing_stopped"][side]
    return None if stopped is None else stopped["cause"]


def counts(session):
    responses = of_kind(session.events(), "response")
    return len(responses), sum(1 for event in responses if "unpaired" in event)


@pytest.mark.parametrize(
    ("client_gap", "server_gap", "close"),
    [
        (False, False, True),
        (True, False, True),
        (False, True, True),
        (True, True, True),
        (True, True, False),
    ],
    ids=["neither", "client", "server", "both", "no session_end"],
)
def test_the_causes_of_each_side(tmp_path, client_gap, server_gap, close):
    session = drive(tmp_path, client_gap, server_gap, close)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert row["pairing_stopped_client"] == expected_side(session, "client")
    assert row["pairing_stopped_server"] == expected_side(session, "server")
    if close and client_gap:
        assert row["pairing_stopped_client"] == "shape"
    if close and server_gap:
        assert row["pairing_stopped_server"] == "shape"
    if not close:
        assert row["pairing_stopped_client"] is None and row["pairing_stopped_server"] is None
    responses, unpaired = counts(session)
    assert (row["responses"], row["unpaired"]) == (responses, unpaired)
    assert unpaired >= 1


def test_a_session_with_everything_paired_has_no_unpaired_responses(tmp_path):
    session = main_session(tmp_path)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert row["responses"] == len(session.of_kind("response")) and row["unpaired"] == 0


def end_with(value):
    def edit(events):
        events[-1]["pairing_stopped"] = value

    return edit


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ("other", "other")),
        ({"client": None, "server": None}, (None, None)),
        ({"client": {"seq": 3, "cause": "id"}, "server": None}, ("id", None)),
        ({"client": None, "server": {"seq": 3, "cause": "lost"}}, (None, "lost")),
        (
            {"client": {"cause": "limit"}, "server": {"seq": 1, "cause": "batch"}},
            ("limit", "batch"),
        ),
        (5, ("other", "other")),
        ("shape", ("other", "other")),
        ([], ("other", "other")),
        ({}, ("other", "other")),
        ({"client": None}, (None, "other")),
        ({"client": 5, "server": "id"}, ("other", "other")),
        ({"client": [], "server": True}, ("other", "other")),
        ({"client": {"seq": 1, "cause": "bogus"}, "server": None}, ("other", None)),
        ({"client": {"seq": 1, "cause": 7}, "server": {"seq": 1}}, ("other", "other")),
        ({"client": {"cause": ["id"]}, "server": {"cause": None}}, ("other", "other")),
        ({"client": {"cause": "ID"}, "server": {"cause": "id "}}, ("other", "other")),
    ],
)
def test_each_shape_of_pairing_stopped(tmp_path, value, expected):
    planted_copy(tmp_path, end_with(value))
    result = reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == expected
    assert result.lines_skipped == 0


def test_a_session_end_without_pairing_stopped_has_no_causes(tmp_path):
    def edit(events):
        del events[-1]["pairing_stopped"]

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == (None, None)


def test_every_cause_the_recorder_writes_is_stored_as_itself(tmp_path):
    for cause in sorted(index_module.CAUSES):
        planted_copy(tmp_path, end_with({"client": {"seq": 0, "cause": cause}, "server": None}))
    reindex(tmp_path)
    stored = {row["pairing_stopped_client"] for row in table(tmp_path / "index.db", "sessions")}
    assert stored == set(index_module.CAUSES)


def test_the_causes_are_the_recorders():
    doc = record_module.__doc__
    sentence = re.search(r"The causes written in `pairing_stopped` are (.*?)\.\n", doc, re.S)
    assert sentence
    listed = re.sub(r"\(.*?\)", "", sentence.group(1))
    words = set(re.findall(r"`(\w+)`", listed))
    assert words == set(index_module.CAUSES)


def test_the_unpaired_words_are_the_recorders():
    doc = " ".join(record_module.__doc__.split())
    assert '`"gap"`' in doc and '`"ambiguous"`' in doc and '`"unknown"`' in doc
    assert set(index_module.UNPAIRED) == {"gap", "ambiguous", "unknown"}


@pytest.mark.parametrize("word", ["gap", "ambiguous", "unknown"])
def test_each_unpaired_word_counts(tmp_path, word):
    def edit(events):
        of_kind(events, "response")[-1]["unpaired"] = word

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert (session_row(tmp_path)["responses"], session_row(tmp_path)["unpaired"]) == (3, 1)


@pytest.mark.parametrize("value", ["bogus", "GAP", 5, None, ["gap"], {}, True, ""])
def test_another_unpaired_value_is_a_response_but_not_unpaired(tmp_path, value):
    def edit(events):
        of_kind(events, "response")[-1]["unpaired"] = value

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["responses"], row["unpaired"]) == (3, 0)


def test_mixed_responses_are_counted(tmp_path):
    def edit(events):
        responses = of_kind(events, "response")
        words = ["gap", "ambiguous", "unknown", "bogus", 5, None]
        for word in words:
            events.append(dict(responses[-1], unpaired=word))
        events.sort(key=lambda event: event["kind"] == "session_end")

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["responses"], row["unpaired"]) == (3 + 6, 3)


def test_a_response_without_an_id_is_a_skipped_line_and_not_counted(tmp_path):
    def edit(events):
        events.insert(-1, {"session": events[0]["session"], "kind": "response", "ok": True})

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    assert result.lines_skipped == 1 and session_row(tmp_path)["responses"] == 3


def test_nothing_from_the_file_reaches_the_database_through_these_columns(tmp_path):
    def edit(events):
        responses = of_kind(events, "response")
        responses[-1]["unpaired"] = f"gap-{PLANTED}"
        events[-1]["pairing_stopped"] = {
            "client": {"seq": 1, "cause": f"cause-{PLANTED}"},
            "server": {"seq": 1, "cause": [PLANTED]},
        }

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == ("other", "other")
    assert row["unpaired"] == 0
    assert PLANTED.encode() not in (tmp_path / "index.db").read_bytes()


# --- the first session_end decides ---------------------------------------------


def late_response(events, word="gap"):
    return dict(of_kind(events, "response")[-1], seq=900, unpaired=word)


def test_the_first_session_end_decides_the_pairing_columns(tmp_path):
    def edit(events):
        events[-1]["pairing_stopped"] = {"client": {"seq": 1, "cause": "id"}, "server": None}
        second = dict(events[-1], seq=901)
        second["pairing_stopped"] = {"client": None, "server": {"seq": 2, "cause": "lost"}}
        events.extend([late_response(events), second])

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == ("id", None)
    assert (row["responses"], row["unpaired"]) == (3, 0)
    assert result.lines_skipped == 2


def test_a_late_pairing_stopped_does_not_fill_in_an_end_without_one(tmp_path):
    def edit(events):
        del events[-1]["pairing_stopped"]
        second = dict(events[-1], seq=901)
        second["pairing_stopped"] = {"client": {"seq": 1, "cause": "id"}, "server": None}
        events.extend([late_response(events), second])

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    row = session_row(tmp_path)
    assert (row["pairing_stopped_client"], row["pairing_stopped_server"]) == (None, None)
    assert (row["responses"], row["unpaired"]) == (3, 0)


# --- the version of the index --------------------------------------------------


VERSION_ONE_SESSIONS = (
    "CREATE TABLE sessions (id TEXT PRIMARY KEY, started TEXT, ended TEXT, client TEXT,"
    " client_version TEXT, protocol TEXT, tool_calls INTEGER NOT NULL, errors INTEGER NOT NULL,"
    " end_reason TEXT, last_event TEXT)"
)


def old_index(path):
    """An index as version 1 wrote it: `sessions` without the pairing columns."""
    connection = sqlite3.connect(path)
    for statement in (VERSION_ONE_SESSIONS, *SCHEMA[1:]):
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()


def test_an_index_of_version_one_is_refused_by_open_index(tmp_path):
    old_index(tmp_path / "index.db")
    with pytest.raises(IndexUnavailable) as caught:
        open_index(tmp_path / "index.db")
    assert str(caught.value) == UNUSABLE


def test_reindex_replaces_an_index_of_version_one(tmp_path):
    main_session(tmp_path)
    old_index(tmp_path / "index.db")
    reindex(tmp_path)
    connection = open_index(tmp_path / "index.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        assert connection.execute("SELECT count(*) FROM sessions").fetchone() == (1,)
    finally:
        connection.close()


def test_the_pairing_columns_stand_together_before_the_guard_columns_of_sessions(tmp_path):
    main_session(tmp_path)
    reindex(tmp_path)
    connection = connect(tmp_path / "index.db")
    try:
        names = [row[1] for row in connection.execute("PRAGMA table_info(sessions)")]
        kinds = {
            row[1]: (row[2], row[3]) for row in connection.execute("PRAGMA table_info(sessions)")
        }
    finally:
        connection.close()
    assert names[-12:] == [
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
    ]
    assert kinds["responses"] == ("INTEGER", 1) and kinds["unpaired"] == ("INTEGER", 1)
    assert kinds["pairing_stopped_client"] == ("TEXT", 0)
