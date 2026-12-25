"""The scope of the upstream over stdio: the proxy passes on its environment and the command
line it was given, and adds nothing, with the guard on and with it off.

The upstream writes down its command line and its environment. Both are compared with what the
same program writes when the test starts it itself with the same environment, so whatever an
interpreter sets for itself at start is on both sides.
"""

import base64
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from guard_proxy_support import Session, call, config, held_token, line, ping
from proxy_support import WAIT, kill_pid_file
from test_proxy_guard_token import forms

from vetlayer.index import reindex

ENV_UPSTREAM = Path(__file__).resolve().parent / "fixtures" / "proxy" / "env_upstream.py"
MARK_VALUE = "zq-scope-mark-51834-Qx7"
VARIABLE = "ZQ_SCOPE_MARK"
GUARD_TABLE = '[guard]\ntools = ["delete_ticket"]\n'
PING = line(ping(1))
GUARDED_CALL = line(call("delete_ticket", {"ticket_id": 7}, 2))


def command_line(out: Path) -> list[str]:
    return [sys.executable, str(ENV_UPSTREAM), str(out), "--flag", "two words", "", "last=1"]


def started_directly(tmp_path: Path, env: dict[str, str]) -> dict:
    """What the upstream writes down when nothing stands between the test and it."""
    out = tmp_path / "direct.json"
    pid = tmp_path / "direct.pid"
    try:
        subprocess.run(
            command_line(out),
            input=b"",
            capture_output=True,
            env={**env, "PROXY_PID_FILE": str(pid)},
            timeout=WAIT,
            check=True,
        )
    finally:
        kill_pid_file(pid)
    return json.loads(out.read_text(encoding="utf-8"))


def assert_same_scope(seen: dict, direct: dict, out: Path, pid: Path) -> None:
    assert seen["argv"] == command_line(out)
    assert direct["argv"][:2] == seen["argv"][:2] and direct["argv"][3:] == seen["argv"][3:]
    expected = {**direct["env"], "PROXY_PID_FILE": str(pid)}
    assert seen["env"] == expected
    assert seen["env"][VARIABLE] == MARK_VALUE


def assert_mark_nowhere(directory: Path, *streams: bytes) -> None:
    """The marked value of the environment is in no file of the recording directory, the index
    included, and in none of the streams."""
    reindex(directory)
    files = [path for path in directory.rglob("*") if path.is_file()]
    assert {path.suffix for path in files} >= {".jsonl", ".db"}
    for mark in forms(MARK_VALUE):
        for path in files:
            assert mark not in path.read_bytes(), path.name
        for stream in streams:
            assert mark not in stream


@pytest.fixture
def marked_environment(monkeypatch):
    """The marked variable is in the environment of this process; whatever a test leaves
    changed in that environment is put back, so no later test starts from a changed one."""
    monkeypatch.setenv(VARIABLE, MARK_VALUE)
    before = dict(os.environ)
    yield
    # The test runner keeps one variable of its own, which it changes by itself.
    for name in set(os.environ) - set(before) - {"PYTEST_CURRENT_TEST"}:
        del os.environ[name]
    for name, value in before.items():
        if name != "PYTEST_CURRENT_TEST":
            os.environ[name] = value


@pytest.mark.parametrize("guarded", [False, True])
def test_the_relay_gives_the_child_its_environment_and_exactly_the_argv_given(
    tmp_path, marked_environment, capfd, guarded
):
    before = dict(os.environ)
    direct = started_directly(tmp_path, before)
    out = tmp_path / "seen.json"
    guard = config() if guarded else None
    with Session(tmp_path, guard, argv=command_line(out)) as session:
        session.send(PING)
        assert session.read_line() == PING
        session.send(GUARDED_CALL)
        answer = session.read_line()
        outcome = session.finish(compare_out=False)
    if guarded:
        held_token(answer, 2)
    else:
        assert answer == GUARDED_CALL
    assert (outcome.guard is not None) is guarded
    assert dict(os.environ) == before  # the relay left its own environment alone
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert_same_scope(seen, direct, out, session.pid_file)
    assert_mark_nowhere(session.directory, capfd.readouterr().err.encode(), session.out)


@pytest.mark.parametrize("guarded", [False, True])
def test_the_command_gives_the_child_its_environment_and_exactly_the_argv_given(tmp_path, guarded):
    env = {**os.environ, VARIABLE: MARK_VALUE}
    direct = started_directly(tmp_path, env)
    out = tmp_path / "seen.json"
    pid = tmp_path / "upstream.pid"
    directory = tmp_path / "d"
    directory.mkdir()
    if guarded:
        (directory / "config.toml").write_text(GUARD_TABLE)
    argv = [sys.executable, "-m", "vetlayer", "proxy"]
    argv += ["--stdio", shlex.join(command_line(out)), "--dir", str(directory)]
    try:
        done = subprocess.run(
            argv,
            input=PING + GUARDED_CALL,
            capture_output=True,
            env={**env, "PROXY_PID_FILE": str(pid)},
            timeout=WAIT,
        )
    finally:
        kill_pid_file(pid)
    assert done.returncode == 0 and done.stderr == b""
    lines = done.stdout.splitlines(keepends=True)
    assert PING in lines and len(lines) == 2
    if guarded:
        (answer,) = [text for text in lines if text != PING]
        held_token(answer, 2)
    else:
        assert done.stdout == PING + GUARDED_CALL
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert_same_scope(seen, direct, out, pid)
    assert_mark_nowhere(directory, done.stderr, done.stdout)


def test_the_marked_value_would_be_found():
    planted = b"x" + MARK_VALUE.encode() + b"y"
    assert any(mark in planted for mark in forms(MARK_VALUE))
    assert any(mark in base64.b64encode(planted) for mark in forms(MARK_VALUE))
