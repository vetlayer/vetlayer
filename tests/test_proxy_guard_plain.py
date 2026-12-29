"""Lost lines of the client that the guard decided nothing about have a counter of their own, so
that the worker, which reads the counters while the relay changes them, never takes a line told by
its word for a plain loss."""

import queue
import threading
import time

import pytest
from test_proxy_guard_queue import over
from test_proxy_guard_queue import relay as queue_relay  # noqa: F401

from vetlayer.proxy import stdio


@pytest.fixture
def relay(queue_relay):  # noqa: F811
    return queue_relay


class Held(dict):
    """A dict that stops, after a change, until it is let go."""

    def __init__(self, items):
        super().__init__(items)
        self.entered, self.gate = threading.Event(), threading.Event()

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.entered.set()
        assert self.gate.wait(10)


def test_a_line_with_a_word_is_never_a_plain_loss_whatever_the_worker_reads_meanwhile(relay):
    relay.worker.start()
    held = relay.drops = Held(relay.drops)

    def full(item):
        raise queue.Full

    relay.queue.put_nowait = full
    hand = threading.Thread(target=over, args=(relay, b"7", None, ("confirmed", None)))
    hand.start()
    assert held.entered.wait(10)  # the line is counted as dropped, and not yet as a word
    time.sleep(stdio.POLL * 10)  # the worker looks at the counters meanwhile
    held.gate.set()
    hand.join(10)
    relay.finish.set()
    relay.worker.join(10)
    told = relay.recorder.calls
    assert ("lost", "client") not in told
    assert ("lost", "client", "confirmed", None) in told


def test_a_line_without_a_word_is_counted_in_the_counter_of_its_own(relay):
    for _ in range(3):
        relay.verdict = (None, None)
        relay._lose_line()
    relay.verdict = ("held", None)
    relay._lose_line()
    assert relay.plain_lost == 3 and relay.drops["client"] == 4
