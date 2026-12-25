"""How a guarded session ends: no line of the proxy's own stands on a line the server left
unfinished, and the endings of `test_proxy_ending.py` hold with the guard on."""

import contextlib
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest
import test_proxy_ending as endings
from guard_proxy_support import Session, call, config, line, ping
from proxy_support import (
    WAIT,
    wait_until,
)
from test_guard import Clock

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Timings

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


# The server's stream ends inside a line: no line of the proxy's own is written after it

UNFINISHED = {"under the cap": '{"partial":', "over the cap": '{"partial":"' + "u" * 2 * CAP}


@pytest.mark.parametrize("size", UNFINISHED)
def test_no_answer_is_written_after_the_servers_stream_ended_inside_a_line(
    tmp_path, monkeypatch, size
):
    """The guard gives its decision about a guarded call only once the server's stream has
    ended, and the client has the server's unfinished last line."""
    monkeypatch.setattr(stdio, "MAX_LINE", CAP)
    release = threading.Event()
    real = Guard.decide_line

    def decide_line(guard, text, max_line):
        if b"delete_ticket" in text:
            assert release.wait(WAIT)
        return real(guard, text, max_line)

    monkeypatch.setattr(Guard, "decide_line", decide_line)
    with Session(tmp_path, config(), answers={"5": {"last": UNFINISHED[size]}}) as session:
        session.works(100)
        # One write, so the relay reads both lines before the server's stream can end.
        session.send(line(ping(5)) + line(call("delete_ticket", ARGS, 1)))
        session.forwarded.append(line(ping(5)))
        session.shown.append(UNFINISHED[size].encode())
        wait_until(lambda: not pump_alive("out"), what="the end of the server's stream")
        release.set()
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)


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
