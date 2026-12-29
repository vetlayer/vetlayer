"""A lost message that the guard decided about is a row of `calls` with the tool `<lost>`, its
word and, for a refusal, its cause, and no response, class or hash. A session whose `session_end`
says that its counts are not complete says so in `sessions.guard_unwritten`."""

import pytest
from index_sessions import table
from recording import Session
from test_index_guard import rewritten

from vetlayer.index import LOST_CALL, SCHEMA_VERSION, reindex

GUARDED = ["delete_ticket"]


def guarded(directory) -> Session:
    return Session(directory, token_param="confirm_token", guarded_tools=GUARDED)


def rows(directory, name="calls"):
    reindex(directory)
    return table(directory / "index.db", name)


def test_the_version_is_six():
    assert SCHEMA_VERSION == 6
    assert LOST_CALL == "<lost>" and "<" in LOST_CALL  # no tool is written with that name


# Refusals first


def test_a_plain_lost_event_is_no_call(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client")
    session.recorder.lost("server")
    session.close()
    assert rows(tmp_path) == []


@pytest.mark.parametrize("word", ["Held", "forward", "", None, 7, ["held"]])
def test_a_word_that_is_none_of_the_three_is_no_call(tmp_path, word):
    session = guarded(tmp_path)
    session.recorder.lost("client")
    session.close()

    def edit(events):
        for event in events:
            if event.get("reason") == "lost":
                event["guard"] = word

    rewritten(tmp_path, edit)
    assert rows(tmp_path) == []


def test_a_lost_event_with_a_word_in_a_session_without_the_guard_is_no_call(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    session.close()

    def edit(events):
        for event in events:
            event.pop("guard", None) if event["kind"] == "session_start" else None

    rewritten(tmp_path, edit)
    assert rows(tmp_path) == []


def test_a_lost_event_of_the_server_with_a_word_is_no_call(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("server")
    session.close()

    def edit(events):
        for event in events:
            if event.get("reason") == "lost":
                event["guard"] = "confirmed"

    rewritten(tmp_path, edit)
    assert rows(tmp_path) == []


def test_the_lost_calls_are_no_tool(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    session.close()
    reindex(tmp_path)
    assert table(tmp_path / "index.db", "tools_seen") == []


# The rows


def test_each_word_is_a_row_with_its_cause_and_nothing_of_a_tool(tmp_path):
    session = guarded(tmp_path)
    session.call("delete_ticket", {"ticket_id": 1})
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client", guard="confirmed")
    session.recorder.lost("client", guard="refused", cause="used")
    session.close()
    found = rows(tmp_path)
    lost = [row for row in found if row["tool"] == LOST_CALL]
    assert [(r["guard"], r["guard_cause"], r["guarded"], r["confirmed"]) for r in lost] == [
        ("held", None, 1, 0),
        ("confirmed", None, 1, 1),
        ("refused", "used", 1, 0),
    ]
    for row in lost:
        assert row["ok"] is None and row["is_write"] is None and row["args_hash"] is None
        assert row["bytes"] is None and row["ms"] is None
    assert len(found) == 4


def test_a_cause_that_is_none_of_the_recorders_is_other(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="refused", cause="used")
    session.close()

    def edit(events):
        for event in events:
            if event.get("reason") == "lost":
                event["cause"] = "zq-new-cause"

    rewritten(tmp_path, edit)
    (row,) = rows(tmp_path)
    assert (row["guard"], row["guard_cause"]) == ("refused", "other")


def test_the_session_counts_them_among_its_calls(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    session.recorder.lost("client", guard="held")
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["tool_calls"] == 2 and row["errors"] == 0


def test_a_lost_word_is_no_row_of_guard_other(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="refused", cause="used")
    session.close()
    assert rows(tmp_path, "guard_other") == []


# The mark


def test_a_session_that_says_its_counts_are_not_complete_has_the_number(tmp_path):
    session = guarded(tmp_path)
    session.recorder.guard_incomplete(5)
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 5


@pytest.mark.parametrize("value", [-1, 0, True, 1.5, "3", None, [1]])
def test_a_number_that_is_not_a_count_is_none(tmp_path, value):
    session = guarded(tmp_path)
    session.close()

    def edit(events):
        events[-1]["guard_unwritten"] = value

    rewritten(tmp_path, edit)
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 0


def test_a_session_without_the_mark_has_none(tmp_path):
    session = Session(tmp_path)
    session.call("get_bike", {"bike_id": 1})
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 0


def test_a_session_without_the_guard_has_no_loss_without_a_word(tmp_path):
    session = Session(tmp_path)
    session.recorder.lost("client")
    session.recorder.lost("client")
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard"] == 0 and row["guard_unsaid"] == 0


def test_a_guarded_session_counts_its_losses_without_a_word(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client")
    session.recorder.lost("client", guard="held")
    session.recorder.lost("server")
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard"] == 1 and row["guard_unsaid"] == 1
