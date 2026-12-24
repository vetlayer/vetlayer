"""Behaviours a mutation review showed were not pinned; each test names what it guards."""

import os
import secrets

import pytest
from index_sessions import FIRST_LIST, OK, initialize, table
from recording import Session, tool
from test_index_hostile import of_kind, plant, planted_copy, recorded, response_of

import vetlayer.index as index_module
from vetlayer.index import ReindexError, reindex


def named(tmp_path, session_id, events):
    """Write `events` as the session `session_id` (every event's `session` rewritten)."""
    events = [dict(event, session=session_id) for event in events]
    plant(tmp_path, f"{session_id}.jsonl", events)
    return events


def rows(tmp_path, name):
    return table(tmp_path / "index.db", name)


def last_request(events):
    return of_kind(events, "request")[-1]


# --- pairing -----------------------------------------------------------------


def test_a_response_whose_method_differs_is_not_attached(tmp_path):
    def edit(events):
        response_of(events)["method"] = "tools/list"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert rows(tmp_path, "calls")[0]["ok"] is None


@pytest.mark.parametrize("flag", [None, "no", 0, [False]])
def test_a_paired_response_with_an_ok_that_is_not_a_boolean_is_not_an_error(tmp_path, flag):
    def edit(events):
        response_of(events)["ok"] = flag

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [call] = rows(tmp_path, "calls")
    assert call["ok"] is None
    by_name = {row["name"]: row for row in rows(tmp_path, "tools_seen")}
    assert by_name["search_tickets"]["errors"] == 0
    assert rows(tmp_path, "sessions")[0]["errors"] == 0


def test_the_id_the_recorder_gives_up_numbering_is_never_paired(tmp_path):
    def edit(events):
        last_request(events)["id"] = "#?"
        response_of(events)["id"] = "#?"

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert rows(tmp_path, "calls")[0]["ok"] is None


def test_a_refused_initialize_answer_gives_no_protocol(tmp_path):
    def edit(events):
        asked, answered = of_kind(events, "request")[0], of_kind(events, "response")[0]
        asked["protocol"] = "2024-11-05"
        answered.update(ok=False, protocol="2025-06-18")

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    assert rows(tmp_path, "sessions")[0]["protocol"] == "2024-11-05"


def test_a_second_initialize_does_not_override_the_first(tmp_path):
    session = Session(tmp_path)
    initialize(session, client={"name": "first-client", "version": "1"}, protocol="2025-06-18")
    initialize(session, client={"name": "second-client", "version": "2"}, protocol="2024-11-05")
    session.close()
    reindex(tmp_path)
    [row] = rows(tmp_path, "sessions")
    assert (row["client"], row["client_version"], row["protocol"]) == (
        "first-client",
        "1",
        "2025-06-18",
    )


# --- the end of a session ----------------------------------------------------


def test_a_second_session_end_is_a_skipped_line_and_changes_nothing(tmp_path):
    def edit(events):
        events.append(dict(events[-1], t="2031-01-01T00:00:00.000Z", reason="error", seq=99))

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    [row] = rows(tmp_path, "sessions")
    assert result.lines_skipped == 1
    assert row["end_reason"] == "close" and row["ended"] == row["last_event"]
    assert row["ended"] != "2031-01-01T00:00:00.000Z"


@pytest.mark.parametrize("kind", ["request", "tools", "notification", "other", "note", "response"])
def test_events_after_the_session_end_are_skipped_lines(tmp_path, kind):
    def edit(events):
        late = dict(last_request(events), seq=500, t="2031-01-01T00:00:00.000Z", kind=kind)
        if kind == "tools":
            late = {"t": late["t"], "session": late["session"], "kind": kind, "tools": []}
        if kind == "note":
            late["what"] = "upstream_stdin_closed"
        events.append(late)

    planted_copy(tmp_path, edit)
    result = reindex(tmp_path)
    [row] = rows(tmp_path, "sessions")
    assert (result.lines_skipped, result.calls, row["tool_calls"]) == (1, 1, 1)
    assert row["last_event"] == row["ended"] != "2031-01-01T00:00:00.000Z"


# --- timestamps ---------------------------------------------------------------


@pytest.mark.parametrize("stamp", ["2030-01-01T00:00:00.000Zjunk", "2030-01-01T00:00:00.000Z\n"])
def test_a_timestamp_with_trailing_text_is_not_used(tmp_path, stamp):
    def edit(events):
        late = {"t": stamp, "session": events[0]["session"], "kind": "other"}
        events.insert(-1, late)
        last_request(events)["t"] = stamp

    planted_copy(tmp_path, edit)
    reindex(tmp_path)
    [row] = rows(tmp_path, "sessions")
    assert row["last_event"] == row["ended"]
    assert rows(tmp_path, "calls")[0]["t"] is None


# --- caps ---------------------------------------------------------------------


def test_the_calls_of_a_session_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_CALLS_PER_SESSION", 2)
    session = Session(tmp_path)
    session.list_tools(FIRST_LIST)
    for _ in range(3):
        session.result(session.call("search_tickets", {}), OK)
    session.close()
    result = reindex(tmp_path)
    assert (result.calls, result.lines_skipped) == (2, 1)
    assert len(rows(tmp_path, "calls")) == 2


def test_the_distinct_names_of_a_session_are_capped_in_session_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_DISTINCT_TOOLS", 3)
    session = Session(tmp_path)
    session.list_tools([tool(f"t{n}") for n in range(5)])
    session.close()
    reindex(tmp_path)
    assert [row["name"] for row in rows(tmp_path, "session_tools")] == ["t0", "t1", "t2"]


def test_a_tools_event_is_read_only_as_far_as_the_recorders_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(index_module, "MAX_TOOLS", 2)
    session = Session(tmp_path)
    session.list_tools([tool(f"t{n}") for n in range(4)])
    session.close()
    reindex(tmp_path)
    assert [row["name"] for row in rows(tmp_path, "session_tools")] == ["t0", "t1"]


# --- the temporary file ---------------------------------------------------------


def test_a_file_at_the_temporary_name_is_never_overwritten_or_removed(tmp_path, monkeypatch):
    recorded(tmp_path)
    monkeypatch.setattr(secrets, "token_hex", lambda size: "fixed")
    clash = tmp_path / f".index-{os.getpid()}-fixed.tmp"
    clash.write_bytes(b"somebody else's file")
    with pytest.raises(ReindexError):
        reindex(tmp_path)
    assert clash.read_bytes() == b"somebody else's file"
    assert not (tmp_path / "index.db").exists()


# --- across sessions ------------------------------------------------------------


def listed_session(tmp_path, session_id, tools, start, annotations=None):
    session = Session(tmp_path / "scratch")
    session.clock.now = start
    session.list_tools(tools)
    session.close()
    return named(tmp_path, session_id, session.events())


def test_listed_is_merged_over_sessions_and_the_last_session_does_not_win(tmp_path):
    from recording import START

    listed_session(tmp_path, "s_a_first", [tool("get_bike")], START)
    called = recorded(tmp_path / "other")[1]
    called[0]["session"] = "x"
    only_called = [e for e in called if e["kind"] in ("session_start", "request")]
    for event in only_called:
        if event["kind"] == "request" and event.get("tool"):
            event["tool"] = "get_bike"
    named(tmp_path, "s_b_second", only_called)
    reindex(tmp_path)
    by_name = {row["name"]: row for row in rows(tmp_path, "tools_seen")}
    assert by_name["get_bike"]["listed"] == 1 and by_name["get_bike"]["calls"] == 1


@pytest.mark.parametrize("earlier_name_first", [True, False])
def test_the_most_recent_listing_over_sessions_gives_the_class(tmp_path, earlier_name_first):
    from datetime import timedelta

    from recording import START

    plain = [tool("get_bike")]
    flagged = [tool("get_bike", annotations={"destructiveHint": True})]
    old_name, new_name = ("s_a", "s_b") if earlier_name_first else ("s_b", "s_a")
    listed_session(tmp_path, old_name, plain, START)
    listed_session(tmp_path, new_name, flagged, START + timedelta(hours=1))
    reindex(tmp_path)
    [row] = rows(tmp_path, "tools_seen")
    assert row["is_write"] == 1
    assert row["last_seen"] > row["first_seen"]
