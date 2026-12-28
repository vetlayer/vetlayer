"""The parser that takes messages out of a copy of an event stream, however it was cut."""

import random

import pytest

from vetlayer.proxy.http_trail import MAX_MESSAGE, OVERSIZE, EventParser

STREAMS = [
    (b"data: one\n\n", [b"one"]),
    (b"data:one\n\ndata:  two\n\n", [b"one", b" two"]),
    (b"event: message\ndata: one\nid: 7\nretry: 5\n\n", [b"one"]),
    (b"data: one\nevent: message\n\n", [b"one"]),
    (b"event:\ndata: one\n\n", [b"one"]),
    (b"event: message\ndata: {\ndata: }\n\n", [b"{\n}"]),
    (b"data: one\ndata\ndata:\n\n", [b"one\n\n"]),
    # A type is for one event, and the last one given counts.
    (b"event: ping\ndata: no\n\ndata: one\n\n", [b"one"]),
    (b"event: message\nevent: ping\ndata: no\n\n", []),
    (b"event: ping\nevent: message\ndata: one\n\n", [b"one"]),
    (b"event: Message\ndata: no\n\nevent: message \ndata: no\n\n", []),
    # Nothing to give
    (b": a comment\n\n", []),
    (b"\n\n\n", []),
    (b"id: 1\n\n", []),
    (b"data\n\ndata:\n\ndata: \n\n", []),
    (b"Data: no\n\n data: no\n\ndata : no\n\ndatax: no\n\n", []),
    # An event without its blank line is not one.
    (b"data: one\n\ndata: half", [b"one"]),
    (b"data: one\n\ndata: half\n", [b"one"]),
    (b"data: one\n: comment: data: x\ndata: two\n\n", [b"one\ntwo"]),
    (
        "data: caf\u00e9 \u2028 \x0b\x0c\x85 x\n\n".encode(),
        ["caf\u00e9 \u2028 \x0b\x0c\x85 x".encode()],
    ),
    (b"\xef\xbb\xbfdata: one\n\n\xef\xbb\xbfdata: no\n\n", [b"one"]),
    (b"data: a\x00b\n\n", [b"a\x00b"]),
]
ENDS = [b"\n", b"\r\n", b"\r"]


def parsed(*parts: bytes, cap: int = MAX_MESSAGE) -> list[object]:
    parser = EventParser(cap)
    return [event for part in parts for event in parser.feed(part)]


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize(("stream", "events"), STREAMS)
def test_the_events_are_the_same_wherever_the_stream_is_cut(stream, events, end):
    data = stream.replace(b"\n", end)
    assert parsed(data) == events
    for at in range(len(data) + 1):
        assert parsed(data[:at], data[at:]) == events, at
    assert parsed(*(data[at : at + 1] for at in range(len(data)))) == events


def test_line_ends_of_every_kind_can_stand_in_one_stream():
    assert parsed(b"data: a\r\ndata: b\rdata: c\n\r\ndata: d\n\rdata: e\r\r") == [
        b"a\nb\nc",
        b"d",
        b"e",
    ]


def test_an_event_that_ends_in_cr_is_given_at_once():
    """The next byte can be a long time coming."""
    parser = EventParser()
    assert parser.feed(b"data: a\r\r") == [b"a"]
    assert parser.feed(b"") == []
    assert parser.feed(b"\ndata: b\r\n\r") == [b"b"]
    assert parser.feed(b"\n") == []
    assert parser.feed(b"data: c\n\n") == [b"c"]


def test_any_cut_of_any_mix_gives_the_same_events():
    pick = random.Random(7)
    words = [b"data: x", b"data", b":", b"event: message", b"event: ping", b"", b"", b"id: 1"]
    seen = 0
    for _ in range(400):
        data = b"".join(pick.choice(words) + pick.choice(ENDS) for _ in range(pick.randint(1, 20)))
        whole = parsed(data)
        seen += len(whole)
        cuts = sorted(pick.randint(0, len(data)) for _ in range(pick.randint(0, 6)))
        parts = [data[a:b] for a, b in zip([0, *cuts], [*cuts, len(data)], strict=True)]
        assert parsed(*parts) == whole, (data, cuts)
    assert seen > 100


# An event that is too large


@pytest.mark.parametrize(
    "event",
    [
        b"data: " + b"x" * 60 + b"\n\n",
        b"data: 1\n" * 40 + b"\n",
        b"data\n" * 60 + b"\n",
        b": " + b"x" * 60 + b"\ndata: 1\n\n",
        b"event: ping\ndata: " + b"x" * 60 + b"\n\n",
    ],
)
def test_an_event_over_the_cap_is_told_once_and_the_next_one_is_read(event):
    data = b"data: a\n\n" + event + b"data: b\n\n"
    for size in (1, 7, len(data)):
        parser = EventParser(50)
        got, most = [], 0
        for start in range(0, len(data), size):
            got += parser.feed(data[start : start + size])
            most = max(most, parser.held)
        assert got == [b"a", OVERSIZE, b"b"]
        assert most <= 50


@pytest.mark.parametrize(
    "first", [b"data: " + b"x" * 60, b"x" * 60, b"data: a\ndata: " + b"x" * 60]
)
def test_after_an_event_over_the_cap_a_byte_order_mark_does_not_begin_the_stream(first):
    """A client drops a line with one inside the stream, so it is no message."""
    data = first + b"\n\n\xef\xbb\xbfdata: no\n\ndata: b\n\n"
    for size in (1, 7, 60, len(data)):
        assert parsed(*(data[at : at + size] for at in range(0, len(data), size)), cap=50) == [
            OVERSIZE,
            b"b",
        ]


@pytest.mark.parametrize("forget", ["resync", "give_up"])
def test_nor_does_one_after_a_part_that_was_forgotten(forget):
    parser = EventParser()
    parser.feed(b"data: a")
    getattr(parser, forget)()
    assert parser.feed(b"b\n\n\xef\xbb\xbfdata: no\n\ndata: b\n\n") == [b"b"]


def test_an_event_at_the_cap_is_read():
    assert parsed(b"data: " + b"x" * 44, b"\n\n", cap=50) == [b"x" * 44]


def test_nothing_is_held_after_an_event():
    parser = EventParser()
    parser.feed(b"data: abc\n")
    assert parser.held > 0
    parser.feed(b"\n")
    assert parser.held == 0


# A part that is missing


@pytest.mark.parametrize(
    ("before", "after", "events"),
    [
        (b"data: {", b"}\n\ndata: a\n\n", [b"a"]),
        (b"data: a", b"\ndata: b\n\ndata: c\n\n", [b"c"]),
        # The blank line can be the end of a line that is missing.
        (b"data: a\n", b"\ndata: b\n\ndata: c\n\n", [b"c"]),
        (b"data: a\r", b"\n\ndata: b\n\ndata: c\n\n", [b"b", b"c"]),
        (b"", b"data: half\n\ndata: a\n\n", [b"a"]),
    ],
)
def test_after_a_missing_part_the_parser_goes_on_at_the_next_event(before, after, events):
    for size in (1, 2, len(after)):
        parser = EventParser()
        parser.feed(before)
        parser.resync()
        assert parser.held == 0
        got = [e for at in range(0, len(after), size) for e in parser.feed(after[at : at + size])]
        assert got == events
