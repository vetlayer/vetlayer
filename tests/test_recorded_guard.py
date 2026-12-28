"""`lint --from-recording` over sessions recorded with the guard on: R8, R12 and R14 are about
the calls that were passed on to the server. A call the guard held or refused is not one of
them, and the answer to it is the proxy's own; a confirmed call is one, by the server's answer."""

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from recording import Session
from report_sessions import SHOP_TOOLS, shop_sessions
from test_cli import invoke
from test_report_guard import ask, guard_sessions

from vetlayer.index import NOT_PASSED_ON, passed_on
from vetlayer.record import GUARD_WORDS, Allowlist
from vetlayer.recorded import read_recordings
from vetlayer.report import make_report
from vetlayer.rules import r8, r14
from vetlayer.rules.recorded import Answer, ErrorFact

COMMITTED = Path(__file__).resolve().parent / "fixtures" / "sessions" / "bikeshop_guard"
SHORT = "no such ticket"


@pytest.fixture
def shop(tmp_path):
    """The three committed bike-shop sessions with the guard on, in a copy."""
    shutil.copytree(COMMITTED, tmp_path / "rec")
    return tmp_path / "rec"


def read(directory):
    with read_recordings(directory) as loaded:
        recorded = loaded.recorded
        streams = list(recorded.sessions), list(recorded.answers), list(recorded.errors)
        return *streams, loaded.indexed_errors(), loaded.skipped()


def flat(text):
    return " ".join(text.split())


def lint(directory, *args):
    result = invoke("lint", "--from-recording", str(directory), *args)
    return result.exit_code, result.stdout


def test_a_call_is_passed_on_unless_the_guard_held_or_refused_it():
    assert set(NOT_PASSED_ON) < set(GUARD_WORDS)
    assert [word for word in (None, *GUARD_WORDS) if passed_on(word)] == [None, "confirmed"]


def test_the_calls_of_a_session_are_those_that_were_passed_on(shop):
    sessions, _, _, _, skipped = read(shop)
    assert sessions == [2, 1, 2] and skipped == 0
    assert sum(sessions) == make_report(shop).data["totals"]["tool_calls"]


def test_the_answers_are_those_of_the_server(shop):
    _, answers, _, _, _ = read(shop)
    assert answers == [
        Answer("get_ticket_by_id", 627),
        Answer("delete_ticket", 121),
        Answer("get_tickets", 1171),
        Answer("delete_ticket", 121),
        Answer("post_ticket_comments", 709),
    ]


def test_an_answer_of_the_proxy_is_no_error_of_the_server(shop):
    _, _, errors, indexed, _ = read(shop)
    assert errors == [] and indexed == 0


def test_the_numbers_are_those_of_the_report(tmp_path):
    guard_sessions(tmp_path)
    sessions, answers, errors, indexed, _ = read(tmp_path)
    head = make_report(tmp_path).data["totals"]
    assert sum(sessions) == len(answers) == head["tool_calls"] == 7
    assert len(errors) == indexed == head["errors"] == 0


def test_a_long_proposal_is_no_large_answer_and_a_held_call_no_call_of_the_session(shop):
    code, text = lint(shop, "--max-calls", "1", "--max-result-bytes", "200")
    assert code == 0
    assert (
        "2 of 3 recorded sessions had more than 1 tool call passed on to the server "
        "(the most in one session: 2)"
    ) in flat(text)
    data = json.loads(lint(shop, "--max-result-bytes", "200", "--format", "json")[1])
    found = {row["tool"]: row["message"] for row in data["findings"] if row["rule"] == "R14"}
    assert sorted(found) == ["get_ticket_by_id", "get_tickets", "post_ticket_comments"]
    assert r8.NO_ERRORS_PASSED_ON in text and r8.NO_ERRORS not in text
    assert r8.NO_WORD_COUNT not in text and r8.NOT_READ not in text


def errors_of(directory, *words):
    """A session whose errors would all be read: one call for each of `words`, answered
    by the proxy when the guard answered it, else by the server with a short error."""
    session = Session(
        directory, allowlist=Allowlist.parse(["*:error.message"]), token_param="confirm_token"
    )
    session.list_tools(SHOP_TOOLS)
    for number, word in enumerate(words):
        request_id = next(session.ids)
        params = {"name": "delete_ticket", "arguments": {"ticket_id": number}}
        message = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}
        cause = "used" if word == "refused" else None
        decided = {} if word is None else {"guard": word, "cause": cause}
        session.recorder.message("client", message, **decided)
        sender = "proxy" if word in ("held", "refused") else "server"
        error = {"code": -32000, "message": SHORT}
        session.recorder.message(sender, {"jsonrpc": "2.0", "id": request_id, "error": error})
    session.close()


def test_the_error_of_a_confirmed_call_counts_once_and_every_error_of_the_index_is_read(tmp_path):
    errors_of(tmp_path, None, "held", "confirmed", "refused")
    sessions, _, errors, indexed, _ = read(tmp_path)
    assert sessions == [2] and indexed == 2
    assert errors == [ErrorFact("delete_ticket", 3, False, False)] * 2
    _, text = lint(tmp_path)
    assert "2 of 2 error messages have fewer than 15 words" in " ".join(text.split())
    assert r8.DID_NOT_SEE not in text


def test_a_recording_of_nothing_but_held_and_refused_calls_has_no_answer_to_measure(tmp_path):
    errors_of(tmp_path, "held", "refused")
    assert read(tmp_path) == ([0], [], [], 0, 0)
    for fmt in ("text", "json", "markdown", "html"):
        text = lint(tmp_path, "--format", fmt)[1]
        assert r14.NO_ANSWERS_PASSED_ON in text and r14.NO_ANSWERS not in text
        assert r8.NO_ERRORS_PASSED_ON in text and r8.NO_ERRORS not in text


def test_verbose_says_what_r14_needs_when_only_the_proxy_answered(tmp_path):
    errors_of(tmp_path, "held", "refused")
    needs = "  R14  Bound every result: needs "
    lines = lint(tmp_path, "--verbose")[1].splitlines()
    assert [line for line in lines if line.startswith(needs)] == [
        needs + "an answer with a size to a tool call that was passed on to the server"
    ]


@pytest.mark.parametrize("words", [(), (None,)])
def test_verbose_says_the_usual_of_r14_when_the_guard_held_and_refused_nothing(tmp_path, words):
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(SHOP_TOOLS)
    for _ in words:
        session.call("delete_ticket", {"ticket_id": 1})  # a call with no answer
    session.close()
    out = lint(tmp_path, "--verbose")[1]
    assert "  R14  Bound every result: needs a recorded answer with a size\n" in out


def test_the_sentences_about_the_calls_that_were_passed_on_are_pinned():
    assert r14.NO_ANSWERS_PASSED_ON == (
        "R14 was not checked: no tool call that was passed on to the server has an answer with a "
        "size."
    )
    assert r8.NO_ERRORS_PASSED_ON == (
        "R8 was not checked: no tool call that was passed on to the server returned an error."
    )


@pytest.mark.parametrize("words", [(None, None), (None, "confirmed")])
def test_with_the_guard_on_and_no_call_held_or_refused_the_sentences_are_the_usual_ones(
    tmp_path, words
):
    """Nothing is left out, so nothing is said about it."""
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(SHOP_TOOLS)
    for number, word in enumerate(words):
        ask(session, "delete_ticket", {"ticket_id": number}, word)
    session.close()
    text = lint(tmp_path, "--max-calls", "1")[1]
    assert "1 of 1 recorded session made more than 1 tool call (the most in one session: 2)" in (
        flat(text)
    )
    assert r8.NO_ERRORS in text and "passed on" not in text


@pytest.mark.parametrize("word", ["held", "refused"])
def test_one_call_the_guard_answered_changes_the_sentences_and_one_out_of_scope_does_not(
    tmp_path, word
):
    errors_of(tmp_path, None, None, word)
    assert "had more than 1 tool call passed on to the server" in flat(
        lint(tmp_path, "--max-calls", "1")[1]
    )
    changed(tmp_path, f"UPDATE calls SET session = 'gone' WHERE guard = '{word}'")
    assert "made more than 1 tool call (" in flat(lint(tmp_path, "--max-calls", "1")[1])


def test_the_reports_in_markdown_and_html_say_the_same_of_the_calls_of_a_session(shop):
    for fmt in ("markdown", "html"):
        text = flat(lint(shop, "--max-calls", "1", "--format", fmt)[1])
        assert "made more than" not in text
        assert (
            "2 recorded sessions had more than 1 tool call passed on to the server, of the 3 "
            "read. The most in one session is 2."
        ) in text
    lead = (
        "## Where to start 2 recorded sessions had more than 1 tool call passed on to the server."
    )
    assert lead in flat(lint(shop, "--max-calls", "1", "--format", "markdown")[1])
    shutil.rmtree(shop)
    errors_of(shop, None, None, "held")
    text = flat(lint(shop, "--max-calls", "1", "--format", "markdown")[1])
    assert (
        "1 recorded session had more than 1 tool call passed on to the server, of the 1 read. "
        "The most in one session is 2."
    ) in text


@pytest.mark.parametrize("word", ["'Held'", "''", "7", "X'68656C64'"])
def test_a_guard_value_that_is_not_one_of_the_words_is_a_left_out_row(tmp_path, word):
    """As in the report: what became of the call is not known."""
    guard_sessions(tmp_path)
    before = read(tmp_path)
    database = sqlite3.connect(tmp_path / "index.db")
    database.execute(
        f"UPDATE calls SET guard = {word} WHERE rowid = (SELECT MIN(rowid) FROM calls)"
    )
    database.commit()
    database.close()
    after = read(tmp_path)
    assert len(after[1]) == len(before[1]) - 1
    assert after[0] == [before[0][0] - 1, *before[0][1:]]
    assert after[4] == 1  # one row, however many of the streams leave it out
    assert (
        "left out because a value cannot be used: 1."
        in invoke("lint", "--from-recording", str(tmp_path)).stderr
    )


def changed(directory, *statements):
    """The index of `directory` after `statements`; it stays newer than the sessions, so it is
    read and not rebuilt."""
    database = sqlite3.connect(directory / "index.db")
    database.execute("PRAGMA foreign_keys = OFF")
    for statement in statements:
        database.execute(statement)
    database.commit()
    database.close()


def test_the_errors_of_the_index_leave_out_a_row_with_an_unknown_guard_value(tmp_path):
    """Nothing is known of such a call, so it is no error the session files fail to hold."""
    errors_of(tmp_path, None, "held")
    assert read(tmp_path)[3] == 1
    changed(tmp_path, "UPDATE calls SET guard = 'Held' WHERE guard = 'held'")
    assert read(tmp_path)[3] == 1
    assert r8.DID_NOT_SEE not in lint(tmp_path)[1]


@pytest.mark.parametrize("collation", ["NOCASE", "RTRIM"])
@pytest.mark.parametrize(
    ("word", "damaged"),
    [("held", "Held"), ("refused", "refused "), ("confirmed", "CONFIRMED"), ("held", "held  ")],
)
def test_the_declaration_of_the_guard_column_does_not_change_which_calls_were_passed_on(
    tmp_path, collation, word, damaged
):
    """A word is one of the recorder's or it is not, whatever collation a damaged index gives
    the column: the answer is that of the same rows under the recorder's own declaration."""
    guard_sessions(tmp_path)
    first = f"SELECT MIN(rowid) FROM calls WHERE guard = '{word}'"
    read(tmp_path)
    changed(tmp_path, f"UPDATE calls SET guard = '{damaged}' WHERE rowid = ({first})")
    expected = read(tmp_path), make_report(tmp_path).data
    assert expected[0][4] == 1
    database = sqlite3.connect(tmp_path / "index.db")
    ((sql,),) = database.execute("SELECT sql FROM sqlite_master WHERE name = 'calls'")
    database.close()
    declared = sql.replace(" guard TEXT", f" guard TEXT COLLATE {collation}", 1)
    assert declared != sql
    changed(
        tmp_path,
        "ALTER TABLE calls RENAME TO old_calls",
        declared,
        "INSERT INTO calls SELECT * FROM old_calls",
        "DROP TABLE old_calls",
    )
    assert (read(tmp_path), make_report(tmp_path).data) == expected


def test_a_session_with_fewer_calls_than_were_held_is_a_left_out_row(tmp_path):
    errors_of(tmp_path, "held", "refused", None)
    assert read(tmp_path)[0] == [1]
    changed(tmp_path, "UPDATE sessions SET tool_calls = 1")
    sessions, _, _, _, skipped = read(tmp_path)
    assert sessions == [] and skipped == 1


def test_the_answers_of_a_recording_without_a_guard_are_all_there(tmp_path):
    shop_sessions(tmp_path)
    session = Session(tmp_path)
    session.list_tools(SHOP_TOOLS)
    ask(session, "delete_ticket", {"ticket_id": 1})
    session.close()
    sessions, answers, _, _, skipped = read(tmp_path)
    database = sqlite3.connect(tmp_path / "index.db")
    rows = database.execute("SELECT tool, bytes FROM calls ORDER BY session, seq").fetchall()
    assert answers == rows and skipped == 0
    assert sessions == [
        n for (n,) in database.execute("SELECT tool_calls FROM sessions ORDER BY id")
    ]
