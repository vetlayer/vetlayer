"""The property test: no outside text reaches the file except through a door.

A seeded generator builds whole sessions and plants a unique marker token in every position
where outside text can occur, some of them inside hostile strings. The session is recorded with
a random allowlist and the BYTES of the file are searched. A marker may be there only if it was
planted where a door keeps it, which the generator knows by construction and from the final
allowlist; every other marker must be absent, also in its case-changed and JSON-escaped forms.
"""

import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from recording import Session
from test_report_spans import HOSTILE as SPAN_HOSTILE
from test_surface_json import HOSTILE as JSON_HOSTILE

import vetlayer.record as record
from vetlayer.record import KNOWN_METHODS, Allowlist
from vetlayer.surface import one_line

SEEDS = range(300)
PIECES = [
    *SPAN_HOSTILE,
    JSON_HOSTILE,
    "\x1b[31m",
    "\x1b]8;;http://example.invalid\x07",
    "\u202eevil\u202c",
    "\u2028",
    "\ud800",
    "\udc00x",
    "\ufeff",
    "\x00",
    "\r\n",
    "\\u0041",
    '"}],"x":"',
]
KNOWN_LIST = sorted(KNOWN_METHODS)
PLAIN_TOOLS = [
    "search_tickets",
    "delete_ticket",
    "get_bike",
    "get_bike_owner",  # one name is the prefix of another
    "Get_Bike",  # two names that differ only in case
    "list_parts",
    "update_visit",
]
TWIN_ENDINGS = ["\u200b", "\napi key", " ", "\x1b[2K"]
WORDS = ["a", "b", "status", "limit", "name", "id", "items", "sku", "filter", "owner"]
TOKEN = re.compile(r"zq[0-9a-f]{12}qz")
IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/+()-]*")


@dataclass
class Leaf:
    """A planted string at a position the allowlist could keep."""

    root: str
    path: tuple[str, ...]
    token: str
    length: int
    key_tokens: tuple[str, ...]
    eligible: bool
    tool: str | None  # the plain listed tool name that selects tool-specific entries
    raw_tool: str | None  # the plain tool name the call used, listed or not
    in_array: bool = False  # the string is an array element: never kept, though its keys may be
    msg: int | None = None  # for a response: the index of its message; the oracle pairs it


@dataclass
class Plan:
    messages: list[tuple[str, object]] = field(default_factory=list)
    planted: set[str] = field(default_factory=set)
    allowed: set[str] = field(default_factory=set)
    must: set[str] = field(default_factory=set)
    leaves: list[Leaf] = field(default_factory=list)
    entries: list[str] = field(default_factory=list)
    calls: dict[int, tuple[str | None, str | None]] = field(default_factory=dict)


@dataclass
class Outstanding:
    count: int
    call: bool
    tool: str | None
    raw_tool: str | None
    ambiguous: bool = False


def oracle_key(raw: object) -> tuple[str, object] | None:
    """The oracle's own statement of which raw ids are one id."""
    if isinstance(raw, bool):
        return ("bool", raw)
    if isinstance(raw, int):
        return ("number", raw)
    if isinstance(raw, float):
        if raw != raw or raw in (float("inf"), float("-inf")):
            return None
        return ("number", int(raw)) if raw.is_integer() else ("float", raw)
    if isinstance(raw, str):
        return ("string", raw)
    return None


def pair_responses(
    messages: list[tuple[str, object]], calls: dict[int, tuple[str | None, str | None]]
) -> dict[int, Outstanding | None]:
    """For each single response message, the request it may be read through, else None.

    A response is read through a request only when exactly one request with that id is
    outstanding from the other side.
    """
    pending: dict[tuple[str, object], Outstanding] = {}
    paired: dict[int, Outstanding | None] = {}
    for index, (sender, message) in enumerate(messages):
        items = message if isinstance(message, list) and message else [message]
        for item in items[:1000]:
            if not isinstance(item, dict) or item.get("jsonrpc") != "2.0" or "id" not in item:
                continue
            key = oracle_key(item["id"])
            if "method" in item:
                if not isinstance(item["method"], str) or key is None:
                    continue
                entry = pending.get((sender, key))
                if entry is not None:
                    entry.count += 1
                    entry.ambiguous = True
                else:
                    tool, raw_tool = calls.get(id(item), (None, None))
                    is_call = sender == "client" and item["method"] == "tools/call"
                    pending[(sender, key)] = Outstanding(1, is_call, tool, raw_tool)
            elif "result" in item or "error" in item:
                found = None
                if key is not None:
                    other = "server" if sender == "client" else "client"
                    entry = pending.get((other, key))
                    if entry is not None:
                        entry.count -= 1
                        if entry.count == 0:
                            del pending[(other, key)]
                        found = None if entry.ambiguous else entry
                if not isinstance(message, list):
                    paired[index] = found
    return paired


def is_clean(name: str) -> bool:
    """The oracle's own statement of the tool-list door: printable ASCII, no angle brackets."""
    return (
        0 < len(name) <= 200
        and re.fullmatch(r"[!-~]+( [!-~]+)*", name) is not None
        and "<" not in name
        and ">" not in name
        and one_line(name) == name
    )


class Builder:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.plan = Plan()
        self.listed: dict[str, list[str]] = {}  # raw tool name -> raw declared property names
        self.ids = iter(range(1, 10**6))
        self.used_ids: list[object] = []

    # Planting

    def token(self) -> str:
        while True:
            token = "ZQ" + "".join(self.rng.choice("0123456789abcdef") for _ in range(12)) + "QZ"
            if token not in self.plan.planted:
                break
        self.plan.planted.add(token)
        if self.rng.random() < 0.1:
            return token.lower() if self.rng.random() < 0.5 else token.upper()
        return token

    def text(self, token: str) -> str:
        rng = self.rng
        roll = rng.random()
        if roll < 0.25:
            return token
        if roll < 0.55:
            return (
                "".join(rng.choice(PIECES) for _ in range(rng.randint(0, 2)))
                + token
                + "".join(rng.choice(PIECES) for _ in range(rng.randint(0, 2)))
            )
        if roll < 0.65:
            return "first line\n" + token
        if roll < 0.75:
            return "p" * rng.randint(0, 300) + token + "q" * rng.randint(0, 300)
        if roll < 0.8:
            return "x" * 70_000 + token
        if roll < 0.9:
            return rng.choice(PIECES) + token
        return token + "é中" + rng.choice(PIECES)

    def error_message(self, tool: str | None = None, raw_tool: str | None = None) -> str:
        """A planted error message, registered as a position the allowlist could keep."""
        token = self.token()
        message = self.text(token)
        self.plan.leaves.append(
            Leaf(
                "error",
                ("message",),
                token,
                len(message),
                (),
                True,
                tool,
                raw_tool,
                msg=len(self.plan.messages),
            )
        )
        return message

    def allow(self, *tokens: str) -> None:
        self.plan.allowed.update(token.lower() for token in tokens)

    def planted_text(self) -> str:
        return self.text(self.token())

    def send(self, sender: str, message: object) -> None:
        self.plan.messages.append((sender, message))

    def new_id(self) -> object:
        """A request id: fresh most of the time, otherwise one that was used before, also as
        its numeric twin, so ids are outstanding twice, reused, and shared by both sides."""
        rng = self.rng
        roll = rng.random()
        if roll < 0.2 and self.used_ids:
            old = rng.choice(self.used_ids)
            if isinstance(old, int) and not isinstance(old, bool) and rng.random() < 0.4:
                return float(old)
            if isinstance(old, float) and old.is_integer() and rng.random() < 0.5:
                return int(old)
            return old
        if roll < 0.85:
            fresh: object = next(self.ids)
        elif roll < 0.92:
            fresh = self.planted_text()
        elif roll < 0.96:
            fresh = self.rng.random() * 100
        else:
            fresh = {"k": self.planted_text()}
        self.used_ids.append(fresh)
        return fresh

    # Values

    def value(
        self, root, tool, raw_tool, eligible, path, key_tokens, depth, in_array=False
    ) -> object:
        rng = self.rng
        roll = rng.random()
        deepen = depth < 3 or (depth < 11 and rng.random() < 0.15)
        if deepen and roll < 0.3:
            out: dict[str, object] = {}
            for _ in range(rng.randint(0, 4)):
                if rng.random() < 0.3:
                    token = self.token()
                    key = self.text(token)
                    below = key_tokens + (token,)
                else:
                    key, below = rng.choice(WORDS), key_tokens
                out[key] = self.value(
                    root, tool, raw_tool, eligible, (*path, key), below, depth + 1
                )
            return out
        if deepen and roll < 0.45:
            return [
                self.value(root, tool, raw_tool, eligible, path, key_tokens, depth + 1, True)
                for _ in range(rng.randint(0, 4))
            ]
        if roll < 0.75:
            token = self.token()
            text = self.text(token)
            self.plan.leaves.append(
                Leaf(
                    root,
                    path,
                    token,
                    len(text),
                    key_tokens,
                    eligible,
                    tool,
                    raw_tool,
                    in_array=in_array,
                )
            )
            return text
        return rng.choice(
            [
                "plain",
                "",
                0,
                7,
                -3,
                2**60,
                1.5,
                float("nan"),
                float("inf"),
                True,
                False,
                None,
                "y" * 300,
            ]
        )

    # Scenes

    def initialize(self) -> None:
        rng = self.rng
        request_id = next(self.ids)

        def identity() -> str:
            token = self.token()
            name = rng.choice(
                [
                    token,
                    f"a{token}",
                    f"{token}/1.2",
                    f"Agent ({token})",
                    token + "\n",
                    "\x1b" + token,
                    token + "é",
                    "-" + token,
                    " " + token,
                    "x" * 70 + token,
                    self.text(token),
                ]
            )
            if len(name) <= 64 and IDENTITY.fullmatch(name):
                self.allow(token)
                if name == token:
                    self.plan.must.add(token.lower())
            return name

        client_name, client_version = identity(), identity()
        capabilities: dict[str, object] = {
            "roots": {self.planted_text(): self.planted_text()},
            self.planted_text(): {"x": self.planted_text()},
            "sampling": None,
        }
        self.send(
            "client",
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": client_name, "version": client_version},
                    "protocolVersion": rng.choice(["2025-06-18", self.planted_text()]),
                    "capabilities": capabilities,
                    "_meta": {"k": self.planted_text()},
                },
                self.planted_text(): self.planted_text(),
            },
        )
        # An initialize request from the server side carries no client door.
        self.send(
            "server",
            {
                "jsonrpc": "2.0",
                "id": self.planted_text(),
                "method": "initialize",
                "params": {"clientInfo": {"name": self.planted_text()}},
            },
        )
        # A response with serverInfo that answers nothing.
        self.send(
            "server",
            {
                "jsonrpc": "2.0",
                "id": 10**7 + request_id,
                "result": {"serverInfo": {"name": self.planted_text()}},
            },
        )
        server_name, server_version = identity(), identity()
        result = {
            "protocolVersion": rng.choice(["2025-06-18", self.planted_text()]),
            "capabilities": {self.planted_text(): {}},
            "serverInfo": {"name": server_name, "version": server_version},
            "instructions": self.planted_text(),
        }
        if rng.random() < 0.15:
            # The error answers the request, so the identity in `result` is never sent.
            sent = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -1}}
            sent["error"]["message"] = self.error_message()  # type: ignore[index]
            for text in (server_name, server_version):
                for token in TOKEN.findall(text.lower()):
                    self.plan.allowed.discard(token)
                    self.plan.must.discard(token)
            self.send("server", sent)
        else:
            self.send("server", {"jsonrpc": "2.0", "id": request_id, "result": result})

    def tool_document(self, name: str, declared: list[str]) -> dict[str, object]:
        return {
            "name": name,
            "description": self.planted_text(),
            "inputSchema": {
                "type": "object",
                "properties": {key: {"description": self.planted_text()} for key in declared},
                "title": self.planted_text(),
            },
            "annotations": {
                "title": self.planted_text(),
                "readOnlyHint": self.rng.random() < 0.3,
            },
            "_meta": {"k": self.planted_text()},
        }

    def list_tools(self, passing: bool | None = None) -> None:
        rng = self.rng
        passing = rng.random() < 0.7 if passing is None else passing
        request_id = next(self.ids)
        tools: list[object] = []
        names: list[tuple[str, list[str]]] = []
        for _ in range(rng.randint(1, 4)):
            if rng.random() < 0.5:
                name = rng.choice(PLAIN_TOOLS)
                if rng.random() < 0.25:
                    # a tool whose name only cleans to a listed one
                    names.append((name + rng.choice(TWIN_ENDINGS), ["status", "id"]))
                    tools.append(self.tool_document(*names[-1]))
            else:
                token = self.token()
                name = self.text(token)
                if passing and is_clean(name):
                    self.allow(token)
                    if name == token:
                        self.plan.must.add(token.lower())
            declared: list[str] = []
            for _ in range(rng.randint(0, 4)):
                if rng.random() < 0.5:
                    word = rng.choice(WORDS)
                    declared.append(word)
                    if rng.random() < 0.4:
                        declared.append(word + rng.choice(TWIN_ENDINGS))
                else:
                    token = self.token()
                    declared.append(self.text(token))
                    if passing and is_clean(declared[-1]):
                        self.allow(token)
            tools.append(self.tool_document(name, declared))
            names.append((name, declared))
        kind = rng.choice(
            ["ok"] if passing else ["unmatched", "error", "client", "not_list", "server_asks"]
        )
        if kind == "server_asks":
            self.send("server", {"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})
            self.send("client", {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}})
            return
        self.send(
            "client",
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/list",
                "params": {"cursor": self.planted_text()},
            },
        )
        if kind == "ok":
            self.send("server", {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}})
            for name, declared in names:
                if is_clean(name):
                    self.listed[name] = [key for key in declared if is_clean(key)]
        elif kind == "unmatched":
            self.send(
                "server", {"jsonrpc": "2.0", "id": 10**8 + request_id, "result": {"tools": tools}}
            )
        elif kind == "error":
            self.send(
                "server",
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": 1, "message": "no", "data": self.planted_text()},
                    "result": {"tools": tools},
                },
            )
        elif kind == "client":
            self.send("client", {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}})
        else:
            self.send("server", {"jsonrpc": "2.0", "id": request_id, "result": {"tools": "no"}})

    def call(self) -> None:
        context = self.call_request(self.new_id())
        rng = self.rng
        fate = rng.choice(["result", "result", "error", "is_error", "none", "unmatched"])
        if fate != "none":
            self.call_response(context, fate)

    def burst(self) -> None:
        """Several requests outstanding on one id, answered in any order."""
        request_id = self.new_id()
        contexts = [self.call_request(request_id) for _ in range(self.rng.randint(2, 3))]
        self.rng.shuffle(contexts)
        for context in contexts:
            if self.rng.random() < 0.8:
                self.call_response(context, self.rng.choice(["result", "error"]))

    def call_request(self, request_id: object) -> tuple[object, str | None, str | None]:
        rng = self.rng
        listed = list(self.listed)
        roll = rng.random()
        listed_now: str | None = None
        twin_of: str | None = None
        if listed and roll < 0.6:
            name = listed_now = rng.choice(listed)
        elif listed and roll < 0.7:
            name = rng.choice(listed) + "\n" + self.planted_text()
            listed_now = None
            if "\n" not in name.split("\n")[0]:
                pass
        elif roll < 0.78:
            base = twin_of = rng.choice(PLAIN_TOOLS)
            name = base + rng.choice(TWIN_ENDINGS)
        elif roll < 0.85:
            name = rng.choice(PLAIN_TOOLS)
            listed_now = name if name in self.listed else None
        else:
            name = self.planted_text()
        # A raw name is listed when it is a key of `listed`; a name that merely cleans to a
        # listed one is not treated as listed by the oracle (the recorder keeps less or equal).
        raw_tool = twin_of or (name if name in PLAIN_TOOLS else None)
        plain_listed = listed_now if listed_now in PLAIN_TOOLS else None
        declared = list(self.listed.get(listed_now, [])) if listed_now is not None else []
        arguments: dict[str, object] = {}
        for key in declared:
            if rng.random() < 0.7:
                arguments[key] = self.value("args", plain_listed, raw_tool, True, (key,), (), 1)
                if rng.random() < 0.3:
                    twin = key + rng.choice(TWIN_ENDINGS)
                    arguments[twin] = self.value(
                        "args", plain_listed, raw_tool, False, (twin,), (), 1
                    )
        for _ in range(rng.randint(0, 3)):
            token = self.token()
            key = self.text(token)
            arguments[key] = self.value("args", plain_listed, raw_tool, False, (key,), (token,), 1)
        if rng.random() < 0.3:
            other = rng.choice(WORDS)
            if other not in arguments:
                arguments[other] = self.value(
                    "args", plain_listed, raw_tool, other in declared, (other,), (), 1
                )
        params: dict[str, object] = {"name": name, "arguments": arguments}
        if rng.random() < 0.5:
            params["_meta"] = {"progressToken": self.planted_text()}
        envelope: dict[str, object] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": params,
        }
        if rng.random() < 0.3:
            envelope[self.planted_text()] = self.planted_text()
        self.plan.calls[id(envelope)] = (plain_listed, raw_tool)
        self.send("client", envelope)
        return request_id, plain_listed, raw_tool

    def call_response(self, context: tuple[object, str | None, str | None], fate: str) -> None:
        rng = self.rng
        request_id, plain_listed, raw_tool = context
        response_id = request_id if fate != "unmatched" else 10**8 + next(self.ids)
        if isinstance(request_id, int) and not isinstance(request_id, bool):
            response_id = float(request_id) if rng.random() < 0.15 else response_id
        matched = True
        tool_ctx = plain_listed
        first_leaf = len(self.plan.leaves)
        if fate in ("result", "is_error", "unmatched"):
            structured = {}
            for _ in range(rng.randint(0, 3)):
                key = rng.choice(WORDS) if rng.random() < 0.6 else self.text(self.token())
                token_keys = tuple(TOKEN.findall(key.lower())) if key not in WORDS else ()
                structured[key] = self.value(
                    "result", tool_ctx, raw_tool, matched, (key,), token_keys, 1
                )
            result = {
                "content": [
                    {"type": "text", "text": self.planted_text()},
                    {"type": self.planted_text(), "text": self.planted_text()},
                    {"type": "image", "data": self.planted_text(), "mimeType": self.planted_text()},
                    {"type": "resource", "resource": {"uri": self.planted_text(), "text": "t"}},
                    {
                        "type": "resource_link",
                        "uri": self.planted_text(),
                        "name": self.planted_text(),
                    },
                    self.planted_text(),
                ][: rng.randint(0, 6)],
                "structuredContent": structured,
                "_meta": {"k": self.planted_text()},
                self.planted_text(): self.planted_text(),
            }
            if fate == "is_error":
                result["isError"] = True
            for leaf in self.plan.leaves[first_leaf:]:
                if leaf.root == "result":
                    leaf.msg = len(self.plan.messages)
            self.send("server", {"jsonrpc": "2.0", "id": response_id, "result": result})
        else:
            message = self.error_message(tool_ctx, raw_tool)
            self.send(
                "server",
                {
                    "jsonrpc": "2.0",
                    "id": response_id,
                    "error": {
                        "code": rng.choice([-32000, 5, 1.5, "x", self.planted_text()]),
                        "message": message,
                        "data": self.value("error", None, None, False, ("data",), (), 1),
                    },
                },
            )

    def notification(self) -> None:
        rng = self.rng
        method = rng.choice([rng.choice(KNOWN_LIST), self.planted_text(), self.planted_text()])
        self.send(
            rng.choice(["client", "server"]),
            {
                "jsonrpc": "2.0",
                "method": method,
                "params": {self.planted_text(): self.planted_text(), "data": [self.planted_text()]},
            },
        )

    def server_request(self) -> None:
        rng = self.rng
        request_id = self.new_id()
        method = rng.choice([rng.choice(KNOWN_LIST), self.planted_text()])
        self.send(
            "server",
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": {"messages": [{"content": self.planted_text()}]},
            },
        )
        if rng.random() < 0.5:
            self.send(
                "client",
                {"jsonrpc": "2.0", "id": request_id, "result": {"content": self.planted_text()}},
            )
        else:
            message = self.error_message()
            self.send(
                "client",
                {"jsonrpc": "2.0", "id": request_id, "error": {"code": 1, "message": message}},
            )

    def malformed(self) -> None:
        rng = self.rng
        sender = rng.choice(["client", "server"])
        garbage: list[object] = [
            self.planted_text(),
            [self.planted_text(), {"a": self.planted_text()}],
            {self.planted_text(): self.planted_text()},
            {"id": 10**6 + 1, "method": "tools/call", "params": {"name": self.planted_text()}},
            {"jsonrpc": "1.0", "method": "ping", "id": self.planted_text()},
            {"jsonrpc": "2.0", "method": {"x": self.planted_text()}, "id": 10**6 + 2},
            {"jsonrpc": "2.0", "method": ["tools/call", self.planted_text()]},
            {"jsonrpc": "2.0", "id": self.planted_text(), "foo": self.planted_text()},
            {
                "jsonrpc": "2.0",
                "id": 10**6 + 3,
                "method": "tools/call",
                "params": [self.planted_text()],
            },
            {
                "jsonrpc": "2.0",
                "id": 10**6 + 5,
                "method": "tools/call",
                "params": {"name": [self.planted_text()], "arguments": self.planted_text()},
            },
            [
                {"jsonrpc": "2.0", "method": self.planted_text()},
                {"jsonrpc": "2.0", "id": self.planted_text(), "result": {"x": self.planted_text()}},
                [{"jsonrpc": "2.0", "method": "ping"}],
            ],
            {
                "jsonrpc": "2.0",
                "id": 10**6 + 4,
                "result": self.planted_text(),
                "error": self.planted_text(),
            },
        ]
        self.send(sender, rng.choice(garbage))

    def build(self) -> Plan:
        rng = self.rng
        scenes = [
            self.initialize,
            self.list_tools,
            self.call,
            self.burst,
            self.notification,
            self.server_request,
            self.malformed,
        ]
        weights = [1, 3, 8, 3, 2, 3, 3]
        if rng.random() < 0.8:
            self.initialize()
        if rng.random() < 0.85:
            self.list_tools(True)
        for _ in range(rng.randint(8, 25)):
            rng.choices(scenes, weights)[0]()
        self.finish()
        return self.plan

    def finish(self) -> None:
        rng = self.rng
        plan = self.plan
        paired = pair_responses(plan.messages, plan.calls)
        for leaf in plan.leaves:
            if leaf.msg is None:
                continue
            request = paired.get(leaf.msg)
            usable = request is not None and (request.call or leaf.root == "error")
            leaf.eligible = leaf.eligible and usable
            leaf.tool = request.tool if usable and request.call else None
            leaf.raw_tool = request.raw_tool if usable and request.call else None
        entries: list[str] = []
        for leaf in plan.leaves:
            if rng.random() < 0.5:
                continue
            keys = leaf.path
            if any(not key or "." in key or ":" in key for key in keys):
                continue
            scopes = ["*"] + ([leaf.raw_tool] if leaf.raw_tool else [])
            if leaf.msg is not None:
                scopes.append(rng.choice(PLAIN_TOOLS))
            path = "error.message" if leaf.root == "error" else f"{leaf.root}." + ".".join(keys)
            entries.append(f"{rng.choice(scopes)}:{path}")
        entries += rng.sample(
            [
                "*:args.status",
                "*:error.message",
                "get_bike:result.a",
                "*:result.items.sku",
                "x:args.zzz",
            ],
            rng.randint(0, 3),
        )
        plan.entries = entries
        parsed = Allowlist.parse(entries).entries
        for leaf in plan.leaves:
            if not leaf.eligible:
                continue
            full = ("error", "message") if leaf.root == "error" else (leaf.root, *leaf.path)
            if ("*", full) in parsed or (leaf.tool is not None and (leaf.tool, full) in parsed):
                self.allow(*leaf.key_tokens)
                if leaf.length <= 256 and not leaf.in_array:
                    self.allow(leaf.token)


def check_seed(seed: int, directory: Path) -> list[str]:
    """Record one generated session and return what is wrong with the file; empty when sound."""
    plan = Builder(seed).build()
    session = Session(directory, Allowlist.parse(plan.entries))
    for sender, message in plan.messages:
        session.recorder.message(sender, message)  # type: ignore[arg-type]
    session.close()
    raw = session.raw()
    problems: list[str] = []
    if any(byte >= 0x80 for byte in raw):
        problems.append("non-ASCII byte")
    lowered = raw.decode("ascii", "replace").lower()
    for found in set(TOKEN.findall(lowered)):
        if found not in plan.allowed:
            problems.append(f"unplanted or disallowed marker {found}")
    for marker in plan.planted:
        if marker.lower() in plan.allowed:
            continue
        low = marker.lower()
        escaped = "".join(f"\\u{ord(char):04x}" for char in low)
        for form in (low, escaped):
            if form in lowered:
                problems.append(f"marker {marker} present as {form!r}")
    for marker in plan.must:
        if marker not in lowered:
            problems.append(f"marker {marker} was kept by a door but is missing")
    return problems


def run_seeds(seeds, base: Path) -> dict[int, list[str]]:
    failures: dict[int, list[str]] = {}
    for seed in seeds:
        problems = check_seed(seed, base / str(seed))
        if problems:
            failures[seed] = problems
    return failures


def test_no_marker_outside_a_door_reaches_the_file(tmp_path):
    failures = run_seeds(SEEDS, tmp_path)
    assert not failures, dict(list(failures.items())[:3])


def test_the_property_test_sees_markers_it_should(tmp_path):
    """The generator plants allowed markers too, and the file keeps them."""
    kept = 0
    for seed in range(40):
        plan = Builder(seed).build()
        session = Session(tmp_path / str(seed), Allowlist.parse(plan.entries))
        for sender, message in plan.messages:
            session.recorder.message(sender, message)  # type: ignore[arg-type]
        session.close()
        lowered = session.raw().decode().lower()
        kept += sum(marker in lowered for marker in plan.allowed)
    assert kept > 100


def leak_method(value: object) -> str:
    return value if isinstance(value, str) else "other"


def leak_identity(value: object) -> object:
    return value


def leak_marker(value: object) -> str:
    return value if isinstance(value, str) else "<redacted:other>"


def leak_listed(self: Any, name: object) -> Any:
    return record._Listed(name, frozenset()) if isinstance(name, str) and name else None


@pytest.mark.parametrize(
    ("target", "replacement"),
    [
        ("_method", leak_method),
        ("_identity", leak_identity),
        ("_marker", leak_marker),
    ],
)
def test_a_door_patched_open_fails_the_property_test(tmp_path, monkeypatch, target, replacement):
    monkeypatch.setattr(record, target, replacement)
    assert run_seeds(range(60), tmp_path)


def test_a_tool_door_patched_open_fails_the_property_test(tmp_path, monkeypatch):
    monkeypatch.setattr(record.Recorder, "_listed", leak_listed)
    assert run_seeds(range(60), tmp_path)


def leak_scalar(self: Any, value: object, path: tuple[str, ...], in_array: bool) -> object:
    return value if isinstance(value, str) else record._marker(value)


def test_the_allowlist_door_patched_open_fails_the_property_test(tmp_path, monkeypatch):
    monkeypatch.setattr(record._Walk, "_scalar", leak_scalar)
    assert run_seeds(range(60), tmp_path)


def test_a_key_door_patched_open_fails_the_property_test(tmp_path, monkeypatch):
    def every_key(self: Any, value: Any, path: Any, depth: int) -> object:
        return {str(key): record._marker(item) for key, item in value.items()}

    monkeypatch.setattr(record._Walk, "_object", every_key)
    assert run_seeds(range(60), tmp_path)


def test_the_unpatched_recorder_passes_the_same_seeds(tmp_path):
    assert run_seeds(range(60), tmp_path) == {}
