"""An existing `<dir>/salt` is read only from a regular file, without blocking or unbounded reads.

Whatever the salt is, the relay still answers the client; a salt that cannot be used turns
recording off with the one sentence of `recording_off`, and nothing is recorded.
"""

import os
import stat
import subprocess

import pytest
from proxy_support import WAIT, kill_pid_file, proxy_argv, run_proxy, upstream_command

OFF = b"vetlayer proxy: recording is off: the session directory cannot be used.\n"
DATA = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
GENEROUS = 60


def proxied(tmp_path):
    directory = tmp_path / "d"
    directory.mkdir()
    return directory


def run(directory):
    return run_proxy(upstream_command("echo"), directory, DATA, timeout=GENEROUS)


def assert_relayed_without_recording(done, directory):
    assert done.returncode == 0
    assert done.stdout == DATA
    assert done.stderr == OFF
    assert list(directory.rglob("*.jsonl")) == []


def make_fifo(path):
    os.mkfifo(path)


def make_directory(path):
    path.mkdir()


def make_zero_device(path):
    path.symlink_to("/dev/zero")


def make_dangling(path):
    path.symlink_to(path.parent / "nowhere")


def make_short(path):
    path.write_bytes(b"x" * 15)


def make_empty(path):
    path.write_bytes(b"")


def make_stdin(path):
    path.symlink_to("/dev/stdin")


def make_too_long(path):
    path.write_bytes(b"x" * 2048)


@pytest.mark.parametrize(
    "make",
    [
        make_fifo,
        make_directory,
        make_zero_device,
        make_dangling,
        make_short,
        make_empty,
        make_too_long,
        make_stdin,
    ],
)
def test_a_salt_that_cannot_be_used_turns_recording_off_and_the_relay_works(tmp_path, make):
    directory = proxied(tmp_path)
    make(directory / "salt")
    assert_relayed_without_recording(run(directory), directory)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_an_unreadable_salt_turns_recording_off_and_the_relay_works(tmp_path):
    directory = proxied(tmp_path)
    salt = directory / "salt"
    salt.write_bytes(b"x" * 32)
    salt.chmod(0)
    try:
        done = run(directory)
    finally:
        salt.chmod(0o600)
    assert_relayed_without_recording(done, directory)


def test_a_symlink_to_a_regular_salt_elsewhere_is_used(tmp_path):
    directory = proxied(tmp_path)
    real = tmp_path / "elsewhere"
    real.write_bytes(b"s" * 32)
    (directory / "salt").symlink_to(real)
    done = run(directory)
    assert done.returncode == 0 and done.stdout == DATA and done.stderr == b""
    assert len(list((directory / "sessions").glob("*.jsonl"))) == 1
    assert real.read_bytes() == b"s" * 32


@pytest.mark.parametrize("size", [16, 32, 40, 1024])
def test_a_regular_salt_of_a_usable_size_is_used_and_left_alone(tmp_path, size):
    directory = proxied(tmp_path)
    (directory / "salt").write_bytes(b"k" * size)
    done = run(directory)
    assert done.returncode == 0 and done.stdout == DATA and done.stderr == b""
    assert len(list((directory / "sessions").glob("*.jsonl"))) == 1
    assert (directory / "salt").read_bytes() == b"k" * size


def test_a_missing_salt_is_made_with_mode_0600(tmp_path):
    directory = proxied(tmp_path)
    done = run(directory)
    assert done.returncode == 0 and done.stderr == b""
    salt = directory / "salt"
    assert len(salt.read_bytes()) == 32
    assert stat.S_IMODE(salt.stat().st_mode) == 0o600


TWO_LINES = DATA + b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'


def test_a_salt_that_leads_to_standard_input_moves_no_read_position(tmp_path):
    directory = proxied(tmp_path)
    (directory / "salt").symlink_to("/dev/stdin")
    client = tmp_path / "client.jsonl"
    client.write_bytes(TWO_LINES)
    pid_file = tmp_path / "echo.pid"
    try:
        with client.open("rb") as stdin:
            done = subprocess.run(
                proxy_argv(upstream_command("echo"), directory),
                stdin=stdin,
                capture_output=True,
                env={**os.environ, "PROXY_PID_FILE": str(pid_file)},
                timeout=max(WAIT, GENEROUS),
            )
    finally:
        kill_pid_file(pid_file)
    assert done.returncode == 0
    assert done.stdout == TWO_LINES
