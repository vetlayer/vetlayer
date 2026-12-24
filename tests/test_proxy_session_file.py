"""What the proxy hands the real recorder, read back from the session file."""

import json
import stat
import threading
import time
from functools import partial
from pathlib import Path

import pytest
from proxy_support import WAIT, argv_for, drive_full, run_proxy, upstream_command

from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import Timings, relay_stdio
from vetlayer.record import Allowlist

FAST = Timings(grace=0.3, kill_after=0.3, drain=0.5, recorder=2.0)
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


@pytest.mark.parametrize("later_client_chunk", [True, False])
def test_chunks_dropped_from_a_full_queue_stop_pairing_for_their_sender(
    tmp_path, monkeypatch, later_client_chunk
):
    monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 3)
    directory = tmp_path / "d"
    relay = stdio._Relay(argv_for("echo"), 0, 1, directory, FAST)
    relay.recorder = stdio._make_recorder(directory, allowlist=ALLOWLIST)
    relay.worker = threading.Thread(target=relay._work, daemon=True)
    relay._record("server", TOOLS_RESULT.encode() + b"\n")
    relay._record("client", TOOLS_LIST)
    relay._record("client", call("list_products"))
    relay._record("client", call("get_customer"))  # the queue is full: dropped
    relay.worker.start()
    deadline = time.monotonic() + WAIT
    while not relay.queue.empty() and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)
    relay._record("server", ANSWER.encode() + b"\n")
    if later_client_chunk:
        relay._record("client", b'{"jsonrpc":"2.0","method":"notifications/x"}\n')
    relay._finish_recording()
    assert PLANTED.encode() not in session_bytes(directory)
    end = events(directory)[-1]
    assert end["pairing_stopped"]["client"]["cause"] == "lost"
    assert end["lost"]["client"] == 1


# The note


def test_the_upstream_closing_its_stdin_is_noted_once_in_order(tmp_path):
    first = b'{"jsonrpc":"2.0","method":"notifications/first"}\n'
    after_close = b"\n" * (2 * 1024 * 1024)
    driven = drive_full(
        relay_stdio,
        argv_for("closes"),
        [first, after_close],
        tmp_path / "d",
        FAST,
        gate_after=b"notifications/before",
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
