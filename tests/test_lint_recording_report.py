"""The report of `lint --from-recording` in every format: JSON, Markdown and HTML say what the
run read, what it ran and what it could not check."""

import json
import shutil
from pathlib import Path

import pytest
from index_sessions import OK, initialize, make_session_rows_unusable
from recording import Session, tool, without_facts
from test_cli import invoke

from vetlayer.record import Allowlist
from vetlayer.recorded import SENTENCES
from vetlayer.render import Report, to_html, to_markdown
from vetlayer.report_json import report_json
from vetlayer.rules import r8, r14

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
CLEAN = FIXTURES / "bikeshop_clean.json"
BIKESHOP = FIXTURES / "bikeshop.json"
RAN_BESIDE = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11", "R12", "R14"]


@pytest.fixture
def recordings(tmp_path):
    """The four committed bike-shop sessions, recorded without the facts about an error text."""
    directory = tmp_path / "rec"
    directory.mkdir()
    shutil.copytree(COMMITTED / "sessions", directory / "sessions")
    shutil.copy(COMMITTED / "config.toml", directory / "config.toml")
    without_facts(directory)
    return directory


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


def tiles(markdown):
    """The result column of the fourteen rules, by rule id."""
    rows = [line for line in markdown.splitlines() if line.startswith("| [R")]
    return {row.split("]")[0].lstrip("| ["): row.split("|")[3].strip() for row in rows}


def kept(directory, message="denied", name="delete_ticket"):
    made = Session(directory, allowlist=Allowlist.parse(["*:error.message"]))
    initialize(made)
    made.list_tools([tool(name, ["ticket_id"])])
    request = made.call(name, {"ticket_id": "t1"})
    made.result(request, error={"code": -32000, "message": message})
    made.close()


# JSON


def test_the_recordings_object_is_the_last_field_and_holds_what_the_run_did(recordings):
    data = json.loads(lint(recordings, "--file", str(CLEAN), "--json").stdout)
    assert list(data)[-1] == "recordings"
    assert data["recordings"] == {
        "tool_list_read": True,
        "rules_run": RAN_BESIDE,
        "max_calls": 100,
        "max_result_bytes": 50000,
        "notes": [r8.NO_WORD_COUNT],
    }


def test_alone_the_object_names_only_the_two_rules_that_ran(recordings):
    data = json.loads(
        lint(recordings, "--max-calls", "7", "--max-result-bytes", "9", "--json").stdout
    )
    assert data["recordings"] == {
        "tool_list_read": False,
        "rules_run": ["R12", "R14"],
        "max_calls": 7,
        "max_result_bytes": 9,
        "notes": [SENTENCES["needs_tool_list"], r8.NO_WORD_COUNT],
    }


def test_without_the_option_the_json_has_no_recordings_field():
    data = json.loads(invoke("lint", "--file", str(CLEAN), "--json").stdout)
    assert "recordings" not in data


@pytest.mark.parametrize("beside", [[], ["--file", str(BIKESHOP)]])
def test_a_saved_json_report_loads_and_renders_the_same_markdown_and_html(recordings, beside):
    saved = lint(recordings, *beside, "--max-calls", "4", "--max-result-bytes", "700", "--json")
    report = Report.model_validate_json(saved.stdout)
    for fmt, render in (("markdown", to_markdown), ("html", to_html)):
        direct = lint(
            recordings, *beside, "--max-calls", "4", "--max-result-bytes", "700", "--format", fmt
        )
        assert render(report) == direct.stdout


def test_the_json_is_ascii_when_a_tool_name_is_not(tmp_path):
    made = Session(tmp_path)
    initialize(made)
    made.list_tools([tool("create_ticket", [])])
    made.result(made.call("create_ticket", {}), OK)
    made.close()
    # The recorder writes a name outside its alphabet as <unlisted>; a session file edited by
    # hand can hold one the index accepts, since it only needs to be printable.
    path = made.recorder.path
    path.write_text(path.read_text().replace('"tool":"create_ticket"', '"tool":"cr\u00e9er"'))
    out = lint(tmp_path, "--max-result-bytes", "1", "--json").stdout
    assert out.isascii() and "cr\\u00e9er" in out
    assert "créer" in lint(tmp_path, "--max-result-bytes", "1").stdout


# Markdown and HTML, alone


def test_alone_the_tiles_say_what_each_rule_needs(recordings):
    result = tiles(lint(recordings, "--format", "markdown").stdout)
    for rule in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"):
        assert result[rule] == "Needs a tool list", rule
    assert result["R8"] == "Not checked"
    assert result["R10"] == "Needs the auth configuration"
    assert result["R12"] == "Clean" and result["R14"] == "Clean"
    assert result["R13"] == "Needs your playbooks"


@pytest.mark.parametrize("fmt", ["markdown", "html"])
def test_alone_the_report_has_no_tool_count_and_no_claim_about_a_server(recordings, fmt):
    text = lint(recordings, "--format", fmt).stdout
    assert "0 tools" not in text and "0 tool" not in text
    assert "In the order the server lists them" not in text
    assert "The server listed no tools" not in text
    assert "only the rules that read recordings ran" not in text
    assert "No tool list was read, so the rules that need one did not run." in text


def test_the_summary_sentence_counts_the_kinds_of_need(recordings):
    text = lint(recordings, "--format", "markdown").stdout
    assert (
        "2 are clean, 9 need a tool list, 2 need more than a tool list or recordings, "
        "and 1 was not checked."
    ) in text


def test_r12_is_about_recordings_not_the_surface(recordings):
    for fmt in ("markdown", "html"):
        text = lint(recordings, "--max-calls", "4", "--format", fmt).stdout
        assert "The recordings" in text
        assert "The whole surface" not in text
        assert "whole surface" not in text


def test_with_one_tool_flagged_the_sentence_is_for_that_rule_not_the_first_message(recordings):
    text = lint(recordings, "--max-result-bytes", "1170", "--format", "markdown").stdout
    assert "1 tool returns answers larger than 1170 bytes." in text
    text = lint(recordings, "--max-result-bytes", "700", "--format", "markdown").stdout
    assert "4 tools return answers larger than 700 bytes." in text


def test_r12_markdown_sentence_counts_sessions(recordings):
    text = lint(recordings, "--max-calls", "4", "--format", "markdown").stdout
    assert (
        "2 recorded sessions made more than 4 tool calls, of the 4 read. "
        "The most in one session is 5."
    ) in text
    one = lint(recordings, "--max-calls", "1", "--format", "markdown").stdout
    assert "more than 1 tool call," in one


NAMELESS = "The shop is closed at this hour, so nothing was saved. Try again in the morning."


@pytest.mark.parametrize(
    ("message", "facts"), [("denied", True), ("denied", False), (NAMELESS, True)]
)
def test_r8_markdown_sentence_is_its_own(tmp_path, message, facts):
    kept(tmp_path, message)
    if not facts:
        without_facts(tmp_path)
    text = lint(tmp_path, "--format", "markdown").stdout
    said = (
        "1 tool has error messages of fewer than 15 words, or that name no other tool and no "
        "parameter."
    )
    assert said in text
    assert tiles(text)["R8"] == "Info"


GOOD_ERROR = (
    "No ticket has that ticket_id. Call get_tickets to list open tickets, then retry with one."
)


@pytest.mark.parametrize("message", ["denied", GOOD_ERROR], ids=["short", "good"])
@pytest.mark.parametrize("beside", [[], ["--file", str(CLEAN)]])
@pytest.mark.parametrize("fmt", ["text", "json", "markdown", "html"])
def test_every_format_says_once_that_errors_were_recorded_without_the_facts(
    tmp_path, fmt, beside, message
):
    kept(tmp_path, message)
    assert r8.NOT_IN_FULL not in lint(tmp_path, *beside, "--format", fmt).stdout
    without_facts(tmp_path)
    assert lint(tmp_path, *beside, "--format", fmt).stdout.count(r8.NOT_IN_FULL) == 1


@pytest.mark.parametrize("fmt", ["text", "json", "markdown", "html"])
def test_when_r8_did_not_run_no_format_says_that_some_errors_were_checked(
    recordings, tmp_path, fmt
):
    unusable = tmp_path / "unusable"
    kept(unusable)
    make_session_rows_unusable(unusable)
    for directory in (recordings, unusable):
        out = lint(directory, "--format", fmt).stdout
        assert "R8" in out and r8.NOT_IN_FULL not in out
    plain = invoke("lint", "--file", str(CLEAN), "--format", fmt).stdout
    assert r8.NOT_IN_FULL not in plain


def test_r8_with_nothing_found_and_every_fact_known_is_clean(tmp_path):
    kept(tmp_path, GOOD_ERROR)
    text = lint(tmp_path, "--format", "markdown").stdout
    assert tiles(text)["R8"] == tiles(text)["R12"] == tiles(text)["R14"] == "Clean"
    assert "\n3 are clean, 9 need a tool list, and 2 need more" in text
    assert "as far as checked" not in text


def test_r8_with_nothing_found_and_errors_it_could_not_check_in_full_does_not_say_clean(tmp_path):
    kept(tmp_path, GOOD_ERROR)
    without_facts(tmp_path)
    text = lint(tmp_path, "--format", "markdown").stdout
    assert tiles(text)["R8"] == "Clean as far as checked"
    assert tiles(text)["R12"] == tiles(text)["R14"] == "Clean"
    assert (
        "\n2 are clean, 1 is clean as far as checked, 9 need a tool list, and 2 need more" in text
    )
    html = lint(tmp_path, "--format", "html").stdout
    assert 'aria-label="R8, Errors are instructions: Clean as far as checked"' in html
    assert "2 are clean, 1 is clean as far as checked, 9 need a tool list, and 2 need more" in html


@pytest.mark.parametrize("fmt", ["markdown", "html"])
def test_r8_is_among_the_rules_that_found_nothing_only_when_it_checked_every_error(tmp_path, fmt):
    kept(tmp_path, GOOD_ERROR)
    for r8_is_there in (True, False):
        out = lint(tmp_path, "--file", str(BIKESHOP), "--format", fmt).stdout
        (line,) = [part for part in out.replace("<", "\n").splitlines() if "found nothing" in part]
        assert "R12 and R14 ran and found nothing." in line and ("R8" in line) == r8_is_there
        without_facts(tmp_path)


def test_the_json_keeps_recordings_with_no_notes(tmp_path):
    kept(tmp_path, GOOD_ERROR)
    report = Report.model_validate_json(lint(tmp_path, "--json").stdout)
    bare = report.recordings.model_copy(update={"notes": []})
    data = json.loads(report_json(report.model_copy(update={"recordings": bare})))
    assert data["recordings"]["notes"] == [] and data["recordings"]["rules_run"]


# Beside a tool list


def test_beside_an_empty_tool_list_it_does_not_say_there_was_nothing_to_check(recordings, tmp_path):
    empty = tmp_path / "empty.json"
    empty.write_text('{"tools": []}')
    for fmt in ("markdown", "html"):
        text = lint(recordings, "--file", str(empty), "--format", fmt).stdout
        assert "there was nothing to check" not in text
        assert (
            "The server listed no tools, so the rules that read a tool list had nothing to check."
            in text
        )


def test_beside_a_tool_list_the_tiles_of_the_nine_are_as_before_and_the_three_are_clean(
    recordings,
):
    result = tiles(lint(recordings, "--file", str(CLEAN), "--format", "markdown").stdout)
    assert result["R12"] == "Clean" and result["R14"] == "Clean" and result["R1"] == "Clean"
    assert result["R8"] == "Not checked"


# Not checked


def test_with_no_session_read_the_three_are_not_checked_and_say_so(recordings):
    make_session_rows_unusable(recordings)
    result = lint(recordings)
    assert result.exit_code == 0
    sentence = "No recorded session was read, so R8, R12 and R14 were not checked."
    assert sentence in result.stdout
    assert "0 of the 14 rules ran" in result.stdout
    assert r8.NO_WORD_COUNT not in result.stdout and r8.NO_ERRORS not in result.stdout
    data = json.loads(lint(recordings, "--json").stdout)
    assert data["recordings"]["rules_run"] == []
    text = tiles(lint(recordings, "--format", "markdown").stdout)
    assert text["R12"] == text["R14"] == text["R8"] == "Not checked"


def test_with_sessions_and_no_measured_answer_r14_has_its_own_sentence(tmp_path):
    made = Session(tmp_path)
    initialize(made)
    made.list_tools([tool("get_ticket", ["ticket_id"])])
    made.call("get_ticket", {"ticket_id": "t1"})
    made.close()
    result = lint(tmp_path)
    assert r14.NO_ANSWERS in result.stdout
    assert r8.NO_ERRORS in result.stdout
    assert "1 of the 14 rules ran" in result.stdout
    assert json.loads(lint(tmp_path, "--json").stdout)["recordings"]["rules_run"] == ["R12"]


def test_a_directory_with_a_session_and_an_error_message_runs_all_three(tmp_path):
    kept(tmp_path, "one two three four five")
    result = lint(tmp_path)
    assert "3 of the 14 rules ran" in result.stdout


def test_an_empty_directory_name_is_refused_with_a_fixed_sentence():
    result = invoke("lint", "--from-recording", "")
    assert result.exit_code == 2 and result.stdout == ""
    assert SENTENCES["empty"] in " ".join(
        result.stderr.translate(str.maketrans("", "", "│╭╮╰╯─")).split()
    )


# --verbose


def test_verbose_lists_every_rule_that_did_not_run_and_the_number_agrees(recordings):
    out = lint(recordings, "--verbose").stdout
    lines = out.splitlines()
    block = lines.index("Not run: 12 of the 14 rules did not run.")
    listed = []
    for line in lines[block + 1 :]:
        if not line.startswith("  R"):
            break
        listed.append(line.split()[0])
    assert listed == ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R13"]
    assert "  R1  Tools are tasks, not endpoints: needs a tool list" in lines
    assert "2 of the 14 rules ran." in lines[-1]
    assert 14 - len(listed) == 2


def test_verbose_beside_a_tool_list(recordings):
    out = lint(recordings, "--file", str(CLEAN), "--verbose").stdout
    assert "Not run: 3 of the 14 rules did not run." in out
    assert "11 of the 14 rules ran." in out
