"""With the guard on, a `tools/call` is passed on only with an id that is a str or an int.

A `tools/call` without an id is a notification, and one with an id of null, a bool, a number with a
fraction or an exponent, a list or an object is no request a peer agrees on: the recorder writes it
as a `notification` or an `other` event, and the report counts it as no call passed on. The guard
refuses every such call, guarded or not, cause `call_id`, after the checks of the message and
before the checks of `params`, its name and its arguments (row 7 of the guard's specification and
after). Such a call has no id that is written back, so it is dropped. Any str and any int pass this
rule; a guarded call still needs an id that pairing accepts, and is refused without one, cause
`call_id_range`, with its id written back (row 12a).
"""

import pytest
from test_guard import (
    ARGS,
    ODD,
    Clock,
    Tokens,
    assert_dropped,
    assert_forwarded,
    assert_refused,
    call,
    confirming,
    hold,
    make,
    refusal,
)

import vetlayer.guard as guard_module
from vetlayer import record, report
from vetlayer.guard import CAUSES, REFUSALS

SENTENCE = (
    "Nothing was done. A tool call needs an id that is a string or a whole number, and this one "
    "has none. VetLayer does not pass on such a call. Send it again with an id."
)
MEANING = "a tool call had no id, or an id that is neither a string nor a whole number"
ABSENT = object()
REFUSED_IDS = {
    "no id": ABSENT,
    "null": None,
    "true": True,
    "false": False,
    "1.5": 1.5,
    "1.0": 1.0,
    "1e3": 1e3,
    "a list": [1],
    "an object": {"n": 1},
    **{f"{name} (no parser makes it)": make_odd() for name, make_odd in ODD.items()},
}
PASSED_IDS = {
    "-1": -1,
    "0": 0,
    "1": 1,
    "2**31": 2**31,
    "2**63": 2**63,
    "10**30": 10**30,
    "an empty string": "",
    '" a "': " a ",
    "a string of 200 characters": "r" * 200,
    "a string outside ASCII": "caf\u00e9-\u0661",
    '"r-1"': "r-1",
}
# What a guarded first call with each of `PASSED_IDS` gets: held when pairing accepts its id,
# refused `call_id_range` otherwise, with its id written back (row 12a).
GUARDED_DECISIONS = {
    "-1": "call_id_range",
    "0": "held",
    "1": "held",
    "2**31": "call_id_range",
    "2**63": "call_id_range",
    "10**30": "call_id_range",
    "an empty string": "call_id_range",
    '" a "': "call_id_range",
    "a string of 200 characters": "call_id_range",
    "a string outside ASCII": "call_id_range",
    '"r-1"': "held",
}


def with_id(message: dict, value: object) -> dict:
    changed = {key: item for key, item in message.items() if key != "id"}
    if value is not ABSENT:
        changed = {"jsonrpc": "2.0", "id": value, **changed}
    return changed


KINDS = {
    "an unguarded tool": lambda tokens: call("get_tickets", {}),
    "a guarded tool": lambda tokens: call("delete_ticket", ARGS),
    "an unknown name": lambda tokens: call("no_such_tool", {"a": 1}),
    "params that are a list": lambda tokens: {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": ["delete_ticket"],
    },
    "no params": lambda tokens: {"jsonrpc": "2.0", "id": 1, "method": "tools/call"},
    "a name that is no str": lambda tokens: call(7, {}),
    "a confirmation with a valid token": lambda tokens: confirming(
        "delete_ticket", ARGS, tokens.token(0)
    ),
}


# The cause


def test_the_cause_stands_after_jsonrpc_version_and_before_cap_and_has_its_sentence():
    assert CAUSES[CAUSES.index("jsonrpc_version") + 1] == "call_id"
    assert CAUSES[CAUSES.index("call_id") + 1] == "call_id_range"
    assert CAUSES[CAUSES.index("call_id_range") + 1] == "cap"
    assert REFUSALS["call_id"] == SENTENCE
    assert tuple(REFUSALS) == CAUSES


def test_the_recorder_knows_the_cause_and_the_report_says_what_it_means():
    causes = record.GUARD_CAUSES
    assert causes[causes.index("jsonrpc_version") + 1] == "call_id"
    assert causes[causes.index("call_id") + 1] == "call_id_range"
    assert causes[causes.index("call_id_range") + 1] == "cap"
    assert report.GUARD_CAUSE_MEANINGS["call_id"] == MEANING


# Every path of a refusal


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("value", REFUSED_IDS)
def test_a_call_without_an_id_that_is_a_str_or_an_int_is_dropped_and_nothing_goes_on(value, kind):
    tokens = Tokens()
    made = make(tokens=tokens)
    confirmation = kind == "a confirmation with a valid token"
    if confirmation:
        hold(made)
    decision = made.decide(with_id(KINDS[kind](tokens), REFUSED_IDS[value]))
    assert_dropped(decision, "call_id")
    assert decision.tool is None
    assert tokens.made == (1 if confirmation else 0)
    assert made.forwarded_calls == 0
    spent = 1 if confirmation else 0
    assert repr(made) == f"Guard(outstanding=0, spent={spent}, forwarded_calls=0, dropped=1)"
    if confirmation:
        again = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
        assert_refused(again, "used", 3)
        assert made.forwarded_calls == 0


@pytest.mark.parametrize(
    "data",
    [
        b'{"jsonrpc":"2.0","method":"tools/call","params":{"name":"get_tickets"}}\n',
        b'{"jsonrpc":"2.0","id":null,"method":"tools/call","params":{"name":"get_tickets"}}\n',
        b'{"jsonrpc":"2.0","id":1.0,"method":"tools/call","params":{"name":"get_tickets"}}\n',
        b'{"jsonrpc":"2.0","id":1e3,"method":"tools/call","params":{"name":"get_tickets"}}\n',
        b'{"jsonrpc":"2.0","id":true,"method":"tools/call","params":{"name":"delete_ticket"}}\n',
    ],
)
def test_a_line_of_such_a_call_is_dropped(data):
    made = make()
    assert_dropped(made.decide_line(data, 4096), "call_id")
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=1)"


def test_a_refused_call_does_not_count_toward_the_cap():
    made = make(max_calls=1)
    for value in (ABSENT, None, 1.5):
        assert_dropped(made.decide(with_id(call("get_tickets", {}), value)), "call_id")
    assert made.forwarded_calls == 0
    assert_forwarded(made.decide(call("get_tickets", {})))
    assert made.forwarded_calls == 1
    assert_refused(made.decide(call("get_tickets", {})), "cap")


# What passes this rule


@pytest.mark.parametrize("value", PASSED_IDS)
def test_an_unguarded_call_with_an_id_that_is_a_str_or_an_int_is_forwarded(value):
    made = make()
    assert_forwarded(made.decide(with_id(call("get_tickets", {}), PASSED_IDS[value])))
    assert_forwarded(made.decide(with_id(call("no_such_tool", {}), PASSED_IDS[value])))
    assert made.forwarded_calls == 2
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=2, dropped=0)"


def test_the_line_of_an_unguarded_call_with_such_an_id_is_forwarded_as_the_clients_bytes():
    made = make()
    for raw in (b"-1", b"0", b"2147483648", b"100000000000000000000000000000", b'""', b'" a "'):
        data = b'{"jsonrpc":"2.0","id":' + raw + b',"method":"tools/call","params":{"name":"x"}}\n'
        assert_forwarded(made.decide_line(data, 4096))
    assert made.forwarded_calls == 6


@pytest.mark.parametrize("value", PASSED_IDS)
def test_a_guarded_call_with_an_id_that_is_a_str_or_an_int_needs_one_that_pairing_accepts(value):
    tokens = Tokens()
    made = make(tokens=tokens)
    decision = made.decide(with_id(call("delete_ticket", ARGS), PASSED_IDS[value]))
    if GUARDED_DECISIONS[value] == "held":
        assert decision.guard == "held"
        assert tokens.made == 1
    else:
        assert decision.guard == "refused"
        assert decision.cause == "call_id_range"
        assert decision.message == refusal(PASSED_IDS[value], "call_id_range")
        assert decision.tool == "delete_ticket"
        assert tokens.made == 0
        assert made.dropped == 0


# Only a `tools/call`

OTHER_METHODS = ("ping", "tools/list", "notifications/initialized")


@pytest.mark.parametrize("method", OTHER_METHODS)
@pytest.mark.parametrize("value", ["no id", "null", "true", "1.5"])
def test_a_message_of_another_method_with_such_an_id_is_forwarded(method, value):
    made = make()
    message = with_id({"jsonrpc": "2.0", "method": method}, REFUSED_IDS[value])
    assert_forwarded(made.decide(message))
    assert made.forwarded_calls == 0
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"


@pytest.mark.parametrize("value", ["no id", "null", "1.5"])
def test_a_look_alike_of_tools_call_with_such_an_id_is_refused_as_a_look_alike(value):
    message = with_id({"jsonrpc": "2.0", "method": "Tools/Call"}, REFUSED_IDS[value])
    assert_dropped(make().decide(message), "lookalike")


# Two faults on one line: the cause that is named

NO_ID = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "get_tickets"}}
FIRST = {
    "a line no strict reader reads": (
        lambda made: made.decide_line(
            b'{"jsonrpc":"2.0","method":"tools/call","method":"tools/call","params":{}}\n', 4096
        ),
        "unreadable",
    ),
    "a key that changes objects": (
        lambda made: made.decide({**NO_ID, "params": {"name": "x", "__proto__": {}}}),
        "unsafe_key",
    ),
    "a look-alike of id": (lambda made: made.decide({**NO_ID, "Id": 1}), "lookalike"),
    "a look-alike method": (
        lambda made: made.decide({**NO_ID, "method": "Tools/Call"}),
        "lookalike",
    ),
    "a method that is a list": (
        lambda made: made.decide({**NO_ID, "method": ["tools/call"]}),
        "not_a_message",
    ),
    "jsonrpc 1.0": (lambda made: made.decide({**NO_ID, "jsonrpc": "1.0"}), "jsonrpc_version"),
    "no jsonrpc": (
        lambda made: made.decide({"method": "tools/call", "params": {"name": "x"}}),
        "jsonrpc_version",
    ),
    "an extra key": (lambda made: made.decide({**NO_ID, "x": 1}), "extra_key"),
    "a result beside the method": (
        lambda made: made.decide({**NO_ID, "id": None, "result": {}}),
        "extra_key",
    ),
    "a call in a batch": (lambda made: made.decide([NO_ID]), "unreadable"),
}
AFTER = {
    "params that are a list": {**NO_ID, "params": ["get_tickets"]},
    "a look-alike of name": {**NO_ID, "params": {"Name": "get_tickets"}},
    "a name that is no str": {**NO_ID, "params": {"name": None}},
    "arguments that are a list": {**NO_ID, "params": {"name": "get_tickets", "arguments": [1]}},
    "a look-alike tool name": {**NO_ID, "params": {"name": "Delete_Ticket"}},
    "a value no parser produces": {
        **NO_ID,
        "params": {"name": "delete_ticket", "arguments": {"t": ODD["a str subclass"]()}},
    },
    "a look-alike of the token key": {
        **NO_ID,
        "params": {"name": "get_tickets", "arguments": {"Confirm_Token": "x"}},
    },
    "a token nobody issued": with_id(confirming("delete_ticket", ARGS, "never-issued"), None),
}


@pytest.mark.parametrize("what", FIRST)
def test_an_earlier_cause_is_named_before_call_id(what):
    run, cause = FIRST[what]
    decision = run(make())
    assert (decision.guard, decision.cause) == ("refused", cause)


@pytest.mark.parametrize("what", AFTER)
def test_call_id_is_named_before_a_later_cause(what):
    decision = make().decide(AFTER[what])
    assert_dropped(decision, "call_id")


def test_call_id_is_named_before_the_cap_and_a_taken_token_parameter():
    made = make(max_calls=1)
    assert_forwarded(made.decide(call("get_tickets", {})))
    made.mark_token_param_taken("delete_ticket")
    for message in (call("get_tickets", {}), call("delete_ticket", ARGS)):
        assert_dropped(made.decide(with_id(message, ABSENT)), "call_id")
        assert_dropped(made.decide(with_id(message, 1.5)), "call_id")
    assert_refused(made.decide(call("get_tickets", {})), "cap")


@pytest.mark.parametrize("cause", ["used", "other_tool", "other_arguments", "expired"])
def test_call_id_is_named_before_what_is_wrong_with_a_token(cause):
    tokens = Tokens()
    clock = Clock()
    made = make(clock=clock, tokens=tokens)
    hold(made)
    if cause == "used":
        made.decide(confirming("delete_ticket", ARGS, tokens.token(0)))
        message = confirming("delete_ticket", ARGS, tokens.token(0), 3)
    elif cause == "other_tool":
        message = confirming("post_tickets", ARGS, tokens.token(0))
    elif cause == "other_arguments":
        message = confirming("delete_ticket", {"ticket_id": 8}, tokens.token(0))
    else:
        clock.now += 10_000
        message = confirming("delete_ticket", ARGS, tokens.token(0))
    before = made.forwarded_calls
    assert_dropped(made.decide(with_id(message, None)), "call_id")
    assert made.forwarded_calls == before


# The specification


def spec() -> str:
    return " ".join((guard_module.__doc__ or "").split())


def test_the_specification_does_not_say_that_an_unguarded_call_needs_no_readable_id():
    assert "It needs no readable id" not in spec()


def test_the_specification_says_what_the_guard_does_with_the_id_of_a_call():
    text = spec()
    rows = text[text.index(" 0. ") : text.index("What is not spent.")]
    assert rows.count("cause `call_id`") == 1
    decision = text[text.index("The decision is a relay") : text.index(" 0. ")]
    assert "`_check_call_id`" in decision
    for words in (
        "a `tools/call` needs an id that is exactly a str or exactly an int",
        "A message has `jsonrpc` exactly",
    ):
        assert words in text, words
