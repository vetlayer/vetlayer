"""The guarded relay's queue to the recorder holds whole lines, so it is bounded by bytes too.

A line the queue does not take is a lost line: the relay goes on as if nothing had happened,
the recorder is told once, before anything later is handed over, and the proxy's answer to a
lost line is not handed over either.
"""

import json
import os
import threading

import pytest
from guard_proxy_support import Session, call, config, line, ping, stub_line
from proxy_support import WAIT
from test_guard import Clock

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Timings
from vetlayer.record import Recorder

MIB = 1024 * 1024
ARGS = {"ticket_id": 7}


class Told:
    """Stands in for the recorder and writes down what it is told."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def message(self, sender, message, **decided) -> None:
        request_id = message.get("id") if type(message) is dict else None
        self.calls.append(("message", sender, request_id, decided))

    def lost(self, side) -> None:
        self.calls.append(("lost", side))

    def note(self, what) -> None:
        self.calls.append(("note", what))

    def close(self, reason) -> None:
        self.calls.append(("close", reason))


@pytest.fixture
def relay(tmp_path, monkeypatch):
    """A guarded relay that is never run: its queue takes 4 items and 200 bytes of lines."""
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 4)
    monkeypatch.setattr(stdio, "CHUNK", 50)
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    made = stdio._GuardedRelay(
        ["unused"],
        in_r,
        out_w,
        tmp_path,
        Timings(),
        NO_KEEP,
        DEFAULT_MAX_FILE_BYTES,
        config(),
        Clock(),
    )
    made.recorder = Told()
    made.worker = threading.Thread(target=made._work, daemon=True)
    yield made
    made.finish.set()
    if made.worker.is_alive():
        made.worker.join(WAIT)
    for descriptor in (in_r, in_w, out_r, out_w, made.wake_r, made.wake_w):
        os.close(descriptor)


def drain(relay) -> list[tuple]:
    """Run the worker to the end of the queue; what the recorder was told."""
    relay.worker.start()
    relay.finish.set()
    relay.worker.join(WAIT)
    assert not relay.worker.is_alive()
    return relay.recorder.calls


def sized(request_id: int, size: int) -> bytes:
    """A ping of exactly `size` bytes, without a newline."""
    bare = line({**ping(request_id), "params": {"p": ""}})[:-1]
    data = bare.replace(b'"p":""', b'"p":"' + b"x" * (size - len(bare)) + b'"')
    assert len(data) == size
    return data


# Refusals first


def test_a_line_that_would_pass_the_byte_bound_is_not_taken(relay):
    assert relay._queue_line("client", sized(1, 199), None, None) is True
    assert relay._queue_line("client", sized(2, 199), None, None) is False
    assert relay.waiting == 199 and relay.queue.qsize() == 1
    assert [call[:3] for call in drain(relay)] == [("message", "client", 1), ("close", "close")]
    assert relay.waiting == 0


def test_the_bound_is_passed_by_one_byte_and_not_by_none(relay):
    assert relay._queue_line("client", sized(1, 198), None, None) is True
    assert relay._queue_line("client", b"", None, None) is True
    assert relay._queue_line("client", b"{}", None, None) is True
    assert relay.waiting == 200
    assert relay._queue_line("client", b"7", None, None) is False
    assert relay._queue_line("client", b"", None, None) is True
    assert relay.waiting == 200 and relay.queue.qsize() == 4


def test_a_line_longer_than_the_whole_bound_is_taken_when_nothing_is_waiting(relay):
    assert relay._queue_line("client", sized(1, 500), None, None) is True
    assert relay.waiting == 500
    assert relay._queue_line("client", b"", None, None) is False
    assert relay._queue_line("proxy", b"{}", None, None) is False
    assert relay.waiting == 500 and relay.queue.qsize() == 1


def test_the_count_of_items_bounds_the_queue_as_before(relay):
    for _ in range(4):
        assert relay._queue_line("client", b"7", None, None) is True
    assert relay._queue_line("client", b"7", None, None) is False
    assert relay.waiting == 4 and relay.queue.qsize() == 4


def test_a_line_over_the_limit_weighs_nothing(relay):
    assert relay._queue_line("client", sized(1, 200), None, None) is True
    assert relay._queue_line("client", stdio.OVERSIZE, "refused", "unreadable") is True
    assert relay.waiting == 200
    assert drain(relay) == [("message", "client", 1, {}), ("lost", "client"), ("close", "close")]


def test_a_line_that_is_not_taken_is_counted_and_told_before_anything_later(relay):
    relay.verdict = (None, None)
    relay._hand_over(sized(1, 120), "upstream", b"")
    relay._hand_over(sized(2, 120), "upstream", b"")
    relay._hand_over(sized(3, 60), "upstream", b"")
    assert relay.drops == {"client": 1, "server": 0}
    assert drain(relay) == [
        ("lost", "client"),
        ("message", "client", 1, {}),
        ("message", "client", 3, {}),
        ("close", "close"),
    ]
    assert relay.waiting == 0


def test_the_answer_to_a_line_that_is_not_taken_is_not_handed_over_either(relay):
    relay.verdict = (None, None)
    relay._hand_over(sized(1, 120), "upstream", b"")
    relay.verdict = ("held", None)
    relay._hand_over(sized(2, 120), "client", b'{"id":2}\n')  # the answer alone would fit
    relay._hand_over(b'{"id":3}', "client", b"{}\n")
    assert relay.drops == {"client": 1, "server": 0}
    assert drain(relay) == [
        ("lost", "client"),
        ("message", "client", 1, {}),
        ("message", "client", 3, {"guard": "held", "cause": None}),
        ("message", "proxy", None, {}),
        ("close", "close"),
    ]
    assert relay.waiting == 0


def test_an_answer_the_queue_does_not_take_leaves_its_call_recorded_and_is_not_counted(relay):
    relay.verdict = ("refused", "used")
    relay._hand_over(sized(1, 198), "client", b'{"id":1,"result":{}}\n')
    assert relay.drops == {"client": 0, "server": 0} and relay.queue.qsize() == 1
    assert drain(relay) == [
        ("message", "client", 1, {"guard": "refused", "cause": "used"}),
        ("close", "close"),
    ]
    assert relay.waiting == 0


# Through a session


def test_two_lines_of_nine_mebibytes_with_the_worker_held_back_lose_one(tmp_path, monkeypatch):
    """The relay forwards both and both are answered; the recording holds the first."""
    entered, release = threading.Event(), threading.Event()
    real = Recorder.message
    relays = []
    real_run = stdio._GuardedRelay.run

    def message(self, sender, message, **decided):
        if sender == "client" and type(message) is dict and message.get("id") == 100:
            entered.set()
            release.wait(WAIT)
        return real(self, sender, message, **decided)

    def run(self):
        relays.append(self)
        return real_run(self)

    monkeypatch.setattr(Recorder, "message", message)
    monkeypatch.setattr(stdio._GuardedRelay, "run", run)
    big = [sized(number, 9 * MIB) + b"\n" for number in (1, 2)]
    try:
        with Session(tmp_path, config()) as session:
            session.works(100)
            assert entered.wait(WAIT)
            session.passes(big[0], stub_line(1, "ping"))
            session.passes(big[1], stub_line(2, "ping"))
            session.held(line(call("delete_ticket", ARGS, 3)), 3)  # a short line still fits
            release.set()
            session.works(101)
            outcome = session.finish()
    finally:
        release.set()
    assert outcome.guard == GuardCounts(held=1)
    assert outcome.dropped == 1 and outcome.failures == 0
    (path,) = (session.directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    end = events[-1]
    assert end["kind"] == "session_end" and end["lost"] == {"client": 1, "server": 0}
    assert end["pairing_stopped"]["client"]["cause"] == "lost"
    requests = [event["id"] for event in events if event["kind"] == "request"]
    assert requests == [100, 1, 3, 101]
    assert [event.get("reason") for event in events if event["kind"] == "other"] == ["lost"]
    # The loss is told before anything the worker had not handed over yet, the first long
    # line included.
    lost_at = [event.get("reason") for event in events].index("lost")
    assert lost_at < [event.get("id") for event in events].index(1)
    answers = [event for event in events if event.get("from") == "proxy"]
    assert [(event["id"], event["unpaired"]) for event in answers] == [(3, "gap")]
    (relay,) = relays
    assert relay.waiting == 0 and relay.queue.qsize() == 0
    assert relay.drops == {"client": 1, "server": 0}


def test_the_waiting_bytes_are_exact_after_a_session(tmp_path, monkeypatch):
    relays = []
    real_run = stdio._GuardedRelay.run

    def run(self):
        relays.append(self)
        return real_run(self)

    monkeypatch.setattr(stdio._GuardedRelay, "run", run)
    with Session(tmp_path, config()) as session:
        for number in range(40):
            session.works(number)
            session.held(
                line(call("delete_ticket", {"ticket_id": number}, 1000 + number)), 1000 + number
            )
        session.dropped(b"not json\n")
        session.works(999)
        outcome = session.finish()
    assert outcome.dropped == 0 and outcome.guard == GuardCounts(held=40, dropped=1)
    (relay,) = relays
    assert relay.waiting == 0 and relay.queue.qsize() == 0


def test_a_fault_while_handing_a_line_over_does_not_stop_or_change_the_relay(tmp_path, monkeypatch):
    """The recorder's side fails open: the guard's decisions are carried out all the same."""

    def boom(self, sender, line, guard, cause):
        raise RuntimeError("the queue is broken")

    monkeypatch.setattr(stdio._GuardedRelay, "_queue_line", boom)
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        session.dropped(b"not json\n")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, dropped=1)
    assert outcome.failures == 4 and outcome.dropped == 4
