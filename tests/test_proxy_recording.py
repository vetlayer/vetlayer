"""The recording worker: ordering after drops, counts, and when the recorder may be called."""

import json
import threading
import time
from pathlib import Path

from proxy_support import argv_for, drive_full, wait_until

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import Timings, relay_stdio

FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=0.5)
# The worker's bound is reached only on a failure, so a slow worker still finishes its queue.
UNHURRIED = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=60.0)


class FakeRecorder:
    """A recorder that notes every call and whether it was entered twice at once."""

    instances: list["FakeRecorder"] = []
    delay = 0.0
    block: threading.Event | None = None
    raises = False

    def __init__(self, directory, *, salt, allowlist, max_file_bytes=0):
        self.messages: list[tuple[str, object]] = []
        self.closes: list[str] = []
        self.inside = False
        self.reentered = False
        self.calls_after_close = 0
        self.threads: set[str] = set()
        FakeRecorder.instances.append(self)

    def _enter(self) -> None:
        self.threads.add(threading.current_thread().name)
        if self.inside:
            self.reentered = True
        self.inside = True

    def message(self, sender, message) -> None:
        if self.closes:
            self.calls_after_close += 1
        self._enter()
        try:
            self.messages.append((sender, message))
            if FakeRecorder.block is not None:
                FakeRecorder.block.wait(60)
            if FakeRecorder.delay:
                time.sleep(FakeRecorder.delay)
            if FakeRecorder.raises:
                raise RuntimeError("recorder failure")
        finally:
            self.inside = False

    def lost(self, side, count=1) -> None:
        self._enter()
        self.messages.append((side, "LOST"))
        self.inside = False

    def note(self, what) -> None:
        self._enter()
        self.messages.append(("note", what))
        self.inside = False

    def close(self, reason="close") -> None:
        self._enter()
        self.closes.append(reason)
        self.inside = False


def fake(monkeypatch) -> None:
    FakeRecorder.instances = []
    FakeRecorder.delay = 0.0
    FakeRecorder.block = None
    FakeRecorder.raises = False
    monkeypatch.setattr(stdio, "Recorder", FakeRecorder)


def line(number: int) -> bytes:
    body = {"jsonrpc": "2.0", "method": "ping", "params": {"n": number}}
    return json.dumps(body).encode() + b"\n"


def drive(data: bytes, directory: Path, timings: Timings = FAST, **options):
    return drive_full(relay_stdio, argv_for("echo"), data, directory, timings, **options)


def test_a_chunk_queued_before_a_drop_is_not_resynced_and_the_next_is_joined_to_nothing(
    tmp_path, monkeypatch
):
    fake(monkeypatch)
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 2)
    relay = stdio._Relay(argv_for("echo"), 0, 1, tmp_path, UNHURRIED)
    recorder = FakeRecorder(tmp_path, salt=b"", allowlist=None, max_file_bytes=0)
    relay.recorder = recorder
    relay.worker = threading.Thread(target=relay._work, daemon=True)
    one = b'{"jsonrpc":"2.0","method":"a"}\n{"jsonrpc":"2.0","met'
    two = b'hod":"b"}\n{"jsonrpc":"2.0","method":"c"}\n'
    three = b'{"jsonrpc":"2.0","method":"d"}\n{"jsonrpc":"2.0","me'
    four = b'thod":"e"}\n{"jsonrpc":"2.0","method":"f"}\n'
    relay._record("client", one)
    relay._record("client", two)
    relay._record("client", three)  # the queue holds two chunks: this one is dropped
    relay.worker.start()
    wait_until(lambda: len(recorder.messages) >= 4, what="the lost line and a, b and c")
    relay._record("client", four)
    relay._finish_recording()
    methods = [m["method"] if isinstance(m, dict) else m for _, m in recorder.messages]
    assert methods == ["LOST", "a", "b", "c", "f"]
    assert relay.lines_not_recorded() == 2  # d and e


def test_every_line_is_recorded_or_counted_as_dropped(tmp_path, monkeypatch):
    fake(monkeypatch)
    FakeRecorder.delay = 0.001
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 3)
    lines = 12000
    data = b"".join(line(n) for n in range(lines))
    driven = drive_full(
        relay_stdio,
        argv_for("echo"),
        data,
        tmp_path / "d",
        UNHURRIED,
    )
    recorder = FakeRecorder.instances[0]
    assert driven.out == data
    lost = [m for _, m in recorder.messages if m == "LOST"]
    messages = [m for _, m in recorder.messages if m != "LOST"]
    assert lost  # chunks really were dropped from the full queue
    assert all(isinstance(m, dict) for m in messages), [m for m in messages if type(m) is not dict]
    assert len(messages) + driven.outcome.dropped == 2 * lines  # both directions
    assert not recorder.reentered


def test_a_splitter_that_fails_is_resynced_and_reported_lost(tmp_path, monkeypatch):
    fake(monkeypatch)
    real_feed = stdio.LineSplitter.feed
    calls = []

    def failing_once(self, data):
        calls.append(data)
        if len(calls) == 2:
            raise RuntimeError("splitter failure")
        return real_feed(self, data)

    monkeypatch.setattr(stdio.LineSplitter, "feed", failing_once)
    relay = stdio._Relay(argv_for("echo"), 0, 1, tmp_path, FAST)
    recorder = relay.recorder = FakeRecorder(tmp_path, salt=b"", allowlist=None)
    relay.worker = threading.Thread(target=relay._work, daemon=True)
    relay._record("client", b'{"jsonrpc":"2.0","met')  # a partial line, held by the splitter
    relay._record("client", b'hod":"b"}\n{"jsonrpc":"2.0","method":"c"}\n')  # feed fails
    relay._record("client", b'{"jsonrpc":"2.0","method":"d"}\n')
    relay.worker.start()
    relay._finish_recording()
    shown = [m["method"] if isinstance(m, dict) else m for _, m in recorder.messages]
    assert shown == ["LOST", "d"]


def test_the_recorder_is_only_called_from_the_worker(tmp_path, monkeypatch):
    fake(monkeypatch)
    gate = tmp_path / "go"
    monkeypatch.setenv("PROXY_GATE_FILE", str(gate))
    first = b'{"jsonrpc":"2.0","method":"notifications/first"}\n'
    drive_full(
        relay_stdio,
        argv_for("closes"),
        [first, b"\n" * (2 * 1024 * 1024)],
        tmp_path / "d",
        UNHURRIED,
        gate_after=b"notifications/before",
        on_write_failed=gate.touch,
    )
    recorder = FakeRecorder.instances[0]
    assert ("note", "upstream_stdin_closed") in recorder.messages
    assert recorder.closes == ["close"]
    assert recorder.threads == {"vetlayer-proxy-recorder"}


def test_nothing_is_dropped_when_the_recorder_keeps_up(tmp_path, monkeypatch):
    fake(monkeypatch)
    data = b"".join(line(n) for n in range(300))
    driven = drive(data, tmp_path / "d", UNHURRIED)
    recorder = FakeRecorder.instances[0]
    assert len(recorder.messages) == 600
    assert driven.outcome.dropped == 0
    assert recorder.closes == ["close"]


def test_lines_still_queued_at_the_end_are_counted(tmp_path, monkeypatch):
    fake(monkeypatch)
    FakeRecorder.delay = 0.05
    data = b"".join(line(n) for n in range(200))
    driven = drive(data, tmp_path / "d")
    recorder = FakeRecorder.instances[0]
    assert driven.out == data
    assert len(recorder.messages) < 400
    assert len(recorder.messages) + driven.outcome.dropped == 400


def wait_for_worker() -> None:
    for thread in threading.enumerate():
        if thread.name == "vetlayer-proxy-recorder":
            thread.join(10)
            assert not thread.is_alive()


def test_a_blocked_recorder_is_abandoned_unclosed_and_never_called_again(tmp_path, monkeypatch):
    fake(monkeypatch)
    FakeRecorder.block = release = threading.Event()
    data = b"".join(line(n) for n in range(50))
    try:
        driven = drive(data, tmp_path / "d")
        recorder = FakeRecorder.instances[0]
        calls = len(recorder.messages)
        assert driven.out == data
        assert driven.outcome.code == 0
        assert recorder.closes == []
        assert calls == 1
    finally:
        release.set()
    wait_for_worker()
    assert len(recorder.messages) == calls
    assert recorder.closes == []
    assert not recorder.reentered


def test_a_slow_recorder_is_not_closed_while_it_is_inside_a_message(tmp_path, monkeypatch):
    fake(monkeypatch)
    FakeRecorder.delay = 1.0
    data = b"".join(line(n) for n in range(20))
    driven = drive(data, tmp_path / "d")
    recorder = FakeRecorder.instances[0]
    assert driven.out == data
    wait_for_worker()
    assert not recorder.reentered
    assert recorder.calls_after_close == 0
    assert len(recorder.closes) <= 1
    # The worker has ended, so it can make no further call.


def test_a_raising_recorder_is_closed_once_and_every_line_is_counted(tmp_path, monkeypatch):
    fake(monkeypatch)
    FakeRecorder.raises = True
    data = b"".join(line(n) for n in range(100))
    driven = drive(data, tmp_path / "d", UNHURRIED)
    recorder = FakeRecorder.instances[0]
    assert driven.out == data
    assert recorder.closes == ["close"]
    assert len(recorder.messages) + driven.outcome.dropped == 200
    assert driven.outcome.failures == len(recorder.messages)
    assert recorder.calls_after_close == 0
    assert not recorder.reentered
