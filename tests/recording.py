"""Helpers for the recorder tests: a fake clock, a recorder, and a way to read the file back."""

import itertools
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vetlayer.record import Allowlist, Recorder

SALT = bytes(range(16, 48))
# what is written about the text of an error
FACTS = ("words", "names_tool", "names_param", "names_called_tool")
START = datetime(2026, 3, 4, 5, 6, 7, 8000, tzinfo=UTC)


def rewrite_errors(path: Path, change: Callable[[dict[str, Any]], object]) -> None:
    """The session file `path` with `change` applied to the `error` of each event that has one."""
    lines = []
    for line in path.read_text("utf-8").splitlines():
        event = json.loads(line)
        if isinstance(event.get("error"), dict):
            change(event["error"])
        lines.append(json.dumps(event))
    path.write_text("\n".join(lines) + "\n", "utf-8")


def without_facts(directory: Path) -> None:
    """The recordings in `directory` as a recorder that writes no facts about an error text
    leaves them."""

    def change(error: dict[str, Any]) -> None:
        for key in FACTS:
            error.pop(key, None)

    for path in (directory / "sessions").glob("*.jsonl"):
        rewrite_errors(path, change)


class Clock:
    """A wall clock that moves one millisecond per reading."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        self.now += timedelta(milliseconds=1)
        return self.now


class Mono:
    """A monotonic clock the test sets."""

    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value


def tool(name: str, props: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object"}
    if props is not None:
        schema["properties"] = {prop: {"type": "string"} for prop in props}
    description = extra.pop("description", "")
    return {"name": name, "description": description, "inputSchema": schema, **extra}


BIKESHOP_TOOLS = [
    tool("search_tickets", ["query", "status", "limit", "filter", "items", "ids"]),
    tool("delete_ticket", ["ticket_id", "confirm"]),
    tool("get_bike", ["bike_id"]),
]


class Session:
    """A recorder with its clocks, and shorthands for the usual messages."""

    def __init__(
        self,
        directory: Path,
        allowlist: Allowlist | None = None,
        salt: bytes = SALT,
        **options: Any,
    ) -> None:
        self.clock = Clock()
        self.mono = Mono()
        self.ids = itertools.count(1)
        self.recorder = Recorder(
            directory,
            salt=salt,
            allowlist=Allowlist.empty() if allowlist is None else allowlist,
            clock=self.clock,
            monotonic=self.mono,
            **options,
        )

    def client(self, message: object) -> None:
        self.recorder.message("client", message)

    def server(self, message: object) -> None:
        self.recorder.message("server", message)

    def list_tools(self, tools: list[Any] | None = None, request_id: Any = None) -> None:
        request_id = next(self.ids) if request_id is None else request_id
        self.client({"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})
        listed = BIKESHOP_TOOLS if tools is None else tools
        self.server({"jsonrpc": "2.0", "id": request_id, "result": {"tools": listed}})

    def call(self, name: Any, arguments: Any = None, request_id: Any = None, **params: Any) -> Any:
        request_id = next(self.ids) if request_id is None else request_id
        body: dict[str, Any] = {"name": name, **params}
        if arguments is not None:
            body["arguments"] = arguments
        self.client({"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": body})
        return request_id

    def result(self, request_id: Any, result: Any = None, **members: Any) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
        message.update(members if result is None and members else {"result": result})
        self.server(message)

    def close(self, reason: str = "close", **counts: Any) -> None:
        self.recorder.close(reason, **counts)  # type: ignore[arg-type]

    def raw(self) -> bytes:
        return self.recorder.path.read_bytes()

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.raw().decode("utf-8").splitlines() if line]

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.events() if event["kind"] == kind]

    def last(self) -> dict[str, Any]:
        return self.events()[-1]
