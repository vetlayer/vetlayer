"""`vetlayer proxy --stdio`: what a client sees, what is recorded, how a session ends."""

import json
import os
import shlex
import signal
import subprocess
import sys

import anyio
import pytest
from mcp import Client, StdioServerParameters
from proxy_support import (
    BIKESHOP,
    WAIT,
    assert_dead,
    proxy_argv,
    read_all,
    read_line,
    read_pid,
    run_direct,
    run_proxy,
    running_proxy,
    upstream_command,
    wait_until,
)
from test_cli import plain_env

COMMENT = "zq-comment-5521-distinct"
STATUS = "zq-status-8812-distinct"
NAME = "zq-no-such-tool-3307"


async def scripted_session(params: StdioServerParameters) -> dict:
    """Initialize, list, read, write, a failing call and a call to an unknown tool."""
    out: dict = {}
    with anyio.fail_after(60):
        async with Client(params, mode="auto") as client:
            await _script(client, out)
    return out


async def _script(client: Client, out: dict) -> None:
    out["server"] = client.server_info.name if client.server_info else None
    out["protocol"] = client.protocol_version
    listing = await client.list_tools()
    out["tools"] = [t.model_dump(mode="json", by_alias=True) for t in listing.tools]
    calls = [
        ("read", "get_tickets", {"status": STATUS}),
        ("write", "post_ticket_comments", {"ticket_id": 1, "comment": COMMENT}),
        ("error", "get_ticket_by_id", {"ticket_id": 987654}),
        ("unknown", NAME, {"x": 1}),
    ]
    for label, name, arguments in calls:
        result = await client.call_tool(name, arguments)
        out[label] = ([block.model_dump(mode="json") for block in result.content], result.is_error)


def bikeshop_params() -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=[str(BIKESHOP)], env=dict(os.environ))


def proxied_params(directory) -> StdioServerParameters:
    command = shlex.join([sys.executable, str(BIKESHOP)])
    return StdioServerParameters(
        command=sys.executable, args=proxy_argv(command, directory)[1:], env=dict(os.environ)
    )


@pytest.fixture(scope="module")
def direct_session():
    return anyio.run(scripted_session, bikeshop_params())


@pytest.fixture(scope="module")
def proxied_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("proxied")


@pytest.fixture(scope="module")
def proxied_session(proxied_dir):
    return anyio.run(scripted_session, proxied_params(proxied_dir))


def test_a_client_sees_the_same_results_with_and_without_the_proxy(direct_session, proxied_session):
    assert proxied_session == direct_session
    assert direct_session["error"][1] is True
    assert direct_session["unknown"][1] is True
    assert len(direct_session["tools"]) == 9


def test_the_session_is_recorded_without_any_argument_value(proxied_dir, proxied_session):
    files = list((proxied_dir / "sessions").glob("*.jsonl"))
    assert len(files) == 1
    raw = files[0].read_bytes()
    events = [json.loads(line) for line in raw.splitlines()]
    kinds = [event["kind"] for event in events]
    assert kinds[0] == "session_start"
    assert kinds[-1] == "session_end"
    assert "tools" in kinds
    assert kinds.count("request") >= 4
    assert kinds.count("response") >= 4
    for value in (COMMENT, STATUS, NAME):
        assert value.encode() not in raw


# Byte exactness

CASES = {
    "json line": b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
    "not json": b"this is not json\n",
    "invalid utf-8": b"\xff\xfe\x80 bad \xc3\x28\n",
    "huge line": b'{"jsonrpc":"2.0","x":"' + b"a" * (5 * 1024 * 1024) + b'"}\n',
    "no trailing newline": b'{"jsonrpc":"2.0","id":2,"method":"ping"}',
    "crlf": b'{"jsonrpc":"2.0","id":3,"method":"ping"}\r\n{"a":1}\r\n',
    "blank and nul": b"\n\n\x00\x00\n\r\n",
}


@pytest.mark.parametrize("name", list(CASES))
def test_b_bytes_come_back_exactly_as_from_the_upstream(name, tmp_path):
    data = CASES[name]
    direct = run_direct("echo", data)
    proxied = run_proxy(upstream_command("echo"), tmp_path, data)
    assert direct.stdout == data
    assert proxied.stdout == data
    assert proxied.returncode == 0


def test_b_all_cases_in_one_stream(tmp_path):
    data = b"".join(CASES.values())
    assert run_proxy(upstream_command("echo"), tmp_path, data).stdout == data


@pytest.mark.parametrize("settings", [None, "[record]\nkeep = []\n"], ids=["no file", "no table"])
def test_b_without_a_guard_a_call_of_any_tool_name_is_relayed_as_it_is(settings, tmp_path):
    """A `[guard]` table is what makes a tool name outside printable ASCII a refusal. Without
    one the upstream gets the bytes of the client and the client those of the upstream, whether
    the name is written as itself or as escapes."""
    directory = tmp_path / "proxy"
    directory.mkdir(mode=0o700)
    if settings is not None:
        (directory / "config.toml").write_text(settings)
    calls, answers = b"", b""
    number = 0
    for name in ("\u524a\u9664", "delete_ticket\u0436", "delete_ticket\u0000"):
        for as_escapes in (False, True):
            for separators in ((", ", ": "), (",", ":")):
                number += 1
                params = {"name": name, "arguments": {"ticket_id": number}}
                call = {"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": params}
                shown = {"content": [{"type": "text", "text": "done"}], "tool": {"name": name}}
                answer = {"jsonrpc": "2.0", "id": number, "result": shown}
                written = [
                    json.dumps(message, ensure_ascii=as_escapes, separators=separators)
                    for message in (call, answer)
                ]
                calls += written[0].encode() + b"\n"
                answers += written[1].encode() + b"\n"
    assert number == 12
    assert "\u524a".encode() in calls and b"\\u524a" in calls and b"\\u0000" in calls
    (tmp_path / "answers").write_bytes(answers)
    env = {
        "PROXY_ANSWERS": str(tmp_path / "answers"),
        "PROXY_RECEIVED": str(tmp_path / "received"),
    }
    proxied = run_proxy(upstream_command("records"), directory, calls, env=env)
    assert (tmp_path / "received").read_bytes() == calls
    assert proxied.stdout == answers
    assert proxied.stderr == b"" and proxied.returncode == 0


def test_c_upstream_stderr_passes_through_and_nothing_is_added(tmp_path):
    proxied = run_proxy(upstream_command("stderr"), tmp_path, b"x\n")
    assert proxied.stderr == b"upstream stderr marker 7f3a\n"
    assert proxied.stdout == b"x\n"


def test_g_stdout_holds_only_upstream_bytes(tmp_path):
    proxied = run_proxy(upstream_command("silent"), tmp_path, b"hello\n")
    assert proxied.stdout == b""
    assert proxied.stderr == b""
    assert proxied.returncode == 0


# Endings


def test_d_client_eof_ends_the_session_with_the_child_exit_code(tmp_path):
    pid_file = tmp_path / "pid"
    proxied = run_proxy(upstream_command("echo"), tmp_path / "d", b"x\n", pid_file=pid_file)
    assert proxied.returncode == 0
    assert_dead(read_pid(pid_file))


def test_d_child_exits_by_itself_while_the_client_is_connected(tmp_path):
    pid_file = tmp_path / "pid"
    with running_proxy(upstream_command("exit3"), tmp_path / "d", pid_file) as proc:
        assert read_all(proc.stdout) == b"bye\n"
        assert proc.wait(timeout=WAIT) == 3
        assert read_all(proc.stderr) == b""
    assert_dead(read_pid(pid_file))


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_d_a_signal_ends_the_child_and_exits_128_plus_the_signal(sig, tmp_path):
    pid_file = tmp_path / "pid"
    with running_proxy(upstream_command("sleeper"), tmp_path / "d", pid_file) as proc:
        assert read_line(proc.stdout) == b"ready\n"
        proc.send_signal(sig)
        assert proc.wait(timeout=WAIT) == 128 + sig
        assert b"Traceback" not in read_all(proc.stderr)
    assert_dead(read_pid(pid_file))


def test_d_a_child_that_ignores_sigterm_is_killed(tmp_path):
    pid_file = tmp_path / "pid"
    with running_proxy(upstream_command("stubborn"), tmp_path / "d", pid_file) as proc:
        assert read_line(proc.stdout) == b"ready\n"
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=WAIT) == 128 + signal.SIGTERM
    assert_dead(read_pid(pid_file))


def test_d_a_client_that_stops_reading_ends_the_session_quietly(tmp_path):
    pid_file = tmp_path / "pid"
    with running_proxy(upstream_command("chatty"), tmp_path / "d", pid_file) as proc:
        assert read_line(proc.stdout).startswith(b"{")
        proc.stdout.close()
        assert proc.wait(timeout=WAIT) == 0
        assert b"Traceback" not in read_all(proc.stderr)
    assert_dead(read_pid(pid_file))


def test_d_a_program_that_does_not_exist_exits_127(tmp_path):
    proxied = run_proxy("/nonexistent/vl-prog-zq --flag", tmp_path / "d")
    assert proxied.returncode == 127
    assert proxied.stdout == b""
    assert proxied.stderr == b"vetlayer proxy: the upstream command was not found.\n"
    assert list((tmp_path / "d").rglob("*.jsonl")) == []


def test_d_a_file_that_cannot_be_executed_exits_126(tmp_path):
    script = tmp_path / "plain.txt"
    script.write_text("not a program\n")
    script.chmod(0o644)
    proxied = run_proxy(str(script), tmp_path / "d")
    assert proxied.returncode == 126
    assert proxied.stdout == b""
    assert proxied.stderr == b"vetlayer proxy: the upstream command could not be run.\n"
    assert list((tmp_path / "d").rglob("*.jsonl")) == []


# A session that cannot be recorded still relays

OFF = b"vetlayer proxy: recording is off: the session directory cannot be used.\n"


def test_f_a_session_directory_that_is_a_file(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file")
    data = CASES["json line"] + CASES["not json"] + CASES["huge line"]
    proxied = run_proxy(upstream_command("echo"), blocker, data)
    assert proxied.stdout == data
    assert proxied.returncode == 0
    assert proxied.stderr in (b"", OFF)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write to a read-only directory")
def test_f_a_read_only_session_directory(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        data = CASES["json line"] + CASES["crlf"]
        proxied = run_proxy(upstream_command("echo"), locked, data)
    finally:
        locked.chmod(0o700)
    assert proxied.stdout == data
    assert proxied.returncode == 0
    assert proxied.stderr in (b"", OFF)


def test_f_a_client_gets_the_same_results_when_recording_is_off(tmp_path, direct_session):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file")
    assert anyio.run(scripted_session, proxied_params(blocker)) == direct_session


# The command is never echoed

SECRET = "zqsecretword9917"


@pytest.mark.parametrize(
    ("command", "code"),
    [
        (f"{SECRET}=1 python server.py", 2),
        (f"https://{SECRET}@example.com/mcp", 2),
        (f"--{SECRET} python", 2),
        (f"python 'unterminated {SECRET}", 2),
        ("", 2),
        (f"/nonexistent/{SECRET} --token {SECRET}", 127),
    ],
)
def test_h_the_command_is_never_echoed(command, code, tmp_path):
    proxied = run_proxy(command, tmp_path / "d")
    assert proxied.returncode == code
    assert proxied.stdout == b""
    assert SECRET.encode() not in proxied.stderr
    assert proxied.stderr.startswith(b"vetlayer proxy: ")
    assert b"Traceback" not in proxied.stderr


# The command is hidden


def vetlayer(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "vetlayer", *args],
        capture_output=True,
        text=True,
        timeout=WAIT,
        env=plain_env(),
    )


def test_i_proxy_is_not_listed_but_has_help():
    listing = vetlayer("--help")
    assert listing.returncode == 0
    assert "proxy" not in listing.stdout
    assert "lint" in listing.stdout
    helped = vetlayer("proxy", "--help")
    assert helped.returncode == 0
    assert "--stdio" in helped.stdout
    assert "--dir" in helped.stdout


def test_the_stdio_option_is_required():
    refused = vetlayer("proxy")
    assert refused.returncode == 2
    assert "--stdio" in refused.stderr


def test_wait_until_is_bounded():
    with pytest.raises(AssertionError):
        wait_until(lambda: False, timeout=0.05)
