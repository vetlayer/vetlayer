"""An existing `<dir>/salt` is used only when it is the user's own private 32-byte regular file.

Whatever the salt is, the relay still answers the client. A salt that is refused turns
recording off with the one sentence of `salt_unusable`, which names no path, owner, mode or
length, and nothing is recorded; the refused file is left as it was. The owner check cannot
be run end to end without root, so it is tested on the stat result and with `os.geteuid`
replaced in this process.
"""

import os
import stat
import subprocess

import pytest
from proxy_support import WAIT, kill_pid_file, proxy_argv, run_proxy, upstream_command

from vetlayer import record
from vetlayer.record import SaltRefused, load_salt

OFF = b"vetlayer proxy: recording is off: the salt file in the session directory cannot be used.\n"
DATA = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
GENEROUS = 60
ROOT = os.geteuid() == 0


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


def make_file(size=32, mode=0o600):
    def make(path):
        path.write_bytes(b"k" * size)
        path.chmod(mode)

    return make


def make_fifo(path):
    os.mkfifo(path)


def make_directory(path):
    path.mkdir()


def make_zero_device(path):
    path.symlink_to("/dev/zero")


def make_dangling(path):
    path.symlink_to(path.parent / "nowhere")


def make_stdin(path):
    path.symlink_to("/dev/stdin")


def make_symlink_to_a_good_salt(path):
    real = path.parent.parent / "elsewhere"
    make_file()(real)
    path.symlink_to(real)


def make_unreadable(path):
    make_file(32, 0)(path)


def snapshot(path):
    """What the path is, so that a run that leaves it alone can be told from one that does not."""
    status = os.lstat(path)
    content = None
    if stat.S_ISREG(status.st_mode):
        try:
            content = path.read_bytes()
        except OSError:
            pass
    return status.st_mode, status.st_size, content


REFUSED = [
    pytest.param(make_file(32, 0o644), id="mode-0644"),
    pytest.param(make_file(32, 0o640), id="mode-0640"),
    pytest.param(make_file(32, 0o604), id="mode-0604"),
    pytest.param(make_file(32, 0o660), id="mode-0660"),
    pytest.param(make_file(32, 0o666), id="mode-0666"),
    pytest.param(make_file(32, 0o440), id="mode-0440-group-read"),
    pytest.param(make_symlink_to_a_good_salt, id="symlink-to-a-good-salt"),
    pytest.param(make_stdin, id="symlink-to-stdin"),
    pytest.param(make_zero_device, id="symlink-to-a-device"),
    pytest.param(make_dangling, id="dangling-symlink"),
    pytest.param(make_file(31), id="31-bytes"),
    pytest.param(make_file(33), id="33-bytes"),
    pytest.param(make_file(16), id="16-bytes"),
    pytest.param(make_file(1024), id="1024-bytes"),
    pytest.param(make_file(2048), id="2048-bytes"),
    pytest.param(make_file(0), id="empty"),
    pytest.param(make_fifo, id="fifo"),
    pytest.param(make_directory, id="directory"),
    pytest.param(
        make_unreadable,
        id="unreadable",
        marks=pytest.mark.skipif(ROOT, reason="root reads any file"),
    ),
]


@pytest.mark.parametrize("make", REFUSED)
def test_a_salt_that_is_refused_turns_recording_off_and_the_relay_works(tmp_path, make):
    directory = proxied(tmp_path)
    salt = directory / "salt"
    make(salt)
    before = snapshot(salt)
    try:
        done = run(directory)
    finally:
        if salt.is_file() and not salt.is_symlink():
            salt.chmod(0o600)
    assert_relayed_without_recording(done, directory)
    if before[2] is not None:
        assert salt.read_bytes() == before[2]


def test_a_refused_salt_is_left_with_the_mode_it_had(tmp_path):
    directory = proxied(tmp_path)
    salt = directory / "salt"
    make_file(32, 0o644)(salt)
    assert_relayed_without_recording(run(directory), directory)
    assert stat.S_IMODE(salt.stat().st_mode) == 0o644


@pytest.mark.parametrize("mode", [0o600, 0o400])
def test_a_private_salt_of_32_bytes_is_used_and_left_alone(tmp_path, mode):
    directory = proxied(tmp_path)
    salt = directory / "salt"
    make_file(32, mode)(salt)
    done = run(directory)
    assert done.returncode == 0 and done.stdout == DATA and done.stderr == b""
    assert len(list((directory / "sessions").glob("*.jsonl"))) == 1
    assert salt.read_bytes() == b"k" * 32
    assert stat.S_IMODE(salt.stat().st_mode) == mode


def test_a_missing_salt_is_made_with_mode_0600(tmp_path):
    directory = proxied(tmp_path)
    done = run(directory)
    assert done.returncode == 0 and done.stderr == b""
    salt = directory / "salt"
    assert len(salt.read_bytes()) == 32
    assert stat.S_IMODE(salt.stat().st_mode) == 0o600


def test_a_salt_the_proxy_made_is_used_unchanged_on_the_next_start(tmp_path):
    directory = proxied(tmp_path)
    first = run(directory)
    salt = directory / "salt"
    made = salt.read_bytes()
    status = os.lstat(salt)
    second = run(directory)
    assert first.stderr == b"" and second.stderr == b""
    assert second.returncode == 0 and second.stdout == DATA
    assert len(list((directory / "sessions").glob("*.jsonl"))) == 2
    assert salt.read_bytes() == made
    assert os.lstat(salt).st_mtime_ns == status.st_mtime_ns


def test_a_second_hard_link_to_a_private_salt_does_not_refuse_it(tmp_path):
    directory = proxied(tmp_path)
    salt = directory / "salt"
    make_file()(salt)
    os.link(salt, tmp_path / "other-name")
    done = run(directory)
    assert done.stderr == b"" and done.stdout == DATA


def test_a_refusal_of_the_salt_is_a_salt_refused_and_a_value_error(tmp_path):
    (tmp_path / "salt").write_bytes(b"k" * 32)
    (tmp_path / "salt").chmod(0o644)
    with pytest.raises(SaltRefused) as caught:
        load_salt(tmp_path)
    assert isinstance(caught.value, ValueError)
    assert str(tmp_path) not in str(caught.value)


def stat_of(mode, size=32, uid=None):
    return os.stat_result((mode, 0, 0, 1, os.geteuid() if uid is None else uid, 0, size, 0, 0, 0))


def test_the_check_passes_an_own_private_regular_file_of_32_bytes():
    record._check_salt_status(stat_of(stat.S_IFREG | 0o600))


def test_the_check_refuses_a_fifo_of_the_right_size_owner_and_mode():
    with pytest.raises(SaltRefused):
        record._check_salt_status(stat_of(stat.S_IFIFO | 0o600))


@pytest.mark.parametrize("size", [0, 31, 33])
def test_the_check_refuses_a_regular_file_of_another_size(size):
    with pytest.raises(SaltRefused):
        record._check_salt_status(stat_of(stat.S_IFREG | 0o600, size))


def test_a_salt_owned_by_someone_else_is_refused(tmp_path, monkeypatch):
    # The end-to-end case needs another account (root); the check is run here with the
    # effective user id of this process replaced.
    make_file()(tmp_path / "salt")
    assert load_salt(tmp_path) == b"k" * 32
    other = os.geteuid() + 1
    monkeypatch.setattr(record.os, "geteuid", lambda: other)
    with pytest.raises(SaltRefused):
        load_salt(tmp_path)


TWO_LINES = DATA + b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'


def test_a_salt_that_is_a_symlink_to_standard_input_is_refused_and_leaves_its_position(tmp_path):
    """The symlink is refused before any read, so standard input is where it was: both lines
    reach the upstream and come back."""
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
    assert done.stderr == OFF
