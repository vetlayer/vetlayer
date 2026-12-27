"""How a guarded session ends: no line of the proxy's own stands on a line the server left
unfinished, and the endings of `test_proxy_ending.py` hold with the guard on."""

import contextlib
import errno
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest
import test_proxy_ending as endings
from guard_proxy_support import (
    SHOP_UPSTREAM,
    Session,
    assert_nothing_held,
    call,
    config,
    held_token,
    line,
    ping,
    started_relays,
)
from proxy_support import (
    WAIT,
    Driven,
    argv_for,
    assert_dead,
    drive_full,
    kill_pid_file,
    read_line,
    read_pid,
    running_proxy,
    wait_until,
)
from test_guard import Clock
from test_proxy_session_file import events

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Outcome, Timings, relay_stdio

ARGS = {"ticket_id": 7}
CAP = 256
GUARD_TABLE = '[guard]\ntools = ["delete_ticket"]\n'


def pump_alive(name: str) -> bool:
    """True while the relay's thread that reads the client ("in") or the server ("out") runs."""
    return any(
        thread.name == f"vetlayer-proxy-{name}" and thread.is_alive()
        for thread in threading.enumerate()
    )


def answer_waits(monkeypatch) -> threading.Event:
    """An event that is set when an answer of the proxy has found the writers' lock taken: the
    relay looks at the client's reader only after a wait for the lock."""
    waiting = threading.Event()
    real = stdio._Relay._reader_gone

    def reader_gone(relay):
        if threading.current_thread().name == "vetlayer-proxy-in":
            waiting.set()
        return real(relay)

    monkeypatch.setattr(stdio._Relay, "_reader_gone", reader_gone)
    return waiting


class Ends(NamedTuple):
    relay: stdio._GuardedRelay
    client_in: int  # the client writes here
    client_out: int  # and reads here


@contextlib.contextmanager
def guarded_relay(tmp_path: Path, argv: list[str], timings: Timings) -> Iterator[Ends]:
    """A guarded relay between two pipes, for a test that drives it from inside."""
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    relay = stdio._GuardedRelay(
        argv,
        in_r,
        out_w,
        tmp_path / "recording",
        timings,
        NO_KEEP,
        DEFAULT_MAX_FILE_BYTES,
        config(),
        Clock(),
    )
    try:
        yield Ends(relay, in_w, out_r)
    finally:
        for descriptor in (in_r, in_w, out_r, out_w, relay.wake_r, relay.wake_w):
            with contextlib.suppress(OSError):
                os.close(descriptor)


def decisions_wait(monkeypatch) -> tuple[threading.Event, list[bytes]]:
    """An event the guard waits for before it decides a line that names `delete_ticket`, and the
    lines it was asked to decide so far."""
    release = threading.Event()
    decided: list[bytes] = []
    real = Guard.decide_line

    def decide_line(guard, text, max_line):
        decided.append(text)
        if b"delete_ticket" in text:
            assert release.wait(WAIT)
        return real(guard, text, max_line)

    monkeypatch.setattr(Guard, "decide_line", decide_line)
    return release, decided


# The server's stream ends inside a line: no line of the proxy's own is written after it

UNFINISHED = {"under the cap": '{"partial":', "over the cap": '{"partial":"' + "u" * 2 * CAP}


@pytest.mark.parametrize("size", UNFINISHED)
def test_no_answer_is_written_after_the_servers_stream_ended_inside_a_line(
    tmp_path, monkeypatch, size
):
    """The guard gives its decision about a guarded call only once the server's stream has
    ended, and the client has the server's unfinished last line. The line after the call came in
    the same chunk, and the guard is not asked about it."""
    monkeypatch.setattr(stdio, "MAX_LINE", CAP)
    release, decided = decisions_wait(monkeypatch)
    with Session(tmp_path, config(), answers={"5": {"last": UNFINISHED[size]}}) as session:
        session.works(100)
        # One write, so the relay reads the three lines before the server's stream can end.
        lines = [line(ping(5)), line(call("delete_ticket", ARGS, 1)), line(ping(2))]
        session.send(b"".join(lines))
        session.forwarded.append(lines[0])
        session.shown.append(UNFINISHED[size].encode())
        wait_until(lambda: not pump_alive("out"), what="the end of the server's stream")
        release.set()
        outcome = session.finish()
    assert decided == [line(ping(100))[:-1], lines[0][:-1], lines[1][:-1]]
    assert outcome.guard == GuardCounts(held=1)
    assert outcome.failures == 0
    assert events(session.directory)[-1]["reason"] == "close"


def test_an_answer_that_waits_for_a_line_over_the_cap_is_not_written_when_the_stream_ends_in_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(stdio, "MAX_LINE", CAP)
    waiting = answer_waits(monkeypatch)
    last = UNFINISHED["over the cap"]
    answers = {"5": {"last": last, "gates": str(tmp_path / "gates")}}
    with Session(tmp_path, config(), answers=answers) as session:
        session.works(100)
        before = len(session.out)
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        session.shown.append(last.encode())
        wait_until(lambda: session.out[before:] == last.encode(), what="the unfinished line")
        session.send(line(call("delete_ticket", ARGS, 1)))
        assert waiting.wait(WAIT)
        (session.gates / "go-last").touch()
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)


def test_an_answer_that_is_not_written_after_the_stream_does_not_say_that_the_client_is_gone(
    tmp_path,
):
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        assert relay._whole_lines([b"one\n", b"two\n"]) == "ok"
        assert relay._own_to_client(b"own\n") == "ok"
        assert relay._whole_lines([b"unfin"]) == "ok"
        assert relay._own_to_client(b"own\n") == "stopped"
        assert os.read(client_out, 100) == b"one\ntwo\nown\nunfin"


# An answer that cannot be written


def write_fails_part_of_the_way(monkeypatch, descriptor: int, error: Exception) -> None:
    """The first write to `descriptor` takes 7 bytes, the second raises `error`, and every later
    one succeeds."""
    real = os.write
    outcomes = iter(["short", "fails"])

    def write(target, data):
        outcome = next(outcomes, "whole") if target == descriptor else "whole"
        if outcome == "fails":
            raise error
        return real(target, bytes(data)[:7] if outcome == "short" else data)

    monkeypatch.setattr(os, "write", write)


def test_no_answer_is_written_behind_a_server_line_whose_write_failed_part_of_the_way(
    tmp_path, monkeypatch
):
    """The error passes, as that of a full disk can: a later write would succeed."""
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        full = OSError(errno.ENOSPC, "no space")
        write_fails_part_of_the_way(monkeypatch, relay.client_out, full)
        assert relay._whole_lines([b"a line of the server\n"]) == "gone"
        assert relay._own_to_client(b"own\n") == "stopped"
        assert os.read(client_out, 100) == b"a line "


def test_no_answer_is_written_behind_a_server_line_whose_write_raised(tmp_path, monkeypatch):
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        write_fails_part_of_the_way(monkeypatch, relay.client_out, RuntimeError("not an OSError"))
        with pytest.raises(RuntimeError):
            relay._whole_lines([b"a line of the server\n"])
        assert relay._own_to_client(b"own\n") == "stopped"
        assert os.read(client_out, 100) == b"a line "


@pytest.mark.parametrize("size", ["under the cap", "over the cap"])
def test_no_server_line_is_written_behind_an_answer_whose_write_failed_part_of_the_way(
    tmp_path, monkeypatch, size
):
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        full = OSError(errno.ENOSPC, "no space")
        write_fails_part_of_the_way(monkeypatch, relay.client_out, full)
        assert relay._own_to_client(b"an answer of the proxy\n") == "gone"
        cap = 100 if size == "under the cap" else 5
        assert relay._server_chunk(b"a line of the server\n", bytearray(), cap) == "gone"
        assert os.read(client_out, 100) == b"an answ"


def test_no_server_line_is_written_behind_an_answer_whose_write_raised(tmp_path, monkeypatch):
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        write_fails_part_of_the_way(monkeypatch, relay.client_out, RuntimeError("not an OSError"))
        with pytest.raises(RuntimeError):
            relay._own_to_client(b"an answer of the proxy\n")
        assert relay._whole_lines([b"a line of the server\n"]) == "gone"
        assert os.read(client_out, 100) == b"an answ"


REST = {"under the cap": "the server\n", "over the cap": "u" * 2 * CAP + "\n"}


@pytest.mark.parametrize("size", REST)
@pytest.mark.parametrize("why", ["nobody reads", "an error that passes"])
def test_a_session_ends_the_same_whether_an_answer_could_not_be_written_for_long_or_once(
    tmp_path, monkeypatch, why, size
):
    """The server ends its line only after the write of the answer has failed. Nothing more is
    written to the client or decided, no lock stays held, and nothing is a failure. The line
    after the call was read with it and not decided: it is counted, and told as lost, once."""
    monkeypatch.setattr(stdio, "MAX_LINE", CAP)
    release, decided = decisions_wait(monkeypatch)
    release.set()
    pieces = {"pieces": ["a line of ", REST[size]], "gates": str(tmp_path / "gates")}
    with Session(tmp_path, config(), answers={"5": pieces}) as session:
        session.works(100)
        if why == "nobody reads":
            session.stop_reading()
        else:
            full = OSError(errno.ENOSPC, "no space")
            write_fails_part_of_the_way(monkeypatch, session.out_w, full)
            session.shown.append(b'{"jsonrpc"'[:7])
        lines = [line(ping(5)), line(call("delete_ticket", ARGS, 1)), line(ping(2))]
        session.send(lines[0])
        session.forwarded.append(lines[0])
        wait_until((session.gates / "wrote-0").exists, what="the first part of the server's line")
        session.send(lines[1] + lines[2])
        wait_until(lambda: not pump_alive("in"), what="the write of the answer to fail")
        (session.gates / "go-0").touch()
        outcome = session.finish()
    assert decided == [line(ping(100))[:-1], lines[0][:-1], lines[1][:-1]]
    over = 1 if size == "over the cap" else 0  # the server's line, when it is not recorded
    assert outcome == Outcome(0, dropped=1 + over, guard=GuardCounts(held=1))
    end = events(session.directory)[-1]
    assert end["reason"] == "close" and end["lost"] == {"client": 1, "server": over}


@pytest.mark.parametrize("why", ["nobody reads", "an error that passes"])
def test_a_session_ends_the_same_whether_a_server_line_could_not_be_written_for_long_or_once(
    tmp_path, monkeypatch, why
):
    """The guard gives its decision about a guarded call only once the write of a server line
    has failed. Nothing more is written to the client or decided, and nothing is a failure. The
    line after the call was read with it and not decided: it is counted, and told as lost, once."""
    release, decided = decisions_wait(monkeypatch)
    with Session(tmp_path, config(), answers={"5": "a line of the server"}) as session:
        session.works(100)
        if why == "nobody reads":
            session.stop_reading()
        else:
            full = OSError(errno.ENOSPC, "no space")
            write_fails_part_of_the_way(monkeypatch, session.out_w, full)
            session.shown.append(b"a line ")
        lines = [line(ping(5)), line(call("delete_ticket", ARGS, 1)), line(ping(2))]
        session.send(b"".join(lines))
        session.forwarded.append(lines[0])
        wait_until(lambda: not pump_alive("out"), what="the write of the server's line to fail")
        release.set()
        outcome = session.finish()
    assert decided == [line(ping(100))[:-1], lines[0][:-1], lines[1][:-1]]
    assert outcome == Outcome(0, dropped=1, guard=GuardCounts(held=1))
    end = events(session.directory)[-1]
    assert end["reason"] == "close" and end["lost"] == {"client": 1, "server": 0}


WRITES = {
    "an answer of the proxy": lambda relay: relay._own_to_client(b"an answer\n"),
    "a whole line": lambda relay: relay._server_chunk(b"a line of the server\n", bytearray(), 100),
    "a line that passes the cap": lambda relay: relay._server_chunk(b"a line of", bytearray(), 5),
    # The first piece is the 7 bytes that the first write takes.
    "a later piece of a line over the cap": lambda relay: [
        relay._server_chunk(piece, bytearray(), 5) for piece in (b"a line ", b"of the server")
    ],
}


@pytest.mark.parametrize("what", WRITES)
def test_a_write_to_the_client_that_raises_says_that_the_client_is_gone(
    tmp_path, monkeypatch, what
):
    with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
        write_fails_part_of_the_way(monkeypatch, relay.client_out, RuntimeError("not an OSError"))
        with pytest.raises(RuntimeError):
            WRITES[what](relay)
        assert relay.client_gone.is_set()
        assert len(os.read(client_out, 100)) == 7


def test_nothing_is_written_behind_a_later_piece_of_a_line_over_the_cap_whose_write_failed(
    tmp_path, monkeypatch
):
    """The write of the second piece fails once, with an error that passes. The rest of the line,
    another line and an answer of the proxy are due after it."""
    monkeypatch.setattr(stdio, "MAX_LINE", 5)
    failed = threading.Event()
    results = []
    real_write, real_chunk = os.write, stdio._GuardedRelay._server_chunk

    def write(target, data):
        if target == relay.client_out and bytes(data) == b"of the " and not failed.is_set():
            failed.set()
            raise OSError(errno.ENOSPC, "no space")
        return real_write(target, data)

    def server_chunk(relay, data, unfinished, cap):
        results.append(real_chunk(relay, data, unfinished, cap))
        return results[-1]

    monkeypatch.setattr(os, "write", write)
    monkeypatch.setattr(stdio._GuardedRelay, "_server_chunk", server_chunk)
    from_server, server = os.pipe()
    with (
        guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out),
        os.fdopen(from_server, "rb", buffering=0) as stdout,
    ):
        relay.child = SimpleNamespace(stdout=stdout)
        pump = threading.Thread(target=relay._pump_out, daemon=True)
        pump.start()
        try:
            os.write(server, b"a line ")
            assert select.select([client_out], [], [], WAIT)[0]
            assert os.read(client_out, 100) == b"a line "
            os.write(server, b"of the ")
            assert failed.wait(WAIT)
            with contextlib.suppress(BrokenPipeError):  # the relay reads the server no more
                os.write(server, b"server\nanother line\n")
        finally:
            os.close(server)
            pump.join(WAIT)
        assert not pump.is_alive()
        assert relay._own_to_client(b"an answer\n") == "stopped"
        assert not select.select([client_out], [], [], 0)[0]
        assert results == ["ok", "gone"]
        assert relay.client_gone.is_set()


@pytest.mark.parametrize(
    "error", [OSError(errno.ENOSPC, "no space"), RuntimeError("not one")], ids=["OSError", "other"]
)
@pytest.mark.parametrize(
    ("writer", "cap"),
    [("in", CAP), ("out", CAP), ("out", 3)],
    ids=["an answer", "a server line", "a server line over the cap"],
)
def test_a_failed_write_to_the_client_ends_the_session_by_the_grace_step_whatever_the_error(
    tmp_path, monkeypatch, writer, cap, error
):
    """The server writes one line, ignores the end of its input and is silent. The client stays
    connected at both ends, so nothing but the failed write can end the session."""
    monkeypatch.setattr(stdio, "MAX_LINE", cap)
    real = os.write
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("PROXY_PID_FILE", str(pid_file))

    def write(target, data):
        # The thread that relays the server writes to the client only, and the thread that
        # answers has nothing to forward here.
        if threading.current_thread().name == f"vetlayer-proxy-{writer}":
            raise error
        return real(target, data)

    monkeypatch.setattr(os, "write", write)
    timings = Timings(grace=0.3, kill_after=60.0, drain=5.0, recorder=30.0)
    outcomes = []
    with guarded_relay(tmp_path, argv_for("sleeper"), timings) as (relay, client_in, client_out):
        runner = threading.Thread(target=lambda: outcomes.append(relay.run()), daemon=True)
        runner.start()
        try:
            if writer == "in":
                assert select.select([client_out], [], [], WAIT)[0]
                assert os.read(client_out, 100) == b"ready\n"
                os.write(client_in, line(call("delete_ticket", ARGS, 1)))
            runner.join(WAIT)
            assert not runner.is_alive(), "the session did not end"
        finally:
            kill_pid_file(pid_file)
            runner.join(WAIT)
        assert relay.client_gone.is_set()
        assert not select.select([client_out], [], [], 0)[0]
        assert_nothing_held(relay)
    assert_dead(read_pid(pid_file))
    assert outcomes == [
        Outcome(
            128 + signal.SIGTERM,
            dropped=1 if cap == 3 else 0,  # a line over the cap is not recorded
            failures=0 if isinstance(error, OSError) else 1,
            guard=GuardCounts(held=1 if writer == "in" else 0),
        )
    ]
    assert events(tmp_path / "recording")[-1]["reason"] == "timeout"


@pytest.mark.parametrize("why", ["nobody reads", "the session is stopped"])
def test_no_line_after_a_call_is_decided_when_its_answer_could_not_be_written(tmp_path, why):
    sink_r, sink_w = os.pipe()
    try:
        with guarded_relay(tmp_path, ["unused"], endings.FAST) as (relay, _, client_out):
            if why == "nobody reads":
                os.close(client_out)
            else:
                relay.stop_out.set()
            lines = [line(call("delete_ticket", ARGS, 1))[:-1], line(ping(2))[:-1]]
            assert relay._client_lines(sink_w, lines, b"\n", 65536) is False
            assert relay.client_gone.is_set() is (why == "nobody reads")
            assert relay.counts() == GuardCounts(held=1)
        os.close(sink_w)
        assert os.read(sink_r, 100) == b""
    finally:
        os.close(sink_r)


def test_an_answer_that_waits_behind_a_blocked_write_gives_up_when_the_session_is_stopped(
    tmp_path, monkeypatch
):
    """The client never reads, so the write of a long server line blocks with the writers' lock
    held and an answer of the proxy waits for that lock. At a signal the thread that answers
    ends; the blocked write ends when the client closes its end."""
    waiting = answer_waits(monkeypatch)
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("PROXY_PID_FILE", str(pid_file))
    (tmp_path / "answers.json").write_text(json.dumps({"5": "s" * 1_000_000}))
    argv = [sys.executable, str(SHOP_UPSTREAM)]
    argv += [str(tmp_path / "upstream.log"), str(tmp_path / "answers.json")]
    timings = Timings(grace=60.0, kill_after=5.0, drain=0.1, recorder=30.0)
    outcomes = []
    with guarded_relay(tmp_path, argv, timings) as (relay, client_in, client_out):
        runner = threading.Thread(target=lambda: outcomes.append(relay.run()), daemon=True)
        runner.start()
        try:
            os.write(client_in, line(ping(5)))
            wait_until(relay.writing.locked, what="the write of the server's line")
            os.write(client_in, line(call("delete_ticket", ARGS, 1)))
            assert waiting.wait(WAIT)
            relay.signals.append(signal.SIGTERM)  # as the handler of a signal does
            runner.join(WAIT)
            assert not runner.is_alive()
            wait_until(lambda: not pump_alive("in"), timeout=20, what="the waiting thread to end")
            assert pump_alive("out")
        finally:
            kill_pid_file(pid_file)
            os.close(client_out)
            wait_until(lambda: not pump_alive("out"), what="the blocked write to end")
        assert_nothing_held(relay)
    assert_dead(read_pid(pid_file))
    assert outcomes[0].code == 128 + signal.SIGTERM
    assert outcomes[0].guard == GuardCounts(held=1)


def guarded_stdio(*args, **options) -> Outcome:
    """`relay_stdio` with the guard on, and a check of what the session left."""
    with started_relays() as relays:
        outcome = relay_stdio(*args, guard=config(), **options)
    (relay,) = relays
    assert_nothing_held(relay)
    return outcome


def drive_guarded(mode: str, data: object, directory: Path, **options) -> Driven:
    return drive_full(guarded_stdio, argv_for(mode), data, directory, endings.FAST, **options)


# An interrupt out of the clock


class Interrupt(BaseException):
    pass


def test_what_is_not_an_exception_ends_the_thread_and_nothing_more_is_forwarded(
    tmp_path, monkeypatch
):
    def interrupted() -> float:
        raise Interrupt

    seen = []
    with monkeypatch.context() as patched:
        patched.setattr(
            threading, "excepthook", lambda args: seen.append((args.exc_type, args.thread.name))
        )
        with Session(tmp_path, config(), clock=interrupted) as session:
            session.works(100)
            session.send(line(call("delete_ticket", ARGS, 1)) + line(ping(2)))
            wait_until(lambda: seen, what="the thread to end")
            outcome = session.finish()
    assert seen == [(Interrupt, "vetlayer-proxy-in")]
    assert outcome.guard == GuardCounts()


# The thread that reads the client fails

# The upstream of `Session`, which stays when its input has ended, and is silent.
STAYS = f"""
import signal, sys
sys.path.insert(0, {str(SHOP_UPSTREAM.parent)!r})
import shop_upstream
shop_upstream.main()
while True:
    signal.pause()
"""


@pytest.mark.parametrize("fault", [RuntimeError, Interrupt])
def test_a_fault_in_the_thread_that_reads_the_client_does_not_keep_the_session_when_it_leaves(
    tmp_path, monkeypatch, fault
):
    """The chunk the thread fails on and what the client sends after it are not forwarded. The
    server ignores the end of its input, so it is ended by the grace step."""
    failing = threading.Event()
    real = stdio.LineSplitter.feed

    def feed(splitter, data):
        if failing.is_set() and threading.current_thread().name == "vetlayer-proxy-in":
            raise fault
        return real(splitter, data)

    monkeypatch.setattr(stdio.LineSplitter, "feed", feed)
    script = tmp_path / "stays_upstream.py"
    script.write_text(STAYS)
    argv = [sys.executable, str(script), str(tmp_path / "upstream.log")]
    timings = Timings(grace=0.3, kill_after=60.0, drain=5.0, recorder=30.0)
    seen = []
    with monkeypatch.context() as patched:
        patched.setattr(threading, "excepthook", lambda args: seen.append(args.exc_type))
        with Session(tmp_path, config(), argv=argv, timings=timings) as session:
            session.works(100)
            failing.set()
            session.send(line(ping(1)) + line(call("delete_ticket", ARGS, 2)))
            wait_until(lambda: not pump_alive("in"), what="the thread to end")
            failing.clear()
            session.send(line(ping(3)))
            session.stop_reading()
            session.close()
            outcome = session.finish(code=128 + signal.SIGTERM)
    assert session.upstream == line(ping(100))
    assert seen == ([Interrupt] if fault is Interrupt else [])
    assert outcome.failures == (0 if fault is Interrupt else 1)
    assert outcome.guard == GuardCounts()
    assert events(session.directory)[-1]["reason"] == "timeout"


# The upstream closes its stdin


def test_the_upstream_closing_its_stdin_is_noted_once_in_order(tmp_path, monkeypatch):
    first = b'{"jsonrpc":"2.0","method":"notifications/first"}\n'
    gate = tmp_path / "go"
    monkeypatch.setenv("PROXY_GATE_FILE", str(gate))
    driven = drive_guarded(
        "closes",
        [first, b"\n" * (2 * 1024 * 1024)],
        tmp_path / "d",
        gate_after=b"notifications/before",
        on_write_failed=gate.touch,  # the note is queued before the client's write fails
    )
    assert driven.written is False
    assert b"notifications/after" in driven.out
    shown = [
        (e["kind"], e.get("from"), e.get("what"))
        for e in events(tmp_path / "d")
        if e["kind"] in ("notification", "note")
    ]
    assert shown == [
        ("notification", "client", None),
        ("notification", "server", None),
        ("note", None, "upstream_stdin_closed"),
        ("notification", "server", None),
    ]
    assert driven.outcome.guard == GuardCounts()


@pytest.mark.parametrize("tail", [b"", b"\n \r\n", b" ", b'{"unfinished'])
def test_what_was_read_after_the_upstream_closed_its_stdin_is_lost_and_counted(tmp_path, tail):
    """Three lines and `tail` arrive in one read. The first is recorded, as a line whose write
    fails is; the others were read and not decided. They are told as one loss, an unfinished
    line as another, and blank lines are none."""
    driven = drive_guarded(
        "nostdin",
        [b"", line(ping(1)) + line(ping(2)) + line(ping(3)) + tail],
        tmp_path / "d",
        gate_after=b"ready",
    )
    assert driven.outcome.guard == GuardCounts() and driven.outcome.failures == 0
    unfinished = b"unfinished" in tail
    assert driven.outcome.dropped == 2 + unfinished
    found = events(tmp_path / "d")
    of_client = [e for e in found if e.get("from") == "client" or e["kind"] == "note"]
    assert [(e["kind"], e.get("id"), e.get("reason")) for e in of_client] == [
        ("request", 1, None),
        ("note", None, None),
        ("other", None, "lost"),
    ]
    assert found[-1]["lost"] == {"client": 1 + unfinished, "server": 0}
    assert found[-1]["pairing_stopped"]["client"]["cause"] == "lost"


def test_an_unfinished_line_read_after_the_upstream_closed_its_stdin_is_lost_and_counted(
    tmp_path,
):
    driven = drive_guarded(
        "nostdin", [b"", line(ping(1)) + b'{"unfinished'], tmp_path / "d", gate_after=b"ready"
    )
    assert driven.outcome.dropped == 1
    assert events(tmp_path / "d")[-1]["lost"] == {"client": 1, "server": 0}


# The endings of `test_proxy_ending.py`, with the guard on. Not run again are the cases that
# relay a line the guard drops or that never ends, and those that no code of the guard is in.

IN_PROCESS = [
    endings.test_a_response_is_whole_when_the_client_reads_long_after_the_child_exited,
    endings.test_a_slow_reader_gets_a_whole_line_and_exit_0_after_the_client_closed_its_input,
    endings.test_a_child_that_answers_long_after_client_eof_still_gets_its_answer_through,
    endings.test_a_child_that_ignores_eof_is_left_to_the_client_while_the_client_reads,
    endings.test_the_end_comes_within_grace_and_kill_after_of_the_client_being_gone,
    endings.test_a_non_blocking_client_stdout_loses_nothing,
    endings.test_a_non_blocking_client_stdin_is_not_taken_for_eof,
    endings.test_a_signal_ends_the_childs_group_at_once_and_not_after_the_drain,
]


@pytest.mark.parametrize("ending", IN_PROCESS, ids=lambda ending: ending.__name__)
def test_a_session_ends_with_the_guard_on_as_it_does_without(tmp_path, monkeypatch, ending):
    outcomes = []

    def keep(*args, **options):
        outcomes.append(guarded_stdio(*args, **options))
        return outcomes[-1]

    monkeypatch.setattr(endings, "relay_stdio", keep)
    ending(tmp_path)
    assert len(outcomes) == 1 and type(outcomes[0].guard) is GuardCounts


def test_descriptors_above_1024_are_relayed_with_the_guard_on(tmp_path):
    data = line(ping(1)) * 10
    driven = drive_guarded("echo", data, tmp_path / "d", wide_descriptors=True)
    assert driven.out == data
    assert driven.outcome.guard == GuardCounts()


def test_through_the_command_a_wrapped_server_is_gone_when_the_proxy_is_signaled(
    tmp_path, monkeypatch
):
    held = guard_the_command(tmp_path, monkeypatch)
    endings.test_a_server_started_by_a_wrapper_is_gone_when_the_proxy_is_signalled(False, tmp_path)
    assert held == [1]


def test_through_the_command_a_wrapped_server_is_gone_when_the_client_stops_reading(
    tmp_path, monkeypatch
):
    held = guard_the_command(tmp_path, monkeypatch)
    endings.test_a_server_started_by_a_wrapper_is_gone_when_the_client_stops_reading(tmp_path)
    assert held == [1]


def guard_the_command(tmp_path: Path, monkeypatch) -> list[int]:
    """Put a config file with a `[guard]` table where `running_proxy` is given its `--dir`, and
    make a guarded call once the test has read the server's first line. The list that is
    returned gets the id of the call when it is held, which shows that the guard is on."""
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "config.toml").write_text(GUARD_TABLE)
    started: list[subprocess.Popen[bytes]] = []
    held: list[int] = []

    @contextlib.contextmanager
    def running(*args, **options) -> Iterator[subprocess.Popen[bytes]]:
        with running_proxy(*args, **options) as proc:
            started.append(proc)
            try:
                yield proc
            except BaseException:
                # Only when the test has failed: that the server is gone is what it checks.
                kill_pid_file(tmp_path / "gpid", "server.py")
                raise

    def read_first_line(stream) -> bytes:
        first = read_line(stream)
        (proc,) = started
        assert stream is proc.stdout
        os.write(proc.stdin.fileno(), line(call("delete_ticket", ARGS, 1)))
        deadline = time.monotonic() + WAIT
        answer = read_line(stream)
        while b'"jsonrpc"' not in answer:  # a line of the server, which writes on
            assert time.monotonic() < deadline, "timed out waiting for the held answer"
            answer = read_line(stream)
        held_token(answer, 1)
        held.append(1)
        return first

    monkeypatch.setattr(endings, "running_proxy", running)
    monkeypatch.setattr(endings, "read_line", read_first_line)
    return held
