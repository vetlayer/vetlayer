"""Which refusals are answered, and which are dropped.

A refusal, whatever its cause, is answered when the message is exactly a dict that a strict
reader read, its `id` is exactly an int or exactly a str, its `method` is exactly a str, and the
id can be written back within `MAX_ANSWERED_ID`. The id is written back as the client sent it.
Everything else is dropped and counted, with the same cause.

Each message below that is still dropped has an id that would be written back if the check that
drops it were missing.
"""

import pytest
from test_guard import ARGS, Tokens, assert_dropped, call, make

from vetlayer.guard import MAX_ANSWERED_ID, Guard

OUT = 2**31  # an id that pairing does not accept and that is written back


def assert_dropped_alone(made: Guard, tokens: Tokens, decision, cause: str) -> None:
    assert_dropped(decision, cause)
    assert made.dropped == 1
    assert made.forwarded_calls == 0
    assert tokens.made == 0
    assert made._outstanding == {}


def dropped(message: dict, request_id: object, cause: str) -> None:
    """`message` with the id `request_id` is dropped with `cause`."""
    tokens = Tokens()
    made = make(tokens=tokens)
    assert_dropped_alone(made, tokens, made.decide({**message, "id": request_id}), cause)


# Still dropped: a line no strict reader read, or a batch. No id is ever taken from one.

LINES = {
    "two id keys": '{"jsonrpc":"2.0","id":2147483648,"id":2147483649,"method":"ping","x":1}',
    "two method keys": '{"jsonrpc":"2.0","id":2147483648,"method":"ping","method":"x","x":1}',
    "invalid JSON": '{"jsonrpc":"2.0","id":2147483648,"method":"ping","x":1',
    "an id of 1e400": '{"jsonrpc":"2.0","id":1e400,"method":"ping","x":1}',
    "an id with a lone surrogate": '{"jsonrpc":"2.0","id":"a\\ud800b","method":"ping","x":1}',
    "a batch with a call": (
        '[{"jsonrpc":"2.0","id":2147483648,"method":"tools/call",'
        '"params":{"name":"get_tickets","arguments":{}}}]'
    ),
}
BATCHES = {
    "a batch with an extra key": (
        '[{"jsonrpc":"2.0","id":2147483648,"method":"ping","x":1}]',
        "extra_key",
    ),
    "a batch with jsonrpc 1.0": (
        '[{"jsonrpc":"1.0","id":2147483648,"method":"ping"}]',
        "jsonrpc_version",
    ),
    "a batch with a key that changes objects": (
        '[{"jsonrpc":"2.0","id":2147483648,"method":"ping","params":{"__proto__":{}}}]',
        "unsafe_key",
    ),
}


@pytest.mark.parametrize("what", LINES)
def test_a_line_no_strict_reader_read_is_dropped(what):
    tokens = Tokens()
    made = make(tokens=tokens)
    decision = made.decide_line(LINES[what].encode() + b"\n", 1 << 20)
    assert_dropped_alone(made, tokens, decision, "unreadable")


@pytest.mark.parametrize("what", BATCHES)
def test_a_batch_refused_for_any_cause_is_dropped(what):
    line, cause = BATCHES[what]
    tokens = Tokens()
    made = make(tokens=tokens)
    decision = made.decide_line(line.encode() + b"\n", 1 << 20)
    assert_dropped_alone(made, tokens, decision, cause)


# Still dropped: a message whose `method` is not exactly a str.

NO_METHOD = {
    "no method": ({"jsonrpc": "2.0"}, "not_a_message"),
    "a method that is a list": ({"jsonrpc": "2.0", "method": ["tools/call"]}, "not_a_message"),
    "a method that is a number": ({"jsonrpc": "2.0", "method": 5}, "not_a_message"),
    "a method that is null": ({"jsonrpc": "2.0", "method": None}, "not_a_message"),
    "an answer with jsonrpc 1.0": ({"jsonrpc": "1.0", "result": {}}, "jsonrpc_version"),
    "an answer with an extra key": ({"jsonrpc": "2.0", "result": {}, "x": 1}, "extra_key"),
    "an answer with a look-alike key": (
        {"jsonrpc": "2.0", "error": {"code": 1}, "ID": 2},
        "lookalike",
    ),
    "an answer with a key that changes objects": (
        {"jsonrpc": "2.0", "result": {"__proto__": {}}},
        "unsafe_key",
    ),
}


@pytest.mark.parametrize("what", NO_METHOD)
def test_a_message_whose_method_is_not_a_str_is_dropped(what):
    message, cause = NO_METHOD[what]
    dropped(message, OUT, cause)


# Still dropped: an id that is not exactly an int or a str.

NOT_INT_OR_STR = {
    "true": True,
    "false": False,
    "1.5": 1.5,
    "an infinite float": float("inf"),
    "null": None,
    "[1]": [1],
    '{"a": 1}': {"a": 1},
}
REFUSED = {
    "a call of a guarded tool": (call("delete_ticket", ARGS), "call_id"),
    "a call of a tool that is not guarded": (call("get_tickets", {}), "call_id"),
    "a ping with an extra key": ({"jsonrpc": "2.0", "method": "ping", "x": 1}, "extra_key"),
    "a ping with jsonrpc 1.0": ({"jsonrpc": "1.0", "method": "ping"}, "jsonrpc_version"),
    "a ping with a key that changes objects": (
        {"jsonrpc": "2.0", "method": "ping", "params": {"__proto__": {}}},
        "unsafe_key",
    ),
    "a ping with a look-alike key": (
        {"jsonrpc": "2.0", "method": "ping", "Params": {}},
        "lookalike",
    ),
}


@pytest.mark.parametrize("value", NOT_INT_OR_STR)
@pytest.mark.parametrize("what", REFUSED)
def test_a_refusal_with_an_id_that_is_not_an_int_or_a_str_is_dropped(what, value):
    message, cause = REFUSED[what]
    dropped(message, NOT_INT_OR_STR[value], cause)


@pytest.mark.parametrize("what", REFUSED)
def test_a_refusal_without_an_id_is_dropped(what):
    message, cause = REFUSED[what]
    tokens = Tokens()
    made = make(tokens=tokens)
    without = {key: value for key, value in message.items() if key != "id"}
    assert_dropped_alone(made, tokens, made.decide(without), cause)


# Still dropped: an id that cannot be written back within the bound, for a row other than 12a.

EXTRA_KEY = {"jsonrpc": "2.0", "method": "ping", "x": 1}
EXTRA_KEY_CALL = {**call("get_tickets", {}), "x": 1}
TOO_LONG = {
    "a str whose JSON has 1,025 characters": "x" * (MAX_ANSWERED_ID - 1),
    "an int of 1,025 digits": int("9" * (MAX_ANSWERED_ID + 1)),
    "a negative int whose JSON has 1,025 characters": -int("9" * MAX_ANSWERED_ID),
    "a str with a lone surrogate": "a\ud800b",
    "an int too long to write": 10**5000,
}


@pytest.mark.parametrize("value", TOO_LONG)
@pytest.mark.parametrize("message", [EXTRA_KEY, EXTRA_KEY_CALL], ids=["ping", "tools/call"])
def test_an_id_past_the_bound_is_dropped(message, value):
    dropped(message, TOO_LONG[value], "extra_key")


# Still dropped: a key that looks like `id` and is not `id`, with no `id`.

LOOKALIKE_IDS = ["Id", "ID", "\uff29\uff44", "i\u200bd"]


@pytest.mark.parametrize("key", LOOKALIKE_IDS)
def test_a_look_alike_of_id_without_an_id_is_dropped(key):
    tokens = Tokens()
    made = make(tokens=tokens)
    message = {"jsonrpc": "2.0", key: OUT, "method": "ping"}
    assert_dropped_alone(made, tokens, made.decide(message), "lookalike")
