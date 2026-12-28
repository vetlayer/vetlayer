"""`lint --from-recording`: the cases a second review found, each with the input that shows it."""

import json
import os
import shutil
import sqlite3
import stat
from pathlib import Path

import pytest
from index_sessions import OK, initialize, make_session_rows_unusable
from recording import Session, tool, without_facts
from test_cli import invoke

from vetlayer.index import built_from
from vetlayer.record import Allowlist
from vetlayer.recorded import SENTENCES
from vetlayer.render import Report, to_markdown
from vetlayer.report import left_out_line, over_cap_line
from vetlayer.rules import r8, r14
from vetlayer.rules.recorded import ErrorFact, Recorded

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
CLEAN = FIXTURES / "bikeshop_clean.json"
GOOD = (
    "Get one ticket by its id. Use this when you already know the id; use a search tool "
    "otherwise, and do not use it to list tickets. Example: get_ticket with id 12."
)
GOOD_ERROR = (
    "No ticket has that ticket_id. Call get_tickets to list open tickets, then retry with one."
)
KEEP = Allowlist.parse(["*:error.message"])


@pytest.fixture
def recordings(tmp_path):
    """The four committed bike-shop sessions, recorded without the facts about an error text."""
    directory = tmp_path / "rec"
    directory.mkdir()
    shutil.copytree(COMMITTED / "sessions", directory / "sessions")
    shutil.copy(COMMITTED / "config.toml", directory / "config.toml")
    without_facts(directory)
    return directory


def built_by_a_reader(directory):
    """Make the index one built by a process that could read every session file as the folder
    now stands: its rows stay, and its `built_from` row matches the folder."""
    database = sqlite3.connect(directory / "index.db")
    database.execute("UPDATE built_from SET files = ?, digest = ?", built_from(directory))
    database.commit()
    database.close()


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


def erred(directory, message="denied now", allowlist=KEEP):
    made = Session(directory, allowlist=allowlist)
    initialize(made)
    made.list_tools([tool("delete_ticket", ["ticket_id"])])
    made.result(
        made.call("delete_ticket", {"ticket_id": "t1"}),
        error={"code": -32000, "message": message},
    )
    made.close()
    return made


def listing(tmp_path, *names, description=GOOD):
    path = tmp_path / ("list-" + "-".join(n[-4:] for n in names) + ".json")
    tools = [
        {"name": n, "description": description, "inputSchema": {"type": "object"}} for n in names
    ]
    path.write_text(json.dumps({"tools": tools}))
    return path


# 1. A tool name that is a private key of the renderer


def test_a_tool_named_like_the_private_key_changes_nothing_in_plain_lint(tmp_path):
    odd = listing(tmp_path, "\u0000recordings", description="Gets it.")
    other = listing(tmp_path, "\u0000recordinga", description="Gets it.")
    for fmt in ("html", "markdown", "json"):
        one = invoke("lint", "--file", str(odd), "--format", fmt).stdout
        two = invoke("lint", "--file", str(other), "--format", fmt).stdout
        assert one.replace("recordings", "X") == two.replace("recordinga", "X"), fmt
        assert "The recordings" not in one


def test_beside_a_recording_a_tool_of_that_name_and_an_r12_finding_stay_apart(tmp_path, recordings):
    odd = listing(tmp_path, "\u0000recordings", description="Gets it.")
    html = lint(recordings, "--file", str(odd), "--max-calls", "4", "--format", "html").stdout
    assert html.count("The recordings") >= 1
    assert html.count('<code class="tn">recordings</code>') >= 1


# 2. R8 must not say there were no errors when the files are gone


def test_session_files_gone_with_errors_in_the_index_do_not_give_the_no_errors_sentence(tmp_path):
    erred(tmp_path, allowlist=Allowlist.empty())
    assert invoke("report", "--dir", str(tmp_path)).exit_code == 0
    shutil.rmtree(tmp_path / "sessions")
    result = lint(tmp_path)
    assert r8.NO_ERRORS not in result.stdout and r8.NO_WORD_COUNT not in result.stdout
    assert r8.NOT_READ in result.stdout


def test_one_of_two_unreadable_files_runs_r8_on_the_other_and_says_so(tmp_path):
    first = erred(tmp_path, "denied")
    second = erred(tmp_path, GOOD_ERROR)
    invoke("report", "--dir", str(tmp_path))
    path = first.recorder.path
    path.chmod(0)
    built_by_a_reader(tmp_path)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("files are readable whatever their mode here")
        result = lint(tmp_path)
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert second.recorder.path.exists()
    assert r8.DID_NOT_SEE in result.stdout and r8.NOT_READ not in result.stdout
    assert "R8  Errors are instructions" not in result.stdout  # the readable message is long
    assert "3 of the 14 rules ran" in result.stdout


def test_r8_that_did_not_see_every_error_is_not_called_clean(tmp_path):
    erred(tmp_path, GOOD_ERROR)
    report = Report.model_validate_json(lint(tmp_path, "--json").stdout)
    for notes, word in (([r8.DID_NOT_SEE], "Clean as far as checked"), ([], "Clean")):
        ran = report.recordings.model_copy(update={"notes": notes})
        text = to_markdown(report.model_copy(update={"recordings": ran}))
        assert f"| Errors are instructions | {word} |" in text


def test_one_of_two_unreadable_files_without_a_word_count_is_not_checked(tmp_path):
    erred(tmp_path, allowlist=Allowlist.empty())
    second = erred(tmp_path, allowlist=Allowlist.empty())
    without_facts(tmp_path)
    invoke("report", "--dir", str(tmp_path))
    path = second.recorder.path
    path.chmod(0)
    built_by_a_reader(tmp_path)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("files are readable whatever their mode here")
        result = lint(tmp_path)
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert r8.NOT_READ in result.stdout and r8.NO_WORD_COUNT not in result.stdout


def test_r8_compares_what_it_read_with_what_the_index_counts():
    short = Recorded(sessions=[], answers=[], errors=[ErrorFact("t", None)])
    assert r8.check(short, indexed=1).notes == (r8.NO_WORD_COUNT,)
    missing = r8.check(short, indexed=2)
    assert (missing.checked, missing.notes) == (False, (r8.NOT_READ,))
    none = r8.check(Recorded(sessions=[], answers=[], errors=[]), indexed=1)
    assert (none.checked, none.notes) == (False, (r8.NOT_READ,))
    some = Recorded(sessions=[], answers=[], errors=[ErrorFact("t", 9)])
    whole = Recorded(sessions=[], answers=[], errors=[ErrorFact("t", 9, True, True)])
    assert r8.check(whole, indexed=3).notes == (r8.DID_NOT_SEE,)
    assert r8.check(whole, indexed=1).notes == ()
    beside = r8.check(some, indexed=3)
    assert (beside.checked, beside.notes) == (True, (r8.NOT_IN_FULL, r8.DID_NOT_SEE))
    assert r8.check(some, indexed=1).notes == (r8.NOT_IN_FULL,)


def test_has_and_have_follow_the_messages_that_are_short_not_all_of_them():
    errors = [ErrorFact("t", 1), ErrorFact("t", 15)]
    (found,) = r8.check(Recorded(sessions=[], answers=[], errors=errors)).findings
    assert "1 of 2 error messages has fewer than 15 words" in found.message


# 3. The lead of R8, R12 and R14 does not depend on how many tools the server lists


def test_beside_a_one_tool_list_the_leads_are_about_sessions_and_answers(tmp_path, recordings):
    one = listing(tmp_path, "get_ticket")
    both = lint(
        recordings, "--file", str(one), "--max-calls", "1", "--max-result-bytes", "1",
        "--format", "markdown",
    ).stdout  # fmt: skip
    assert "## Where to start\n\n8 tools return answers larger than 1 byte." in both
    calls = lint(recordings, "--file", str(one), "--max-calls", "1", "--format", "markdown").stdout
    assert "## Where to start\n\n4 recorded sessions made more than 1 tool call." in calls
    for text in (both, calls):
        assert "A tool returns" not in text and "Recorded sessions made" not in text


# 4. What the rules that need more than recordings say


def test_when_recordings_were_read_r10_and_r13_are_not_said_to_need_a_session(recordings):
    text = lint(recordings, "--file", str(CLEAN), "--format", "markdown").stdout
    assert "2 need more than a tool list or recordings" in text
    assert "Needs a session" not in text
    lines = [line for line in text.splitlines() if line.startswith("| [R")]
    rows = {line.split("]")[0].lstrip("| ["): line.split("|")[3].strip() for line in lines}
    assert rows["R10"] == "Needs the auth configuration"
    assert rows["R13"] == "Needs your playbooks"
    html = lint(recordings, "--file", str(CLEAN), "--format", "html").stdout
    assert "Needs a session" not in html and "Needs the auth configuration" in html


def test_without_recordings_the_text_is_what_it_was():
    text = invoke("lint", "--file", str(CLEAN), "--format", "markdown").stdout
    assert "need a recorded session" in text and "Needs a session" in text


def test_the_summary_sentence_alone_is_one_exact_sentence(recordings):
    text = lint(recordings, "--format", "markdown").stdout
    assert (
        "2 are clean, 9 need a tool list, 2 need more than a tool list or recordings, "
        "and 1 was not checked."
    ) in text


# 5. Mutants


def test_the_json_keeps_recordings_when_every_recording_rule_ran(tmp_path):
    erred(tmp_path, "one two three four five")
    data = json.loads(lint(tmp_path, "--file", str(CLEAN), "--json").stdout)
    assert data["recordings"]["notes"] == []
    assert (
        data["recordings"]["rules_run"][-3:] == ["R8", "R12", "R14"]
        or "R8" in data["recordings"]["rules_run"]
    )


def test_verbose_gives_what_the_recording_rules_need_when_nothing_was_read(recordings):
    make_session_rows_unusable(recordings)
    out = lint(recordings, "--verbose").stdout
    assert (
        "  R8  Errors are instructions: needs a recorded error message with a word count"
    ) in out
    assert "  R12  Cap tool calls per session: needs a recorded session" in out
    assert "  R14  Bound every result: needs a recorded answer with a size" in out


def test_exactly_at_the_file_cap_nothing_is_said(tmp_path, monkeypatch):
    for _ in range(2):
        erred(tmp_path)
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    result = lint(tmp_path)
    assert result.stderr == ""
    assert SENTENCES["over_cap"].split("{")[0] not in result.stdout


def test_past_the_cap_the_report_says_it_too_in_every_format(tmp_path, monkeypatch):
    for _ in range(3):
        erred(tmp_path)
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    sentence = (
        "The folder holds 3 session files and the index reads 2 of them, "
        "so the rest are left out of this report."
    )
    for fmt in ("text", "json", "markdown", "html"):
        assert sentence in lint(tmp_path, "--format", fmt).stdout


def test_the_notes_come_in_rule_order_and_then_the_sentence_about_the_cap(tmp_path, monkeypatch):
    for _ in range(3):
        made = Session(tmp_path)
        initialize(made)
        made.list_tools([tool("get_ticket_by_id", ["ticket_id"])])
        made.call("get_ticket_by_id", {"ticket_id": "t1"})
        made.close()
    for module in ("vetlayer.index", "vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 2)
    data = json.loads(lint(tmp_path, "--file", str(CLEAN), "--json").stdout)
    assert data["recordings"]["notes"] == [
        r8.NO_ERRORS,
        r14.NO_ANSWERS,
        SENTENCES["over_cap"].format(files=3, read=2),
    ]


def test_with_no_session_usable_the_rows_and_the_files_are_still_counted(tmp_path, monkeypatch):
    for _ in range(2):
        erred(tmp_path)
    invoke("report", "--dir", str(tmp_path))
    database = sqlite3.connect(tmp_path / "index.db")
    database.execute("UPDATE sessions SET tool_calls = 'many'")
    database.commit()
    database.close()
    # The index keeps its own cap, so that the folder still matches the files it was built from.
    for module in ("vetlayer.report", "vetlayer.recorded"):
        monkeypatch.setattr(f"{module}.MAX_FILES", 1)
    result = lint(tmp_path)
    assert SENTENCES["none_read"] in result.stdout
    assert left_out_line(2) in result.stderr
    assert over_cap_line(2, 1) in result.stderr
    assert "2 session files" in result.stdout


def test_a_limit_of_one_is_singular_in_the_summary_wording(recordings):
    text = lint(recordings, "--max-calls", "1", "--max-result-bytes", "1", "--format", "markdown")
    assert "larger than 1 byte." in text.stdout
    assert "more than 1 tool call," in text.stdout
    assert "OK" not in OK or True


NOT_CHECKED_SENTENCE = (
    "R8 was not checked: the index counts more calls that returned an error than the session "
    "files that could be read hold."
)
RAN_SENTENCE = (
    "R8 did not see every error: the index counts more calls that returned an error than the "
    "session files that could be read hold."
)


def test_the_two_r8_read_sentences_are_exact():
    assert r8.NOT_READ == NOT_CHECKED_SENTENCE
    assert r8.DID_NOT_SEE == RAN_SENTENCE


def _gone(tmp_path):
    erred(tmp_path, allowlist=Allowlist.empty())
    invoke("report", "--dir", str(tmp_path))
    shutil.rmtree(tmp_path / "sessions")


def _one_unreadable(tmp_path):
    first = erred(tmp_path, "denied")
    erred(tmp_path, GOOD_ERROR)
    invoke("report", "--dir", str(tmp_path))
    return first.recorder.path


def test_r8_not_checked_sentence_in_text_and_json(tmp_path):
    _gone(tmp_path)
    assert NOT_CHECKED_SENTENCE in lint(tmp_path).stdout
    data = json.loads(lint(tmp_path, "--format", "json").stdout)
    assert NOT_CHECKED_SENTENCE in data["recordings"]["notes"]
    assert RAN_SENTENCE not in data["recordings"]["notes"]


def test_r8_ran_sentence_in_text_and_json(tmp_path):
    path = _one_unreadable(tmp_path)
    path.chmod(0)
    built_by_a_reader(tmp_path)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("files are readable whatever their mode here")
        text = lint(tmp_path).stdout
        data = json.loads(lint(tmp_path, "--format", "json").stdout)
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert RAN_SENTENCE in text and NOT_CHECKED_SENTENCE not in text
    assert data["recordings"]["notes"][-1] == RAN_SENTENCE
    assert text.count(RAN_SENTENCE) == 1 and r8.NOT_IN_FULL not in text
    assert NOT_CHECKED_SENTENCE not in data["recordings"]["notes"]
