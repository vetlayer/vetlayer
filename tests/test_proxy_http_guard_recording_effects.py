"""The recording of a guarded layer changes nothing that the client or the server gets, and what
it is told, it is told in an order: before the layer answers or goes on, and never before the
guard has decided."""

import asyncio
import json
import re
import threading

import pytest
from http_guard_support import (
    FORMS,
    call,
    rig,
    rpc,
    token_of,
    with_answer,
    with_token,
)
from test_proxy_http_recording import Broken, NoRoom, Slow

from vetlayer.guard import GuardConfig
from vetlayer.proxy import http, http_trail
from vetlayer.proxy.http_guard import HttpGuard, Reply
from vetlayer.proxy.http_trail import Unrecorded

NO = {"action": "decline"}


# The order


class Log(Unrecorded):
    """An exchange that writes down what it is told, in one list with what the client is sent."""

    def __init__(self, log: list[tuple]) -> None:
        self.log = log

    def decided(self, word, cause=None, *, accepted=False, call=False) -> None:
        self.log.append(("decided", word, cause, accepted))

    def replied(self, answer) -> None:
        self.log.append(("replied",))

    def refused_by_server(self, status) -> None:
        self.log.append(("refused_by_server", status))

    def ended(self, *, whole) -> None:
        self.log.append(("ended", whole))


class Trail:
    def __init__(self, log: list[tuple]) -> None:
        self.log = log
        self.made: list[Log] = []

    def key(self, kind, values):
        return None

    def exchange(self, method, body, **who):
        self.log.append(("exchange", who["withheld"]))
        return Log(self.log)


def relay_with(log: list[tuple], monkeypatch) -> http._Relay:
    settings = http.read_settings("http://127.0.0.1:1/mcp", "127.0.0.1:0")
    guard = HttpGuard(GuardConfig(tools=frozenset({"delete_ticket"})), say=lambda key: True)
    relay = http._Relay(settings, Trail(log), guard)

    async def accepts(scope, headers, body):
        return 200, Reply(200, [], b"")

    async def goes_on(scope, body, send, *, close, listing=None, noted=None):
        log.append(("goes on", body != b""))

    monkeypatch.setattr(relay, "_ask", accepts)
    monkeypatch.setattr(relay, "_exchange", goes_on)
    return relay


def scope_of() -> dict:
    headers = [(b"content-type", b"application/json"), (b"authorization", b"Bearer rider-1")]
    return {
        "type": "http",
        "method": "POST",
        "raw_path": b"/mcp",
        "query_string": b"",
        "headers": headers,
    }


def post_to(relay, log: list[tuple], message: object) -> bytes:
    """Run one request through the guarded path; the bytes the client is sent."""
    sent = bytearray()

    async def send(part) -> None:
        log.append(("send", part["type"]))
        sent.extend(part.get("body", b""))

    body = json.dumps(message).encode()
    asyncio.run(relay._guarded(scope_of(), body, send, close=False))
    return bytes(sent)


def test_what_the_layer_answers_is_told_to_the_recording_before_the_client_gets_it(monkeypatch):
    log: list[tuple] = []
    relay = relay_with(log, monkeypatch)
    post_to(relay, log, call())
    assert log[:3] == [("exchange", True), ("decided", "held", None, True), ("replied",)]
    assert log[3:] == [
        ("send", "http.response.start"),
        ("send", "http.response.body"),
        ("ended", True),
        ("ended", False),
    ]


def test_a_confirmed_call_is_told_to_the_recording_before_it_goes_on(monkeypatch):
    log: list[tuple] = []
    relay = relay_with(log, monkeypatch)
    answer = post_to(relay, log, call())
    token = token_of_bytes(answer)
    log.clear()
    post_to(relay, log, with_token(call(), token))
    assert log[:3] == [("exchange", True), ("decided", "confirmed", None, True), ("goes on", True)]


def token_of_bytes(body: bytes) -> str:
    return re.findall(
        r"Confirmation token: ([A-Za-z0-9_-]+)", json.loads(body)["result"]["content"][0]["text"]
    )[0]


def test_a_client_that_leaves_before_the_guard_has_decided_leaves_nothing(monkeypatch):
    log: list[tuple] = []
    relay = relay_with(log, monkeypatch)
    waiting = asyncio.Event()

    async def silent(scope, headers, body):
        waiting.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(relay, "_ask", silent)

    async def leaves() -> None:
        async def send(part) -> None:
            log.append(("send", part["type"]))

        body = json.dumps(call()).encode()
        task = asyncio.create_task(relay._guarded(scope_of(), body, send, close=False))
        await waiting.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(leaves())
    assert log == [("exchange", True), ("ended", False)]


def test_the_server_refusing_the_question_is_told_and_the_call_is_not(monkeypatch):
    log: list[tuple] = []
    relay = relay_with(log, monkeypatch)

    async def refuses(scope, headers, body):
        return 401, Reply(401, [], b"zq")

    monkeypatch.setattr(relay, "_ask", refuses)
    post_to(relay, log, call())
    assert ("refused_by_server", 401) in log
    assert not any(row[0] in ("decided", "replied") for row in log)


# What the client and the server get


def run(shop) -> list[tuple]:
    """A client's script; what it was answered, with the secrets of the layer left out."""
    got = []

    def go(message, **options):
        answer = shop.send(message, **options)
        body = answer.body.decode()
        for secret in shop.secrets.made:
            body = body.replace(secret, "<secret>")
        got.append((answer.status, body))
        return answer

    token = token_of(go(call()))
    go(with_token(call(), token))
    go(with_token(call(), token))
    form = call(_meta=FORMS)
    state = json.loads(go(form).body)["result"]["requestState"]
    go(with_answer(form, state, NO))
    go(call(name="Delete_Ticket"))
    go([call()])
    go(rpc("ping"))
    go(rpc("tools/list"))
    go(call(), who=None)
    return got


def seen_by_the_server(shop) -> list[tuple]:
    return [(s.method, s.target, s.body, s.all("authorization")) for s in shop.upstream.requests]


@pytest.mark.parametrize("fault", [None, Broken, NoRoom, "queue", "folder", "off"])
def test_the_client_and_the_server_get_the_same_whatever_the_recording_does(
    tmp_path, monkeypatch, fault
):
    directory, trail = tmp_path / "d", {}
    if fault == "queue":
        monkeypatch.setattr(http_trail, "Recorder", Slow)
        monkeypatch.setattr(Slow, "gate", threading.Event())
        trail = {"jobs": 1, "finish": 0.1}
    elif fault == "folder":
        directory.write_text("a file")
    elif fault not in (None, "off"):
        monkeypatch.setattr(http_trail, "Recorder", fault)
    with rig() as shop:
        without = run(shop), seen_by_the_server(shop)
    with rig(None if fault == "off" else directory, trail=trail) as shop:
        recorded = run(shop), seen_by_the_server(shop)
    if fault == "queue":
        Slow.gate.set()
    assert recorded == without
    assert len(without[0]) == 10 and without[1]


def test_nothing_waits_for_a_worker_that_does_not_come_back(tmp_path, monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", Slow)
    monkeypatch.setattr(Slow, "gate", threading.Event())
    try:
        with rig(tmp_path, trail={"finish": 0.1}) as shop:
            shop.hold()
            shop.send(with_token(call(), shop.hold()))
            assert shop.shop.ran == [call()]
    finally:
        Slow.gate.set()
