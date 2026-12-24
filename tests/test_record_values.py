"""What a kept value, id, protocol version, error code or identity may look like."""

import pytest
from recording import Session

from vetlayer.record import Allowlist


def allow(tmp_path, *entries):
    return Session(tmp_path, Allowlist.parse(list(entries)))


@pytest.fixture
def session_(tmp_path):
    return Session(tmp_path)


def test_an_allowlisted_error_message_that_is_an_array_is_a_marker(tmp_path):
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    message = [["SECRET" + str(i) + "x" * 240] for i in range(199)]
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": message}})
    session.close()
    assert b"SECRET" not in session.raw()
    assert session.of_kind("response")[-1]["error"]["message"] == "<redacted:array:199>"


def test_an_allowlisted_argument_keeps_one_scalar_not_an_array_of_them(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools()
    session.call("search_tickets", {"status": ["SECRET-" + "a" * 249] * 198})
    session.close()
    assert b"SECRET" not in session.raw()


def test_an_array_of_strings_at_the_leaf_is_one_marker_not_strings(tmp_path):
    session = allow(tmp_path, "*:args.ids")
    session.list_tools()
    session.call("search_tickets", {"ids": ["a", "b"]})
    assert session.of_kind("request")[-1]["args"] == {"ids": "<redacted:array:2>"}


def test_a_scalar_inside_an_array_is_never_kept(tmp_path):
    session = allow(tmp_path, "*:args.items", "*:args.items.sku")
    session.list_tools()
    session.call("search_tickets", {"items": ["SECRET", {"sku": "B-1"}, ["SECRET2"]]})
    session.close()
    assert b"SECRET" not in session.raw()
    args = session.of_kind("request")[-1]["args"]
    assert args == {"items": ["<redacted:6>", {"sku": "B-1"}, ["<redacted:7>"]]}


LONG_DIGITS = "1" * 64


PROTOCOLS = [
    ("2025-06-18", "2025-06-18"),
    ("1", "1"),
    ("1.2", "1.2"),
    ("1.2.3", "1.2.3"),
    ("9999.9999.9999", "9999.9999.9999"),
    ("12345", "other"),
    ("1.12345", "other"),
    ("1.2.3.4", "other"),
    (LONG_DIGITS, "other"),
    (LONG_DIGITS + ".1", "other"),
    ("20250-06-18", "other"),
    ("2025-06-180", "other"),
    ("2025-06-18.1", "other"),
]


@pytest.mark.parametrize(("sent", "written"), PROTOCOLS)
def test_protocol_shape_is_exact_and_short(session_, sent, written):
    session_.client(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": sent}}
    )
    session_.server({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": sent}})
    assert session_.of_kind("request")[-1]["protocol"] == written
    assert session_.of_kind("response")[-1]["protocol"] == written
    assert LONG_DIGITS.encode() not in session_.raw()


ID_CASES = [
    (0, 0),
    (1, 1),
    (2**31 - 1, 2**31 - 1),
    (2**31, "#0"),
    (2**53 - 1, "#0"),
    (-1, "#0"),
    (-(2**31), "#0"),
    (True, "#0"),
    (False, "#0"),
    (1.0, "#0"),
    ("1", "#0"),
    (None, "#0"),
    ([1], "#0"),
    ({"a": 1}, "#0"),
]


@pytest.mark.parametrize(("sent", "written"), ID_CASES)
def test_ids_are_small_non_negative_integers_or_numbered(session_, sent, written):
    session_.client({"jsonrpc": "2.0", "id": sent, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": sent, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": sent, "result": {}})
    session_.client({"jsonrpc": "2.0", "id": sent, "result": {}})
    session_.server({"jsonrpc": "2.0", "id": sent, "error": {"code": 1}})
    ids = [e["id"] for e in session_.events() if "id" in e]
    assert ids == [written] * 5
    assert all(type(i) is type(written) for i in ids)


ERROR_CODES = [
    (0, 0),
    (-32602, -32602),
    (100000, 100000),
    (-100000, -100000),
    (100001, "<redacted:number>"),
    (-100001, "<redacted:number>"),
    (2**60, "<redacted:number>"),
    (1.5, "<redacted:number>"),
    (True, "<redacted:bool>"),
    ("7", "<redacted:1>"),
    (None, "<redacted:null>"),
    ([1], "<redacted:array:1>"),
    ({"a": 1}, "<redacted:object:1>"),
]


@pytest.mark.parametrize(("code", "written"), ERROR_CODES)
def test_error_code_door(session_, code, written):
    session_.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session_.server({"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": "m"}})
    assert session_.of_kind("response")[-1]["error"]["code"] == written
    assert type(session_.of_kind("response")[-1]["error"]["code"]) is type(written)


MARKER_LOOKALIKES = ["<redacted:5>", "<redacted", "<redacted:key> and more", "<unlisted>"]


@pytest.mark.parametrize("text", MARKER_LOOKALIKES)
def test_a_kept_string_never_looks_like_a_marker(tmp_path, text):
    session = allow(tmp_path, "*:args.status", "*:error.message")
    session.list_tools()
    session.call("search_tickets", {"status": text})
    args = session.of_kind("request")[-1]["args"]
    session.client({"jsonrpc": "2.0", "id": 90, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 90, "error": {"code": 1, "message": text}})
    assert args == {"status": f"<redacted:{len(text)}>"}
    assert session.of_kind("response")[-1]["error"]["message"] == f"<redacted:{len(text)}>"


def test_a_string_that_only_contains_a_marker_is_kept(tmp_path):
    session = allow(tmp_path, "*:args.status")
    session.list_tools()
    session.call("search_tickets", {"status": "x <redacted:5>"})
    assert session.of_kind("request")[-1]["args"] == {"status": "x <redacted:5>"}


@pytest.mark.parametrize("name", ["<redacted:5>", "<unlisted>", "<x", "a>"])
def test_an_identity_never_looks_like_a_marker(session_, name):
    session_.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": name, "version": name}},
        }
    )
    assert session_.of_kind("request")[-1]["client"] == {
        "name": f"<redacted:{len(name)}>",
        "version": f"<redacted:{len(name)}>",
    }


def test_an_oversized_error_event_is_shrunk_not_dropped(tmp_path, monkeypatch):
    import vetlayer.record as record

    monkeypatch.setattr(record, "MAX_LINE_BYTES", 400)
    session = allow(tmp_path, "*:error.message")
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "m" * 256}})
    response = session.of_kind("response")[-1]
    assert response["error"] == "<redacted:too-large>"
    assert response["ok"] is False and response["id"] == 1
