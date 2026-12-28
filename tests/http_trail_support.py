"""Helpers for the tests of the recording beside the HTTP proxy: a trail that is driven without
a relay, with clocks the test sets, and a way to read what it wrote."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from proxy_support import wait_until
from recording import BIKESHOP_TOOLS, Clock, Mono

from vetlayer.proxy import http_trail
from vetlayer.record import Allowlist


def recordings(directory: Path) -> list[list[dict[str, Any]]]:
    """The events of each recording under `directory`, in the order in which they were made."""
    found = []
    for path in (directory / "sessions").glob("*.jsonl"):
        found.append([json.loads(line) for line in path.read_bytes().splitlines() if line])
    return sorted(found, key=lambda events: events[0]["t"])


def said(events: list[dict[str, Any]]) -> list[tuple]:
    """What the events between the start and the end of a recording say, in short."""
    keys = ("from", "method", "id", "tool", "unpaired", "reason")
    inner = [event for event in events if event["kind"] not in ("session_start", "session_end")]
    return [(event["kind"], *(event[key] for key in keys if key in event)) for event in inner]


def message(number: Any = 1, method: str = "ping", **params: Any) -> bytes:
    body = {"jsonrpc": "2.0", "id": number, "method": method}
    return json.dumps(body | ({"params": params} if params else {})).encode()


def answer(number: Any = 1, **result: Any) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": number, "result": result}).encode()


def failure(number: Any, code: int) -> bytes:
    error = {"code": code, "message": "zq-refused"}
    return json.dumps({"jsonrpc": "2.0", "id": number, "error": error}).encode()


def refusal(number: Any = 1) -> bytes:
    return failure(number, -32600)


NOTICE = b'{"jsonrpc":"2.0","method":"notifications/message","params":{}}'


def event(*messages: bytes) -> bytes:
    return b"".join(b"event: message\ndata: " + data + b"\n\n" for data in messages)


def ping(number: Any = 1) -> tuple:
    return ("request", "client", "ping", number)


def pong(number: Any = 1) -> tuple:
    return ("response", "server", "ping", number)


NOTED = ("notification", "server", "notifications/message")


class Desk:
    """A trail with its clocks and what it printed. `ask` runs one whole exchange."""

    def __init__(self, directory: Path, limits: http_trail.TrailLimits, **options: Any) -> None:
        self.directory = directory
        self.clock, self.mono = Clock(), Mono()
        self.told: list[Any] = []  # the keys of the sentences, with their numbers if they have any
        self.trail = http_trail.Trail(
            directory,
            say=lambda key, *numbers: self.told.append((key, *numbers) if numbers else key),
            limits=limits,
            **{"clock": self.clock, "monotonic": self.mono, "allowlist": Allowlist.empty()}
            | options,
        )

    def key(self, kind: str, *values: str) -> bytes | None:
        return self.trail.key(kind.encode(), [value.encode() for value in values])

    def begin(self, body: bytes = b"", *, method: str = "POST", session="", caller=""):
        return self.trail.exchange(
            method,
            body,
            session=self.key("session", session) if session else None,
            caller=self.key("caller", caller) if caller else None,
        )

    def ask(
        self,
        body: bytes = b"",
        *parts: bytes,
        status: int | None = 200,
        form: str | None = "json",
        gives: str = "",
        encoded: bool = False,
        whole: bool = True,
        **who: str,
    ) -> None:
        exchange = self.begin(body, **who)
        if status is not None:
            given = self.key("session", gives) if gives else None
            exchange.answered(status, form, encoded=encoded, session=given)
            for part in parts:
                exchange.part(part)
        exchange.ended(whole=whole and status is not None)

    def list_tools(self, number: int = 1, **who: str) -> None:
        self.ask(message(number, "tools/list"), answer(number, tools=BIKESHOP_TOOLS), **who)

    def settle(self) -> None:
        """Wait until the worker has done all that was handed over."""
        wait_until(lambda: self.trail._done == self.trail._put, what="the worker")

    def files(self) -> list[list[dict[str, Any]]]:
        return recordings(self.directory)

    def said_nothing(self) -> bool:
        self.trail.close()
        return not (self.directory / "sessions").exists()

    def said(self) -> list[list[tuple]]:
        """End the trail; what each recording then says."""
        self.trail.close()
        return [said(events) for events in self.files()]


@contextmanager
def desk(directory: Path, options: dict[str, Any] | None = None, **limits: Any) -> Iterator[Desk]:
    made = Desk(directory, http_trail.TrailLimits(**limits), **(options or {}))
    made.trail.start()
    try:
        yield made
    finally:
        made.trail.close()
