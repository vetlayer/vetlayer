"""Helpers for the tests of the guarded stdio relay: one session over pipes, driven line by line.

A `Session` runs `relay_stdio` in a thread between two pipes and the upstream of
`fixtures/proxy/shop_upstream.py`, which writes down every byte it receives. The test sends a
line and reads the client's stream a line at a time; every wait is bounded, nothing sleeps for a
result, and the upstream is killed from its pid file whatever happens. `finish` ends the session
as a client does, by closing its input, and checks that the relay returned, that its threads
ended, that none of its locks is held and that no child is left.
"""

import json
import os
import re
import select
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from proxy_support import WAIT, assert_dead, kill_pid_file, read_pid, wait_until
from test_guard import error, refusal

from vetlayer.guard import Guard, GuardConfig, serialize
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import Outcome, Timings, relay_stdio

SHOP_UPSTREAM = Path(__file__).resolve().parent / "fixtures" / "proxy" / "shop_upstream.py"
GUARDED = frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id", "post_ticket_comments"})
# Bounds a loaded machine does not reach; a session that ends well never waits for them.
PATIENT = Timings(grace=10.0, kill_after=5.0, drain=5.0, recorder=30.0)
HELD_FIRST_LINE = "Nothing was done. VetLayer is holding this call until it is confirmed."
_TOKEN_LINE = re.compile(r"^Confirmation token: ([A-Za-z0-9_-]+)$", re.MULTILINE)


def config(**changes: object) -> GuardConfig:
    return GuardConfig(**{"tools": GUARDED, **changes})  # type: ignore[arg-type]


def line(message: object) -> bytes:
    """One message as a client that writes compact JSON sends it."""
    return json.dumps(message, separators=(",", ":")).encode() + b"\n"


def ping(request_id: object) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "method": "ping"}


def call(name: object, arguments: object = None, request_id: object = 1) -> dict:
    """A `tools/call` request; `arguments=None` leaves the key out."""
    params: dict[str, object] = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


def stub_line(request_id: object, method: str) -> bytes:
    """The line the upstream answers a request with when it was given no other answer."""
    reply = {"jsonrpc": "2.0", "id": request_id, "result": {"stub": method}}
    return json.dumps(reply).encode() + b"\n"


def refusal_line(request_id: object, cause: str, method: str = "tools/call") -> bytes:
    """The exact bytes of the refusal the proxy writes for `cause`: a tool result for a
    `tools/call`, a JSON-RPC error for a request of another `method`."""
    form = refusal if method == "tools/call" else error
    return serialize(form(request_id, cause))


def held_token(answer: bytes, request_id: object) -> str:
    """The token of a held answer, after checking that the line is one: a result for the
    request, marked as an error, whose text starts with the fixed first line and has a token
    line."""
    assert answer.endswith(b"\n") and answer.count(b"\n") == 1
    message = json.loads(answer)
    assert message["jsonrpc"] == "2.0" and message["id"] == request_id
    assert message["result"]["isError"] is True
    (block,) = message["result"]["content"]
    assert block["type"] == "text"
    assert block["text"].startswith(HELD_FIRST_LINE + "\n")
    found = _TOKEN_LINE.findall(block["text"])
    assert len(found) == 1
    return found[0]


@contextmanager
def started_relays() -> Iterator[list[stdio._GuardedRelay]]:
    """The guarded relays that are run inside the block, in the order they start."""
    relays: list[stdio._GuardedRelay] = []
    real = stdio._GuardedRelay.run

    def run(relay):
        relays.append(relay)
        return real(relay)

    stdio._GuardedRelay.run = run
    try:
        yield relays
    finally:
        stdio._GuardedRelay.run = real


def assert_nothing_held(relay: stdio._GuardedRelay) -> None:
    """After a session: both threads of the relay end, and each of its locks is free."""
    wait_until(
        lambda: not any(thread.is_alive() for thread in relay.threads),
        what="the proxy's threads to end",
    )
    assert [thread.name for thread in relay.threads] == ["vetlayer-proxy-in", "vetlayer-proxy-out"]
    held = [name for name in ("writing", "deciding", "listing") if getattr(relay, name).locked()]
    assert not held, f"still held after the session: {held}"


class Spy:
    """Watches a relay from inside, for tests that must know how far it has come: how many
    bytes it has read from each side, how many client lines the guard has decided, and every
    write that is not to the client together with the client's bytes read until then."""

    def __init__(self, monkeypatch) -> None:
        self.read = 0  # bytes read from the client
        self.served = 0  # bytes read from the server
        self.decided = 0  # calls of `Guard.decide_line` that have returned
        self.writes: list[tuple[bytes, int]] = []
        self.client_out: int | None = None
        real_write, real_record = stdio._write_all, stdio._Relay._record
        real_to_child = stdio._Relay._to_child
        real_seen = stdio._GuardedRelay._seen
        real_decide = Guard.decide_line
        spy = self

        def write_all(descriptor, data, stop):
            if descriptor != spy.client_out:
                spy.writes.append((bytes(data), spy.read))
            return real_write(descriptor, data, stop)

        def to_child(relay, sink, data):
            spy.writes.append((bytes(data), spy.read))
            return real_to_child(relay, sink, data)

        def seen(relay, data):
            spy.read += len(data)
            return real_seen(relay, data)

        def record(relay, sender, data):
            if sender == "server":
                spy.served += len(data)
            return real_record(relay, sender, data)

        def decide_line(guard, line, max_line):
            try:
                return real_decide(guard, line, max_line)
            finally:
                spy.decided += 1

        monkeypatch.setattr(stdio, "_write_all", write_all)
        monkeypatch.setattr(stdio._Relay, "_to_child", to_child)
        monkeypatch.setattr(stdio._Relay, "_record", record)
        monkeypatch.setattr(stdio._GuardedRelay, "_seen", seen)
        monkeypatch.setattr(Guard, "decide_line", decide_line)

    def has_read(self, count: int) -> bool:
        return self.read == count

    def has_served(self, count: int) -> bool:
        return self.served >= count

    def has_decided(self, count: int) -> bool:
        return self.decided >= count


class Session:
    """One guarded session between a test, as the client, and the upstream that keeps a log.

    `forwarded` and `shown` collect what the test expects the upstream and the client to have
    received; `finish` compares both with what they did receive, byte for byte.
    """

    def __init__(
        self,
        tmp_path: Path,
        guard: GuardConfig | None,
        *,
        answers: dict[str, object] | None = None,
        argv: list[str] | None = None,
        directory: Path | None = None,
        timings: Timings = PATIENT,
        has_child: bool = True,
        **options: object,
    ) -> None:
        self.log = tmp_path / "upstream.log"
        self.pid_file = tmp_path / "upstream.pid"
        self.gates = tmp_path / "gates"
        self.gates.mkdir(exist_ok=True)
        self.directory = directory if directory is not None else tmp_path / "recording"
        self.argv = (
            argv if argv is not None else [sys.executable, str(SHOP_UPSTREAM), str(self.log)]
        )
        if answers is not None:
            path = tmp_path / "answers.json"
            path.write_text(json.dumps(answers), encoding="utf-8")
            self.argv.append(str(path))
        self.options = {"guard": guard, "timings": timings, **options}
        self.has_child = has_child
        self.forwarded: list[bytes] = []
        self.shown: list[bytes] = []
        self.outcome: Outcome | None = None
        self.error: BaseException | None = None
        self.pid: int | None = None
        self._received = bytearray()
        self._taken = 0
        self._eof = False
        self._arrived = threading.Condition()
        self._returned = threading.Event()
        self._leave = threading.Event()
        self._open: dict[str, int] = {}
        self._finished = False

    # Running

    def __enter__(self) -> "Session":
        self._previous = os.environ.get("PROXY_PID_FILE")
        os.environ["PROXY_PID_FILE"] = str(self.pid_file)
        self.in_r, self.in_w = os.pipe()
        self.out_r, self.out_w = os.pipe()
        self._open = {
            "in_r": self.in_r,
            "in_w": self.in_w,
            "out_r": self.out_r,
            "out_w": self.out_w,
        }
        self._watch = started_relays()
        self.relays = self._watch.__enter__()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._runner = threading.Thread(target=self._run, daemon=True)
        self._reader.start()
        self._runner.start()
        return self

    def _run(self) -> None:
        try:
            self.outcome = relay_stdio(
                self.argv, self.in_r, self.out_w, self.directory, **self.options
            )
        except BaseException as error:  # noqa: BLE001
            self.error = error
        finally:
            self._returned.set()

    def _read(self) -> None:
        while True:
            # The reader never blocks inside a read, so `stop_reading` can close the read end
            # from this thread, and the proxy then sees that nobody reads.
            if not select.select([self.out_r], [], [], 0.02)[0]:
                if self._leave.is_set():
                    self._shut("out_r")
                    return
                continue
            try:
                chunk = os.read(self.out_r, 65536)
            except OSError:
                chunk = b""
            with self._arrived:
                if not chunk:
                    self._eof = True
                else:
                    self._received += chunk
                self._arrived.notify_all()
            if not chunk:
                return

    def __exit__(self, kind, value, trace) -> None:
        try:
            if not self._finished and kind is None:
                self.finish()
        finally:
            try:
                self._cleanup()
            finally:
                self._watch.__exit__(None, None, None)

    def _cleanup(self) -> None:
        kill_pid_file(self.pid_file)
        self.close()
        self._returned.wait(WAIT)
        self._shut("out_w")
        self._shut("in_r")
        self._reader.join(WAIT)
        self._shut("out_r")
        if self._previous is None:
            os.environ.pop("PROXY_PID_FILE", None)
        else:
            os.environ["PROXY_PID_FILE"] = self._previous

    def _shut(self, name: str) -> None:
        """Close one end of the pipes, once."""
        descriptor = self._open.pop(name, None)
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass

    # The client

    def send(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            view = view[os.write(self.in_w, view) :]

    def read_line(self, timeout: float = WAIT) -> bytes:
        """The next line of the client's stream, newline included; bounded."""
        with self._arrived:
            found = self._arrived.wait_for(
                lambda: b"\n" in self._received[self._taken :] or self._eof, timeout
            )
            assert found, "timed out waiting for a line from the proxy"
            end = self._received.find(b"\n", self._taken)
            assert end >= 0, "the proxy's output ended without another line"
            taken = bytes(self._received[self._taken : end + 1])
            self._taken = end + 1
            return taken

    @property
    def out(self) -> bytes:
        """Everything the client has received."""
        with self._arrived:
            return bytes(self._received)

    @property
    def upstream(self) -> bytes:
        """Everything the upstream has received."""
        return self.log.read_bytes() if self.log.exists() else b""

    def close(self) -> None:
        """The client closes its input."""
        self._shut("in_w")

    def stop_reading(self) -> None:
        """The client closes its end of the proxy's output, with whatever is unread in it."""
        self._leave.set()
        self._reader.join(WAIT)
        assert not self._reader.is_alive()

    # Steps that say what they expect

    def passes(self, data: bytes, answer: bytes) -> None:
        """A line that is forwarded as it is and answered by the upstream with `answer`."""
        self.send(data)
        self.forwarded.append(data)
        self.shown.append(answer)
        assert self.read_line() == answer

    def passes_rewritten(self, data: bytes, rewritten: bytes, answer: bytes) -> None:
        """A confirming call: the upstream gets `rewritten` in its place and answers it."""
        self.send(data)
        self.forwarded.append(rewritten)
        self.shown.append(answer)
        assert self.read_line() == answer

    def works(self, request_id: object) -> None:
        """A ping goes through and its answer comes back: the relay is alive in both
        directions, and everything sent before has been decided."""
        self.passes(line(ping(request_id)), stub_line(request_id, "ping"))

    def refused(self, data: bytes, request_id: object, cause: str) -> None:
        """A line the client gets the fixed refusal for."""
        self.send(data)
        expected = refusal_line(request_id, cause, json.loads(data)["method"])
        self.shown.append(expected)
        assert self.read_line() == expected

    def held(self, data: bytes, request_id: object) -> str:
        """A line the client gets a held answer for; the token of it."""
        self.send(data)
        answer = self.read_line()
        self.shown.append(answer)
        return held_token(answer, request_id)

    def dropped(self, data: bytes) -> None:
        """A line that goes nowhere; the next step shows that nothing came of it."""
        self.send(data)

    # Ending

    def finish(self, code: int = 0, compare_out: bool = True) -> Outcome:
        """End the session as a client does, and compare what both sides received."""
        self._finished = True
        self.close()
        assert self._returned.wait(WAIT), "the relay did not return"
        assert self.error is None, f"the relay raised {type(self.error).__name__}"
        self._shut("out_w")
        self._reader.join(WAIT)
        assert not self._reader.is_alive()
        wait_until(
            lambda: (
                not any(
                    thread.name in ("vetlayer-proxy-in", "vetlayer-proxy-out") and thread.is_alive()
                    for thread in threading.enumerate()
                )
            ),
            what="the proxy's threads to end",
        )
        if self.has_child:
            self.pid = read_pid(self.pid_file)
            assert_dead(self.pid)
            assert len(self.relays) == (0 if self.options["guard"] is None else 1)
        for relay in self.relays:
            assert_nothing_held(relay)
        assert self.outcome is not None
        assert self.outcome.code == code
        assert self.upstream == b"".join(self.forwarded)
        if compare_out:
            assert self.out == b"".join(self.shown)
        return self.outcome


def recorded(session: Session) -> list[dict]:
    """The events of a finished session, without the `guard` event. It is checked here: a
    session with guarded tools has one, right after `session_start` and with their names, and
    any other session has none."""
    (path,) = (session.directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    guard = session.options["guard"]
    names = [] if guard is None else sorted(guard.tools)  # type: ignore[attr-defined]
    found = [(place, event) for place, event in enumerate(events) if event["kind"] == "guard"]
    assert [(place, event["tools"]) for place, event in found] == ([(1, names)] if names else [])
    return [event for event in events if event["kind"] != "guard"]
