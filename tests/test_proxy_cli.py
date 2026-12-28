"""The `proxy` command's own refusals: what it accepts, and that it never echoes argv."""

import json
import os
import shlex
import subprocess
import sys

import pytest
from guard_proxy_support import SHOP_UPSTREAM
from proxy_support import UPSTREAM, WAIT, kill_pid_file, proxy_argv
from test_cli import plain_env
from typer.testing import CliRunner

from vetlayer.cli import app

SECRET = "zq-planted-word-7"
USAGE = (
    "vetlayer proxy: give the upstream command with --stdio, once, as one word; "
    "--dir may be given once; --require-guard may be added; nothing else is accepted.\n"
)
CLOSED = "vetlayer proxy: standard input and standard output must be open.\n"
NOT_POSIX = "vetlayer proxy: this command needs a POSIX system.\n"


def proxy(*args: str, shell: str = "") -> subprocess.CompletedProcess[bytes]:
    """Run `vetlayer proxy ARGS` with stdin from /dev/null; `shell` adds redirections."""
    quoted = " ".join(["'" + a.replace("'", "'\\''") + "'" for a in args])
    return subprocess.run(
        f"'{sys.executable}' -m vetlayer proxy {quoted} {shell or '</dev/null'}",
        shell=True,
        capture_output=True,
        timeout=WAIT,
        env=plain_env(),
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--stdio", "server", SECRET],
        ["--stdio", "server", f"--{SECRET}"],
        ["--stdio", "server", f"--{SECRET}=1"],
        [f"--{SECRET}", "--stdio", "server"],
        ["--stdio", "server", "--stdio", f"other {SECRET}"],
        ["--stdio", "server", "--dir", "a", "--dir", f"b-{SECRET}"],
        ["--stdio", f"server {SECRET}", "extra"],
        [SECRET],
    ],
)
def test_extra_unknown_and_repeated_words_are_refused_without_echo(args):
    refused = proxy(*args)
    assert refused.returncode == 2
    assert refused.stdout == b""
    assert refused.stderr.decode() == USAGE


def test_a_missing_or_valueless_stdio_names_no_argv_word():
    for args in ([], ["--stdio"], ["--dir", SECRET]):
        refused = proxy(*args)
        assert refused.returncode == 2
        assert SECRET.encode() not in refused.stderr + refused.stdout


@pytest.mark.parametrize("directory", [f"/dev/null/{SECRET}", ""])
def test_a_bad_dir_is_never_echoed(directory):
    ran = proxy("--stdio", f"{sys.executable} {UPSTREAM} silent", "--dir", directory)
    assert SECRET.encode() not in ran.stderr + ran.stdout
    assert ran.stdout == b""
    assert b"Traceback" not in ran.stderr


def test_help_still_works():
    helped = proxy("--help")
    assert helped.returncode == 0
    assert b"--stdio" in helped.stdout


def test_stdin_closed_is_refused_with_one_sentence():
    refused = proxy("--stdio", f"{sys.executable} {UPSTREAM} silent", shell="<&-")
    assert refused.returncode == 2
    assert refused.stderr.decode() == CLOSED
    assert refused.stdout == b""


def test_stdout_closed_is_refused_with_one_sentence():
    refused = proxy("--stdio", f"{sys.executable} {UPSTREAM} silent", shell="</dev/null >&-")
    assert refused.returncode == 2
    assert refused.stderr.decode() == CLOSED


def test_a_system_that_is_not_posix_is_refused_at_once(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    result = CliRunner().invoke(app, ["proxy", "--stdio", "server"])
    assert result.exit_code == 2
    assert result.output == NOT_POSIX


def test_importing_the_cli_needs_nothing_posix_only():
    code = "import signal, select\ndel signal.SIGHUP\ndel select.poll\nimport vetlayer.cli\n"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=WAIT)
    assert done.returncode == 0, done.stderr


def test_an_interrupt_before_the_relay_exits_130_without_output(monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("vetlayer.proxy.stdio.relay_stdio", interrupted)
    result = CliRunner().invoke(app, ["proxy", "--stdio", f"{sys.executable} {UPSTREAM} echo"])
    assert result.exit_code == 130
    assert result.output == ""


# A stderr that nobody can read any more

LIST = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
TOOLS = '{"jsonrpc":"2.0","id":1,"result":{"tools":[]}}'
REPEATED_KEY = b'{"jsonrpc":"2.0","id":1,"id":1,"method":"ping"}\n'
GUARD = '[guard]\ntools = ["delete_ticket"]\n'


@pytest.mark.parametrize(
    ("config", "extra", "sent", "answered", "code"),
    [
        pytest.param(GUARD, [], LIST, TOOLS + "\n", 0, id="a name that is not listed"),
        pytest.param(GUARD, [], REPEATED_KEY, "", 0, id="a line that is dropped"),
        pytest.param("", ["extra"], b"", "", 2, id="refused for its words"),
        pytest.param("[guard\n", [], b"", "", 2, id="refused for its config"),
        pytest.param("", ["--stdio", "'"], b"", "", 2, id="refused for its command"),
    ],
)
def test_a_sentence_that_cannot_be_written_does_not_change_the_exit_code(
    tmp_path, config, extra, sent, answered, code
):
    directory = tmp_path / "d"
    directory.mkdir()
    (directory / "config.toml").write_text(config)
    (tmp_path / "answers.json").write_text(json.dumps({"1": TOOLS}))
    server = [sys.executable, SHOP_UPSTREAM, tmp_path / "log", tmp_path / "answers.json"]
    argv = proxy_argv(shlex.join(map(str, server)), directory)
    if "--stdio" in extra:
        argv[argv.index("--stdio") + 1] = extra[1]
        extra = []
    source, sink = os.pipe()
    os.close(source)
    try:
        done = subprocess.run(
            [*argv, *extra],
            input=sent,
            stdout=subprocess.PIPE,
            stderr=sink,
            timeout=WAIT,
            env={**plain_env(), "PROXY_PID_FILE": str(tmp_path / "pid")},
        )
    finally:
        os.close(sink)
        kill_pid_file(tmp_path / "pid")
    assert (done.returncode, done.stdout.decode()) == (code, answered)


# A descriptor that is closed when the proxy starts, and that a file opened later takes over, as an
# import can open one. `sitecustomize` runs after the interpreter has looked at 0, 1 and 2 and
# before `vetlayer` is imported; this one opens the file `TAKES` names, which gets the lowest
# number that is free, and appends that number to `<file>.numbers`. It takes the variable out of
# the environment, so that the server the proxy starts opens nothing. With `PASS_ON` set it opens
# nothing and leaves `TAKES` to its children: the nested pytest passes it on to the proxies its
# tests start.

TAKES = "VETLAYER_TEST_FILE_TAKES_A_DESCRIPTOR"
PASS_ON = "VETLAYER_TEST_FILE_TAKES_A_DESCRIPTOR_IN_CHILDREN"
SITECUSTOMIZE = f"""import os

if os.environ.pop({PASS_ON!r}, None) is None and {TAKES!r} in os.environ:
    path = os.environ.pop({TAKES!r})
    number = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    with open(path + ".numbers", "a") as numbers:
        numbers.write(f"{{number}}\\n")
"""
LINE = b'{"jsonrpc":"2.0","method":"notifications/x"}\n'


def taken_environment(tmp_path) -> dict[str, str]:
    """The environment in which a file opened at start takes the first closed descriptor."""
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    return {**plain_env(), "PYTHONPATH": str(site), TAKES: str(tmp_path / "taken")}


def numbers_taken(tmp_path) -> list[int]:
    """The descriptor numbers the file got, one for each process that opened it."""
    numbers = tmp_path / "taken.numbers"
    return [int(line) for line in numbers.read_text().split()] if numbers.exists() else []


def proxy_with_a_descriptor_taken(tmp_path, shell: str):
    """`vetlayer proxy` with an echoing server in `tmp_path/d`; `shell` closes a stream."""
    pid = tmp_path / "upstream.pid"
    server = shlex.join([sys.executable, str(UPSTREAM), "echo"])
    command = f"{shlex.join(proxy_argv(server, tmp_path / 'd'))} {shell}"
    try:
        done = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            timeout=WAIT,
            env={**taken_environment(tmp_path), "PROXY_PID_FILE": str(pid)},
        )
    finally:
        kill_pid_file(pid)
    return done, pid.exists()


def test_a_closed_stdin_taken_by_a_file_opened_at_start_is_still_refused(tmp_path):
    done, started = proxy_with_a_descriptor_taken(tmp_path, "<&-")
    assert numbers_taken(tmp_path) == [0]
    assert not started, "the server was started and the proxy read a file as its client"
    assert (done.returncode, done.stdout, done.stderr.decode()) == (2, b"", CLOSED)
    assert not (tmp_path / "d").exists()


def test_a_closed_stdout_taken_by_a_file_opened_at_start_is_still_refused(tmp_path):
    data = tmp_path / "client"
    data.write_bytes(LINE)
    done, started = proxy_with_a_descriptor_taken(tmp_path, f"<'{data}' >&-")
    assert numbers_taken(tmp_path) == [1]
    assert (tmp_path / "taken").read_bytes() == b"", "the server's answer went into the file"
    assert not started
    assert (done.returncode, done.stderr.decode()) == (2, CLOSED)
    assert not (tmp_path / "d").exists()


def test_the_closed_stream_tests_hold_where_a_file_opened_at_start_takes_the_descriptor(tmp_path):
    tests = [
        "tests/test_proxy_cli.py::test_stdin_closed_is_refused_with_one_sentence",
        "tests/test_proxy_cli.py::test_stdout_closed_is_refused_with_one_sentence",
        "tests/test_proxy_config.py::test_streams_that_are_closed_are_still_refused_with_a_good_config",
        "tests/test_proxy_guard_config.py::test_with_a_guard_table_the_streams_must_be_open_too",
        "tests/test_proxy_require_guard.py::"
        "test_a_guard_that_is_missing_is_refused_before_the_streams_are_checked",
    ]
    root = UPSTREAM.parents[3]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-p", "no:cacheprovider", *tests],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=WAIT,
        env={**taken_environment(tmp_path), PASS_ON: "1"},
    )
    assert done.returncode == 0, done.stdout.decode()[-2000:]
    assert b"6 passed" in done.stdout
    # One proxy for each case; only the one that closes stdout has its stdout taken.
    assert sorted(numbers_taken(tmp_path)) == [0, 0, 0, 0, 0, 1]


def test_the_in_process_tests_of_the_command_hold_when_the_runner_starts_with_stdin_closed():
    tests = [
        "tests/test_proxy_cli.py::test_an_interrupt_before_the_relay_exits_130_without_output",
        "tests/test_proxy_cli.py::test_a_stream_closed_after_start_is_refused_before_the_relay_is_called",
        "tests/test_proxy_require_guard.py::"
        "test_the_relay_gets_the_same_arguments_with_and_without_the_option",
    ]
    pytest_command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:xdist",
        "-p",
        "no:cacheprovider",
    ]
    done = subprocess.run(
        f"{shlex.join([*pytest_command, *tests])} <&-",
        shell=True,
        cwd=UPSTREAM.parents[3],
        capture_output=True,
        timeout=WAIT,
        env=plain_env(),
    )
    assert done.returncode == 0, done.stdout.decode()[-2000:]
    assert b"5 passed" in done.stdout


@pytest.mark.parametrize("closed", [0, 1])
def test_a_stream_closed_after_start_is_refused_before_the_relay_is_called(
    tmp_path, monkeypatch, closed
):
    relayed = []
    real = os.fstat

    def fstat(descriptor):
        if descriptor == closed:
            raise OSError(9, "closed")
        return real(descriptor)

    # The interpreter found both streams open, so the refusal comes from the descriptor alone.
    assert sys.__stdin__ is not None and sys.__stdout__ is not None
    monkeypatch.setattr("vetlayer.proxy.stdio.relay_stdio", lambda *a, **k: relayed.append(a))
    monkeypatch.setattr(os, "fstat", fstat)
    server = f"{sys.executable} {UPSTREAM} echo"
    result = CliRunner().invoke(app, ["proxy", "--dir", str(tmp_path / "d"), "--stdio", server])
    assert (result.exit_code, result.output, relayed) == (2, CLOSED, [])
    assert not (tmp_path / "d").exists()
