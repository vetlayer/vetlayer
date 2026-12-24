"""Pairing: a response is read through a request's doors only when exactly one request with
that raw id is outstanding from the other side and the recorder tracked the id without a gap.
"""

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


def test_id_1_and_1_0_are_one_id(tmp_path):
    session = named(tmp_path)
    call(session, 1.0, "get_customer")
    call(session, 1, "list_products")
    answer(session, 1, "Jane Doe SECRET")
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


def test_a_float_that_is_not_integral_is_its_own_id(session):
    ping(session, 1.5)
    ping(session, 1)
    pong(session, 1.5)
    pong(session, 1)
    assert methods(session) == ["ping", "ping"]


def test_a_bool_is_not_a_number(session):
    session.client({"jsonrpc": "2.0", "id": True, "method": "ping"})
    session.client({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    pong(session, 1)
    pong(session, True)
    assert methods(session) == ["tools/list", "ping"]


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


def test_when_the_limit_is_reached_a_new_request_is_untracked_and_nothing_is_displaced(
    session, monkeypatch
):
    monkeypatch.setattr(record, "MAX_PENDING", 2)
    ping(session, "a")
    ping(session, "b")
    ping(session, "c")
    pong(session, "c")
    pong(session, "a")
    pong(session, "b")
    assert methods(session) == [None, "ping", "ping"]
    assert session.recorder.untracked == 1
    session.close()
    assert session.last()["untracked"] == 1


def test_an_untracked_id_stays_unpaired_after_room_is_freed(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_PENDING", 1)
    ping(session, "a")
    ping(session, "c")
    pong(session, "a")
    ping(session, "c")
    pong(session, "c")
    pong(session, "c")
    assert methods(session) == ["ping", None, None]
    ping(session, "c")
    pong(session, "c")
    assert methods(session)[-1] == "ping"


@pytest.mark.parametrize("raw", [None, [1], {"a": 1}, float("nan"), float("inf"), 10**400])
def test_ids_without_a_key_are_never_paired(session, raw):
    session.client({"jsonrpc": "2.0", "id": raw, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": raw, "result": {}})
    assert methods(session) == [None]
    assert session.recorder.dropped == 0


def test_a_very_long_string_id_is_never_paired(session):
    ping(session, "x" * 200_000)
    pong(session, "x" * 200_000)
    assert methods(session) == [None]


def test_a_deeply_nested_id_does_not_raise(session):
    deep = []
    for _ in range(10_000):
        deep = [deep]
    session.client({"jsonrpc": "2.0", "id": deep, "method": "ping"})
    session.server({"jsonrpc": "2.0", "id": deep, "result": {}})
    assert methods(session) == [None]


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
