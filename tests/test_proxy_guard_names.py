"""The guard's rule for names outside printable ASCII, through the real command: which calls the
upstream receives, byte for byte, when `vetlayer proxy` reads a `[guard]` table.

The upstream writes down every byte it is sent and answers each request. The same calls without a
table are in `test_proxy_stdio.py`. What the recording and the report say of a refused one is
read here too, through the commands."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from guard_proxy_support import (
    SHOP_UPSTREAM,
    call,
    held_token,
    line,
    ping,
    refusal_line,
    stub_line,
)
from proxy_support import WAIT, assert_dead, read_line, read_pid, running_proxy

from vetlayer.guard import serialise
from vetlayer.proxy.stdio import DIAGNOSTICS

DELETE = "\u524a\u9664"  # "delete" in Japanese
STATUS = "\u72b6\u614b"  # "status" in Japanese
ARGS = {"ticket_id": 7}


def spelled(message: dict, as_escapes: bool) -> bytes:
    """One message as a line, its characters outside ASCII as themselves or as escapes. JSON
    has U+0000 as an escape only."""
    return json.dumps(message, ensure_ascii=as_escapes).encode() + b"\n"


def through_the_command(tmp_path: Path, tools: list[str], script) -> bytes:
    """Run `script` with a function that sends one line and reads the next one of the client's
    stream, in a session that guards `tools`. What the upstream received is returned, after
    checking that the proxy ended well and said nothing."""
    directory, received, pid_file = tmp_path / "d", tmp_path / "received", tmp_path / "pid"
    directory.mkdir()
    names = json.dumps(tools, ensure_ascii=False)
    (directory / "config.toml").write_text(f"[guard]\ntools = {names}\n", encoding="utf-8")
    command = shlex.join([sys.executable, str(SHOP_UPSTREAM), str(received)])
    with running_proxy(command, directory, pid_file) as proc:

        def ask(data: bytes) -> bytes:
            os.write(proc.stdin.fileno(), data)
            return read_line(proc.stdout)

        assert ask(line(ping(100))) == stub_line(100, "ping")
        script(ask)
        assert ask(line(ping(101))) == stub_line(101, "ping")
        proc.stdin.close()
        assert proc.wait(timeout=WAIT) == 0
        assert proc.stdout.read() == b"" and proc.stderr.read() == b""
    assert_dead(read_pid(pid_file))
    log = received.read_bytes()
    first, last = line(ping(100)), line(ping(101))
    assert log.startswith(first) and log.endswith(last)
    return log[len(first) : -len(last)]


@pytest.mark.parametrize(
    ("name", "as_escapes"),
    [
        pytest.param("delete_ticket\u0436", False, id="a guarded name and a letter"),
        pytest.param("delete_ticket\u0436", True, id="a guarded name and a letter, as an escape"),
        pytest.param(DELETE, False, id="another script"),
        pytest.param(DELETE, True, id="another script, as escapes"),
        pytest.param("delete_ticket\u0000", True, id="a guarded name and U+0000"),
        pytest.param("get_tickets\u0000", True, id="an unguarded name and U+0000"),
    ],
)
def test_a_call_of_an_unguarded_tool_outside_printable_ascii_is_refused_and_not_forwarded(
    tmp_path, name, as_escapes
):
    def script(ask) -> None:
        assert ask(spelled(call(name, ARGS, 1), as_escapes)) == refusal_line(1, "lookalike")

    assert through_the_command(tmp_path, ["delete_ticket"], script) == b""


@pytest.mark.parametrize("as_escapes", [False, True], ids=["as themselves", "as escapes"])
def test_a_tool_outside_printable_ascii_that_is_guarded_by_its_name_is_held_and_run_once(
    tmp_path, as_escapes
):
    tokens = []

    def script(ask) -> None:
        token = held_token(ask(spelled(call(DELETE, ARGS, 1), as_escapes)), 1)
        tokens.append(token.encode())
        confirming = spelled(call(DELETE, {**ARGS, "confirm_token": token}, 2), as_escapes)
        assert ask(confirming) == stub_line(2, "tools/call")
        assert ask(confirming) == refusal_line(2, "used")

    received = through_the_command(tmp_path, ["delete_ticket", DELETE], script)
    (token,) = tokens
    leaked = token in received
    assert not leaked  # before the comparison, so that no failure shows the token
    assert received == serialise(call(DELETE, ARGS, 2))


@pytest.mark.parametrize("as_escapes", [False, True], ids=["as themselves", "as escapes"])
def test_a_call_of_an_unguarded_tool_with_an_argument_name_in_japanese_is_relayed_as_it_is(
    tmp_path, as_escapes
):
    data = spelled(call("get_tickets", {STATUS: "open"}, 1), as_escapes)
    assert (STATUS.encode() in data) is not as_escapes

    def script(ask) -> None:
        assert ask(data) == stub_line(1, "tools/call")

    assert through_the_command(tmp_path, ["delete_ticket"], script) == data


def test_a_call_refused_for_its_name_is_recorded_and_reported_without_the_name(tmp_path):
    """The recording has each such call as refused, cause `lookalike`, under the marker of a tool
    it does not name, also when the server lists the tool: the recorder writes no name outside
    printable ASCII. Section 9 of the report counts them and says what the cause means."""
    directory, received = tmp_path / "d", tmp_path / "received"
    directory.mkdir()
    (directory / "config.toml").write_text('[guard]\ntools = ["delete_ticket"]\n')
    names = ["get_tickets", DELETE]
    tools = [{"name": name, "inputSchema": {"type": "object"}} for name in names]
    answers = tmp_path / "answers.json"
    listed = json.dumps({"jsonrpc": "2.0", "id": 9, "result": {"tools": tools}})
    answers.write_text(json.dumps({"9": listed}))
    argv = [sys.executable, str(SHOP_UPSTREAM), str(received), str(answers)]
    unlisted = "get_tickets\u0436"
    listing = line({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
    with running_proxy(shlex.join(argv), directory, tmp_path / "pid") as proc:
        os.write(proc.stdin.fileno(), listing)
        assert json.loads(read_line(proc.stdout))["id"] == 9
        said = DIAGNOSTICS["guarded_not_listed"].encode() + b"\n"  # the guarded one is not in it
        for request_id, name in ((1, DELETE), (2, unlisted)):
            os.write(proc.stdin.fileno(), spelled(call(name, ARGS, request_id), False))
            assert read_line(proc.stdout) == refusal_line(request_id, "lookalike")
        proc.stdin.close()
        assert proc.wait(timeout=WAIT) == 0
        assert proc.stdout.read() == b"" and proc.stderr.read() == said
    assert received.read_bytes() == listing

    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines()]
    calls = [event for event in events if event.get("method") == "tools/call"]
    assert [(event["kind"], event["from"], event["id"], event["tool"]) for event in calls] == [
        ("request", "client", 1, "<unlisted>"),
        ("response", "proxy", 1, "<unlisted>"),
        ("request", "client", 2, "<unlisted>"),
        ("response", "proxy", 2, "<unlisted>"),
    ]
    decided = [(event["guard"], event["cause"]) for event in calls if event["kind"] == "request"]
    assert decided == [("refused", "lookalike")] * 2
    for name in (DELETE, unlisted):
        for spelling in (name.encode(), json.dumps(name)[1:-1].encode()):
            assert spelling not in path.read_bytes()

    def report(*options: str) -> str:
        argv = [sys.executable, "-m", "vetlayer", "report", "--dir", str(directory), *options]
        done = subprocess.run(argv, capture_output=True, timeout=WAIT, check=True)
        assert done.stderr == b""
        return done.stdout.decode()

    found = json.loads(report("--json"))["guard"]
    assert (found["held"], found["confirmed"], found["refused"]) == (0, 0, 2)
    assert found["tools"] == [{"tool": "<unlisted>", "held": 0, "confirmed": 0, "refused": 2}]
    assert found["refused_by_cause"] == [{"cause": "lookalike", "calls": 2}]
    text = report()
    section = " ".join(text[text.index("9. The guard") :].split())
    assert "Calls refused: 2" in section
    assert "or with a character that may be read in more than one way" in section
