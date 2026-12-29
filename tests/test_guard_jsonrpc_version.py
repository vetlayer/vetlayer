"""With the guard on, a message is passed on only when `jsonrpc` at its top is exactly "2.0".

MCP requires `"jsonrpc": "2.0"` on every message, and the SDK writes it on every one. The recorder
writes a message with another value there, or with none, as an `other` event, so a call that the
guard let through with it would be in the report as one that was not passed on. The guard
refuses such a message, or a batch with such an element at its top, cause `jsonrpc_version`,
after the check of its form and before the check of its keys.
"""

import json

import pytest
from test_guard import (
    ARGS,
    ODD,
    StrSub,
    Tokens,
    assert_dropped,
    assert_refused,
    assert_refused_with_an_error,
    call,
    confirming,
    hold,
    make,
)

import vetlayer.guard as guard_module
from vetlayer.guard import CAUSES, REFUSALS, is_message, only_message_keys

SENTENCE = (
    'Nothing was done. VetLayer passes on only messages that have "jsonrpc": "2.0" at their top. '
    "Send the message again with it."
)
ABSENT = object()
VALUES = {
    "absent": ABSENT,
    "null": None,
    "the number 2": 2,
    "the number 2.0": 2.0,
    '"1.0"': "1.0",
    '"2"': "2",
    '"2.00"': "2.00",
    '" 2.0"': " 2.0",
    '"2.0 "': "2.0 ",
    "an empty string": "",
    "true": True,
    "a list": ["2.0"],
    "an object with $id": {"$id": "1", "name": "delete_ticket", "arguments": ARGS},
    "a str subclass": StrSub("2.0"),
    "a NUL after 2.0": "2.0\u0000",
    "fullwidth digits and stop": "\uff12\uff0e\uff10",
}


def with_version(message: dict, value: object) -> dict:
    changed = dict(message)
    if value is ABSENT:
        del changed["jsonrpc"]
    else:
        changed["jsonrpc"] = value
    return changed


KINDS = {
    "a ping": lambda tokens: {"jsonrpc": "2.0", "id": 7, "method": "ping"},
    "a notification": lambda tokens: {"jsonrpc": "2.0", "method": "notifications/initialized"},
    "a guarded call": lambda tokens: call("delete_ticket", ARGS, 1),
    "an unguarded call": lambda tokens: call("get_tickets", {}, 1),
    "a confirmation": lambda tokens: confirming("delete_ticket", ARGS, tokens.token(0)),
    "a result answer": lambda tokens: {"jsonrpc": "2.0", "id": 3, "result": {}},
    "an error answer": lambda tokens: {
        "jsonrpc": "2.0",
        "id": 3,
        "error": {"code": 1, "message": "no"},
    },
    "an answer with a null id": lambda tokens: {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32700, "message": "no"},
    },
}
PING = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
NOTIFICATION = {"jsonrpc": "2.0", "method": "notifications/initialized"}
PLACES = {
    "alone": lambda message: message,
    "first in a batch": lambda message: [message, PING, NOTIFICATION],
    "in the middle of a batch": lambda message: [PING, message, NOTIFICATION],
    "last in a batch": lambda message: [PING, NOTIFICATION, message],
}


# The cause and the function


def test_the_cause_stands_after_extra_key_and_has_its_sentence():
    assert CAUSES[CAUSES.index("extra_key") + 1] == "jsonrpc_version"
    assert CAUSES[CAUSES.index("jsonrpc_version") + 1] == "call_id"
    assert REFUSALS["jsonrpc_version"] == SENTENCE
    assert tuple(REFUSALS) == CAUSES


def test_is_version_2_is_public_beside_is_message_and_only_message_keys():
    assert {"is_message", "only_message_keys", "is_version_2"} <= set(guard_module.__all__)
    assert guard_module.is_version_2.__doc__


def test_is_version_2_is_true_only_of_exactly_a_dict_with_jsonrpc_exactly_the_str_2_0():
    is_version_2 = guard_module.is_version_2
    assert is_version_2({"jsonrpc": "2.0"})
    assert is_version_2({"jsonrpc": "2.0", "id": 1, "method": "ping", "x": [1]})
    for value in VALUES.values():
        assert not is_version_2(with_version({"jsonrpc": "2.0", "method": "ping"}, value))
    for item in (
        [{"jsonrpc": "2.0"}],
        '{"jsonrpc": "2.0"}',
        None,
        2.0,
        type("D", (dict,), {})({"jsonrpc": "2.0"}),
    ):
        assert not is_version_2(item)


def test_is_message_and_only_message_keys_do_not_read_jsonrpc():
    """The HTTP layer imports `is_message`: neither function changes with this rule."""
    for value in VALUES.values():
        message = with_version({"jsonrpc": "2.0", "id": 1, "method": "ping"}, value)
        assert is_message(message)
        assert only_message_keys(message)


# Every path of a refusal


def expected_cause(kind: str, place: str) -> str:
    """A batch that holds a `tools/call` is dropped `unreadable` before any check of its form."""
    calls = ("a guarded call", "an unguarded call", "a confirmation")
    return "unreadable" if place != "alone" and kind in calls else "jsonrpc_version"


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("value", VALUES)
def test_a_message_without_jsonrpc_2_0_is_refused_and_nothing_goes_on(value, kind, place):
    tokens = Tokens()
    made = make(tokens=tokens)
    confirmation = kind == "a confirmation"
    if confirmation:
        hold(made)
    message = with_version(KINDS[kind](tokens), VALUES[value])
    decision = made.decide(PLACES[place](message))
    cause = expected_cause(kind, place)
    if place != "alone" or kind in ("a notification", *[k for k in KINDS if "answer" in k]):
        assert_dropped(decision, cause)
        dropped = 1
    elif kind == "a ping":
        assert_refused_with_an_error(decision, cause, 7)
        dropped = 0
    else:
        assert_refused(decision, cause, 2 if confirmation else 1)
        dropped = 0
    assert decision.guard == "refused"
    assert tokens.made == (1 if confirmation else 0)
    assert made.forwarded_calls == 0
    spent = 1 if confirmation else 0
    assert repr(made) == (
        f"Guard(outstanding=0, spent={spent}, forwarded_calls=0, dropped={dropped})"
    )
    if confirmation:
        again = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
        assert_refused(again, "used", 3)
        assert made.forwarded_calls == 0


@pytest.mark.parametrize("value", VALUES)
def test_the_answer_of_the_guard_has_jsonrpc_2_0_whatever_the_client_sent(value):
    made = make()
    for message in (call("get_tickets", {}, 1), {"jsonrpc": "2.0", "id": 1, "method": "ping"}):
        decision = made.decide(with_version(message, VALUES[value]))
        assert decision.kind == "answer"
        assert json.loads(decision.line)["jsonrpc"] == "2.0"
        assert decision.message["jsonrpc"] == "2.0"


@pytest.mark.parametrize("value", ["1.0", 2, ABSENT])
def test_a_confirmation_refused_for_its_jsonrpc_spends_its_token_and_nothing_runs(value):
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    confirmation = with_version(confirming("delete_ticket", ARGS, tokens.token(0)), value)
    assert_refused(made.decide(confirmation), "jsonrpc_version", 2)
    assert_refused(made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3)), "used", 3)
    assert made.forwarded_calls == 0
    assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=0, dropped=0)"


def test_a_first_call_without_jsonrpc_2_0_is_not_held():
    tokens = Tokens()
    made = make(tokens=tokens)
    first = call("delete_ticket", ARGS)
    del first["jsonrpc"]
    assert_refused(made.decide(first), "jsonrpc_version")
    assert_refused(
        made.decide({**call("delete_ticket", ARGS), "jsonrpc": "1.0"}), "jsonrpc_version"
    )
    assert tokens.made == 0
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"


@pytest.mark.parametrize("odd", ODD)
def test_a_value_no_parser_produces_in_jsonrpc_is_refused_for_the_version(odd):
    """Before the values of a guarded call are read (`unreadable`): a value that is not exactly
    the str "2.0" is refused for that alone, on a first call and on a confirmation."""
    tokens = Tokens()
    made = make(tokens=tokens)
    first = made.decide({**call("delete_ticket", ARGS), "jsonrpc": ODD[odd]()})
    assert_refused(first, "jsonrpc_version")
    assert first.tool is None
    hold(made)
    confirmation = confirming("delete_ticket", ARGS, tokens.token(0))
    assert_refused(made.decide({**confirmation, "jsonrpc": ODD[odd]()}), "jsonrpc_version", 2)
    assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=0, dropped=0)"


# Two faults on one line: the cause that is named


FIRST = {
    "a line no strict reader reads": (
        lambda made: made.decide_line(b'{"jsonrpc":"1.0","id":1,"id":2,"method":"ping"}\n', 4096),
        "unreadable",
    ),
    "a key that changes objects": (
        lambda made: made.decide({"jsonrpc": "1.0", "id": 1, "method": "ping", "__proto__": {}}),
        "unsafe_key",
    ),
    "a look-alike key": (
        lambda made: made.decide({"jsonrpc": "1.0", "id": 1, "method": "ping", "Params": {}}),
        "lookalike",
    ),
    "a look-alike of jsonrpc and no jsonrpc": (
        lambda made: made.decide({"JSONRPC": "2.0", "id": 1, "method": "ping"}),
        "lookalike",
    ),
    "a look-alike method": (
        lambda made: made.decide(
            {**call("delete_ticket", ARGS), "jsonrpc": 2, "method": "Tools/Call"}
        ),
        "lookalike",
    ),
    "no message": (lambda made: made.decide({"jsonrpc": "1.0", "id": 1}), "not_a_message"),
    "a method that is a list": (
        lambda made: made.decide({"id": 1, "method": ["tools/call"], "params": {}}),
        "not_a_message",
    ),
    "a key that changes objects, in a batch": (
        lambda made: made.decide([PING, {"jsonrpc": "1.0", "method": "ping", "__proto__": {}}]),
        "unsafe_key",
    ),
    "a call in a batch": (
        lambda made: made.decide([{**call("get_tickets", {}), "jsonrpc": "1.0"}]),
        "unreadable",
    ),
    "an element that is no message, in a batch": (
        lambda made: made.decide([{"jsonrpc": "1.0", "method": "ping", "id": 1}, 5]),
        "not_a_message",
    ),
}
AFTER = {
    "an extra key": {"jsonrpc": "1.0", "id": 1, "method": "ping", "x": 1},
    "an extra key, in a batch": [PING, {"jsonrpc": "1.0", "method": "ping", "id": 2, "x": 1}],
    "an extra key on an element, another with jsonrpc 1.0": [
        {**PING, "x": 1},
        {"jsonrpc": "1.0", "method": "ping", "id": 2},
    ],
    "params that are a list": {
        "jsonrpc": "1.0",
        "id": 1,
        "method": "tools/call",
        "params": ["delete_ticket"],
    },
    "a look-alike tool name": {**call("Delete_Ticket", ARGS), "jsonrpc": "1.0"},
    "a value no parser produces": {**call("delete_ticket", {"t": StrSub("x")}), "jsonrpc": "1.0"},
    "a look-alike of the token key": {
        **call("get_tickets", {"Confirm_Token": "x"}),
        "jsonrpc": "1.0",
    },
    "a token nobody issued": {**confirming("delete_ticket", ARGS, "never-issued"), "jsonrpc": 2},
    "a guarded call without a readable id": {
        **call("delete_ticket", ARGS, request_id=1.5),
        "jsonrpc": "1.0",
    },
}


@pytest.mark.parametrize("what", FIRST)
def test_an_earlier_cause_is_named_before_jsonrpc_version(what):
    run, cause = FIRST[what]
    decision = run(make())
    assert (decision.guard, decision.cause) == ("refused", cause)


@pytest.mark.parametrize("what", AFTER)
def test_jsonrpc_version_is_named_before_a_later_cause(what):
    decision = make().decide(AFTER[what])
    assert (decision.guard, decision.cause) == ("refused", "jsonrpc_version")


def test_the_cap_is_named_after_jsonrpc_version():
    made = make(max_calls=1)
    made.decide(call("get_tickets", {}))
    assert_refused(made.decide({**call("get_tickets", {}), "jsonrpc": "1.0"}), "jsonrpc_version")
    assert_refused(made.decide(call("get_tickets", {})), "cap")


# The specification


def spec() -> str:
    return " ".join((guard_module.__doc__ or "").split())


def test_the_specification_no_longer_says_that_jsonrpc_is_not_read():
    text = spec()
    for words in (
        "which the guard neither binds nor reads",
        "It does not read `jsonrpc`",
        "(`_meta`, `jsonrpc`)",
        "a confirmation may carry another `jsonrpc`",
        "`_meta`, the id or `jsonrpc`",
    ):
        assert words not in text, words


def test_the_specification_says_what_the_guard_does_with_jsonrpc():
    text = spec()
    rows = text[text.index(" 0. ") : text.index("What is not spent.")]
    assert rows.count("cause `jsonrpc_version`") == 2
    decision = text[text.index("The decision is a relay") : text.index(" 0. ")]
    assert "`_check_version` refuses, as `jsonrpc_version`" in decision
    for words in (
        'every message the guard passes on has `jsonrpc` exactly "2.0", so a confirmation cannot '
        'differ from the held call there, and the rewritten line carries "2.0"',
        "A part it does not bind (`_meta`) can hold the target of a reference",
        "It does not bind or show `_meta` or the id; a confirmation may differ from the held call "
        "in those.",
        'A message has `jsonrpc` exactly "2.0" (`is_version_2`)',
    ):
        assert words in text, words
