"""The guard over HTTP refuses every message the guard of the stdio proxy refuses, and passes on
those it passes on. The messages are the tables of the tests of that guard, so one that is added
there is tried here too. What the HTTP layer refuses beyond them has tests of its own."""

import json
from typing import Any

import pytest
from http_guard_support import encoded, rig
from test_guard import call, make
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
# a refusal both say that nothing was done, so they are tried in the tests of the stdio proxy.
# A str subclass is no value of JSON, so no body can carry it.
VERSION_KINDS = [kind for kind in KINDS if kind not in ("a guarded call", "a confirmation")]
VERSION_VALUES = [value for value in VALUES if value != "a str subclass"]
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
}
PASSED: dict[str, Any] = {
    **MESSAGES,
    **{f"{what}, in params": {**PING, "params": ALLOWED[what]} for what in ALLOWED},
    **{f"{what}, in arguments": call("get_tickets", ALLOWED[what]) for what in ALLOWED},
    "a batch of messages": [PING, *MESSAGES.values()],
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
