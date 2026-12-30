"""The guard over HTTP refuses every message the guard of the stdio proxy refuses, and passes on
those it passes on. The messages are the tables of the tests of that guard, so one that is added
there is tried here too. What the HTTP layer refuses beyond them has tests of its own."""

import json
from typing import Any

import pytest
from http_guard_support import FORMS, encoded, error_of, rig, text_of, with_answer, with_token
from http_guard_support import call as http_call
from test_guard import call, make
from test_guard_call_id import KINDS as CALL_KINDS
from test_guard_call_id import PASSED_IDS, REFUSED_IDS, with_id
from test_guard_clear_lines import (
    ALLOWED,
    CHANGING,
    FIVE,
    MESSAGES,
    NOT_MESSAGES,
    PING,
    PLACES,
    TOP_VALUES,
)
from test_guard_jsonrpc_version import KINDS, VALUES, with_version
from test_guard_message_keys import (
    ERROR_EXTRA,
    NOTIFICATION_EXTRA,
    OTHER_KIND,
    PING_EXTRA,
    RESULT_EXTRA,
)
from test_guard_method_fold import SPELLINGS, request

from vetlayer.guard import REFUSALS, Guard
from vetlayer.proxy.http_guard import SENTENCES

# A guarded call and a confirmation are refused for their `jsonrpc` too, but a held answer and
# a refusal both say that nothing was done, so the table cannot tell them apart: they, and a
# form's yes, have a test of their own below.
# A str subclass is no value of JSON, so no body can carry it.
VERSION_KINDS = [kind for kind in KINDS if kind not in ("a guarded call", "a confirmation")]
VERSION_VALUES = [value for value in VALUES if value != "a str subclass"]
# The same for a call refused for its id; and a value no parser makes cannot be in a body.
CALL_ID_KINDS = [
    kind
    for kind in CALL_KINDS
    if kind not in ("a guarded tool", "a confirmation with a valid token")
]
CALL_ID_VALUES = [value for value in REFUSED_IDS if "no parser makes it" not in value]
REFUSED: dict[str, Any] = {
    **{what: data for what, (data, _) in FIVE.items()},
    **{f"object: {what}": message for what, message in NOT_MESSAGES.items()},
    **{f"value: {what}": message for what, message in TOP_VALUES.items()},
    **{f"{key}, {place}": PLACES[place](CHANGING[key]) for key in CHANGING for place in PLACES},
    **{f"{key}, at the top": {**PING, **CHANGING[key]} for key in CHANGING},
    **{f"{key}, in a batch": [PING, {**PING, **CHANGING[key]}] for key in CHANGING},
    **{f"method {method}": request(method) for method in SPELLINGS},
    **{f"method {method}, in a batch": [PING, request(method)] for method in SPELLINGS},
    **{f"other kind: {what}": message for what, message in OTHER_KIND.items()},
    "extra key: a request": PING_EXTRA,
    "extra key: a call": {**call("get_tickets", {}), "x": 1},
    "extra key: a notification": NOTIFICATION_EXTRA,
    "extra key: a result answer": RESULT_EXTRA,
    "extra key: an error answer": ERROR_EXTRA,
    "extra key: a batch element": [PING, PING_EXTRA],
    **{
        f"jsonrpc {value}: {kind}": with_version(KINDS[kind](None), VALUES[value])
        for kind in VERSION_KINDS
        for value in VERSION_VALUES
    },
    **{
        f"jsonrpc {value}: a batch element": [PING, with_version(PING, VALUES[value])]
        for value in VERSION_VALUES
    },
    **{
        f"call id {value}: {kind}": with_id(CALL_KINDS[kind](None), REFUSED_IDS[value])
        for kind in CALL_ID_KINDS
        for value in CALL_ID_VALUES
    },
}
PASSED: dict[str, Any] = {
    **MESSAGES,
    **{f"{what}, in params": {**PING, "params": ALLOWED[what]} for what in ALLOWED},
    **{f"{what}, in arguments": call("get_tickets", ALLOWED[what]) for what in ALLOWED},
    "a batch of messages": [PING, *MESSAGES.values()],
    **{
        f"call id {value}": with_id(call("get_tickets", {}), PASSED_IDS[value])
        for value in PASSED_IDS
    },
}


def decided(message: Any) -> str:
    return make().decide_line(encoded(message).rstrip(b"\n") + b"\n", 1 << 20).kind


@pytest.mark.parametrize("known", [False, True], ids=["a new caller", "a known caller"])
def test_what_the_guard_refuses_never_reaches_the_server(known):
    with rig() as shop:
        if known:
            shop.hold()
        questions = len(shop.shop.questions)
        for what, message in REFUSED.items():
            assert decided(message) in ("answer", "drop"), what
            answer = shop.send(message)
            assert answer.status in (200, 400) and b"Nothing was done." in answer.body, what
        assert shop.shop.ran == shop.shop.others == []
        assert len(shop.shop.questions) == questions


@pytest.mark.parametrize("known", [False, True], ids=["a new caller", "a known caller"])
def test_what_the_guard_passes_on_reaches_the_server_as_it_was(known):
    with rig() as shop:
        if known:
            shop.hold()
        before = len(shop.upstream.requests)
        for what, message in PASSED.items():
            assert decided(message) == "forward", what
            shop.send(message)
        bodies = [seen.body for seen in shop.upstream.requests[before:]]
        assert bodies == [encoded(message) for message in PASSED.values()]


def test_nothing_goes_on_that_the_guard_did_not_pass_on(monkeypatch):
    """The HTTP layer has no way of its own past `Guard.decide`: when that refuses all, all is."""
    refuse = make().decide(json.loads(FIVE["an id and nothing else of a message"][0]))
    monkeypatch.setattr(Guard, "decide", lambda self, message: refuse)
    with rig() as shop:
        for message in PASSED.values():
            shop.send(message)
        assert shop.shop.ran == shop.shop.others == []


def test_a_blank_body_is_refused_though_a_blank_line_goes_on():
    assert decided(b"") == "forward"
    with rig() as shop:
        assert SENTENCES["message"].encode() in shop.send(b"  ").body
        assert shop.upstream.requests == []


def test_both_say_the_same_of_a_key_that_changes_objects():
    assert SENTENCES["keys"] == REFUSALS["unsafe_key"]


def without_version(message: dict) -> dict:
    return {key: value for key, value in message.items() if key != "jsonrpc"}


@pytest.mark.parametrize("what", ["a guarded call", "a confirmation", "a form's yes"])
def test_a_known_callers_guarded_call_without_jsonrpc_2_0_runs_nothing(what):
    """The three that the table above leaves out. A confirmation, or a form's yes, refused for
    its version is spent: the same one with "2.0" after it is refused too."""
    with rig() as shop:
        shop.hold()
        if what == "a guarded call":
            sent, again, then = without_version(http_call()), None, None
        elif what == "a confirmation":
            confirming = with_token(http_call(), shop.hold())
            sent, again, then = without_version(confirming), confirming, REFUSALS["used"]
        else:
            form_call = http_call(_meta=FORMS)
            yes = with_answer(form_call, shop.ask(form_call))
            sent, again, then = without_version(yes), yes, SENTENCES["state"]
        assert text_of(shop.send(sent)) == REFUSALS["jsonrpc_version"]
        assert shop.shop.ran == []
        if again is not None:
            assert text_of(shop.send(again)) == then
        assert shop.shop.ran == []


def without_id(message: dict) -> dict:
    return {key: value for key, value in message.items() if key != "id"}


@pytest.mark.parametrize("what", ["a guarded call", "a confirmation", "a form's yes"])
@pytest.mark.parametrize("value", ["absent", None, True, 1.5])
def test_a_known_callers_guarded_call_without_an_id_of_a_str_or_an_int_runs_nothing(what, value):
    """The three that the table of calls refused for their id leaves out. Such a call has no id
    to answer with, so it is a 400 without one. A confirmation, or a form's yes, refused for its
    id is spent: the same one with an id after it is refused too."""

    def changed(message: dict) -> dict:
        return without_id(message) if value == "absent" else {**message, "id": value}

    with rig() as shop:
        shop.hold()
        if what == "a guarded call":
            sent, again, then = changed(http_call()), None, None
        elif what == "a confirmation":
            confirming = with_token(http_call(), shop.hold())
            sent, again, then = changed(confirming), confirming, REFUSALS["used"]
        else:
            form_call = http_call(_meta=FORMS)
            yes = with_answer(form_call, shop.ask(form_call))
            sent, again, then = changed(yes), yes, SENTENCES["state"]
        assert error_of(shop.send(sent)) == (None, -32600, REFUSALS["call_id"])
        assert shop.shop.ran == []
        if again is not None:
            assert text_of(shop.send(again)) == then
        assert shop.shop.ran == []


OUT_OF_RANGE = {
    "-1": -1,
    "2**31": 2**31,
    "an empty string": "",
    "129 characters": "x" * 129,
    "outside ASCII": "caf\u00e9",
}


@pytest.mark.parametrize("what", ["a guarded call", "a confirmation", "a form's yes"])
@pytest.mark.parametrize("value", OUT_OF_RANGE)
def test_a_known_callers_guarded_call_with_an_id_out_of_range_is_answered_with_it(what, value):
    """An id that is a str or an int that pairing does not accept is written back, over HTTP as
    over stdio: the body is the line the guard gives, a tool result with the sentence of
    `call_id_range`. A confirmation, or a form's yes, refused for its id is spent: the same one
    with a readable id after it is refused too."""
    request_id = OUT_OF_RANGE[value]
    with rig() as shop:
        shop.hold()
        if what == "a guarded call":
            sent, again, then = {**http_call(), "id": request_id}, None, None
        elif what == "a confirmation":
            confirming = with_token(http_call(), shop.hold())
            sent, again, then = {**confirming, "id": request_id}, confirming, REFUSALS["used"]
        else:
            form_call = http_call(_meta=FORMS)
            yes = with_answer(form_call, shop.ask(form_call))
            sent, again, then = {**yes, "id": request_id}, yes, SENTENCES["state"]
        answer = shop.send(sent)
        assert text_of(answer) == REFUSALS["call_id_range"]
        written = json.loads(answer.body)["id"]
        assert (type(written), written) == (type(request_id), request_id)
        if what == "a guarded call":
            line = make().decide_line(encoded(sent) + b"\n", 1 << 20).line
            assert answer.body == line
        assert shop.shop.ran == []
        if again is not None:
            assert text_of(shop.send(again)) == then
        assert shop.shop.ran == []
