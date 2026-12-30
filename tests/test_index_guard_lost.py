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


def test_the_version_is_seven():
    assert SCHEMA_VERSION == 7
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


@pytest.mark.parametrize("value", [-1, True, 1.5, "3", None, [1], 10**30])
def test_a_number_that_cannot_be_read_counts_as_one_mark(tmp_path, value):
    session = guarded(tmp_path)
    session.close()

    def edit(events):
        events[-1]["guard_unwritten"] = value

    rewritten(tmp_path, edit)
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 1


def test_a_zero_is_no_mark(tmp_path):
    session = guarded(tmp_path)
    session.close()
    rewritten(tmp_path, lambda events: events[-1].update(guard_unwritten=0))
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 0


def test_a_session_without_the_mark_has_none(tmp_path):
    session = Session(tmp_path)
    session.call("get_bike", {"bike_id": 1})
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard_unwritten"] == 0


# `guard_unsaid` is what the recorder says, plus the reasons that no number tells


def column(directory) -> int:
    (row,) = rows(directory, "sessions")
    return row["guard_unsaid"]


def edited(directory, change) -> None:
    from test_index_guard import rewritten

    rewritten(directory, change)


def end_event(events) -> dict:
    return [e for e in events if e["kind"] == "session_end"][0]


def test_the_index_takes_the_number_of_the_recorder(tmp_path):
    session = guarded(tmp_path)
    for _ in range(3):
        session.recorder.lost("client")
    session.recorder.lost("client", guard="held")
    session.close()
    assert column(tmp_path) == 3


@pytest.mark.parametrize("value", ["2", -1, True, None, 1.5, 10**30, [1]])
def test_a_number_that_cannot_be_read_counts_as_one(tmp_path, value):
    session = guarded(tmp_path)
    session.close()
    edited(tmp_path, lambda events: end_event(events).update(guard_unsaid=value))
    assert column(tmp_path) == 1


def test_a_stopped_recording_is_a_reason(tmp_path):
    session = guarded(tmp_path)
    session.recorder.note("recording_stopped")
    session.close()
    assert column(tmp_path) == 1


def test_a_lost_event_of_the_server_with_the_number_present_is_no_reason(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("server")
    session.close()
    assert column(tmp_path) == 0


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda end: end.update(lost={"client": 2, "server": 0}), 1),
        (lambda end: end.update(lost={"client": 0, "server": 5}), 0),
        (lambda end: end.update(lost=[1]), 1),
        (lambda end: end.update(dropped=3), 1),
        (lambda end: end.update(dropped="3"), 1),
        (lambda end: end.update(dropped=0), 0),
    ],
)
def test_a_recording_of_before_has_a_reason_in_what_it_counts(tmp_path, change, expected):
    session = guarded(tmp_path)
    session.close()

    def old(events):
        end = end_event(events)
        end.pop("guard_unsaid")
        change(end)

    edited(tmp_path, old)
    assert column(tmp_path) == expected


def test_a_recording_of_before_that_was_cut_has_a_reason(tmp_path):
    session = guarded(tmp_path)
    session.close()

    def old(events):
        end_event(events).pop("guard_unsaid")
        events.insert(-1, {**events[-1], "kind": "truncated", "seq": 50})

    edited(tmp_path, old)
    assert column(tmp_path) == 1


def test_a_recording_that_was_cut_and_has_the_number_has_no_reason_in_the_cut(tmp_path):
    session = guarded(tmp_path)
    session.close()
    edited(tmp_path, lambda events: events.insert(-1, {**events[-1], "kind": "truncated"}))
    assert column(tmp_path) == 0


def test_a_call_or_a_listed_tool_named_like_the_lost_calls_is_not_mixed_with_them(tmp_path):
    session = guarded(tmp_path)
    session.list_tools()
    session.call("get_bike", {"bike_id": 1})
    session.recorder.lost("client", guard="held")
    session.close()

    def edit(events):
        base = [e for e in events if e["kind"] == "request" and e.get("tool") == "get_bike"][0]
        events.insert(-1, {**base, "seq": 80, "id": 80, "tool": LOST_CALL, "guard": "confirmed"})
        for event in events:
            if event["kind"] == "tools":
                event["tools"].append({"name": LOST_CALL, "class": "write"})

    rewritten(tmp_path, edit)
    reindex(tmp_path)
    found = [(row["tool"], row["guard"]) for row in table(tmp_path / "index.db", "calls")]
    assert found == [("get_bike", None), (LOST_CALL, "held")]
    assert LOST_CALL not in [row["name"] for row in table(tmp_path / "index.db", "tools_seen")]


def test_a_session_without_the_guard_has_no_reason(tmp_path):
    session = Session(tmp_path)
    session.recorder.lost("client")
    session.recorder.note("recording_stopped")
    session.close()
    (row,) = rows(tmp_path, "sessions")
    assert row["guard"] == 0 and row["guard_unsaid"] == 0


def test_the_lost_rows_of_a_session_are_bounded_as_its_calls_are(tmp_path, monkeypatch):
    from vetlayer import index

    monkeypatch.setattr(index, "MAX_CALLS_PER_SESSION", 3)
    session = guarded(tmp_path)
    for _ in range(6):
        session.recorder.lost("client", guard="held")
    session.close()
    assert len(rows(tmp_path)) == 3


def test_a_lost_event_repeated_in_a_file_is_one_row(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="held")
    session.close()

    def twice(events):
        word = [e for e in events if e.get("reason") == "lost"][0]
        events.insert(-1, dict(word))

    edited(tmp_path, twice)
    assert len(rows(tmp_path)) == 1


def test_a_tool_listed_under_the_name_of_the_lost_calls_is_no_tool_either(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([{"name": LOST_CALL, "inputSchema": {"type": "object"}}])
    session.close()
    reindex(tmp_path)
    assert LOST_CALL not in [row["tool"] for row in table(tmp_path / "index.db", "tools_seen")]


def test_a_cause_beside_a_word_that_is_not_refused_is_no_cause(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="held")
    session.close()

    def edit(events):
        for event in events:
            if event.get("reason") == "lost":
                event["cause"] = "used"

    rewritten(tmp_path, edit)
    (row,) = rows(tmp_path)
    assert (row["guard"], row["guard_cause"]) == ("held", None)
