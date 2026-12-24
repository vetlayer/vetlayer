"""Reads a tool surface over stdio and validates raw tools/list payloads."""

import json
import shlex
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import anyio
import pytest
from pydantic import ValidationError
from url_servers import GENEROUS_TIMEOUT_S

from vetlayer import surface as surface_module
from vetlayer.surface import (
    Surface,
    SurfaceError,
    _program_label,
    load_file,
    one_line,
)


def load_stdio(command: str, **kwargs) -> Surface:
    """`vetlayer.surface.load_stdio`, with a start-up allowance a loaded machine cannot exceed
    unless a test passes the timeout it is about."""
    kwargs.setdefault("timeout_s", GENEROUS_TIMEOUT_S)
    return surface_module.load_stdio(command, **kwargs)


async def read_stdio(command: str, **kwargs) -> Surface:
    kwargs.setdefault("timeout_s", GENEROUS_TIMEOUT_S)
    return await surface_module.read_stdio(command, **kwargs)


SERVER = Path(__file__).resolve().parent.parent / "examples" / "bikeshop" / "server.py"

BIKESHOP_TOOLS = [
    "get_tickets",
    "list_tickets",
    "get_ticket_by_id",
    "post_tickets",
    "put_ticket_by_id",
    "delete_ticket",
    "get_customers",
    "get_customer_by_id",
    "post_ticket_comments",
]


def command_for(path: Path) -> str:
    return shlex.join([sys.executable, str(path)])


def bikeshop_surface() -> Surface:
    return load_stdio(command_for(SERVER))


def test_bikeshop_surface():
    surface = bikeshop_surface()
    assert surface.server_name == "bikeshop"
    assert surface.protocol_version
    assert [tool.name for tool in surface.tools] == BIKESHOP_TOOLS
    by_name = {tool.name: tool for tool in surface.tools}
    assert by_name["get_tickets"].input_schema["properties"]["options"]["type"] == "object"
    assert by_name["delete_ticket"].description == "Delete ticket."


def test_read_stdio_is_awaitable():
    surface = anyio.run(read_stdio, command_for(SERVER))
    assert len(surface.tools) == 9


def test_wire_shape_validates_directly():
    surface = Surface.model_validate(
        {
            "tools": [
                {"name": "a", "inputSchema": {"type": "object"}},
                {
                    "name": "b",
                    "description": None,
                    "inputSchema": {"type": "object"},
                    "outputSchema": {"type": "object"},
                    "annotations": {"readOnlyHint": True},
                    "somethingNew": 1,
                },
            ]
        }
    )
    a, b = surface.tools
    assert (a.name, b.name) == ("a", "b")
    assert a.description == "" and b.description == ""
    assert a.input_schema == {"type": "object"}
    assert a.output_schema is None and a.annotations is None
    assert b.output_schema == {"type": "object"}
    assert b.annotations == {"readOnlyHint": True}
    assert not hasattr(b, "somethingNew") and not hasattr(b, "something_new")


def test_python_field_names_are_accepted_too():
    surface = Surface.model_validate({"tools": [{"name": "a", "input_schema": {"type": "object"}}]})
    assert surface.tools[0].input_schema == {"type": "object"}


@pytest.mark.parametrize(
    "tool",
    [{"inputSchema": {"type": "object"}}, {"name": "a"}],
    ids=["no-name", "no-input-schema"],
)
def test_tool_missing_required_field_is_a_validation_error(tool):
    with pytest.raises(ValidationError):
        Surface.model_validate({"tools": [tool]})


def test_round_trip_through_wire_names():
    surface = bikeshop_surface()
    dumped = surface.model_dump(by_alias=True)
    assert "inputSchema" in dumped["tools"][0]
    assert Surface.model_validate(dumped) == surface


def assert_one_line_with_advice(message: str):
    assert message and "\n" not in message
    assert any(word in message.lower() for word in ("check", "run", "pass", "raise", "try"))


def raises_surface_error(command: str, *, chained: bool = True, **kwargs) -> str:
    with pytest.raises(SurfaceError) as excinfo:
        load_stdio(command, **kwargs)
    assert type(excinfo.value) is SurfaceError
    if chained:
        assert excinfo.value.__cause__ is not None
    assert_one_line_with_advice(str(excinfo.value))
    return str(excinfo.value)


@pytest.mark.parametrize("command", ["", "   "])
def test_empty_command(command):
    raises_surface_error(command, chained=False)


SECRET = "not-a-real-value-12345"
ASSIGNMENT = f"VETLAYER_TEST_SETTING={SECRET}"
OPTION_MESSAGE = (
    "The server command must start with the program to run, not an assignment or an option; "
    "set variables in your environment first, then pass only the command."
)
URL_MESSAGE = (
    "The server command looks like a URL; --stdio takes the command that starts a stdio server. "
    "To read a server over HTTP, use --url."
)

# (first word, message, fragments of the word that must not appear anywhere)
REJECTED_FIRST_WORDS = [
    (ASSIGNMENT, OPTION_MESSAGE, [SECRET, "VETLAYER_TEST_SETTING"]),
    (f"VETLAYER_TEST_SETTING+={SECRET}", OPTION_MESSAGE, [SECRET, "VETLAYER_TEST_SETTING"]),
    (f"--setting={SECRET}", OPTION_MESSAGE, [SECRET, "--setting", "setting"]),
    ("-x", OPTION_MESSAGE, ["-x"]),
    (
        f"https://someone:{SECRET}@example.com/mcp",
        URL_MESSAGE,
        [SECRET, "someone", "example.com", "https"],
    ),
]
REJECTED_IDS = ["assignment", "append-assignment", "long-option", "short-option", "url"]


def assert_word_not_echoed(excinfo, message, fragments):
    exc = excinfo.value
    texts = [str(exc), repr(exc.__cause__), str(exc.__context__), repr(exc.__context__)]
    for text in texts:
        for fragment in fragments:
            assert fragment not in text
    assert str(exc) == message


@pytest.mark.parametrize(("word", "message", "fragments"), REJECTED_FIRST_WORDS, ids=REJECTED_IDS)
@pytest.mark.parametrize("rest", [["vetlayer-no-such-command-xyz"], [sys.executable, "-c", "pass"]])
def test_unsafe_first_word_is_rejected_without_echo(word, message, fragments, rest):
    with pytest.raises(SurfaceError) as excinfo:
        load_stdio(shlex.join([word, *rest]))
    assert_word_not_echoed(excinfo, message, fragments)


@pytest.mark.parametrize(("word", "message", "fragments"), REJECTED_FIRST_WORDS, ids=REJECTED_IDS)
def test_unsafe_first_word_starts_nothing(tmp_path, word, message, fragments):
    marker = tmp_path / "started"
    code = f"open({str(marker)!r}, 'w').close()"
    with pytest.raises(SurfaceError) as excinfo:
        load_stdio(shlex.join([word, sys.executable, "-c", code]))
    assert_word_not_echoed(excinfo, message, fragments)
    assert not marker.exists()


@pytest.mark.parametrize(
    "word",
    [
        f"vetlayer-no-such-cmd@{SECRET}",
        "vetlayer-no-such?cmd",
        "vetlayer-no-such&cmd",
        "vetlayer:no-such-cmd",
    ],
)
def test_first_word_outside_the_allowlist_is_not_echoed(word):
    message = raises_surface_error(shlex.join([word, "--flag"]))
    assert message.startswith("Could not find the server command;")
    assert word not in message
    assert SECRET not in message


@pytest.mark.parametrize(
    "word",
    [
        "python3",
        "./bin/server",
        "/usr/local/bin/my-server",
        "C:\\tools\\server.exe",
        "/opt/my tools/server",
        "~/bin/my_server+1.2",
    ],
)
def test_program_label_echoes_plain_names_and_paths(word):
    assert _program_label(word) == f"`{word}`"


@pytest.mark.parametrize(
    "word",
    [
        *(f"a{char}b" for char in "@?&=$;|<>'\"()"),
        "a\nb",
        "a\n",
        "",
        "C:",
        "ab:c",
        "a/b:c",
        "x" * 201,
    ],
)
def test_program_label_withholds_everything_else(word):
    assert _program_label(word) == "the server command"


def test_program_label_length_limit_is_inclusive():
    assert _program_label("x" * 200) == f"`{'x' * 200}`"


def test_command_not_found():
    message = raises_surface_error("vetlayer-no-such-command-xyz --flag")
    assert "vetlayer-no-such-command-xyz" in message


def test_server_that_exits_without_speaking_mcp():
    raises_surface_error(shlex.join([sys.executable, "-c", "pass"]))


def test_server_that_never_answers_times_out():
    started = time.monotonic()
    message = raises_surface_error(
        shlex.join([sys.executable, "-c", "import time; time.sleep(60)"]), timeout_s=2
    )
    assert time.monotonic() - started < 15
    assert "within 2s" in message


def test_environment_is_inherited(tmp_path, monkeypatch):
    monkeypatch.setenv("VETLAYER_TEST_MARKER", "marker-value-42")
    script = tmp_path / "env_server.py"
    script.write_text(
        textwrap.dedent(
            """
            import os
            from mcp.server.mcpserver import MCPServer

            mcp = MCPServer("envserver")

            @mcp.tool(description=os.environ.get("VETLAYER_TEST_MARKER", "missing"))
            def probe() -> str:
                return ""

            mcp.run()
            """
        )
    )
    surface = load_stdio(command_for(script))
    assert surface.tools[0].description == "marker-value-42"


def test_pagination_is_followed_to_the_end(tmp_path):
    surface = load_stdio(command_for(write_paging_server(tmp_path, pages=3)))
    assert [tool.name for tool in surface.tools] == ["t0", "t1", "t2", "t3", "t4", "t5"]
    assert surface.server_name == "pager"


def test_a_server_that_never_stops_paginating_is_bounded(tmp_path):
    message = raises_surface_error(
        command_for(write_paging_server(tmp_path, pages=None)),
        chained=False,
        timeout_s=GENEROUS_TIMEOUT_S,
    )
    assert "page" in message.lower()


@pytest.mark.parametrize(
    ("fault", "expected", "forbidden"),
    [
        ("rpc-error", ["-32603", "listing exploded"], ["SECOND-LINE-MARKER"]),
        ("no-schema", ["tools[0].inputSchema"], []),
        ("bad-description", ["tools[0].description"], ["BAD-VALUE-MARKER"]),
    ],
)
def test_tools_list_failure_after_handshake_is_not_a_handshake_failure(
    tmp_path, fault, expected, forbidden
):
    command = command_for(write_paging_server(tmp_path, pages=1, fault=fault))
    message = raises_surface_error(command)
    assert "tools/list" in message
    assert "did not complete the MCP handshake" not in message
    for text in expected:
        assert text in message
    for text in forbidden:
        assert text not in message


def test_rpc_error_text_is_cut_to_one_line_of_200_characters(tmp_path):
    command = command_for(write_paging_server(tmp_path, pages=1, fault="rpc-error-long"))
    message = raises_surface_error(command)
    assert "-32603" in message
    assert "a" * 200 in message
    assert "a" * 201 not in message
    assert "LATE-MARKER" not in message
    assert "SECOND-LINE-MARKER" not in message


def test_rpc_error_text_has_no_control_characters(tmp_path):
    command = command_for(write_paging_server(tmp_path, pages=1, fault="rpc-error-escape"))
    message = raises_surface_error(command)
    assert "-32603" in message
    assert "exploded" in message
    assert "\x1b" not in message
    assert "\r" not in message
    assert len(message.splitlines()) == 1
    assert "SECOND-LINE-MARKER" not in message


def test_one_line_keeps_only_the_first_line():
    assert one_line("first\nsecond\r\nthird") == "first"
    assert one_line("first\x0bsecond") == "first"
    assert one_line("a\u2028b") == "a"
    assert one_line("a\u2029b") == "a"
    assert one_line("a\x85b") == "a"


@pytest.mark.parametrize(
    "char",
    [
        "\x1b",
        "\t",
        "\x00",
        "\x7f",
        "\x9b",
        "\u202e",
        "\u2066",
        "\u061c",
        "\ufeff",
        "\u200b",
    ],
)
def test_one_line_drops_unprintable_characters(char):
    assert one_line(f"ab{char}cd") == "abcd"


def test_one_line_removes_terminal_and_bidi_controls_from_server_text():
    cleaned = one_line("shop\x9b2K\u202eevil")
    assert "\x9b" not in cleaned
    assert "\u202e" not in cleaned


def test_one_line_drops_a_trailing_carriage_return():
    assert one_line("abcd\r") == "abcd"


def test_one_line_drops_the_escape_byte_of_a_sequence():
    assert one_line("shop\x1b[2K") == "shop[2K"


def test_one_line_keeps_non_ascii_letters():
    assert one_line("vélo shop") == "vélo shop"


def test_one_line_applies_the_limit_after_cleaning():
    assert one_line("\x00" * 50 + "a" * 30, limit=20) == "a" * 20
    assert one_line("a" * 300) == "a" * 200
    assert one_line("a" * 200) == "a" * 200


@pytest.mark.parametrize("text", ["", "   ", "\n", "\t\x00 \x1b", "\nsecond"])
def test_one_line_can_be_empty(text):
    assert one_line(text) == ""


def test_invalid_result_names_at_most_three_locations(tmp_path):
    command = command_for(write_paging_server(tmp_path, pages=1, fault="many-invalid"))
    message = raises_surface_error(command)
    assert message.count("tools[") == 3
    assert message.count("; ") == 2 + message.count("; check")
    for marker in (
        "BAD-TITLE-MARKER",
        "BAD-DESCRIPTION-MARKER",
        "BAD-OUTPUT-MARKER",
        "BAD-ANNOTATIONS-MARKER",
    ):
        assert marker not in message


def write_paging_server(directory: Path, pages: int | None, fault: str | None = None) -> Path:
    """A hand-written JSON-RPC server: two tools per page, `pages` pages (None: endless).

    `fault` makes tools/list misbehave after a successful handshake: "rpc-error" answers
    with a two-line JSON-RPC error, "no-schema" returns a tool without inputSchema, and
    "bad-description" returns a tool whose description is not a string, "rpc-error-long"
    answers with a first line over 200 characters plus a second line, and "many-invalid"
    returns one tool with more invalid fields than a message may name, and "rpc-error-escape"
    answers with an escape sequence and a carriage return on the first line.
    """
    script = directory / "paging_server.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import json, sys

            PAGES = {pages!r}
            FAULT = {fault!r}

            def reply(msg_id, result=None, error=None):
                body = {{"jsonrpc": "2.0", "id": msg_id}}
                body.update({{"error": error}} if error else {{"result": result}})
                print(json.dumps(body), flush=True)

            for line in sys.stdin:
                msg = json.loads(line)
                method, msg_id = msg.get("method"), msg.get("id")
                if msg_id is None:
                    continue
                if method == "initialize":
                    reply(msg_id, {{
                        "protocolVersion": msg["params"]["protocolVersion"],
                        "capabilities": {{"tools": {{}}}},
                        "serverInfo": {{"name": "pager", "version": "1"}},
                    }})
                elif method == "tools/list":
                    if FAULT == "rpc-error":
                        reply(msg_id, error={{
                            "code": -32603,
                            "message": "  listing exploded\\nSECOND-LINE-MARKER",
                        }})
                        continue
                    if FAULT == "rpc-error-escape":
                        reply(msg_id, error={{
                            "code": -32603,
                            "message": "listing\\x1b[2K exploded\\r\\nSECOND-LINE-MARKER",
                        }})
                        continue
                    if FAULT == "rpc-error-long":
                        reply(msg_id, error={{
                            "code": -32603,
                            "message": "a" * 220 + "LATE-MARKER\\nSECOND-LINE-MARKER",
                        }})
                        continue
                    if FAULT == "many-invalid":
                        reply(msg_id, {{"tools": [{{
                            "title": ["BAD-TITLE-MARKER"],
                            "description": ["BAD-DESCRIPTION-MARKER"],
                            "outputSchema": "BAD-OUTPUT-MARKER",
                            "annotations": "BAD-ANNOTATIONS-MARKER",
                        }}]}})
                        continue
                    if FAULT == "no-schema":
                        reply(msg_id, {{"tools": [{{"name": "t0"}}]}})
                        continue
                    if FAULT == "bad-description":
                        reply(msg_id, {{"tools": [{{
                            "name": "t0",
                            "inputSchema": {{"type": "object"}},
                            "description": ["BAD-VALUE-MARKER"],
                        }}]}})
                        continue
                    page = int((msg.get("params") or {{}}).get("cursor") or 0)
                    tools = [
                        {{"name": f"t{{2 * page + i}}", "inputSchema": {{"type": "object"}}}}
                        for i in range(2)
                    ]
                    result = {{"tools": tools}}
                    if PAGES is None or page + 1 < PAGES:
                        result["nextCursor"] = str(page + 1)
                    reply(msg_id, result)
                else:
                    reply(msg_id, error={{"code": -32601, "message": "Method not found"}})
            """
        )
    )
    return script


MARKER = "SECRET-MARKER-9137"
TOOL = {"name": "get_bike", "description": "Get a bike.", "inputSchema": {"type": "object"}}


def write_json(tmp_path, payload, name="surface.json"):
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def file_error(path) -> str:
    with pytest.raises(SurfaceError) as info:
        load_file(path)
    message = str(info.value)
    assert "\n" not in message
    assert str(path) not in message
    return message


def test_load_file_bare_tools_list_result(tmp_path):
    surface = load_file(write_json(tmp_path, {"tools": [TOOL]}))
    assert surface.server_name is None
    assert [t.name for t in surface.tools] == ["get_bike"]
    assert surface.tools[0].input_schema == {"type": "object"}


def test_load_file_saved_surface(tmp_path):
    payload = {
        "server_name": "bikeshop",
        "server_version": "1.2",
        "protocol_version": "2025-06-18",
        "tools": [TOOL],
    }
    surface = load_file(write_json(tmp_path, payload))
    assert (surface.server_name, surface.server_version, surface.protocol_version) == (
        "bikeshop",
        "1.2",
        "2025-06-18",
    )


def test_load_file_json_rpc_response(tmp_path):
    payload = {"jsonrpc": "2.0", "id": 3, "result": {"tools": [TOOL]}}
    surface = load_file(write_json(tmp_path, payload))
    assert [t.name for t in surface.tools] == ["get_bike"]


def test_load_file_accepts_a_str_path(tmp_path):
    path = write_json(tmp_path, {"tools": []})
    assert load_file(str(path)).tools == []


def test_load_file_missing(tmp_path):
    message = file_error(tmp_path / "nope.json")
    assert "--file" in message
    assert "find" in message.lower()


def test_load_file_directory(tmp_path):
    message = file_error(tmp_path)
    assert "directory" in message


def test_load_file_not_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(f"{{ {MARKER}", encoding="utf-8")
    message = file_error(path)
    assert "JSON" in message
    assert MARKER not in message


def test_load_file_not_utf8(tmp_path):
    path = tmp_path / "bad.json"
    path.write_bytes(b'{"tools": [], "x": "\xff\xfe"}')
    assert "UTF-8" in file_error(path)


def test_load_file_top_level_not_an_object(tmp_path):
    message = file_error(write_json(tmp_path, [TOOL, MARKER]))
    assert "object" in message
    assert MARKER not in message


@pytest.mark.parametrize(
    "payload",
    [{}, {"result": {}}, {"result": [1]}, {"result": {"other": MARKER}}, {"jsonrpc": "2.0"}],
)
def test_load_file_without_tools(tmp_path, payload):
    message = file_error(write_json(tmp_path, payload))
    assert "tools" in message
    assert MARKER not in message


def test_load_file_tools_not_a_list(tmp_path):
    message = file_error(write_json(tmp_path, {"tools": MARKER}))
    assert "tools" in message
    assert MARKER not in message


@pytest.mark.parametrize(
    ("bad", "location"),
    [
        ({"name": MARKER, "description": MARKER}, "tools[1].inputSchema"),
        ({"inputSchema": {"type": MARKER}}, "tools[1].name"),
    ],
)
def test_load_file_tool_missing_a_field(tmp_path, bad, location):
    message = file_error(write_json(tmp_path, {"tools": [TOOL, bad]}))
    assert location in message
    assert MARKER not in message


def test_load_file_wrong_type_is_named_without_its_value(tmp_path):
    bad = {"name": "x", "inputSchema": MARKER}
    message = file_error(write_json(tmp_path, {"tools": [bad]}))
    assert "tools[0].inputSchema" in message
    assert MARKER not in message


@pytest.mark.parametrize(
    "content",
    [
        '{"tools": [], "x": ' + "1" * 5000 + "}",
        "[" * 100_000 + "]" * 100_000,
    ],
    ids=["huge-integer", "deep-nesting"],
)
def test_load_file_unreadable_extremes_are_surface_errors(tmp_path, content):
    path = tmp_path / "big.json"
    path.write_text(content, encoding="utf-8")
    message = file_error(path)
    assert "too large or too deeply nested" in message
    assert "111" not in message
    assert "[[" not in message


STDIO_NOTIFYING_SERVER = """
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    method, msg_id = message.get("method"), message.get("id")
    if msg_id is None:
        continue
    out = []
    if method == "initialize":
        result = {
            "protocolVersion": message["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "notifier", "version": "1"},
        }
    elif method == "tools/list":
        out.append(
            {
                "jsonrpc": "2.0",
                "method": "notifications/message",
                "params": {"level": "marker-\\x1b[2K-marker", "data": "x"},
            }
        )
        result = {"tools": [{"name": "t0", "inputSchema": {"type": "object"}}]}
    else:
        out.append({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "no"}})
        result = None
    if result is not None:
        out.append({"jsonrpc": "2.0", "id": msg_id, "result": result})
    for item in out:
        sys.stdout.write(json.dumps(item) + "\\n")
    sys.stdout.flush()
"""

STDIO_LOGGING_SCRIPT = """
import sys
from vetlayer.surface import load_stdio
print([tool.name for tool in load_stdio(sys.argv[1], timeout_s=120).tools])
"""


def test_nothing_reaches_stderr_when_a_stdio_server_sends_a_bad_notification(tmp_path):
    # A subprocess, because pytest's own log handlers would hide the logging module's
    # last-resort stderr output. The stub writes nothing to its own stderr.
    script = tmp_path / "notifier.py"
    script.write_text(STDIO_NOTIFYING_SERVER)
    done = subprocess.run(
        [sys.executable, "-c", STDIO_LOGGING_SCRIPT, command_for(script)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert done.stderr == ""
    assert done.stdout == "['t0']\n"
