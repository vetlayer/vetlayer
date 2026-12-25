"""`sessions.client`, `client_version` and `protocol` come from the first event of the session
that carries them, whatever its method, and only through the index's own format checks."""

import pytest
from index_sessions import FIRST_LIST, OK, table
from recording import Session
from test_index_hostile import plant

from vetlayer.index import reindex

META = {
    "io.modelcontextprotocol/clientInfo": {"name": "wire-client", "version": "1.0"},
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
SERVER_META = {"io.modelcontextprotocol/serverInfo": {"name": "wire-server", "version": "3"}}


def sessions(tmp_path):
    return table(tmp_path / "index.db", "sessions")


def identity(tmp_path):
    [row] = sessions(tmp_path)
    return row["client"], row["client_version"], row["protocol"]


def default_mode_session(tmp_path) -> Session:
    """What the SDK client in its default mode and a server that stamps `serverInfo` make."""
    session = Session(tmp_path)
    request_id = next(session.ids)
    session.client(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "server/discover",
            "params": {"_meta": META},
        }
    )
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"supportedVersions": ["2026-07-28"], "_meta": SERVER_META},
        }
    )
    request_id = next(session.ids)
    session.client(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/list",
            "params": {"_meta": META},
        }
    )
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": FIRST_LIST, "_meta": SERVER_META},
        }
    )
    call = session.call("search_tickets", {"status": "open"}, _meta=META)
    session.result(call, OK)
    session.close()
    return session


def test_a_default_mode_session_gives_its_client_and_protocol(tmp_path):
    default_mode_session(tmp_path)
    reindex(tmp_path)
    assert identity(tmp_path) == ("wire-client", "1.0", "2026-07-28")


def request(seq, method, **fields):
    return {
        "t": f"2026-03-04T05:06:07.{seq:03d}Z",
        "session": "s_hand",
        "seq": seq,
        "kind": "request",
        "from": "client",
        "method": method,
        "id": seq,
        **fields,
    }


def hand_written(tmp_path, *events):
    start = {
        "t": "2026-03-04T05:06:07.000Z",
        "session": "s_hand",
        "seq": 0,
        "kind": "session_start",
        "v": 1,
        "vetlayer": "0.1.0",
        "transport": "stdio",
    }
    plant(tmp_path, "s_hand.jsonl", [start, *events])
    reindex(tmp_path)
    return identity(tmp_path)


GOOD = {"name": "hand-client", "version": "7"}


@pytest.mark.parametrize("method", ["server/discover", "tools/list", "tools/call", "x/other"])
def test_the_first_event_that_carries_identity_is_read_whatever_its_method(tmp_path, method):
    fields = {"tool": "search_tickets"} if method == "tools/call" else {}
    event = request(1, method, client=GOOD, protocol="2025-06-18", **fields)
    assert hand_written(tmp_path, event) == ("hand-client", "7", "2025-06-18")


def test_the_first_carrier_wins_over_a_later_initialize(tmp_path):
    first = request(1, "tools/list", client=GOOD, protocol="2026-07-28")
    later = request(2, "initialize", client={"name": "late", "version": "1"}, protocol="2024-11-05")
    assert hand_written(tmp_path, first, later) == ("hand-client", "7", "2026-07-28")


def test_the_first_initialize_wins_over_a_later_carrier(tmp_path):
    first = request(1, "initialize", client=GOOD, protocol="2026-07-28")
    later = request(2, "tools/list", client={"name": "late", "version": "1"}, protocol="2024-11-05")
    assert hand_written(tmp_path, first, later) == ("hand-client", "7", "2026-07-28")


def test_events_without_identity_are_passed_over(tmp_path):
    plain = request(1, "tools/list")
    carrier = request(2, "tools/list", client=GOOD, protocol="2026-07-28")
    assert hand_written(tmp_path, plain, carrier) == ("hand-client", "7", "2026-07-28")


def test_a_carrier_with_only_a_protocol_gives_only_that(tmp_path):
    assert hand_written(tmp_path, request(1, "tools/list", protocol="2026-07-28")) == (
        None,
        None,
        "2026-07-28",
    )


def test_a_server_request_or_a_response_does_not_give_the_client(tmp_path):
    from_server = dict(
        request(1, "tools/list", client=GOOD, protocol="2026-07-28"), **{"from": "server"}
    )
    answer = {
        "t": "2026-03-04T05:06:07.002Z",
        "session": "s_hand",
        "seq": 2,
        "kind": "response",
        "from": "server",
        "id": 1,
        "ok": True,
        "client": GOOD,
        "protocol": "2026-07-28",
    }
    assert hand_written(tmp_path, from_server, answer) == (None, None, None)


HOSTILE_CLIENTS = [
    {"name": "<redacted:9>", "version": "<redacted:9>"},
    {"name": "x" * 201, "version": "y" * 1000},
    {"name": 5, "version": True},
    {"name": ["a"], "version": {"b": 1}},
    {"name": "bad\x1b[2Jname", "version": "bad\nversion"},
    {"name": None, "version": None},
    {"name": "a\ud800b", "version": "ok"},
    "not a dict",
    ["name", "version"],
    None,
    5,
]


@pytest.mark.parametrize("client", HOSTILE_CLIENTS, ids=range(len(HOSTILE_CLIENTS)))
def test_a_hostile_identity_is_stored_only_through_the_format_checks(tmp_path, client):
    event = request(1, "tools/list", client=client, protocol="2026-07-28")
    name, version, protocol = hand_written(tmp_path, event)
    for value in (name, version):
        assert value is None or (isinstance(value, str) and len(value) <= 200)
        assert value is None or not value.startswith("<redacted")
    assert protocol == "2026-07-28"


@pytest.mark.parametrize("protocol", ["<redacted:3>", "other", 5, True, ["x"], {"a": 1}, None])
def test_an_unusable_protocol_is_not_stored(tmp_path, protocol):
    event = request(1, "tools/list", client=GOOD, protocol=protocol)
    assert hand_written(tmp_path, event) == ("hand-client", "7", None)


def test_the_server_answer_to_initialize_still_gives_the_protocol(tmp_path):
    asked = request(1, "initialize", client=GOOD, protocol="2025-06-18")
    answered = {
        "t": "2026-03-04T05:06:07.002Z",
        "session": "s_hand",
        "seq": 2,
        "kind": "response",
        "from": "server",
        "id": 1,
        "method": "initialize",
        "ok": True,
        "protocol": "2025-11-25",
    }
    assert hand_written(tmp_path, asked, answered) == ("hand-client", "7", "2025-11-25")


@pytest.mark.parametrize("answer", ["2025-11-25\n", "<redacted:3>", "a\x1b[2J", "a" * 300, "other"])
def test_an_unusable_answered_protocol_falls_back_to_the_offer(tmp_path, answer):
    asked = request(1, "initialize", client=GOOD, protocol="2025-06-18")
    answered = {
        "t": "2026-03-04T05:06:07.002Z",
        "session": "s_hand",
        "seq": 2,
        "kind": "response",
        "from": "server",
        "id": 1,
        "method": "initialize",
        "ok": True,
        "protocol": answer,
    }
    assert hand_written(tmp_path, asked, answered) == ("hand-client", "7", "2025-06-18")


def test_an_initialize_after_a_carrier_still_has_its_answer_read(tmp_path):
    carrier = request(1, "tools/list", client=GOOD, protocol="2026-07-28")
    asked = request(2, "initialize")
    answered = {
        "t": "2026-03-04T05:06:07.003Z",
        "session": "s_hand",
        "seq": 3,
        "kind": "response",
        "from": "server",
        "id": 2,
        "method": "initialize",
        "ok": True,
        "protocol": "2025-11-25",
    }
    assert hand_written(tmp_path, carrier, asked, answered) == ("hand-client", "7", "2025-11-25")


def test_a_call_line_the_index_skips_gives_no_identity(tmp_path):
    event = request(1, "tools/call", client=GOOD, protocol="2026-07-28")  # no tool: skipped
    assert hand_written(tmp_path, event) == (None, None, None)
    assert reindex(tmp_path).lines_skipped == 1


def test_a_skipped_call_line_does_not_use_up_the_identity(tmp_path):
    bad = request(1, "tools/call", client={"name": "bad", "version": "1"}, protocol="2024-11-05")
    good = request(2, "tools/list", client=GOOD, protocol="2026-07-28")
    assert hand_written(tmp_path, bad, good) == ("hand-client", "7", "2026-07-28")


@pytest.mark.parametrize(
    "name", ["\x1b[2J", "a\x1b[2J", "bad\u202ename", "a\u0000", "\u00e9", "a\n"]
)
def test_a_name_with_characters_the_recorder_cannot_write_is_not_stored(tmp_path, name):
    event = request(1, "tools/list", client={"name": name, "version": name}, protocol="2025-06-18")
    assert hand_written(tmp_path, event) == (None, None, "2025-06-18")


@pytest.mark.parametrize("name", ["a" * 64, "A b.c_d/e+f(g)-h", "0x"])
def test_a_name_the_recorder_can_write_is_stored(tmp_path, name):
    event = request(1, "tools/list", client={"name": name, "version": name})
    assert hand_written(tmp_path, event)[:2] == (name, name)


@pytest.mark.parametrize("name", ["a" * 65, " a", "-a", "a" * 200])
def test_a_name_the_recorder_would_not_write_is_not_stored(tmp_path, name):
    event = request(1, "tools/list", client={"name": name, "version": name})
    assert hand_written(tmp_path, event)[:2] == (None, None)


def corpus() -> list[str]:
    from test_record_property import PIECES

    texts = ["", "a", "a" * 63, "a" * 64, "a" * 65, "a b", "a  b", " a", "a ", "-a", "9a", "_a"]
    texts += list(PIECES)
    for code in list(range(0x20)) + list(range(0x7F, 0x2FF)) + [0x2028, 0x202E, 0xFEFF, 0xFF21]:
        texts += [chr(code), "a" + chr(code), chr(code) + "a", "a" + chr(code) + "b"]
    texts += [chr(code) for code in range(0x20, 0x7F)]
    texts += ["a" + chr(code) for code in range(0x20, 0x7F)]
    return texts


def test_the_index_accepts_exactly_the_names_the_recorder_door_can_write():
    import vetlayer.index as index_module
    from vetlayer.record import _identity

    for text in corpus():
        written = _identity(text)
        door_keeps = written == text
        assert (index_module._name_label(text) == text) == door_keeps, repr(text)
    assert index_module._name_label(_identity(5)) is None
    assert index_module._name_label(None) is None
    assert index_module._name_label(["a"]) is None


PROTOCOLS = [
    "2026-07-28",
    "2025-6-18",
    "1",
    "1.2",
    "1.2.3",
    "1.2.3.4",
    "12345",
    "12345.1",
    "2025-06-18\n",
    "\u0662\u0660\u0662\u0665-06-18",
    "latest",
    "other",
    "",
    " 1",
    "1 ",
    "1.",
    ".1",
    "2025-06-18x",
    "<redacted:3>",
    "a" * 300,
]


def test_the_index_accepts_exactly_the_protocols_the_recorder_can_write():
    import vetlayer.index as index_module
    from vetlayer.record import _protocol

    for text in PROTOCOLS + corpus():
        written = _protocol(text)
        kept = written == text and text != "other"
        assert (index_module._protocol_label(text) == text) == kept, repr(text)
    for value in (None, 5, True, ["1"], {"a": 1}):
        assert index_module._protocol_label(value) is None
