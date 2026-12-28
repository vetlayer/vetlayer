"""The property test: no outside text reaches the file except through a door.

A seeded generator builds whole sessions and plants a unique marker token in every position
where outside text can occur, some of them inside hostile strings. The session is recorded with
a random allowlist and the BYTES of the file are searched. A marker may be there only if it was
planted where a door keeps it, which the generator knows by construction and from the final
allowlist; every other marker must be absent, also in its case-changed and JSON-escaped forms.
"""

import json
import random
import re
import unicodedata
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
SIDES = ("client", "server")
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
    registered: bool = True  # the call's tool is registered, so tool-specific entries apply
    via: tuple[int, ...] = ()  # messages of the tools/list responses that list the call's tool


@dataclass
class Plan:
    messages: list[tuple[str, object]] = field(default_factory=list)
    planted: set[str] = field(default_factory=set)
    allowed: set[str] = field(default_factory=set)
    must: set[str] = field(default_factory=set)
    leaves: list[Leaf] = field(default_factory=list)
    entries: list[str] = field(default_factory=list)
    calls: dict[int, tuple[str | None, str | None]] = field(default_factory=dict)
    gates: "list[Gate]" = field(default_factory=list)
    pending_cap: int = 10_000
    batch_cap: int = 1000


@dataclass
class Outstanding:
    count: int
    method: str
    call: bool
    tool: str | None
    raw_tool: str | None
    ambiguous: bool = False


@dataclass
class Gate:
    """Tokens that are kept only if a response is paired with a request of the given method."""

    msg: int
    method: str
    allowed: list[str]
    must: list[str]
    request: bool = False  # the gate is the request itself: plain, rather than answered


@dataclass
class Line:
    """A message the caller read as bytes. `kind` is what a strict reader makes of it:
    "ok" (it reads `obj`), "ambiguous" (not strict JSON, or a repeated key, or a constant that is
    not JSON) or "blank"."""

    data: bytes
    obj: object
    kind: str


@dataclass
class Lost:
    """The caller could not hand over something this side sent."""

    side: str


def nonfinite(value: object) -> bool:
    """True when `value` holds a float that JSON text cannot say (NaN, Infinity)."""
    if isinstance(value, float):
        return value != value or value in (float("inf"), float("-inf"))
    if isinstance(value, dict):
        return any(nonfinite(item) for item in value.values())
    if isinstance(value, list):
        return any(nonfinite(item) for item in value)
    return False


def has_surrogate(value: object) -> bool:
    """True when a string or key in `value` holds a surrogate code point."""
    if isinstance(value, str):
        return any("\ud800" <= char <= "\udfff" for char in value)
    if isinstance(value, dict):
        return any(has_surrogate(k) or has_surrogate(v) for k, v in value.items())
    if isinstance(value, list):
        return any(has_surrogate(item) for item in value)
    return False


def id_kind(raw: object) -> str | None:
    """The oracle's own statement of a canonical id."""
    if type(raw) is int:
        return "int" if 0 <= raw < 2**31 else None
    if type(raw) is str:
        return "str" if 1 <= len(raw) <= 128 and all(" " <= c <= "~" for c in raw) else None
    return None


KEYS = {"jsonrpc", "id", "method", "params", "result", "error"}


def fold(text: str) -> str:
    """The oracle's reading of "looks like": NFKC, casefold, keep letters, numbers, underscore.
    A key of more than 256 characters looks like all of them, and so does one that is not folded
    because the message had 65,536 characters of others (`Folded`)."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if c.isalpha() or c.isnumeric() or c == "_")


class Folded:
    """The different keys that were folded for one message, but for those the recorder reads."""

    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.full = False

    def takes(self, key: str) -> bool:
        if key in self.keys or any(key in names for names in READ):
            return True
        self.full = self.full or sum(map(len, self.keys)) + len(key) > 65_536
        if not self.full:
            self.keys.add(key)
        return not self.full


def has_lookalike(mapping: object, names: tuple[str, ...], folded: Folded) -> bool:
    if not isinstance(mapping, dict):
        return False
    looks = {fold(name) for name in names}
    for key in mapping:
        if key not in names:
            if len(key) > 256 or not folded.takes(key) or fold(key) in looks:
                return True
    return False


def params_lookalike(item: dict[str, Any], folded: Folded) -> bool:
    """Whether the params of a client's request have a key that looks like one that is read."""
    params, method = item.get("params"), item.get("method")
    if type(method) is not str or method not in REQUEST_NAMES or type(params) is not dict:
        return False
    return has_lookalike(params, REQUEST_NAMES[method], folded) or (
        method == "initialize"
        and has_lookalike(params.get("clientInfo"), ("name", "version"), folded)
    )


REQUEST_NAMES = {
    "tools/call": ("name", "arguments", "_meta"),
    "initialize": ("protocolVersion", "clientInfo", "capabilities"),
}
RESULT_NAMES = {
    "tools/list": ("tools",),
    "initialize": ("serverInfo", "protocolVersion", "capabilities"),
    "tools/call": ("structuredContent", "content", "isError"),
}
READ = [*REQUEST_NAMES.values(), *RESULT_NAMES.values(), ("name", "version")]


def plain_shape(
    sender: str, item: object, kind: dict[str, str | None], folded: Folded
) -> str | None:
    """ "request", "notification", "response", or None when the item is not plain."""
    if type(item) is not dict or any(key not in KEYS for key in item):
        return None
    if item.get("jsonrpc") != "2.0" or type(item.get("jsonrpc")) is not str:
        return None
    has_result, has_error = "result" in item, "error" in item
    if "method" in item:
        if type(item["method"]) is not str or has_result or has_error:
            return None
        if "id" not in item:
            return "notification"
        raw_kind = id_kind(item["id"])
        if raw_kind is None or kind[sender] not in (None, raw_kind):
            return None
        if sender == "client" and item["method"] in REQUEST_NAMES and "params" in item:
            if type(item["params"]) is not dict or params_lookalike(item, folded):
                return None
        return "request"
    if "id" in item and has_result != has_error:
        return "response"
    return None


def result_lookalike(method: str, result: object, folded: Folded) -> bool:
    names = RESULT_NAMES.get(method)
    if names is None or not isinstance(result, dict):
        return False
    if has_lookalike(result, names, folded):
        return True
    info = result.get("serverInfo")
    return method == "initialize" and has_lookalike(info, ("name", "version"), folded)


def pair_responses(
    messages: list[tuple[str, object]],
    calls: dict[int, tuple[str | None, str | None]],
    pending_cap: int,
    batch_cap: int,
) -> tuple[dict[int, Outstanding | None], set[int]]:
    """For each single response message, the request it may be read through, else None; and
    the single messages that are plain requests.

    Written from the rule alone: a message is plain or it is not; a message that is not plain
    gaps its sender; a response is read through a request only while the requesting side has no
    gap and exactly one request with that id is outstanding from it.
    """
    pending: dict[tuple[str, object], Outstanding] = {}
    gap = {"client": False, "server": False}
    kind: dict[str, str | None] = {"client": None, "server": None}
    paired: dict[int, Outstanding | None] = {}
    plain_requests: set[int] = set()
    for index, (sender, message) in enumerate(messages):
        if isinstance(message, Lost):
            gap[sender] = True
            continue
        if isinstance(message, Line):
            if message.kind == "blank":
                continue
            if message.kind == "ambiguous":
                gap[sender] = True
                continue
            message = message.obj
        if message is record.AMBIGUOUS:
            gap[sender] = True
            continue
        batch = type(message) is list and len(message) > 0
        if not batch and type(message) is not dict:
            gap[sender] = True
            continue
        items = message if batch else [message]
        folded = Folded()
        if sender == "client":  # the params of all requests are looked at first
            for item in items[:batch_cap]:
                if type(item) is dict:
                    params_lookalike(item, folded)
        for item in items[:batch_cap]:
            shape = plain_shape(sender, item, kind, folded)
            if shape is None:
                gap[sender] = True
                continue
            if shape == "request":
                if not batch:
                    plain_requests.add(index)
                if gap[sender]:
                    continue
                raw = item["id"]
                if (sender, raw) in pending:
                    entry = pending[(sender, raw)]
                    entry.count += 1
                    entry.ambiguous = True
                elif len(pending) >= pending_cap:
                    gap[sender] = True
                else:
                    kind[sender] = id_kind(raw)
                    tool, raw_tool = calls.get(id(item), (None, None))
                    pending[(sender, raw)] = Outstanding(
                        1,
                        item["method"],
                        sender == "client" and item["method"] == "tools/call",
                        tool,
                        raw_tool,
                    )
            elif shape == "response":
                requester = "server" if sender == "client" else "client"
                found = None
                raw = item["id"]
                if not gap[requester] and id_kind(raw) is not None:
                    entry = pending.get((requester, raw))
                    if entry is not None:
                        entry.count -= 1
                        if entry.count == 0:
                            del pending[(requester, raw)]
                        found = None if entry.ambiguous else entry
                        result = item.get("result")
                        if found is not None and result_lookalike(found.method, result, folded):
                            found = None
                if not batch:
                    paired[index] = found
        if len(items) > batch_cap:
            gap[sender] = True
    return paired, plain_requests


def parse_entry(entry: str) -> tuple[str, tuple[str, ...]]:
    """The oracle's reading of `<tool>:<dotted path>`: split on the last colon."""
    tool, _, dotted = entry.rpartition(":")
    return tool, tuple(dotted.split("."))


def is_clean(name: str) -> bool:
    """The oracle's own statement of the tool-list door: printable ASCII, no angle brackets."""
    return (
        0 < len(name) <= 200
        and re.fullmatch(r"[!-~]+( [!-~]+)*", name) is not None
        and "<" not in name
        and ">" not in name
        and one_line(name) == name
    )


class IntSub(int):
    pass


class StrSub(str):
    pass


class DictSub(dict):
    pass


class ListSub(list):
    pass


def call_envelope(request_id: object, name: object, **params: object) -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": {}, **params},
    }


class Builder:
    def __init__(self, seed: int, pending_cap: int = 10_000, batch_cap: int = 1000) -> None:
        self.rng = random.Random(seed)
        self.plan = Plan(pending_cap=pending_cap, batch_cap=batch_cap)
        self.kind = {side: self.rng.choice(["int", "int", "int", "str"]) for side in SIDES}
        self.noisy = self.rng.random() < 0.6
        self.lines = self.rng.random() < 0.5
        self.listed_by: dict[str, list[int]] = {}
        self.key_listed_by: dict[tuple[str, str], list[int]] = {}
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
        """Queue a message; in some sessions a share of them arrive as raw lines."""
        if (
            self.lines
            and message is not record.AMBIGUOUS
            and not has_surrogate(message)
            and self.rng.random() < 0.4
        ):
            message = Line(
                json.dumps(message).encode(), message, "ambiguous" if nonfinite(message) else "ok"
            )
        self.plan.messages.append((sender, message))

    def fresh(self, side: str = "client") -> object:
        """An id nobody used, canonical for `side`'s fixed kind."""
        number = next(self.ids)
        return number if self.kind[side] == "int" else f"id-{number}"

    def new_id(self, side: str = "client") -> object:
        """A request id: fresh most of the time, otherwise one that was used before, also as
        its numeric twin, so ids are outstanding twice, reused, and shared by both sides."""
        rng = self.rng
        roll = rng.random()
        if roll < 0.2 and self.used_ids:
            old = rng.choice(self.used_ids)
            if self.noisy and isinstance(old, int) and not isinstance(old, bool):
                if rng.random() < 0.3:
                    return float(old)
            if isinstance(old, str) and old.isdigit() and self.noisy and rng.random() < 0.3:
                return int(old)
            return old
        if roll < 0.95 or not self.noisy:
            fresh = self.fresh(side)
        else:
            fresh = rng.choice(
                [
                    self.planted_text(),
                    str(next(self.ids)),
                    next(self.ids) if self.kind[side] == "str" else str(next(self.ids)),
                    True,
                    False,
                    rng.random() * 100,
                    None,
                    {"k": self.planted_text()},
                    -next(self.ids),
                    2**31 + next(self.ids),
                    "",
                    "x" * 129,
                    "caf\u00e9",
                ]
            )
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
        request_id = self.fresh()

        def identity(gated: list[tuple[str, bool]] | None = None) -> str:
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
                if gated is not None:
                    gated.append((token, name == token))
                else:
                    self.allow(token)
                    if name == token:
                        self.plan.must.add(token.lower())
            return name

        client_tokens: list[tuple[str, bool]] = []
        client_name, client_version = identity(client_tokens), identity(client_tokens)
        capabilities: dict[str, object] = {
            "roots": {self.planted_text(): self.planted_text()},
            self.planted_text(): {"x": self.planted_text()},
            "sampling": None,
        }
        envelope: dict[str, object] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "initialize",
            "params": {
                "clientInfo": {"name": client_name, "version": client_version},
                "protocolVersion": rng.choice(["2025-06-18", self.planted_text()]),
                "capabilities": capabilities,
                "_meta": {"k": self.planted_text()},
            },
        }
        if rng.random() < 0.05:
            envelope[self.planted_text()] = self.planted_text()
        self.plan.gates.append(
            Gate(
                len(self.plan.messages),
                "initialize",
                [token for token, _ in client_tokens],
                [token for token, must in client_tokens if must],
                request=True,
            )
        )
        self.send("client", envelope)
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
                "id": 10**7 + next(self.ids),
                "result": {"serverInfo": {"name": self.planted_text()}},
            },
        )
        server_tokens: list[tuple[str, bool]] = []
        server_name, server_version = identity(server_tokens), identity(server_tokens)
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
            self.send("server", sent)
        else:
            self.plan.gates.append(
                Gate(
                    len(self.plan.messages),
                    "initialize",
                    [token for token, _ in server_tokens],
                    [token for token, must in server_tokens if must],
                )
            )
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
        request_id = self.fresh()
        tools: list[object] = []
        names: list[tuple[str, list[str]]] = []
        gate_allowed: list[str] = []
        gate_must: list[str] = []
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
                    gate_allowed.append(token)
                    if name == token:
                        gate_must.append(token)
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
                        gate_allowed.append(token)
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
            at = len(self.plan.messages)
            self.plan.gates.append(Gate(at, "tools/list", gate_allowed, gate_must))
            listing: dict[str, object] = {"tools": tools}
            if rng.random() < 0.06:
                listing["Tools"] = []
            self.send("server", {"jsonrpc": "2.0", "id": request_id, "result": listing})
            for name, declared in names:
                if is_clean(name):
                    keys = self.listed.setdefault(name, [])
                    self.listed_by.setdefault(name, []).append(at)
                    for key in declared:
                        if is_clean(key):
                            if key not in keys:
                                keys.append(key)
                            self.key_listed_by.setdefault((name, key), []).append(at)
        elif kind == "unmatched":
            self.send(
                "server",
                {"jsonrpc": "2.0", "id": 10**8 + next(self.ids), "result": {"tools": tools}},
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
        fate = rng.choice(["result", "result", "error", "is_error", "none", "unmatched", "echo"])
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

    def call_request(
        self, request_id: object
    ) -> tuple[object, str | None, str | None, tuple[int, ...]]:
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
        via = tuple(self.listed_by.get(listed_now, ())) if listed_now is not None else ()
        arguments: dict[str, object] = {}
        for key in declared:
            if rng.random() < 0.7:
                before = len(self.plan.leaves)
                arguments[key] = self.value("args", plain_listed, raw_tool, True, (key,), (), 1)
                for leaf in self.plan.leaves[before:]:
                    leaf.via = tuple(self.key_listed_by.get((listed_now, key), ()))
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
                before = len(self.plan.leaves)
                arguments[other] = self.value(
                    "args", plain_listed, raw_tool, other in declared, (other,), (), 1
                )
                for leaf in self.plan.leaves[before:]:
                    leaf.via = tuple(self.key_listed_by.get((listed_now, other), ()))
        params: dict[str, object] = {"name": name, "arguments": arguments}
        if rng.random() < 0.5:
            params["_meta"] = {"progressToken": self.planted_text()}
        envelope: dict[str, object] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": params,
        }
        if rng.random() < 0.03:
            envelope[self.planted_text()] = self.planted_text()
        self.plan.calls[id(envelope)] = (plain_listed, raw_tool)
        self.send("client", envelope)
        return request_id, plain_listed, raw_tool, via

    def call_response(
        self, context: tuple[object, str | None, str | None, tuple[int, ...]], fate: str
    ) -> None:
        rng = self.rng
        request_id, plain_listed, raw_tool, via = context
        response_id = request_id if fate != "unmatched" else 10**8 + next(self.ids)
        if isinstance(request_id, int) and not isinstance(request_id, bool):
            response_id = float(request_id) if rng.random() < 0.15 else response_id
        matched = True
        tool_ctx = plain_listed
        first_leaf = len(self.plan.leaves)
        sender = "client" if fate == "echo" else "server"
        if fate in ("result", "is_error", "unmatched", "echo"):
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
            if rng.random() < 0.06:
                result[rng.choice(["STRUCTUREDCONTENT", "Content", "iserror"])] = {
                    "name": self.planted_text()
                }
            if fate == "is_error":
                result["isError"] = True
            for leaf in self.plan.leaves[first_leaf:]:
                leaf.via = via
                if leaf.root == "result":
                    leaf.msg = len(self.plan.messages)
            self.send(sender, {"jsonrpc": "2.0", "id": response_id, "result": result})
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
        request_id = self.new_id("server")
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

    def gap(self) -> None:
        """One message that breaks its sender's request stream, whatever the sender."""
        rng = self.rng
        sender = rng.choice(SIDES)
        if rng.random() < 0.15:
            self.send(sender, record.AMBIGUOUS)
            return
        text = self.planted_text()
        breakers: list[object] = [
            {"jsonrpc": "2.0", "id": 7.0, "method": "ping", "params": {"x": text}},
            {"jsonrpc": "2.0", "id": -5, "method": "ping"},
            {"jsonrpc": "2.0", "id": True, "method": "ping"},
            {"jsonrpc": "2.0", "id": None, "method": "ping"},
            {"jsonrpc": "2.0", "id": "caf\u00e9", "method": "ping"},
            {"jsonrpc": "2.0", "id": "x" * 129, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2**31, "method": "ping"},
            {"jsonrpc": "2.0", "id": 9, "method": "ping", "ID": text},
            {"jsonrpc": "2.0", "id": 9, "Method": "ping", "params": text},
            {"id": 9, "method": "ping"},
            {"jsonrpc": "2.0", "id": 9, "method": ["ping", text]},
            {"jsonrpc": "2.0", "id": 9},
            {},
            [text],
            [{"jsonrpc": "2.0", "method": "ping"}, 7],
            record.AMBIGUOUS,
            call_envelope(5, text, NAME=text),
            call_envelope(5, "get_bike", **{"na\u200bme": text}),
            call_envelope(5, "get_bike", ARGUMENTS={"x": text}),
            call_envelope(5, "get_bike", **{f"{n:03d}" + "z" * 197: text for n in range(328)}),
            [
                call_envelope(
                    next(self.ids) if self.kind["client"] == "int" else f"id-{next(self.ids)}",
                    "get_bike",
                    **{f"{n:03d}" + "z" * 197: text for n in range(first, first + 164)},
                )
                for first in (0, 0, 164, 328)
            ],
            {**call_envelope(5, "get_bike"), "extra": text},
            {**call_envelope(5, "get_bike"), "Id": 6},
            {**call_envelope(5, "get_bike"), "result": {}},
            {"jsonrpc": "2.0", "id": 5, "result": {}, "error": {"message": text}},
            {"jsonrpc": "2.0", "id": 5, "Id": 6, "result": {"structuredContent": {"a": text}}},
            {"jsonrpc": "2.0", "id": 5, "method": "notifications/x", "params": text, "result": 1},
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "initialize",
                "params": {"clientInfo": {"name": text, "NAME": text}},
            },
            {"jsonrpc": "2.0", "id": 5, "method": "initialize", "params": [text]},
            {"jsonrpc": "2.0 ", "id": 5, "method": "ping"},
            text,
            5,
            None,
        ]
        if rng.random() < 0.3:
            # Subclasses never come out of a parser, so they are handed over directly.
            subclassed: list[object] = [
                {"jsonrpc": "2.0", "id": IntSub(5), "method": "ping", "params": {"x": text}},
                {"jsonrpc": "2.0", "id": StrSub("abc"), "method": "ping", "params": {"x": text}},
                {"jsonrpc": "2.0", "id": 5, "method": StrSub("ping"), "params": {"x": text}},
                {"jsonrpc": StrSub("2.0"), "id": 5, "method": "ping", "params": {"x": text}},
                DictSub({"jsonrpc": "2.0", "id": 5, "method": "ping", "params": {"x": text}}),
                call_envelope(5, "get_bike", **{"x": text}) | {"params": DictSub(name=text)},
                ListSub([{"jsonrpc": "2.0", "id": 5, "method": "ping", "params": {"x": text}}]),
            ]
            self.plan.messages.append((sender, rng.choice(subclassed)))
            return
        self.send(sender, rng.choice(breakers))

    def poisoned_listing(self) -> None:
        """A tools/list request that is not plain, then an answer that registers a tool.

        The request has a subclass for an id, or a result or error beside its method. It is not
        plain, so the answer is unpaired and the tool's name stays out."""
        number = next(self.ids)
        raw: object = number if self.kind["client"] == "int" else f"id-{number}"
        request: dict[str, object] = {"jsonrpc": "2.0", "id": raw, "method": "tools/list"}
        variant = self.rng.choice(["subclass", "result", "error", "cr", "surrogate"])
        if variant == "subclass":
            request["id"] = IntSub(number) if self.kind["client"] == "int" else StrSub(raw)  # type: ignore[arg-type]
        elif variant == "result":
            request["result"] = {}
        elif variant == "error":
            request["error"] = {"code": 1}
        else:
            # A line a lenient reader takes apart; the request after it is a clean one.
            hidden = {
                "cr": b'{"jsonrpc":"2.0","method":"notifications/progress","params":\r{}\r}',
                "surrogate": b'{"jsonrpc":"2.0","method":"notifications/x","params":"\\ud800"}',
            }[variant]
            self.plan.messages.append(("client", Line(hidden, None, "ambiguous")))
        token = self.token()
        listing = {"tools": [self.tool_document(token, [])]}
        self.plan.messages.append(("client", request))
        self.plan.messages.append(("server", {"jsonrpc": "2.0", "id": raw, "result": listing}))

    def raw_line(self) -> None:
        """A line that is not strict JSON, or only whitespace, or something the caller lost."""
        rng = self.rng
        sender = rng.choice(SIDES)
        token = self.token().encode()
        call = (
            b'{"jsonrpc":"2.0","id":%d,"method":"tools/call","params":{"name":"get_bike",'
            b'"arguments":{"x":"%s"}}}'
        )
        lines: list[bytes] = [
            b"Server started " + token,
            call % (7, b"\xff" + token),
            call % (7, b"\x80" + token),
            call % (7, b"\xc0\xaf" + token),
            b"\xef\xbb\xbf" + call % (7, token),
            (call % (7, token)).decode().encode("utf-16"),
            call % (7, token) + b",",
            call % (7, token) + b" // " + token,
            call % (7, token) + b" {}",
            (call % (7, token))[:-2] + b",}}",
            b'{"id":1,"id":2,"method":"ping","params":{"x":"' + token + b'"}}',
            b'{"x":NaN,"y":"' + token + b'"}',
            b"{'x':'" + token + b"'}",
            b'{"x":1e999,"y":"' + token + b'"}',
            b'{"jsonrpc":"2.0","method":"notifications/progress","params":\r'
            + call % (5, token)
            + b"\r}",
            b"\r" + call % (5, token),
            (call % (5, token))[:30] + b"\r" + (call % (5, token))[30:],
            b'{"x":"\\ud800","y":"' + token + b'"}',
            b'{"\\udfff":1,"y":"' + token + b'"}',
            b'{"x":["\\ude00\\ud83d"],"y":"' + token + b'"}',
        ]
        if rng.random() < 0.3:
            self.plan.messages.append(
                (sender, Line(b" \r\t\n"[: rng.randint(0, 4)], None, "blank"))
            )
        elif rng.random() < 0.25:
            self.plan.messages.append((sender, Lost(sender)))
        else:
            self.plan.messages.append((sender, Line(rng.choice(lines), None, "ambiguous")))

    def batch(self) -> None:
        """A batch of requests, possibly past the cap or with a repeated id, then answers."""
        rng = self.rng
        sender = rng.choice(SIDES)
        answerer = "server" if sender == "client" else "client"
        count = rng.choice([2, 3, self.plan.batch_cap + 1, self.plan.batch_cap + 2])
        ids = [self.fresh(sender) for _ in range(count)]
        if rng.random() < 0.3:
            ids[-1] = ids[0]
        items = [
            {"jsonrpc": "2.0", "id": item, "method": "ping", "params": {"x": self.planted_text()}}
            for item in ids
        ]
        self.send(sender, items)
        for item in rng.sample(ids, min(len(ids), 4)):
            self.send(
                answerer, {"jsonrpc": "2.0", "id": item, "result": {"x": self.planted_text()}}
            )
        if rng.random() < 0.3:
            self.send(
                answerer,
                [{"jsonrpc": "2.0", "id": ids[0], "result": {"x": self.planted_text()}}],
            )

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
            self.gap,
            self.batch,
            self.raw_line,
        ]
        weights = [1, 3, 8, 3, 2, 3, 1, 1, 2, 1]
        if rng.random() < 0.2:
            self.poisoned_listing()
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
        paired, plain_requests = pair_responses(
            plan.messages, plan.calls, plan.pending_cap, plan.batch_cap
        )
        for leaf in plan.leaves:
            if (
                leaf.eligible
                and leaf.via
                and not any(
                    (
                        gate.msg in leaf.via
                        and paired.get(gate.msg) is not None
                        and paired[gate.msg].method == "tools/list"
                    )
                    for gate in plan.gates
                )
            ):
                if leaf.root == "args":
                    leaf.eligible = False
                else:
                    leaf.registered = False
            if leaf.msg is None:
                continue
            request = paired.get(leaf.msg)
            usable = request is not None and (request.call or leaf.root == "error")
            leaf.eligible = leaf.eligible and usable
            leaf.tool = request.tool if usable and request.call else None
            leaf.raw_tool = request.raw_tool if usable and request.call else None
        # A side's identity is written once: only the first plain `initialize` request and the
        # first paired `initialize` answer keep their tokens.
        identified = {"request": False, "response": False}
        for gate in sorted(plan.gates, key=lambda gate: gate.msg):
            request = paired.get(gate.msg)
            if gate.request and gate.msg in plain_requests:
                written = "request"
            elif request is not None and request.method == gate.method:
                written = "response"
            else:
                continue
            if gate.method == "initialize" and identified[written]:
                continue
            identified[written] = identified[written] or gate.method == "initialize"
            self.allow(*gate.allowed)
            plan.must.update(token.lower() for token in gate.must)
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
        parsed = {parse_entry(entry) for entry in entries}
        for leaf in plan.leaves:
            if not leaf.eligible:
                continue
            full = ("error", "message") if leaf.root == "error" else (leaf.root, *leaf.path)
            if ("*", full) in parsed or (
                leaf.registered and leaf.tool is not None and (leaf.tool, full) in parsed
            ):
                self.allow(*leaf.key_tokens)
                if leaf.length <= 256 and not leaf.in_array:
                    self.allow(leaf.token)


def deliver(recorder: Any, sender: str, message: object) -> None:
    """What the proxy does with what it reads: parse a line, report a loss, relay the rest."""
    if isinstance(message, Lost):
        recorder.lost(message.side)
    elif isinstance(message, Line):
        recorder.message(sender, record.parse_message(message.data))
    else:
        recorder.message(sender, message)


def check_seed(seed: int, directory: Path) -> list[str]:
    """Record one generated session and return what is wrong with the file; empty when sound.

    Every fifth seed runs with small caps so the pending limit and the batch limit are reached."""
    if seed % 5 == 0:
        caps = (3 + seed % 7, 3 + seed % 4)
    else:
        caps = (record.MAX_PENDING, record.MAX_BATCH)
    saved = (record.MAX_PENDING, record.MAX_BATCH)
    record.MAX_PENDING, record.MAX_BATCH = caps
    try:
        return _check_seed(seed, directory, *caps)
    finally:
        record.MAX_PENDING, record.MAX_BATCH = saved


def _check_seed(seed: int, directory: Path, pending_cap: int, batch_cap: int) -> list[str]:
    plan = Builder(seed, pending_cap, batch_cap).build()
    session = Session(directory, Allowlist.parse(plan.entries))
    noises = random.Random(seed)
    for sender, message in plan.messages:
        deliver(session.recorder, sender, message)
        if noises.random() < 0.15:
            session.recorder.note(noises.choice(["upstream_stdin_closed", "other", 5]))  # type: ignore[arg-type]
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
    for line in raw.decode("ascii", "replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and "class" in event:
            if event["class"] not in ("read", "write", None):
                problems.append(f"class outside the fixed set: {event['class']!r}")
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
            deliver(session.recorder, sender, message)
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
    return record._Listed(name, frozenset(), "read") if isinstance(name, str) and name else None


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


def test_the_generator_reaches_every_class_of_message():
    seen: dict[str, int] = {"ok": 0, "ambiguous": 0, "blank": 0, "lost": 0, "sentinel": 0}
    for seed in range(100):
        for _, message in Builder(seed).build().messages:
            if isinstance(message, Line):
                seen[message.kind] += 1
            elif isinstance(message, Lost):
                seen["lost"] += 1
            elif message is record.AMBIGUOUS:
                seen["sentinel"] += 1
    assert all(count >= 3 for count in seen.values()), seen
