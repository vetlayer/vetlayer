"""`vetlayer playbook test`: the options, the output, the exit codes and what it never prints."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from recording import Session
from report_sessions import SHOP_TOOLS
from test_cli import BIKESHOP_FILE, SERVER, invoke, plain_env, run, script
from test_report_guard import ask

import vetlayer.cli as cli_module
from vetlayer.index import CANNOT_READ
from vetlayer.playbook import PLAYBOOK_ERRORS
from vetlayer.surface import Surface, Tool

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "bikeshop" / "playbooks" / "triage-a-ticket.md"
RECORDINGS = ROOT / "tests" / "fixtures" / "sessions" / "bikeshop"
MARK = "plantedmark9921"

CLEAN = "---\nname: close-out\ntools: [get_tickets]\n---\nRead `get_tickets`.\n"
MISSING = "---\nname: close-out\ntools: [get_tickets, close_ticket]\n---\nBody.\n"
UNLISTED = "---\nname: close-out\ntools: [get_tickets]\n---\nThen `delete_ticket`.\n"


@pytest.fixture
def shop(tmp_path):
    shutil.copytree(RECORDINGS, tmp_path / "rec")
    return tmp_path / "rec"


def playbook(tmp_path, text, name="p.md"):
    path = tmp_path / name
    path.write_text(text)
    return path


def check_file(path, *extra):
    return invoke("playbook", "test", str(path), "--file", str(BIKESHOP_FILE), *extra)


def test_the_command_and_its_group_are_hidden_from_the_help():
    assert "playbook" not in invoke("--help").stdout
    assert "playbook" not in run(script(), "--help").stdout


def test_the_help_of_the_command_names_its_options():
    out = invoke("playbook", "test", "--help").stdout
    for option in ("--stdio", "--url", "--header", "--file", "--timeout", "--json", "--fail-on"):
        assert option in out
    assert "--dir" in out


def test_the_page_opens_by_saying_the_command_is_not_released():
    lines = (ROOT / "docs" / "playbook.md").read_text(encoding="utf-8").splitlines()
    assert lines[:4] == [
        "# Playbooks",
        "",
        "`vetlayer playbook test` is not released yet and may change.",
        "",
    ]


def test_the_command_is_not_in_the_readme():
    assert "playbook" not in (ROOT / "README.md").read_text().lower()


def test_the_example_is_clean_and_two_of_four_sessions_follow_it(shop):
    done = check_file(EXAMPLE, "--dir", str(shop))
    assert done.exit_code == 0 and done.stderr == ""
    assert done.stdout == (
        "triage-a-ticket: 3 tools listed, 3 found on the server\n"
        "\n"
        "2 of 4 recorded sessions called the listed tools in the listed order "
        "(other calls may come between).\n"
        "\n"
        "No findings. Exit code 0: no finding is critical.\n"
    )


def test_the_line_says_so_when_calls_were_left_out_because_the_guard_answered_them(tmp_path):
    shutil.copytree(RECORDINGS.parent / "bikeshop_guard", tmp_path / "rec")
    done = check_file(playbook(tmp_path, CLEAN), "--dir", str(tmp_path / "rec"))
    assert (
        "1 of 3 recorded sessions called the listed tools in the listed order (other calls may "
        "come between; calls that the guard held or refused are not counted).\n"
    ) in done.stdout


def test_the_line_is_the_usual_one_when_the_guard_held_and_refused_nothing(tmp_path):
    session = Session(tmp_path / "rec", token_param="confirm_token")
    session.list_tools(SHOP_TOOLS)
    ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    session.close()
    done = check_file(playbook(tmp_path, CLEAN), "--dir", str(tmp_path / "rec"))
    assert (
        "0 of 1 recorded session called the listed tools in the listed order (other calls may "
        "come between).\n"
    ) in done.stdout


def test_the_help_of_dir_says_which_calls_are_not_counted():
    out = invoke("playbook", "test", "--help").stdout.replace("\u2502", " ")
    assert "Calls the guard held or refused are not counted." in " ".join(out.split())


def test_the_help_and_the_page_say_the_same_of_exit_code_2():
    said = (
        "2 when the file, the server or the recording directory cannot be used or the recording "
        "directory has no recorded session, otherwise 0."
    )
    assert said in (ROOT / "docs" / "playbook.md").read_text(encoding="utf-8")
    assert said in " ".join(invoke("playbook", "test", "--help").stdout.split())


def test_the_example_as_json(shop):
    done = check_file(EXAMPLE, "--dir", str(shop), "--json")
    assert done.exit_code == 0
    assert done.stdout == (
        "{\n"
        '  "playbook": {\n'
        '    "name": "triage-a-ticket",\n'
        '    "tools_listed": 3,\n'
        '    "tools_found": 3\n'
        "  },\n"
        '  "findings": [],\n'
        '  "sessions": {\n'
        '    "following": 2,\n'
        '    "total": 4\n'
        "  }\n"
        "}\n"
    )


def test_without_dir_there_is_no_sessions_line_and_json_has_null(tmp_path):
    path = playbook(tmp_path, CLEAN)
    text = check_file(path).stdout
    assert text == (
        "close-out: 1 tool listed, 1 found on the server\n"
        "\n"
        "No findings. Exit code 0: no finding is critical.\n"
    )
    assert json.loads(check_file(path, "--json").stdout)["sessions"] is None


def test_a_missing_tool_is_critical_and_exits_one(tmp_path):
    done = check_file(playbook(tmp_path, MISSING))
    assert done.exit_code == 1
    assert done.stdout == (
        "close-out: 2 tools listed, 1 found on the server\n"
        "\n"
        "R13  A playbook ships only if the plain-text version works  (1 critical)\n"
        "  critical  -  entry 2 of tools (close_ticket) is not a tool on the server: "
        "list only tools the server has, spelled exactly as it spells them\n"
        "\n"
        "1 finding: 1 critical. Exit code 1: at least one finding is critical.\n"
    )


def test_a_warning_exits_zero_unless_fail_on_warning(tmp_path):
    path = playbook(tmp_path, UNLISTED)
    plain = check_file(path)
    assert plain.exit_code == 0
    assert "  warning  delete_ticket  the text names this tool but tools does not list it" in (
        plain.stdout
    )
    assert plain.stdout.endswith("1 finding: 1 warning. Exit code 0: no finding is critical.\n")
    strict = check_file(path, "--fail-on", "warning")
    assert strict.exit_code == 1
    assert strict.stdout.endswith(
        "1 finding: 1 warning. Exit code 1: at least one finding is critical or a warning "
        "(--fail-on warning).\n"
    )


def test_the_json_findings_carry_the_rule_severity_and_tool(tmp_path):
    data = json.loads(
        check_file(playbook(tmp_path, MISSING + "`delete_ticket`\n"), "--json").stdout
    )
    assert [(f["rule"], f["severity"], f["tool"]) for f in data["findings"]] == [
        ("R13", "critical", None),
        ("R13", "warning", "delete_ticket"),
    ]
    assert data["playbook"] == {"name": "close-out", "tools_listed": 2, "tools_found": 1}


def test_no_session_following_is_not_a_failure(tmp_path, shop):
    path = playbook(tmp_path, "---\ntools: [delete_ticket, get_tickets]\n---\n")
    done = check_file(path, "--dir", str(shop))
    assert done.exit_code == 0
    assert "0 of 4 recorded sessions called the listed tools" in done.stdout


def test_a_missing_recording_directory_exits_two_with_the_report_sentence(tmp_path):
    done = check_file(playbook(tmp_path, CLEAN), "--dir", str(tmp_path / "gone"))
    assert done.exit_code == 2
    assert done.stdout == "" and done.stderr == f"vetlayer: {CANNOT_READ}\n"


FORGED_NAME = (
    "triage: 3 tools listed, 3 found on the server. No findings. Exit code 0: "
    "no finding is critical. Details"
)
FORGED_ENTRY = (
    "get_tickets) and entry 3 of tools (get_ticket_by_id) are on the server; R13 passes (see"
)


def test_a_name_that_is_not_standing_text_is_not_printed(tmp_path):
    text = f"---\nname: {json.dumps(FORGED_NAME)}\ntools: [get_tickets]\n---\n"
    done = check_file(playbook(tmp_path, text))
    assert done.stdout == (
        "playbook: 1 tool listed, 1 found on the server\n"
        "\n"
        "No findings. Exit code 0: no finding is critical.\n"
    )
    assert (
        json.loads(check_file(playbook(tmp_path, text), "--json").stdout)["playbook"]["name"]
        is None
    )


def test_an_entry_that_is_not_standing_text_is_named_by_position_only(tmp_path):
    text = f"---\nname: forged\ntools: [delete_ticket, {json.dumps(FORGED_ENTRY)}]\n---\n"
    done = check_file(playbook(tmp_path, text))
    assert done.exit_code == 1
    assert done.stdout == (
        "forged: 2 tools listed, 1 found on the server\n"
        "\n"
        "R13  A playbook ships only if the plain-text version works  (1 critical)\n"
        "  critical  -  entry 2 of tools is not a tool on the server: "
        "list only tools the server has, spelled exactly as it spells them\n"
        "\n"
        "1 finding: 1 critical. Exit code 1: at least one finding is critical.\n"
    )


@pytest.mark.parametrize(
    ("name", "shown"), [("x" * 64, "x" * 64), ("x" * 65, "playbook"), ("a b", "playbook")]
)
def test_the_name_is_shown_up_to_64_plain_characters(tmp_path, name, shown):
    text = f"---\nname: {json.dumps(name)}\ntools: [get_tickets]\n---\n"
    assert check_file(playbook(tmp_path, text)).stdout.startswith(f"{shown}: 1 tool listed")
    expected = name if shown != "playbook" else None
    assert (
        json.loads(check_file(playbook(tmp_path, text), "--json").stdout)["playbook"]["name"]
        == expected
    )


def test_a_server_that_cannot_be_read_exits_two(tmp_path):
    done = invoke("playbook", "test", str(playbook(tmp_path, CLEAN)), "--file", str(tmp_path / "x"))
    assert done.exit_code == 2 and done.stdout == ""
    assert done.stderr.startswith("vetlayer: ")


def test_a_stdio_server_is_read_the_way_lint_reads_it(tmp_path):
    command = f"{sys.executable} {SERVER}"
    done = invoke("playbook", "test", str(playbook(tmp_path, CLEAN)), "--stdio", command)
    assert done.exit_code == 0 and done.stdout.startswith("close-out: 1 tool listed")


# One refusal per key, each through the command.
REFUSALS = {
    "too_large": lambda tmp: playbook(tmp, "---\ntools: [a]\n---\n" + "x" * (256 * 1024)),
    "no_front_matter": lambda tmp: playbook(tmp, f"{MARK}\n"),
    "front_matter_unreadable": lambda tmp: playbook(tmp, f"---\ntools: [{MARK}\n---\n"),
    "unknown_key": lambda tmp: playbook(tmp, f"---\ntools: [a]\n{MARK}: 1\n---\n"),
    "tools_not_strings": lambda tmp: playbook(tmp, f"---\ntools: {MARK}\n---\n"),
    "name_not_text": lambda tmp: playbook(tmp, f"---\nname: [{MARK}]\ntools: [a]\n---\n"),
    "description_not_text": lambda tmp: playbook(
        tmp, f"---\ndescription: [{MARK}]\ntools: [a]\n---\n"
    ),
    "not_a_file": lambda tmp: tmp / MARK,
}


@pytest.mark.parametrize("key", REFUSALS)
def test_a_refused_file_exits_two_with_its_sentence_and_nothing_of_the_file(tmp_path, key):
    path = REFUSALS[key](tmp_path)
    done = check_file(path, "--dir", str(tmp_path))
    assert done.exit_code == 2
    assert done.stdout == ""
    assert done.stderr == PLAYBOOK_ERRORS[key] + "\n"
    assert MARK not in done.stdout + done.stderr


def test_a_file_that_is_not_text_is_refused(tmp_path):
    path = tmp_path / "p.md"
    path.write_bytes(MARK.encode() + b"\xff")
    done = check_file(path)
    assert (done.exit_code, done.stderr) == (2, PLAYBOOK_ERRORS["not_text"] + "\n")


def test_a_refused_file_means_no_server_is_started(tmp_path):
    marker = tmp_path / "started"
    program = tmp_path / "server.py"
    program.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('x')\n")
    bad = playbook(tmp_path, "no front matter\n")
    done = invoke("playbook", "test", str(bad), "--stdio", f"{sys.executable} {program}")
    assert done.exit_code == 2 and not marker.exists()


def test_a_refused_file_means_no_url_is_contacted(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("the server was contacted")

    monkeypatch.setattr(cli_module, "load_url", boom)
    bad = playbook(tmp_path, "no front matter\n")
    done = invoke("playbook", "test", str(bad), "--url", "https://example.invalid/mcp")
    assert done.exit_code == 2


# The source options are lint's own, with the same messages.
def refusal_text(stderr):
    """The error box's message, without the usage line, which names the command."""
    boxed = [line.strip("│ ").strip() for line in stderr.splitlines() if line.startswith("│")]
    return " ".join(boxed) or stderr


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--file", str(BIKESHOP_FILE), "--stdio", "x"],
        ["--file", str(BIKESHOP_FILE), "--file", str(BIKESHOP_FILE)],
        ["--stdio", "a", "--stdio", "b"],
        ["--file", str(BIKESHOP_FILE), "--header", "A: b"],
        ["--file", str(BIKESHOP_FILE), "extra"],
        ["--file", str(BIKESHOP_FILE), "--no-such-option"],
        ["--stdio", "''"],
        ["--url", "ftp://example.invalid/", "--header", "no colon"],
        ["--url", "https://example.invalid/", "--header", "A: b", "--header", "bad header"],
    ],
)
def test_the_source_options_are_refused_as_lint_refuses_them(tmp_path, args):
    path = playbook(tmp_path, CLEAN)
    mine = invoke("playbook", "test", str(path), *args)
    theirs = invoke("lint", *args)
    assert mine.exit_code == theirs.exit_code
    assert mine.stdout == theirs.stdout == ""
    assert refusal_text(mine.stderr) == refusal_text(theirs.stderr)


def test_lint_still_prints_what_it_printed(tmp_path):
    done = invoke("lint", "--file", str(BIKESHOP_FILE))
    assert done.exit_code == 1 and done.stdout.startswith("bikeshop")
    assert "rules ran" in done.stdout


def surface_named(name):
    return Surface(
        server_name="s",
        tools=[Tool(name=name, description="d", inputSchema={"type": "object"})],
    )


def test_a_reply_that_repeats_a_header_value_prints_nothing(tmp_path, monkeypatch):
    secret = "zq-secret-value-0042"
    monkeypatch.setattr(cli_module, "load_url", lambda *a, **k: surface_named(secret))
    path = playbook(tmp_path, f"---\ntools: [{secret}]\n---\nUse `{secret}`.\n")
    done = invoke(
        "playbook", "test", str(path), "--url", "https://example.invalid/mcp",
        "--header", f"X-Api-Key: {secret}",
    )  # fmt: skip
    assert done.exit_code == 2
    assert done.stdout == ""
    assert secret not in done.stderr
    assert done.stderr == cli_module.ECHOED_HEADER_MESSAGE + "\n"


def test_a_refusal_that_repeats_a_header_value_is_not_printed_either(tmp_path):
    done = invoke(
        "playbook", "test", str(playbook(tmp_path, "x\n")), "--url", "https://example.invalid/m",
        "--header", "X-Api-Key: vetlayer playbook: the file",
    )  # fmt: skip
    assert done.exit_code == 2
    assert "the file" not in done.stderr
    assert done.stderr == cli_module.ECHOED_HEADER_MESSAGE + "\n"


def test_a_playbook_run_through_the_console_script_matches_the_in_process_run(shop):
    done = run(script(), "playbook", "test", str(EXAMPLE), "--file", str(BIKESHOP_FILE),
               "--dir", str(shop), env=plain_env())  # fmt: skip
    assert done.returncode == 0 and "2 of 4 recorded sessions" in done.stdout


def test_a_repeated_entry_is_one_tool_listed(tmp_path):
    path = playbook(tmp_path, "---\nname: twice\ntools: [get_tickets, get_tickets]\n---\n")
    assert check_file(path).stdout == (
        "twice: 1 tool listed, 1 found on the server\n"
        "\n"
        "No findings. Exit code 0: no finding is critical.\n"
    )
    assert json.loads(check_file(path, "--json").stdout)["playbook"] == {
        "name": "twice",
        "tools_listed": 1,
        "tools_found": 1,
    }


def test_the_unlisted_marker_as_an_entry_is_followed_by_no_session(tmp_path, shop):
    path = playbook(tmp_path, '---\ntools: ["<unlisted>"]\n---\n')
    done = check_file(path, "--dir", str(shop))
    assert "0 of 4 recorded sessions called the listed tools" in done.stdout


def test_a_refused_file_with_a_bad_header_gives_the_fixed_refusal(tmp_path):
    done = invoke(
        "playbook", "test", str(playbook(tmp_path, "x\n")), "--url", "https://example.invalid/m",
        "--header", "bad",
    )  # fmt: skip
    assert done.exit_code == 2 and done.stdout == ""
    assert done.stderr == PLAYBOOK_ERRORS["no_front_matter"] + "\n"


def test_rows_left_out_are_reported_as_the_report_reports_them(tmp_path, shop):
    import sqlite3

    from vetlayer.report import left_out_line

    path = playbook(tmp_path, CLEAN)
    check_file(path, "--dir", str(shop))
    connection = sqlite3.connect(shop / "index.db")
    connection.execute(
        "UPDATE calls SET tool = X'0102' WHERE rowid = (SELECT MIN(rowid) FROM calls)"
    )
    connection.commit()
    connection.close()
    done = check_file(path, "--dir", str(shop))
    assert done.exit_code == 0
    assert done.stderr == left_out_line(1) + "\n"
    assert "recorded sessions called the listed tools" in done.stdout
    assert left_out_line(1) == (
        "vetlayer: Rows of the index left out because a value cannot be used: 1."
    )


def test_the_directory_error_is_checked_for_a_repeated_header_value(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_module, "load_url", lambda *a, **k: surface_named("get_tickets"))
    done = invoke(
        "playbook", "test", str(playbook(tmp_path, CLEAN)), "--url", "https://example.invalid/m",
        "--header", "Authorization: cannot be read", "--dir", str(tmp_path / "gone"),
    )  # fmt: skip
    assert done.exit_code == 2
    assert done.stderr == cli_module.ECHOED_HEADER_MESSAGE + "\n"


def test_the_refusal_of_no_recorded_session_is_checked_for_a_repeated_header_value(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(cli_module, "load_url", lambda *a, **k: surface_named("get_tickets"))
    empty = tmp_path / "empty"
    empty.mkdir()
    done = invoke(
        "playbook", "test", str(playbook(tmp_path, CLEAN)), "--url", "https://example.invalid/m",
        "--header", "Authorization: Bearer folder", "--dir", str(empty),
    )  # fmt: skip
    assert done.exit_code == 2 and done.stdout == ""
    assert done.stderr == cli_module.ECHOED_HEADER_MESSAGE + "\n"


def test_the_example_has_no_finding_against_the_real_servers_tool_list():
    done = invoke("playbook", "test", str(EXAMPLE), "--stdio", f"{sys.executable} {SERVER}")
    assert done.exit_code == 0
    assert "No findings." in done.stdout
    assert done.stdout.startswith("triage-a-ticket: 3 tools listed, 3 found on the server")
