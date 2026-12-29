"""The guard passes on only what is clearly a message, and nothing with a key that changes
objects.

A server may read a line differently from the guard. A JavaScript server may read `__proto__`
or `constructor.prototype` as the object's prototype, where a method hides; another may decode a
JSON string a second time, or find a handler under a method that is a list. So, with the guard
on, a client's line is passed on only when it is a request or a notification (`method` is a
str) or an answer (no `method`, an `id`, and exactly one of `result` and `error`), and only when
no object in it, at any depth, has a key that some servers read as a change to that object.
"""

import json

import pytest
from test_guard import (
    ARGS,
    MARK,
    DictSub,
    ListSub,
    StrSub,
    Tokens,
    assert_confirmed,
    assert_dropped,
    assert_forwarded,
    assert_refused,
    assert_refused_with_an_error,
    call,
    confirming,
    hold,
    make,
)

import vetlayer.guard as guard_module
from vetlayer.guard import CAUSES, REFUSALS, changes_objects, is_message
from vetlayer.record import parse_message

DELETE = {"name": "delete_ticket", "arguments": {"ticket_id": 7}}


def as_line(text: str) -> bytes:
    return text.encode() + b"\n"


# The five lines that reached the server unchanged, with nobody asked

PROTO = as_line(
    json.dumps(
        {"jsonrpc": "2.0", "id": 11, "__proto__": {"method": "tools/call", "params": DELETE}}
    )
)
CONSTRUCTOR = as_line(
    json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "constructor": {"prototype": {"method": "tools/call", "params": DELETE}},
        }
    )
)
STRING = as_line(json.dumps(json.dumps(call("delete_ticket", ARGS, 13))))
METHOD_LIST = as_line(
    json.dumps({"jsonrpc": "2.0", "id": 28, "method": ["tools/call"], "params": DELETE})
)
NO_FORM = b'{"jsonrpc":"2.0","id":15,"foo":1}\n'

FIVE = {
    "__proto__ holding a call": (PROTO, "unsafe_key"),
    "constructor holding a prototype holding a call": (CONSTRUCTOR, "unsafe_key"),
    "a JSON string holding a call": (STRING, "not_a_message"),
    "a method that is a list holding tools/call": (METHOD_LIST, "not_a_message"),
    "an id and nothing else of a message": (NO_FORM, "not_a_message"),
}


def test_the_five_lines_are_the_ones_reported():
    assert PROTO == (
        b'{"jsonrpc": "2.0", "id": 11, "__proto__": {"method": "tools/call", "params": '
        b'{"name": "delete_ticket", "arguments": {"ticket_id": 7}}}}\n'
    )
    assert parse_message(STRING) == json.dumps(call("delete_ticket", ARGS, 13))
    assert json.loads(parse_message(STRING))["method"] == "tools/call"
    assert parse_message(METHOD_LIST)["method"] == ["tools/call"]


@pytest.mark.parametrize("what", FIVE)
def test_each_of_the_five_lines_is_dropped_with_its_cause(what):
    data, cause = FIVE[what]
    made = make()
    assert_dropped(made.decide_line(data, 65536), cause)
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=1)"


# The two causes


def test_the_two_causes_stand_after_unreadable():
    assert CAUSES[CAUSES.index("unreadable") + 1 : CAUSES.index("unreadable") + 3] == (
        "not_a_message",
        "unsafe_key",
    )


def test_the_two_refusals_are_these_sentences():
    assert REFUSALS["not_a_message"] == (
        "Nothing was done. VetLayer passes on only what is clearly a request or a notification, "
        "which has a method that is a string, or an answer, which has an id and either a result "
        "or an error. Send the message again in that form."
    )
    assert REFUSALS["unsafe_key"] == (
        "Nothing was done. This message has a key that some servers do not read as a name but "
        "as a change to the object it is in: __proto__, <<, json_class, or constructor with a "
        "prototype in it. Send it without that key."
    )


def test_the_two_functions_are_public():
    assert {"is_message", "changes_objects"} <= set(guard_module.__all__)


# What a message is

PING = {"jsonrpc": "2.0", "id": 2, "method": "ping"}

NOT_MESSAGES = {
    "a method that is null": {"jsonrpc": "2.0", "id": 1, "method": None},
    "a method that is a number": {"jsonrpc": "2.0", "id": 1, "method": 5},
    "a method that is a float": {"jsonrpc": "2.0", "id": 1, "method": 1.5},
    "a method that is true": {"jsonrpc": "2.0", "id": 1, "method": True},
    "a method that is false": {"jsonrpc": "2.0", "id": 1, "method": False},
    "a method that is a list": {"jsonrpc": "2.0", "id": 1, "method": []},
    "a method that is a dict": {"jsonrpc": "2.0", "id": 1, "method": {"tools/call": 1}},
    "a method that is a list holding a str": {"jsonrpc": "2.0", "id": 1, "method": ["ping"]},
    "a method that is null, with a result": {"id": 1, "method": None, "result": {}},
    "no method and no id": {"jsonrpc": "2.0", "params": {}},
    "a result without an id": {"jsonrpc": "2.0", "result": {}},
    "an error without an id": {"jsonrpc": "2.0", "error": {"code": 1}},
    "an id without a result or an error": {"jsonrpc": "2.0", "id": 1},
    "an id with both a result and an error": {"jsonrpc": "2.0", "id": 1, "result": {}, "error": {}},
    "an empty object": {},
    "only the version": {"jsonrpc": "2.0"},
}


@pytest.mark.parametrize("what", NOT_MESSAGES)
def test_an_object_that_is_not_clearly_a_message_is_dropped(what):
    made = make()
    message = NOT_MESSAGES[what]
    assert not is_message(message)
    assert_dropped(made.decide(message), "not_a_message")
    assert made.dropped == 1


MESSAGES = {
    "a request": PING,
    "a notification": {"jsonrpc": "2.0", "method": "notifications/initialized"},
    "a notification with nothing else": {"method": "notifications/initialized"},
    "a request with an empty method": {"jsonrpc": "2.0", "id": 1, "method": ""},
    "a result": {"jsonrpc": "2.0", "id": 3, "result": {}},
    "an error": {"jsonrpc": "2.0", "id": 3, "error": {"code": -1, "message": "no"}},
    "a result with a null id": {"jsonrpc": "2.0", "id": None, "result": {}},
    "an error with a null id": {"jsonrpc": "2.0", "id": None, "error": {"code": -32700}},
    "a result that is null": {"jsonrpc": "2.0", "id": "a", "result": None},
}


@pytest.mark.parametrize("what", MESSAGES)
def test_a_request_a_notification_and_an_answer_are_messages_and_are_forwarded(what):
    made = make()
    assert is_message(MESSAGES[what])
    assert_forwarded(made.decide(MESSAGES[what]))
    assert made.dropped == 0


@pytest.mark.parametrize(
    "value",
    [DictSub(PING), [PING], "ping", 5, None, True, (PING,)],
)
def test_only_exactly_a_dict_is_a_message(value):
    assert not is_message(value)


def test_is_message_reads_the_keys_and_nothing_inside_them():
    assert is_message({"method": "x", "params": {"__proto__": 1}})
    assert is_message({"id": {"__proto__": 1}, "result": [1]})


# What else stands at the top of a line

TOP_VALUES = {
    "a string": "tools/call",
    "an empty string": "",
    "a number": 5,
    "a float": -1.5,
    "true": True,
    "false": False,
    "null": None,
    "an empty list": [],
    "an empty object": {},
    "a list holding a number": [5],
    "a list holding a string": ["ping"],
    "a list holding null": [None],
    "a list holding a list": [[PING]],
    "a list holding an empty list": [[]],
    "a list with one unclear element among clear ones": [
        PING,
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ],
    "a list with a method that is a list": [{"jsonrpc": "2.0", "id": 1, "method": ["ping"]}],
}


@pytest.mark.parametrize("what", TOP_VALUES)
def test_a_value_at_the_top_that_is_not_a_message_or_a_batch_of_them_is_dropped(what):
    made = make()
    assert_dropped(made.decide(TOP_VALUES[what]), "not_a_message")
    assert made.dropped == 1


@pytest.mark.parametrize(
    "line",
    [b'"tools/call"\n', b"5\n", b"true\n", b"false\n", b"null\n", b"[]\n", b"{}\n", b"[1]\n"],
)
def test_such_a_line_is_dropped_as_it_comes_from_the_client(line):
    assert_dropped(make().decide_line(line, 65536), "not_a_message")


# Keys that change objects

CHANGING = {
    "__proto__": {"__proto__": {"method": "tools/call"}},
    "<<": {"<<": {"method": "tools/call"}},
    "json_class": {"json_class": "Ticket"},
    "constructor holding prototype": {"constructor": {"prototype": {"method": "tools/call"}}},
    "constructor holding an empty prototype": {"constructor": {"prototype": {}}},
    "constructor holding a null prototype": {"constructor": {"prototype": None}},
    "__proto__ that is null": {"__proto__": None},
    "__proto__ that is a string": {"__proto__": "x"},
}


@pytest.mark.parametrize("what", CHANGING)
def test_a_changing_key_at_the_top_of_a_request_is_refused_with_an_error(what):
    made = make()
    message = {**PING, **CHANGING[what]}
    assert changes_objects(message)
    decision = made.decide(message)
    assert_refused_with_an_error(decision, "unsafe_key", 2)
    assert decision.tool is None


def _deep(inner: object, levels: int) -> object:
    for level in range(levels):
        inner = {"k": inner} if level % 2 == 0 else [inner]
    return inner


PLACES = {
    "in params": lambda key: {**PING, "params": key},
    "in a list in params": lambda key: {**PING, "params": {"items": [1, key]}},
    "in _meta": lambda key: {**PING, "params": {"_meta": key}},
    "in the arguments of an unguarded call": lambda key: call("get_tickets", key),
    "deeper in the arguments of an unguarded call": lambda key: call(
        "get_tickets", {"filter": key}
    ),
    "in the arguments of a guarded call": lambda key: call("delete_ticket", {**ARGS, "x": key}),
    "in params of a guarded call": lambda key: call("delete_ticket", ARGS, _meta=key),
    "50 levels deep": lambda key: {**PING, "params": _deep(key, 50)},
    "in the value of a key that is a list": lambda key: {**PING, "params": {"a": [[[key]]]}},
}


@pytest.mark.parametrize("key", CHANGING)
@pytest.mark.parametrize("place", PLACES)
def test_a_changing_key_anywhere_in_a_request_is_refused(key, place):
    made = make()
    message = PLACES[place](CHANGING[key])
    assert changes_objects(message)
    decision = made.decide(message)
    assert decision.kind == "answer" and decision.cause == "unsafe_key"
    if message["method"] == "tools/call":
        assert_refused(decision, "unsafe_key", 1)
    else:
        assert_refused_with_an_error(decision, "unsafe_key", 2)
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"


@pytest.mark.parametrize("key", CHANGING)
def test_a_changing_key_in_an_answer_is_dropped(key):
    made = make()
    for answer in (
        {"jsonrpc": "2.0", "id": 3, "result": CHANGING[key]},
        {"jsonrpc": "2.0", "id": 3, "result": {"content": [CHANGING[key]]}},
        {"jsonrpc": "2.0", "id": 3, "error": {"code": 1, "data": CHANGING[key]}},
        {"jsonrpc": "2.0", "id": 3, "result": {}, **CHANGING[key]},
    ):
        assert_dropped(made.decide(answer), "unsafe_key")
    assert made.dropped == 4


@pytest.mark.parametrize("key", CHANGING)
def test_a_changing_key_in_a_notification_is_dropped(key):
    message = {"jsonrpc": "2.0", "method": "notifications/progress", "params": CHANGING[key]}
    assert_dropped(make().decide(message), "unsafe_key")


@pytest.mark.parametrize("key", CHANGING)
def test_a_changing_key_in_a_batch_is_dropped(key):
    made = make()
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    for batch in (
        [notification, {**notification, "params": CHANGING[key]}],
        [{**notification, **CHANGING[key]}],
        [notification, {"jsonrpc": "2.0", "id": 4, "result": {"a": [CHANGING[key]]}}],
    ):
        assert_dropped(made.decide(batch), "unsafe_key")
    assert made.dropped == 3


def test_a_changing_key_is_named_before_a_look_alike_and_before_the_form():
    """The order of the rows: a changing key, then a look-alike key or method, then the form."""
    made = make()
    both = {**PING, "Method": "tools/call", "params": {"__proto__": {}}}
    assert_refused_with_an_error(made.decide(both), "unsafe_key", 2)
    method = {**PING, "method": "Tools/Call", "<<": {}}
    assert_refused_with_an_error(made.decide(method), "unsafe_key", 2)
    assert_dropped(
        made.decide({"jsonrpc": "2.0", "id": 1, "ID": 2, "json_class": "A"}), "unsafe_key"
    )
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "ID": 2}), "lookalike")
    assert_dropped(made.decide({"jsonrpc": "2.0", "method": ["x"], "Params": {}}), "lookalike")


def test_in_a_batch_a_changing_key_is_named_before_a_call_or_a_look_alike():
    made = make()
    notification = {"jsonrpc": "2.0", "method": "notifications/x"}
    for batch in (
        [call("delete_ticket", ARGS), {**notification, "params": {"__proto__": {}}}],
        [{"jsonrpc": "2.0", "id": 1, "Method": "ping", "<<": {}}],
        [{**call("get_tickets"), "method": "Tools/Call", "json_class": "A"}],
        [notification, [call("delete_ticket", ARGS)], {"constructor": {"prototype": {}}}],
    ):
        assert_dropped(made.decide(batch), "unsafe_key")
    assert made.dropped == 4


def test_a_subclass_of_str_dict_or_list_is_no_message_and_is_not_scanned_as_one():
    """Every value is judged by its exact type, as a parser makes it."""
    made = make()
    assert not is_message({"jsonrpc": "2.0", "id": 1, "method": StrSub("ping")})
    assert not is_message({"jsonrpc": "2.0", "method": StrSub("notifications/x")})
    assert not is_message(DictSub({"jsonrpc": "2.0", "id": 1, "result": {}}))
    assert is_message({"jsonrpc": "2.0", "id": StrSub("a"), "result": DictSub()})
    assert not made._check_message(ListSub([PING]))
    assert not made._check_message([PING, DictSub(PING)])
    assert made._check_message([PING])
    assert not changes_objects({"params": ListSub([{"__proto__": 1}])})
    assert not changes_objects({"params": DictSub({"<<": 1})})
    assert_dropped(made.decide({**PING, "method": StrSub("ping")}), "lookalike")
    assert_dropped(made.decide(ListSub([PING])), "unreadable")
    assert_dropped(made.decide([PING, DictSub(PING)]), "unreadable")


def test_a_changing_key_on_an_object_that_is_not_a_message_is_that_key():
    made = make()
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "<<": {"id": 2}}), "unsafe_key")
    assert_dropped(made.decide([{"__proto__": {}}]), "unsafe_key")
    assert_dropped(made.decide([5, {"x": {"json_class": "A"}}]), "unsafe_key")


ALLOWED = {
    "constructor holding a dict without prototype": {"constructor": {"name": "x"}},
    "constructor that is a string": {"constructor": "x"},
    "constructor holding a list with prototype": {"constructor": [{"x": 1}, "prototype"]},
    "constructor holding prototype as a value": {"constructor": {"name": "prototype"}},
    "prototype alone": {"prototype": {"method": "tools/call"}},
    "prototype holding constructor": {"prototype": {"constructor": 1}},
    "a key holding __proto__ as a part": {"x__proto__": 1, "__proto__x": 2, "__proto": 3},
    "a key holding << as a part": {"<<<": 1, "a<<": 2, "<": 3},
    "a key holding json_class as a part": {"json_classes": 1, "_json_class": 2},
    "a key in another case": {"__PROTO__": 1, "JSON_CLASS": 2, "Constructor": {"prototype": 1}},
    "a value that is __proto__": {"name": "__proto__", "list": ["__proto__", "<<"]},
    "a value that is json_class": {"name": "json_class"},
    "a value that is constructor": {"name": "constructor", "prototype": "constructor"},
}


@pytest.mark.parametrize("what", ALLOWED)
def test_a_key_that_only_resembles_a_changing_key_is_passed_on(what):
    made = make()
    for message in ({**PING, "params": ALLOWED[what]}, call("get_tickets", ALLOWED[what])):
        assert not changes_objects(message)
        assert_forwarded(made.decide(message))
    assert made.dropped == 0


def test_changes_objects_reads_dicts_and_lists_at_any_depth():
    assert not changes_objects({})
    assert not changes_objects([])
    assert not changes_objects("__proto__")
    assert not changes_objects(5)
    assert changes_objects({"__proto__": 1})
    assert changes_objects([[[{"a": [{"<<": 1}]}]]])
    assert changes_objects(_deep({"json_class": "A"}, 5000))
    assert not changes_objects(_deep({"json": "A"}, 5000))


def test_changes_objects_reads_exactly_dicts_and_lists_as_a_parser_makes_them():
    """A subclass is no value of a line; at the top the guard drops one as unreadable."""
    assert not changes_objects(DictSub({"__proto__": 1}))
    assert not changes_objects(ListSub([{"__proto__": 1}]))
    assert not changes_objects({"constructor": DictSub({"prototype": 1})})
    assert changes_objects({"constructor": {"prototype": DictSub()}})
    made = make()
    assert_dropped(made.decide(DictSub({**PING, "__proto__": 1})), "unreadable")
    assert_dropped(made.decide(ListSub([{"__proto__": 1}])), "unreadable")


def test_changes_objects_ends_on_a_value_that_holds_itself():
    loop: dict = {"a": 1}
    loop["self"] = loop
    assert not changes_objects(loop)
    loop["list"] = [loop, [loop]]
    assert not changes_objects(loop)
    loop["list"].append({"<<": 1})
    assert changes_objects(loop)
    ring: list = []
    ring.append(ring)
    assert not changes_objects(ring)


def test_a_wide_value_is_read_without_raising():
    wide = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "ping",
        "params": [{"k": [i]} for i in range(20000)],
    }
    assert_forwarded(make().decide(wide))
    wide["params"][-1]["__proto__"] = 1
    assert_refused_with_an_error(make().decide(wide), "unsafe_key")


# Tokens in a refused line: the spending step of row 4, and nothing more


def _proto_carrying(token: str) -> dict:
    inner = {
        "method": "tools/call",
        "params": {**DELETE, "arguments": {**ARGS, "confirm_token": token}},
    }
    return {"jsonrpc": "2.0", "id": 11, "__proto__": inner}


PRESENTED = {
    "a method that is a list, presenting it": (
        lambda token: {**confirming("delete_ticket", ARGS, token), "method": ["tools/call"]},
        "not_a_message",
    ),
    "a method that is null, presenting it": (
        lambda token: {**confirming("delete_ticket", ARGS, token), "method": None},
        "not_a_message",
    ),
    "no method and no answer, presenting it": (
        lambda token: {
            "jsonrpc": "2.0",
            "id": 2,
            "params": {"arguments": {"confirm_token": token}},
        },
        "not_a_message",
    ),
    "a changing key beside a presented token": (
        lambda token: {**confirming("delete_ticket", ARGS, token, None), "<<": {}},
        "unsafe_key",
    ),
    "a batch with a changing key, the token presented at its top": (
        lambda token: [
            {"method": "notifications/x", "params": {"arguments": {"confirm_token": token}}},
            {"method": "notifications/x", "params": {"__proto__": {}}},
        ],
        "unsafe_key",
    ),
    "a batch of what is not a message, the token presented at its top": (
        lambda token: [{"jsonrpc": "2.0", "params": {"arguments": {"confirm_token": token}}}],
        "not_a_message",
    ),
}


@pytest.mark.parametrize("how", PRESENTED)
def test_a_token_a_refused_line_presents_is_spent(how):
    """A line refused for its form or a changing key spends what the spending step of row 4
    spends in any line: the token argument of the line, or of a message at the top of a
    batch."""
    build, cause = PRESENTED[how]
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    hold(made)
    decision = made.decide(build(tokens.token(0)))
    assert decision.cause == cause
    assert repr(made).startswith("Guard(outstanding=1, spent=1, ")
    again = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
    assert_refused(again, "used", 3)
    confirmed = made.decide(confirming("delete_ticket", ARGS, tokens.token(1), 4))
    assert_confirmed(confirmed, "delete_ticket", call("delete_ticket", ARGS, 4))


NOT_PRESENTED = {
    "__proto__ holding the confirming call": (_proto_carrying, "unsafe_key"),
    "constructor.prototype holding the confirming call": (
        lambda token: {
            "jsonrpc": "2.0",
            "id": 12,
            "constructor": {"prototype": confirming("delete_ticket", ARGS, token)},
        },
        "unsafe_key",
    ),
    "<< holding the confirming call": (
        lambda token: {"jsonrpc": "2.0", "id": 12, "<<": confirming("delete_ticket", ARGS, token)},
        "unsafe_key",
    ),
    "the token deep in a line that is not a message": (
        lambda token: {"jsonrpc": "2.0", "id": 2, "x": [{"y": {"z": [token]}}]},
        "not_a_message",
    ),
    "the token as a key in a line that is not a message": (
        lambda token: {"jsonrpc": "2.0", "id": 2, "x": {token: 1}},
        "not_a_message",
    ),
    "a JSON string holding the confirming call": (
        lambda token: json.dumps(confirming("delete_ticket", ARGS, token)),
        "not_a_message",
    ),
    "a JSON string holding a JSON string holding the confirming call": (
        lambda token: json.dumps(json.dumps(confirming("delete_ticket", ARGS, token))),
        "not_a_message",
    ),
    "a batch of answers and something else holding it": (
        lambda token: [{"jsonrpc": "2.0", "id": 1, "result": {}}, {"a": token}],
        "not_a_message",
    ),
    "a batch holding a list holding the confirming call's arguments": (
        lambda token: [[{"arguments": {"confirm_token": token}}]],
        "not_a_message",
    ),
    "a batch holding a changing key and the token under it": (
        lambda token: [{"method": "notifications/x", "params": {"__proto__": {"t": token}}}],
        "unsafe_key",
    ),
}


@pytest.mark.parametrize("how", NOT_PRESENTED)
def test_a_token_elsewhere_in_a_refused_line_is_not_spent_and_still_confirms(how):
    """A refused line is never forwarded, so no server reads a token that stands elsewhere in
    it; the token stays outstanding."""
    build, cause = NOT_PRESENTED[how]
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    decision = made.decide(build(tokens.token(0)))
    assert decision.cause == cause
    assert repr(made).startswith("Guard(outstanding=1, spent=0, ")
    confirmed = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
    assert_confirmed(confirmed, "delete_ticket", call("delete_ticket", ARGS, 3))


def carrying(data: bytes, token: str) -> bytes:
    """One of the five lines with `token` as the token argument of the call inside it."""
    if data == STRING:
        inner = json.dumps(confirming("delete_ticket", ARGS, token, 13))
        return as_line(json.dumps(inner))
    confirming_args = b'{"ticket_id": 7, "confirm_token": "' + token.encode() + b'"}'
    changed = data.replace(b'{"ticket_id": 7}', confirming_args)
    assert token.encode() in changed
    return changed


@pytest.mark.parametrize("what", ["__proto__", "constructor", "string"])
def test_the_token_inside_line_one_two_or_three_is_not_spent(what):
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    data = carrying(
        {"__proto__": PROTO, "constructor": CONSTRUCTOR, "string": STRING}[what], tokens.token(0)
    )
    cause = "not_a_message" if what == "string" else "unsafe_key"
    assert_dropped(made.decide_line(data, 65536), cause)
    assert repr(made) == "Guard(outstanding=1, spent=0, forwarded_calls=0, dropped=1)"
    confirmed = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
    assert_confirmed(confirmed, "delete_ticket", call("delete_ticket", ARGS, 3))


@pytest.mark.parametrize(
    "text",
    ["not json", "", "{", '{"a":1,"a":2}', "[" * 100_000, "5", '"' + MARK + '"', "\ud800"],
)
def test_a_line_that_is_a_string_of_anything_is_dropped_without_raising(text):
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    assert_dropped(made.decide(text), "not_a_message")
    assert repr(made) == "Guard(outstanding=1, spent=0, forwarded_calls=0, dropped=1)"


def test_a_token_in_a_clear_message_is_spent_only_where_it_is_presented():
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    assert_forwarded(made.decide({**PING, "params": {"x": [tokens.token(0)]}}))
    assert_forwarded(made.decide({"jsonrpc": "2.0", "id": 5, "result": {tokens.token(0): 1}}))
    assert repr(made) == "Guard(outstanding=1, spent=0, forwarded_calls=0, dropped=0)"


def nested_strings(size: int) -> bytes:
    """A line of about `size` bytes: a JSON string holding a JSON string, and so on, each level
    written with \\u0022 and \\u005c escapes, so that each decode is barely shorter."""
    text = "x"
    while True:
        wrapped = '"' + text.replace("\\", "\\u005c").replace('"', "\\u0022") + '"'
        if len(wrapped) > size:
            return as_line(text)
        text = wrapped


def test_the_nested_strings_are_escaped_one_character_at_a_time_as_written():
    def by_character(size: int) -> bytes:
        text = "x"
        while True:
            escaped = "".join(
                "\\u0022" if c == '"' else "\\u005c" if c == "\\" else c for c in text
            )
            wrapped = '"' + escaped + '"'
            if len(wrapped) > size:
                return as_line(text)
            text = wrapped

    for size in (1, 10, 100, 1000, 5000, 1 << 16):
        assert nested_strings(size) == by_character(size), size


def test_a_line_of_nested_strings_is_decided_without_decoding_what_it_holds():
    """The guard reads a line that is a JSON string once. For this line of 4 MiB, a guard that
    decodes the string it holds again and again, as long as that is a string, took 1.0 s with
    `json.loads` and 8.4 s with `parse_message`; one that reads it once took 0.03 s. The bound
    lies between."""
    import time

    data = nested_strings(1 << 22)
    assert data.startswith(b'"') and b"\\u005c" in data
    made = make()
    made.decide(None)
    start = time.process_time()
    assert_dropped(made.decide_line(data, 1 << 24), "not_a_message")
    assert time.process_time() - start < 0.3


# Honest traffic

HONEST = [
    {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {"sampling": {}, "elicitation": {}},
            "clientInfo": {"name": "bikeshop-client", "version": "1.0"},
        },
    },
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 1, "method": "ping"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    call("get_tickets", {"status": "open"}, 3),
    {
        "jsonrpc": "2.0",
        "id": "s-1",
        "result": {
            "role": "assistant",
            "content": {"type": "text", "text": "The tire is flat."},
            "model": "bikeshop-model",
        },
    },
    {"jsonrpc": "2.0", "id": "e-1", "result": {"action": "accept", "content": {"ok": True}}},
    {"jsonrpc": "2.0", "id": "s-2", "error": {"code": -1, "message": "User rejected sampling"}},
    {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 3}},
    [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "method": "notifications/roots/list_changed"},
    ],
]


def test_honest_traffic_is_passed_on_and_a_guarded_call_is_held_and_confirmed():
    tokens = Tokens()
    made = make(tokens=tokens)
    for message in HONEST:
        assert_forwarded(made.decide(message))
    hold(made)
    confirmed = made.decide(confirming("delete_ticket", ARGS, tokens.token(0)))
    assert_confirmed(confirmed, "delete_ticket", call("delete_ticket", ARGS, 2))
    assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=2, dropped=0)"
