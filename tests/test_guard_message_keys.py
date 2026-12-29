"""With the guard on, a message has no key at its top beside those of a JSON-RPC message.

No message of the MCP SDK has another key at the top: its four envelope types have exactly the
fields `jsonrpc`, `id`, `method`, `params`, `result` and `error`. So the guard refuses a message
with any other key at its top, cause `extra_key`, after the checks of its form, and nothing stands
at the top of a message beside its own keys. A confirmation can differ from the held call in what
the token does not bind: `jsonrpc`, the id, `params._meta`, and `result` and `error`.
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
from vetlayer.guard import CAUSES, REFUSALS, Guard, is_message, only_message_keys, serialize

SIX = ("jsonrpc", "id", "method", "params", "result", "error")
SENTENCE = (
    "Nothing was done. This message has a key at its top that is not part of a JSON-RPC "
    "message. VetLayer passes on only jsonrpc, id, method, params, result and error there. "
    "Send it without that key."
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


@pytest.mark.parametrize("count", range(len(SIX) + 1))
def test_each_of_the_six_keys_alone_and_together_is_no_extra_key(count):
    for start in range(len(SIX)):
        keys = [SIX[(start + step) % len(SIX)] for step in range(count)]
        assert only_message_keys(dict.fromkeys(keys, 1))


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
    assert only_message_keys({"params": {"x": 1, "$ref": "#"}, "result": {"$id": "1"}})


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


def test_a_confirmation_may_differ_from_the_held_call_in_jsonrpc_and_id():
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made, "delete_ticket", ARGS, request_id=1)
    message = confirming("delete_ticket", ARGS, tokens.token(0), "other-id")
    message["jsonrpc"] = "1.0"
    expected = {**message, "params": {"name": "delete_ticket", "arguments": dict(ARGS)}}
    assert_confirmed(made.decide(message), "delete_ticket", expected)


def test_a_call_that_also_has_a_result_or_an_error_is_held_as_a_call():
    """Both keys are among the six; a message with a `method` that is a str is a request."""
    for extra in ({"result": {}}, {"error": {"code": 1}}, {"result": 1, "error": 2}):
        tokens = Tokens()
        made = make(tokens=tokens)
        decision = made.decide({**call("delete_ticket", ARGS, 4), **extra})
        assert (decision.kind, decision.guard, decision.tool) == ("answer", "held", "delete_ticket")
        assert tokens.made == 1


def test_a_message_with_all_six_keys_and_a_method_that_is_a_str_is_forwarded():
    made = make()
    message = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}, "result": 1, "error": 2}
    assert is_message(message)
    assert_forwarded(made.decide(message))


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


def test_a_batch_of_messages_with_only_the_six_keys_is_forwarded():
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
    without_id = {key: value for key, value in REF.items() if key not in ("jsonrpc", "id")}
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


def test_the_sdk_envelopes_have_exactly_the_six_keys_and_drop_any_other():
    assert set().union(*(field_names(model) for model in ENVELOPES)) == set(SIX)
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
def test_every_envelope_the_sdk_writes_has_no_extra_key(what, envelope):
    data = written_by_the_sdk(envelope)
    assert only_message_keys(json.loads(data)), what
    decision = make().decide_line(data, 1 << 20)
    assert decision.cause != "extra_key", what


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


def test_a_confirmation_may_add_a_result_or_an_error_which_ride_along_unbound():
    """Both are among the six keys, and neither is bound or shown: the confirmed call carries
    them as the client sent them, as it does `jsonrpc` and the id."""
    for extra in ({"result": {"ticket_id": 8}}, {"error": {"code": 1}}):
        tokens = Tokens()
        made = make(tokens=tokens)
        hold(made, "delete_ticket", ARGS, request_id=1)
        message = {**confirming("delete_ticket", ARGS, tokens.token(0), 2), **extra}
        assert_confirmed(
            made.decide(message), "delete_ticket", {**call("delete_ticket", ARGS, 2), **extra}
        )


# Every key is read, of every message

ALL_SIX = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}, "result": 1, "error": 2}


@pytest.mark.parametrize("place", [6, 7, 9])
def test_a_key_after_all_six_is_read_in_a_message_and_in_a_batch(place):
    """However many keys come before it, and when all six of them are there."""
    keys = list(ALL_SIX.items()) + [(f"k{number}", number) for number in range(place - 6)]
    message = dict(keys[:place] + [("x", 1)] + keys[place:])
    assert list(message).index("x") == place
    made = make()
    assert_refused_with_an_error(made.decide(message), "extra_key", 1)
    ping = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
    assert_dropped(made.decide([ping, message]), "extra_key")
    assert_dropped(made.decide([message]), "extra_key")


def test_an_answer_with_a_null_id_is_held_to_the_six_keys():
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
