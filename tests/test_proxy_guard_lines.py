"""The guarded relay: the bytes each side gets, and where the proxy's own lines stand."""

import hashlib
import json
import os

import pytest
from guard_proxy_support import (
    Session,
    Spy,
    call,
    config,
    held_token,
    line,
    ping,
    refusal_line,
    stub_line,
)
from proxy_support import WAIT, wait_until
from test_guard import Clock
from test_proxy_guard_ending import answer_waits

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.guard import Decision, Guard, serialise
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import NO_KEEP, GuardCounts, Timings

ARGS = {"ticket_id": 7}


def read_until(session: Session, last: bytes) -> list[bytes]:
    """The client's lines up to and with `last`."""
    lines = [session.read_line()]
    while lines[-1] != last:
        lines.append(session.read_line())
    return lines


# A forward is the client's bytes

FORWARDED_AS_SENT = {
    "a plain request": b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
    "odd white space": b' \t{ "jsonrpc" :\t"2.0" , "id":2,"method" : "ping" } \t\n',
    "a carriage return before the newline": b'{"jsonrpc":"2.0","id":3,"method":"ping"}\r\n',
    "several carriage returns": b'{"jsonrpc":"2.0","id":4,"method":"ping"}\r\r\r\n',
    "keys in another order": b'{"params":{},"method":"ping","id":5,"jsonrpc":"2.0"}\n',
    "escapes": (
        b'{"jsonrpc":"2.0","id":6,"method":"p\\u0069ng",'
        b'"params":{"t":"caf\\u00e9 \\ud83d\\udeb2 \\/ \\"q\\" \\n"}}\n'
    ),
    "characters outside ASCII as they are": (
        '{"jsonrpc":"2.0","id":7,"method":"ping","params":{"t":"caf\u00e9 \U0001f6b2 \u4e2d"}}\n'
    ).encode(),
    "numbers as the client wrote them": (
        b'{"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"get_tickets",'
        b'"arguments":{"a":1.10,"b":1e2,"c":-0,"d":1E+2,"e":100000000000000000000000000000,'
        b'"f":0.1000}}}\n'
    ),
    "a call of an unguarded tool with a name close to nothing guarded": (
        b'{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":"get_ticket_by_id",'
        b'"arguments":{"ticket_id":7}}}\n'
    ),
    "an empty line": b"\n",
    "a line of a carriage return": b"\r\n",
    "a line of white space": b" \t \n",
    "a bare number": b"7\n",
    "a bare string": b'"tools/call"\n',
    "null": b"null\n",
    "a batch without a call": b'[{"jsonrpc":"2.0","id":10,"method":"ping"}, 7, []]\n',
    "a response of the client": b'{"jsonrpc":"2.0","id":11,"result":{"roots":[]}}\n',
    "a notification": b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n',
    "an object that is no message": b'{"name":"delete_ticket","arguments":{}}\n',
    "a long line": b'{"jsonrpc":"2.0","id":12,"method":"ping","params":{"pad":"'
    + b"p" * 1_000_000
    + b'"}}\n',
}


@pytest.mark.parametrize("what", FORWARDED_AS_SENT)
def test_a_line_the_guard_lets_through_arrives_byte_for_byte(tmp_path, what):
    data = FORWARDED_AS_SENT[what]
    with Session(tmp_path, config()) as session:
        session.send(data + line(ping(999)))
        session.forwarded += [data, line(ping(999))]
        session.shown += read_until(session, stub_line(999, "ping"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_all_of_them_in_one_stream_arrive_byte_for_byte(tmp_path):
    data = b"".join(FORWARDED_AS_SENT.values())
    with Session(tmp_path, config()) as session:
        session.send(data + line(ping(999)))
        session.forwarded += [data, line(ping(999))]
        session.shown += read_until(session, stub_line(999, "ping"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_a_last_line_without_a_newline_is_forwarded_without_one(tmp_path):
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.send(line(ping(1))[:-1])
        session.forwarded.append(line(ping(1))[:-1])
        outcome = session.finish()
    assert session.upstream.endswith(b'"ping"}')
    assert outcome.guard == GuardCounts()


def test_a_line_of_exactly_the_cap_is_forwarded(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 4096)
    exact = line(ping(3))[:-2] + b',"pad":""}'
    exact = exact.replace(b'"pad":""', b'"pad":"' + b"p" * (4096 - len(exact)) + b'"')
    assert len(exact) == 4096
    with Session(tmp_path, config()) as session:
        session.passes(exact + b"\n", stub_line(3, "ping"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


# The one line the proxy writes to the upstream: a confirmed call, without its token

FIRST = (
    b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"delete_ticket",'
    b'"arguments":{"ticket_id":7,"ratio":1.10,"note":"caf\xc3\xa9 \xf0\x9f\x9a\xb2"}}}\n'
)


def second(token: str, end: bytes = b"\r\n") -> bytes:
    """The same call again with its token, written as another client would write it."""
    return (
        b' { "id" : "c-2", "params" : { "_meta" : { "progressToken" : 5 }, "arguments" : '
        b'{ "note" : "caf\\u00e9 \\ud83d\\udeb2", "confirm_token" : "'
        + token.encode()
        + b'", "ratio" : 1.1000, "ticket_id" : 7 }, "name" : "delete_ticket" }, '
        b'"method" : "tools/call", "jsonrpc" : "2.0" }' + end
    )


REWRITTEN = (
    b'{"id":"c-2","params":{"_meta":{"progressToken":5},"arguments":{"note":"caf\\u00e9 '
    b'\\ud83d\\udeb2","ratio":1.1,"ticket_id":7},"name":"delete_ticket"},'
    b'"method":"tools/call","jsonrpc":"2.0"}\n'
)


def test_the_rewritten_line_is_what_serialise_gives():
    assert REWRITTEN == serialise(
        {
            "id": "c-2",
            "params": {
                "_meta": {"progressToken": 5},
                "arguments": {"note": "caf\u00e9 \U0001f6b2", "ratio": 1.1, "ticket_id": 7},
                "name": "delete_ticket",
            },
            "method": "tools/call",
            "jsonrpc": "2.0",
        }
    )


def test_used_a_token_that_confirmed_a_call_confirms_no_second_one(tmp_path):
    with Session(tmp_path, config()) as session:
        session.works(100)
        token = session.held(FIRST, 1)
        session.passes_rewritten(second(token), REWRITTEN, stub_line("c-2", "tools/call"))
        session.refused(second(token), "c-2", "used")
        session.refused(second(token), "c-2", "used")
        session.works(101)
        outcome = session.finish()
    assert token.encode() not in session.upstream
    assert outcome.guard == GuardCounts(held=1, confirmed=1, refused=2)


def test_a_confirmed_call_arrives_once_as_the_serialised_message_without_its_token(tmp_path):
    with Session(tmp_path, config()) as session:
        session.works(100)
        token = session.held(FIRST, 1)
        session.passes_rewritten(second(token), REWRITTEN, stub_line("c-2", "tools/call"))
        session.works(101)
        outcome = session.finish()
    assert session.upstream.count(b"delete_ticket") == 1
    assert token.encode() not in session.upstream
    assert outcome.guard == GuardCounts(held=1, confirmed=1)


def test_a_confirmed_call_that_is_the_last_line_without_a_newline_arrives_with_one(tmp_path):
    with Session(tmp_path, config()) as session:
        session.works(100)
        token = session.held(FIRST, 1)
        session.send(second(token, end=b""))
        session.forwarded.append(REWRITTEN)
        session.close()
        session.shown.append(stub_line("c-2", "tools/call"))
        assert session.read_line() == stub_line("c-2", "tools/call")
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1)


def test_the_idempotency_parameter_is_filled_from_the_token_when_configured(tmp_path):
    guard = config(idempotency={"post_tickets": "idempotency_key"})
    arguments = {"problem": "Flat front tire", "priority": "high"}
    with Session(tmp_path, guard) as session:
        token = session.held(line(call("post_tickets", arguments, 1)), 1)
        key = hashlib.sha256(token.encode()).hexdigest()[:32]
        expected = serialise(call("post_tickets", {**arguments, "idempotency_key": key}, 2))
        confirm = line(call("post_tickets", {"confirm_token": token, **arguments}, 2))
        session.passes_rewritten(confirm, expected, stub_line(2, "tools/call"))
        # A tool without the setting gets no such argument.
        other = session.held(line(call("delete_ticket", ARGS, 3)), 3)
        session.passes_rewritten(
            line(call("delete_ticket", {**ARGS, "confirm_token": other}, 4)),
            serialise(call("delete_ticket", ARGS, 4)),
            stub_line(4, "tools/call"),
        )
        outcome = session.finish()
    assert session.upstream.count(b"idempotency_key") == 1
    assert outcome.guard == GuardCounts(held=2, confirmed=2)


def test_a_rewritten_line_may_be_longer_than_the_clients_and_than_the_cap(tmp_path, monkeypatch):
    arguments = {"comment": "\u00e9" * 300, "ticket_id": 1}
    first = line(call("post_ticket_comments", arguments, 1)).replace(b"\\u00e9", b"\xc3\xa9")
    raw = '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"post_ticket_comments",'
    raw += '"arguments":{"comment":"' + "\u00e9" * 300 + '","ticket_id":1,"confirm_token":"%s"}}}'
    expected = serialise(call("post_ticket_comments", arguments, 2))
    cap = len((raw % ("t" * 43)).encode())  # a token of the default factory has 43 characters
    monkeypatch.setattr(stdio, "MAX_LINE", cap)
    with Session(tmp_path, config()) as session:
        token = session.held(first, 1)
        confirm = (raw % token).encode()
        assert len(expected) - 1 > cap == len(confirm) > len(first)
        session.passes_rewritten(confirm + b"\n", expected, stub_line(2, "tools/call"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1)


OWN_TO_UPSTREAM = b' {"jsonrpc" : "2.0", "id" : 7, "method" : "ping", "from" : "line"} \n'
OWN_TO_CLIENT = b' {"jsonrpc" : "2.0", "id" : 8, "result" : {"from" : "line"}} \n'
OTHER_MESSAGES = {
    "another message": (
        {"jsonrpc": "2.0", "id": 7, "method": "ping", "from": "message"},
        {"jsonrpc": "2.0", "id": 8, "result": {"from": "message"}},
    ),
    "a message that cannot be written": ({"from": float("nan")}, {"from": float("nan")}),
    "no message": (None, None),
}


@pytest.mark.parametrize("what", OTHER_MESSAGES)
def test_the_proxys_own_line_is_the_decisions_line_whatever_its_message_holds(
    tmp_path, monkeypatch, what
):
    """A guard stand-in whose decisions carry a line that is not what `serialise` gives for
    their message: each side gets the line, byte for byte."""
    to_upstream, to_client = OTHER_MESSAGES[what]
    decisions = iter(
        [
            Decision("rewrite", to_upstream, "confirmed", None, "delete_ticket", OWN_TO_UPSTREAM),
            Decision("answer", to_client, "held", None, "delete_ticket", OWN_TO_CLIENT),
        ]
    )
    monkeypatch.setattr(Guard, "decide_line", lambda self, line, max_line: next(decisions))
    with Session(tmp_path, config()) as session:
        session.passes_rewritten(line(ping(1)), OWN_TO_UPSTREAM, stub_line(7, "ping"))
        session.send(line(ping(2)))
        session.shown.append(OWN_TO_CLIENT)
        assert session.read_line() == OWN_TO_CLIENT
        outcome = session.finish()
    assert b'"message"' not in session.upstream + session.out
    assert outcome.guard == GuardCounts(held=1, confirmed=1)


def test_a_token_whose_confirmed_call_could_not_be_written_stays_spent(tmp_path):
    """The upstream has closed its stdin: the write fails as it does without the guard, the
    client's input is closed, and the token is gone all the same."""
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    sink_r, sink_w = os.pipe()
    os.close(sink_r)
    relay = stdio._GuardedRelay(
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
    try:
        target, held = relay._decided(line(call("delete_ticket", ARGS, 1))[:-1], b"\n", 65536)
        assert target == "client"
        token = held_token(held, 1)
        confirm = line(call("delete_ticket", {**ARGS, "confirm_token": token}, 2))[:-1]
        assert relay._client_lines(sink_w, [confirm], b"\n", 65536) is False
        assert relay.in_closed.is_set()
        with pytest.raises(OSError):
            os.fstat(in_r)
        assert relay._decided(confirm, b"\n", 65536) == ("client", refusal_line(2, "used"))
        assert relay.counts() == GuardCounts(held=1, confirmed=1, refused=1)
    finally:
        for descriptor in (in_w, out_r, out_w, sink_w, relay.wake_r, relay.wake_w):
            os.close(descriptor)


# The proxy's own lines stand between the server's lines, never inside one


def whole_lines(data: bytes) -> list[bytes]:
    """The lines of a stream that ends at a line boundary."""
    assert data.endswith(b"\n")
    return data.splitlines(keepends=True)


def in_pieces(tmp_path, pieces: list[str]) -> dict:
    """The answer of the upstream that writes `pieces` and waits at the gates between them."""
    return {"pieces": pieces, "gates": str(tmp_path / "gates")}


def test_an_answer_of_the_proxy_does_not_wait_for_a_slow_line_and_does_not_land_in_it(
    tmp_path, monkeypatch
):
    """The server writes one line in four pieces and waits after each; meanwhile the client
    gets a held answer, a refusal and another held answer, each at once and each whole."""
    spy = Spy(monkeypatch)
    pieces = ['{"jsonrpc":"2.0","id":5,"result":{"text":"one ', "two ", "three ", 'four"}}\n']
    slow = "".join(pieces).encode()
    with Session(tmp_path, config(), answers={"5": in_pieces(tmp_path, pieces)}) as session:
        session.works(100)
        base = spy.served
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        steps = [
            lambda: session.held(line(call("delete_ticket", ARGS, 1)), 1),
            lambda: session.refused(
                line(call("delete_ticket", {**ARGS, "confirm_token": "zq-none"}, 2)),
                2,
                "unknown_token",
            ),
            lambda: session.held(line(call("post_tickets", {}, 3)), 3),
        ]
        written = 0
        for index, step in enumerate(steps):
            written += len(pieces[index])
            wait_until((session.gates / f"wrote-{index}").exists, what="the server's piece")
            wait_until(
                lambda written=written: spy.has_served(base + written),
                what="the relay to read the piece",
            )
            step()
            (session.gates / f"go-{index}").touch()
        session.shown.append(slow)
        assert session.read_line() == slow
        session.works(101)
        outcome = session.finish()
    assert slow in whole_lines(session.out)
    assert outcome.guard == GuardCounts(held=2, refused=1)


def test_an_answer_of_the_proxy_comes_after_the_end_of_a_server_line_over_the_cap(
    tmp_path, monkeypatch
):
    """A line over the cap is relayed as it arrives, so the proxy's answer waits for its end.
    The pieces that come while it waits are all written, and so is what follows the answer."""
    monkeypatch.setattr(stdio, "MAX_LINE", 256)
    waiting = answer_waits(monkeypatch)
    pieces = ['{"jsonrpc":"2.0","id":5,"result":{"text":"' + "a" * 300, "b" * 300, 'c"}}\n']
    long = "".join(pieces).encode()
    with Session(tmp_path, config(), answers={"5": in_pieces(tmp_path, pieces)}) as session:
        session.works(100)
        before = len(session.out)
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        # The first piece is over the cap already: the client has it before the line ends.
        wait_until(
            lambda: session.out[before:] == pieces[0].encode(), what="the first piece to arrive"
        )
        session.send(line(call("delete_ticket", ARGS, 1)))
        assert waiting.wait(WAIT)
        (session.gates / "go-0").touch()
        wait_until(
            lambda: session.out[before:] == (pieces[0] + pieces[1]).encode(),
            what="the second piece to arrive",
        )
        (session.gates / "go-1").touch()
        session.shown.append(long)
        assert session.read_line() == long
        answer = session.read_line()
        session.shown.append(answer)
        held_token(answer, 1)
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)


SERVER_BYTES = (
    b"this is not json\n"
    b"\xff\xfe\x80 bad \xc3\x28\n"
    b'{"jsonrpc":"2.0","id":3,"method":"ping"}\r\n{"a":1}\r\n'
    b"\n\n\x00\x00\n\r\n"
    b'{"jsonrpc":"2.0","method":"notifications/message","params":{"n":1.10,"t":"caf\xc3\xa9"}}\n'
    b' { "odd" :\t"white space" } \n'
)


def test_every_line_of_the_server_reaches_the_client_byte_for_byte(tmp_path):
    data = SERVER_BYTES + b'{"x":"' + b"a" * 3_000_000 + b'"}\n'
    with Session(tmp_path, config(), answers={"5": {"hex": data.hex()}}) as session:
        session.works(100)
        session.send(line(ping(5)) + line(ping(101)))
        session.forwarded += [line(ping(5)), line(ping(101))]
        session.shown += [data, stub_line(101, "ping")]
        read_until(session, stub_line(101, "ping"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_lines_over_the_cap_among_others_reach_the_client_byte_for_byte(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 256)
    exact = b"e" * 256 + b"\n"
    data = SERVER_BYTES + b"x" * 257 + b"\n" + exact + b"y" * 200_000 + b"\n" + exact + b"z\n"
    with Session(tmp_path, config(), answers={"5": {"hex": data.hex()}}) as session:
        session.works(100)
        session.send(line(ping(5)) + line(ping(101)))
        session.forwarded += [line(ping(5)), line(ping(101))]
        session.shown += [data, stub_line(101, "ping")]
        read_until(session, stub_line(101, "ping"))
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


@pytest.mark.parametrize("size", [20, 300])
def test_an_unfinished_last_line_of_the_server_is_relayed_as_it_is(tmp_path, monkeypatch, size):
    monkeypatch.setattr(stdio, "MAX_LINE", 256)
    last = b"whole\n" + b"u" * size
    with Session(tmp_path, config(), answers={"5": {"hex": last.hex()}}) as session:
        session.works(100)
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        session.shown.append(last)
        assert session.read_line() == b"whole\n"
        outcome = session.finish()
    assert outcome.guard == GuardCounts()


def test_answers_of_the_proxy_among_many_lines_of_the_server_are_all_whole(tmp_path):
    """The server writes thousands of lines while the client makes a hundred guarded calls."""
    served = [
        f'{{"jsonrpc":"2.0","method":"notifications/n","params":{{"n":{n}}}}}' for n in range(6000)
    ]
    calls = 100
    with Session(tmp_path, config(), answers={"5": served}) as session:
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        for number in range(calls):
            session.send(line(call("delete_ticket", {"ticket_id": number}, 1000 + number)))
        session.send(line(ping(101)))
        session.forwarded.append(line(ping(101)))
        got = read_until(session, stub_line(101, "ping"))
        outcome = session.finish(compare_out=False)
    assert whole_lines(session.out) == got
    from_server = [text.encode() + b"\n" for text in served] + [stub_line(101, "ping")]
    assert [answer for answer in got if answer in set(from_server)] == from_server
    own = [answer for answer in got if answer not in set(from_server)]
    assert [json.loads(answer)["id"] for answer in own] == [1000 + n for n in range(calls)]
    for number, answer in enumerate(own):
        held_token(answer, 1000 + number)
    assert outcome.guard == GuardCounts(held=calls)


# The end of a session


def test_a_client_that_goes_away_while_an_answer_waits_for_a_line_over_the_cap_ends_the_session(
    tmp_path, monkeypatch
):
    """The server stops inside a line over the cap and the proxy's answer waits for that
    line's end; when the client is gone the session ends all the same, and nothing is left."""
    monkeypatch.setattr(stdio, "MAX_LINE", 256)
    spy = Spy(monkeypatch)
    pieces = ["s" * 300, "never written\n"]
    quick = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=30.0)
    answers = {"5": in_pieces(tmp_path, pieces)}
    with Session(tmp_path, config(), answers=answers, timings=quick) as session:
        session.works(100)
        before = len(session.out)
        session.send(line(ping(5)))
        session.forwarded.append(line(ping(5)))
        wait_until(lambda: session.out[before:] == pieces[0].encode(), what="the first piece")
        decided = spy.decided
        session.send(line(call("delete_ticket", ARGS, 1)))
        wait_until(lambda: spy.has_decided(decided + 1), what="the guard to decide the call")
        session.stop_reading()
        session.close()
        outcome = session.finish(code=128 + 15, compare_out=False)
    assert session.out[before:] == pieces[0].encode()
    assert outcome.guard == GuardCounts(held=1)
