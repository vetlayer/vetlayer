"""The `proxy` command and its config file: refusals, precedence, and the recorder it feeds."""

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from proxy_support import UPSTREAM, WAIT, kill_pid_file, read_line
from test_config import REFUSED, SECRET, SENTENCES

USAGE = (
    "vetlayer proxy: give --stdio once, with the whole command as one word, or put the "
    "command in config.toml; --dir may be given once; nothing else is accepted.\n"
)
CLOSED = "vetlayer proxy: standard input and standard output must be open.\n"
PLANTED = "zq-planted-value-31"
MIB = 1024 * 1024

TOOLS_LIST = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
TOOLS_RESULT = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "tools": [
                {"name": name, "inputSchema": {"type": "object", "properties": {}}}
                for name in ("list_products", "get_customer")
            ]
        },
    }
)


def command_for(mode: str, *extra: str) -> str:
    import shlex

    return shlex.join([sys.executable, str(UPSTREAM), mode, *extra])


def toml_string(text: str) -> str:
    return json.dumps(text)


class Ran:
    def __init__(self, done: subprocess.CompletedProcess[bytes], directory: Path, pid: Path):
        self.done = done
        self.directory = directory
        self.started = pid.exists()
        self.code = done.returncode
        self.out = done.stdout
        self.err = done.stderr


def run(
    tmp_path: Path,
    config: str | bytes | None,
    *args: str,
    data: bytes = b"",
    timeout: float = WAIT,
) -> Ran:
    """Run `vetlayer proxy` in a directory holding `config` (if given), with the pid file."""
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir(exist_ok=True)
    if config is not None:
        (directory / "config.toml").write_bytes(
            config if isinstance(config, bytes) else config.encode()
        )
    pid = tmp_path / "upstream.pid"
    try:
        done = subprocess.run(
            [sys.executable, "-m", "vetlayer", "proxy", "--dir", str(directory), *args],
            input=data,
            capture_output=True,
            env={**os.environ, "PROXY_PID_FILE": str(pid)},
            timeout=timeout,
        )
    finally:
        kill_pid_file(pid)
    return Ran(done, directory, pid)


def assert_refused(ran: Ran, sentence: str) -> None:
    assert ran.code == 2
    assert ran.err.decode() == sentence + "\n"
    assert ran.out == b""
    assert not ran.started, "the upstream was started"
    assert not (ran.directory / "sessions").exists()
    assert not (ran.directory / "salt").exists()
    for word in (SECRET, str(ran.directory)):
        assert word.encode() not in ran.err + ran.out


# Refusals first


@pytest.mark.parametrize(("text", "key"), REFUSED)
@pytest.mark.parametrize("with_stdio", [True, False])
def test_a_config_that_refuses_stops_the_proxy_before_anything_starts(
    tmp_path, text, key, with_stdio
):
    args = ["--stdio", command_for("silent", SECRET)] if with_stdio else []
    ran = run(tmp_path, text, *args)
    assert_refused(ran, SENTENCES[key])


def test_a_bad_keep_entry_stops_the_proxy_and_names_its_position(tmp_path):
    ran = run(
        tmp_path,
        f'[record]\nkeep = ["*:args.a", "{SECRET}"]\n',
        "--stdio",
        command_for("silent", SECRET),
    )
    assert_refused(ran, SENTENCES["keep_entry"].format(1))


def make_directory(path: Path) -> None:
    path.mkdir()


def make_fifo(path: Path) -> None:
    os.mkfifo(path)


def make_dangling(path: Path) -> None:
    path.symlink_to(path.parent / "nowhere")


def make_big(path: Path) -> None:
    path.write_bytes(b"#" * (64 * 1024 + 1))


def make_binary(path: Path) -> None:
    path.write_bytes(b'[upstream]\ncommand = "\xff"\n')


@pytest.mark.parametrize(
    ("make", "key"),
    [
        (make_directory, "not_regular"),
        (make_fifo, "not_regular"),
        (make_dangling, "unreadable"),
        (make_big, "too_large"),
        (make_binary, "not_utf8"),
    ],
)
def test_a_config_path_that_is_not_a_readable_file_stops_the_proxy(tmp_path, make, key):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    make(directory / "config.toml")
    ran = run(tmp_path, None, "--stdio", command_for("silent", SECRET), timeout=30)
    assert_refused(ran, SENTENCES[key])


def test_the_usage_refusal_comes_before_the_config_is_read(tmp_path):
    ran = run(tmp_path, f"{SECRET} = 1\n", "--stdio", "a", "--stdio", "b")
    assert ran.code == 2 and ran.err.decode() == USAGE


def test_the_config_refusal_comes_before_the_stdio_command_is_parsed(tmp_path):
    ran = run(tmp_path, f"{SECRET} = 1\n", "--stdio", f"TOKEN={SECRET} python")
    assert_refused(ran, SENTENCES["unknown_table"])


def test_the_config_refusal_comes_before_the_streams_are_checked(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    (directory / "config.toml").write_text(f"{SECRET} = 1\n")
    done = subprocess.run(
        f"'{sys.executable}' -m vetlayer proxy --dir '{directory}' --stdio x <&-",
        shell=True,
        capture_output=True,
        timeout=WAIT,
    )
    assert done.returncode == 2
    assert done.stderr.decode() == SENTENCES["unknown_table"] + "\n"


def test_streams_that_are_closed_are_still_refused_with_a_good_config(tmp_path):
    directory = tmp_path / "d"
    directory.mkdir()
    (directory / "config.toml").write_text(f'[upstream]\ncommand = "{sys.executable} x"\n')
    done = subprocess.run(
        f"'{sys.executable}' -m vetlayer proxy --dir '{directory}' <&-",
        shell=True,
        capture_output=True,
        timeout=WAIT,
    )
    assert done.returncode == 2
    assert done.stderr.decode() == CLOSED


# Precedence

LINE = b'{"jsonrpc":"2.0","method":"notifications/x"}\n'


def test_stdio_wins_over_the_command_in_the_config(tmp_path):
    config = f"[upstream]\ncommand = {toml_string(command_for('silent'))}\n"
    ran = run(tmp_path, config, "--stdio", command_for("echo"), data=LINE)
    assert ran.code == 0 and ran.out == LINE


def test_the_command_in_the_config_runs_when_stdio_is_not_given(tmp_path):
    ran = run(tmp_path, f"[upstream]\ncommand = {toml_string(command_for('echo'))}\n", data=LINE)
    assert ran.code == 0 and ran.out == LINE
    assert ran.started


def test_the_config_command_is_split_without_a_shell(tmp_path):
    marker = tmp_path / "ran-in-a-shell"
    command = f"{command_for('echo')} ; touch {marker}"
    ran = run(tmp_path, f"[upstream]\ncommand = {toml_string(command)}\n", data=LINE)
    assert ran.out == LINE
    assert not marker.exists()


def test_neither_stdio_nor_a_config_command_is_refused_with_the_usage_sentence(tmp_path):
    for config in (None, "", "[record]\nmax_file_mb = 8\n"):
        ran = run(tmp_path, config)
        assert_refused(ran, USAGE.rstrip("\n"))


# Through the real recorder


def canned_session(tmp_path: Path, config: str | None, answers: list[str], calls: list[bytes]):
    """Drive a canned upstream one answer at a time; returns the session file's events."""
    directory = tmp_path / "rec"
    directory.mkdir()
    canned = tmp_path / "canned.json"
    canned.write_text(json.dumps(answers))
    text = f"[upstream]\ncommand = {toml_string(command_for('canned'))}\n" + (config or "")
    (directory / "config.toml").write_text(text)
    pid = tmp_path / "upstream.pid"
    proc = subprocess.Popen(
        [sys.executable, "-m", "vetlayer", "proxy", "--dir", str(directory)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "PROXY_CANNED": str(canned), "PROXY_PID_FILE": str(pid)},
    )
    try:
        for line in [TOOLS_LIST, *calls]:
            proc.stdin.write(line)
            proc.stdin.flush()
            read_line(proc.stdout)
        proc.stdin.close()
        proc.wait(timeout=WAIT)
        assert proc.returncode == 0, proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=WAIT)
        for stream in (proc.stdout, proc.stderr):
            stream.close()
        kill_pid_file(pid)
    (path,) = (directory / "sessions").glob("*.jsonl")
    return directory, path.read_bytes()


def call(name: str, request_id: int) -> bytes:
    return (
        f'{{"jsonrpc":"2.0","id":{request_id},"method":"tools/call",'
        f'"params":{{"name":"{name}","arguments":{{}}}}}}\n'
    ).encode()


def answer(request_id: int) -> str:
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "structuredContent": {"name": PLANTED},
                "content": [{"type": "text", "text": "x"}],
            },
        }
    )


def test_a_kept_path_writes_the_value_for_its_tool_only(tmp_path):
    _, raw = canned_session(
        tmp_path,
        '[record]\nkeep = ["list_products:result.name"]\n',
        [TOOLS_RESULT, answer(2), answer(3)],
        [call("list_products", 2), call("get_customer", 3)],
    )
    assert raw.count(PLANTED.encode()) == 1
    (written,) = [e for e in map(json.loads, raw.splitlines()) if PLANTED in json.dumps(e)]
    assert written["kind"] == "response"
    assert written["id"] == 2


def test_without_a_config_nothing_is_kept(tmp_path):
    _, raw = canned_session(
        tmp_path,
        None,
        [TOOLS_RESULT, answer(2), answer(3)],
        [call("list_products", 2), call("get_customer", 3)],
    )
    assert PLANTED.encode() not in raw


def test_a_file_cap_in_the_config_ends_the_session_file_at_it(tmp_path):
    data = b"".join(
        b'{"jsonrpc":"2.0","id":%d,"method":"ping"}\n' % number for number in range(20000)
    )
    ran = run(
        tmp_path,
        f"[upstream]\ncommand = {toml_string(command_for('echo'))}\n[record]\nmax_file_mb = 1\n",
        data=data,
    )
    assert ran.code == 0 and ran.out == data
    (path,) = (ran.directory / "sessions").glob("*.jsonl")
    assert path.stat().st_size <= MIB
    found = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert [e["kind"] for e in found[-2:]] == ["truncated", "session_end"]
    assert found[-1]["dropped"] > 0


def test_the_cap_is_64_mib_without_a_config_key(tmp_path):
    data = b"".join(
        b'{"jsonrpc":"2.0","id":%d,"method":"ping"}\n' % number for number in range(20000)
    )
    ran = run(tmp_path, None, "--stdio", command_for("echo"), data=data)
    (path,) = (ran.directory / "sessions").glob("*.jsonl")
    kinds = {json.loads(line)["kind"] for line in path.read_bytes().splitlines()}
    assert "truncated" not in kinds


def test_the_proxy_never_writes_the_config_and_keeps_the_modes_of_what_it_makes(tmp_path):
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir()
    path = directory / "config.toml"
    path.write_text(f"[upstream]\ncommand = {toml_string(command_for('echo'))}\n")
    path.chmod(0o640)
    before = path.read_bytes(), path.stat()
    ran = run(tmp_path, None, data=LINE)
    assert ran.code == 0
    after = path.stat()
    assert path.read_bytes() == before[0]
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_mtime_ns, after.st_size) == (before[1].st_mtime_ns, before[1].st_size)
    assert stat.S_IMODE((directory / "sessions").stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "salt").stat().st_mode) == 0o600
    (session,) = (directory / "sessions").glob("*.jsonl")
    assert stat.S_IMODE(session.stat().st_mode) == 0o600


def test_a_fifo_for_a_config_is_refused_without_waiting(tmp_path):
    directory = tmp_path / "d"
    directory.mkdir()
    os.mkfifo(directory / "config.toml")
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-m", "vetlayer", "proxy", "--dir", str(directory)],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    assert done.returncode == 2
    assert done.stderr.decode() == SENTENCES["not_regular"] + "\n"
    assert time.monotonic() - started < 30
