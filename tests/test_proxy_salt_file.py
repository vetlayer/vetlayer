"""How a missing `<dir>/salt` is made: whole under another name first, then linked into place.

So the name `salt` is either absent or a finished file. A process killed at any point leaves a
folder the next start can use, and processes that start together in a new folder end up with
one salt. What an existing salt must be is in `test_proxy_salt.py`.
"""

import errno
import json
import os
import shlex
import stat
import subprocess
import sys
from contextlib import contextmanager

import pytest
from proxy_support import BIKESHOP, WAIT, kill_pid_file, read_line, run_proxy, upstream_command
from salt_process import FAILURES, SCRIPT, Seam, failing, gates

from vetlayer import record
from vetlayer.record import SaltRefused, load_salt

ROOT = os.geteuid() == 0
OTHER = b"o" * 32
SALT_OFF = (
    b"vetlayer proxy: recording is off: the salt file in the session directory cannot be used.\n"
)
OFF = b"vetlayer proxy: recording is off: the session directory cannot be used.\n"


@pytest.fixture
def folder(tmp_path):
    directory = tmp_path / "d"
    directory.mkdir()
    return directory


def names(directory):
    return sorted(entry.name for entry in directory.iterdir())


def assert_one_private_salt(directory, salt):
    """`salt` is the only entry, under one name, whole and with mode 0600."""
    assert names(directory) == ["salt"]
    status = os.lstat(directory / "salt")
    assert stat.S_ISREG(status.st_mode) and stat.S_IMODE(status.st_mode) == 0o600
    assert status.st_nlink == 1
    assert (directory / "salt").read_bytes() == salt


def snapshot(path):
    status = os.lstat(path)
    content = path.read_bytes() if stat.S_ISREG(status.st_mode) else None
    return status.st_ino, status.st_mode, status.st_mtime_ns, content


@contextmanager
def ended(*processes):
    """The processes, killed and reaped on the way out whatever happened."""
    try:
        yield
    finally:
        for process in processes:
            process.kill()
            process.wait(timeout=WAIT)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()


# A process that ends in the middle


@pytest.mark.parametrize("stage", ["made", "half", "written", "linked"])
def test_a_process_killed_while_it_makes_the_salt_leaves_a_folder_that_works(folder, stage):
    with gates() as gate:
        process = gate.start(stage, "load", folder)
        with ended(process):
            gate.wait_for(process, timeout=WAIT)
            process.kill()
            process.wait(timeout=WAIT)
    (leftover,) = [name for name in names(folder) if name != "salt"]
    before = snapshot(folder / leftover)
    assert stat.S_IMODE(before[1]) == 0o600
    made = (folder / "salt").read_bytes() if stage == "linked" else None

    salt = load_salt(folder)

    assert len(salt) == 32
    assert salt == (folder / "salt").read_bytes() == load_salt(folder)
    if stage == "linked":
        assert salt == made
    else:
        assert salt != before[3]
    assert snapshot(folder / leftover) == before
    assert names(folder) == sorted([leftover, "salt"])


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit, MemoryError])
@pytest.mark.parametrize("step", ["write", "fsync", "close", "link"])
def test_an_exception_that_is_no_os_error_leaves_nothing_behind(folder, monkeypatch, step, stop):
    def interrupted(*arguments, **_options):
        if step == "close":
            os.close(*arguments)
        raise stop

    monkeypatch.setattr(record, "os", Seam(**{step: interrupted}))
    with pytest.raises(stop):
        load_salt(folder)
    monkeypatch.undo()
    assert names(folder) == []
    assert_one_private_salt(folder, load_salt(folder))


def test_a_leftover_is_neither_read_nor_removed_by_a_later_start(folder):
    load_salt(folder)
    (folder / "salt").rename(folder / ".salt-0123456789abcdef0123456789abcdef.tmp")
    (leftover,) = folder.iterdir()
    before = snapshot(leftover)
    done = run_proxy(upstream_command("echo"), folder, b"{}\n")
    assert done.returncode == 0 and done.stdout == b"{}\n" and done.stderr == b""
    assert snapshot(leftover) == before
    assert (folder / "salt").read_bytes() != before[3]


def test_the_index_and_the_report_are_the_same_with_and_without_a_leftover(folder):
    run_bikeshop_session(folder)
    without = [command(folder, "reindex"), command(folder, "report", "--json")]
    leftover = folder / ".salt-0123456789abcdef0123456789abcdef.tmp"
    leftover.write_bytes(OTHER)
    leftover.chmod(0o600)
    before = snapshot(leftover)
    assert [command(folder, "reindex"), command(folder, "report", "--json")] == without
    assert snapshot(leftover) == before


def command(directory, *words):
    argv = [sys.executable, "-m", "vetlayer", *words, "--dir", str(directory)]
    done = subprocess.run(argv, capture_output=True, timeout=WAIT)
    assert done.returncode == 0, done.stderr
    return done.stdout, done.stderr


# Another process gets there first


def good(path):
    path.write_bytes(OTHER)
    path.chmod(0o600)


def readable_by_others(path):
    path.write_bytes(OTHER)
    path.chmod(0o644)


def too_short(path):
    path.write_bytes(OTHER[:31])
    path.chmod(0o600)


def empty(path):
    path.touch(0o600)


def symlink_to_a_good_one(path):
    good(path.parent.parent / "elsewhere")
    path.symlink_to(path.parent.parent / "elsewhere")


def dangling_symlink(path):
    path.symlink_to(path.parent / "nowhere")


def subfolder(path):
    path.mkdir()


def fifo(path):
    os.mkfifo(path)


def appearing_before_the_link(monkeypatch, make):
    """Run `make` on the name `salt` right before it is linked; returns the paths linked."""
    seen = []

    def link(source, target, **options):
        seen.append(source)
        make(target)
        os.link(source, target, **options)

    monkeypatch.setattr(record, "os", Seam(link=link))
    return seen


def test_a_salt_that_appears_before_the_link_is_the_one_returned(folder, monkeypatch):
    seen = appearing_before_the_link(monkeypatch, good)
    assert load_salt(folder) == OTHER
    assert len(seen) == 1
    assert_one_private_salt(folder, OTHER)


BAD = [
    readable_by_others,
    too_short,
    empty,
    symlink_to_a_good_one,
    dangling_symlink,
    subfolder,
    fifo,
]


@pytest.mark.parametrize("make", BAD)
def test_a_bad_salt_that_appears_before_the_link_is_refused_and_kept(folder, monkeypatch, make):
    after = []
    seen = appearing_before_the_link(
        monkeypatch, lambda path: (make(path), after.append(snapshot(path)))
    )
    with pytest.raises(SaltRefused):
        load_salt(folder)
    assert len(seen) == 1
    assert names(folder) == ["salt"]
    assert [snapshot(folder / "salt")] == after


def test_a_process_that_starts_while_another_makes_the_salt_makes_its_own(folder):
    with gates() as gate:
        slow = gate.start("made", "load", folder)
        with ended(slow):
            gate.wait_for(slow, timeout=WAIT)
            salt = load_salt(folder)
            gate.open()
            out, _ = slow.communicate(timeout=WAIT)
    assert out.split() == [salt.hex().encode()]
    assert_one_private_salt(folder, salt)


@pytest.mark.parametrize("stage", ["entry", "made", "written"])
def test_many_processes_in_one_new_folder_get_the_same_salt(tmp_path, stage):
    """In each folder all the processes come to `stage` and are released together."""
    rounds = [tmp_path / f"d{number}" for number in range(10)]
    with gates(len(rounds)) as gate:
        processes = [gate.start(stage, "load", *rounds) for _ in range(12)]
        with ended(*processes):
            for index in range(len(rounds)):
                gate.wait_for(*processes, timeout=WAIT)
                gate.open(index)
            answers = [p.communicate(timeout=WAIT)[0].decode().split() for p in processes]
    assert all(len(answer) == len(rounds) for answer in answers)
    refused = sum("SaltRefused" in told for told in zip(*answers, strict=True))
    assert refused == 0, f"a process was refused the salt in {refused} of {len(rounds)} folders"
    for directory, told in zip(rounds, zip(*answers, strict=True), strict=True):
        assert len(set(told)) == 1
        assert_one_private_salt(directory, bytes.fromhex(told[0]))


# Two proxies

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "bike-shop-test", "version": "1"},
    },
}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
CALL = {
    "jsonrpc": "2.0",
    "id": 2,
    "method": "tools/call",
    "params": {"name": "get_ticket_by_id", "arguments": {"ticket_id": 1}},
}
BIKESHOP_COMMAND = shlex.join([sys.executable, str(BIKESHOP)])


def talk(process):
    """One session with the bike shop through a started proxy; returns stderr."""

    def send(message):
        process.stdin.write(json.dumps(message).encode() + b"\n")
        process.stdin.flush()

    send(INITIALIZE)
    assert json.loads(read_line(process.stdout))["result"]["serverInfo"]["name"] == "bikeshop"
    send(INITIALIZED)
    send(CALL)
    answer = json.loads(read_line(process.stdout))
    assert answer["id"] == 2 and not answer["result"].get("isError")
    out, err = process.communicate(timeout=WAIT)
    assert out == b"" and process.returncode == 0
    return err


def run_bikeshop_session(directory):
    argv = [sys.executable, "-m", "vetlayer", "proxy", "--stdio", BIKESHOP_COMMAND]
    pipe = subprocess.PIPE
    process = subprocess.Popen(
        [*argv, "--dir", str(directory)], stdin=pipe, stdout=pipe, stderr=pipe
    )
    with ended(process):
        talk(process)


def args_hashes(directory):
    """The `args_hash` of the one tool call in each session file."""
    found = []
    for path in (directory / "sessions").glob("*.jsonl"):
        events = [json.loads(line) for line in path.read_text().splitlines()]
        assert events[-1]["kind"] == "session_end"
        (digest,) = [event["args_hash"] for event in events if "args_hash" in event]
        found.append(digest)
    return found


def assert_both_recorded_with_one_salt(directory, errors):
    assert SALT_OFF not in b"".join(errors)
    assert b"vetlayer proxy:" not in b"".join(errors)
    hashes = args_hashes(directory)
    assert len(hashes) == 2 and len(set(hashes)) == 1
    assert names(directory) == ["salt", "sessions"]
    assert os.lstat(directory / "salt").st_nlink == 1


def start_proxy(gate, stage, directory):
    return gate.start(stage, "proxy", "--stdio", BIKESHOP_COMMAND, "--dir", directory)


@pytest.mark.parametrize("stage", ["made", "linked"])
def test_a_proxy_that_starts_while_another_makes_the_salt_records_too(tmp_path, stage):
    """The second proxy runs a whole session while the first is held at `stage`."""
    directory = tmp_path / "new"
    with gates() as held, gates() as unused:
        first = start_proxy(held, stage, directory)
        with ended(first):
            held.wait_for(first, timeout=WAIT)
            second = start_proxy(unused, "free", directory)
            with ended(second):
                errors = [talk(second)]
            held.open()
            errors.append(talk(first))
    assert_both_recorded_with_one_salt(directory, errors)


@pytest.mark.parametrize("stage", ["entry", "made", "written"])
def test_two_proxies_released_together_in_a_new_folder_both_record(tmp_path, stage):
    directory = tmp_path / "new"
    with gates() as gate:
        pair = [start_proxy(gate, stage, directory) for _ in range(2)]
        with ended(*pair):
            gate.wait_for(*pair, timeout=WAIT)
            gate.open()
            errors = [talk(process) for process in pair]
    assert_both_recorded_with_one_salt(directory, errors)


# Steps that fail


def open_files():
    """The regular files this process has open: descriptor, device and inode of each.

    Pipes and sockets are left out, and the inode tells a reused descriptor number from the
    file that had it before, so what other tests in the process open or close does not count.
    """
    found = set()
    for name in os.listdir("/dev/fd"):
        try:
            status = os.fstat(int(name))
        except OSError:
            continue  # the descriptor that listed the folder
        if stat.S_ISREG(status.st_mode):
            found.add((int(name), status.st_dev, status.st_ino))
    return found


@pytest.mark.parametrize(
    ("step", "number"),
    [
        ("open", errno.EACCES),
        ("open", errno.EEXIST),
        ("write", errno.ENOSPC),
        ("write", errno.EIO),
        ("fsync", errno.EIO),
        ("fsync", errno.EINVAL),
        ("link", errno.EPERM),
        ("link", errno.ENOTSUP),
        ("link", errno.EMLINK),
        ("link", errno.ENOSPC),
    ],
)
def test_a_step_that_fails_is_an_os_error_and_leaves_nothing(folder, monkeypatch, step, number):
    monkeypatch.setattr(record, "os", Seam(**{step: failing(number)}))
    before = open_files()
    with pytest.raises(OSError) as caught:
        load_salt(folder)
    assert open_files() - before == set()
    assert caught.value.errno == number
    assert names(folder) == []


def test_a_close_that_fails_is_an_os_error_and_leaves_nothing(folder, monkeypatch):
    def close(descriptor):
        os.close(descriptor)
        raise OSError(errno.EIO, "close")

    monkeypatch.setattr(record, "os", Seam(close=close))
    with pytest.raises(OSError):
        load_salt(folder)
    assert names(folder) == []


def test_a_short_write_is_continued(folder, monkeypatch):
    sizes = []

    def write(descriptor, data):
        sizes.append(os.write(descriptor, data[:5]))
        return sizes[-1]

    monkeypatch.setattr(record, "os", Seam(write=write))
    salt = load_salt(folder)
    assert sizes == [5, 5, 5, 5, 5, 5, 2]
    assert_one_private_salt(folder, salt)


def test_a_write_that_takes_nothing_is_an_error_and_not_an_endless_loop(folder, monkeypatch):
    calls = []

    def write(_descriptor, _data):
        calls.append(None)
        assert len(calls) < 100, "the write is repeated without end"
        return 0

    monkeypatch.setattr(record, "os", Seam(write=write))
    with pytest.raises(OSError):
        load_salt(folder)
    assert names(folder) == []


@pytest.mark.parametrize("number", [errno.EACCES, errno.ENOENT])
def test_a_temporary_file_that_cannot_be_removed_does_not_lose_the_salt(
    folder, monkeypatch, number
):
    monkeypatch.setattr(record, "os", Seam(unlink=failing(number)))
    salt = load_salt(folder)
    monkeypatch.undo()
    assert len(names(folder)) == 2
    assert (folder / "salt").read_bytes() == salt == load_salt(folder)


def test_the_failure_reported_is_the_first_one_not_the_removal(folder, monkeypatch):
    seam = Seam(link=failing(errno.EPERM), unlink=failing(errno.EACCES))
    monkeypatch.setattr(record, "os", seam)
    with pytest.raises(OSError) as caught:
        load_salt(folder)
    assert caught.value.errno == errno.EPERM


def test_the_file_is_flushed_and_closed_before_the_link(folder, monkeypatch):
    done = []

    def logged(name):
        def call(*arguments, **options):
            done.append(name)
            return getattr(os, name)(*arguments, **options)

        return call

    steps = ("open", "write", "fsync", "close", "link", "unlink")
    monkeypatch.setattr(record, "os", Seam(**{name: logged(name) for name in steps}))
    load_salt(folder)
    assert done == list(steps)


@pytest.mark.parametrize("stage", ["link-fails", "write-fails", "fsync-fails"])
def test_a_proxy_that_cannot_make_the_salt_relays_without_recording(folder, stage):
    assert stage in FAILURES
    assert through_a_failure(folder, stage, "echo", b"{}\n") == (0, b"{}\n", OFF)
    assert names(folder) == []
    assert through_a_failure(folder, stage, "exit3")[0] == 3


def test_a_proxy_that_cannot_remove_the_temporary_file_records(folder):
    assert through_a_failure(folder, "unlink-fails", "echo", b"{}\n") == (0, b"{}\n", b"")
    assert len(list((folder / "sessions").glob("*.jsonl"))) == 1


def through_a_failure(directory, stage, mode, data=b""):
    pid_file = directory.parent / "upstream.pid"
    argv = [sys.executable, str(SCRIPT), stage, "0", "", "proxy", "--stdio"]
    try:
        done = subprocess.run(
            [*argv, upstream_command(mode), "--dir", str(directory)],
            input=data,
            capture_output=True,
            env={**os.environ, "PROXY_PID_FILE": str(pid_file)},
            timeout=WAIT,
        )
    finally:
        kill_pid_file(pid_file)
    return done.returncode, done.stdout, done.stderr


# The folder and the umask


@pytest.mark.parametrize("umask", [0, 0o022, 0o077])
def test_the_mode_is_0600_under_any_usual_umask(folder, umask):
    previous = os.umask(umask)
    try:
        salt = load_salt(folder)
    finally:
        os.umask(previous)
    assert_one_private_salt(folder, salt)


def test_an_existing_salt_is_read_before_anything_is_made(folder, monkeypatch):
    good(folder / "salt")
    opened = []

    def open_(path, flags, *rest, **options):
        opened.append(flags & os.O_CREAT)
        return os.open(path, flags, *rest, **options)

    monkeypatch.setattr(record, "os", Seam(open=open_))
    assert load_salt(folder) == OTHER
    assert opened == [0]


@pytest.mark.skipif(ROOT, reason="root writes to any folder")
def test_a_folder_that_cannot_be_written_gives_its_salt_and_does_not_get_a_new_one(folder):
    good(folder / "salt")
    folder.chmod(0o500)
    try:
        assert load_salt(folder) == OTHER
        folder.chmod(0o700)
        (folder / "salt").unlink()
        folder.chmod(0o500)
        with pytest.raises(PermissionError):
            load_salt(folder)
    finally:
        folder.chmod(0o700)
    assert names(folder) == []


@pytest.mark.skipif(ROOT, reason="root searches any folder")
def test_a_folder_that_cannot_be_searched_is_not_reported_as_a_bad_salt(folder):
    good(folder / "salt")
    folder.chmod(0o600)
    try:
        with pytest.raises(PermissionError):
            load_salt(folder)
    finally:
        folder.chmod(0o700)
