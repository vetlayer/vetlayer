"""The guarded relay: what is not forwarded, whatever the recorder does.

Every test runs a whole session against an upstream that writes down all it receives, and ends
by comparing that log and the client's stream, byte for byte, with what the test expected. Each
runs four times: with the session recorded, with a recorder that raises on every call, with
recording off and with the recorder's queue full.
"""

import dataclasses
import json
import threading

import pytest
from guard_proxy_support import (
    PATIENT,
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
from test_guard import MARK, Clock

import vetlayer.guard as guard_module
from vetlayer.guard import Decision, Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts
from vetlayer.record import Recorder

ARGS = {"ticket_id": 7}
DROPPED = DIAGNOSTICS["guard_dropped"] + "\n"
OFF = DIAGNOSTICS["recording_off"] + "\n"


def confirming(name: str, arguments: dict, token: object, request_id: object = 2) -> bytes:
    return line(call(name, {**arguments, "confirm_token": token}, request_id))


class Shop:
    """Starts sessions under one state of the recorder."""

    def __init__(self, tmp_path, mode: str, options: dict) -> None:
        self.tmp_path = tmp_path
        self.mode = mode
        self.options = options

    def start(self, guard=None, **more) -> Session:
        guard = config() if guard is None else guard
        return Session(self.tmp_path, guard, **{**self.options, **more})

    def stderr(self, *sentences: str) -> str:
        """What the proxy's stderr holds when it printed `sentences` for the guard."""
        return (OFF if self.mode == "recording off" else "") + "".join(sentences)


@pytest.fixture(params=["recorded", "recorder raises", "recording off", "queue full"])
def shop(request, tmp_path, monkeypatch):
    mode = request.param
    options: dict = {}
    release = threading.Event()
    if mode == "recorder raises":

        def boom(self, *args, **kwargs):
            raise RuntimeError(MARK)

        for name in ("message", "lost", "note", "close"):
            monkeypatch.setattr(Recorder, name, boom)
    elif mode == "recording off":
        blocker = tmp_path / "blocker"
        blocker.write_text("a file")
        options["directory"] = blocker
    elif mode == "queue full":
        monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 1)
        monkeypatch.setattr(stdio, "LINE_OVERHEAD", stdio.CHUNK)  # one line fills the queue
        monkeypatch.setattr(Recorder, "message", lambda self, sender, message: release.wait(WAIT))
        options["timings"] = dataclasses.replace(PATIENT, recorder=0.2)
    yield Shop(tmp_path, mode, options)
    release.set()
    wait_until(
        lambda: (
            not any(
                t.name == "vetlayer-proxy-recorder" and t.is_alive() for t in threading.enumerate()
            )
        ),
        what="the recorder's worker to end",
    )


def test_the_sentence_of_the_first_drop_is_fixed():
    assert DIAGNOSTICS["guard_dropped"] == (
        "vetlayer proxy: the guard did not forward a line from the client and could not answer "
        "it; further such lines in this session are counted and not reported."
    )


# The ten causes: the client gets the fixed refusal, the upstream gets nothing of the call


def test_expired_a_token_presented_too_late_is_refused_and_nothing_is_forwarded(shop, capfd):
    clock = Clock()
    with shop.start(clock=clock) as session:
        session.works(100)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        clock.now += 300
        session.refused(confirming("delete_ticket", ARGS, token), 2, "expired")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=1)
    assert capfd.readouterr().err == shop.stderr()


def failing_clock() -> float:
    raise RuntimeError(MARK)


def test_internal_a_clock_that_raises_refuses_the_guarded_call_and_reads_still_run(shop, capfd):
    with shop.start(clock=failing_clock) as session:
        session.passes(line(call("get_tickets", {}, 5)), stub_line(5, "tools/call"))
        session.refused(line(call("delete_ticket", ARGS, 1)), 1, "internal")
        session.passes(line(call("get_tickets", {}, 6)), stub_line(6, "tools/call"))
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)
    assert MARK not in capfd.readouterr().err


def test_internal_a_token_factory_that_raises_refuses_the_guarded_call_and_reads_still_run(
    shop, capfd, monkeypatch
):
    def boom(nbytes=None):
        raise RuntimeError(MARK)

    monkeypatch.setattr(guard_module.secrets, "token_urlsafe", boom)
    with shop.start() as session:
        session.passes(line(call("get_tickets", {}, 5)), stub_line(5, "tools/call"))
        session.refused(line(call("delete_ticket", ARGS, 1)), 1, "internal")
        session.passes(line(call("get_tickets", {}, 6)), stub_line(6, "tools/call"))
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)
    assert MARK not in capfd.readouterr().err


def test_cap_at_the_cap_no_call_is_forwarded_guarded_or_not(shop):
    with shop.start(config(max_calls=1)) as session:
        session.works(100)
        session.passes(line(call("get_tickets", {}, 1)), stub_line(1, "tools/call"))
        session.refused(line(call("delete_ticket", ARGS, 2)), 2, "cap")
        session.refused(line(call("get_tickets", {}, 3)), 3, "cap")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=2)


TAKEN = {"the parameter itself": "confirm_token", "a look-alike of it": "Confirm_Token"}


@pytest.mark.parametrize("what", TAKEN)
def test_token_param_taken_a_tool_with_a_parameter_named_like_the_token_is_never_run(shop, what):
    properties = {"ticket_id": {"type": "integer"}, TAKEN[what]: {"type": "string"}}
    entry = {"name": "delete_ticket", "inputSchema": {"type": "object", "properties": properties}}
    listed = json.dumps({"jsonrpc": "2.0", "id": 9, "result": {"tools": [entry]}})
    request = {"jsonrpc": "2.0", "id": 9, "method": "tools/list"}
    with shop.start(answers={"9": listed}) as session:
        session.works(100)
        session.passes(line(request), listed.encode() + b"\n")
        session.refused(line(call("delete_ticket", ARGS, 1)), 1, "token_param_taken")
        session.refused(confirming("delete_ticket", ARGS, "zq-own", 2), 2, "token_param_taken")
        session.held(line(call("post_tickets", {}, 3)), 3)
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=2, tools_left=1)


UNREADABLE = {
    "positional params": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": ["delete_ticket", ARGS],
    },
    "no params": {"jsonrpc": "2.0", "id": 1, "method": "tools/call"},
    "a name in a list": call(["delete_ticket"], ARGS),
    "arguments in a list": call("delete_ticket", [7]),
    "arguments null": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "delete_ticket", "arguments": None},
    },
}


@pytest.mark.parametrize("shape", UNREADABLE)
def test_unreadable_a_call_that_is_not_one_tool_call_is_refused(shop, shape):
    with shop.start() as session:
        session.works(100)
        session.refused(line(UNREADABLE[shape]), 1, "unreadable")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)


LOOKALIKES = {
    "the name": call("Delete_Ticket", ARGS),
    "the method": {**call("delete_ticket", ARGS), "method": "Tools/Call"},
    "a top-level key": {**call("delete_ticket", ARGS), "Method": "ping"},
    "a top-level key in place of the real one": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "Params": {"name": "delete_ticket", "arguments": ARGS},
    },
    "a params key": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "delete_ticket", "Arguments": ARGS},
    },
    "the token key": call("delete_ticket", {**ARGS, "Confirm_Token": "zq-not-a-token"}),
}


@pytest.mark.parametrize("what", LOOKALIKES)
def test_lookalike_a_call_spelled_almost_right_is_refused(shop, what):
    with shop.start() as session:
        session.works(100)
        session.refused(line(LOOKALIKES[what]), 1, "lookalike")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)


def test_lookalike_a_ping_with_a_key_spelled_almost_right_is_one_refused_request(shop):
    """A request that is no call is answered with a JSON-RPC error, and counted as refused."""
    with shop.start() as session:
        session.works(100)
        session.refused(line({**ping(1), "Method": "x"}), 1, "lookalike")
        assert json.loads(session.shown[-1])["error"]["code"] == -32600
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)


def test_used_a_token_a_refusal_spent_confirms_nothing(shop):
    with shop.start() as session:
        session.works(100)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.refused(confirming("delete_ticket", {"ticket_id": 8}, token), 2, "other_arguments")
        session.refused(confirming("delete_ticket", ARGS, token, 3), 3, "used")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=2)


@pytest.mark.parametrize("token", ["zq-never-issued", "", 7, None, ["x"], {"a": 1}])
def test_unknown_token_a_token_nobody_issued_confirms_nothing(shop, token):
    with shop.start() as session:
        session.works(100)
        session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.refused(confirming("delete_ticket", ARGS, token), 2, "unknown_token")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=1)


def test_other_tool_a_token_of_another_tool_confirms_nothing(shop):
    with shop.start() as session:
        session.works(100)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.refused(confirming("put_ticket_by_id", ARGS, token), 2, "other_tool")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=1)


@pytest.mark.parametrize(
    "sent",
    [{"ticket_id": 8}, {"ticket_id": 7.0}, {"ticket_id": "7"}, {}, {"ticket_id": 7, "force": True}],
)
def test_other_arguments_changed_arguments_confirm_nothing(shop, sent):
    with shop.start() as session:
        session.works(100)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.refused(confirming("delete_ticket", sent, token), 2, "other_arguments")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, refused=1)


def test_a_call_of_a_guarded_tool_is_held_and_never_forwarded(shop):
    with shop.start() as session:
        session.works(100)
        for number, name in enumerate(sorted(config().tools)):
            session.held(line(call(name, ARGS, number)), number)
        session.held(line(call("delete_ticket", None, "no-arguments")), "no-arguments")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=5)


# Lines that are dropped: nothing for the upstream, nothing for the client, one sentence

GUARDED_CALL = line(call("delete_ticket", ARGS, 1))[:-1]
DROPPED_LINES = {
    "a repeated key": (
        b'{"jsonrpc":"2.0","id":1,"id":2,"method":"tools/call",'
        b'"params":{"name":"delete_ticket","arguments":{"ticket_id":7}}}\n'
    ),
    "a repeated key deep inside": (
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_tickets",'
        b'"name":"delete_ticket","arguments":{"ticket_id":7}}}\n'
    ),
    "a batch with a call": line([ping(1), call("delete_ticket", ARGS, 2)]),
    "a batch with a call of an unguarded tool": line([call("get_tickets", {}, 2)]),
    "a guarded call without an id": line(
        {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "delete_ticket"}}
    ),
    "a guarded call with an id nobody pairs": line(call("delete_ticket", ARGS, 1.5)),
    "a guarded call with a null id": line(call("delete_ticket", ARGS, None)),
    "bytes that are not UTF-8": GUARDED_CALL.replace(b"delete_ticket", b"delete_ticket\xff")
    + b"\n",
    "a byte order mark": b"\xef\xbb\xbf" + GUARDED_CALL + b"\n",
    "a call after a bare carriage return": b'{"jsonrpc":"2.0","method":"x"}\r'
    + GUARDED_CALL
    + b"\n",
    "text after the call": GUARDED_CALL + b" x\n",
    "a call cut short": GUARDED_CALL[:-1] + b"\n",
    "NaN among the arguments": GUARDED_CALL.replace(b"7", b"NaN") + b"\n",
    "a lookalike call without an id": line(
        {"jsonrpc": "2.0", "method": "Tools/Call", "params": {"name": "delete_ticket"}}
    ),
}


@pytest.mark.parametrize("what", DROPPED_LINES)
def test_a_line_the_guard_cannot_decide_or_answer_is_dropped(shop, capfd, what):
    with shop.start() as session:
        session.works(100)
        session.dropped(DROPPED_LINES[what])
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


def test_only_the_first_drop_of_a_session_is_reported(shop, capfd):
    with shop.start() as session:
        session.works(100)
        for what in DROPPED_LINES:
            session.dropped(DROPPED_LINES[what])
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=len(DROPPED_LINES))
    assert capfd.readouterr().err == shop.stderr(DROPPED)


def test_a_line_over_the_cap_is_dropped_not_relayed(shop, capfd, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 4096)
    exact = line(call("get_tickets", {"pad": ""}, 3))[:-1]
    exact = exact.replace(b'"pad":""', b'"pad":"' + b"p" * (4096 - len(exact)) + b'"')
    assert len(exact) == 4096
    over = exact.replace(b'"pad":"', b'"pad":"p')
    with shop.start() as session:
        session.works(100)
        session.passes(exact + b"\n", stub_line(3, "tools/call"))
        session.dropped(over + b"\n")
        session.dropped(line(call("delete_ticket", {**ARGS, "pad": "p" * 5000}, 1)))
        session.dropped(b"x" * 100_000 + b"\n")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=3)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


# The last line, which has no newline


def test_a_last_line_without_a_newline_that_is_a_guarded_call_is_held(shop):
    with shop.start() as session:
        session.works(100)
        session.send(GUARDED_CALL)
        session.close()
        answer = session.read_line()
        session.shown.append(answer)
        held_token(answer, 1)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1)


def test_a_last_line_without_a_newline_that_presents_an_unknown_token_is_refused(shop):
    with shop.start() as session:
        session.works(100)
        session.send(confirming("delete_ticket", ARGS, "zq-never-issued")[:-1])
        session.close()
        session.shown.append(refusal_line(2, "unknown_token"))
        assert session.read_line() == refusal_line(2, "unknown_token")
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)


def test_a_last_line_without_a_newline_that_cannot_be_decided_is_dropped(shop, capfd):
    with shop.start() as session:
        session.works(100)
        session.send(DROPPED_LINES["a repeated key"][:-1])
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


# The guard fails: nothing is forwarded


def boom(*args, **kwargs):
    raise RuntimeError(MARK)


def test_a_guard_whose_decision_raises_forwards_nothing_at_all(shop, capfd, monkeypatch):
    monkeypatch.setattr(Guard, "decide_line", boom)
    with shop.start() as session:
        session.dropped(line(ping(100)))
        session.dropped(line(call("get_tickets", {}, 1)))
        session.dropped(line(call("delete_ticket", ARGS, 2)))
        session.dropped(b"\n")
        session.dropped(GUARDED_CALL)
        outcome = session.finish()
    assert session.upstream == b"" and session.out == b""
    assert outcome.guard == GuardCounts(dropped=5)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


def test_a_guard_that_raises_on_a_line_over_the_cap_forwards_nothing_of_it(
    shop, capfd, monkeypatch
):
    monkeypatch.setattr(stdio, "MAX_LINE", 4096)
    monkeypatch.setattr(Guard, "decide", boom)
    with shop.start() as session:
        session.dropped(b"x" * 10_000 + b"\n")
        outcome = session.finish()
    assert session.upstream == b""
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


class _Bytes(bytes):
    pass


OWN = line(ping(7))
BAD_LINES = {
    "no line": None,
    "a line that is text": OWN.decode(),
    "a line that is a bytearray": bytearray(OWN),
    "a line of a subclass of bytes": _Bytes(OWN),
    "an empty line": b"",
    "a line without a newline": OWN[:-1],
    "two lines": OWN + OWN,
    "a line that ends in two newlines": OWN + b"\n",
    "a line that starts with a newline": b"\n" + OWN,
    "one newline that is not at the end": OWN + OWN[:-1],
}
WRONG_DECISIONS = {
    "no decision": None,
    "a word": "forward",
    "a kind nobody knows": Decision("relay"),
    "a kind nobody knows with a line": Decision("relay", ping(7), None, None, None, OWN),
    "a rewrite without a message or a line": Decision("rewrite"),
    "an answer without a message or a line": Decision("answer"),
    # The message of each is one that could be written; the relay does not write it.
    **{
        f"a rewrite with {what}": Decision(
            "rewrite", ping(7), "confirmed", None, "delete_ticket", bad
        )
        for what, bad in BAD_LINES.items()
    },
    **{
        f"an answer with {what}": Decision(
            "answer",
            {"jsonrpc": "2.0", "id": 7, "result": {}},
            "held",
            None,
            "delete_ticket",
            bad,
        )
        for what, bad in BAD_LINES.items()
    },
}


@pytest.mark.parametrize("what", WRONG_DECISIONS)
def test_a_decision_the_relay_cannot_carry_out_forwards_nothing(shop, capfd, monkeypatch, what):
    monkeypatch.setattr(Guard, "decide_line", lambda self, line, max_line: WRONG_DECISIONS[what])
    with shop.start() as session:
        session.dropped(line(call("delete_ticket", ARGS, 2)))
        session.dropped(line(ping(100)))
        outcome = session.finish()
    assert session.upstream == b"" and session.out == b""
    assert outcome.guard == GuardCounts(dropped=2)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


def test_a_forward_for_a_line_over_the_cap_forwards_nothing(shop, capfd, monkeypatch):
    """The bytes of such a line were never kept, so there is nothing a forward could send."""
    monkeypatch.setattr(stdio, "MAX_LINE", 4096)
    monkeypatch.setattr(Guard, "decide", lambda self, message: Decision("forward"))
    with shop.start() as session:
        session.works(100)
        session.dropped(b"x" * 10_000 + b"\n")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1)
    assert capfd.readouterr().err == shop.stderr(DROPPED)


# A line that arrives in pieces


def in_pieces(session: Session, spy: Spy, data: bytes, cuts: list[int]) -> None:
    """Send `data` cut at `cuts`, each piece only once the relay has read the one before."""
    start = 0
    done = spy.read
    for cut in [*cuts, len(data)]:
        session.send(data[start:cut])
        done += cut - start
        wait_until(lambda done=done: spy.has_read(done), what="the relay to read a piece")
        start = cut


PIECES = (
    '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_tickets",'
    '"arguments":{"status":"caf\u00e9 \U0001f6b2 \u4e2d"}}}\n'
).encode()


def piecewise(shop, monkeypatch, data: bytes, cuts: list[int], request_id: object):
    spy = Spy(monkeypatch)
    with shop.start() as session:
        spy.client_out = session.out_w
        session.works(100)
        offset = spy.read
        in_pieces(session, spy, data, cuts)
        session.forwarded.append(data)
        session.shown.append(stub_line(request_id, "tools/call"))
        assert session.read_line() == stub_line(request_id, "tools/call")
        session.works(101)
        session.finish()
    return spy, offset


def test_nothing_of_a_line_reaches_the_upstream_before_its_newline_one_byte_at_a_time(
    shop, monkeypatch
):
    spy, offset = piecewise(shop, monkeypatch, PIECES, list(range(1, len(PIECES))), 1)
    assert [data for data, _ in spy.writes] == [line(ping(100)), PIECES, line(ping(101))]
    assert spy.writes[1][1] == offset + len(PIECES)


def test_nothing_of_a_line_reaches_the_upstream_when_it_is_cut_inside_a_character(
    shop, monkeypatch
):
    cuts = [PIECES.index(b"\xc3") + 1, PIECES.index(b"\xf0") + 2, PIECES.index(b"\xe4") + 1]
    spy, offset = piecewise(shop, monkeypatch, PIECES, cuts, 1)
    assert [data for data, _ in spy.writes] == [line(ping(100)), PIECES, line(ping(101))]
    assert spy.writes[1][1] == offset + len(PIECES)


def test_a_guarded_call_that_arrives_one_byte_at_a_time_reaches_the_upstream_never(
    shop, monkeypatch
):
    spy = Spy(monkeypatch)
    data = line(call("delete_ticket", {"ticket_id": 7, "note": "caf\u00e9 \U0001f6b2"}, 1))
    with shop.start() as session:
        spy.client_out = session.out_w
        session.works(100)
        in_pieces(session, spy, data, list(range(1, len(data))))
        answer = session.read_line()
        session.shown.append(answer)
        held_token(answer, 1)
        session.works(101)
        outcome = session.finish()
    assert [written for written, _ in spy.writes] == [line(ping(100)), line(ping(101))]
    assert outcome.guard == GuardCounts(held=1)


def test_two_lines_in_one_chunk_and_a_line_across_two_are_decided_one_by_one(shop):
    with shop.start() as session:
        session.works(100)
        first = line(ping(1)) + line(call("delete_ticket", ARGS, 2)) + line(ping(3))[:10]
        session.send(first)
        session.send(line(ping(3))[10:] + line(call("post_tickets", {}, 4)) + line(ping(5)))
        session.forwarded += [line(ping(1)), line(ping(3)), line(ping(5))]
        got = [session.read_line() for _ in range(5)]
        session.shown += got
        outcome = session.finish()
    pings = [stub_line(1, "ping"), stub_line(3, "ping"), stub_line(5, "ping")]
    assert [answer for answer in got if answer in pings] == pings
    held = [answer for answer in got if answer not in pings]
    assert [held_token(held[0], 2), held_token(held[1], 4)] and len(held) == 2
    assert outcome.guard == GuardCounts(held=2)
