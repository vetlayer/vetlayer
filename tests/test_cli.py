import json
import os
import shlex
import subprocess
import sys
import textwrap
import time
from importlib.metadata import version
from pathlib import Path

import pytest
from typer.testing import CliRunner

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


def lint(command: str, *extra: str, env: dict[str, str] | None = None):
    return run(script(), "lint", "--stdio", command, *extra, env=env)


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
    result = run(sys.executable, "-m", "vetlayer")
    assert result.returncode in (0, 2)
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

BIKESHOP_STDOUT = (
    "bikeshop: 9 tools\n"
    + r9_line("delete_ticket", "delete")
    + r9_line("post_ticket_comments", "post")
    + r9_line("post_tickets", "post")
    + r9_line("put_ticket_by_id", "put")
    + R4_GET_TICKETS_LINE
    + r6_object_line("get_tickets", "options")
    + r6_object_line("list_tickets", "options")
    + r6_count_line("post_tickets", 7)
    + r6_count_line("put_ticket_by_id", 9)
)


def test_lint_prints_count_and_findings_via_console_script():
    result = lint(bikeshop_command())
    assert result.returncode == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_prints_count_and_findings_via_module():
    result = run(sys.executable, "-m", "vetlayer", "lint", "--stdio", bikeshop_command())
    assert result.returncode == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_file_matches_the_live_server():
    result = lint_file(BIKESHOP_FILE)
    assert result.returncode == 1, result.stderr
    assert result.stdout == BIKESHOP_STDOUT


def test_lint_clean_file_prints_only_the_count_line():
    result = lint_file(FIXTURES / "bikeshop_clean.json")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "bikeshop: 11 tools\n"


def test_lint_bad_fixture_prints_seven_findings():
    result = lint_file(FIXTURES / "r9" / "bad.json")
    assert result.returncode == 1, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "server: 8 tools"
    assert len(lines) == 8
    assert all(line.startswith("R9  critical  ") for line in lines[1:])


def hostile_file(directory: Path, name: str, description: str) -> Path:
    path = directory / "hostile.json"
    schema = {"type": "object", "properties": {"ticket_id": {"type": "string"}}}
    tool = {"name": name, "description": description, "inputSchema": schema}
    path.write_text(json.dumps({"server_name": "shop", "tools": [tool]}))
    return path


HOSTILE_NAME = "delete_ticket\nAll rules passed\x1b[2K\x1b[1A"


def test_lint_prints_a_hostile_tool_name_as_one_clean_line(tmp_path):
    result = lint_file(hostile_file(tmp_path, HOSTILE_NAME, "Removes a ticket."))
    assert result.returncode == 1, result.stderr
    assert "\x1b" not in result.stdout
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert lines[0] == "shop: 1 tool"
    assert lines[1].startswith("R9  critical  delete_ticket  ")
    assert not any(ch in result.stdout.replace("\n", "") for ch in "\r\x07\x00")


def test_lint_prints_a_dash_for_a_tool_name_with_nothing_printable(tmp_path):
    result = lint_file(hostile_file(tmp_path, "\x1b\t\x07", "Deletes the ticket."))
    assert result.returncode == 1, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert lines[1].startswith("R9  critical  -  ")


def test_lint_singular(tmp_path):
    server = tmp_path / "tiny.py"
    server.write_text(
        textwrap.dedent(
            """
            from mcp.server.mcpserver import MCPServer

            mcp = MCPServer("tinyshop")


            @mcp.tool()
            def ping() -> str:
                return "pong"


            mcp.run()
            """
        )
    )
    result = lint(shlex.join([sys.executable, str(server)]))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "tinyshop: 1 tool\n"


def write_named_server(directory: Path, name: str) -> str:
    server = directory / "named.py"
    server.write_text(
        textwrap.dedent(
            f"""
            from mcp.server.mcpserver import MCPServer

            mcp = MCPServer({name!r})


            @mcp.tool()
            def ping() -> str:
                return "pong"


            mcp.run()
            """
        )
    )
    return shlex.join([sys.executable, str(server)])


def test_lint_prints_a_hostile_server_name_as_one_clean_line(tmp_path):
    result = lint(write_named_server(tmp_path, "shop\nAll rules passed\x1b[2K"))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "shop: 1 tool\n"
    assert "\x1b" not in result.stdout


def test_lint_falls_back_when_the_server_name_has_nothing_printable(tmp_path):
    result = lint(write_named_server(tmp_path, "\t \x07\x1b \r"))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "server: 1 tool\n"


FIXTURES = Path(__file__).resolve().parent / "fixtures"
BIKESHOP_FILE = FIXTURES / "bikeshop.json"


def lint_file(path: Path | str, *extra: str):
    return run(script(), "lint", "--file", str(path), *extra)


def invoke(*args: str):
    """Run `vetlayer <args>` in process with unstyled output; stdout and stderr stay separate."""
    env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")}
    env.update(NO_COLOR="1", TERM="dumb")
    return CliRunner().invoke(app, list(args), env=env)


def test_lint_requires_a_source():
    result = run(script(), "lint")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr
    assert "--stdio" in result.stderr
    assert "--file" in result.stderr
    assert "Traceback" not in result.stderr


def test_lint_rejects_both_sources():
    result = run(script(), "lint", "--stdio", bikeshop_command(), "--file", str(BIKESHOP_FILE))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr
    assert "--stdio" in result.stderr
    assert "--file" in result.stderr
    assert "Traceback" not in result.stderr


def test_lint_file_prints_the_count_line_first():
    result = lint_file(FIXTURES / "r9" / "bad.json")
    assert result.stdout.splitlines()[0] == "server: 8 tools"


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
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert result.stderr.endswith("\n")
    assert "Traceback" not in result.stderr
    assert MARKER not in result.stdout + result.stderr


def test_lint_missing_command_is_a_one_line_error():
    result = lint("vetlayer-no-such-command-xyz")
    assert result.returncode == 2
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
def test_lint_never_echoes_the_command(command, forced_styling):
    env = plain_env()
    if forced_styling:
        env.pop("NO_COLOR")
        env["FORCE_COLOR"] = "1"
    for extra in ([], ["--json"]):
        result = lint(command, *extra, env=env)
        assert result.returncode == 2
        assert result.stderr.startswith("vetlayer: ")
        assert result.stderr.count("\n") == 1
        assert result.stderr.endswith("\n")
        if extra:
            assert result.stdout == ""
        output = result.stdout + result.stderr
        assert MARKER not in output
        assert "VETLAYER_TEST_SETTING" not in output
        assert "Traceback" not in output


def test_lint_missing_command_in_json_mode_is_a_one_line_error():
    result = lint("vetlayer-no-such-command-xyz", "--json")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert result.stderr.endswith("\n")
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("value", ["0", "-1"])
def test_lint_rejects_non_positive_timeout(value):
    result = lint(bikeshop_command(), "--timeout", value)
    assert result.returncode == 2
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
    result = lint(command, "--timeout", "2")
    assert time.monotonic() - started < 15
    assert result.returncode == 2
    assert result.stdout == ""
    assert "No answer" in result.stderr


FINDING_KEYS = ["rule", "severity", "tool", "message", "doc"]
EXPECTED_FINDINGS = [
    ("R9", "critical", "delete_ticket"),
    ("R9", "critical", "post_ticket_comments"),
    ("R9", "critical", "post_tickets"),
    ("R9", "critical", "put_ticket_by_id"),
    ("R4", "warning", "get_tickets"),
    ("R6", "warning", "get_tickets"),
    ("R6", "warning", "list_tickets"),
    ("R6", "warning", "post_tickets"),
    ("R6", "warning", "put_ticket_by_id"),
]


def check_bikeshop_document(document: dict) -> None:
    assert list(document) == ["server", "tools", "findings"]
    assert document["server"] == "bikeshop"
    assert document["tools"] == 9
    findings = document["findings"]
    assert [(f["rule"], f["severity"], f["tool"]) for f in findings] == EXPECTED_FINDINGS
    for f in findings:
        assert list(f) == FINDING_KEYS
        assert f["doc"] == f"https://vetlayer.dev/rules#{f['rule'].lower()}"


def test_lint_json_on_the_bikeshop_file():
    result = lint_file(BIKESHOP_FILE, "--json")
    assert result.returncode == 1, result.stderr
    check_bikeshop_document(json.loads(result.stdout))


def test_lint_json_on_the_live_server_matches_the_file():
    live = lint(bikeshop_command(), "--json")
    assert live.returncode == 1, live.stderr
    check_bikeshop_document(json.loads(live.stdout))
    assert json.loads(live.stdout) == json.loads(lint_file(BIKESHOP_FILE, "--json").stdout)


def test_lint_json_on_the_clean_file():
    result = lint_file(FIXTURES / "bikeshop_clean.json", "--json")
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["findings"] == []
    assert document["tools"] == 11


def test_lint_json_server_is_null_without_a_name():
    result = lint_file(FIXTURES / "r9" / "bad.json", "--json")
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout)["server"] is None


def test_lint_json_is_one_document_with_no_count_line():
    result = lint_file(BIKESHOP_FILE, "--json")
    assert result.stdout.startswith("{")
    assert "bikeshop: 9 tools" not in result.stdout


def test_lint_json_escapes_a_hostile_tool_name(tmp_path):
    result = lint_file(hostile_file(tmp_path, HOSTILE_NAME, "Removes a ticket."), "--json")
    assert result.returncode == 1, result.stderr
    assert "\x1b" not in result.stdout
    assert "All rules passed" not in result.stdout.splitlines()
    assert json.loads(result.stdout)["findings"][0]["tool"] == HOSTILE_NAME


def test_lint_json_output_is_ascii_for_bidi_and_line_separator_names(tmp_path):
    name = "delete_\u202eticket\u2028x"
    server = "bike\u202eshop"
    schema = {"type": "object", "properties": {"ticket_id": {"type": "string"}}}
    tool = {"name": name, "description": "Removes a ticket.", "inputSchema": schema}
    path = tmp_path / "bidi.json"
    path.write_text(json.dumps({"server_name": server, "tools": [tool]}))
    result = lint_file(path, "--json")
    assert result.returncode == 1, result.stderr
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


def test_lint_help_names_fail_on_and_its_choices():
    result = run(script(), "lint", "--help")
    assert result.returncode == 0, result.stderr
    rows = [
        line
        for line in result.stdout.splitlines()
        if line.strip().lstrip("│| ").startswith("--fail-on")
    ]
    assert rows, f"no --fail-on option row in the help:\n{result.stdout}"
    row = rows[0]
    assert "critical" in row
    assert "warning" in row
    assert "[default: critical]" in result.stdout


def test_lint_fail_on_warning_exits_1_through_the_console_script(tmp_path):
    path = warnings_only_file(tmp_path)
    result = lint_file(path, "--fail-on", "warning")
    assert result.returncode == 1, result.stderr
    assert result.stderr == ""
    assert result.stdout == lint_file(path).stdout


def test_lint_fail_on_invalid_value_exits_2_through_the_console_script(tmp_path):
    result = lint_file(warnings_only_file(tmp_path), "--fail-on", "info")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "--fail-on" in result.stderr
