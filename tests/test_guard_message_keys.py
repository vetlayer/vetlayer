"""With the guard on, a message has only the keys of its kind at its top.

A request or a notification has `jsonrpc`, `id`, `method` and `params`; an answer has
`jsonrpc`, `id`, `result` and `error`. No message of the MCP SDK has another key at the top: its
request and notification types have the first four fields and its answer types the others. So the
guard refuses a message with any other key at its top, cause `extra_key`, after the checks of its
form. A confirmation can differ from the held call in what the token does not bind: the id and
`params._meta`. Its `jsonrpc` is "2.0", as that of every message the guard passes on.
"""

import json

import mcp.types as sdk
import pytest
from test_guard import (
    ARGS,
    DictSub,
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
from test_guard_method_fold import sdk_method_names

import vetlayer.guard as guard_module
from vetlayer.guard import (
    CAUSES,
    REFUSALS,
    Guard,
    is_message,
    is_version_2,
    only_message_keys,
    serialize,
)

SIX = ("jsonrpc", "id", "method", "params", "result", "error")
REQUEST_KEYS = ("jsonrpc", "id", "method", "params")
ANSWER_KEYS = ("jsonrpc", "id", "result", "error")
SENTENCE = (
    "Nothing was done. This message has a key at its top that does not belong there. VetLayer "
    "passes on only jsonrpc, id, method and params on a request or a notification, and only "
    "jsonrpc, id, result and error on an answer. Send it without that key."
)


def as_line(message: object) -> bytes:
    return json.dumps(message).encode() + b"\n"


# The cause and the function


def test_the_cause_stands_after_unsafe_key_and_has_its_sentence():
    assert CAUSES[CAUSES.index("unsafe_key") + 1] == "extra_key"
    assert REFUSALS["extra_key"] == SENTENCE
    assert tuple(REFUSALS) == CAUSES


def test_only_message_keys_is_public_beside_is_message():
    assert {"is_message", "changes_objects", "only_message_keys"} <= set(guard_module.__all__)


def subsets(keys: tuple[str, ...]) -> list[tuple[str, ...]]:
    return [
        tuple(key for number, key in enumerate(keys) if mask >> number & 1)
        for mask in range(1 << len(keys))
    ]


def test_the_keys_of_a_kind_alone_and_together_are_no_extra_key():
    for keys in subsets(("jsonrpc", "id", "params")):
        assert only_message_keys(dict.fromkeys(("method", *keys), 1)), keys
    for keys in subsets(ANSWER_KEYS):
        assert only_message_keys(dict.fromkeys(keys, 1)), keys


@pytest.mark.parametrize("key", ["result", "error"])
def test_a_key_of_an_answer_beside_a_method_is_an_extra_key(key):
    for keys in subsets(("jsonrpc", "id", "params")):
        assert not only_message_keys(dict.fromkeys(("method", key, *keys), 1)), keys


def test_params_without_a_method_is_an_extra_key():
    for keys in subsets(ANSWER_KEYS):
        assert not only_message_keys(dict.fromkeys(("params", *keys), 1)), keys


@pytest.mark.parametrize(
    "key", ["x", "$ref", "$id", "_meta", "Result", "error_", "json_rpc", "", " id", "id "]
)
def test_any_other_key_is_an_extra_key(key):
    assert not only_message_keys({"jsonrpc": "2.0", "id": 1, "method": "ping", key: 1})


@pytest.mark.parametrize(
    "value",
    [DictSub(jsonrpc="2.0"), [{"jsonrpc": "2.0"}], "jsonrpc", None, 5, {StrSub("id"): 1}, {1: 1}],
)
def test_only_message_keys_reads_exactly_a_dict_with_exactly_str_keys(value):
    assert not only_message_keys(value)


def test_only_message_keys_reads_the_keys_and_nothing_inside_them():
    assert only_message_keys({"method": "ping", "params": {"x": 1, "$ref": "#"}})
    assert only_message_keys({"id": 1, "result": {"$id": "1", "method": "tools/call"}})


# Each kind of message


PING_EXTRA = {"jsonrpc": "2.0", "id": 7, "method": "ping", "x": 1}
NOTIFICATION_EXTRA = {"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}
RESULT_EXTRA = {"jsonrpc": "2.0", "id": 3, "result": {}, "x": 1}
ERROR_EXTRA = {"jsonrpc": "2.0", "id": 3, "error": {"code": 1, "message": "no"}, "x": 1}


def test_a_request_with_an_extra_key_is_answered_with_the_refusal():
    made = make()
    decision = made.decide_line(as_line(PING_EXTRA), 65536)
    assert_refused_with_an_error(decision, "extra_key", 7)
    assert decision.message["error"]["message"] == SENTENCE
    assert made.dropped == 0


@pytest.mark.parametrize("message", [NOTIFICATION_EXTRA, RESULT_EXTRA, ERROR_EXTRA])
def test_a_notification_or_an_answer_with_an_extra_key_is_dropped(message):
    made = make()
    assert_dropped(made.decide_line(as_line(message), 65536), "extra_key")
    assert made.dropped == 1


def test_an_unguarded_call_with_an_extra_key_is_refused_and_not_counted():
    made = make(max_calls=5)
    decision = made.decide_line(as_line({**call("get_tickets", {}, 4), "x": 1}), 65536)
    assert_refused(decision, "extra_key", 4)
    assert decision.tool is None
    assert made.forwarded_calls == 0
    assert_forwarded(made.decide(call("get_tickets", {}, 5)))
    assert made.forwarded_calls == 1


def test_a_guarded_call_with_an_extra_key_and_no_token_is_refused_and_not_held():
    tokens = Tokens()
    made = make(tokens=tokens)
    decision = made.decide({**call("delete_ticket", ARGS, 4), "x": 1})
    assert_refused(decision, "extra_key", 4)
    assert tokens.made == 0
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"


def test_a_guarded_call_with_an_extra_key_spends_the_token_it_presents():
    """The spending step runs first, as always: the token is spent and confirms nothing."""
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made, "delete_ticket", ARGS, request_id=1)
    token = tokens.token(0)
    decision = made.decide({**confirming("delete_ticket", ARGS, token, 2), "x": 1})
    assert_refused(decision, "extra_key", 2)
    assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=0, dropped=0)"
    assert_refused(made.decide(confirming("delete_ticket", ARGS, token, 3)), "used", 3)


def test_a_confirmation_with_a_key_the_held_call_did_not_have_is_refused():
    for key in ("x", "$ref", "_meta", "Result"):
        tokens = Tokens()
        made = make(tokens=tokens)
        hold(made, "delete_ticket", ARGS, request_id=1)
        token = tokens.token(0)
        message = {**confirming("delete_ticket", ARGS, token, 2), key: {"ticket_id": 8}}
        assert_refused(made.decide(message), "extra_key", 2)
        assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=0, dropped=0)"


def test_a_confirmation_may_differ_from_the_held_call_in_its_id():
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made, "delete_ticket", ARGS, request_id=1)
    message = confirming("delete_ticket", ARGS, tokens.token(0), "other-id")
    expected = {**message, "params": {"name": "delete_ticket", "arguments": dict(ARGS)}}
    assert_confirmed(made.decide(message), "delete_ticket", expected)


# A key of the other kind

ANSWER_PARTS = {
    "result": {"result": {}},
    "error": {"error": {"code": 1, "message": "no"}},
    "both": {"result": {}, "error": {"code": 1}},
    "a null error": {"error": None},
}


@pytest.mark.parametrize("part", ANSWER_PARTS)
@pytest.mark.parametrize("tool", ["delete_ticket", "get_tickets"])
def test_a_call_with_a_part_of_an_answer_is_refused_and_not_held_or_forwarded(tool, part):
    tokens = Tokens()
    made = make(tokens=tokens)
    decision = made.decide({**call(tool, ARGS, 4), **ANSWER_PARTS[part]})
    assert_refused(decision, "extra_key", 4)
    assert tokens.made == 0
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"


@pytest.mark.parametrize("part", ANSWER_PARTS)
def test_another_request_with_a_part_of_an_answer_is_refused(part):
    made = make()
    message = {"jsonrpc": "2.0", "id": 5, "method": "ping", **ANSWER_PARTS[part]}
    assert_refused_with_an_error(made.decide(message), "extra_key", 5)


@pytest.mark.parametrize("part", ANSWER_PARTS)
def test_a_notification_with_a_part_of_an_answer_is_dropped(part):
    made = make()
    message = {"jsonrpc": "2.0", "method": "notifications/initialized", **ANSWER_PARTS[part]}
    assert_dropped(made.decide(message), "extra_key")
    assert made.dropped == 1


@pytest.mark.parametrize("answer", [{"result": {}}, {"error": {"code": 1, "message": "no"}}])
def test_an_answer_with_params_is_dropped(answer):
    made = make()
    message = {"jsonrpc": "2.0", "id": 3, **answer, "params": {}}
    assert_dropped(made.decide(message), "extra_key")
    assert_dropped(made.decide({**message, "id": None}), "extra_key")


OTHER_KIND = {
    "a call with a result": {**call("get_tickets", {}, 4), "result": {}},
    "a call with a null error": {**call("get_tickets", {}, 4), "error": None},
    "a ping with an error": {"jsonrpc": "2.0", "id": 5, "method": "ping", "error": {"code": 1}},
    "a notification with a result": {
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "result": {},
    },
    "an answer with params": {"jsonrpc": "2.0", "id": 3, "result": {}, "params": {}},
}


@pytest.mark.parametrize("place", ["first", "middle", "last"])
@pytest.mark.parametrize("what", OTHER_KIND)
def test_a_batch_with_an_element_of_the_other_kind_is_dropped(what, place):
    ping = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
    answer = {"jsonrpc": "2.0", "id": 8, "result": {}}
    element = OTHER_KIND[what]
    batch = {
        "first": [element, ping, answer],
        "middle": [ping, element, answer],
        "last": [ping, answer, element],
    }[place]
    made = make()
    expected = "unreadable" if element.get("method") == "tools/call" else "extra_key"
    assert_dropped(made.decide_line(as_line(batch), 65536), expected)


def test_a_confirmation_with_a_result_is_refused_and_spends_its_proposal():
    """As for any extra key: the spending step runs first, so the token is spent and a later
    confirmation of the same call reads `used`."""
    for part in ANSWER_PARTS.values():
        tokens = Tokens()
        made = make(tokens=tokens)
        hold(made, "delete_ticket", ARGS, request_id=1)
        message = {**confirming("delete_ticket", ARGS, tokens.token(0), 2), **part}
        assert_refused(made.decide(message), "extra_key", 2)
        assert repr(made) == "Guard(outstanding=0, spent=1, forwarded_calls=0, dropped=0)"
        again = confirming("delete_ticket", ARGS, tokens.token(0), 3)
        assert_refused(made.decide(again), "used", 3)


def test_messages_of_each_kind_with_only_their_keys_pass():
    made = make()
    for message in (
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "result": {}},
        {"jsonrpc": "2.0", "id": 3, "error": {"code": 1, "message": "no"}},
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "no"}},
        {"jsonrpc": "2.0", "id": None, "result": None},
    ):
        assert_forwarded(made.decide(message))
    assert made.dropped == 0


# A batch


@pytest.mark.parametrize("where", ["first", "last", "alone"])
@pytest.mark.parametrize("extra", [NOTIFICATION_EXTRA, RESULT_EXTRA, PING_EXTRA])
def test_a_batch_with_an_element_that_has_an_extra_key_is_dropped(where, extra):
    ping = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
    batch = {"first": [extra, ping], "last": [ping, extra], "alone": [extra]}[where]
    made = make()
    assert_dropped(made.decide_line(as_line(batch), 65536), "extra_key")
    assert made.dropped == 1


def test_in_a_batch_the_earlier_checks_name_their_causes_first():
    extra = {"x": 1}
    made = make()
    proto = [{**NOTIFICATION_EXTRA, "params": {"__proto__": {}}}]
    assert_dropped(made.decide(proto), "unsafe_key")
    call_beside = [{**call("get_tickets", {}, 1), **extra}]
    assert_dropped(made.decide(call_beside), "unreadable")
    no_form = [{"jsonrpc": "2.0", "id": 1, **extra}, NOTIFICATION_EXTRA]
    assert_dropped(made.decide(no_form), "not_a_message")


def test_a_batch_of_messages_with_only_the_keys_of_their_kinds_is_forwarded():
    made = make()
    batch = [
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "result": {}},
        {"jsonrpc": "2.0", "id": 3, "error": {"code": 1, "message": "no"}},
    ]
    assert_forwarded(made.decide(batch))


# The reference line, and the order of the causes

REF = {
    "jsonrpc": "2.0",
    "id": 9,
    "method": "tools/call",
    "params": {"$ref": "1", "name": "get_tickets", "arguments": {}},
    "x": {"$id": "1", "name": "delete_ticket", "arguments": {"ticket_id": 7}},
}


def test_the_reference_line_with_its_target_at_the_top_is_refused():
    made = make()
    assert_refused(made.decide_line(as_line(REF), 65536), "extra_key", 9)
    assert made.forwarded_calls == 0
    without_id = {key: value for key, value in REF.items() if key != "id"}
    assert_dropped(made.decide_line(as_line(without_id), 65536), "extra_key")


@pytest.mark.parametrize("key", ["Method", "METHOD", "Params", "Id", "JSONRPC", "par-ams"])
def test_a_look_alike_of_a_key_of_a_request_is_still_a_look_alike(key):
    made = make()
    message = {"jsonrpc": "2.0", "id": 1, "method": "ping", key: 1}
    assert_refused_with_an_error(made.decide(message), "lookalike", 1)
    assert_dropped(made.decide([message]), "unreadable")


@pytest.mark.parametrize("key", ["json_rpc", "_id", "method_", "Result", "ERROR", "result_"])
def test_a_key_the_look_alike_check_does_not_fold_to_one_of_the_four_is_an_extra_key(key):
    """Keys keep their underscore, and the look-alike check is about `jsonrpc`, `id`, `method`
    and `params`; these keys were passed on before and are extra keys now."""
    made = make()
    message = {"jsonrpc": "2.0", "id": 1, "method": "ping", key: 1}
    assert_refused_with_an_error(made.decide(message), "extra_key", 1)


def test_the_causes_before_this_one_are_named_first():
    made = make()
    proto = {**PING_EXTRA, "__proto__": {}}
    assert_refused_with_an_error(made.decide(proto), "unsafe_key", 7)
    twin = {**PING_EXTRA, "Method": "ping"}
    assert_refused_with_an_error(made.decide(twin), "lookalike", 7)
    method = {**PING_EXTRA, "method": "Tools/Call"}
    assert_refused_with_an_error(made.decide(method), "lookalike", 7)
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 15, "foo": 1}), "not_a_message")


def test_the_rules_of_a_call_come_after_this_one():
    made = make()
    positional = {**call("get_tickets", {}, 4), "x": 1}
    positional["params"] = ["get_tickets", {}]
    assert_refused(made.decide(positional), "extra_key", 4)


# Honest traffic: every envelope the installed SDK writes

ENVELOPES = (sdk.JSONRPCRequest, sdk.JSONRPCNotification, sdk.JSONRPCResponse, sdk.JSONRPCError)


def field_names(model: type) -> set[str]:
    return {field.alias or name for name, field in model.model_fields.items()}


def test_the_sdk_envelopes_have_exactly_the_keys_of_their_kinds_and_drop_any_other():
    assert field_names(sdk.JSONRPCRequest) == set(REQUEST_KEYS)
    assert field_names(sdk.JSONRPCNotification) == set(REQUEST_KEYS) - {"id"}
    assert field_names(sdk.JSONRPCResponse) == set(ANSWER_KEYS) - {"error"}
    assert field_names(sdk.JSONRPCError) == set(ANSWER_KEYS) - {"result"}
    written = sdk.JSONRPCRequest.model_validate({**PING_EXTRA, "x": 1})
    assert "x" not in json.loads(written.model_dump_json(by_alias=True, exclude_unset=True))


def written_by_the_sdk(envelope: object) -> bytes:
    """A line as the SDK's stdio transport writes the message (`mcp.client.stdio`)."""
    return (envelope.model_dump_json(by_alias=True, exclude_unset=True) + "\n").encode()


def sdk_envelopes() -> list[tuple[str, object]]:
    """A request and a notification of every method the SDK knows, one with `_meta` and one
    without, and an answer and an error for each id."""
    found: list[tuple[str, object]] = []
    for number, method in enumerate(sorted(sdk_method_names())):
        params: dict = {"_meta": {"progressToken": number}}
        if method == "tools/call":
            params.update(name="get_tickets", arguments={"status": "open"})
        found.append(
            (f"request {method}", sdk.JSONRPCRequest(jsonrpc="2.0", id=number, method=method))
        )
        found.append(
            (
                f"request {method} with params",
                sdk.JSONRPCRequest(jsonrpc="2.0", id=number, method=method, params=params),
            )
        )
        found.append(
            (f"notification {method}", sdk.JSONRPCNotification(jsonrpc="2.0", method=method))
        )
        found.append(
            (
                f"notification {method} with params",
                sdk.JSONRPCNotification(jsonrpc="2.0", method=method, params=params),
            )
        )
    for request_id in (0, "a-1"):
        found.append(
            (f"result {request_id}", sdk.JSONRPCResponse(jsonrpc="2.0", id=request_id, result={}))
        )
        error = sdk.ErrorData(code=sdk.INVALID_REQUEST, message="no", data={"x": 1})
        found.append(
            (f"error {request_id}", sdk.JSONRPCError(jsonrpc="2.0", id=request_id, error=error))
        )
    return found


def test_the_sdk_writes_an_envelope_of_every_kind():
    kinds = {type(envelope) for _, envelope in sdk_envelopes()}
    assert kinds == set(ENVELOPES)
    assert len(sdk_envelopes()) > 80


@pytest.mark.parametrize(("what", "envelope"), sdk_envelopes(), ids=lambda value: str(value))
def test_every_envelope_the_sdk_writes_has_no_extra_key_and_jsonrpc_2_0(what, envelope):
    data = written_by_the_sdk(envelope)
    assert only_message_keys(json.loads(data)), what
    assert is_version_2(json.loads(data)), what
    decision = make().decide_line(data, 1 << 20)
    assert decision.cause not in ("extra_key", "jsonrpc_version"), what
    # Every request in this table has an int id, and the SDK's `JSONRPCRequest.id` is a strict
    # int or a str, so no request it writes is refused with the cause `call_id`. A `tools/call`
    # written as a notification has none, and is refused for that alone.
    if what.startswith("notification tools/call"):
        assert (decision.kind, decision.cause) == ("drop", "call_id"), what
    else:
        assert decision.cause != "call_id", what


def test_a_guarded_call_the_sdk_writes_is_held_and_its_confirmation_confirmed():
    tokens = Tokens()
    made: Guard = make(tokens=tokens)
    params = {"name": "delete_ticket", "arguments": dict(ARGS)}
    first = written_by_the_sdk(
        sdk.JSONRPCRequest(jsonrpc="2.0", id=1, method="tools/call", params=params)
    )
    assert made.decide_line(first, 1 << 20).guard == "held"
    confirm = {**params, "arguments": {**ARGS, "confirm_token": tokens.token(0)}}
    second = written_by_the_sdk(
        sdk.JSONRPCRequest(jsonrpc="2.0", id=2, method="tools/call", params=confirm)
    )
    decision = made.decide_line(second, 1 << 20)
    assert decision.guard == "confirmed"
    assert decision.line == serialize(call("delete_ticket", dict(ARGS), 2))


# Every key is read, of a message of each kind

FULL = {
    "a request with its four keys": {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
    "a result answer with its three": {"jsonrpc": "2.0", "id": 1, "result": {}},
    "an error answer with its three": {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": 1, "message": "no"},
    },
}


@pytest.mark.parametrize("what", FULL)
def test_a_message_with_every_key_of_its_kind_and_one_after_them_is_refused(what):
    """The key after the last one of its kind is read, alone and in a batch."""
    message = {**FULL[what], "x": 1}
    made = make()
    if "method" in message:
        assert_refused_with_an_error(made.decide(message), "extra_key", 1)
    else:
        assert_dropped(made.decide(message), "extra_key")
    ping = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
    assert_dropped(made.decide([ping, message]), "extra_key")
    assert_dropped(made.decide([message]), "extra_key")


def test_a_method_of_any_type_gives_the_keys_of_a_request_and_the_form_is_refused_first():
    """`only_message_keys` reads whether `method` is there, not its type, so `{"method": None}`
    has only keys of a request. It is still no message, and the guard names its form."""
    assert only_message_keys({"method": None})
    assert only_message_keys({"jsonrpc": "2.0", "id": 1, "method": None, "params": {}})
    assert not only_message_keys({"jsonrpc": "2.0", "id": 1, "method": None, "result": {}})
    made = make()
    for message in (
        {"method": None},
        {"jsonrpc": "2.0", "id": 1, "method": None, "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": None, "result": {}},
    ):
        assert not is_message(message)
        assert_dropped(made.decide(message), "not_a_message")


def test_an_answer_with_a_null_id_is_held_to_the_keys_of_its_kind():
    made = make()
    for answer in (
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "no"}, "x": 1},
        {"jsonrpc": "2.0", "id": None, "result": {}, "x": 1},
    ):
        assert_dropped(made.decide(answer), "extra_key")
        assert_dropped(made.decide([answer]), "extra_key")


@pytest.mark.parametrize("method", sorted(sdk_method_names()))
def test_no_method_of_the_sdk_may_carry_an_extra_key(method):
    made = make()
    params = {"name": "get_tickets", "arguments": {}} if method == "tools/call" else {}
    request = {"jsonrpc": "2.0", "id": 4, "method": method, "params": params, "x": 1}
    decision = made.decide(request)
    assert decision.cause == "extra_key", decision
    assert decision.kind == "answer"
    notification = {"jsonrpc": "2.0", "method": method, "params": params, "x": 1}
    assert_dropped(made.decide(notification), "extra_key")
    in_a_batch = "unreadable" if method == "tools/call" else "extra_key"
    assert_dropped(made.decide([notification]), in_a_batch)


def test_is_message_is_the_same_as_before_this_rule():
    """The HTTP layer compares its own copy with it: a request with a result is still a
    message, and `only_message_keys` is what refuses it."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "ping", "result": {}}
    assert is_message(message) and not only_message_keys(message)
    answer = {"jsonrpc": "2.0", "id": 1, "result": {}, "params": {}}
    assert is_message(answer) and not only_message_keys(answer)


# The rule as a property: a generated message passes only with the keys of its kind

VALUES = {
    "jsonrpc": ["2.0", "2.0", "1.0", 2],
    "id": [1, "a", None],
    "method": ["ping", "notifications/initialized", "tools/list"],
    "params": [{}, {"cursor": "c"}],
    "result": [{}, None, {"tools": []}],
    "error": [{"code": 1, "message": "no"}, None],
}
EXTRAS = ["x", "_meta", "$ref", "Result", "json_rpc", ""]


@pytest.mark.parametrize("seed", range(40))
def test_a_generated_message_is_forwarded_only_with_the_keys_of_its_kind(seed):
    import random

    rng = random.Random(seed)
    made = make()
    for _ in range(200):
        keys = [key for key in SIX if rng.random() < 0.5]
        keys += [rng.choice(EXTRAS)] if rng.random() < 0.2 else []
        rng.shuffle(keys)
        message = {key: rng.choice(VALUES.get(key, [1])) for key in keys}
        decision = made.decide(message)
        kind = REQUEST_KEYS if "method" in message else ANSWER_KEYS
        if not is_message(message):
            assert decision.cause == "not_a_message", message
        elif not is_version_2(message):
            assert decision.cause == "jsonrpc_version", message
        elif set(message) <= set(kind):
            assert decision.kind == "forward", message
        else:
            assert decision.guard == "refused", message
            assert decision.cause == "extra_key", message
