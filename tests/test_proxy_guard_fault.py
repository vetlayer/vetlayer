"""A fault that ends the guarded relay's thread that reads the client.

Nothing more is forwarded, and the recording says that something of the client is missing: one
loss, whatever was raised and wherever, unless the line in hand has been counted as one already.
"""

import queue
import threading

import pytest
from guard_proxy_support import Session, call, config, line, ping, recorded, stub_line
from proxy_support import wait_until
from test_proxy_guard_ending import Interrupt, pump_alive

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts

ARGS = {"ticket_id": 7}
BOOM = line({**ping(5), "params": {"p": "boom"}})
IN_THREAD = "vetlayer-proxy-in"


@pytest.fixture(params=[MemoryError, Interrupt], ids=["an exception", "an interrupt"])
def fault(request, monkeypatch):
    """The class of what is raised. The thread's last words are kept off stderr."""
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    return request.param


def raises(monkeypatch, owner, name: str, error, when=lambda *args: True, times: int = 1) -> None:
    """`owner.name` raises `error` in the thread that reads the client, for the first `times`
    calls that `when` picks by their arguments."""
    real = getattr(owner, name)
    left = [times]

    def patched(*args):
        if threading.current_thread().name == IN_THREAD and left[0] and when(*args):
            left[0] -= 1
            raise error
        return real(*args)

    monkeypatch.setattr(owner, name, patched)


def fed_boom(_splitter, data) -> bool:
    return b"boom" in data


def written_boom(_relay, _descriptor, data) -> bool:
    return b"boom" in data


def queued_boom(_queue, item) -> bool:
    return item[0] == "line" and type(item[1]) is bytes and b"boom" in item[1]


def ended_by_a_fault(session: Session, data: bytes, dropped: int, failures: int) -> list[dict]:
    """Send `data`, on which the thread ends, and more lines after it. Nothing of either reaches
    the server (`finish` compares the bytes) or is held. Checks that one loss of the client is
    told; the events of the client between the start and the end."""
    session.works(100)
    session.send(data)
    wait_until(lambda: not pump_alive("in"), what="the thread that reads the client to end")
    session.send(line(ping(8)) + line(call("delete_ticket", ARGS, 9)))
    outcome = session.finish()
    assert outcome.guard == GuardCounts()
    assert (outcome.dropped, outcome.failures) == (dropped, failures)
    events = recorded(session)
    end = events[-1]
    assert end["kind"] == "session_end" and end["reason"] == "close"
    assert end["lost"] == {"client": 1, "server": 0}
    assert end["pairing_stopped"]["client"]["cause"] == "lost"
    assert end["pairing_stopped"]["server"] is None
    told = [event for event in events if event.get("from") == "client"]
    assert [event.get("reason") for event in told].count("lost") == 1
    return told


def failures_of(error: type[BaseException]) -> int:
    return int(issubclass(error, Exception))


def test_a_chunk_that_cannot_be_cut_into_lines_is_told_as_lost(tmp_path, monkeypatch, fault):
    raises(monkeypatch, stdio.LineSplitter, "feed", fault, fed_boom)
    with Session(tmp_path, config()) as session:
        told = ended_by_a_fault(session, BOOM + line(ping(6)), 2, failures_of(fault))
    assert [event.get("id") for event in told] == [100, None]


def test_an_unfinished_line_that_cannot_be_flushed_is_told_as_lost(tmp_path, monkeypatch, fault):
    raises(monkeypatch, stdio.LineSplitter, "flush", fault)
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.send(b'{"unfinished')
        outcome = session.finish()
    assert (outcome.dropped, outcome.failures) == (1, failures_of(fault))
    assert recorded(session)[-1]["lost"] == {"client": 1, "server": 0}


def test_a_fault_of_the_clock_is_a_loss_when_it_ends_the_thread(tmp_path, monkeypatch):
    """An exception out of the clock is caught where a line is decided; an interrupt is not."""
    monkeypatch.setattr(threading, "excepthook", lambda args: None)

    def interrupted() -> float:
        raise Interrupt

    with Session(tmp_path, config(), clock=interrupted) as session:
        held = line(call("delete_ticket", ARGS, 1))
        told = ended_by_a_fault(session, held + line(ping(2)), 2, 0)
    assert [event.get("id") for event in told] == [100, None]


def test_a_fault_of_the_write_is_told_after_the_line_it_was_for(tmp_path, monkeypatch, fault):
    """The line was handed over before the write; those after it were read and not decided."""
    raises(monkeypatch, stdio._Relay, "_to_child", fault, written_boom)
    with Session(tmp_path, config()) as session:
        data = BOOM + line(ping(6)) + line(ping(7))
        told = ended_by_a_fault(session, data, 2, failures_of(fault))
    assert [event.get("id") for event in told] == [100, 5, None]


def test_an_interrupt_while_a_line_is_queued_is_a_loss_and_the_line_is_not_forwarded(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    raises(monkeypatch, stdio._LineQueue, "put_nowait", Interrupt, queued_boom)
    with Session(tmp_path, config()) as session:
        told = ended_by_a_fault(session, BOOM, 1, 0)
    assert [event.get("id") for event in told] == [100, None]


@pytest.mark.parametrize("why", [queue.Full, RuntimeError])
def test_a_line_that_was_counted_as_lost_is_not_counted_again_when_its_write_fails(
    tmp_path, monkeypatch, fault, why
):
    raises(monkeypatch, stdio._LineQueue, "put_nowait", why, queued_boom)
    raises(monkeypatch, stdio._Relay, "_to_child", fault, written_boom)
    failures = failures_of(fault) + (why is RuntimeError)
    with Session(tmp_path, config()) as session:
        told = ended_by_a_fault(session, BOOM, 1, failures)
    assert [event.get("id") for event in told] == [100, None]


def test_a_line_that_was_counted_as_lost_does_not_hide_a_fault_on_a_later_one(
    tmp_path, monkeypatch, fault
):
    """The first line is not taken by the queue and is forwarded; the next chunk cannot be cut."""
    lost = line({**ping(4), "params": {"p": "lose me"}})
    raises(
        monkeypatch,
        stdio._LineQueue,
        "put_nowait",
        queue.Full,
        lambda _queue, item: item[0] == "line" and b"lose me" in item[1],
    )
    raises(monkeypatch, stdio.LineSplitter, "feed", fault, fed_boom)
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.passes(lost, stub_line(4, "ping"))
        session.send(BOOM)
        outcome = session.finish()
    assert (outcome.dropped, outcome.failures) == (2, failures_of(fault))
    assert recorded(session)[-1]["lost"] == {"client": 2, "server": 0}


def test_a_fault_that_ends_the_reader_does_not_give_the_loss_the_word_of_the_last_line(
    tmp_path, monkeypatch, fault
):
    """The line in hand was not decided, so what is told of it carries no word, though the line
    before it was held."""
    from test_proxy_guard_recording import LISTED, list_tools

    raises(monkeypatch, stdio.LineSplitter, "feed", fault, fed_boom)
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.send(BOOM)
        wait_until(lambda: not pump_alive("in"), what="the thread that reads the client to end")
        outcome = session.finish()
    assert outcome.dropped >= 1
    events = recorded(session)
    lost = [e for e in events if e.get("reason") == "lost" and e.get("from") == "client"]
    assert len(lost) == 1 and "guard" not in lost[0]
    assert events[-1]["guard_unsaid"] == 1
