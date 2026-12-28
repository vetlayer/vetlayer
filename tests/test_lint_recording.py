"""`vetlayer lint --from-recording DIR`: the rules that read recordings, alone and beside a
tool list, in every format."""

import json
import shutil
from pathlib import Path

import pytest
from index_sessions import initialize, make_session_rows_unusable
from recording import Session, tool, without_facts
from test_cli import invoke

from vetlayer.index import UNUSABLE
from vetlayer.record import Allowlist
from vetlayer.recorded import SENTENCES
from vetlayer.report import left_out_line
from vetlayer.rules import r8

FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMITTED = FIXTURES / "sessions" / "bikeshop"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"
PLANTED = "PLANTED-MARKER-9041"
FORMATS = (
    ["--format", "text"],
    ["--format", "json"],
    ["--format", "markdown"],
    ["--format", "html"],
)


@pytest.fixture
def recordings(tmp_path):
    """The four committed bike-shop sessions in a directory of their own, recorded without the
    facts about an error text, so that R8 has nothing to check."""
    directory = tmp_path / "rec"
    directory.mkdir()
    shutil.copytree(COMMITTED / "sessions", directory / "sessions")
    shutil.copy(COMMITTED / "config.toml", directory / "config.toml")
    without_facts(directory)
    return directory


def lint(directory, *args):
    return invoke("lint", "--from-recording", str(directory), *args)


def said(result):
    """The error text without the box the usage error is drawn in."""
    return " ".join(result.stderr.translate(str.maketrans("", "", "│╭╮╰╯─")).split())


# The fixed sentences


def test_the_table_of_fixed_sentences_is_pinned():
    assert SENTENCES == {
        "twice": "--from-recording was given more than once; give it once.",
        "limits_alone": "--max-calls and --max-result-bytes are valid only with --from-recording.",
        "empty": "--from-recording needs the name of a directory.",
        "over_cap": (
            "The folder holds {files} session files and the index reads {read} of them, "
            "so the rest are left out of this report."
        ),
        "none_read": "No recorded session was read, so R8, R12 and R14 were not checked.",
        "needs_tool_list": ("R1 to R7, R9 and R11 need a tool list, which this run did not read."),
        "no_list": "no tool list was read",
    }


# Refusals


def test_the_option_given_twice_is_refused_before_anything_is_read(recordings):
    result = invoke(
        "lint", "--from-recording", str(recordings), "--from-recording", str(recordings)
    )
    assert result.exit_code == 2 and result.stdout == ""
    assert SENTENCES["twice"] in said(result)
    assert not (recordings / "index.db").exists()


@pytest.mark.parametrize("limit", ["--max-calls", "--max-result-bytes"])
def test_a_limit_without_the_option_is_refused(limit):
    result = invoke("lint", "--file", str(CLEAN), limit, "5")
    assert result.exit_code == 2 and result.stdout == ""
    assert SENTENCES["limits_alone"] in said(result)


@pytest.mark.parametrize("limit", ["--max-calls", "--max-result-bytes"])
@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5"])
def test_a_limit_that_is_not_a_positive_integer_is_refused(recordings, limit, value):
    result = lint(recordings, f"{limit}={value}")
    assert result.exit_code == 2 and result.stdout == ""
    assert not (recordings / "index.db").exists()


def test_a_directory_that_cannot_be_read_is_refused_with_the_reports_sentence(tmp_path):
    result = lint(tmp_path / "absent")
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == "vetlayer: the directory does not exist or cannot be read\n"


def test_a_directory_that_cannot_be_read_stops_before_a_server_is_started(tmp_path):
    marker = tmp_path / "started"
    command = f"{__import__('sys').executable} -c \"open({str(marker)!r}, 'w').close()\""
    result = invoke("lint", "--stdio", command, "--from-recording", str(tmp_path / "absent"))
    assert result.exit_code == 2
    assert not marker.exists()


def test_a_damaged_index_with_no_sessions_is_refused_with_the_index_sentence(tmp_path):
    (tmp_path / "index.db").write_bytes(b"not a database" * 100)
    result = lint(tmp_path)
    assert result.exit_code == 2 and result.stdout == ""
    assert result.stderr == f"vetlayer: {UNUSABLE}\n"


def test_a_damaged_index_beside_sessions_is_rebuilt(recordings):
    (recordings / "index.db").write_bytes(b"not a database" * 100)
    result = lint(recordings)
    assert result.exit_code == 0


def test_the_option_beside_two_sources_is_still_refused(recordings):
    result = invoke(
        "lint", "--file", str(CLEAN), "--stdio", "x", "--from-recording", str(recordings)
    )
    assert result.exit_code == 2 and result.stdout == ""
    assert "give exactly one of --file, --stdio and --url." in said(result)


def test_a_header_without_a_url_is_refused_with_the_option_alone(recordings):
    result = lint(recordings, "--header", "X-Key: value")
    assert result.exit_code == 2 and result.stdout == ""
    assert "--header is valid only with --url." in said(result)


def test_without_a_recording_and_without_a_source_the_old_refusal_stays():
    result = invoke("lint")
    assert result.exit_code == 2
    assert "give exactly one of --file, --stdio and --url." in said(result)


# Alone

ALONE_CLEAN = (
    "recordings: no tool list was read\n"
    "\n"
    "R1 to R7, R9 and R11 need a tool list, which this run did not read.\n"
    f"{r8.NO_WORD_COUNT}\n"
    "\n"
    "No findings. 2 of the 14 rules ran (--verbose lists the rest). "
    "Exit code 0: no finding is critical.\n"
)


def test_alone_on_the_committed_sessions_runs_r12_and_r14_only(recordings):
    result = lint(recordings)
    assert result.exit_code == 0
    assert result.stdout == ALONE_CLEAN
    assert result.stderr == ""


def test_alone_with_sessions_whose_rows_cannot_be_used_says_none_was_read(recordings):
    rows = make_session_rows_unusable(recordings)
    result = lint(recordings)
    assert result.exit_code == 0
    assert result.stdout == (
        "recordings: no tool list was read\n"
        "\n"
        "R1 to R7, R9 and R11 need a tool list, which this run did not read.\n"
        "No recorded session was read, so R8, R12 and R14 were not checked.\n"
        "\n"
        "No findings. 0 of the 14 rules ran (--verbose lists the rest). "
        "Exit code 0: no finding is critical.\n"
    )
    assert result.stderr == left_out_line(rows) + "\n"


def test_alone_with_a_lower_limit_finds_what_it_counts(recordings):
    result = lint(
        recordings, "--max-calls", "4", "--max-result-bytes", "700", "--fail-on", "warning"
    )
    assert result.exit_code == 1
    lines = result.stdout.splitlines()
    assert lines[0] == "recordings: no tool list was read"
    assert "R12  Cap tool calls per session  (1 warning)" in lines
    assert (
        "  warning  -  2 of 4 recorded sessions made more than 4 tool calls "
        "(the most in one session: 5): cap the tool calls a session may make"
    ) in lines
    assert "R14  Bound every result  (4 warning)" in lines
    assert any(
        line.startswith("  warning  get_tickets  2 of 2 measured answers are larger than 700 bytes")
        for line in lines
    )
    assert lines[-1].startswith("5 findings: 5 warning. 2 of the 14 rules ran")


def test_the_limits_are_exclusive_at_the_boundary(recordings):
    assert "R12" not in lint(recordings, "--max-calls", "5").stdout
    assert "R12" in lint(recordings, "--max-calls", "4").stdout
    assert "R14" not in lint(recordings, "--max-result-bytes", "1171").stdout
    assert "R14" in lint(recordings, "--max-result-bytes", "1170").stdout


def test_the_default_limits_are_100_calls_and_50000_bytes(recordings):
    assert (
        lint(recordings).stdout
        == lint(recordings, "--max-calls", "100", "--max-result-bytes", "50000").stdout
    )


def test_alone_with_verbose_lists_every_rule_not_run(recordings):
    result = lint(recordings, "--verbose")
    lines = result.stdout.splitlines()
    assert "Not run: 12 of the 14 rules did not run." in lines
    assert (
        "  R10  The agent can never do more than the person behind it: needs the server's "
        "auth configuration and recorded sessions"
    ) in lines
    assert "  R12  Cap tool calls per session: needs a recorded session" not in lines
    assert lines[-1].startswith("No findings. 2 of the 14 rules ran. ")


def test_alone_in_json_has_the_empty_report_and_the_notes(recordings):
    data = json.loads(lint(recordings, "--format", "json").stdout)
    assert data["tools"] == [] and data["findings"] == [] and data["server"] == "recordings"
    assert data["recordings"]["notes"] == [SENTENCES["needs_tool_list"], r8.NO_WORD_COUNT]
    assert list(data)[-1] == "recordings"


def test_alone_in_json_with_findings_has_the_findings_as_the_rules_wrote_them(recordings):
    data = json.loads(lint(recordings, "--max-calls", "4", "--json").stdout)
    (found,) = data["findings"]
    assert found["rule"] == "R12" and found["severity"] == "warning" and found["tool"] is None
    assert found["evidence"] == [
        {
            "tool": None,
            "field": "recording",
            "parameter": None,
            "start": None,
            "end": None,
            "note": "2 of 4 sessions; the most calls in one: 5; the limit: 4",
        }
    ]
    assert data["summary"]["warning"] == 1


@pytest.mark.parametrize("fmt", ["markdown", "html"])
def test_alone_in_markdown_and_html_carry_the_notes(recordings, fmt):
    text = lint(recordings, "--format", fmt).stdout
    assert SENTENCES["needs_tool_list"] in text
    assert r8.NO_WORD_COUNT in text
    assert "R12" in text and "R14" in text


# Beside a tool list


@pytest.mark.parametrize("source", [["--file", str(BIKESHOP)], ["--file", str(CLEAN)]])
def test_beside_a_file_the_nine_rules_run_as_before_and_the_three_are_added(recordings, source):
    plain = invoke("lint", *source)
    both = lint(recordings, *source)
    assert both.exit_code == plain.exit_code
    plain_lines = plain.stdout.splitlines()
    both_lines = both.stdout.splitlines()
    assert both_lines[:-3] == plain_lines[:-1]
    assert both_lines[-3:-1] == [r8.NO_WORD_COUNT, ""]
    assert SENTENCES["needs_tool_list"] not in both.stdout
    assert " 11 of the 14 rules ran" in both_lines[-1]


def test_beside_a_file_the_findings_sort_with_the_others(recordings):
    result = lint(recordings, "--file", str(BIKESHOP), "--max-calls", "4", "--fail-on", "warning")
    lines = result.stdout.splitlines()
    groups = [line.split("  ")[0] for line in lines if line.startswith("R") and "  " in line]
    assert groups == sorted(groups, key=lambda r: int(r[1:]))
    assert "R12" in groups and "R1" in groups


def test_beside_a_file_in_json_the_report_is_the_normal_one_plus_the_notes(recordings):
    plain = json.loads(invoke("lint", "--file", str(CLEAN), "--json").stdout)
    both = json.loads(lint(recordings, "--file", str(CLEAN), "--json").stdout)
    note = both.pop("recordings")
    assert both == plain
    assert note["tool_list_read"] is True and note["notes"] == [r8.NO_WORD_COUNT]


@pytest.mark.parametrize("fmt", ["markdown", "html"])
def test_beside_a_file_the_three_rules_are_clean_not_waiting_for_a_session(recordings, fmt):
    text = lint(recordings, "--file", str(CLEAN), "--format", fmt).stdout
    plain = invoke("lint", "--file", str(CLEAN), "--format", fmt).stdout
    assert plain != text
    assert r8.NO_WORD_COUNT in text
    assert text.count("Needs a session") == plain.count("Needs a session") - 4


def test_beside_stdio_the_same_rules_are_added(recordings):
    from test_cli import SERVER

    command = f"{__import__('sys').executable} {SERVER}"
    result = lint(recordings, "--stdio", command, "--max-calls", "4", "--timeout", "240")
    assert result.exit_code == 1
    assert "R12  Cap tool calls per session" in result.stdout
    assert "bikeshop: 9 tools" in result.stdout


def test_beside_url_the_same_rules_are_added(recordings, bikeshop):
    result = lint(recordings, "--url", bikeshop.url, "--max-calls", "4")
    assert "R12  Cap tool calls per session" in result.stdout
    assert "bikeshop: 9 tools" in result.stdout
    assert "R1  Tools are tasks, not endpoints" in result.stdout
    assert " 11 of the 14 rules ran" in result.stdout.splitlines()[-1]


# Output files and the exit code


def test_output_writes_the_same_report(recordings, tmp_path):
    shown = lint(recordings, "--max-calls", "4").stdout
    out = tmp_path / "r.txt"
    wrote = lint(recordings, "--max-calls", "4", "--output", str(out))
    assert wrote.stdout == ""
    assert out.read_text("utf-8") == shown


def test_fail_on_warning_makes_the_exit_code_1(recordings):
    assert lint(recordings, "--max-calls", "4").exit_code == 0
    assert lint(recordings, "--max-calls", "4", "--fail-on", "warning").exit_code == 1


# R8 over error messages


def kept_recordings(directory, message, tool_name="delete_ticket"):
    made = Session(directory, allowlist=Allowlist.parse(["*:error.message"]))
    initialize(made)
    made.list_tools([tool(tool_name, ["ticket_id"])])
    made.result(
        made.call(tool_name, {"ticket_id": "t1"}), error={"code": -32000, "message": message}
    )
    made.close()


def test_r8_with_a_short_message_is_an_info_finding_by_count(tmp_path):
    kept_recordings(tmp_path, "denied")
    result = lint(tmp_path)
    assert "R8  Errors are instructions  (1 info)" in result.stdout
    assert (
        "  info  delete_ticket  1 of 1 error message has fewer than 15 words, "
        "1 of 1 names no other tool and no parameter: "
        "make the error say what went wrong and what to do next"
    ) in result.stdout
    assert r8.NO_WORD_COUNT not in result.stdout
    assert "3 of the 14 rules ran" in result.stdout


def test_r8_needs_no_kept_message_and_no_config(tmp_path):
    """The four committed sessions as they are: their config keeps no message."""
    shutil.copytree(COMMITTED / "sessions", tmp_path / "sessions")
    result = lint(tmp_path)
    lines = [line for line in result.stdout.splitlines() if line.startswith("  info")]
    fix = "make the error say what went wrong and what to do next"
    assert lines == [
        f"  info  <unlisted>  1 of 1 error message has fewer than 15 words: {fix}",
        f"  info  get_ticket_by_id  1 of 1 error message has fewer than 15 words, 1 of 1 names "
        f"no other tool and no parameter: {fix}",
    ]
    assert r8.NOT_IN_FULL in result.stdout  # the parameters of an unlisted tool are not known
    assert "3 of the 14 rules ran" in result.stdout


FIFTEEN_WORDS = (
    "No ticket has that ticket_id. Call get_tickets to list open tickets, then retry with one."
)
FOURTEEN_WORDS = FIFTEEN_WORDS.replace("open ", "")


def test_r8_with_a_message_of_fourteen_words_is_an_info_finding(tmp_path):
    assert len(FOURTEEN_WORDS.split()) == 14
    kept_recordings(tmp_path, FOURTEEN_WORDS)
    assert "1 of 1 error message has fewer than 15 words: " in lint(tmp_path).stdout


def test_r8_with_a_message_of_fifteen_words_is_clean(tmp_path):
    assert len(FIFTEEN_WORDS.split()) == 15
    kept_recordings(tmp_path, FIFTEEN_WORDS)
    result = lint(tmp_path)
    assert result.stdout.splitlines()[2] == SENTENCES["needs_tool_list"]
    assert r8.NO_WORD_COUNT not in result.stdout
    assert "No findings. 3 of the 14 rules ran" in result.stdout


@pytest.mark.parametrize("extra", FORMATS)
@pytest.mark.parametrize("beside", [[], ["--file", str(CLEAN)]])
def test_no_character_of_a_recorded_message_reaches_any_output(tmp_path, extra, beside):
    kept_recordings(tmp_path / "rec", f"{PLANTED} x")
    out = tmp_path / "out.txt"
    result = lint(tmp_path / "rec", *beside, *extra, "--max-calls", "1", "--output", str(out))
    shown = out.read_text("utf-8") + result.stdout + result.stderr
    assert PLANTED not in shown and "PLANTED" not in shown
    on_screen = lint(tmp_path / "rec", *beside, *extra)
    assert PLANTED not in on_screen.stdout + on_screen.stderr


def test_the_planted_message_is_not_in_the_index_or_in_a_file_lint_wrote(tmp_path):
    kept_recordings(tmp_path, f"{PLANTED} again and again")
    lint(tmp_path)
    assert PLANTED.encode() not in (tmp_path / "index.db").read_bytes()
    written = {p.name for p in tmp_path.iterdir()}
    assert written == {"sessions", "index.db"}


# Help and the output without the option


def test_the_new_options_are_not_in_any_help():
    for args in (["lint", "--help"], ["--help"]):
        result = invoke(*args)
        for word in ("--from-recording", "--max-calls", "--max-result-bytes"):
            assert word not in result.stdout, (args, word)


def test_the_options_are_not_in_the_readme():
    readme = (FIXTURES.parent.parent / "README.md").read_text("utf-8")
    for word in ("--from-recording", "--max-calls", "--max-result-bytes"):
        assert word not in readme
