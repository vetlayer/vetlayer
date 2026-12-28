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
