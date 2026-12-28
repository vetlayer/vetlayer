"""`followed` and `count_followed`: how many recorded sessions called the listed tools in order."""

import shutil
import sqlite3
from pathlib import Path

import pytest
from report_sessions import day, started

from vetlayer.index import CANNOT_READ
from vetlayer.playbook import count_followed, followed
from vetlayer.report import NO_SESSION, Call, ReportError

SESSIONS = Path(__file__).resolve().parent / "fixtures" / "sessions" / "bikeshop"
TRIAGE = ("get_tickets", "get_ticket_by_id", "get_customer_by_id")


@pytest.fixture
def shop(tmp_path):
    shutil.copytree(SESSIONS, tmp_path / "rec")
    return tmp_path / "rec"


def calls(**sessions):
    for name, tools in sessions.items():
        for seq, tool in enumerate(tools):
            yield Call(name, seq, tool, 1, None, None)


def test_the_tools_must_appear_in_order_and_other_calls_may_come_between():
    got = followed(("a", "b"), calls(s1=["a", "x", "b"], s2=["b", "a"], s3=["a", "b", "a"]))
    assert got == (2, 3)


def test_a_repeat_in_the_list_needs_as_many_calls():
    assert followed(("a", "a"), calls(s1=["a"], s2=["a", "x", "a"], s3=["a", "a", "a"])) == (2, 3)


def test_a_prefix_is_not_enough():
    assert followed(("a", "b", "c"), calls(s1=["a", "b"])) == (0, 1)


def decided(*steps):
    """The calls of one session, each `(tool, what the guard decided)`."""
    for seq, (tool, word) in enumerate(steps):
        yield Call("s1", seq, tool, 1, None, None, word, None, True)


def test_a_held_call_and_the_call_that_confirms_it_are_one_step():
    steps = [("a", "held"), ("a", "confirmed"), ("b", None)]
    assert followed(("a", "b"), decided(*steps)) == (1, 1)
    assert followed(("a", "a", "b"), decided(*steps)) == (0, 1)


def test_the_step_is_where_the_call_was_confirmed():
    steps = [("a", "held"), ("b", None), ("a", "confirmed")]
    assert followed(("a", "b"), decided(*steps)) == (0, 1)
    assert followed(("b", "a"), decided(*steps)) == (1, 1)


@pytest.mark.parametrize("word", ["held", "refused"])
def test_a_call_that_was_not_passed_on_is_no_step_and_its_session_counts(word):
    assert followed(("a", "b"), decided(("a", word), ("b", None))) == (0, 1)
    assert followed(("a",), decided(("a", word))) == (0, 1)


def test_the_guarded_sessions_of_the_shop_are_counted_by_the_calls_that_were_passed_on(tmp_path):
    shutil.copytree(SESSIONS.parent / "bikeshop_guard", tmp_path / "rec")

    def count(*tools):
        return count_followed(tmp_path / "rec", tools)[:2]

    assert count("get_ticket_by_id", "delete_ticket") == (1, 3)
    assert count("delete_ticket") == (2, 3)
    assert count("delete_ticket", "delete_ticket") == (0, 3)
    assert count("post_tickets") == (0, 3)
    assert count("delete_ticket", "post_ticket_comments") == (1, 3)


def test_no_calls_is_no_sessions():
    assert followed(("a",), iter(())) == (0, 0)


def test_the_calls_are_read_once_and_in_a_single_pass():
    seen = []

    def stream():
        for call in calls(s1=["a", "b"], s2=["a"]):
            seen.append(call.seq)
            yield call

    assert followed(("a", "b"), stream()) == (1, 2)
    assert seen == [0, 1, 0]


def test_the_fixture_sessions_are_counted(shop):
    assert count_followed(shop, TRIAGE)[:2] == (2, 4)
    assert count_followed(shop, ("get_ticket_by_id", "get_ticket_by_id"))[:2] == (1, 4)
    assert count_followed(shop, ("get_tickets", "put_ticket_by_id"))[:2] == (1, 4)
    assert count_followed(shop, ("put_ticket_by_id", "get_tickets"))[:2] == (0, 4)


def test_an_empty_directory_is_refused_and_nothing_is_written(tmp_path):
    with pytest.raises(ReportError) as caught:
        count_followed(tmp_path, TRIAGE)
    assert str(caught.value) == NO_SESSION
    assert list(tmp_path.iterdir()) == []


def test_an_index_with_no_sessions_is_refused(tmp_path):
    (tmp_path / "sessions").mkdir()
    with pytest.raises(ReportError) as caught:
        count_followed(tmp_path, TRIAGE)
    assert str(caught.value) == NO_SESSION


def test_a_missing_directory_is_refused_with_the_report_sentence(tmp_path):
    with pytest.raises(ReportError) as caught:
        count_followed(tmp_path / "gone", TRIAGE)
    assert str(caught.value) == CANNOT_READ


def test_a_stale_index_is_rebuilt_first(shop):
    assert count_followed(shop, TRIAGE)[:2] == (2, 4)
    extra = next((shop / "sessions").glob("*.jsonl"))
    (shop / "sessions" / "s_01MAN8VW4PQJVZKGGGKTP36QJC.jsonl").write_text(
        extra.read_text().replace(extra.stem, "s_01MAN8VW4PQJVZKGGGKTP36QJC")
    )
    assert count_followed(shop, TRIAGE).total == 5


def test_session_count_is_the_number_of_session_rows_in_scope(shop):
    from vetlayer.report import Source, open_recordings, session_count

    connection = open_recordings(shop)
    try:
        assert session_count(Source(connection)) == 4
        assert session_count(Source(connection, "9999-01-01T00:00:00.000Z")) == 0
    finally:
        connection.close()


def test_open_recordings_refuses_a_directory_with_no_recordings(tmp_path):
    from vetlayer.report import open_recordings

    with pytest.raises(ReportError) as caught:
        open_recordings(tmp_path)
    assert str(caught.value) == NO_SESSION
    assert list(tmp_path.iterdir()) == []


def test_open_recordings_refuses_a_missing_directory(tmp_path):
    from vetlayer.report import open_recordings

    with pytest.raises(ReportError) as caught:
        open_recordings(tmp_path / "gone")
    assert str(caught.value) == CANNOT_READ


def test_a_session_with_no_tool_call_is_in_the_total(shop):
    started(shop, day(5)).close("close")
    assert count_followed(shop, TRIAGE)[:2] == (2, 5)


@pytest.mark.parametrize(
    "entry", ["<unlisted>", "<redacted:9>", "x" * 201, "a\x1bb", "a<b", "caf\u00e9"]
)
def test_an_entry_the_recorder_cannot_have_listed_never_matches(entry):
    recorded = calls(s1=[entry, "a"], s2=["a", entry])
    assert followed((entry,), recorded) == (0, 2)
    assert followed(("a", entry), calls(s1=["a", entry])) == (0, 1)


def test_the_unlisted_marker_in_the_fixtures_matches_no_session(shop):
    assert count_followed(shop, ("<unlisted>",))[:2] == (0, 4)


def test_rows_with_a_value_that_cannot_be_used_are_counted(shop):
    assert count_followed(shop, TRIAGE).skipped == 0
    connection = sqlite3.connect(shop / "index.db")
    connection.execute(
        "UPDATE calls SET tool = X'0102' WHERE rowid = (SELECT MIN(rowid) FROM calls)"
    )
    connection.commit()
    connection.close()
    got = count_followed(shop, TRIAGE)
    assert got.skipped == 1 and got.total == 4
