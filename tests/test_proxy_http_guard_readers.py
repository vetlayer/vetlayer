"""Requests in which the layer sees no guarded call and a server could see one. Each kind of server
is a reader here: a function that reads a request as that server does. What it reads out of the
requests that were forwarded is what the server would have run."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from http_guard_support import call, encoded, error_of, rig, rpc, with_token
from http_proxy_support import Seen
from test_proxy_http_guard_refusals import SENTENCES

from vetlayer.guard import REFUSALS

GUARDED = call()["params"]
PING = rpc("ping")
Reader = Callable[[Seen], list[Any]]


def run_by(reader: Reader, requests: list[Seen]) -> list[Any]:
    """The names of the tools that a server which reads like this runs."""
    names = []
    for seen in requests:
        for message in reader(seen):
            if type(message) is dict and message.get("method") == "tools/call":
                params = message.get("params")
                names.append(params.get("name") if type(params) is dict else None)
    return names


def assert_refused(shop, reader: Reader, answer, key: str, number: object = None) -> None:
    assert "delete_ticket" not in run_by(reader, shop.upstream.requests), "the tool ran"
    assert error_of(answer) == (number, -32600, SENTENCES[key])
    assert shop.upstream.requests == []


# Only a message is forwarded


def lenient(seen: Seen) -> list[Any]:
    """A server that looks for messages in whatever it gets: in lists of lists, in a text."""
    found, stack = [], [json.loads(seen.body)] if seen.body.strip() else []
    while stack:
        value = stack.pop()
        if type(value) is list:
            stack.extend(value)
        elif type(value) is str and value.startswith(("{", "[")):
            stack.append(json.loads(value))
        else:
            found.append(value)
    return found


ANSWER = {"jsonrpc": "2.0", "id": 4, "result": {"action": "accept"}}
ERROR = {"jsonrpc": "2.0", "id": "a", "error": {"code": -1, "message": "no"}}
NOTE = {"jsonrpc": "2.0", "method": "notifications/cancelled"}


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b" \r\n",
        b"null",
        b"true",
        b"7",
        b'"ping"',
        json.dumps(json.dumps(call())).encode(),
        [],
        [[]],
        [[PING]],
        [PING, [NOTE]],
        [PING, 7],
        [PING, None],
        [json.dumps(call())],
        [PING, {}],
        {},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "params": GUARDED},
        {"jsonrpc": "2.0", "result": {}},
        {"jsonrpc": "2.0", "error": {"code": -1, "message": "no"}},
        ANSWER | ERROR,
        PING | {"method": None},
        PING | {"method": 7},
        PING | {"method": ["tools/call"], "params": GUARDED},
        ANSWER | {"method": None},
        {"message": call()},
    ],
    ids=lambda body: (body if type(body) is bytes else json.dumps(body).encode()).decode()[:60],
)
@pytest.mark.parametrize("known", [False, True])
def test_what_is_no_message_is_refused(body, known):
    with rig() as shop:
        if known:
            shop.hold()
            shop.upstream.requests.clear()
        number = body.get("id") if type(body) is dict else None
        assert_refused(shop, lenient, shop.send(encoded(body)), "message", number)


@pytest.mark.parametrize(
    "message",
    [
        PING,
        NOTE,
        ANSWER,
        ERROR,
        ERROR | {"id": None},
        ANSWER | {"result": None},
        rpc("made/up", {"a": [1]}, "x"),
        call(name="get_ticket"),
        [PING],
        [PING, NOTE, ANSWER, ERROR],
    ],
    ids=lambda message: json.dumps(message)[:60],
)
def test_every_kind_of_message_goes_on(message):
    with rig() as shop:
        assert shop.send(message).status == 200
        (seen,) = shop.upstream.requests
        assert json.loads(seen.body) == message


def test_a_token_in_what_is_no_message_is_spent():
    with rig() as shop:
        for body in (
            lambda token: {"id": 1, "params": with_token(call(), token)["params"]},
            lambda token: [PING, {"params": with_token(call(), token)["params"]}],
        ):
            token = shop.hold()
            error_of(shop.send(body(token)))
            result = json.loads(shop.send(with_token(call(), token)).body)["result"]
            assert result["content"][0]["text"] == REFUSALS["used"]
        assert shop.shop.ran == []
