"""The `proxy` command and its config file: refusals, the upstream from `--stdio`, the recorder."""

import json
import os
import shlex
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from proxy_support import UPSTREAM, WAIT, Ended, ProxyHere, kill_pid_file, read_line
from test_config import REFUSED, SECRET, SENTENCES

USAGE = (
    "vetlayer proxy: give the upstream command with --stdio, once, as one word; "
    "--dir may be given once; --require-guard may be added; nothing else is accepted.\n"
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


class Ran:
    def __init__(
        self, done: subprocess.CompletedProcess[bytes] | Ended, directory: Path, started: bool
    ):
        self.done = done
        self.directory = directory
        self.started = started
        self.code = done.returncode
        self.out = done.stdout
        self.err = done.stderr


def recording_folder(tmp_path: Path, config: str | bytes | None) -> Path:
    """The folder of `--dir`, its name marked, holding `config` if given."""
    directory = tmp_path / f"dir-{SECRET}"
    directory.mkdir(exist_ok=True)
    if config is not None:
        (directory / "config.toml").write_bytes(
            config if isinstance(config, bytes) else config.encode()
        )
    return directory


def run_in_process(
    proxy_here: ProxyHere, tmp_path: Path, config: str | bytes | None, *args: str
) -> Ran:
    """`run` without a process of its own, for a command line that is refused; a server that is
    started is seen at the call that starts it."""
    directory = recording_folder(tmp_path, config)
    done = proxy_here("--dir", str(directory), *args)
    return Ran(done, directory, bool(proxy_here.starts))


def run(
    tmp_path: Path,
    config: str | bytes | None,
    *args: str,
    data: bytes = b"",
    timeout: float = WAIT,
) -> Ran:
    """Run `vetlayer proxy` in a directory holding `config` (if given), with the pid file."""
    directory = recording_folder(tmp_path, config)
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
    return Ran(done, directory, pid.exists())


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
    tmp_path, proxy_here, text, key, with_stdio
):
    args = ["--stdio", command_for("silent", SECRET)] if with_stdio else []
    ran = run_in_process(proxy_here, tmp_path, text, *args)
    assert_refused(ran, SENTENCES[key])


TOO_MANY = "[record]\nkeep = [" + ", ".join([f'"*:args.{SECRET}"'] * 1001) + "]\n"
ONE_FOR_EACH_SENTENCE = [
    *{key: (text, key) for text, key in reversed(REFUSED)}.values(),
    pytest.param(TOO_MANY, "keep_many", id="keep_many"),
]


@pytest.mark.parametrize(("text", "key"), ONE_FOR_EACH_SENTENCE)
def test_one_file_for_each_sentence_stops_a_proxy_started_as_a_command(tmp_path, text, key):
    ran = run(tmp_path, text, "--stdio", command_for("silent", SECRET))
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
    path.write_bytes(b'[record]\nkeep = ["\xff"]\n')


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
    (directory / "config.toml").write_text("[record]\nmax_file_mb = 8\n")
    done = subprocess.run(
        f"'{sys.executable}' -m vetlayer proxy --dir '{directory}' --stdio x <&-",
        shell=True,
        capture_output=True,
        timeout=WAIT,
    )
    assert done.returncode == 2
    assert done.stderr.decode() == CLOSED


# The upstream comes from --stdio only

LINE = b'{"jsonrpc":"2.0","method":"notifications/x"}\n'


@pytest.mark.parametrize("config", [None, "", "[record]\nmax_file_mb = 8\n"])
def test_without_stdio_the_proxy_is_refused_with_the_usage_sentence(tmp_path, config):
    assert_refused(run(tmp_path, config), USAGE.rstrip("\n"))


def test_a_command_in_the_config_is_never_run_without_stdio(tmp_path):
    ran = run(tmp_path, f"[upstream]\ncommand = {json.dumps(command_for('echo'))}\n", data=LINE)
    assert_refused(ran, SENTENCES["upstream_table"])


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_stdio_is_refused_and_nothing_starts(tmp_path, blank):
    ran = run(tmp_path, None, "--stdio", blank)
    assert ran.code == 2 and ran.out == b""
    assert ran.err.startswith(b"vetlayer proxy: ") and ran.err.count(b"\n") == 1
    assert not ran.started
    assert not (ran.directory / "sessions").exists()
    assert not (ran.directory / "salt").exists()


def test_an_empty_dir_is_the_usage_refusal_and_the_working_directory_is_not_used(
    tmp_path, proxy_here
):
    for given in (["--dir", ""], ["--dir="]):
        done = proxy_here(*given, "--stdio", command_for("silent", SECRET))
        assert done == (2, b"", USAGE.encode())
        assert proxy_here.starts == []
    assert list(tmp_path.iterdir()) == []


def test_a_config_with_only_record_works_with_stdio(tmp_path):
    ran = run(tmp_path, "[record]\nmax_file_mb = 8\n", "--stdio", command_for("echo"), data=LINE)
    assert ran.code == 0 and ran.out == LINE
    assert ran.started


@pytest.mark.parametrize("words", [["--stdio", command_for("echo")], []])
@pytest.mark.parametrize("more", ["", '[guard]\ntools = ["delete_ticket"]\n'])
def test_a_total_budget_is_refused_and_nothing_starts(tmp_path, words, more):
    """Over stdio nothing keeps to it yet, and a config that is not kept to must not be read as
    if it were."""
    ran = run(tmp_path, "[record]\nmax_total_mb = 10240\n" + more, *words, data=LINE)
    assert_refused(ran, SENTENCES["max_total_mb_stdio"])


@pytest.mark.parametrize("words", [["--stdio", command_for("echo")], []])
@pytest.mark.parametrize("more", [[], ["--require-guard"]])
def test_a_guard_that_requires_recording_is_refused_and_nothing_starts(tmp_path, words, more):
    """Over stdio a call that waits for the disk would hold up the reads behind it."""
    text = '[guard]\ntools = ["delete_ticket"]\nrequire_recording = true\n'
    ran = run(tmp_path, text, *words, *more, data=LINE)
    assert_refused(ran, SENTENCES["require_recording_stdio"])


def test_a_guard_that_does_not_require_recording_works_with_stdio(tmp_path):
    text = '[guard]\ntools = ["delete_ticket"]\nrequire_recording = false\n'
    ran = run(tmp_path, text, "--stdio", command_for("echo"), data=LINE)
    assert ran.code == 0 and ran.out == LINE
    assert ran.started


def test_the_stdio_command_is_split_without_a_shell(tmp_path):
    marker = tmp_path / "ran-in-a-shell"
    command = f"{command_for('echo')} ; touch {marker}"
    ran = run(tmp_path, None, "--stdio", command, data=LINE)
    assert ran.out == LINE
    assert not marker.exists()


# The default folder, ./.vetlayer, is read when --dir is absent


def run_here(tmp_path: Path, *args: str, data: bytes = b"", shell: str = ""):
    """Run `vetlayer proxy ARGS` without `--dir` in the working directory (an empty tmp_path)."""
    pid = tmp_path / "upstream.pid"
    try:
        done = subprocess.run(
            f"'{sys.executable}' -m vetlayer proxy {' '.join(map(shlex.quote, args))} {shell}",
            shell=True,
            input=data if not shell else None,
            capture_output=True,
            env={**os.environ, "PROXY_PID_FILE": str(pid)},
            timeout=WAIT,
        )
    finally:
        kill_pid_file(pid)
    return done, pid.exists()


@pytest.mark.parametrize("with_stdio", [True, False])
def test_an_upstream_in_the_default_folder_is_refused_and_never_run(tmp_path, with_stdio):
    folder = tmp_path / ".vetlayer"
    folder.mkdir()
    (folder / "config.toml").write_text(
        f"[upstream]\ncommand = {json.dumps(command_for('echo'))}\n"
    )
    args = ["--stdio", command_for("silent")] if with_stdio else []
    done, started = run_here(tmp_path, *args, data=LINE)
    assert done.returncode == 2
    assert done.stderr.decode() == SENTENCES["upstream_table"] + "\n"
    assert done.stdout == b""
    assert not started
    assert not (folder / "sessions").exists()
    assert not (folder / "salt").exists()


def test_the_keep_list_of_the_default_folder_is_applied(tmp_path):
    folder = tmp_path / ".vetlayer"
    folder.mkdir()
    (folder / "config.toml").write_text('[record]\nkeep = ["list_products:result.name"]\n')
    _, raw = canned_session(
        tmp_path,
        None,
        [TOOLS_RESULT, answer(2)],
        [call("list_products", 2)],
        default_folder=True,
    )
    assert raw.count(PLANTED.encode()) == 1


def test_the_missing_stdio_refusal_comes_before_the_streams_check(tmp_path):
    done, _ = run_here(tmp_path, "--dir", str(tmp_path / "d"), shell="<&-")
    assert done.returncode == 2
    assert done.stderr.decode() == USAGE


# Through the real recorder


def canned_session(
    tmp_path: Path,
    config: str | None,
    answers: list[str],
    calls: list[bytes],
    default_folder: bool = False,
):
    """Drive a canned upstream one answer at a time; returns the session file's events."""
    directory = tmp_path / ".vetlayer" if default_folder else tmp_path / "rec"
    directory.mkdir(exist_ok=default_folder)
    canned = tmp_path / "canned.json"
    canned.write_text(json.dumps(answers))
    if config is not None:
        (directory / "config.toml").write_text(config)
    pid = tmp_path / "upstream.pid"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "vetlayer",
            "proxy",
            *([] if default_folder else ["--dir", str(directory)]),
            "--stdio",
            command_for("canned"),
        ],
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
        "[record]\nmax_file_mb = 1\n",
        "--stdio",
        command_for("echo"),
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
    path.write_text("[record]\nmax_file_mb = 8\n")
    path.chmod(0o640)
    before = path.read_bytes(), path.stat()
    ran = run(tmp_path, None, "--stdio", command_for("echo"), data=LINE)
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
