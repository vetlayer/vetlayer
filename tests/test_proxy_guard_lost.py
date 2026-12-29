"""A line of the client that the guard decided about, and that the queue to the recorder does not
take, is told as lost with the guard's word and nothing of the line. The words wait in a place of
their own, bounded by a fixed number, so a full queue does not lose them; past the number they are
counted, and the recording is told that its counts are not complete."""

import pytest
from test_proxy_guard_queue import drain, over, sized
from test_proxy_guard_queue import relay as queue_relay  # noqa: F401

from vetlayer.proxy import stdio
from vetlayer.record import LOST_WORD_ROOM


@pytest.fixture
def relay(queue_relay):  # noqa: F811
    return queue_relay


def fill(relay) -> None:
    """The queue takes no more lines."""
    over(relay, sized(1, 190))
    assert relay.queue.weight == 200


# Refusals first


def test_a_line_without_a_word_is_told_as_before(relay):
    fill(relay)
    for number in range(4):
        over(relay, sized(number + 2, 60))  # forwarded, no word
    told = drain(relay)
    assert told.count(("lost", "client")) == 1
    assert not [t for t in told if t[0] == "lost" and len(t) > 2]


def test_an_undecided_line_is_told_without_a_word_even_after_a_line_with_one(relay):
    fill(relay)
    relay.verdict = ("refused", "used")  # what the last decided line left behind
    relay._undecided([sized(2, 60)])
    assert not relay.lost_words and relay.drops["client"] == 1
    told = drain(relay)
    assert [t for t in told if t[0] == "lost"] == [("lost", "client")]


def test_a_word_is_not_told_for_a_chunk_of_the_server(relay):
    for _ in range(6):
        relay._record("server", b"{}\n")
    assert not relay.lost_words and relay.drops["server"] == 2


# The word


@pytest.mark.parametrize(
    "verdict", [("held", None), ("confirmed", None), ("refused", "used"), ("refused", "internal")]
)
def test_each_lost_line_has_its_word_and_the_plain_report_is_not_told(relay, verdict):
    fill(relay)
    for number in range(5):
        over(relay, sized(number + 2, 60), verdict=verdict)
    told = drain(relay)
    words = [t for t in told if t[0] == "lost"]
    assert words == [("lost", "client", verdict[0], verdict[1])] * 5
    assert relay.drops["client"] == 5


def test_words_and_plain_losses_are_told_each_in_its_kind(relay):
    fill(relay)
    over(relay, sized(2, 60), verdict=("confirmed", None))
    over(relay, sized(3, 60))
    over(relay, sized(4, 60), verdict=("held", None))
    over(relay, sized(5, 60))
    told = [t for t in drain(relay) if t[0] == "lost"]
    assert sorted(told, key=str) == sorted(
        [
            ("lost", "client"),
            ("lost", "client", "confirmed", None),
            ("lost", "client", "held", None),
        ],
        key=str,
    )


def test_a_line_that_fails_to_be_handed_over_is_told_with_its_word(relay, monkeypatch):
    def broken(self, item):
        raise RuntimeError("zq")

    monkeypatch.setattr(stdio._LineQueue, "put_nowait", broken)
    over(relay, sized(1, 60), verdict=("confirmed", None))
    assert relay.failures == 1
    assert [t for t in drain(relay) if t[0] == "lost"] == [("lost", "client", "confirmed", None)]


# Room of their own


def test_a_flood_keeps_a_fixed_number_and_counts_the_rest(relay):
    fill(relay)
    for _ in range(LOST_WORD_ROOM + 300):
        over(relay, b"7", verdict=("confirmed", None))
        assert len(relay.lost_words) <= LOST_WORD_ROOM
    assert relay.drops["client"] == LOST_WORD_ROOM + 300
    told = drain(relay)
    assert told.count(("lost", "client", "confirmed", None)) == LOST_WORD_ROOM
    assert ("incomplete", 300) in told


def test_the_words_are_told_before_what_waits_behind_them(relay):
    fill(relay)
    over(relay, b"7", verdict=("confirmed", None))
    told = drain(relay)
    assert [t[:2] for t in told[:2]] == [("lost", "client"), ("message", "client")]
