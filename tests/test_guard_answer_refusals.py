"""Which refusals are answered, and which are dropped.

A refusal, whatever its cause, is answered when the message is exactly a dict that a strict
reader read, its `id` is exactly an int or exactly a str, its `method` is exactly a str, and the
id can be written back within `MAX_ANSWERED_ID`. The id is written back as the client sent it.
Everything else is dropped and counted, with the same cause.

Most messages below that are still dropped carry an id that would be written back if the check
that drops them were missing. The others are the messages with no id; those with an infinite
float or an int too long to write as their id, which `serialize` cannot write either; and three
lines no strict reader read, from which no id is taken at all: invalid JSON, an id of 1e400 and
an id with a lone surrogate.
"""

import json
import unicodedata

import pytest
from test_guard import (
    ARGS,
    BrokenAtTheMethod,
    Clock,
    Tokens,
    assert_dropped,
    call,
    config,
    confirming,
    error,
    hold,
    make,
    refusal,
)

from vetlayer.guard import MAX_ANSWERED_ID, Guard, serialize
from vetlayer.record import id_kind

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


# Now answered: a refusal of a message with an id that is an int or a str within the bound and
# a `method` that is a str, whatever the row that refuses it.

IDS = {
    "-1": -1,
    "2**31": 2**31,
    "2**63": 2**63,
    "an empty string": "",
    "a leading space": " a",
    "a trailing space": "a ",
    "an accented string": "caf\u00e9",
    "a string of 129 characters": "x" * 129,
    # Changed by lower-casing, by NFC and by NFKC: it comes back as it was sent.
    "a string that case and normalization change": "Caf\u00c9 e\u0301 \uff21",
}


def confirmation(token: str, arguments: dict | None = None, **top: object) -> dict:
    """A confirmation of the held call, `delete_ticket` with `ARGS`, that presents `token`."""
    message = confirming("delete_ticket", ARGS if arguments is None else arguments, token, 1)
    return {**message, **top}


def unguarded(token: str, **arguments: object) -> dict:
    return call("get_tickets", {"confirm_token": token, **arguments})


def met_twice() -> dict:
    """A call of a guarded tool in which one list stands twice (row 9)."""
    shared = [1]
    return call("delete_ticket", {**ARGS, "a": shared, "b": shared})


def ping(**top: object) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": "ping", **top}


# What a case is: the cause, the form of the answer, the message (given the token of a held
# call), the guard it goes to, and whether the message presents the token.
ANSWERED = {
    "unsafe_key, tools/call": (
        "unsafe_key",
        "result",
        lambda token: confirmation(token, {**ARGS, "x": {"__proto__": {}}, "confirm_token": token}),
        "plain",
        True,
    ),
    "unsafe_key, ping": (
        "unsafe_key",
        "error",
        lambda _: ping(params={"__proto__": {}}),
        "plain",
        False,
    ),
    "lookalike, a top-level key of tools/call": (
        "lookalike",
        "result",
        lambda token: confirmation(token, Jsonrpc="2.0"),
        "plain",
        True,
    ),
    "lookalike, a top-level key of ping": (
        "lookalike",
        "error",
        lambda _: ping(Params={}),
        "plain",
        False,
    ),
    "lookalike, a look-alike of id beside the id": (
        "lookalike",
        "error",
        lambda _: ping(Id=3),
        "plain",
        False,
    ),
    "lookalike, the method": (
        "lookalike",
        "error",
        lambda token: confirmation(token, method="Tools/Call"),
        "plain",
        True,
    ),
    "lookalike, the token parameter of a guarded tool": (
        "lookalike",
        "result",
        lambda token: call("delete_ticket", {**ARGS, "Confirm_Token": token}),
        "plain",
        True,
    ),
    "lookalike, the token parameter of a tool that is not guarded": (
        "lookalike",
        "result",
        lambda token: call("get_tickets", {"Confirm_Token": token}),
        "plain",
        True,
    ),
    "jsonrpc_version, tools/call": (
        "jsonrpc_version",
        "result",
        lambda token: confirmation(token, jsonrpc="1.0"),
        "plain",
        True,
    ),
    "jsonrpc_version, tools/list": (
        "jsonrpc_version",
        "error",
        lambda _: {"jsonrpc": "1.0", "id": 1, "method": "tools/list"},
        "plain",
        False,
    ),
    "extra_key, tools/call": (
        "extra_key",
        "result",
        lambda token: confirmation(token, x=1),
        "plain",
        True,
    ),
    "extra_key, ping": ("extra_key", "error", lambda _: ping(x=1), "plain", False),
    "unreadable, arguments that are a list": (
        "unreadable",
        "result",
        lambda _: call("delete_ticket", [7]),
        "plain",
        False,
    ),
    "unreadable, a list met twice in a call of a guarded tool": (
        "unreadable",
        "result",
        lambda _: met_twice(),
        "plain",
        False,
    ),
    "cap, a tool that is not guarded": ("cap", "result", unguarded, "capped", True),
    "internal, tools/call": ("internal", "result", confirmation, "broken", False),
    "internal, ping": ("internal", "error", lambda _: ping(), "broken", False),
    "call_id_range, a confirmation": ("call_id_range", "result", confirmation, "plain", True),
}


# The cases whose row names the tool of the call: rows 9, 10 and 12a, for a guarded tool.
NAMING_THE_TOOL = (
    "unreadable, a list met twice in a call of a guarded tool",
    "lookalike, the token parameter of a guarded tool",
    "call_id_range, a confirmation",
)


def guard_for(kind: str, tokens: Tokens) -> Guard:
    """A guard with the call `delete_ticket` with `ARGS` held, but for the broken one; the capped
    one has passed on the one call it may."""
    if kind == "broken":
        return BrokenAtTheMethod(config(), Clock(), tokens)
    made = make(tokens=tokens, **({"max_calls": 1} if kind == "capped" else {}))
    hold(made)
    if kind == "capped":
        assert made.decide(call("get_tickets", {}, request_id=9)).kind == "forward"
    return made


@pytest.mark.parametrize("value", IDS)
@pytest.mark.parametrize("what", ANSWERED)
def test_a_refusal_with_such_an_id_is_answered_with_its_id(what, value):
    cause, form, build, kind, presents = ANSWERED[what]
    request_id = IDS[value]
    answer = refusal if form == "result" else error
    if cause == "call_id_range":
        tool = "delete_ticket"
    else:  # with the id 1, the same refusal, which names the same tool
        twin = guard_for(kind, Tokens()).decide(build(Tokens.token(0)))
        assert twin.message == answer(1, cause), twin
        tool = twin.tool
    if what in NAMING_THE_TOOL:
        assert tool == "delete_ticket"
    tokens = Tokens()
    made = guard_for(kind, tokens)
    forwarded = made.forwarded_calls
    decision = made.decide({**build(Tokens.token(0)), "id": request_id})
    assert (decision.kind, decision.guard, decision.cause) == ("answer", "refused", cause)
    assert decision.message == answer(request_id, cause)
    assert decision.line == serialize(decision.message)
    assert decision.tool == tool
    written = json.loads(decision.line)["id"]
    assert type(written) is type(request_id) and written == request_id
    assert made.dropped == 0
    assert made.forwarded_calls == forwarded
    assert tokens.made == (0 if kind == "broken" else 1)
    assert len(made._outstanding) == (0 if presents or kind == "broken" else 1)


def test_the_bound_is_the_same_for_every_row():
    """A str whose JSON has exactly `MAX_ANSWERED_ID` characters is written back, one more is
    not, for rows other than 12a as for row 12a."""
    rows = {
        "extra_key": (ping(x=1), {**call("get_tickets", {}), "x": 1}),
        "call_id_range": (call("delete_ticket", ARGS),),
    }
    for cause, messages in rows.items():
        for message in messages:
            fits = "x" * (MAX_ANSWERED_ID - 2)
            decision = make().decide({**message, "id": fits})
            assert decision.kind == "answer" and json.loads(decision.line)["id"] == fits
            assert decision.cause == cause
            digits = int("9" * MAX_ANSWERED_ID)
            assert make().decide({**message, "id": digits}).kind == "answer"
            negative = -int("9" * (MAX_ANSWERED_ID - 1))
            assert make().decide({**message, "id": negative}).kind == "answer"
            assert_dropped(make().decide({**message, "id": fits + "x"}), cause)


@pytest.mark.parametrize("key", LOOKALIKE_IDS)
def test_a_look_alike_of_id_beside_an_id_out_of_range_is_answered_with_the_id(key):
    """As with an id that pairing accepts: the refusal is `lookalike`, and the id written back
    is the one under `id`."""
    for request_id in (1, OUT):
        made = make()
        decision = made.decide({"jsonrpc": "2.0", "id": request_id, key: 3, "method": "ping"})
        assert decision.message == error(request_id, "lookalike")
        assert made.dropped == 0


def test_the_id_that_case_and_normalization_change_is_one_they_change_within_the_bound():
    value = IDS["a string that case and normalization change"]
    assert value.lower() != value
    assert unicodedata.normalize("NFC", value) != value
    assert unicodedata.normalize("NFKC", value) != value
    assert id_kind(value) is None
    assert len(json.dumps(value)) <= MAX_ANSWERED_ID
