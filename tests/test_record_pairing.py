"""Pairing: a response is read through a request's doors only while the requesting side's
request stream has no gap and exactly one request with that id is outstanding from that side.
"""

import json

import pytest
from recording import Session, tool

import vetlayer.record as record
from vetlayer.record import Allowlist

TOOLS = [tool("list_products", ["q"]), tool("get_customer", ["customer_id"])]


@pytest.fixture
def session(tmp_path):
    return Session(tmp_path)


def call(session, request_id, name):
    session.client(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": {}},
        }
    )


def answer(session, request_id, value):
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"content": [], "structuredContent": {"name": value}},
        }
    )


def ping(session, request_id):
    session.client({"jsonrpc": "2.0", "id": request_id, "method": "ping"})


def pong(session, request_id):
    session.server({"jsonrpc": "2.0", "id": request_id, "result": {}})


def methods(session):
    return [e.get("method") for e in session.of_kind("response")]


def named(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["list_products:result.name"]))
    session.list_tools(TOOLS)
    return session


def test_after_the_id_number_cap_a_late_response_is_not_read_through_another_request(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(record, "MAX_ID_NUMBERS", 1)
    session = named(tmp_path)
    ping(session, "warm-up")
    call(session, "uuid-a", "list_products")
    call(session, "uuid-b", "get_customer")
    answer(session, "uuid-a", "Widget")
    call(session, "uuid-c", "list_products")
    answer(session, "uuid-b", "Jane Doe SECRET")
    session.close()
    assert b"SECRET" not in session.raw()


def test_an_id_reused_while_a_duplicate_is_outstanding_stays_ambiguous(tmp_path):
    session = named(tmp_path)
    call(session, 5, "list_products")
    call(session, 5, "get_customer")
    answer(session, 5, "Widget SECRET1")
    call(session, 5, "list_products")
    answer(session, 5, "Jane Doe SECRET")
    session.close()
    assert b"SECRET" not in session.raw()


def test_a_tools_list_result_is_not_read_through_a_shared_key(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "MAX_ID_NUMBERS", 0)
    session = Session(tmp_path)
    session.list_tools(TOOLS)
    session.client({"jsonrpc": "2.0", "id": "a", "method": "tools/list"})
    call(session, "b", "get_customer")
    session.server({"jsonrpc": "2.0", "id": "a", "result": {"tools": []}})
    session.client({"jsonrpc": "2.0", "id": "c", "method": "tools/list"})
    session.server(
        {"jsonrpc": "2.0", "id": "b", "result": {"content": [], "tools": [tool("SECRETNAME")]}}
    )
    session.close()
    assert b"SECRETNAME" not in session.raw()


def test_pairing_does_not_depend_on_the_written_id(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_ID_NUMBERS", 1)
    ping(session, "a")
    session.client({"jsonrpc": "2.0", "id": "b", "method": "tools/list"})
    ping(session, "c")
    pong(session, "b")
    pong(session, "c")
    pong(session, "a")
    assert methods(session) == ["tools/list", "ping", "ping"]
    assert [e["id"] for e in session.of_kind("response")] == ["#?", "#?", "#0"]


def test_four_requests_on_one_id_are_all_unpaired(session):
    for _ in range(4):
        ping(session, 5)
    for _ in range(4):
        pong(session, 5)
    assert methods(session) == [None] * 4


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 0, 2)])
def test_three_concurrent_requests_then_a_clean_reuse(session, order):
    for _ in order:
        ping(session, 9)
    for _ in order:
        pong(session, 9)
    ping(session, 9)
    pong(session, 9)
    assert methods(session) == [None, None, None, "ping"]


def test_a_request_joining_an_ambiguous_key_is_ambiguous(session):
    ping(session, 9)
    ping(session, 9)
    pong(session, 9)
    ping(session, 9)
    pong(session, 9)
    assert methods(session) == [None, None]
    pong(session, 9)
    assert methods(session) == [None, None, None]
    ping(session, 9)
    pong(session, 9)
    assert methods(session)[-1] == "ping"


def test_the_same_id_from_both_sides_is_independent(session):
    ping(session, 7)
    session.server({"jsonrpc": "2.0", "id": 7, "method": "sampling/createMessage"})
    session.client({"jsonrpc": "2.0", "id": 7, "result": {}})
    pong(session, 7)
    assert methods(session) == ["sampling/createMessage", "ping"]


def test_a_batch_with_a_duplicate_id_is_ambiguous(session):
    session.client(
        [
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        ]
    )
    pong(session, 3)
    pong(session, 3)
    assert methods(session) == [None, None]


def test_the_ordinary_pairing_still_works(session):
    session.mono.value = 1.0
    ping(session, 1)
    session.mono.value = 1.5
    pong(session, 1)
    response = session.of_kind("response")[0]
    assert response["method"] == "ping" and response["ms"] == 500


def test_a_duplicate_pending_id_makes_its_response_unpaired(session):
    session.list_tools([tool("get_bike", ["bike_id"])])
    session.client(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_bike", "arguments": {}},
        }
    )
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    secret = "TOOLNAME-SECRET"
    session.server({"jsonrpc": "2.0", "id": 1, "result": {"tools": [tool(secret)]}})
    response = session.of_kind("response")[-1]
    assert "method" not in response and "tool" not in response and "ms" not in response
    assert len(session.of_kind("tools")) == 1
    assert secret.encode() not in session.raw()
    session.call(secret, {})
    assert session.of_kind("request")[-1]["tool"] == "<unlisted>"


def test_the_same_id_from_the_other_side_is_not_a_duplicate(session):
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "result": {}})
    session.client({"jsonrpc": "2.0", "id": 1, "result": {}})
    assert [e["method"] for e in session.of_kind("response")] == ["ping", "ping"]


def js_echo(raw_id):
    """The id a JavaScript peer writes back: parsed to an IEEE double and printed again."""
    return json.loads(json.dumps(float(raw_id)))


PLANT = "PLANTED-VALUE"
PLANT_TOOL = "PLANTEDTOOL"


def victims(session):
    """Two exchanges that the allowlist and the tool-list door would keep if they were paired."""
    call(session, 7, "list_products")
    answer(session, 7, PLANT)
    session.client({"jsonrpc": "2.0", "id": 8, "method": "tools/list"})
    session.server(
        {"jsonrpc": "2.0", "id": 8, "result": {"content": [], "tools": [tool(PLANT_TOOL)]}}
    )


def planted(session):
    session.close()
    raw = session.raw()
    return PLANT.encode() in raw, PLANT_TOOL.encode() in raw


def test_the_victims_are_kept_when_nothing_breaks_pairing(tmp_path):
    session = named(tmp_path)
    victims(session)
    assert planted(session) == (True, True)


def test_ids_a_javascript_peer_folds_are_not_canonical(tmp_path):
    a, b = 2**53 + 1, 2**53
    assert float(a) == float(b)
    session = named(tmp_path)
    call(session, a, "get_customer")
    call(session, b, "list_products")
    answer(session, int(js_echo(a)), "Jane Doe SECRET")
    session.close()
    assert b"SECRET" not in session.raw()


def test_a_large_digit_id_and_its_float_twin_are_not_canonical(tmp_path):
    session = named(tmp_path)
    call(session, 10**300, "get_customer")
    call(session, 1e300, "list_products")
    answer(session, js_echo(10**300), "Jane Doe SECRET")
    session.close()
    assert b"SECRET" not in session.raw()


def test_a_tools_call_result_is_not_read_as_a_tools_list_result_via_a_rounded_id(tmp_path):
    session = Session(tmp_path)
    session.list_tools(TOOLS)
    call(session, 2**60 + 1, "get_customer")
    session.client({"jsonrpc": "2.0", "id": 2**60, "method": "tools/list"})
    session.server(
        {"jsonrpc": "2.0", "id": 2**60, "result": {"content": [], "tools": [tool("SECRETNAME")]}}
    )
    session.close()
    assert b"SECRETNAME" not in session.raw()


def test_a_request_past_the_batch_cap_is_a_gap(tmp_path):
    session = named(tmp_path)
    call(session, 5, "list_products")
    pings = [{"jsonrpc": "2.0", "id": 1000 + n, "method": "ping"} for n in range(record.MAX_BATCH)]
    overflow = {
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": "get_customer", "arguments": {}},
    }
    session.client([*pings, overflow])
    answer(session, 5, "Jane Doe SECRET")
    session.close()
    assert b"SECRET" not in session.raw()


GAP_BREAKERS = {
    "float id": [{"jsonrpc": "2.0", "id": 1.0, "method": "ping"}],
    "id 2**31": [{"jsonrpc": "2.0", "id": 2**31, "method": "ping"}],
    "negative id": [{"jsonrpc": "2.0", "id": -1, "method": "ping"}],
    "bool id": [{"jsonrpc": "2.0", "id": True, "method": "ping"}],
    "null id": [{"jsonrpc": "2.0", "id": None, "method": "ping"}],
    "container id": [{"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"}],
    "accented id": [{"jsonrpc": "2.0", "id": "caf\u00e9", "method": "ping"}],
    "lone surrogate id": [{"jsonrpc": "2.0", "id": "a\ud800", "method": "ping"}],
    "empty string id": [{"jsonrpc": "2.0", "id": "", "method": "ping"}],
    "129 character id": [{"jsonrpc": "2.0", "id": "x" * 129, "method": "ping"}],
    "integer then string": [
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": "a", "method": "ping"},
    ],
    "string then integer": [
        {"jsonrpc": "2.0", "id": "a", "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
    ],
    "no jsonrpc": [{"id": 2, "method": "ping"}],
    "jsonrpc 1.0": [{"jsonrpc": "1.0", "id": 2, "method": "ping"}],
    "jsonrpc number": [{"jsonrpc": 2.0, "id": 2, "method": "ping"}],
    "method not a string": [{"jsonrpc": "2.0", "id": 2, "method": 5}],
    "upper case ID": [{"jsonrpc": "2.0", "ID": 2, "method": "ping"}],
    "upper case Method": [{"jsonrpc": "2.0", "id": 2, "Method": "ping"}],
    "Id beside id": [{"jsonrpc": "2.0", "id": 2, "Id": 3, "method": "ping"}],
    "Params key": [{"jsonrpc": "2.0", "method": "ping", "Params": {}}],
    "response without result": [{"jsonrpc": "2.0", "id": 3}],
    "object that is nothing": [{"hello": "world"}],
    "empty object": [{}],
    "batch past the cap": [
        [{"jsonrpc": "2.0", "method": "notifications/initialized"}] * (record.MAX_BATCH + 1)
    ],
    "batch item that is an array": [[[1, 2]]],
    "batch item that is a scalar": [[5]],
    "ambiguous message": [record.AMBIGUOUS],
}


ID_CAUSES = {
    name: "id"
    for name in (
        "float id",
        "id 2**31",
        "negative id",
        "bool id",
        "null id",
        "container id",
        "accented id",
        "lone surrogate id",
        "empty string id",
        "129 character id",
    )
}
CAUSES = {
    **ID_CAUSES,
    "integer then string": "kind",
    "string then integer": "kind",
    "no jsonrpc": "shape",
    "jsonrpc 1.0": "shape",
    "jsonrpc number": "shape",
    "method not a string": "shape",
    "upper case ID": "keys",
    "upper case Method": "keys",
    "Id beside id": "keys",
    "Params key": "keys",
    "response without result": "shape",
    "object that is nothing": "keys",
    "empty object": "shape",
    "batch past the cap": "batch",
    "batch item that is an array": "batch",
    "batch item that is a scalar": "batch",
    "ambiguous message": "parse",
}


def test_every_breaker_has_a_cause():
    assert set(CAUSES) == set(GAP_BREAKERS)


@pytest.mark.parametrize("breaker", list(GAP_BREAKERS), ids=list(GAP_BREAKERS))
def test_a_gap_on_the_requesting_stream_stops_pairing(tmp_path, breaker):
    session = named(tmp_path)
    for message in GAP_BREAKERS[breaker]:
        session.client(message)
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == CAUSES[breaker]
    session = named(tmp_path / "again")
    for message in GAP_BREAKERS[breaker]:
        session.client(message)
    victims(session)
    assert planted(session) == (False, False)
    for response in session.of_kind("response")[-2:]:
        assert "method" not in response and "tool" not in response
        assert response["unpaired"] == "gap"


@pytest.mark.parametrize("breaker", ["id 2**31", "no jsonrpc", "upper case ID"])
def test_a_gap_on_the_servers_stream_does_not_stop_the_clients_requests(tmp_path, breaker):
    session = named(tmp_path)
    session.server(GAP_BREAKERS[breaker][0])
    victims(session)
    assert planted(session) == (True, True)


def test_a_gap_on_the_clients_stream_does_not_stop_the_servers_requests(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["*:error.message"]))
    session.client({"id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 4, "method": "sampling/createMessage"})
    session.client({"jsonrpc": "2.0", "id": 4, "error": {"code": 1, "message": PLANT}})
    session.close()
    response = session.of_kind("response")[-1]
    assert response["method"] == "sampling/createMessage"
    assert response["error"]["message"] == PLANT


def test_a_gap_on_the_servers_stream_stops_pairing_of_the_servers_requests(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["*:error.message"]))
    session.server({"jsonrpc": "2.0", "id": 4, "method": "sampling/createMessage"})
    session.server({"id": 1, "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": 4, "error": {"code": 1, "message": PLANT}})
    session.close()
    assert PLANT.encode() not in session.raw()
    assert session.of_kind("response")[-1]["unpaired"] == "gap"


def test_what_was_written_before_the_gap_stays_and_nothing_pairs_after_it(tmp_path):
    session = named(tmp_path)
    call(session, 1, "list_products")
    answer(session, 1, "BEFORE")
    session.client({"jsonrpc": "2.0", "id": 2.5, "method": "ping"})
    call(session, 2, "list_products")
    answer(session, 2, "AFTER")
    session.close()
    assert b"BEFORE" in session.raw() and b"AFTER" not in session.raw()


def test_a_gap_also_stops_the_responses_to_requests_sent_before_it(tmp_path):
    session = named(tmp_path)
    call(session, 1, "list_products")
    session.client({"jsonrpc": "2.0", "id": 2.5, "method": "ping"})
    answer(session, 1, "LATE")
    session.close()
    assert b"LATE" not in session.raw()


def test_an_id_the_other_kind_than_the_first_is_not_canonical(session):
    ping(session, 1)
    ping(session, 2)
    pong(session, 1)
    assert methods(session) == ["ping"]
    ping(session, "1")
    pong(session, 2)
    assert methods(session) == ["ping", None]


def test_the_kind_is_fixed_per_side(session):
    ping(session, "a")
    session.server({"jsonrpc": "2.0", "id": 1, "method": "sampling/createMessage"})
    session.client({"jsonrpc": "2.0", "id": 1, "result": {}})
    pong(session, "a")
    assert methods(session) == ["sampling/createMessage", "ping"]


CANONICAL = [0, 1, 2**31 - 1, "a", "7", "x" * 128, "a b~!", "a  b"]


@pytest.mark.parametrize("raw", CANONICAL)
def test_canonical_ids_pair(session, raw):
    ping(session, raw)
    pong(session, raw)
    assert methods(session) == ["ping"]


def test_the_pending_limit_is_a_gap_not_an_eviction(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_PENDING", 2)
    ping(session, 1)
    ping(session, 2)
    ping(session, 3)
    pong(session, 1)
    pong(session, 2)
    pong(session, 3)
    assert methods(session) == [None, None, None]
    assert [r["unpaired"] for r in session.of_kind("response")] == ["gap"] * 3
    ping(session, 4)
    pong(session, 4)
    assert methods(session)[-1] is None
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "limit"


def test_the_pending_limit_also_stops_the_servers_requests(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_PENDING", 1)
    for number in (1, 2):
        session.server({"jsonrpc": "2.0", "id": number, "method": "ping"})
    session.close()
    assert session.last()["pairing_stopped"]["server"]["cause"] == "limit"
    assert session.last()["pairing_stopped"]["client"] is None


def test_the_pending_limit_does_not_count_a_joining_request(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "MAX_PENDING", 1)
    session = Session(tmp_path)
    ping(session, 1)
    ping(session, 1)
    pong(session, 1)
    pong(session, 1)
    session.close()
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}


def test_unpaired_responses_say_why(session):
    pong(session, 99)
    ping(session, 1)
    ping(session, 1)
    pong(session, 1)
    session.client({"id": 5, "method": "ping"})
    ping(session, 6)
    pong(session, 6)
    reasons = [r["unpaired"] for r in session.of_kind("response")]
    assert reasons == ["unknown", "ambiguous", "gap"]


def test_a_paired_response_has_no_unpaired_field(session):
    ping(session, 1)
    pong(session, 1)
    assert "unpaired" not in session.of_kind("response")[0]


def test_an_unpaired_response_still_writes_ok_bytes_and_a_bounded_code(tmp_path):
    session = Session(tmp_path, Allowlist.parse(["*:error.message"]))
    session.client({"id": 1, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": 1, "error": {"code": 2**40, "message": PLANT}})
    session.close()
    response = session.of_kind("response")[-1]
    assert response["ok"] is False and isinstance(response["bytes"], int)
    assert response["error"] == {"code": "<redacted:number>", "message": f"<redacted:{len(PLANT)}>"}


def test_session_end_says_per_side_whether_pairing_stopped_and_where(session):
    ping(session, 1)
    session.client({"id": 5, "method": "ping"})
    gap_seq = session.events()[-1]["seq"]
    session.server({"id": 5, "method": "ping"})
    session.close()
    stopped = session.last()["pairing_stopped"]
    assert stopped["client"] == {"seq": gap_seq, "cause": "shape"}
    assert stopped["server"]["cause"] == "shape" and stopped["server"]["seq"] > gap_seq


def test_the_first_gap_is_the_one_reported(session):
    session.client({"id": 5, "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": 2.5, "method": "ping"})
    session.close()
    assert session.last()["pairing_stopped"]["client"] == {"seq": 1, "cause": "shape"}


def test_session_end_without_a_gap_says_so(session):
    ping(session, 1)
    session.close()
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}
    assert "untracked" not in session.last()


@pytest.mark.parametrize("value", ["hello", 5, [], None, 1.5, True])
def test_a_non_object_top_level_value_is_not_plain_and_is_a_gap(session, value):
    session.client(value)
    ping(session, 1)
    pong(session, 1)
    assert methods(session) == [None]
    assert session.of_kind("response")[0]["unpaired"] == "gap"
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "shape"


def test_a_string_id_after_a_string_start_makes_an_integer_id_the_other_kind(session):
    ping(session, "a")
    ping(session, 2)
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "kind"
    assert [e["id"] for e in session.of_kind("request")] == ["#0"]


def test_a_request_with_an_id_that_is_not_canonical_is_written_bare(session):
    ping(session, 1)
    session.client({"jsonrpc": "2.0", "id": 1.5, "method": "ping"})
    assert session.last()["kind"] == "other"


def test_a_batch_past_the_cap_is_counted_as_dropped_and_stops_pairing(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_BATCH", 2)
    session.client([{"jsonrpc": "2.0", "method": "notifications/x"}] * 3)
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "batch"
    assert session.last()["dropped"] == 1


def test_ambiguous_writes_an_other_event_with_nothing_from_the_message(session):
    session.client(record.AMBIGUOUS)
    event = session.last()
    assert event["kind"] == "other" and set(event) == {"t", "session", "seq", "kind", "from"}
