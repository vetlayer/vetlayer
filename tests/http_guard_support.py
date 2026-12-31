"""Helpers for the tests of the guard over HTTP: a scripted bike shop that says which calls it ran,
the guarded layer in front of it, and what a client sends."""

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from http_proxy_support import Answer, Seen, Server, ask, layer, post, reply, server
from test_guard import Clock

from vetlayer.guard import GuardConfig, _new_token
from vetlayer.proxy.http_guard import GuardLimits, HttpGuard

JSON = "Content-Type: application/json"
RIDER = "Authorization: Bearer rider-1"
OTHER = "Authorization: Bearer rider-2"
SESSION = "Mcp-Session-Id: bikeshop-session-1"
VERSION = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
QUESTION = "vetlayer"  # the id of the layer's own question to the server
_TOKEN = re.compile(r"^Confirmation token: ([A-Za-z0-9_-]+)$", re.MULTILINE)


def tool(name: str, **properties: dict) -> dict[str, Any]:
    schema = {"type": "object", "properties": properties}
    return {"name": name, "description": f"{name}.", "inputSchema": schema}


TOOLS = [tool("get_ticket", ticket_id={"type": "integer"}), tool("delete_ticket", ticket_id={})]


def meta(elicitation: object = None) -> dict[str, Any]:
    """What a client of the new style says of itself; `elicitation` None is not declared."""
    capabilities = {} if elicitation is None else {"elicitation": elicitation}
    return {VERSION: "2026-07-28", CAPABILITIES: capabilities}


FORMS = meta({"form": {}})
NEW = meta()


def rpc(method: str, params: dict | None = None, number: object = 1) -> dict[str, Any]:
    message = {"jsonrpc": "2.0", "id": number, "method": method}
    return message if params is None else message | {"params": params}


def call(
    arguments: dict | None = None, name: str = "delete_ticket", number: object = 1, **params: Any
) -> dict[str, Any]:
    """A call of the guarded tool, unless `name` is another one."""
    given = {"ticket_id": 7} if arguments is None else arguments
    return rpc("tools/call", {"name": name, "arguments": given, **params}, number)


def encoded(message: object) -> bytes:
    return message if isinstance(message, bytes) else json.dumps(message).encode()


def send(port: int, message: object, *headers: str, who: str | None = RIDER) -> Answer:
    """The answer to one message; a `bytes` is sent as it is."""
    named = [] if who is None else [who]
    return ask(port, post("/mcp", JSON, *named, *headers, body=encoded(message)))


class Shop:
    """What the server behind the layer does, and what it saw. `question` answers the layer's own
    question, `answers` other methods, each with the bytes of an HTTP answer."""

    def __init__(self) -> None:
        self.question: Any = None
        self.answers: dict[str, Any] = {}
        self.questions: list[Seen] = []
        self.ran: list[dict[str, Any]] = []  # every message that names a tool to call
        self.others: list[Any] = []
        self.calls: list[Seen] = []

    def __call__(self, seen: Seen, connection: Any) -> None:
        try:
            message = json.loads(seen.body)
        except ValueError:
            message = seen.body
        method = message.get("method") if isinstance(message, dict) else None
        if isinstance(message, dict) and message.get("id") == QUESTION:
            self.questions.append(seen)
            given = self.question
        elif b"tools/call" in seen.body or b"delete_ticket" in seen.body:
            self.ran.append(message)
            self.calls.append(seen)
            given = self.answers.get(method)
        else:
            self.others.append(message)
            given = self.answers.get(method)
        if callable(given):
            given(seen, connection)
            return
        if given is None:
            result = {"tools": TOOLS} if method == "tools/list" else {"content": []}
            number = message.get("id") if isinstance(message, dict) else None
            body = json.dumps({"jsonrpc": "2.0", "id": number, "result": result}).encode()
            given = reply("200 OK", JSON, body=body)
        connection.sendall(given)


class Secrets:
    """Makes the tokens and the states of a layer as it does by itself, and keeps each."""

    def __init__(self) -> None:
        self.made: list[str] = []
        self._lock = threading.Lock()

    def __call__(self) -> str:
        made = _new_token()
        with self._lock:
            self.made.append(made)
        return made


class Rig:
    """The layer with its guard, the shop behind it, and all they were given."""

    def __init__(self, shop: Shop, upstream: Server, guard: HttpGuard, port: int) -> None:
        self.shop, self.upstream, self.guard, self.port = shop, upstream, guard, port
        self.clock: Clock
        self.secrets: Secrets
        self.said: list[str]

    def send(self, message: object, *headers: str, who: str | None = RIDER) -> Answer:
        return send(self.port, message, *headers, who=who)

    def hold(self, message: dict | None = None, *headers: str, who: str | None = RIDER) -> str:
        """Have a call held, and return the token the client got."""
        return token_of(self.send(message or call(), *headers, who=who))

    def ask(self, message: dict | None = None, *headers: str, who: str | None = RIDER) -> str:
        """Have a call held that the person is asked about with a form, and return the state."""
        return state_of(self.send(message or call(_meta=FORMS), *headers, who=who))


def with_token(message: dict, token: object) -> dict:
    """The same call with a confirmation token."""
    params = message["params"]
    arguments = {**params["arguments"], "confirm_token": token}
    return {**message, "params": {**params, "arguments": arguments}}


YES = {"action": "accept", "content": {"confirm": True}}


def with_answer(message: dict, state: object, answer: object = YES, **beside: Any) -> dict:
    """The same call with a form's state and an answer to it."""
    answers = {"vetlayer-confirm": answer, **beside}
    params = {**message["params"], "requestState": state, "inputResponses": answers}
    return {**message, "params": params}


@contextmanager
def rig(
    directory: Path | None = None,
    *,
    tools: tuple[str, ...] = ("delete_ticket",),
    limits: dict | None = None,
    allow_anonymous: bool = False,
    require_recording: bool = False,
    config: dict | None = None,
    **changed: Any,
) -> Iterator[Rig]:
    """A guarded layer in front of a `Shop`; `config` has more of the guard's settings, `limits`
    fields of `GuardLimits`, and `changed` what `layer` takes."""
    shop, clock, secrets, said = Shop(), Clock(), Secrets(), []
    guard = HttpGuard(
        GuardConfig(tools=frozenset(tools), **(config or {})),
        say=lambda key: said.append(key) or True,
        allow_anonymous=allow_anonymous,
        require_recording=require_recording,
        limits=GuardLimits(**(limits or {})),
        clock=clock,
        new_secret=secrets,
    )
    with server(shop) as upstream, layer(upstream.url, directory, guard=guard, **changed) as port:
        made = Rig(shop, upstream, guard, port)
        made.clock, made.secrets, made.said = clock, secrets, said
        yield made


# What an answer is


def text_of(answer: Answer) -> str:
    """The text of an answer that is a tool result which says that nothing was done."""
    assert answer.status == 200 and answer.all("content-type") == ["application/json"]
    result = json.loads(answer.body)["result"]
    assert result.get("isError") is True, "the call reached the server"
    (block,) = result["content"]
    assert result["resultType"] == "complete" and block["type"] == "text"
    return block["text"]


def token_of(answer: Answer) -> str:
    text = text_of(answer)
    assert text.startswith("Nothing was done. VetLayer is holding this call"), text
    (token,) = _TOKEN.findall(text)
    return token


def state_of(answer: Answer) -> str:
    assert answer.status == 200, answer
    result = json.loads(answer.body)["result"]
    assert result.get("resultType") == "input_required", result
    return result["requestState"]


def id_back(message: object) -> object:
    """The id that a refusal of this message has: its own if it is a request, else none."""
    request = type(message) is dict and type(message.get("method")) is str
    return message.get("id") if request else None


def error_of(answer: Answer, status: int = 400) -> tuple[object, int, str]:
    """The id, the code and the sentence of an answer that is a JSON-RPC error."""
    assert (answer.status, answer.all("content-type")) == (status, ["application/json"]), answer
    message = json.loads(answer.body)
    assert set(message) == {"jsonrpc", "id", "error"} and set(message["error"]) == {
        "code",
        "message",
    }
    return message["id"], message["error"]["code"], message["error"]["message"]
