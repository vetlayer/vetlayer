"""The guarded relay's queue to the recorder: lines bounded by weight, chunks by count.

A decided line and the proxy's own answer to it are one item. An item the queue does not take is
a lost line: the relay goes on as if nothing had happened, and the recorder is told, before
anything later is handed over. Short lines are not lost because there are many of them.
"""

import dataclasses
import os
import threading
from typing import NamedTuple

import pytest
from guard_proxy_support import (
    Session,
    call,
    config,
    held_token,
    line,
    ping,
    recorded,
    stub_line,
)
from proxy_support import WAIT
from test_guard import Clock

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Timings
from vetlayer.record import Recorder
from vetlayer.report import make_report

MIB = 1024 * 1024
ARGS = {"ticket_id": 7}


class Told:
    """Stands in for the recorder and writes down what it is told."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def message(self, sender, message, **decided) -> None:
        request_id = message.get("id") if type(message) is dict else None
        self.calls.append(("message", sender, request_id, decided))

    def lost(self, side, **told) -> None:
        word = told.get("guard")
        self.calls.append(("lost", side, word, told.get("cause")) if word else ("lost", side))

    def guard_incomplete(self, count=1) -> None:
        self.calls.append(("incomplete", count))

    def note(self, what) -> None:
        self.calls.append(("note", what))

    def close(self, reason, guard_passed_on=None) -> None:
        self.calls.append(("close", reason))
        self.guard_passed_on = guard_passed_on


@pytest.fixture
def relay(tmp_path, monkeypatch):
    """A guarded relay that is never run: its queue takes 4 chunks of the server, and lines
    that weigh 200 together, where a line weighs 10 more than its bytes."""
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 4)
    monkeypatch.setattr(stdio, "CHUNK", 50)
    monkeypatch.setattr(stdio, "LINE_OVERHEAD", 10)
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


def client_answer(request_id: int) -> bytes:
    """An answer of the client, as the guard passes it on."""
    return b'{"jsonrpc":"2.0","id":%d,"result":{}}' % request_id


def over(relay, line: object, answer: bytes | None = None, verdict=(None, None)) -> None:
    """Hand a decided line over, with the proxy's answer to it if there is one."""
    relay.verdict = verdict
    relay._hand_over(line, "upstream" if answer is None else "client", answer or b"")


# Refusals first


def test_a_line_that_would_pass_the_bound_is_not_taken_and_the_bound_itself_is(relay):
    over(relay, sized(1, 120))  # 130 with the overhead
    over(relay, sized(2, 61))
    assert relay.queue.weight == 130 and relay.drops == {"client": 1, "server": 0}
    over(relay, sized(3, 60))
    assert relay.queue.weight == 200 and relay.drops == {"client": 1, "server": 0}
    over(relay, b"7")
    assert relay.queue.weight == 200 and relay.drops == {"client": 2, "server": 0}
    assert drain(relay) == [
        ("lost", "client"),
        ("message", "client", 1, {}),
        ("message", "client", 3, {}),
        ("close", "close"),
    ]
    assert relay.queue.weight == 0


def test_a_line_longer_than_the_whole_bound_is_taken_when_no_line_waits(relay):
    relay._record("server", b"{}\n")  # a chunk of the server is no line that waits
    over(relay, sized(1, 500))
    assert relay.queue.weight == 510 and relay.drops["client"] == 0
    over(relay, b"7")
    assert relay.queue.weight == 510 and relay.drops["client"] == 1


def test_lines_are_bounded_by_weight_and_not_by_a_count_of_chunks(relay):
    for _ in range(18):
        over(relay, b"7")
    assert relay.queue.weight == 18 * 11 and relay.drops["client"] == 0
    over(relay, b"7")
    assert relay.queue.weight == 18 * 11 and relay.drops["client"] == 1


def test_the_answer_weighs_with_its_line(relay):
    over(relay, sized(1, 60), b"a" * 30, ("held", None))
    assert relay.queue.weight == 100
    over(relay, sized(2, 60), b"a" * 31, ("held", None))  # the line alone would fit
    assert relay.queue.weight == 100 and relay.drops["client"] == 1
    over(relay, sized(3, 60), b"a" * 30, ("held", None))
    assert relay.queue.weight == 200 and relay.queue.qsize() == 2


def test_a_line_over_the_limit_weighs_the_overhead(relay):
    over(relay, sized(1, 180))
    over(relay, stdio.OVERSIZE, None, ("refused", "unreadable"))
    assert relay.queue.weight == 200
    assert drain(relay) == [
        ("message", "client", 1, {}),
        ("lost", "client", "refused", "unreadable"),  # the word of the line that was decided
        ("close", "close"),
    ]
    assert relay.queue.weight == 0


def test_the_lines_do_not_use_up_the_room_of_the_servers_chunks(relay):
    over(relay, sized(1, 190))
    for _ in range(5):
        relay._record("server", b"{}\n")
    assert relay.queue.qsize() == 5 and relay.queue.chunks == 4
    assert relay.drops == {"client": 0, "server": 1}


def test_the_servers_chunks_do_not_use_up_the_room_of_the_lines(relay):
    for _ in range(5):
        relay._record("server", b"{}\n")
    over(relay, sized(1, 90))
    over(relay, sized(2, 90))
    assert relay.queue.weight == 200 and relay.queue.chunks == 4
    assert relay.drops == {"client": 0, "server": 1}


def test_the_order_is_kept_over_both_sides(relay):
    relay._record("server", b'{"id":1}\n')
    over(relay, b'{"id":2}')
    relay._note_upstream_stdin_closed()
    relay._record("server", b'{"id":3}\n')
    over(relay, b'{"id":4}', b'{"id":4}\n', ("held", None))
    over(relay, b'{"id":5}')
    assert drain(relay) == [
        ("message", "server", 1, {}),
        ("message", "client", 2, {}),
        ("note", "upstream_stdin_closed"),
        ("message", "server", 3, {}),
        ("message", "client", 4, {"guard": "held", "cause": None}),
        ("message", "proxy", 4, {}),
        ("message", "client", 5, {}),
        ("close", "close"),
    ]
    assert (relay.queue.weight, relay.queue.chunks, relay.queue.qsize()) == (0, 0, 0)


def test_a_line_is_queued_before_anything_it_causes_is_written(relay, monkeypatch):
    """So its answer, which can come at once, is never recorded ahead of it. A forwarded line,
    the answer of the proxy to a held call and a confirmed call, in that order."""
    monkeypatch.setattr(stdio, "CHUNK", 5_000)
    writes = []

    def write_all(descriptor, data, stop):
        writes.append((descriptor, bytes(data), relay.queue.qsize()))
        return "ok"

    monkeypatch.setattr(stdio, "_write_all", write_all)
    monkeypatch.setattr(
        stdio._Relay, "_to_child", lambda _, sink, data: write_all(sink, data, None)
    )
    server, client = -1, relay.client_out

    def send(message: dict) -> None:
        assert relay._client_lines(server, [line(message)[:-1]], b"\n", 5_000) is True

    send(ping(1))
    send(call("delete_ticket", ARGS, 2))
    token = held_token(writes[-1][1], 2)
    send(call("delete_ticket", {**ARGS, "confirm_token": token}, 3))
    assert [(where, waiting) for where, _, waiting in writes] == [
        (server, 1),
        (client, 2),
        (server, 3),
    ]
    assert relay.counts() == GuardCounts(held=1, confirmed=1)


def test_a_line_that_is_not_taken_is_told_before_anything_later_and_its_answer_is_lost_too(relay):
    """The line and the answer are recorded together or not at all, and a pair is one loss."""
    over(relay, sized(1, 120))
    over(relay, b'{"id":2}', b"x" * 60 + b"\n", ("held", None))  # each of the two would fit
    over(relay, b'{"id":3}', b"{}\n", ("refused", "used"))
    assert relay.drops == {"client": 1, "server": 0}
    assert drain(relay) == [
        ("lost", "client", "held", None),  # the pair is one loss, and it has the word
        ("message", "client", 1, {}),
        ("message", "client", 3, {"guard": "refused", "cause": "used"}),
        ("message", "proxy", None, {}),
        ("close", "close"),
    ]
    assert relay.queue.weight == 0


@pytest.mark.parametrize("blank", [b"", b" ", b"\r", b" \t \r"])
def test_a_blank_line_is_not_queued_and_is_not_lost(relay, blank):
    relay._seen(blank + b"\n" + b"7\n")
    over(relay, blank)
    over(relay, b"7")
    assert relay.queue.qsize() == 1 and relay.drops == {"client": 0, "server": 0}
    assert relay.lines_not_recorded() == 1  # the line that still waits
    assert drain(relay) == [("message", "client", None, {}), ("close", "close")]
    assert relay.lines_not_recorded() == 0


@pytest.mark.parametrize("line", [b"\x0b", b"\x0c", b"\xc2\xa0", b"\x00"])
def test_a_line_that_is_no_json_white_space_is_queued(relay, line):
    over(relay, line)
    assert relay.queue.qsize() == 1


# Through a session


class Held(NamedTuple):
    relays: list  # the relays that were run
    entered: threading.Event  # the worker has the ping with id 100 in hand and waits
    release: threading.Event


@pytest.fixture
def held_back(monkeypatch):
    """The recorder's worker stops at the client's ping with id 100 until it is released."""
    held = Held([], threading.Event(), threading.Event())
    real_message, real_run = Recorder.message, stdio._GuardedRelay.run

    def message(self, sender, message, **decided):
        if sender == "client" and type(message) is dict and message.get("id") == 100:
            held.entered.set()
            held.release.wait(WAIT)
        return real_message(self, sender, message, **decided)

    def run(self):
        held.relays.append(self)
        return real_run(self)

    monkeypatch.setattr(Recorder, "message", message)
    monkeypatch.setattr(stdio._GuardedRelay, "run", run)
    yield held
    held.release.set()


def notification(number: int) -> bytes:
    params = {"progressToken": 1, "progress": number}
    return line({"jsonrpc": "2.0", "method": "notifications/progress", "params": params})


def burst(session: Session, held: Held, data: bytes) -> None:
    """Send `data` in one piece while the worker is held back; it is all decided and forwarded
    when this returns, and the worker goes on."""
    session.works(100)
    assert held.entered.wait(WAIT)
    session.send(data)
    session.forwarded.append(data)
    session.works(101)
    held.release.set()


NOTHING_STOPPED = {"client": None, "server": None}
NOTHING_LOST = {"client": 0, "server": 0}


@pytest.mark.parametrize("count", [1_000, 20_000])
def test_a_burst_of_short_lines_is_recorded_whole_with_a_slow_worker(tmp_path, held_back, count):
    with Session(tmp_path, config()) as session:
        burst(session, held_back, b"".join(notification(number) for number in range(count)))
        outcome = session.finish()
    assert outcome.dropped == 0 and outcome.failures == 0 and outcome.guard == GuardCounts()
    events = recorded(session)
    kinds = [event["kind"] for event in events]
    assert kinds.count("notification") == count
    assert events[-1]["lost"] == NOTHING_LOST and events[-1]["pairing_stopped"] == NOTHING_STOPPED
    assert events[-1]["dropped"] == 0
    answered = [event["id"] for event in events if event["kind"] == "response"]
    assert answered == [100, 101] and all("unpaired" not in event for event in events)


def test_a_burst_of_blank_lines_is_no_loss_and_leaves_the_pairing_intact(tmp_path, held_back):
    with Session(tmp_path, config()) as session:
        burst(session, held_back, b"\n" * 1_000 + b" \r\n" * 1_000)
        assert held_back.relays[0].drops == NOTHING_LOST
        outcome = session.finish()
    assert outcome.dropped == 0 and outcome.failures == 0
    events = recorded(session)
    assert [event["kind"] for event in events[1:-1]] == ["request", "response"] * 2
    assert events[-1]["lost"] == NOTHING_LOST and events[-1]["pairing_stopped"] == NOTHING_STOPPED
    assert all("unpaired" not in event for event in events)


def test_a_confirmed_write_after_a_thousand_notifications_is_recorded_as_confirmed(
    tmp_path, held_back
):
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        burst(session, held_back, b"".join(notification(number) for number in range(1_000)))
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": token}, 2)),
            line(call("delete_ticket", ARGS, 2)),
            stub_line(2, "tools/call"),
        )
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1) and outcome.dropped == 0
    calls = [event for event in recorded(session) if event.get("method") == "tools/call"]
    assert [(event["kind"], event.get("guard")) for event in calls] == [
        ("request", "held"),
        ("response", None),
        ("request", "confirmed"),
        ("response", None),
    ]
    found = make_report(session.directory).data["guard"]
    assert (found["held"], found["confirmed"]) == (1, 1)
    assert found["never_confirmed"]["never_confirmed"] == 0


def test_a_burst_past_the_bound_is_told_as_lost_and_the_relay_carries_every_line(
    tmp_path, held_back, monkeypatch
):
    monkeypatch.setattr(stdio, "LINE_OVERHEAD", stdio.CHUNK)  # room for 255 lines
    with Session(tmp_path, config()) as session:
        burst(session, held_back, b"".join(notification(number) for number in range(2_000)))
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        outcome = session.finish()  # compares what the server received with every line
    assert outcome.guard == GuardCounts(held=1) and outcome.failures == 0
    events = recorded(session)
    taken = [event["kind"] for event in events].count("notification")
    assert 255 <= taken < 2_000
    # The client sent the burst, two pings and a call; every line that was lost is counted once.
    asked = [event["kind"] for event in events if event.get("from") == "client"].count("request")
    assert outcome.dropped == 2_000 + 3 - taken - asked
    assert events[-1]["lost"]["client"] >= 1 and events[-1]["lost"]["server"] == 0
    assert events[-1]["pairing_stopped"]["client"]["cause"] == "lost"
    assert events[-1]["pairing_stopped"]["server"] is None
    assert held_back.relays[0].queue.weight == 0


def test_two_lines_of_nine_mebibytes_with_the_worker_held_back_lose_one(tmp_path, held_back):
    """The relay forwards both and both are answered; the recording holds the first."""
    big = [sized(number, 9 * MIB) + b"\n" for number in (1, 2)]
    with Session(tmp_path, config()) as session:
        session.works(100)
        assert held_back.entered.wait(WAIT)
        session.passes(big[0], stub_line(1, "ping"))
        session.passes(big[1], stub_line(2, "ping"))
        session.held(line(call("delete_ticket", ARGS, 3)), 3)  # a short line still fits
        held_back.release.set()
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)
    assert outcome.dropped == 1 and outcome.failures == 0
    events = recorded(session)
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
    (relay,) = held_back.relays
    assert (relay.queue.weight, relay.queue.chunks, relay.queue.qsize()) == (0, 0, 0)
    assert relay.drops == {"client": 1, "server": 0}


def test_the_waiting_weight_is_exact_after_a_session(tmp_path, held_back):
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
    (relay,) = held_back.relays
    assert (relay.queue.weight, relay.queue.chunks, relay.queue.qsize()) == (0, 0, 0)


def broken_queue(monkeypatch, *kinds: str) -> None:
    """The queue raises when an item of one of `kinds` is put into it."""
    real = stdio._LineQueue.put_nowait

    def boom(self, item):
        if item[0] in kinds:
            raise RuntimeError("the queue is broken")
        real(self, item)

    monkeypatch.setattr(stdio._LineQueue, "put_nowait", boom)


def test_a_fault_while_a_line_is_handed_over_is_a_loss_and_does_not_change_the_relay(
    tmp_path, monkeypatch
):
    """The recorder's side fails open: the guard's decisions are carried out all the same. The
    recorder is told of the loss, so nothing is paired with a line it did not get."""
    broken_queue(monkeypatch, "line")
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        session.dropped(b"not json\n")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, dropped=1)
    assert outcome.failures == 4 and outcome.dropped == 4
    events = recorded(session)
    end = events[-1]
    assert end["lost"]["client"] >= 1 and end["lost"]["server"] == 0
    assert end["pairing_stopped"]["client"]["cause"] == "lost"
    lost_at = [event.get("reason") for event in events].index("lost")
    answers = [event for event in events if event["kind"] == "response"]
    assert [event["unpaired"] for event in answers] == ["gap", "gap"]
    assert lost_at < events.index(answers[0])


def test_a_fault_while_a_chunk_of_the_server_is_queued_is_a_loss_and_does_not_change_the_relay(
    tmp_path, monkeypatch
):
    broken_queue(monkeypatch, "chunk")
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)
    assert outcome.failures >= 1 and outcome.dropped == 2
    end = recorded(session)[-1]
    assert end["lost"]["server"] >= 1 and end["lost"]["client"] == 0
    assert end["pairing_stopped"]["server"]["cause"] == "lost"


def test_the_pieces_around_a_chunk_of_the_server_that_a_fault_lost_are_never_joined(
    relay, monkeypatch
):
    """The chunk that is lost ends inside a line, and so does the one before it: the start of
    line 2 and the end of line 3 would read as a line the server never sent."""
    real = stdio._LineQueue.put_nowait

    def put_nowait(self, item):
        if item[0] == "chunk" and b"boom" in item[2]:
            raise RuntimeError("the queue is broken")
        real(self, item)

    monkeypatch.setattr(stdio._LineQueue, "put_nowait", put_nowait)
    relay._record("server", b'{"id":1}\n{"id":')
    relay._record("server", b'2,"p":"boom"}\n{"id":')
    relay._record("server", b'3}\n{"id":4}\n')
    assert drain(relay) == [
        ("lost", "server"),
        ("message", "server", 1, {}),
        ("message", "server", 4, {}),
        ("close", "close"),
    ]
    assert relay.failures == 1 and relay.lines_not_recorded() == 2


def test_a_fault_while_the_note_is_queued_leaves_the_note_to_the_worker(relay, monkeypatch):
    broken_queue(monkeypatch, "note")
    relay._note_upstream_stdin_closed()
    assert relay.failures == 1
    assert drain(relay) == [("note", "upstream_stdin_closed"), ("close", "close")]


# Lines that were read and never decided


@pytest.fixture
def no_server(relay):
    """The write end of a pipe that nobody reads, as the child's closed stdin is."""
    reader, writer = os.pipe()
    os.close(reader)
    relay.client_in = os.dup(relay.client_in)  # the relay closes it when the write fails
    yield writer
    os.close(writer)


UPSTREAM_CLOSED = ("note", "upstream_stdin_closed")


def test_the_lines_after_a_failed_write_to_the_server_are_told_as_lost_after_the_note(
    relay, no_server
):
    lines = [client_answer(1), client_answer(2), b"", client_answer(3)]
    relay._record("server", b'{"id":9}\n')
    relay._seen(b"\n".join(lines) + b"\n")
    assert relay._client_lines(no_server, lines, b"\n", 1000) is False
    assert drain(relay) == [
        ("message", "server", 9, {}),
        ("message", "client", 1, {}),
        UPSTREAM_CLOSED,
        ("lost", "client"),
        ("close", "close"),
    ]
    assert relay.lines_not_recorded() == 2  # the blank line is in no count


@pytest.mark.parametrize("rest", [[], [b""], [b" \r", b""]])
def test_no_loss_is_told_when_nothing_but_blank_lines_follows_a_failed_write(
    relay, no_server, rest
):
    lines = [client_answer(1), *rest]
    relay._seen(b"\n".join(lines) + b"\n")
    assert relay._client_lines(no_server, lines, b"\n", 1000) is False
    assert drain(relay) == [("message", "client", 1, {}), UPSTREAM_CLOSED, ("close", "close")]
    assert relay.lines_not_recorded() == 0


def test_the_lines_after_an_answer_that_could_not_be_written_are_told_as_lost(relay, monkeypatch):
    monkeypatch.setattr(stdio, "CHUNK", 5_000)  # room for the proposal and a line beside it
    relay.stop_out.set()
    lines = [line(call("delete_ticket", ARGS, 1))[:-1], b'{"id":2}']
    relay._seen(b"\n".join(lines) + b"\n")
    assert relay._client_lines(-1, lines, b"\n", 1000) is False
    told = drain(relay)
    assert [entry[:3] for entry in told] == [
        ("message", "client", 1),
        ("message", "proxy", 1),
        ("lost", "client"),
        ("close", "close"),
    ]
    assert relay.lines_not_recorded() == 1


def test_a_loss_the_queue_has_no_room_for_is_told_all_the_same(relay, no_server):
    lines = [sized(1, 200), b'{"id":2}']
    relay._seen(b"\n".join(lines) + b"\n")
    assert relay._client_lines(no_server, lines, b"\n", 1000) is False
    told = drain(relay)
    assert told[0] == ("lost", "client") and told.count(("lost", "client")) == 1
    assert relay.lines_not_recorded() == 1


# The server's stream in the guarded worker


def test_the_piece_of_a_line_that_a_dropped_chunk_cut_is_not_told_at_the_end(relay):
    for number in (1, 2, 3):
        relay._record("server", b'{"id":%d}\n' % number)
    relay._record("server", b'{"id":4}\n{"id":')
    relay._record("server", b"5}\n")
    assert relay.drops == {"client": 0, "server": 1}
    assert drain(relay) == [
        ("lost", "server"),
        *(("message", "server", number, {}) for number in (1, 2, 3, 4)),
        ("close", "close"),
    ]
    assert relay.lines_not_recorded() == 1


def test_the_servers_unfinished_last_line_is_told(relay):
    relay._record("server", b'{"id":1}\n{"id"')
    relay._record("server", b":2}")
    assert drain(relay) == [
        ("message", "server", 1, {}),
        ("message", "server", 2, {}),
        ("close", "close"),
    ]
    assert relay.lines_not_recorded() == 0


def test_a_chunk_of_the_server_that_cannot_be_cut_into_lines_is_told_as_lost(relay, monkeypatch):
    real = stdio.LineSplitter.feed

    def feed(self, data):
        if b"boom" in data:
            raise RuntimeError("the splitter is broken")
        return real(self, data)

    monkeypatch.setattr(stdio.LineSplitter, "feed", feed)
    relay._record("server", b'{"id":1}\n{"id":')
    relay._record("server", b'2,"p":"boom"}\n{"id":')
    relay._record("server", b'3}\n{"id":4}\n')
    assert drain(relay) == [
        ("message", "server", 1, {}),
        ("lost", "server"),
        ("message", "server", 4, {}),
        ("close", "close"),
    ]
    assert relay.failures == 1 and relay.lines_not_recorded() == 2


# What is told and counted about the client's lines


def test_the_clients_unfinished_last_line_is_counted_until_it_is_told(relay):
    relay._seen(b'{"id":1}\n{"id"')
    relay._seen(b":2}")
    over(relay, b'{"id":1}')
    over(relay, b'{"id":2}')
    assert relay.lines_not_recorded() == 2
    drain(relay)
    assert relay.lines_not_recorded() == 0


def test_a_line_without_a_real_decision_is_not_told_with_the_verdict_of_the_line_before(
    tmp_path, monkeypatch
):
    """A decision of a kind there is none of goes nowhere, and the recording says that it was
    refused for a fault, whatever became of the line before it."""
    real = Guard.decide_line

    def decide_line(guard, text, max_line):
        decision = real(guard, text, max_line)
        return dataclasses.replace(decision, kind="allow") if b'"id":2' in text else decision

    monkeypatch.setattr(Guard, "decide_line", decide_line)
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.dropped(line(ping(2)))
        session.held(line(call("delete_ticket", ARGS, 3)), 3)
        session.dropped(line(ping(2)))
        session.works(5)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, dropped=2)
    told = [
        (event.get("id"), event.get("guard"), event.get("cause"))
        for event in recorded(session)
        if event.get("from") == "client"
    ]
    assert told == [
        (1, None, None),
        (2, "refused", "internal"),
        (3, "held", None),
        (2, "refused", "internal"),
        (5, None, None),
    ]


def test_a_guarded_session_that_fails_is_closed_with_the_reason_error(tmp_path, monkeypatch, capfd):
    def boom(self):
        raise RuntimeError("the supervisor is broken")

    monkeypatch.setattr(stdio._GuardedRelay, "_supervise", boom)
    with Session(tmp_path, config(), has_child=False) as session:
        session.finish(code=1)
    events = recorded(session)
    assert events[-1]["kind"] == "session_end" and events[-1]["reason"] == "error"
    assert capfd.readouterr().err == stdio.DIAGNOSTICS["internal"] + "\n"
