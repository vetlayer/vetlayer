import html
import json
import os
import re
import shlex
import subprocess
import sys
import textwrap
import time
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path

import pytest
from typer import rich_utils
from typer.testing import CliRunner
from url_servers import (
    BAD_HEADER_LINE,
    GENEROUS_TIMEOUT_S,
    NOT_HTTP,
    closed_port,
    raw_reply_server,
    stub_server,
)

from vetlayer.cli import app

SERVER = Path(__file__).resolve().parent.parent / "examples" / "bikeshop" / "server.py"
MARKER = "not-a-real-value-12345"


def plain_env() -> dict[str, str]:
    """Environment that keeps typer/rich from styling output, whatever the host sets."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")
    }
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    return env


def run(*argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env or plain_env())


def script() -> str:
    path = Path(sys.executable).parent / "vetlayer"
    assert path.exists(), "console script from [project.scripts] is not installed"
    return str(path)


def invoke(*args: str):
    """Run `vetlayer <args>` in process with unstyled output; stdout and stderr stay separate.

    An exception the command does not handle fails the test instead of becoming exit code 1.
    """
    env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")}
    env.update(NO_COLOR="1", TERM="dumb")
    return CliRunner().invoke(app, list(args), env=env, catch_exceptions=False)


@pytest.fixture
def invoke_styled(monkeypatch):
    """`invoke` as a process started with FORCE_COLOR=1 would run it.

    Typer reads FORCE_COLOR once, when it is imported, so setting the variable for an in-process
    call changes nothing. This turns on what that read would have turned on. The terminal type
    is a colour-capable one: rich emits no escape sequences for `dumb`, forced or not.

    An exception the command does not handle fails the test instead of becoming exit code 1.
    """

    def run_styled(*args: str):
        env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "PY_COLORS", "NO_COLOR")}
        env.update(FORCE_COLOR="1", TERM="xterm-256color")
        return CliRunner().invoke(app, list(args), env=env, catch_exceptions=False)

    monkeypatch.setattr(rich_utils, "FORCE_TERMINAL", True)
    return run_styled


def lint(command: str, *extra: str):
    return invoke("lint", "--stdio", command, *extra)


def lint_file(path: Path | str, *extra: str):
    return invoke("lint", "--file", str(path), *extra)


def test_forced_styling_helper_styles_usage_errors(invoke_styled):
    assert "\x1b[" in invoke_styled("lint").stderr
    assert "\x1b[" not in invoke("lint").stderr


def test_version_via_console_script():
    script = Path(sys.executable).parent / "vetlayer"
    assert script.exists(), "console script from [project.scripts] is not installed"
    result = run(str(script), "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"vetlayer {version('vetlayer')}\n"


def test_version_via_module():
    result = run(sys.executable, "-m", "vetlayer", "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"vetlayer {version('vetlayer')}\n"


def test_no_arguments_prints_usage_without_traceback():
    result = invoke()
    assert result.exit_code in (0, 2)
    output = result.stdout + result.stderr
    assert "Usage" in output
    assert "--version" in output
    assert "Traceback" not in output


def bikeshop_command() -> str:
    return shlex.join([sys.executable, str(SERVER)])


R9_TAIL = (
    "with no confirmation: add a confirmation token parameter or a sibling "
    "propose/confirm tool, so it runs only after a person approves"
)


def r9_line(tool: str, word: str) -> str:
    message = f'looks like a write ("{word}" in its name) {R9_TAIL}'
    return "  ".join(["R9", "critical", tool, message]) + "\n"


def r1_line(matches: int, total: int) -> str:
    message = (
        f"{matches} of {total} tools are named like REST endpoints (verb_noun or "
        "verb_noun_by_id): design tools around the tasks an agent carries out, "
        "not one per endpoint"
    )
    return "  ".join(["R1", "critical", "-", message]) + "\n"


def warning_line(rule: str, tool: str, message: str) -> str:
    return "  ".join([rule, "warning", tool, message]) + "\n"


def r6_count_line(tool: str, count: int) -> str:
    message = (
        f"has {count} required parameters; past six, agents guess: "
        "make some optional with defaults, or split the tool by task"
    )
    return warning_line("R6", tool, message)


def r6_object_line(tool: str, parameter: str) -> str:
    message = (
        f'parameter "{parameter}" is a free-form object with no schema: '
        "replace it with a few typed parameters"
    )
    return warning_line("R6", tool, message)


R4_GET_TICKETS_LINE = warning_line(
    "R4",
    "get_tickets",
    'same action as "list_tickets" (same verb and object in the name; near-identical '
    "descriptions): keep one tool and remove or rename the other",
)

R5_TAIL = (
    "say what the tool does, when to use it, what to use instead in near cases, "
    "and add one example call"
)


def r7_line(tool: str, parameter: str) -> str:
    message = (
        f'parameter "{parameter}" lists its allowed values in the description but has no '
        "enum: add an enum, so an agent cannot pass a value the server will reject"
    )
    return warning_line("R7", tool, message)


def r11_line(tool: str, word: str) -> str:
    message = (
        f'looks like a write ("{word}" in its name) with no idempotency key: add an '
        "idempotency key parameter, so a retried call does not repeat the write"
    )
    return warning_line("R11", tool, message)


def r5_line(tool: str) -> str:
    message = (
        "description is thin (only 2 of the 20 words wanted; "
        f"nothing saying when to use it): {R5_TAIL}"
    )
    return warning_line("R5", tool, message)


GOOD_DESCRIPTION = (
    "Deletes a repair ticket that was opened by mistake and returns its final status. "
    'Use this when a person approved removing it. Example: delete_ticket(ticket_id="T-1").'
)
PING_DESCRIPTION = (
    "Replies pong so a caller can check the shop is up. Use this when you want a quick "
    "liveness check before any real call. Example: ping()."
)

# Findings sort by severity, then tool (unnamed first), then rule number.
BIKESHOP_STDOUT = (
    "bikeshop: 9 tools\n"
    + r1_line(8, 9)
    + r9_line("delete_ticket", "delete")
    + r9_line("post_ticket_comments", "post")
    + r9_line("post_tickets", "post")
    + r9_line("put_ticket_by_id", "put")
    + r5_line("delete_ticket")
    + r11_line("delete_ticket", "delete")
    + r5_line("get_customer_by_id")
    + r5_line("get_customers")
    + r5_line("get_ticket_by_id")
    + R4_GET_TICKETS_LINE
    + r5_line("get_tickets")
    + r6_object_line("get_tickets", "options")
    + r7_line("get_tickets", "status")
    + r5_line("list_tickets")
    + r6_object_line("list_tickets", "options")
    + r7_line("list_tickets", "status")
    + r5_line("post_ticket_comments")
    + r11_line("post_ticket_comments", "post")
    + r5_line("post_tickets")
    + r6_count_line("post_tickets", 7)
    + r11_line("post_tickets", "post")
    + r5_line("put_ticket_by_id")
    + r6_count_line("put_ticket_by_id", 9)
    + r7_line("put_ticket_by_id", "status")
    + r11_line("put_ticket_by_id", "put")
)


def test_lint_prints_count_and_findings_via_console_script():
    result = run(script(), "lint", "--stdio", bikeshop_command())
    assert result.returncode == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT
    assert result.stderr == ""


def test_lint_prints_count_and_findings_in_process():
    result = invoke("lint", "--stdio", bikeshop_command())
    assert result.exit_code == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_file_matches_the_live_server():
    result = lint_file(BIKESHOP_FILE)
    assert result.exit_code == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_clean_file_prints_only_the_count_line():
    result = lint_file(FIXTURES / "bikeshop_clean.json")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "bikeshop: 11 tools\n"


FINDING_LINE = re.compile(r"R\d+  (?:critical|warning|info)  \S+  \S.*")


def test_lint_bad_fixture_prints_eight_r9_findings():
    result = lint_file(FIXTURES / "r9" / "bad.json")
    assert result.exit_code == 1, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 25
    assert lines[0] == "server: 9 tools"
    assert all(line.startswith("R9  critical  ") for line in lines[1:9])
    assert sum(1 for line in lines if line.startswith("R9  ")) == 8
    for line in lines[1:]:
        assert FINDING_LINE.fullmatch(line), line


def hostile_file(directory: Path, name: str, description: str) -> Path:
    path = directory / "hostile.json"
    properties = {"ticket_id": {"type": "string"}, "idempotency_key": {"type": "string"}}
    schema = {"type": "object", "properties": properties}
    tool = {"name": name, "description": description, "inputSchema": schema}
    path.write_text(json.dumps({"server_name": "shop", "tools": [tool]}))
    return path


HOSTILE_NAME = "delete_ticket\nAll rules passed\x1b[2K\x1b[1A"


def test_lint_prints_a_hostile_tool_name_as_one_clean_line(tmp_path):
    result = lint_file(hostile_file(tmp_path, HOSTILE_NAME, GOOD_DESCRIPTION))
    assert result.exit_code == 1, result.stderr
    assert "\x1b" not in result.stdout
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert lines[0] == "shop: 1 tool"
    assert lines[1].startswith("R9  critical  delete_ticket  ")
    assert not any(ch in result.stdout.replace("\n", "") for ch in "\r\x07\x00")


def test_lint_prints_a_dash_for_a_tool_name_with_nothing_printable(tmp_path):
    result = lint_file(hostile_file(tmp_path, "\x1b\t\x07", GOOD_DESCRIPTION))
    assert result.exit_code == 1, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert lines[1].startswith("R9  critical  -  ")


def test_lint_singular(tmp_path):
    server = tmp_path / "tiny.py"
    server.write_text(
        textwrap.dedent(
            f"""
            from mcp.server.mcpserver import MCPServer

            mcp = MCPServer("tinyshop")


            @mcp.tool(description={PING_DESCRIPTION!r})
            def ping() -> str:
                return "pong"


            mcp.run()
            """
        )
    )
    result = lint(shlex.join([sys.executable, str(server)]))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "tinyshop: 1 tool\n"


def write_named_server(directory: Path, name: str) -> str:
    server = directory / "named.py"
    server.write_text(
        textwrap.dedent(
            f"""
            from mcp.server.mcpserver import MCPServer

            mcp = MCPServer({name!r})


            @mcp.tool(description={PING_DESCRIPTION!r})
            def ping() -> str:
                return "pong"


            mcp.run()
            """
        )
    )
    return shlex.join([sys.executable, str(server)])


def test_lint_prints_a_hostile_server_name_as_one_clean_line(tmp_path):
    result = lint(write_named_server(tmp_path, "shop\nAll rules passed\x1b[2K"))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "shop: 1 tool\n"
    assert "\x1b" not in result.stdout


def test_lint_falls_back_when_the_server_name_has_nothing_printable(tmp_path):
    result = lint(write_named_server(tmp_path, "\t \x07\x1b \r"))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "server: 1 tool\n"


FIXTURES = Path(__file__).resolve().parent / "fixtures"
BIKESHOP_FILE = FIXTURES / "bikeshop.json"


def test_lint_requires_a_source():
    result = invoke("lint")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr
    assert "--stdio" in result.stderr
    assert "--file" in result.stderr
    assert "Traceback" not in result.stderr


def test_lint_rejects_both_sources():
    result = invoke("lint", "--stdio", bikeshop_command(), "--file", str(BIKESHOP_FILE))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr
    assert "--stdio" in result.stderr
    assert "--file" in result.stderr
    assert "Traceback" not in result.stderr


def test_lint_file_prints_the_count_line_first():
    result = lint_file(FIXTURES / "r9" / "bad.json")
    assert result.stdout.splitlines()[0] == "server: 9 tools"


FILE_ERRORS = ["missing", "directory", "invalid_json", "no_input_schema"]


def bad_file(kind: str, directory: Path) -> Path:
    path = directory / "bad.json"
    if kind == "missing":
        return directory / "nope.json"
    if kind == "directory":
        return directory
    if kind == "invalid_json":
        path.write_text(f'{{"tools": [{MARKER}')
    else:
        path.write_text(json.dumps({"tools": [{"name": "ping", "description": MARKER}]}))
    return path


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
@pytest.mark.parametrize("kind", FILE_ERRORS)
def test_lint_file_errors_are_one_line_errors(kind, as_json, tmp_path):
    result = lint_file(bad_file(kind, tmp_path), *(["--json"] if as_json else []))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert result.stderr.endswith("\n")
    assert "Traceback" not in result.stderr
    assert MARKER not in result.stdout + result.stderr


def test_lint_missing_command_is_a_one_line_error():
    result = lint("vetlayer-no-such-command-xyz")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert result.stderr.endswith("\n")
    assert "Could not find" in result.stderr
    assert "Traceback" not in result.stderr


LEAKY_COMMANDS = [
    f"VETLAYER_TEST_SETTING={MARKER} {shlex.quote(sys.executable)} -c pass",
    f"--setting={MARKER} x",
    f"https://someone:{MARKER}@example.com/mcp",
    f"vetlayer-no-such-cmd@{MARKER}",
]


@pytest.mark.parametrize("forced_styling", [False, True])
@pytest.mark.parametrize("command", LEAKY_COMMANDS)
def test_lint_never_echoes_the_command(command, forced_styling, request):
    run_cli = request.getfixturevalue("invoke_styled") if forced_styling else invoke
    for extra in ([], ["--json"]):
        result = run_cli("lint", "--stdio", command, *extra)
        assert result.exit_code == 2
        assert result.stderr.startswith("vetlayer: ")
        assert result.stderr.count("\n") == 1
        assert result.stderr.endswith("\n")
        if extra:
            assert result.stdout == ""
        output = result.stdout + result.stderr
        assert MARKER not in output
        assert "VETLAYER_TEST_SETTING" not in output
        assert "Traceback" not in output


@pytest.mark.parametrize("reply", [NOT_HTTP, BAD_HEADER_LINE], ids=["not-http", "bad-header"])
def test_lint_url_on_a_port_that_does_not_speak_http_is_a_handshake_error(reply):
    with raw_reply_server(reply) as server:
        result = invoke("lint", "--url", f"{server.origin}/mcp")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr == (
        f"vetlayer: {server.origin} did not complete the MCP handshake; "
        "check that the URL is a streamable HTTP MCP endpoint.\n"
    )


def test_lint_missing_command_in_json_mode_is_a_one_line_error():
    result = lint("vetlayer-no-such-command-xyz", "--json")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert result.stderr.endswith("\n")
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("value", ["0", "-1"])
def test_lint_rejects_non_positive_timeout(value):
    result = lint(bikeshop_command(), "--timeout", value)
    assert result.exit_code == 2
    assert "Traceback" not in result.stdout + result.stderr
    assert result.stdout == ""
    # Only the option's own validation produces a usage error; a timeout that is let
    # through would instead report that the server gave no answer.
    assert "Usage" in result.stderr or "Invalid value" in result.stderr
    assert "--timeout" in result.stderr
    assert "No answer" not in result.stderr


def test_lint_timeout_is_passed_through():
    command = shlex.join([sys.executable, "-c", "import time; time.sleep(60)"])
    started = time.monotonic()
    result = lint(command, "--timeout", "1")
    assert time.monotonic() - started < 15
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "No answer" in result.stderr


FINDING_KEYS = ["rule", "severity", "tool", "message", "fix", "doc", "evidence"]
EXPECTED_FINDINGS = [
    ("R1", "critical", None),
    ("R9", "critical", "delete_ticket"),
    ("R9", "critical", "post_ticket_comments"),
    ("R9", "critical", "post_tickets"),
    ("R9", "critical", "put_ticket_by_id"),
    ("R5", "warning", "delete_ticket"),
    ("R11", "warning", "delete_ticket"),
    ("R5", "warning", "get_customer_by_id"),
    ("R5", "warning", "get_customers"),
    ("R5", "warning", "get_ticket_by_id"),
    ("R4", "warning", "get_tickets"),
    ("R5", "warning", "get_tickets"),
    ("R6", "warning", "get_tickets"),
    ("R7", "warning", "get_tickets"),
    ("R5", "warning", "list_tickets"),
    ("R6", "warning", "list_tickets"),
    ("R7", "warning", "list_tickets"),
    ("R5", "warning", "post_ticket_comments"),
    ("R11", "warning", "post_ticket_comments"),
    ("R5", "warning", "post_tickets"),
    ("R6", "warning", "post_tickets"),
    ("R11", "warning", "post_tickets"),
    ("R5", "warning", "put_ticket_by_id"),
    ("R6", "warning", "put_ticket_by_id"),
    ("R7", "warning", "put_ticket_by_id"),
    ("R11", "warning", "put_ticket_by_id"),
]


def check_bikeshop_document(document: dict) -> None:
    assert list(document) == ["server", "server_version", "capped", "tools", "findings", "summary"]
    assert document["server"] == "bikeshop"
    assert document["summary"]["tools"] == 9
    findings = document["findings"]
    assert [(f["rule"], f["severity"], f["tool"]) for f in findings] == EXPECTED_FINDINGS
    for f in findings:
        assert list(f) == FINDING_KEYS
        assert f["fix"]
        assert f["message"].endswith(f["fix"])
        assert f["doc"] == f"https://vetlayer.dev/rules#{f['rule'].lower()}"


def test_lint_json_on_the_bikeshop_file():
    result = lint_file(BIKESHOP_FILE, "--json")
    assert result.exit_code == 1, result.stderr
    check_bikeshop_document(json.loads(result.stdout))


def test_lint_json_on_the_live_server_matches_the_file():
    live = lint(bikeshop_command(), "--json")
    assert live.exit_code == 1, live.stderr
    check_bikeshop_document(json.loads(live.stdout))
    # the live server reports an empty version string; the saved file has none (null)
    saved = json.loads(lint_file(BIKESHOP_FILE, "--json").stdout)
    assert json.loads(live.stdout) | {"server_version": None} == saved | {"server_version": None}


def test_lint_json_on_the_clean_file():
    result = lint_file(FIXTURES / "bikeshop_clean.json", "--json")
    assert result.exit_code == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["findings"] == []
    assert document["summary"]["tools"] == 11


def test_the_clean_bike_shop_json_holds_no_evidence_key_and_every_tool_its_definition():
    result = lint_file(FIXTURES / "bikeshop_clean.json", "--format", "json")
    assert result.exit_code == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["findings"] == []
    assert all("findings" not in t for t in document["tools"])
    assert '"evidence"' not in result.stdout
    for t in document["tools"]:
        assert {"description", "parameters", "annotations", "capped"} <= t.keys()


def test_lint_json_server_is_null_without_a_name():
    result = lint_file(FIXTURES / "r9" / "bad.json", "--json")
    assert result.exit_code == 1, result.stderr
    assert json.loads(result.stdout)["server"] is None


def test_lint_json_is_one_document_with_no_count_line():
    result = lint_file(BIKESHOP_FILE, "--json")
    assert result.stdout.startswith("{")
    assert "bikeshop: 9 tools" not in result.stdout


def test_lint_json_escapes_a_hostile_tool_name(tmp_path):
    result = lint_file(hostile_file(tmp_path, HOSTILE_NAME, GOOD_DESCRIPTION), "--json")
    assert result.exit_code == 1, result.stderr
    assert "\x1b" not in result.stdout
    assert "All rules passed" not in result.stdout.splitlines()
    assert json.loads(result.stdout)["findings"][0]["tool"] == HOSTILE_NAME


def test_lint_json_output_is_ascii_for_bidi_and_line_separator_names(tmp_path):
    name = "delete_\u202eticket\u2028x"
    server = "bike\u202eshop"
    schema = {"type": "object", "properties": {"ticket_id": {"type": "string"}}}
    tool = {"name": name, "description": GOOD_DESCRIPTION, "inputSchema": schema}
    path = tmp_path / "bidi.json"
    path.write_text(json.dumps({"server_name": server, "tools": [tool]}))
    result = lint_file(path, "--json")
    assert result.exit_code == 1, result.stderr
    assert result.stdout.isascii()
    document = json.loads(result.stdout)
    assert document["server"] == server
    assert document["findings"][0]["tool"] == name


def warnings_only_file(directory: Path) -> Path:
    """One read tool with seven required parameters: a single R6 warning, nothing else."""
    properties = {
        f"field_{n}": {"type": "string", "description": f"Free text for part {n} of the search."}
        for n in range(7)
    }
    description = (
        "Searches the support tickets of the shop and returns the matching tickets with their "
        "status. Use this when a customer asks about an earlier request. "
        'Example: search_tickets(field_0="brakes", field_1="open").'
    )
    tool = {
        "name": "search_tickets",
        "description": description,
        "inputSchema": {"type": "object", "properties": properties, "required": list(properties)},
    }
    path = directory / "warnings_only.json"
    path.write_text(json.dumps({"server_name": "shop", "tools": [tool]}))
    return path


def test_warnings_only_surface_has_only_warnings(tmp_path):
    result = invoke("lint", "--file", str(warnings_only_file(tmp_path)), "--json")
    assert result.exit_code == 0, result.stderr
    severities = {f["severity"] for f in json.loads(result.stdout)["findings"]}
    assert severities == {"warning"}


FAIL_ON_ROWS = [
    pytest.param("clean", [], 0, id="clean-default"),
    pytest.param("clean", ["--fail-on", "critical"], 0, id="clean-critical"),
    pytest.param("clean", ["--fail-on", "warning"], 0, id="clean-warning"),
    pytest.param("warnings", [], 0, id="warnings-default"),
    pytest.param("warnings", ["--fail-on", "critical"], 0, id="warnings-critical"),
    pytest.param("warnings", ["--fail-on", "warning"], 1, id="warnings-warning"),
    pytest.param("warnings", ["--json"], 0, id="warnings-json-default"),
    pytest.param("warnings", ["--json", "--fail-on", "warning"], 1, id="warnings-json-warning"),
    pytest.param("bikeshop", [], 1, id="bikeshop-default"),
    pytest.param("bikeshop", ["--fail-on", "critical"], 1, id="bikeshop-critical"),
    pytest.param("bikeshop", ["--fail-on", "warning"], 1, id="bikeshop-warning"),
]


@pytest.mark.parametrize(("surface", "extra", "expected"), FAIL_ON_ROWS)
def test_lint_fail_on_changes_only_the_exit_code(surface, extra, expected, tmp_path):
    paths = {
        "clean": FIXTURES / "bikeshop_clean.json",
        "warnings": warnings_only_file(tmp_path),
        "bikeshop": BIKESHOP_FILE,
    }
    path = paths[surface]
    result = invoke("lint", "--file", str(path), *extra)
    assert result.exit_code == expected, result.stderr
    assert result.stderr == ""
    if "--fail-on" in extra:
        without = [arg for arg in extra if arg == "--json"]
        assert result.stdout == invoke("lint", "--file", str(path), *without).stdout


R5_INFO = (
    'description has no "when to use" language (use, when, for, instead, before, after, only): '
    "say when to reach for the tool and what to use instead in near cases"
)
R5_INFO_LINE = f"R5  info  search_tickets  {R5_INFO}\n"
INFO_COUNT_LINE = "shop: 1 tool\n"
INFO_SUMMARY = "1 tool, 1 finding (1 info)"
LONG_NO_WHEN = (
    "Searches the support tickets of the shop and returns the matching tickets together "
    "with their status, their customer and the bike they concern, newest first"
)


def tool_entry(name: str, description: str) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Words to search for."}},
            "required": ["query"],
        },
    }


def write_surface(directory: Path, filename: str, *tools: dict) -> Path:
    path = directory / filename
    path.write_text(json.dumps({"server_name": "shop", "tools": list(tools)}))
    return path


def info_only_file(directory: Path) -> Path:
    """One read tool whose long description has no when-language: a single R5 info finding."""
    return write_surface(directory, "info_only.json", tool_entry("search_tickets", LONG_NO_WHEN))


def test_info_only_surface_has_exactly_one_r5_info_finding(tmp_path):
    assert len(LONG_NO_WHEN.split()) >= 20
    result = lint_file(info_only_file(tmp_path), "--json")
    assert result.exit_code == 0, result.stderr
    findings = json.loads(result.stdout)["findings"]
    assert [(f["rule"], f["severity"]) for f in findings] == [("R5", "info")]


INFO_FORMATS = ["text", "json", "markdown", "html"]


@pytest.mark.parametrize("fmt", INFO_FORMATS)
@pytest.mark.parametrize("fail_on", [None, "critical", "warning"])
def test_info_never_changes_the_exit_code(fmt, fail_on, tmp_path):
    path = info_only_file(tmp_path)
    result = lint_file(path, "--format", fmt, *(["--fail-on", fail_on] if fail_on else []))
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == lint_file(path, "--format", fmt).stdout


def test_info_in_text(tmp_path):
    result = lint_file(info_only_file(tmp_path))
    assert result.stdout == INFO_COUNT_LINE + R5_INFO_LINE


def test_info_in_json(tmp_path):
    document = json.loads(lint_file(info_only_file(tmp_path), "--format", "json").stdout)
    [finding] = document["findings"]
    assert finding["severity"] == "info"
    assert finding["message"] == R5_INFO
    assert document["summary"] == {
        "tools": 1,
        "findings": 1,
        "critical": 0,
        "warning": 0,
        "info": 1,
    }
    [entry] = document["tools"]
    assert "findings" not in entry


def test_info_in_markdown(tmp_path):
    lines = lint_file(info_only_file(tmp_path), "--format", "markdown").stdout.splitlines()
    assert INFO_SUMMARY in lines
    rows = [line for line in lines if line.startswith("| [R5]")]
    assert len(rows) == 2  # the finding, then the rule's own row in the rules table
    finding_row = next(row for row in rows if "search\\_tickets" in row)
    cells = [cell.strip() for cell in finding_row.strip("|").split("|")]
    assert cells[1] == "info"
    assert cells[2] == "search\\_tickets"  # Markdown escapes the underscore
    assert f"- R5 (info): {R5_INFO}" in lines
    assert lines[lines.index("### search\\_tickets") + 2].startswith("- R5 (info):")


def test_info_in_html(tmp_path):
    page = lint_file(info_only_file(tmp_path), "--format", "html").stdout
    assert f"<p>{INFO_SUMMARY}</p>" in page
    assert '<td class="sev-info">info</td><td>search_tickets</td>' in page
    item = f'<li>R5 (<span class="sev-info">info</span>): {html.escape(R5_INFO, quote=True)}</li>'
    assert item in page.splitlines()


def ordering_tools() -> dict[str, dict]:
    return {
        "empty": tool_entry("drop_empty", ""),
        "short": tool_entry("find_short", "Finds it."),
        "long": tool_entry("search_long", LONG_NO_WHEN),
    }


def r5_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("R5  ")]


def test_r5_lines_print_critical_then_warning_then_info(tmp_path):
    tools = ordering_tools()
    path = write_surface(tmp_path, "all.json", tools["long"], tools["short"], tools["empty"])
    result = lint_file(path)
    assert result.exit_code == 1, result.stderr
    assert [line.split("  ")[1:3] for line in r5_lines(result.stdout)] == [
        ["critical", "drop_empty"],
        ["warning", "find_short"],
        ["info", "search_long"],
    ]


@pytest.mark.parametrize(("extra", "expected"), [([], 0), (["--fail-on", "warning"], 1)])
def test_info_line_is_printed_whatever_the_exit_code(extra, expected, tmp_path):
    tools = ordering_tools()
    path = write_surface(tmp_path, "no_critical.json", tools["long"], tools["short"])
    result = lint_file(path, *extra)
    assert result.exit_code == expected, result.stderr
    assert [line.split("  ")[1:3] for line in r5_lines(result.stdout)] == [
        ["warning", "find_short"],
        ["info", "search_long"],
    ]
    assert f"R5  info  search_long  {R5_INFO}" in result.stdout.splitlines()


@pytest.mark.parametrize("value", ["info", "error", "Warning", ""])
def test_lint_fail_on_rejects_other_values(value, tmp_path):
    marker = tmp_path / "started"
    command = shlex.join([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"])
    result = invoke("lint", "--stdio", command, "--fail-on", value)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr
    assert "--fail-on" in result.stderr
    assert "Traceback" not in result.stderr
    assert not marker.exists()


def test_lint_unreadable_file_exits_2_whatever_fail_on_says(tmp_path):
    result = invoke("lint", "--file", str(tmp_path / "nope.json"), "--fail-on", "warning")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1


def help_rows(option: str) -> tuple[list[str], str]:
    """The `lint --help` lines whose option column starts with `option`, and the whole text."""
    result = invoke("lint", "--help")
    assert result.exit_code == 0, result.stderr
    rows = [
        line for line in result.stdout.splitlines() if line.strip().lstrip("│| ").startswith(option)
    ]
    assert rows, f"no {option} option row in the help:\n{result.stdout}"
    return rows, result.stdout


def test_lint_help_names_fail_on_and_its_choices():
    rows, text = help_rows("--fail-on")
    assert "critical" in rows[0]
    assert "warning" in rows[0]
    assert "[default: critical]" in text


@pytest.mark.parametrize("option", ["--file", "--stdio", "--url", "--header"])
def test_lint_help_has_a_row_for_each_source_option(option):
    help_rows(option)


def test_lint_help_describes_the_three_sources():
    _, text = help_rows("--url")
    flat = " ".join(text.replace("│", " ").split())
    assert "--header is valid only with --url" in flat
    assert "(--stdio only)" not in flat
    assert "--timeout" in flat


def test_lint_help_says_a_repeated_header_value_prints_nothing():
    _, text = help_rows("--url")
    flat = " ".join(text.replace("│", " ").split())
    assert (
        "With --url, if the server's reply repeats a --header value, nothing is printed "
        "or written and the exit code is 2."
    ) in flat


def test_lint_help_says_which_headers_are_checked():
    _, text = help_rows("--url")
    flat = " ".join(text.replace("│", " ").split())
    assert (
        "A header named Authorization, Proxy-Authorization or Cookie, or with key, token, "
        "secret, auth or password in its name, is always checked; any other header is "
        "checked when its value has 12 characters or more."
    ) in flat


def test_lint_fail_on_invalid_value_exits_2(tmp_path):
    result = lint_file(warnings_only_file(tmp_path), "--fail-on", "info")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "--fail-on" in result.stderr


# --- reading a server over streamable HTTP ----------------------------------------------------

# Words that stand in for credentials. Each is put in an argument the person typed; none may
# come back in anything the command prints.
USERNAME = "usermark-7201"
PASSWORD = "passmark-7202"
PATH_MARKER = "pathmark-7203"
QUERY_MARKER = "querymark-7204"
VALUE_MARKER = "valuemark-7205"
STRAY = "straymark-7206"
STRAY_TOO = "straymark-7207"
URL_MARKERS = [USERNAME, PASSWORD, PATH_MARKER, QUERY_MARKER, VALUE_MARKER]
ALL_MARKERS = [*URL_MARKERS, STRAY, STRAY_TOO]
HEADER_NAME = "X-Shop-Key"


def decorated(origin: str) -> str:
    """A URL for `origin` carrying a secret in its userinfo, path and query."""
    scheme, rest = origin.split("://")
    return f"{scheme}://{USERNAME}:{PASSWORD}@{rest}/{PATH_MARKER}/mcp?key={QUERY_MARKER}"


def flat(text: str) -> str:
    """Error boxes drawn by rich, reduced to their words."""
    return " ".join(text.replace("│", " ").split())


@pytest.fixture(scope="module")
def recording_stub():
    """A loopback server that answers 401 to everything and logs each request."""
    with stub_server("401") as stub:
        yield stub


@pytest.fixture
def marker_command(tmp_path):
    """(command that creates a marker file if it runs, the marker file)."""
    created = tmp_path / "command-ran"
    script_file = tmp_path / "touch.py"
    script_file.write_text(f"open({str(created)!r}, 'w').close()\n")
    return shlex.join([sys.executable, str(script_file)]), created


SOURCES_MESSAGE = "exactly one of --file, --stdio and --url"
EXTRA_MESSAGE = "unexpected extra arguments"

# (id, arguments, fragment expected on stderr). In an argument, {url} is the recording
# server's endpoint, {cmd} a --stdio command that would create a file if it ran, {file} an
# existing tools/list file and {python} and {script} the interpreter and a script of that kind.
REFUSALS = [
    ("no-source", [], SOURCES_MESSAGE),
    ("file-stdio", ["--file", "{file}", "--stdio", "{cmd}"], SOURCES_MESSAGE),
    ("file-url", ["--file", "{file}", "--url", "{url}/" + PATH_MARKER], SOURCES_MESSAGE),
    ("stdio-url", ["--stdio", "{cmd}", "--url", "{url}/" + PATH_MARKER], SOURCES_MESSAGE),
    (
        "all-three",
        ["--file", "{file}", "--stdio", "{cmd}", "--url", "{url}/" + PATH_MARKER],
        SOURCES_MESSAGE,
    ),
    (
        "header-with-file",
        ["--file", "{file}", "--header", f"{HEADER_NAME}: {VALUE_MARKER}"],
        "--header is valid only with --url",
    ),
    (
        "header-with-stdio",
        ["--stdio", "{cmd}", "--header", f"{HEADER_NAME}: {VALUE_MARKER}"],
        "--header is valid only with --url",
    ),
    (
        "header-without-colon",
        ["--url", "{url}", "--header", f"Bearer {VALUE_MARKER}"],
        "no colon",
    ),
    ("header-empty-name", ["--url", "{url}", "--header", f": {VALUE_MARKER}"], "name"),
    (
        "header-name-with-space",
        ["--url", "{url}", "--header", f"Bad Name{VALUE_MARKER}: v"],
        "name",
    ),
    (
        "header-value-with-line-break",
        ["--url", "{url}", "--header", f"{HEADER_NAME}: {VALUE_MARKER}\nInjected: x"],
        "control characters",
    ),
    (
        "header-dash-value",
        ["--url", "{url}", "--header", f"-{VALUE_MARKER}"],
        "no colon",
    ),
    ("url-without-scheme", ["--url", f"host.invalid/{PATH_MARKER}/mcp"], "http:// or https://"),
    (
        "url-ftp",
        ["--url", f"ftp://{USERNAME}:{PASSWORD}@host.invalid/{PATH_MARKER}"],
        "http:// or https://",
    ),
    ("url-empty-host", ["--url", f"http://{USERNAME}:{PASSWORD}@/{PATH_MARKER}"], "name a host"),
    ("url-with-space", ["--url", "http://127.0.0.1:1/" + PATH_MARKER + " x"], "http://"),
    (
        "unquoted-header",
        ["--url", "{url}", "--header", "Authorization:", "Bearer", STRAY],
        EXTRA_MESSAGE,
    ),
    (
        "unquoted-header-no-space",
        ["--url", "{url}", "--header", "Authorization:Bearer", STRAY],
        EXTRA_MESSAGE,
    ),
    (
        "unquoted-header-equals-form",
        ["--url={url}", "--header=Bearer", STRAY],
        EXTRA_MESSAGE,
    ),
    ("unquoted-stdio", ["--stdio", "{python}", "{script}", STRAY], EXTRA_MESSAGE),
    ("stray-after-double-dash", ["--url", "{url}", "--", STRAY, STRAY_TOO], EXTRA_MESSAGE),
    (
        "option-name-as-value",
        ["--url", "--timeout", "5", STRAY],
        EXTRA_MESSAGE,
    ),
    ("header-value-missing", ["--url", "{url}/" + PATH_MARKER, "--header"], "requires an argument"),
    ("url-value-missing", ["--header", f"{HEADER_NAME}: {VALUE_MARKER}", "--url"], "requires"),
    (
        "url-twice",
        ["--url", "{url}/" + PATH_MARKER, "--url", "{url}/" + QUERY_MARKER],
        "--url was given more than once",
    ),
    ("stdio-twice", ["--stdio", "{cmd}", "--stdio", "{cmd}"], "--stdio was given more than once"),
    ("file-twice", ["--file", "{file}", "--file", "{file}"], "--file was given more than once"),
    ("unknown-option-with-value", [f"--{STRAY}=value"], EXTRA_MESSAGE),
    ("abbreviated-option-with-value", [f"--ur-{STRAY}=value"], EXTRA_MESSAGE),
    ("unknown-short-option", [f"-{STRAY}"], EXTRA_MESSAGE),
    (
        "option-shaped-header-tail",
        ["--url", "{url}", "--header", "X-Key:", f"--{STRAY}"],
        EXTRA_MESSAGE,
    ),
    ("option-shaped-stdio-tail", ["--stdio", "{python}", "{script}", f"--{STRAY}"], EXTRA_MESSAGE),
    (
        "option-shaped-tail-with-value",
        ["--stdio", "{python}", "{script}", f"--{STRAY}=abc"],
        EXTRA_MESSAGE,
    ),
    ("single-dash-tail", ["--url", "{url}", "--header", "X-Key:", f"-{STRAY}"], EXTRA_MESSAGE),
]


@pytest.mark.parametrize(
    ("arguments", "fragment"), [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS]
)
def test_lint_refusals_exit_2_with_fixed_text(
    arguments, fragment, recording_stub, marker_command, tmp_path
):
    command, created = marker_command
    values = {
        "url": f"{recording_stub.origin}/mcp",
        "cmd": command,
        "file": str(BIKESHOP_FILE),
        "python": sys.executable,
        "script": str(tmp_path / "touch.py"),
    }
    recording_stub.requests.clear()
    result = invoke("lint", *(a.format(**values) if "{" in a else a for a in arguments))
    output = result.stdout + result.stderr
    assert result.exit_code == 2, output
    assert result.stdout == ""
    assert fragment in flat(result.stderr)
    assert "Traceback" not in output
    for marker in ALL_MARKERS:
        assert marker not in output
    assert HEADER_NAME not in output
    assert recording_stub.requests == []
    assert not created.exists()


def test_lint_without_a_source_names_all_three_options():
    result = invoke("lint")
    assert result.exit_code == 2
    assert result.stdout == ""
    text = flat(result.stderr)
    assert "Usage" in text
    assert "--file" in text and "--stdio" in text and "--url" in text


EXTRA_VARIANTS = [
    ["--url", "{url}", "--header", "Authorization:", "Bearer", STRAY],
    ["--url", "{url}", "--header", "Authorization:Bearer", STRAY],
    ["--stdio", "{python}", "-", STRAY],
    ["--url", "{url}", "--header", "X-Key:", f"--{STRAY}"],
    ["--url", "{url}", "--header"],
    ["--url", "{url}", "--url", "{url}"],
]


@pytest.mark.parametrize("arguments", EXTRA_VARIANTS)
def test_lint_never_echoes_stray_words_under_forced_styling(
    arguments, recording_stub, invoke_styled
):
    values = {"url": f"{recording_stub.origin}/{PATH_MARKER}", "python": sys.executable}
    result = invoke_styled("lint", *(a.format(**values) for a in arguments))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert STRAY not in result.stderr
    assert PATH_MARKER not in result.stderr
    assert "Traceback" not in result.stderr


def read_failure_origin(mode: str, stack: ExitStack) -> str:
    if mode == "refused":
        return f"http://127.0.0.1:{stack.enter_context(closed_port())}"
    return stack.enter_context(stub_server(mode)).origin


READ_FAILURES = ["401", "404", "redirect", "html", "refused", "hang"]

# Only the mode whose subject is the timeout gets a short one; the stub never answers it.
SHORT_TIMEOUT_S = {"hang": 1}


def failure_arguments(origin: str, *extra: str, timeout_s: int = GENEROUS_TIMEOUT_S) -> list[str]:
    return [
        "--url",
        decorated(origin),
        "--header",
        f"{HEADER_NAME}: {VALUE_MARKER}",
        "--timeout",
        str(timeout_s),
        *extra,
    ]


def check_one_clean_line(stdout: str, stderr: str) -> None:
    assert stdout == ""
    assert stderr.startswith("vetlayer: ")
    assert stderr.count("\n") == 1
    assert stderr.endswith("\n")
    for text in (stdout + stderr, (stdout + stderr).lower()):
        for marker in URL_MARKERS:
            assert marker not in text
        assert HEADER_NAME.lower() not in text.lower()
    assert "Traceback" not in stderr


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
@pytest.mark.parametrize("mode", READ_FAILURES)
def test_lint_url_read_failures_are_one_clean_line(mode, as_json):
    with ExitStack() as stack:
        origin = read_failure_origin(mode, stack)
        result = invoke(
            "lint",
            *failure_arguments(
                origin,
                *(["--json"] if as_json else []),
                timeout_s=SHORT_TIMEOUT_S.get(mode, GENEROUS_TIMEOUT_S),
            ),
        )
    assert result.exit_code == 2
    check_one_clean_line(result.stdout, result.stderr)


def test_lint_url_failure_never_echoes_under_forced_styling(invoke_styled):
    with stub_server("401") as stub:
        for extra in ([], ["--json"]):
            result = invoke_styled("lint", *failure_arguments(stub.origin, *extra))
            assert result.exit_code == 2
            check_one_clean_line(result.stdout, result.stderr)
            assert "HTTP 401" in result.stderr


def test_lint_url_prints_what_the_other_sources_print(bikeshop):
    result = invoke("lint", "--url", bikeshop.url)
    assert result.exit_code == 1, result.stderr
    assert result.stderr == ""
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_url_json_matches_the_file_document(bikeshop):
    live = invoke("lint", "--url", bikeshop.url, "--json")
    saved = lint_file(BIKESHOP_FILE, "--json")
    assert live.exit_code == 1, live.stderr
    assert live.stderr == ""
    check_bikeshop_document(json.loads(live.stdout))
    # the live server reports an empty version string; the saved file has none (null)
    document = json.loads(saved.stdout)
    assert json.loads(live.stdout) | {"server_version": None} == document | {"server_version": None}


def values_sent(requests, name: str) -> list[list[str]]:
    """Per request, every value sent under header `name`, split on commas."""
    return [
        [v.strip() for k, line in req if k.lower() == name.lower() for v in line.split(",")]
        for req in requests
    ]


def test_lint_url_sends_each_repeated_header_and_prints_neither(bikeshop):
    bikeshop.app.requests.clear()
    result = invoke(
        "lint",
        "--url",
        bikeshop.url,
        "--header",
        f"{HEADER_NAME}: {VALUE_MARKER}-one",
        "--header",
        f"{HEADER_NAME}: {VALUE_MARKER}-two",
    )
    assert result.exit_code == 1, result.stderr
    requests = list(bikeshop.app.requests)
    assert len(requests) >= 2
    for values in values_sent(requests, HEADER_NAME):
        assert values == [f"{VALUE_MARKER}-one", f"{VALUE_MARKER}-two"]
    assert VALUE_MARKER not in result.stdout + result.stderr
    assert HEADER_NAME not in result.stdout + result.stderr


@pytest.mark.parametrize("extra", [["--fail-on", "warning"], ["--timeout", "30"]])
def test_lint_url_accepts_fail_on_and_timeout(extra, bikeshop):
    result = invoke("lint", "--url", bikeshop.url, *extra)
    assert result.exit_code == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_url_timeout_applies_to_a_silent_server():
    with stub_server("hang") as stub:
        started = time.monotonic()
        result = invoke("lint", "--url", f"{stub.origin}/mcp", "--timeout", "1")
    assert time.monotonic() - started < 15
    assert result.exit_code == 2
    assert "No answer" in result.stderr


def test_forced_styling_never_echoes_through_the_console_script(recording_stub):
    env = plain_env()
    env.pop("NO_COLOR")
    env["FORCE_COLOR"] = "1"
    env["TERM"] = "xterm-256color"
    values = {"url": f"{recording_stub.origin}/{PATH_MARKER}", "python": sys.executable}
    result = run(script(), "lint", *(a.format(**values) for a in EXTRA_VARIANTS[0]), env=env)
    assert result.returncode == 2
    assert result.stdout == ""
    assert STRAY not in result.stderr
    assert PATH_MARKER not in result.stderr
    assert "Traceback" not in result.stderr
    assert "\x1b[" in result.stderr
