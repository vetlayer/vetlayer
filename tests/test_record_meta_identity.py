"""Identity read from `_meta`: the way a client that opens with `server/discover` and a server
that answers it say who they are.

On the wire every request of such a client carries `io.modelcontextprotocol/clientInfo`,
`io.modelcontextprotocol/protocolVersion` and `io.modelcontextprotocol/clientCapabilities` in
`params._meta`, and every successful answer carries `io.modelcontextprotocol/serverInfo` in
`result._meta`. The recorder reads the name and version through the identity door and the
protocol through the protocol door, from the first carrier of each side, and nothing else.
Every refusal and every look-alike is tested before the happy path.
"""

import json
import random
import re
import tempfile
from pathlib import Path

import pytest
from recording import Session
from test_record_property import PIECES

CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
PROTOCOL = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = "io.modelcontextprotocol/serverInfo"
IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/+()-]*")

CLIENT = {"name": "wire-client", "version": "1.0"}
OTHER_CLIENT = {"name": "other-client", "version": "2.0"}
SERVER = {"name": "wire-server", "version": "3.0"}
OTHER_SERVER = {"name": "other-server", "version": "4.0"}


class Dict(dict):
    pass


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path)


def carrier(info=CLIENT, protocol="2026-07-28"):
    return {CLIENT_INFO: dict(info), PROTOCOL: protocol, CAPABILITIES: {}}


def ask(session, method="tools/list", meta=None, request_id=None, **params):
    """A client request whose `params` carry `meta` (when given); returns its id."""
    request_id = next(session.ids) if request_id is None else request_id
    body = dict(params)
    if meta is not None:
        body["_meta"] = meta
    session.client({"jsonrpc": "2.0", "id": request_id, "method": method, "params": body})
    return request_id


def answer(session, request_id, meta=None, **result):
    if meta is not None:
        result["_meta"] = meta
    session.server({"jsonrpc": "2.0", "id": request_id, "result": result})


def requests(session):
    return session.of_kind("request")


def responses(session):
    return session.of_kind("response")


def stopped(session):
    session.close()
    return session.last()["pairing_stopped"]


# --- Point 4: look-alikes and odd shapes, before anything is read ---

CLIENT_AMBIGUOUS = {
    "meta look-alike beside meta": {"_meta": carrier(), "_META": carrier(OTHER_CLIENT)},
    "meta look-alike with a space": {"_meta": carrier(), "_meta ": {}},
    "meta look-alike only": {"_Meta": carrier()},
    "meta fullwidth": {"\uff3fmeta": carrier()},
    "meta null": {"_meta": None},
    "meta list": {"_meta": [carrier()]},
    "meta string": {"_meta": "x"},
    "meta number": {"_meta": 5},
    "meta bool": {"_meta": True},
    "info key look-alike": {"_meta": {**carrier(), CLIENT_INFO.lower(): dict(OTHER_CLIENT)}},
    "info key with a space": {"_meta": {**carrier(), CLIENT_INFO + " ": dict(OTHER_CLIENT)}},
    "info key look-alone": {"_meta": {CLIENT_INFO.upper(): dict(CLIENT)}},
    "protocol key look-alike": {"_meta": {**carrier(), PROTOCOL.upper(): "2024-11-05"}},
    "info null": {"_meta": {CLIENT_INFO: None, PROTOCOL: "2026-07-28"}},
    "info list": {"_meta": {CLIENT_INFO: [CLIENT], PROTOCOL: "2026-07-28"}},
    "info string": {"_meta": {CLIENT_INFO: "x", PROTOCOL: "2026-07-28"}},
    "info number": {"_meta": {CLIENT_INFO: 5}},
    "name look-alike": {"_meta": {CLIENT_INFO: {**CLIENT, "Name": "evil"}}},
    "version look-alike": {"_meta": {CLIENT_INFO: {**CLIENT, "VERSION": "9"}}},
    "name with a dash": {"_meta": {CLIENT_INFO: {"na-me": "evil", "version": "1"}}},
    "name fullwidth": {"_meta": {CLIENT_INFO: {"name": "a", "\uff4eame": "b"}}},
    "name look-alike only": {"_meta": {CLIENT_INFO: {"Name": "evil", "version": "1"}}},
}


@pytest.mark.parametrize("params", CLIENT_AMBIGUOUS.values(), ids=CLIENT_AMBIGUOUS.keys())
def test_an_ambiguous_client_carrier_reads_nothing_and_closes_the_identity(session, params):
    first = ask(session, **params)
    event = requests(session)[-1]
    assert "client" not in event
    assert "protocol" not in event
    answer(session, first, tools=[])
    ask(session, meta=carrier(OTHER_CLIENT, "2024-11-05"))
    later = requests(session)[-1]
    assert "client" not in later
    assert "protocol" not in later
    assert b"other-client" not in session.raw()
    assert b"2024-11-05" not in session.raw()


@pytest.mark.parametrize("params", CLIENT_AMBIGUOUS.values(), ids=CLIENT_AMBIGUOUS.keys())
def test_an_ambiguous_client_carrier_does_not_stop_pairing(session, params):
    first = ask(session, **params)
    answer(session, first, tools=[])
    response = responses(session)[-1]
    assert response["method"] == "tools/list"
    assert "unpaired" not in response
    assert stopped(session) == {"client": None, "server": None}


@pytest.mark.parametrize("params", CLIENT_AMBIGUOUS.values(), ids=CLIENT_AMBIGUOUS.keys())
def test_an_ambiguous_client_carrier_closes_the_identity_against_initialize(session, params):
    ask(session, **params)
    ask(
        session,
        "initialize",
        clientInfo=dict(OTHER_CLIENT),
        protocolVersion="2024-11-05",
        capabilities={"roots": {}},
    )
    event = requests(session)[-1]
    assert event["method"] == "initialize"
    assert "client" not in event
    assert "protocol" not in event
    assert event["capabilities"] == ["roots"]
    assert b"other-client" not in session.raw()


def test_a_meta_that_is_no_carrier_is_not_a_carrier_and_the_next_one_can_be(session):
    ask(session, meta={})
    ask(session, meta={CAPABILITIES: {}, "progressToken": "t"})
    ask(session, meta={"x": {"clientInfo": CLIENT}})
    ask(session)
    ask(session, meta=carrier())
    events = requests(session)
    assert all("client" not in event for event in events[:4])
    assert events[4]["client"] == CLIENT


@pytest.mark.parametrize("params", [None, [], "x", 5])
def test_params_that_are_not_an_object_are_no_carrier(session, params):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params})
    ask(session, meta=carrier())
    assert requests(session)[-1]["client"] == CLIENT


def test_a_tools_call_with_a_meta_look_alike_stays_not_plain(session):
    session.list_tools()
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "get_bike", "_META": carrier()},
        }
    )
    assert session.events()[-1]["kind"] == "other"
    assert stopped(session)["client"]["cause"] == "lookalike"
    assert b"wire-client" not in session.raw()


def test_a_tools_call_may_carry_meta_and_name_and_arguments(session):
    session.list_tools()
    request_id = ask(
        session,
        "tools/call",
        meta=carrier(),
        name="get_bike",
        arguments={"bike_id": "b1"},
    )
    event = requests(session)[-1]
    assert event["tool"] == "get_bike"
    assert event["client"] == CLIENT
    assert event["protocol"] == "2026-07-28"
    answer(session, request_id, content=[], isError=False)
    assert responses(session)[-1]["method"] == "tools/call"
    assert stopped(session) == {"client": None, "server": None}


SERVER_AMBIGUOUS = {
    "meta look-alike beside meta": {"_meta": {SERVER_INFO: SERVER}, "_META": {}},
    "meta look-alike only": {"_Meta": {SERVER_INFO: SERVER}},
    "meta null": {"_meta": None},
    "meta list": {"_meta": [SERVER]},
    "meta string": {"_meta": "x"},
    "meta number": {"_meta": 7},
    "info key look-alike": {"_meta": {SERVER_INFO: SERVER, SERVER_INFO.lower(): OTHER_SERVER}},
    "info key look-alone": {"_meta": {SERVER_INFO + " ": SERVER}},
    "info null": {"_meta": {SERVER_INFO: None}},
    "info list": {"_meta": {SERVER_INFO: [SERVER]}},
    "info string": {"_meta": {SERVER_INFO: "x"}},
    "name look-alike": {"_meta": {SERVER_INFO: {**SERVER, "NAME": "evil"}}},
    "version look-alike": {"_meta": {SERVER_INFO: {**SERVER, "Version": "9"}}},
    "name look-alike only": {"_meta": {SERVER_INFO: {"na_me": "x", "Name": "evil"}}},
}


@pytest.mark.parametrize("result", SERVER_AMBIGUOUS.values(), ids=SERVER_AMBIGUOUS.keys())
def test_an_ambiguous_server_carrier_reads_nothing_and_closes_the_identity(session, result):
    first = ask(session)
    answer(session, first, tools=[], **result)
    assert "server" not in responses(session)[-1]
    second = ask(session)
    answer(session, second, {SERVER_INFO: dict(OTHER_SERVER)}, tools=[])
    assert "server" not in responses(session)[-1]
    third = ask(session, "initialize")
    answer(session, third, serverInfo=dict(OTHER_SERVER), protocolVersion="2024-11-05")
    assert "server" not in responses(session)[-1]
    assert "protocol" not in responses(session)[-1]
    assert b"other-server" not in session.raw()


@pytest.mark.parametrize("result", SERVER_AMBIGUOUS.values(), ids=SERVER_AMBIGUOUS.keys())
def test_an_ambiguous_server_carrier_does_not_stop_pairing(session, result):
    first = ask(session)
    answer(session, first, tools=[], **result)
    response = responses(session)[-1]
    assert response["method"] == "tools/list"
    assert "unpaired" not in response
    assert len(session.of_kind("tools")) == 1
    assert stopped(session) == {"client": None, "server": None}


def test_a_server_meta_on_a_tool_result_does_not_collide_with_the_result_look_alike_rule(
    session,
):
    session.list_tools()
    ok = session.call("get_bike", {"bike_id": "b1"})
    answer(session, ok, {SERVER_INFO: SERVER}, content=[], isError=False)
    assert responses(session)[-1]["server"] == SERVER
    bad = session.call("get_bike", {"bike_id": "b2"})
    answer(session, bad, {SERVER_INFO: OTHER_SERVER}, Content=[])
    last = responses(session)[-1]
    assert last["unpaired"] == "ambiguous"
    assert "server" not in last
    assert b"other-server" not in session.raw()


def test_a_server_that_sends_a_non_object_result_is_no_carrier(session):
    first = ask(session)
    answer(session, first)
    session.server({"jsonrpc": "2.0", "id": first, "result": None})
    second = ask(session)
    session.server({"jsonrpc": "2.0", "id": second, "result": [{"_meta": {SERVER_INFO: SERVER}}]})
    third = ask(session)
    answer(session, third, {SERVER_INFO: SERVER})
    assert "server" not in responses(session)[1]
    assert responses(session)[-1]["server"] == SERVER


# --- Point 2: only a paired response gives the server's identity ---


def test_an_unpaired_response_never_gives_identity(session):
    answer(session, 77, {SERVER_INFO: OTHER_SERVER})  # unknown id
    assert responses(session)[-1]["unpaired"] == "unknown"
    assert "server" not in responses(session)[-1]
    twin = ask(session, request_id=5)
    ask(session, request_id=5)
    answer(session, twin, {SERVER_INFO: OTHER_SERVER}, tools=[])  # two outstanding on one id
    assert responses(session)[-1]["unpaired"] == "ambiguous"
    answer(session, 5, {SERVER_INFO: OTHER_SERVER}, tools=[])
    session.server({"jsonrpc": "2.0", "id": 1.5, "result": {"_meta": {SERVER_INFO: OTHER_SERVER}}})
    assert all("server" not in event for event in responses(session))
    assert b"other-server" not in session.raw()
    # Unpaired answers do not close the identity: a paired one can still give it.
    fresh = ask(session)
    answer(session, fresh, {SERVER_INFO: SERVER}, tools=[])
    assert responses(session)[-1]["server"] == SERVER


def test_a_response_after_a_gap_never_gives_identity(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "extra": 1})
    request_id = ask(session)
    answer(session, request_id, {SERVER_INFO: OTHER_SERVER}, tools=[])
    assert responses(session)[-1]["unpaired"] == "gap"
    assert "server" not in responses(session)[-1]
    assert b"other-server" not in session.raw()


def test_an_error_answer_gives_no_identity(session):
    request_id = ask(session)
    session.server({"jsonrpc": "2.0", "id": request_id, "error": {"code": -1, "message": "no"}})
    assert "server" not in responses(session)[-1]
    later = ask(session)
    answer(session, later, {SERVER_INFO: SERVER}, tools=[])
    assert responses(session)[-1]["server"] == SERVER


def test_a_request_from_the_server_side_is_no_client_carrier(session):
    session.server(
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"_meta": carrier(OTHER_CLIENT)}}
    )
    ask(session, meta=carrier())
    assert requests(session)[-1]["client"] == CLIENT
    assert b"other-client" not in session.raw()


def test_a_request_that_is_not_plain_gives_nothing(session):
    params = {"_meta": carrier(OTHER_CLIENT)}
    for message in (
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params, "extra": 1},
        {"jsonrpc": "1.0", "id": 2, "method": "tools/list", "params": params},
        {"jsonrpc": "2.0", "id": 1.5, "method": "tools/list", "params": params},
        {"jsonrpc": "2.0", "id": True, "method": "tools/list", "params": params},
    ):
        session.client(message)
    assert all(event["kind"] == "other" for event in session.events()[1:])
    batch = {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": params, "x": 1}
    session.recorder.message("client", [1, batch])
    assert all(event["kind"] == "other" for event in session.events()[1:])
    assert b"other-client" not in session.raw()
    ask(session, meta=carrier())
    assert requests(session)[-1]["client"] == CLIENT


def test_a_response_that_is_not_plain_gives_nothing(session):
    request_id = ask(session)
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"_meta": {SERVER_INFO: OTHER_SERVER}},
            "error": None,
        }
    )
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"_meta": {SERVER_INFO: OTHER_SERVER}},
            "x": 1,
        }
    )
    assert b"other-server" not in session.raw()


def test_a_notification_is_no_carrier(session):
    session.client(
        {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {"_meta": carrier(OTHER_CLIENT)},
        }
    )
    assert session.events()[-1]["kind"] == "notification"
    assert set(session.events()[-1]) == {"t", "session", "seq", "kind", "from", "method"}
    ask(session, meta=carrier())
    assert requests(session)[-1]["client"] == CLIENT
    assert b"other-client" not in session.raw()


# --- Point 1 and 2: the happy path ---


@pytest.mark.parametrize(
    "method",
    ["server/discover", "tools/list", "tools/call", "resources/read", "prompts/list", "x/other"],
)
def test_the_first_request_that_carries_identity_writes_it_whatever_the_method(session, method):
    ask(session, method, meta=carrier())
    event = requests(session)[-1]
    assert event["client"] == CLIENT
    assert event["protocol"] == "2026-07-28"
    assert "capabilities" not in event
    assert "capabilities_other" not in event


def test_a_request_with_identity_in_meta_is_otherwise_unchanged(session):
    ask(session, "server/discover", meta=carrier())
    event = requests(session)[-1]
    assert set(event) == COMMON | {"client", "protocol"}
    assert event["method"] == "server/discover"


def test_only_the_first_carrier_of_the_client_is_read(session):
    ask(session, meta=carrier())
    ask(session, meta=carrier())
    ask(session, meta=carrier(OTHER_CLIENT, "2024-11-05"))
    events = requests(session)
    assert events[0]["client"] == CLIENT
    for later in events[1:]:
        assert "client" not in later
        assert "protocol" not in later
    assert b"other-client" not in session.raw()


def test_a_carrier_with_only_a_protocol_or_only_an_info_writes_what_it_has(session):
    ask(session, meta={PROTOCOL: "2026-07-28"})
    assert requests(session)[-1]["protocol"] == "2026-07-28"
    assert "client" not in requests(session)[-1]
    ask(session, meta=carrier(OTHER_CLIENT, "2024-11-05"))
    assert "client" not in requests(session)[-1]


def test_a_carrier_with_only_an_info_writes_the_client_only(session):
    ask(session, meta={CLIENT_INFO: dict(CLIENT)})
    event = requests(session)[-1]
    assert event["client"] == CLIENT
    assert "protocol" not in event


def test_initialize_then_meta_keeps_the_initialize_identity(session):
    ask(
        session,
        "initialize",
        clientInfo=dict(CLIENT),
        protocolVersion="2025-06-18",
        capabilities={},
    )
    ask(session, meta=carrier(OTHER_CLIENT, "2024-11-05"))
    first, second = requests(session)
    assert first["client"] == CLIENT
    assert first["protocol"] == "2025-06-18"
    assert "client" not in second
    assert "protocol" not in second


def test_meta_then_initialize_keeps_the_meta_identity(session):
    ask(session, meta=carrier())
    ask(
        session,
        "initialize",
        clientInfo=dict(OTHER_CLIENT),
        protocolVersion="2024-11-05",
        capabilities={"sampling": {}},
    )
    first, second = requests(session)
    assert first["client"] == CLIENT
    assert "client" not in second
    assert "protocol" not in second
    assert second["capabilities"] == ["sampling"]
    assert b"other-client" not in session.raw()


def test_a_second_initialize_does_not_repeat_the_identity(session):
    for info in (CLIENT, OTHER_CLIENT):
        ask(session, "initialize", clientInfo=dict(info), protocolVersion="2025-06-18")
    first, second = requests(session)
    assert first["client"] == CLIENT
    assert "client" not in second
    assert "protocol" not in second


def test_the_meta_of_an_initialize_request_is_not_read(session):
    ask(session, "initialize", meta=carrier(OTHER_CLIENT), clientInfo=dict(CLIENT))
    assert requests(session)[-1]["client"] == CLIENT
    assert b"other-client" not in session.raw()


def test_the_server_identity_comes_from_the_first_paired_answer_that_carries_it(session):
    first = ask(session)
    answer(session, first, tools=[])
    assert "server" not in responses(session)[-1]
    second = ask(session, "server/discover")
    answer(session, second, {SERVER_INFO: dict(SERVER)}, supportedVersions=["x"])
    response = responses(session)[-1]
    assert response["server"] == SERVER
    assert "protocol" not in response
    third = ask(session)
    answer(session, third, {SERVER_INFO: dict(OTHER_SERVER)}, tools=[])
    assert "server" not in responses(session)[-1]
    assert b"other-server" not in session.raw()


def test_initialize_then_meta_and_meta_then_initialize_on_the_server_side(session):
    first = ask(session, "initialize")
    answer(session, first, serverInfo=dict(SERVER), protocolVersion="2025-06-18")
    second = ask(session)
    answer(session, second, {SERVER_INFO: dict(OTHER_SERVER)}, tools=[])
    assert responses(session)[0]["server"] == SERVER
    assert responses(session)[0]["protocol"] == "2025-06-18"
    assert "server" not in responses(session)[1]


def test_meta_then_initialize_on_the_server_side(session):
    first = ask(session)
    answer(session, first, {SERVER_INFO: dict(SERVER)}, tools=[])
    second = ask(session, "initialize")
    answer(session, second, serverInfo=dict(OTHER_SERVER), protocolVersion="2025-06-18")
    assert responses(session)[0]["server"] == SERVER
    assert "server" not in responses(session)[1]
    assert "protocol" not in responses(session)[1]
    assert b"other-server" not in session.raw()


@pytest.mark.parametrize(
    "reply",
    [
        {"error": {"code": -1, "message": "no"}},
        {"result": "not an object"},
        {"result": None},
        {"result": [1]},
        {"result": Dict({"serverInfo": dict(SERVER), "protocolVersion": "2025-06-18"})},
        {"result": 5},
        {"result": True},
    ],
    ids=["error", "string", "null", "list", "subclass", "number", "bool"],
)
def test_an_initialize_answer_without_an_object_result_writes_no_server_and_no_protocol(
    session, reply
):
    first = ask(session, "initialize")
    session.server({"jsonrpc": "2.0", "id": first, **reply})
    event = responses(session)[-1]
    assert "server" not in event
    assert "protocol" not in event
    second = ask(session, "initialize")
    answer(session, second, serverInfo=dict(SERVER), protocolVersion="2025-06-18")
    assert responses(session)[-1]["server"] == SERVER
    assert responses(session)[-1]["protocol"] == "2025-06-18"
    assert session.raw().count(b'"server":') == 1


def test_an_initialize_whose_client_info_is_not_an_object_writes_markers_and_closes(session):
    ask(session, "initialize", clientInfo="x", protocolVersion="2025-06-18")
    event = requests(session)[-1]
    assert event["client"] == {"name": "<redacted:null>", "version": "<redacted:null>"}
    assert event["protocol"] == "2025-06-18"
    ask(session, meta=carrier(OTHER_CLIENT))
    assert "client" not in requests(session)[-1]


def test_an_initialize_with_a_look_alike_in_its_info_is_not_plain_and_does_not_close(session):
    ask(session, "initialize", clientInfo={"name": "a", "Name": "b"})
    assert session.events()[-1]["kind"] == "other"
    ask(session, meta=carrier())
    assert requests(session)[-1]["client"] == CLIENT


def test_a_refused_initialize_does_not_use_up_the_server_identity(session):
    first = ask(session, "initialize")
    session.server({"jsonrpc": "2.0", "id": first, "error": {"code": -1, "message": "no"}})
    second = ask(session, "initialize")
    answer(session, second, serverInfo=dict(SERVER), protocolVersion="2025-06-18")
    assert responses(session)[-1]["server"] == SERVER
    third = ask(session)
    answer(session, third, {SERVER_INFO: dict(OTHER_SERVER)}, tools=[])
    assert "server" not in responses(session)[-1]


def test_the_client_and_the_server_sides_are_independent(session):
    first = ask(session, meta=carrier())
    answer(session, first, {SERVER_INFO: dict(SERVER)}, tools=[])
    assert requests(session)[0]["client"] == CLIENT
    assert responses(session)[0]["server"] == SERVER


def test_a_closed_client_side_does_not_close_the_server_side(session):
    first = ask(session, **CLIENT_AMBIGUOUS["meta null"])
    answer(session, first, {SERVER_INFO: dict(SERVER)}, tools=[])
    assert responses(session)[-1]["server"] == SERVER


# --- Batches ---


def test_in_a_batch_each_item_is_judged_on_its_own_and_the_first_carrier_wins(session):
    def item(request_id, info):
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/list",
            "params": {"_meta": carrier(info)},
        }

    session.recorder.message(
        "client", [item(1, CLIENT), item(2, OTHER_CLIENT), {"jsonrpc": "2.0", "id": 3}]
    )
    first, second = requests(session)
    assert first["client"] == CLIENT
    assert "client" not in second
    assert b"other-client" not in session.raw()


def test_in_a_batch_an_ambiguous_item_closes_the_identity(session):
    items = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": None}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": carrier()}},
    ]
    session.recorder.message("client", items)
    assert all("client" not in event for event in requests(session))
    assert b"wire-client" not in session.raw()


def test_a_batch_of_answers_gives_the_server_identity_once(session):
    one, two = ask(session), ask(session)
    session.recorder.message(
        "server",
        [
            {"jsonrpc": "2.0", "id": one, "result": {"_meta": {SERVER_INFO: dict(SERVER)}}},
            {"jsonrpc": "2.0", "id": two, "result": {"_meta": {SERVER_INFO: dict(OTHER_SERVER)}}},
        ],
    )
    first, second = responses(session)
    assert first["server"] == SERVER
    assert "server" not in second


# --- The doors ---


BAD_NAMES = [
    ("x" * 100_000, "<redacted:100000>"),
    ("bad\x1b[2Jname", "<redacted:11>"),
    ("bad\nname", "<redacted:8>"),
    ("\u202eevil", "<redacted:5>"),
    ("<script>", "<redacted:8>"),
    ("", "<redacted:0>"),
    (5, "<redacted:number>"),
    (True, "<redacted:bool>"),
    (None, "<redacted:null>"),
    ([1], "<redacted:array:1>"),
    ({"a": 1}, "<redacted:object:1>"),
]


@pytest.mark.parametrize(("sent", "written"), BAD_NAMES)
def test_the_identity_door_applies_to_meta_on_both_sides(session, sent, written):
    request_id = ask(session, meta={CLIENT_INFO: {"name": sent, "version": sent}})
    assert requests(session)[-1]["client"] == {"name": written, "version": written}
    answer(session, request_id, {SERVER_INFO: {"name": sent, "version": sent}}, tools=[])
    assert responses(session)[-1]["server"] == {"name": written, "version": written}
    if isinstance(sent, str) and len(sent) > 1000:
        assert len(session.raw()) < 2000


@pytest.mark.parametrize(
    ("sent", "written"),
    [
        ("2026-07-28", "2026-07-28"),
        ("1.2", "1.2"),
        (True, "other"),
        (False, "other"),
        (20260728, "other"),
        (1.5, "other"),
        ([], "other"),
        (["2026-07-28"], "other"),
        ({"a": 1}, "other"),
        (None, "other"),
        ("latest\n", "other"),
        ("9" * 100_000, "other"),
    ],
)
def test_the_protocol_door_applies_to_meta(session, sent, written):
    ask(session, meta={PROTOCOL: sent, CLIENT_INFO: dict(CLIENT)})
    assert requests(session)[-1]["protocol"] == written
    assert len(session.raw()) < 2000


def test_nothing_else_of_meta_is_written(session):
    meta = carrier()
    meta[CAPABILITIES] = {"roots": {}, "sampling": {"zqsecretqz": 1}, "zqkeyqz": []}
    meta["zqother_keyqz"] = "zqvalueqz"
    meta["progressToken"] = "zqtokenqz"
    meta[CLIENT_INFO]["title"] = "zqtitleqz"
    meta[CLIENT_INFO]["zqextraqz"] = {"zqdeepqz": 1}
    request_id = ask(session, "server/discover", meta=meta)
    result_meta = {
        SERVER_INFO: {**SERVER, "title": "zqstitleqz", "description": "zqdescqz"},
        "zqsother_keyqz": "zqsvalueqz",
        PROTOCOL: "2026-07-28",
    }
    answer(session, request_id, result_meta, supportedVersions=["zqversionqz"], ttlMs=0)
    assert b"zq" not in session.raw()
    assert requests(session)[-1]["client"] == CLIENT
    assert set(requests(session)[-1]) == COMMON | {"client", "protocol"}
    assert set(responses(session)[-1]) - {"ms"} == COMMON | {"ok", "bytes", "server"}


def test_keys_that_are_not_text_do_not_crash_and_close_the_identity(session):
    ask(session, meta={1: "x", CLIENT_INFO: dict(CLIENT)})
    assert "client" not in requests(session)[-1]
    ask(session, meta=carrier())
    assert "client" not in requests(session)[-1]


# --- The property test ---

TOKEN = re.compile(r"zq[0-9a-f]{10}qz")
SEEDS = range(250)
COMMON = {"t", "session", "seq", "kind", "from", "method", "id"}


class Planter:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.hostile: list[str] = []
        self.clean: list[str] = []
        self.count = 0

    def token(self) -> str:
        self.count += 1
        return f"zq{self.rng.getrandbits(40):010x}qz"

    def hostile_text(self) -> str:
        text = self.token()
        self.hostile.append(text)
        piece = self.rng.choice(PIECES)
        return self.rng.choice([text + piece, piece + text, piece + text + piece])

    def clean_name(self) -> str:
        text = self.token()
        self.clean.append(text)
        return text

    def value(self, depth: int = 0) -> object:
        rng = self.rng
        kind = rng.choice(["text", "text", "dict", "list", "number", "none", "bool"])
        if kind == "text" or depth > 2:
            return self.hostile_text()
        if kind == "dict":
            return {self.hostile_text(): self.value(depth + 1) for _ in range(rng.randint(0, 3))}
        if kind == "list":
            return [self.value(depth + 1) for _ in range(rng.randint(0, 3))]
        return {"number": 5, "none": None, "bool": True}.get(kind, 1)

    def name(self) -> object:
        choice = self.rng.random()
        if choice < 0.45:
            return self.clean_name()
        if choice < 0.8:
            return self.hostile_text()
        return self.value(2)

    def info(self) -> object:
        rng = self.rng
        roll = rng.random()
        if roll < 0.15:
            return self.value()
        info: dict[str, object] = {"name": self.name(), "version": self.name()}
        for _ in range(rng.randint(0, 2)):
            info[self.hostile_text()] = self.value()
        if rng.random() < 0.1:
            info[rng.choice(["Name", "VERSION", "na me"])] = self.hostile_text()
        return info

    def meta(self, identity_key: str, with_protocol: bool) -> object:
        rng = self.rng
        if rng.random() < 0.1:
            return self.value()
        meta: dict[str, object] = {}
        if rng.random() < 0.8:
            meta[identity_key] = self.info()
        if with_protocol and rng.random() < 0.8:
            meta[PROTOCOL] = rng.choice(["2026-07-28", self.hostile_text(), 5, None, [1], True])
        for _ in range(rng.randint(0, 3)):
            meta[self.hostile_text()] = self.value()
        if rng.random() < 0.15:
            meta[rng.choice([identity_key.lower(), identity_key + " ", PROTOCOL.upper()])] = (
                self.value()
            )
        return meta

    def envelope(self, params: dict[str, object]) -> dict[str, object]:
        if self.rng.random() < 0.12:
            params[self.rng.choice(["_META", "_meta ", "_Meta"])] = self.value()
        return params


def without_identity(event: dict) -> dict:
    return {key: value for key, value in event.items() if key not in ("client", "server")}


def run(seed: int, tmp_path) -> tuple[Session, Planter]:
    plant = Planter(seed)
    session = Session(tmp_path)
    for _ in range(plant.rng.randint(2, 6)):
        if plant.rng.random() < 0.5:
            params = plant.envelope(
                {"_meta": plant.meta(CLIENT_INFO, True), plant.hostile_text(): plant.value()}
            )
            if plant.rng.random() < 0.1:
                params.pop("_meta", None)
            session.client(
                {
                    "jsonrpc": "2.0",
                    "id": next(session.ids),
                    "method": plant.rng.choice(["tools/list", "x/" + plant.hostile_text()]),
                    "params": params,
                }
            )
        else:
            request_id = ask(session)
            result = {"_meta": plant.meta(SERVER_INFO, False), plant.hostile_text(): plant.value()}
            if plant.rng.random() < 0.1:
                result.pop("_meta")
            if plant.rng.random() < 0.1:
                result[plant.rng.choice(["_META", "_meta "])] = plant.value()
            session.server({"jsonrpc": "2.0", "id": request_id, "result": result})
    session.close()
    return session, plant


@pytest.mark.parametrize("seed", SEEDS)
def test_no_value_from_meta_reaches_the_file_except_through_the_identity_door(seed, tmp_path):
    session, plant = run(seed, tmp_path)
    text = session.raw().decode("ascii")
    for token in plant.hostile:
        assert token not in text, token
    outside = "\n".join(json.dumps(without_identity(event)) for event in session.events())
    for token in plant.clean:
        assert token not in outside, token
    seen = 0
    for event in session.events():
        for side in ("client", "server"):
            if side in event:
                seen += 1
                assert set(event[side]) == {"name", "version"}
                for value in event[side].values():
                    assert isinstance(value, str)
                    assert value.startswith("<redacted") or IDENTITY.fullmatch(value)
        if "protocol" in event:
            assert event["protocol"] == "2026-07-28" or event["protocol"] == "other"
    assert seen <= 2


def test_the_property_test_sees_identity_it_should():
    total = 0
    for seed in SEEDS:
        with tempfile.TemporaryDirectory() as directory:
            session, _ = run(seed, Path(directory))
            total += sum("client" in e or "server" in e for e in session.events())
    assert total > 50


@pytest.mark.parametrize(
    "meta",
    [Dict(carrier()), {CLIENT_INFO: Dict(CLIENT), PROTOCOL: "2026-07-28"}],
    ids=["meta", "info"],
)
def test_a_dict_subclass_as_meta_or_info_is_ambiguous_and_closes_the_identity(session, meta):
    ask(session, meta=meta)
    ask(session, meta=carrier(OTHER_CLIENT))
    assert all("client" not in event for event in requests(session))
    assert b"other-client" not in session.raw()


@pytest.mark.parametrize(
    "meta",
    [Dict({SERVER_INFO: dict(SERVER)}), {SERVER_INFO: Dict(SERVER)}],
    ids=["meta", "info"],
)
def test_a_dict_subclass_in_the_server_meta_is_ambiguous(session, meta):
    answer(session, ask(session), meta, tools=[])
    answer(session, ask(session), {SERVER_INFO: dict(OTHER_SERVER)}, tools=[])
    assert all("server" not in event for event in responses(session))
