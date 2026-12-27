"""The two locks of the guarded relay: the lines of the server and the lines of the proxy reach
a slow client whole, and no two threads are ever inside the guard."""

import contextlib
import json
import os
import threading
from collections.abc import Iterator

import pytest
from guard_proxy_support import Session, call, config, held_token, line, ping
from proxy_support import WAIT, wait_until
from test_proxy_guard_ending import answer_waits
from test_proxy_guard_tool_list import DELETE, answer, as_server, extended, listing

from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts

ARGS = {"ticket_id": 7}


class Room:
    """A stretch of code that one thread at a time is to be in."""

    def __init__(self) -> None:
        self.inside: list[str] = []  # the threads in it now
        self.crowded = False  # two threads were in it at once
        self.entered = threading.Event()
        self.settled = threading.Event()  # a second thread came in, or was seen to wait outside

    @contextlib.contextmanager
    def visit(self) -> Iterator[None]:
        name = threading.current_thread().name
        self.inside.append(name)
        if len(self.inside) > 1:
            self.crowded = True
            self.settled.set()
        self.entered.set()
        try:
            yield
        finally:
            self.inside.remove(name)


class Door:
    """A lock of the relay, which says when a thread finds it taken."""

    def __init__(self, room: Room) -> None:
        self.room = room
        self.lock = threading.Lock()

    def acquire(self, timeout: float = -1) -> bool:
        if self.lock.acquire(blocking=False):
            return True
        self.room.settled.set()
        return self.lock.acquire(timeout=timeout)

    def release(self) -> None:
        self.lock.release()

    def locked(self) -> bool:
        return self.lock.locked()

    def __enter__(self) -> None:
        self.acquire()

    def __exit__(self, *_: object) -> None:
        self.release()


def put_a_door(monkeypatch, lock: str, room: Room) -> None:
    """Every guarded relay made from now on has a `Door` as its lock `lock`."""
    real = stdio._GuardedRelay.__init__

    def init(relay, *args, **options):
        real(relay, *args, **options)
        setattr(relay, lock, Door(room))

    monkeypatch.setattr(stdio._GuardedRelay, "__init__", init)


# The writers to the client


class SlowReader(Session):
    """A client that reads nothing until `reading` is set, and then in small pieces."""

    def __init__(self, *args: object, **options: object) -> None:
        super().__init__(*args, **options)  # type: ignore[arg-type]
        self.reading = threading.Event()

    def _read(self) -> None:
        self.reading.wait()
        while True:
            chunk = os.read(self.out_r, 4096)
            with self._arrived:
                self._received += chunk
                self._eof = not chunk
                self._arrived.notify_all()
            if not chunk:
                return

    def _cleanup(self) -> None:
        self.reading.set()
        super()._cleanup()


def test_server_lines_larger_than_the_pipe_and_held_answers_reach_a_slow_client_whole(
    tmp_path, monkeypatch
):
    """The write of the server's first line blocks inside the line, because the pipe is full. An
    answer of the proxy is due then, and the client begins to read only after that."""
    room = Room()
    waiting = answer_waits(monkeypatch)
    real = stdio._write_all

    def write_all(descriptor, data, stop):
        if descriptor != session.out_w:
            return real(descriptor, data, stop)
        with room.visit():
            return real(descriptor, data, stop)

    monkeypatch.setattr(stdio, "_write_all", write_all)
    served = [letter * 300_000 for letter in "abcde"]
    calls = 20
    with SlowReader(tmp_path, config(), answers={"5": served}) as session:
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        assert room.entered.wait(WAIT)
        for number in range(calls):
            session.send(line(call("delete_ticket", {"ticket_id": number}, 1000 + number)))
        wait_until(lambda: waiting.is_set() or room.crowded, what="the first answer to be due")
        session.reading.set()
        got = [session.read_line() for _ in range(len(served) + calls)]
        outcome = session.finish(compare_out=False)
    nothing_else = b"".join(got) == session.out
    assert nothing_else
    from_server = [text.encode() + b"\n" for text in served]
    whole = [text for text in got if text[:1] != b"{"] == from_server
    assert whole  # a comparison of its own, so that a failure prints no line of this length
    own = [text for text in got if text[:1] == b"{"]
    assert [json.loads(text)["id"] for text in own] == [1000 + n for n in range(calls)]
    for number, text in enumerate(own):
        held_token(text, 1000 + number)
    assert not room.crowded
    assert outcome.guard == GuardCounts(held=calls)


def test_a_server_line_that_is_due_inside_the_write_of_an_answer_comes_after_the_answer(
    tmp_path, monkeypatch
):
    """The write of an answer stops part of the way, as it does when the pipe is full, and goes
    on only when the thread that relays the server waits for the lock or is writing too."""
    room = Room()
    put_a_door(monkeypatch, "writing", room)
    real = stdio._write_all

    def write_all(descriptor, data, stop):
        if descriptor != session.out_w:
            return real(descriptor, data, stop)
        with room.visit():
            if threading.current_thread().name == "vetlayer-proxy-in":
                assert real(descriptor, data[: len(data) // 2], stop) == "ok"
                assert room.settled.wait(WAIT)
                data = data[len(data) // 2 :]
            return real(descriptor, data, stop)

    monkeypatch.setattr(stdio, "_write_all", write_all)
    pieces = ["a line of ", "the server\n"]
    answers = {"5": {"pieces": pieces, "gates": str(tmp_path / "gates")}}
    with Session(tmp_path, config(), answers=answers) as session:
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        wait_until((session.gates / "wrote-0").exists, what="the first part of the server's line")
        assert not room.entered.is_set()
        session.send(line(call("delete_ticket", ARGS, 1)))
        assert room.entered.wait(WAIT)
        (session.gates / "go-0").touch()
        got = [session.read_line(), session.read_line()]
        outcome = session.finish(compare_out=False)
    assert not room.crowded
    assert got[1] == "".join(pieces).encode()
    held_token(got[0], 1)
    assert outcome.guard == GuardCounts(held=1)


# The guard


@pytest.mark.parametrize("first", ["a decision", "a tool list"])
def test_a_decision_and_a_tool_list_are_never_inside_the_guard_together(
    tmp_path, monkeypatch, first
):
    """Whichever of the two comes first stays inside the guard until the other has come in too
    or waits for the lock."""
    room = Room()
    put_a_door(monkeypatch, "deciding", room)
    real_decide, real_list = Guard.decide_line, Guard.tool_list_answer

    def decide_line(guard, text, max_line):
        if b"delete_ticket" not in text:
            return real_decide(guard, text, max_line)
        with room.visit():
            assert room.settled.wait(WAIT)
            return real_decide(guard, text, max_line)

    def tool_list_answer(guard, message):
        with room.visit():
            assert room.settled.wait(WAIT)
            return real_list(guard, message)

    monkeypatch.setattr(Guard, "decide_line", decide_line)
    monkeypatch.setattr(Guard, "tool_list_answer", tool_list_answer)
    message = answer([DELETE])
    text = as_server(message) + "\n"
    pieces = {"pieces": [text[:20], text[20:]], "gates": str(tmp_path / "gates")}
    with Session(tmp_path, config(), answers={"1": pieces}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        wait_until((session.gates / "wrote-0").exists, what="the first part of the tool list")
        if first == "a tool list":
            (session.gates / "go-0").touch()
            assert room.entered.wait(WAIT)
        session.send(line(call("delete_ticket", ARGS, 2)))
        if first == "a decision":
            assert room.entered.wait(WAIT)
            (session.gates / "go-0").touch()
        got = {session.read_line(), session.read_line()}
        outcome = session.finish(compare_out=False)
    got.remove(extended(message))
    held_token(got.pop(), 2)
    assert not room.crowded
    assert outcome.guard == GuardCounts(held=1, lists_extended=1)
