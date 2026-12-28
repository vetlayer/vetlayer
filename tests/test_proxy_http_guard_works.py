"""The guard over HTTP lets through what it should: a confirmed call, once and as the client sent
it, and everything that is no guarded call, as without the guard."""

import json

import pytest
from http_guard_support import (
    FORMS,
    JSON,
    NEW,
    OTHER,
    RIDER,
    SESSION,
    YES,
    call,
    encoded,
    rig,
    rpc,
    state_of,
    text_of,
    with_answer,
    with_token,
)
from http_proxy_support import (
    LAST_CHUNK,
    always,
    ask,
    chunk,
    layer,
    post,
    request,
    server,
)
from http_trail_support import recordings
from test_proxy_http_guard_forms import FORM_CALL
from test_proxy_http_guard_refusals import SENTENCES, together
from test_proxy_http_relay import (
    ANSWERS,
    NEW_STYLE,
    OLD_STYLE,
    as_received,
    as_told,
    expected_request,
)

from vetlayer.guard import REFUSALS, GuardConfig, serialize
from vetlayer.proxy.http_guard import HttpGuard

RAN = {"jsonrpc": "2.0", "id": 1, "result": {"content": []}}


# With the token


def test_a_confirmed_call_reaches_the_server_once_without_its_token():
    with rig() as shop:
        message = call({"ticket_id": 7, "note": "caf\u00e9 1.10"})
        token = shop.hold(message)
        assert shop.shop.ran == []
        answer = shop.send(with_token(message, token), "X-Bikeshop: 1")
        assert answer.status == 200 and json.loads(answer.body) == RAN
        assert shop.shop.ran == [message]
        (seen,) = shop.shop.calls
        assert seen.body == serialize(message)
        assert seen.all("content-length") == [str(len(seen.body))]
        assert (seen.all("authorization"), seen.all("x-bikeshop")) == (["Bearer rider-1"], ["1"])
        assert text_of(shop.send(with_token(message, token))) == REFUSALS["used"]
        assert len(shop.shop.ran) == 1


def test_a_confirmation_in_chunks_is_sent_with_its_length():
    with rig() as shop:
        body = encoded(with_token(call(), shop.hold()))
        data = request(
            "POST",
            "/mcp",
            RIDER,
            JSON,
            "Transfer-Encoding: chunked",
            body=chunk(body) + LAST_CHUNK,
        )
        answer = ask(shop.port, data)
        assert json.loads(answer.body) == RAN and answer.all("connection") == ["close"]
        (seen,) = shop.shop.calls
        assert seen.body == serialize(call()) and not seen.all("transfer-encoding")
        assert seen.all("content-length") == [str(len(seen.body))]


@pytest.mark.parametrize(
    "header", ["application/json; charset=utf-8", 'Application/JSON ;Charset="UTF-8"']
)
def test_the_ways_to_name_plain_json(header):
    with rig() as shop:
        data = post("/mcp", RIDER, f"Content-Type: {header}", body=encoded(rpc("ping")))
        assert ask(shop.port, data).status == 200
        assert shop.shop.others == [rpc("ping")]


def test_each_caller_confirms_its_own():
    with rig() as shop:
        tokens = {who: shop.hold(who=who) for who in (RIDER, OTHER, SESSION)}
        for who, token in tokens.items():
            shop.send(with_token(call(), token), who=who)
        assert shop.shop.ran == [call()] * 3


def test_a_session_beside_an_authorization_does_not_make_another_caller():
    with rig() as shop:
        token = shop.hold(None, SESSION)
        shop.send(with_token(call(), token))
        assert shop.shop.ran == [call()]


def test_callers_without_a_name_are_one_when_that_is_allowed():
    with rig(allow_anonymous=True) as shop:
        token = shop.hold(who=None)
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["unknown_token"]
        shop.send(with_token(call(), token), who=None)
        assert shop.shop.ran == [call()]


def test_the_servers_own_state_goes_with_the_confirmed_call():
    with rig() as shop:
        message = call(requestState="s-1", inputResponses={"why": {"action": "accept"}})
        shop.send(with_token(message, shop.hold(message)))
        assert shop.shop.ran == [message]


def test_one_token_on_two_connections_runs_the_call_exactly_once():
    with rig() as shop:
        for number in range(200):
            message = call({"ticket_id": number})
            confirmed = with_token(message, shop.hold(message))
            got = together(2, lambda sent=confirmed: shop.send(sent).body)
            assert sum(json.loads(body) == RAN for body in got) == 1
        assert len(shop.shop.ran) == 200


# With the form


def test_a_clear_yes_runs_the_call_once_as_it_was_first_sent():
    with rig() as shop:
        state = shop.ask()
        answer = shop.send(with_answer(FORM_CALL, state))
        assert json.loads(answer.body) == RAN
        assert shop.shop.ran == [FORM_CALL]
        assert text_of(shop.send(with_answer(FORM_CALL, state))) == SENTENCES["state"]
        assert len(shop.shop.ran) == 1


def test_the_confirming_request_may_have_another_id_and_meta():
    with rig() as shop:
        state = shop.ask()
        later = call(number=2, _meta=FORMS | {"progressToken": 3})
        shop.send(with_answer(later, state))
        assert shop.shop.ran == [later]


@pytest.mark.parametrize(
    "own",
    [
        {"requestState": "s-1"},
        {"inputResponses": {"why": {"action": "accept"}}},
        {"requestState": "s-1", "inputResponses": {"why": {"action": "accept"}}},
        {"requestState": None, "inputResponses": None},
    ],
)
def test_what_the_server_had_asked_for_is_put_back(own):
    with rig() as shop:
        message = call(_meta=FORMS, **own)
        state = shop.ask(message)
        shop.send(with_answer(FORM_CALL, state))
        assert shop.shop.ran == [message]


def test_a_call_without_arguments_can_be_confirmed_both_ways():
    with rig() as shop:
        plain = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
        plain["params"] = {"name": "delete_ticket", "_meta": FORMS}
        shop.send(with_answer(plain, state_of(shop.send(plain))))
        assert shop.shop.ran == [call({}, _meta=FORMS)]


def test_one_state_on_two_connections_runs_the_call_exactly_once():
    with rig() as shop:
        for number in range(200):
            message = call({"ticket_id": number}, _meta=FORMS)
            confirmed = with_answer(message, shop.ask(message))
            got = together(2, lambda sent=confirmed: shop.send(sent).body)
            assert sum(json.loads(body) == RAN for body in got) == 1
        assert len(shop.shop.ran) == 200
        (caller,) = shop.guard._callers.values()
        assert not caller.forms  # nothing of a spent one is kept


def test_the_two_ways_do_not_disturb_each_other():
    with rig() as shop:
        state, token = shop.ask(), shop.hold(call(_meta=NEW))
        shop.send(with_answer(FORM_CALL, state))
        shop.send(with_token(call(_meta=NEW), token))
        assert shop.shop.ran == [FORM_CALL, call(_meta=NEW)]


# Everything else, as without the guard


def of_plain_json(rows: list) -> list:
    """The rows whose request the guard can read: its body, if it has one, says that it is JSON and
    is a message, and its headers say what the body says."""
    kept, ping = [], encoded(rpc("ping"))
    for name, data, answer in rows:
        if data.endswith(b"\r\nContent-Length: 2\r\n\r\n{}"):  # any body, for the answer's sake
            data = data.replace(b"Content-Length: 2", b"Content-Length: %d" % len(ping))
            data = data.removesuffix(b"{}") + ping
        if data.startswith(b"POST") and JSON.encode() not in data:
            data = data.replace(b"\r\n\r\n", b"\r\n" + JSON.encode() + b"\r\n\r\n", 1)
        if name == "large body":
            continue  # it is no JSON
        kept.append((name, data.replace(b"Mcp-Name: x", b"Mcp-Name: get_ticket"), answer))
    return kept


@pytest.fixture(scope="module")
def running():
    guard = HttpGuard(GuardConfig(tools=frozenset({"delete_ticket"})), say=lambda key: True)
    with server(always(b"")) as upstream, layer(upstream.url, guard=guard) as port:
        yield upstream, port


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize(
    "script", [OLD_STYLE, NEW_STYLE, *([row] for row in ANSWERS)], ids=lambda s: s[0][0]
)
def test_both_sides_get_what_they_get_without_the_layer(script, known, running):
    upstream, port = running
    for name, data, answer in of_plain_json(script):
        if known:  # so that the message goes to the guard of its caller
            upstream.answer = always(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
            data = data.replace(b"\r\n\r\n", b"\r\nAuthorization: Bearer known\r\n\r\n", 1)
            held = post("/mcp", JSON, "Authorization: Bearer known", body=encoded(call()))
            text_of(ask(port, held))
        upstream.answer = always(answer)
        upstream.requests.clear()
        direct, relayed = ask(upstream.port, data), ask(port, data)
        first, second = upstream.requests
        assert as_told(relayed) == as_told(direct), name
        assert as_received(second) == expected_request(first), name


@pytest.mark.parametrize(
    "message",
    [
        b'{ "jsonrpc": "2.0",\r\n "id": 1.0, "method": "ping" }\n\n',
        b'[{"jsonrpc":"2.0","method":"notifications/cancelled"}]',
        b'{"jsonrpc":"2.0","id":4,"result":{"action":"accept"}}',
        encoded(call(name="get_ticket")),
        encoded(with_token(call(name="get_ticket"), "x")),
        encoded(rpc("resources/read", {"uri": "bike://1", "requestState": "s-1"})),
        encoded(rpc("resources/read", {"uri": "bike://1", "inputResponses": {"why": YES}})),
    ],
)
def test_a_message_that_is_no_guarded_call_goes_on_to_the_byte(message):
    with rig() as shop:
        assert shop.send(message).status == 200
        (seen,) = shop.upstream.requests
        assert seen.body == message


@pytest.mark.parametrize(
    ("message", "headers"),
    [
        (call(name="get_ticket"), ["Mcp-Method: tools/call", "Mcp-Name: get_ticket"]),
        (call(name="get_ticket"), ["Mcp-Name: =?base64?Z2V0X3RpY2tldA==?="]),
        (call(name="get_ticket"), ["Mcp-Param-Ticket: 7"]),
        (rpc("resources/read", {"uri": "bike://\u00e9"}), ["Mcp-Name: =?base64?YmlrZTovL8Op?="]),
        (rpc("prompts/get", {"name": "greet"}), ["Mcp-Name: greet"]),
        (rpc("tasks/get", {"taskId": "t"}), ["Mcp-Method: tasks/get", "Mcp-Name: t"]),
        (rpc("ping"), ["X_Forwarded_For: 192.0.2.7"]),
    ],
)
def test_headers_that_fit_go_on(message, headers):
    with rig() as shop:
        assert shop.send(message, *headers).status == 200
        (seen,) = shop.upstream.requests
        for header in headers:
            name, value = header.split(": ")
            assert seen.all(name.lower()) == [value]


def test_a_name_that_is_not_guarded_is_never_asked_about():
    with rig(tools=()) as shop:
        assert shop.send(call()).status == 200
        assert shop.shop.ran == [call()] and shop.shop.questions == []


# What is recorded


def test_every_request_is_recorded_as_the_client_sent_it_with_what_the_guard_decided(tmp_path):
    with rig(tmp_path) as shop:
        shop.send(rpc("tools/list", number=1))
        token = shop.hold(call(number=2))
        shop.send(with_token(call(number=3), token))
        shop.send(with_token(call(number=4), token))
        state = shop.ask(call(number=5, _meta=FORMS))
        shop.send(with_answer(call(number=6, _meta=FORMS), state))
        made = list(shop.secrets.made)
    events = [event for events in recordings(tmp_path) for event in events]
    requests = [event for event in events if event["kind"] == "request"]
    assert [event["id"] for event in requests] == [1, 2, 3, 4, 5, 6]
    assert [(event.get("guard"), event.get("cause")) for event in requests] == [
        (None, None),
        ("held", None),
        ("confirmed", None),
        ("refused", "used"),
        ("held", None),
        ("confirmed", None),
    ]
    assert len(made) == 3
    for path in tmp_path.rglob("*"):
        if path.is_file():
            written = path.read_bytes()
            assert not any(secret.encode() in written for secret in made)
            assert b"vetlayer-confirm" not in written
