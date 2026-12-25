"""The guard's rule for names outside printable ASCII, through the real command: which calls the
upstream receives, byte for byte, when `vetlayer proxy` reads a `[guard]` table.

The upstream writes down every byte it is sent and answers each request. The same calls without a
table are in `test_proxy_stdio.py`."""

import json
import os
import shlex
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
