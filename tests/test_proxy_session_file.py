"""What the proxy hands the real recorder, read back from the session file."""

import json
import os
import stat
import sys
import threading
import time
from functools import partial
from pathlib import Path

import pytest
from proxy_support import (
    WAIT,
    argv_for,
    drive_full,
    kill_pid_file,
    run_proxy,
    upstream_command,
    wait_until,
)

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import Timings, relay_stdio
from vetlayer.record import Allowlist, Recorder, load_salt

GATED = Path(__file__).resolve().parent / "fixtures" / "proxy" / "gated.py"
FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=2.0)
# The worker's bound is reached only on a failure, so a slow worker still finishes its queue.
UNHURRIED = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=60.0)
PLANTED = "zq-planted-value-31"
BANNER = "ZQBANNERWORD"
INVALID = "ZQINVALIDWORD"
DUPLICATE = "ZQDUPLICATEWORD"

TOOLS_LIST = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
TOOLS_RESULT = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "tools": [
                {"name": name, "inputSchema": {"type": "object", "properties": {}}}
                for name in ("list_products", "get_customer")
            ]
        },
    }
)
ANSWER = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 5,
        "result": {
            "structuredContent": {"name": PLANTED},
            "content": [{"type": "text", "text": "x"}],
        },
    }
)


def call(name: str, request_id: str = "5", pad: int = 0, extra: str = "") -> bytes:
    arguments = json.dumps({"pad": "p" * pad})
    return (
        f'{{"jsonrpc":"2.0","id":{request_id}{extra},"method":"tools/call",'
        f'"params":{{"name":"{name}","arguments":{arguments}}}}}\n'
    ).encode()


def events(directory: Path) -> list[dict]:
    (path,) = (directory / "sessions").glob("*.jsonl")
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def session_bytes(directory: Path) -> bytes:
    (path,) = (directory / "sessions").glob("*.jsonl")
    return path.read_bytes()


ALLOWLIST = Allowlist.parse(["list_products:result.name"])


def canned_session(monkeypatch, tmp_path: Path, lines: list[bytes], answers: list[str]):
    canned = tmp_path / "canned.json"
    canned.write_text(json.dumps(answers))
    monkeypatch.setenv("PROXY_CANNED", str(canned))
    return drive_full(
        partial(relay_stdio, allowlist=ALLOWLIST),
        argv_for("canned"),
        lines,
        tmp_path / "d",
        FAST,
        gate_after=b'"tools"',  # the client calls only after the server listed its tools
    )


# What the command hands the relay


def test_the_file_cap_the_relay_is_given_ends_the_session_file_there(tmp_path):
    data = b'{"jsonrpc":"2.0","method":"notifications/x"}\n' * 200
    drive_full(
        partial(relay_stdio, max_file_bytes=3000), argv_for("echo"), data, tmp_path / "d", FAST
    )
    (path,) = (tmp_path / "d" / "sessions").glob("*.jsonl")
    assert path.stat().st_size <= 3000
    found = events(tmp_path / "d")
    assert [e["kind"] for e in found[-2:]] == ["truncated", "session_end"]
    assert found[-1]["dropped"] > 0


# Lines that are not plain


def test_lines_that_are_not_plain_are_relayed_exactly_and_recorded_as_nothing_of_theirs(
    tmp_path,
):
    data = (
        b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        + f"\xff {INVALID}\n".encode("latin-1")
        + f'{{"jsonrpc":"2.0","id":2,"id":3,"method":"{DUPLICATE}"}}\n'.encode()
        + f"Server started {BANNER}\n".encode()
        + b"\n"
        + b'{"jsonrpc":"2.0","id":7,"method":"ping"}\r\n'
    )
    driven = drive_full(relay_stdio, argv_for("echo"), data, tmp_path / "d", FAST)
    assert driven.out == data
    found = events(tmp_path / "d")
    others = [e for e in found if e["kind"] == "other"]
    assert len(others) == 6  # three lines, each seen from both sides
    for event in others:
        assert set(event) == {"t", "session", "seq", "kind", "from"}
    assert {e["from"] for e in others} == {"client", "server"}
    requests = [e for e in found if e["kind"] == "request"]
    assert [(e["from"], e["id"]) for e in requests].count(("client", 7)) == 1
    assert [(e["from"], e["id"]) for e in requests].count(("server", 7)) == 1
    raw = session_bytes(tmp_path / "d")
    for word in (INVALID, DUPLICATE, BANNER):
        assert word.encode() not in raw
    end = found[-1]
    assert end["pairing_stopped"]["client"]["cause"] == "parse"
    assert end["pairing_stopped"]["server"]["cause"] == "parse"


def test_a_last_line_without_a_newline_is_a_line(tmp_path):
    data = b'{"jsonrpc":"2.0","id":9,"method":"ping"}'
    drive_full(relay_stdio, argv_for("echo"), data, tmp_path / "d", FAST)
    kinds = [e["kind"] for e in events(tmp_path / "d")]
    assert kinds.count("request") == 2


# Pairing, end to end


def lines_of(*parts: bytes) -> list[bytes]:
    return list(parts)


def test_control_a_plain_session_pairs_and_the_allowlisted_value_is_written(tmp_path, monkeypatch):
    canned_session(
        monkeypatch,
        tmp_path,
        [TOOLS_LIST, call("list_products")],
        [TOOLS_RESULT, ANSWER],
    )
    assert PLANTED.encode() in session_bytes(tmp_path / "d")


def test_a_line_over_the_cap_stops_pairing_for_its_sender(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 3000)
    driven = canned_session(
        monkeypatch,
        tmp_path,
        [TOOLS_LIST, call("list_products"), call("get_customer", pad=5000)],
        [TOOLS_RESULT, "", ANSWER],
    )
    assert driven.out.count(PLANTED.encode()) == 1  # relayed untouched
    assert PLANTED.encode() not in session_bytes(tmp_path / "d")
    end = events(tmp_path / "d")[-1]
    assert end["pairing_stopped"]["client"]["cause"] == "lost"


def test_a_duplicate_id_key_stops_pairing_for_its_sender(tmp_path, monkeypatch):
    canned_session(
        monkeypatch,
        tmp_path,
        [TOOLS_LIST, call("list_products"), call("get_customer", extra=',"id":6')],
        [TOOLS_RESULT, "", ANSWER],
    )
    assert PLANTED.encode() not in session_bytes(tmp_path / "d")
    end = events(tmp_path / "d")[-1]
    assert end["pairing_stopped"]["client"]["cause"] == "parse"


def wait_for_events(directory: Path, count: int) -> None:
    """Wait until the session file holds `count` lines, so the worker has handled its queue."""

    def written() -> bool:
        files = list((directory / "sessions").glob("*.jsonl"))
        return bool(files) and len(files[0].read_bytes().splitlines()) >= count

    wait_until(written, what=f"{count} events in the session file")


def manual_relay(directory: Path, monkeypatch, queue_chunks: int) -> "stdio._Relay":
    """A relay with a real, allowlisting recorder and a worker that is not started yet."""
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", queue_chunks)
    relay = stdio._Relay(argv_for("echo"), 0, 1, directory, FAST)
    relay.recorder = stdio._make_recorder(directory, allowlist=ALLOWLIST)
    relay.worker = threading.Thread(target=relay._work, daemon=True)
    return relay


@pytest.mark.parametrize("later_client_chunk", [True, False])
def test_chunks_dropped_from_a_full_queue_stop_pairing_for_their_sender(
    tmp_path, monkeypatch, later_client_chunk
):
    directory = tmp_path / "d"
    relay = manual_relay(directory, monkeypatch, 3)
    relay._record("client", TOOLS_LIST)
    relay._record("server", TOOLS_RESULT.encode() + b"\n")
    relay._record("client", call("list_products"))
    relay._record("client", call("get_customer"))  # the queue is full: dropped
    relay.worker.start()
    wait_for_events(directory, 5)  # start, tools/list, its response, the tools event, the call
    relay._record("server", ANSWER.encode() + b"\n")
    if later_client_chunk:
        relay._record("client", b'{"jsonrpc":"2.0","method":"notifications/x"}\n')
    relay._finish_recording()
    assert PLANTED.encode() not in session_bytes(directory)
    end = events(directory)[-1]
    assert end["pairing_stopped"]["client"]["cause"] == "lost"
    assert end["lost"]["client"] == 1


def test_a_drop_reaches_the_recorder_before_a_later_line_of_the_other_side(tmp_path, monkeypatch):
    """A dropped request is lost before the answer the server gives to what it received."""
    directory = tmp_path / "d"
    relay = manual_relay(directory, monkeypatch, 3)
    relay._record("client", TOOLS_LIST)
    relay._record("server", TOOLS_RESULT.encode() + b"\n")
    relay._record("client", call("list_products"))
    relay._record("client", call("get_customer"))  # id 5 again, dropped
    relay.worker.start()
    wait_for_events(directory, 5)
    relay._record("server", ANSWER.encode() + b"\n")
    relay._finish_recording()
    shown = [(e["kind"], e.get("from"), e.get("reason")) for e in events(directory)]
    assert shown.index(("other", "client", "lost")) < [e[0] for e in shown].index("response", 4)
    assert PLANTED.encode() not in session_bytes(directory)


def test_a_partial_line_cut_by_a_drop_at_the_end_is_not_handed_over_as_a_line(
    tmp_path, monkeypatch
):
    directory = tmp_path / "d"
    relay = manual_relay(directory, monkeypatch, 1)
    relay._record("client", b'{"jsonrpc":"2.0","method":"notifications/a"}')  # queued
    relay._record("client", b',"x":1}\n')  # the queue is full: dropped
    relay.worker.start()
    relay._finish_recording()
    shown = [(e["kind"], e.get("from"), e.get("reason")) for e in events(directory)][1:-1]
    assert shown == [("other", "client", "lost")]


class Gated(Recorder):
    """A recorder whose `message` can be held, to make the relay's queue fill."""

    hold = threading.Event()
    release = threading.Event()
    entered = threading.Event()
    count = 0

    def message(self, sender, message):
        if Gated.hold.is_set():
            Gated.entered.set()
            Gated.release.wait(WAIT)
        super().message(sender, message)
        Gated.count += 1


HARMLESS = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 5,
        "result": {"structuredContent": {"name": "harmless-name"}, "content": []},
    }
)


NOTIFICATION = b'{"jsonrpc":"2.0","method":"notifications/progress"}\n'


class HoldingServerLines(Recorder):
    """A recorder that holds each server line until the test gives it a permit."""

    hold = False
    permits = threading.Semaphore(0)
    entered = 0
    count = 0

    def message(self, sender, message):
        if HoldingServerLines.hold and sender == "server":
            HoldingServerLines.entered += 1
            HoldingServerLines.permits.acquire(timeout=WAIT)
        super().message(sender, message)
        HoldingServerLines.count += 1


def test_a_drop_is_reported_before_a_later_line_of_the_other_side_alone(tmp_path, monkeypatch):
    """After a client drop the worker sees only server items: `lost(client)` comes first."""
    holding = HoldingServerLines
    holding.hold, holding.permits, holding.entered, holding.count = (
        False,
        threading.Semaphore(0),
        0,
        0,
    )
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 1)
    directory = tmp_path / "d"
    relay = stdio._Relay(argv_for("echo"), 0, 1, directory, FAST)
    relay.recorder = holding(
        directory,
        salt=load_salt(directory),
        allowlist=Allowlist.parse(["list_products:result.name"]),
    )
    relay.worker = threading.Thread(target=relay._work, daemon=True)
    relay.worker.start()
    try:
        relay._record("client", TOOLS_LIST)
        wait_until(lambda: holding.count == 1, what="the tools request")
        relay._record("server", TOOLS_RESULT.encode() + b"\n")
        wait_until(lambda: holding.count == 2, what="the tools result")
        relay._record("client", call("list_products"))  # id 5, pending
        wait_until(lambda: holding.count == 3, what="the call")
        holding.hold = True
        relay._record("server", NOTIFICATION)
        wait_until(lambda: holding.entered == 1, what="the worker inside the first line")
        relay._record("server", NOTIFICATION)  # takes the one slot
        relay._record("client", call("get_customer"))  # id 5 again: dropped
        assert relay.drops["client"] == 1
        holding.permits.release()
        wait_until(lambda: holding.entered == 2, what="the worker inside the second line")
        relay._record("server", ANSWER.encode() + b"\n")  # the answer to the dropped call
        assert relay.drops["server"] == 0
    finally:
        holding.hold = False
        for _ in range(3):
            holding.permits.release()
    relay._finish_recording()
    assert PLANTED.encode() not in session_bytes(directory)
    shown = [(e["kind"], e.get("from"), e.get("reason")) for e in events(directory)]
    assert ("other", "client", "lost") in shown


def test_a_reused_id_after_two_drops_never_takes_the_wrong_answer(tmp_path, monkeypatch):
    """The answer to a dropped `list_products` call, then a legal reuse of id 5, both dropped."""
    Gated.hold, Gated.release, Gated.entered, Gated.count = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
        0,
    )
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 1)
    monkeypatch.setattr(
        stdio,
        "_make_recorder",
        lambda d, allowlist, max_file_bytes: Gated(
            d, salt=load_salt(d), allowlist=allowlist, max_file_bytes=max_file_bytes
        ),
    )
    gates = tmp_path / "gates"
    gates.mkdir()
    for index in (0, 1, 2):
        (gates / f"go-{index}").touch()
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps([TOOLS_RESULT, "", HARMLESS, ANSWER]))
    pid_file = tmp_path / "up.pid"
    monkeypatch.setenv("PROXY_PID_FILE", str(pid_file))
    directory = tmp_path / "d"
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    received: list[bytes] = []
    result: dict = {}

    def read_out() -> None:
        while chunk := os.read(out_r, 65536):
            received.append(chunk)

    def relay() -> None:
        result["outcome"] = relay_stdio(
            [sys.executable, str(GATED), str(answers), str(gates)],
            in_r,
            out_w,
            directory,
            timings=FAST,
            allowlist=ALLOWLIST,
        )

    threads = [
        threading.Thread(target=read_out, daemon=True),
        threading.Thread(target=relay, daemon=True),
    ]
    for thread in threads:
        thread.start()

    def out() -> bytes:
        return b"".join(received)

    try:
        os.write(in_w, TOOLS_LIST)
        wait_until(lambda: b'"tools"' in out(), what="the tools result")
        wait_until(lambda: Gated.count == 2, what="the tools result recorded")
        Gated.hold.set()
        os.write(in_w, b'{"jsonrpc":"2.0","method":"notifications/filler"}\n')
        assert Gated.entered.wait(WAIT)  # the worker is inside `message`
        os.write(in_w, call("list_products"))  # takes the one queue slot
        wait_until(lambda: b"harmless-name" in out(), what="the answer that is dropped")
        os.write(in_w, call("get_customer"))  # id 5 again, legal: dropped
        wait_until(lambda: (gates / "read-3").exists(), what="the upstream to read it")
        Gated.hold.clear()
        Gated.release.set()
        wait_until(lambda: Gated.count == 4, what="the filler and the call recorded")
        (gates / "go-3").touch()
        wait_until(lambda: PLANTED.encode() in out(), what="the answer relayed")
        os.close(in_w)
        threads[1].join(WAIT)
    finally:
        kill_pid_file(pid_file, "gated.py")
    os.close(out_w)
    threads[0].join(WAIT)
    os.close(out_r)
    os.close(in_r)
    assert out().count(PLANTED.encode()) == 1  # relayed untouched
    assert PLANTED.encode() not in session_bytes(directory)


def each_write_waits_for_the_peers_answer(monkeypatch) -> None:
    """After a chunk is written, wait (bounded) until the other side has queued a chunk.

    The bytes are out, so the peer can answer before the write returns: a chunk queued only
    after its write would be recorded after the answer to it.
    """
    queued: list[str] = []
    real_record = stdio._Relay._record
    real_write, real_to_child = stdio._write_all, stdio._Relay._to_child

    def spy(self, sender, data):
        queued.append(sender)
        return real_record(self, sender, data)

    def then_wait(write):
        def write_then_wait(*args):
            name = threading.current_thread().name
            other = {"vetlayer-proxy-in": "server", "vetlayer-proxy-out": "client"}.get(name)
            before = queued.count(other) if other else 0
            result = write(*args)
            if other:
                deadline = time.monotonic() + 1.0
                while queued.count(other) == before and time.monotonic() < deadline:
                    time.sleep(0.005)
            return result

        return write_then_wait

    monkeypatch.setattr(stdio._Relay, "_record", spy)
    monkeypatch.setattr(stdio, "_write_all", then_wait(real_write))
    monkeypatch.setattr(stdio._Relay, "_to_child", then_wait(real_to_child))


def test_a_response_is_never_recorded_before_its_request(tmp_path, monkeypatch):
    each_write_waits_for_the_peers_answer(monkeypatch)
    canned_session(monkeypatch, tmp_path, [TOOLS_LIST], [TOOLS_RESULT])
    kinds = [(e["kind"], e.get("from")) for e in events(tmp_path / "d")][1:-1]
    assert kinds == [("request", "client"), ("response", "server"), ("tools", None)]


def test_a_request_of_the_server_is_recorded_before_the_clients_answer(tmp_path, monkeypatch):
    each_write_waits_for_the_peers_answer(monkeypatch)
    ask = '{"jsonrpc":"2.0","id":3,"method":"ping"}'
    answers = tmp_path / "canned.json"
    answers.write_text(json.dumps([ask]))
    monkeypatch.setenv("PROXY_CANNED", str(answers))
    start = b'{"jsonrpc":"2.0","method":"notifications/start"}\n'
    reply = b'{"jsonrpc":"2.0","id":3,"result":{}}\n'
    drive_full(
        relay_stdio,
        argv_for("canned"),
        [start, reply],
        tmp_path / "d",
        FAST,
        gate_after=b'"ping"',
    )
    kinds = [(e["kind"], e.get("from")) for e in events(tmp_path / "d")][1:-1]
    assert kinds == [("notification", "client"), ("request", "server"), ("response", "client")]


def test_a_carriage_return_inside_a_line_does_not_split_it(tmp_path):
    data = b'{"jsonrpc":"2.0","method":"a"}\r{"jsonrpc":"2.0","method":"b"}\n'
    driven = drive_full(relay_stdio, argv_for("echo"), data, tmp_path / "d", FAST)
    assert driven.out == data
    kinds = [(e["kind"], e.get("from")) for e in events(tmp_path / "d")][1:-1]
    assert kinds == [("other", "client"), ("other", "server")]


# The note


def test_the_upstream_closing_its_stdin_is_noted_once_in_order(tmp_path, monkeypatch):
    first = b'{"jsonrpc":"2.0","method":"notifications/first"}\n'
    after_close = b"\n" * (2 * 1024 * 1024)
    gate = tmp_path / "go"
    monkeypatch.setenv("PROXY_GATE_FILE", str(gate))
    driven = drive_full(
        relay_stdio,
        argv_for("closes"),
        [first, after_close],
        tmp_path / "d",
        UNHURRIED,
        gate_after=b"notifications/before",
        on_write_failed=gate.touch,  # the note is queued before the client's write fails
    )
    assert b"notifications/after" in driven.out
    shown = [
        (e["kind"], e.get("from"), e.get("what"))
        for e in events(tmp_path / "d")
        if e["kind"] not in ("session_start", "session_end")
    ]
    assert shown == [
        ("notification", "client", None),
        ("notification", "server", None),
        ("note", None, "upstream_stdin_closed"),
        ("notification", "server", None),
    ]


# Modes of what the command writes


def test_the_session_directory_and_files_are_private(tmp_path):
    directory = tmp_path / "rec"
    done = run_proxy(upstream_command("echo"), directory, b'{"jsonrpc":"2.0","method":"x"}\n')
    assert done.returncode == 0
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "sessions").stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / "salt").stat().st_mode) == 0o600
    (path,) = (directory / "sessions").glob("*.jsonl")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_note_is_written_once_even_when_the_queue_is_full(tmp_path, monkeypatch):
    directory = tmp_path / "d"
    relay = manual_relay(directory, monkeypatch, 1)
    relay._record("client", TOOLS_LIST)  # takes the one slot
    relay._note_upstream_stdin_closed()  # the queue is full
    relay.worker.start()
    relay._finish_recording()
    notes = [e for e in events(directory) if e["kind"] == "note"]
    assert [e["what"] for e in notes] == ["upstream_stdin_closed"]
