"""How a proxied session ends: nothing the child wrote is lost to a slow client, nothing is left."""

import os
import shlex
import signal
import sys
import threading
import time
from pathlib import Path

import pytest
from proxy_support import (
    WAIT,
    alive,
    argv_for,
    assert_dead,
    drive_full,
    kill_group,
    kill_pid_file,
    read_all,
    read_line,
    read_pid,
    running_proxy,
    upstream_command,
    wait_until,
)

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import Timings, relay_stdio

FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=0.5)
RESPONSE_SIZE = 150000 + len(b'{"jsonrpc":"2.0","id":1,"result":{"x":""}}\n')


def drive(mode, data, directory, timings=FAST, **options):
    return drive_full(relay_stdio, argv_for(mode), data, directory, timings, **options)


# A slow client loses nothing


def test_a_response_is_whole_when_the_client_reads_long_after_the_child_exited(tmp_path):
    driven = drive("tail", b"", tmp_path / "d", read_delay=1.5)
    assert len(driven.out) == RESPONSE_SIZE
    assert driven.outcome.code == 0


def test_a_slow_reader_gets_a_whole_line_and_exit_0_after_the_client_closed_its_input(tmp_path):
    driven = drive("big", b"question\n", tmp_path / "d", read_pause=0.04)
    assert driven.out == b"x" * 2_000_000 + b"\n"
    assert driven.outcome.code == 0
    assert driven.elapsed > FAST.grace + FAST.drain  # it really was slow


def test_a_child_that_answers_long_after_client_eof_still_gets_its_answer_through(tmp_path):
    driven = drive("late", b"question\n", tmp_path / "d")
    assert driven.out == b"late-answer\n"
    assert driven.outcome.code == 0
    assert driven.elapsed >= 1.0 > 3 * FAST.grace


def test_a_child_that_ignores_eof_is_left_to_the_client_while_the_client_reads(tmp_path):
    pid_file = tmp_path / "pid"
    results = []
    out_r, out_w = os.pipe()
    in_r, in_w = os.pipe()
    os.close(in_w)  # the client has closed its input at once

    def run() -> None:
        results.append(relay_stdio(argv_for("stubborn"), in_r, out_w, tmp_path / "d", timings=FAST))

    os.environ["PROXY_PID_FILE"] = str(pid_file)
    runner = threading.Thread(target=run)
    runner.start()
    pid = None
    reader = os.fdopen(out_r, "rb", buffering=0)
    try:
        assert read_line(reader) == b"ready\n"
        pid = read_pid(pid_file)
        time.sleep(3 * (FAST.grace + FAST.kill_after))
        assert runner.is_alive()
        assert alive(pid)
    finally:
        if pid is not None:
            kill_group(pid)
        else:
            kill_pid_file(pid_file)
        runner.join(WAIT)
        os.environ.pop("PROXY_PID_FILE", None)
        reader.close()
        os.close(out_w)
        os.close(in_r)
    assert not runner.is_alive()
    assert results[0].code == 128 + 9


def test_the_end_comes_within_grace_and_kill_after_of_the_client_being_gone(tmp_path):
    driven = drive(
        "stubborn", b"", tmp_path / "d", close_reader_after=b"ready\n", pid_file=tmp_path / "pid"
    )
    assert driven.outcome.code == 128 + 9
    assert driven.elapsed < FAST.grace + FAST.kill_after + 10


# Non-blocking descriptors


def test_a_non_blocking_client_stdout_loses_nothing(tmp_path):
    data = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n' * 20000
    driven = drive("echo", data, tmp_path / "d", nonblocking_out=True, read_pause=0.001)
    assert driven.out == data


def test_a_non_blocking_client_stdin_is_not_taken_for_eof(tmp_path):
    pieces = [b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'] * 4
    driven = drive("echo", pieces, tmp_path / "d", nonblocking_in=True, pieces_pause=0.2)
    assert driven.out == b"".join(pieces)


# Descriptors


def test_a_descriptor_that_is_not_open_is_refused_before_anything_starts(tmp_path, capfd):
    out_r, out_w = os.pipe()
    closed = os.open(os.devnull, os.O_RDONLY)
    os.close(closed)
    try:
        outcome = relay_stdio(argv_for("echo"), closed, out_w, tmp_path / "d", timings=FAST)
        assert outcome.code == 2
        outcome = relay_stdio(argv_for("echo"), out_r, closed, tmp_path / "d", timings=FAST)
        assert outcome.code == 2
    finally:
        os.close(out_r)
        os.close(out_w)
    assert capfd.readouterr().err == (stdio.DIAGNOSTICS["streams_closed"] + "\n") * 2
    assert not (tmp_path / "d").exists()


def test_descriptors_above_1024_are_relayed(tmp_path):
    driven = drive("echo", b"hello\n" * 10, tmp_path / "d", wide_descriptors=True)
    assert driven.out == b"hello\n" * 10


# The child closes its stdin and keeps running


def test_when_the_child_closes_its_stdin_the_client_gets_a_broken_pipe_and_still_all_output(
    tmp_path,
):
    data = b"y" * (4 * 1024 * 1024)
    driven = drive("nostdin", data, tmp_path / "d")
    assert driven.written is False
    assert driven.failed_at is not None  # the client's write failed with EPIPE, not a hang
    assert driven.sent < 1024 * 1024
    assert driven.elapsed - driven.failed_at > 0.3  # while the child was still running
    assert driven.out.startswith(b"ready\n")
    assert driven.out.count(b"line\n") == 50
    assert driven.outcome.code == 5


# Process groups


def wrapper_command(script: Path, pid_file: Path) -> str:
    inner = shlex.join([sys.executable, str(script), str(pid_file)])
    return shlex.join(["/bin/sh", "-c", inner + "; exit 0"])


SERVER = """
import os, signal, sys, time
open(sys.argv[1], "w").write(str(os.getpid()))
if len(sys.argv) > 2:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
os.write(1, b"ready\\n")
while True:
    time.sleep(1)
"""


@pytest.mark.parametrize("stubborn", [False, True])
def test_a_server_started_by_a_wrapper_is_gone_when_the_proxy_is_signalled(stubborn, tmp_path):
    script = tmp_path / "server.py"
    script.write_text(SERVER)
    grandchild_file = tmp_path / "gpid"
    command = wrapper_command(script, grandchild_file)
    if stubborn:
        command = command.replace("; exit 0", " stubborn; exit 0")
    with running_proxy(command, tmp_path / "d", tmp_path / "pid") as proc:
        assert read_line(proc.stdout) == b"ready\n"
        grandchild = read_pid(grandchild_file, "server.py")
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=WAIT) == 128 + signal.SIGTERM
    try:
        assert_dead(grandchild)
    finally:
        if alive(grandchild):
            kill_group(grandchild)


def test_a_server_started_by_a_wrapper_is_gone_when_the_client_stops_reading(tmp_path):
    script = tmp_path / "server.py"
    script.write_text(
        SERVER.replace('os.write(1, b"ready\\n")', "pass").replace(
            "while True:\n    time.sleep(1)",
            "while True:\n    os.write(1, b'{\"a\":1}\\n')\n    time.sleep(0.02)",
        )
    )
    grandchild_file = tmp_path / "gpid"
    with running_proxy(
        wrapper_command(script, grandchild_file), tmp_path / "d", tmp_path / "p"
    ) as proc:
        assert read_line(proc.stdout).startswith(b"{")
        grandchild = read_pid(grandchild_file, "server.py")
        proc.stdout.close()
        assert proc.wait(timeout=WAIT) == 0
    try:
        assert_dead(grandchild)
    finally:
        if alive(grandchild):
            kill_group(grandchild)


# A signal bounds the drain


def test_a_signal_ends_the_session_even_when_the_client_never_reads(tmp_path):
    with running_proxy(upstream_command("flood"), tmp_path / "d", tmp_path / "pid") as proc:
        pid = read_pid(tmp_path / "pid")
        wait_until(lambda: alive(pid), what="the upstream")
        time.sleep(0.5)  # the pipes are full: the proxy is blocked writing to the client
        started = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=WAIT) == 128 + signal.SIGTERM
        assert time.monotonic() - started < Timings().drain + Timings().kill_after + 5
    assert_dead(pid)


def test_the_slow_client_test_through_the_command(tmp_path):
    """150 kB after a pause longer than the signal path's drain, through the real command."""
    with running_proxy(upstream_command("tail"), tmp_path / "d", tmp_path / "pid") as proc:
        assert_dead(read_pid(tmp_path / "pid"))
        time.sleep(Timings().drain + 2)
        out = read_all(proc.stdout)
        assert proc.wait(timeout=WAIT) == 0
    assert len(out) == RESPONSE_SIZE


def test_write_stops_when_asked(tmp_path):
    r, w = os.pipe()
    try:
        stop = threading.Event()
        stop.set()
        assert stdio._write_all(w, b"data", stop) == "stopped"
        assert stdio._write_all(w, b"data", threading.Event()) == "ok"
        assert os.read(r, 10) == b"data"
        os.close(r)
        assert stdio._write_all(w, b"data", threading.Event()) == "gone"
    finally:
        os.close(w)


def test_a_signal_ends_the_childs_group_at_once_and_not_after_the_drain(tmp_path):
    """With a long drain and grace, the child is gone as soon as the signal is handled."""
    pid_file = tmp_path / "pid"
    slow = Timings(grace=60, kill_after=60, drain=60, recorder=1)
    driven = drive(
        "sleeper",
        b"",
        tmp_path / "d",
        slow,
        eof=False,
        pid_file=pid_file,
        signal_after=b"ready\n",
    )
    assert driven.outcome.code == 128 + signal.SIGTERM
    assert driven.elapsed < 30
    assert_dead(read_pid(pid_file))
