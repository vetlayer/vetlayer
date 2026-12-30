"""The file, its modes, the order and shape of events, pairing, and the argument hash."""

import inspect
import json
import os
import re
import stat
import sys

import pytest
from recording import SALT, START, Session

from vetlayer import __version__
from vetlayer.record import Allowlist, Recorder, load_salt

POSIX = sys.platform != "win32"
ULID = re.compile(r"s_[0-9A-HJKMNP-TV-Z]{26}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path)


def test_the_file_is_named_for_the_session(tmp_path):
    session = Session(tmp_path / "vl")
    recorder = session.recorder
    assert ULID.fullmatch(recorder.session_id)
    assert recorder.path == tmp_path / "vl" / "sessions" / f"{recorder.session_id}.jsonl"
    assert recorder.path.is_file()


def test_the_ulid_carries_the_millisecond_time_then_random_bits(tmp_path):
    first, second = Session(tmp_path), Session(tmp_path)
    for session in (first, second):
        digits = session.recorder.session_id[2:12]
        milliseconds = 0
        for digit in digits:
            milliseconds = milliseconds * 32 + CROCKFORD.index(digit)
        assert milliseconds == int(session.clock.now.timestamp() * 1000) or (
            milliseconds == int(START.timestamp() * 1000) + 1
        )
    assert first.recorder.session_id != second.recorder.session_id


@pytest.mark.skipif(not POSIX, reason="POSIX modes")
def test_directory_and_file_modes(tmp_path):
    session = Session(tmp_path / ".vetlayer")
    mode = lambda path: stat.S_IMODE(os.stat(path).st_mode)  # noqa: E731
    assert mode(tmp_path / ".vetlayer") == 0o700
    assert mode(tmp_path / ".vetlayer" / "sessions") == 0o700
    assert mode(session.recorder.path) == 0o600


def test_every_line_is_one_json_event_with_the_common_keys_first(session):
    session.list_tools()
    session.call("get_bike", {"bike_id": "b"})
    session.close()
    raw = session.raw()
    assert raw.endswith(b"\n") and all(byte < 0x80 for byte in raw)
    lines = raw.decode("ascii").split("\n")[:-1]
    for line in lines:
        assert " " not in line.replace('"', "").split(":")[0]
        event = json.loads(line)
        assert list(event)[:4] == ["t", "session", "seq", "kind"]
        assert event["session"] == session.recorder.session_id
    assert ", " not in lines[0] and '": ' not in lines[0]


def test_seq_is_gapless_and_time_does_not_go_back(session):
    session.list_tools()
    session.call("get_bike", {})
    session.close()
    events = session.events()
    assert [event["seq"] for event in events] == list(range(len(events)))
    stamps = [event["t"] for event in events]
    assert all(STAMP.fullmatch(stamp) for stamp in stamps)
    assert stamps == sorted(stamps)


def test_time_is_clamped_when_the_clock_steps_back(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.clock.now = START.replace(year=2000)
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    stamps = [event["t"] for event in session.events()]
    assert stamps == sorted(stamps)


def test_a_naive_clock_is_taken_as_utc(tmp_path):
    from datetime import datetime

    recorder = Recorder(tmp_path, salt=SALT, clock=lambda: datetime(2026, 1, 2, 3, 4, 5, 6000))
    recorder.close()
    first = json.loads(recorder.path.read_text().splitlines()[0])
    assert first["t"] == "2026-01-02T03:04:05.006Z"


def test_session_start_and_end(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    session.server({"jsonrpc": "2.0", "id": 5, "method": "ping"})
    session.close("timeout")
    first, *_, last = session.events()
    assert first["kind"] == "session_start" and first["seq"] == 0
    assert first["v"] == 1 and first["vetlayer"] == __version__ and first["transport"] == "stdio"
    assert last["kind"] == "session_end"
    assert {k: last[k] for k in ("reason", "requests", "responses", "dropped")} == {
        "reason": "timeout",
        "requests": 2,
        "responses": 1,
        "dropped": 0,
    }


def test_the_reason_is_one_of_three(session):
    session.close("because")  # type: ignore[arg-type]
    assert session.last()["reason"] == "error"


def test_close_is_idempotent_and_later_messages_are_dropped(session):
    session.close()
    session.close("error")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    events = session.events()
    assert [e["kind"] for e in events] == ["session_start", "session_end"]
    assert session.recorder.dropped == 1


def test_a_notification_has_only_sender_and_method(session):
    session.client({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {"a": 1}})
    event = session.of_kind("notification")[0]
    assert event == {
        "t": event["t"],
        "session": event["session"],
        "seq": 1,
        "kind": "notification",
        "from": "client",
        "method": "notifications/initialized",
    }


MALFORMED = [
    None,
    5,
    "text",
    [],
    {},
    {"id": 1, "method": "ping"},
    {"jsonrpc": "1.0", "id": 1, "method": "ping"},
    {"jsonrpc": "2.0"},
    {"jsonrpc": "2.0", "id": 1},
    {"jsonrpc": "2.0", "method": 5},
    {"jsonrpc": "2.0", "method": None, "id": 3},
]


@pytest.mark.parametrize("message", MALFORMED)
def test_malformed_messages_are_other_with_no_content(session, message):
    session.client(message)
    event = session.last()
    assert event["kind"] == "other"
    assert set(event) == {"t", "session", "seq", "kind", "from"}
    assert event["from"] == "client"


def test_a_batch_is_recorded_item_by_item(session):
    session.client(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            "junk",
            [{"jsonrpc": "2.0", "id": 2, "method": "ping"}],
        ]
    )
    assert [e["kind"] for e in session.events()[1:]] == [
        "request",
        "notification",
        "other",
        "other",
    ]


def test_a_batch_is_capped(session):
    session.client([{"jsonrpc": "2.0", "method": "ping"}] * 1500)
    assert len(session.of_kind("notification")) == 1000
    assert session.recorder.dropped == 500


# Pairing


def test_ms_comes_from_the_monotonic_clock(session):
    session.mono.value = 10.0
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.mono.value = 10.2504
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    response = session.of_kind("response")[0]
    assert response["ms"] == 250
    assert response["method"] == "ping" and response["from"] == "server"


def test_a_response_with_no_known_request_has_no_method_tool_or_ms(session):
    session.list_tools()
    session.server({"jsonrpc": "2.0", "id": 99, "result": {"content": [], "isError": True}})
    event = session.of_kind("response")[-1]
    assert "method" not in event and "tool" not in event and "ms" not in event
    assert event["ok"] is True
    assert "content" not in event


def test_a_second_response_to_the_same_request_is_unpaired(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    first, second = session.of_kind("response")
    assert "method" in first and "method" not in second


def test_server_to_client_requests_pair_with_the_clients_response(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "method": "sampling/createMessage", "params": {}})
    session.mono.value += 0.01
    session.client({"jsonrpc": "2.0", "id": 1, "result": {"content": {"text": "secret"}}})
    requests = session.of_kind("request")
    assert [(r["from"], r["method"]) for r in requests] == [
        ("client", "ping"),
        ("server", "sampling/createMessage"),
    ]
    response = session.of_kind("response")[0]
    assert response["from"] == "client" and response["method"] == "sampling/createMessage"
    assert "tool" not in response and "content" not in response
    assert b"secret" not in session.raw()
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    assert session.of_kind("response")[1]["method"] == "ping"


def test_only_the_client_can_make_a_tool_call(session):
    session.list_tools()
    session.server(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "get_bike", "arguments": {"bike_id": "x"}},
        }
    )
    event = session.of_kind("request")[-1]
    assert set(event) == {"t", "session", "seq", "kind", "from", "method", "id"}


def test_the_pending_limit_is_ten_thousand_and_beyond_it_pairing_stops(session):
    for number in range(10_000):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 5, "result": {}})
    for number in range(10_000, 10_002):
        session.client({"jsonrpc": "2.0", "id": number, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 6, "result": {}})
    first, last = session.of_kind("response")
    assert first["method"] == "ping" and "method" not in last and last["unpaired"] == "gap"


def test_bytes_is_the_compact_utf8_size_of_the_result_or_error(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {"a": "é", "b": [1, 2]}})
    session.client({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 2, "error": {"code": 1, "message": "m"}})
    first, second = session.of_kind("response")
    assert first["bytes"] == len('{"a":"é","b":[1,2]}'.encode())
    assert second["bytes"] == len('{"code":1,"message":"m"}')


# The argument hash


def test_args_hash_is_sixteen_hex_and_ignores_key_order(session):
    session.list_tools()
    session.call("search_tickets", {"query": "q", "status": "open"})
    session.call("search_tickets", {"status": "open", "query": "q"})
    session.call("search_tickets", {"status": "open", "query": "other"})
    a, b, c = [e["args_hash"] for e in session.of_kind("request")[-3:]]
    assert re.fullmatch(r"[0-9a-f]{16}", a)
    assert a == b != c


def test_args_hash_covers_undeclared_keys_and_values_that_are_redacted(session):
    session.list_tools()
    session.call("search_tickets", {"query": "one", "extra": 1})
    session.call("search_tickets", {"query": "one", "extra": 2})
    a, b = [e["args_hash"] for e in session.of_kind("request")[-2:]]
    assert a != b


def test_args_hash_differs_across_salts(tmp_path):
    hashes = []
    for salt in (SALT, bytes(reversed(SALT))):
        session = Session(tmp_path, salt=salt)
        session.list_tools()
        session.call("search_tickets", {"query": "q"})
        hashes.append(session.of_kind("request")[-1]["args_hash"])
    assert hashes[0] != hashes[1]


def test_args_hash_is_absent_for_other_requests(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"a": 1}})
    session.client({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    session.server({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "x"}})
    assert all("args_hash" not in e for e in session.of_kind("request"))


def test_the_salt_is_never_written(tmp_path):
    salt = load_salt(tmp_path / "vl")
    session = Session(tmp_path / "vl", salt=salt)
    session.list_tools()
    session.call("search_tickets", {"query": "q"})
    session.close()
    raw = session.raw()
    assert salt not in raw and salt.hex().encode() not in raw
    assert salt.hex()[:16].encode() not in raw


@pytest.mark.parametrize("salt", [b"", b"short", bytes(15), "a" * 32, None, bytearray(32)])
def test_a_short_or_wrong_salt_is_refused(tmp_path, salt):
    with pytest.raises(ValueError):
        Recorder(tmp_path, salt=salt)  # type: ignore[arg-type]
    assert not list((tmp_path / "sessions").glob("*")) if (tmp_path / "sessions").exists() else True


def test_the_api_has_no_parameter_for_headers_tokens_or_commands():
    names = set(inspect.signature(Recorder).parameters)
    assert names == {
        "directory",
        "salt",
        "allowlist",
        "clock",
        "monotonic",
        "max_file_bytes",
        "transport",
        "token_param",
        "guarded_tools",
        "shared",
        "room",
    }
    assert set(inspect.signature(Recorder.message).parameters) == {
        "self",
        "sender",
        "message",
        "guard",
        "cause",
        "lose_word",
        "exchange",
        "whole",
    }
    assert set(inspect.signature(Recorder.lost).parameters) == {
        "self",
        "side",
        "exchange",
        "guard",
        "cause",
        "count",
    }
    assert set(inspect.signature(Recorder.finish).parameters) == {"self", "exchange"}
    assert set(inspect.signature(Recorder.note).parameters) == {"self", "what", "stopped", "missed"}
    assert set(inspect.signature(Recorder.close).parameters) == {
        "self",
        "reason",
        "guard_passed_on",
    }


def test_default_allowlist_is_empty(tmp_path):
    assert Recorder(tmp_path, salt=SALT)._allowlist == Allowlist.empty()


# The format, pinned


def test_the_example_tool_call_session_matches_its_fixture(tmp_path):
    from pathlib import Path

    session = Session(tmp_path, Allowlist.parse(["search_tickets:args.status", "*:error.message"]))
    session.list_tools()
    session.mono.value = 50.0
    request_id = session.call("search_tickets", {"query": "brake noise", "status": "open"})
    session.mono.value = 50.123
    session.result(
        request_id,
        {"content": [{"type": "text", "text": "2 tickets"}], "structuredContent": {"total": 2}},
    )
    session.close()
    lines = session.raw().decode().splitlines()[3:6]
    text = "\n".join(lines).replace(session.recorder.session_id, "s_EXAMPLE") + "\n"
    expected = Path(__file__).parent / "fixtures" / "record" / "tool_call_session.jsonl"
    assert text == expected.read_text()
