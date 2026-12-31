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
from vetlayer.record import Allowlist, Recorder


def recordings(directory: Path) -> list[list[dict[str, Any]]]:
    """The events of each recording under `directory`, in the order in which they were made."""
    found = []
    for path in (directory / "sessions").glob("*.jsonl"):
        found.append([json.loads(line) for line in path.read_bytes().splitlines() if line])
    return sorted(found, key=lambda events: events[0]["t"])


def notes(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the notes of a recording say."""
    common = ("t", "session", "seq", "kind")
    found = [event for event in events if event["kind"] == "note"]
    return [{key: value for key, value in event.items() if key not in common} for event in found]


def said(events: list[dict[str, Any]]) -> list[tuple]:
    """What the events between the start and the end of a recording say, in short."""
    keys = ("from", "method", "id", "tool", "unpaired", "reason")
    inner = [event for event in events if event["kind"] not in ("session_start", "session_end")]
    return [(event["kind"], *(event[key] for key in keys if key in event)) for event in inner]


def told(events: list[dict]) -> list[tuple]:
    """What each event between the start and the end says of who sent it, and of what the guard
    decided about it."""
    inner = [e for e in events if e["kind"] not in ("session_start", "session_end", "guard")]
    return [(e["kind"], e.get("from"), e.get("guard"), e.get("cause")) for e in inner]


def shown(events: list[dict]) -> int:
    """How many calls passed on a recording shows, as the report counts them: a call that the
    layer answered was not. A held call and its confirmation can have one id."""
    passed, last = 0, {}
    for event in events:
        word = event.get("guard")
        if event["kind"] == "request":
            goes_on = event.get("method") == "tools/call" and word in (None, "confirmed")
            last[event["id"]] = goes_on
            passed += goes_on
        elif event["kind"] == "response" and event["from"] == "proxy":
            passed -= last.pop(event["id"], False)
        elif event["kind"] == "other":
            passed += word == "confirmed"
    return passed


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


class Disk:
    """What the trail is told of the disk: `free`, and `files`, the size of all that is in
    `sessions`; None when it cannot be read. `looked` and `counted` say how often it asked."""

    def __init__(self) -> None:
        self.free: int | None = 2**40
        self.files: int | None = 0
        self.looked = self.counted = 0

    def free_of(self, directory: Path) -> int:
        self.looked += 1
        if self.free is None:
            raise OSError("zq")
        return self.free

    def size_of(self, directory: Path) -> int:
        self.counted += 1
        if self.files is None:
            raise OSError("zq")
        return self.files


class Desk:
    """A trail with its clocks and what it printed. `ask` runs one whole exchange."""

    def __init__(self, directory: Path, limits: http_trail.TrailLimits, **options: Any) -> None:
        self.directory = directory
        self.clock, self.mono, self.disk = Clock(), Mono(), Disk()
        self.told: list[Any] = []  # the keys of the sentences, with their numbers if they have any
        self.trail = http_trail.Trail(
            directory,
            say=lambda key, *numbers: self.told.append((key, *numbers) if numbers else key),
            limits=limits,
            free=self.disk.free_of,
            size=self.disk.size_of,
            **{"clock": self.clock, "monotonic": self.mono, "allowlist": Allowlist.empty()}
            | options,
        )

    def key(self, kind: str, *values: str) -> bytes | None:
        return self.trail.key(kind.encode(), [value.encode() for value in values])

    def begin(
        self, body: bytes = b"", *, method: str = "POST", session="", caller="", withheld=False
    ):
        return self.trail.exchange(
            method,
            body,
            session=self.key("session", session) if session else None,
            caller=self.key("caller", caller) if caller else None,
            withheld=withheld,
        )

    def decide(
        self,
        body: bytes,
        word: str | None,
        cause: str | None = None,
        *,
        accepted: bool = False,
        answer: bytes | None = None,
        **who: str,
    ) -> None:
        """One whole exchange of a guarded request: the guard decided, and when the layer answers
        itself, `answer` is what the client got."""
        exchange = self.begin(body, withheld=True, **who)
        exchange.decided(word, cause, accepted=accepted)
        if answer is not None:
            exchange.replied(answer)
        exchange.ended(whole=True)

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
        self.settle()
        self.trail.close()
        return not (self.directory / "sessions").exists()

    def said(self) -> list[list[tuple]]:
        """End the trail; what each recording then says."""
        self.settle()
        self.trail.close()
        return [said(events) for events in self.files()]


@contextmanager
def desk(directory: Path, options: dict[str, Any] | None = None, **limits: Any) -> Iterator[Desk]:
    """A desk whose trail runs; `disk` has what the disk says from the start, and `guard` makes
    the recordings those of a proxy whose guard is on."""
    disk = limits.pop("disk", {})
    guard = limits.pop("guard", False)
    made = Desk(directory, http_trail.TrailLimits(**limits), **(options or {}))
    vars(made.disk).update(disk)
    if guard:
        made.trail.guarded("confirm_token", frozenset({"delete_ticket", "post_ticket"}))
    made.trail.start()
    try:
        yield made
    finally:
        made.trail.close()


class _Memory:
    """A file that is a list of the bytes written to it."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []

    def write(self, data) -> int:
        self.parts.append(bytes(data))
        return len(data)

    def close(self) -> None:
        pass


class Sync(Desk):
    """A trail whose worker is the caller: each job is done at once, in the order it was handed
    over, and the recordings are in memory. There are no threads, no folder and no waiting, so a
    test says exactly which job comes before which. `paused` keeps the jobs until `go`."""

    def __init__(self, directory: Path, monkeypatch, *, guard: bool = True, **limits: Any) -> None:
        options = limits.pop("options", None) or {}
        super().__init__(directory, http_trail.TrailLimits(**limits), **options)
        self.made: list[Recorder] = []
        made = self.made

        def open_in_memory(recorder, folder) -> None:
            recorder._file = _Memory()
            made.append(recorder)

        monkeypatch.setattr(Recorder, "_open", open_in_memory)
        if guard:
            self.trail.guarded("confirm_token", ("delete_ticket", "post_ticket"))
        self.trail._salt = b"x" * 32
        self.trail._size = lambda folder: sum(recorder.written for recorder in made)
        self.queue: list[tuple] = []
        self.paused = False
        self.refuse: set[str] = set()  # kinds of job that the queue does not take

        def submit(job: tuple, always: bool) -> bool:
            if job[0] in self.refuse:
                return False
            self.queue.append(job)
            if not self.paused:
                self.go()
            return True

        self.trail.submit = submit

    def go(self) -> None:
        while self.queue:
            job = self.queue.pop(0)
            self.trail._tell_drops()
            self.trail._do(*job[:-1])
        self.trail._tell_drops()

    def settle(self) -> None:
        self.go()

    def files(self) -> list[list[dict[str, Any]]]:
        found = []
        for recorder in self.made:
            lines = b"".join(recorder._file.parts).splitlines()
            found.append([json.loads(line) for line in lines if line])
        return found

    def close(self) -> list[list[dict[str, Any]]]:
        """Do what waits, close every recording, and say what the files hold. No file with a guard
        shows more confirmed calls than its count of calls passed on."""
        self.go()
        self.trail._finish()
        self.trail.close()
        files = self.files()
        for events in files:
            if events and "guard_passed_on" in events[-1]:
                worded = [
                    event for event in events if event.get("guard") or event["kind"] != "request"
                ]
                assert shown(worded) <= events[-1]["guard_passed_on"], events
        return files
