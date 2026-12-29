"""A `method` that differs from `tools/call` only by underscores is a look-alike of it.

A server may build the name of a handler from the method, writing `/` as `_` or `__`, and so
run `tools/call` for `tools_call` or `tools__call`. The method is folded as a tool name is,
with the underscore folded away too.
"""

import json

import mcp.types.methods as sdk_methods
import pytest
from guard_proxy_support import Session, config, line
from test_guard import (
    ARGS,
    assert_dropped,
    assert_forwarded,
    assert_refused_with_an_error,
    make,
)

from vetlayer.proxy.stdio import GuardCounts

SPELLINGS = ["tools__call", "tools_call", "_tools/call", "tools/_call", "tools/call_"]
DELETE = {"name": "delete_ticket", "arguments": {"ticket_id": 7}}


def request(method: str, request_id: object = 1) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": DELETE}


@pytest.mark.parametrize("method", SPELLINGS)
def test_a_method_that_differs_only_by_underscores_is_refused_as_a_look_alike(method):
    made = make()
    data = json.dumps(request(method)).encode() + b"\n"
    decision = made.decide_line(data, 65536)
    assert_refused_with_an_error(decision, "lookalike", 1)
    assert decision.tool is None
    assert made.forwarded_calls == 0


@pytest.mark.parametrize("method", SPELLINGS)
def test_such_a_method_in_a_batch_drops_the_batch(method):
    made = make()
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert_dropped(made.decide([notification, request(method)]), "unreadable")
    assert made.dropped == 1


@pytest.mark.parametrize("method", SPELLINGS)
def test_such_a_method_reaches_the_server_never(tmp_path, method):
    data = line(request(method, 5))
    expected = make().decide_line(data, 65536).line
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.send(data)
        session.shown.append(expected)
        assert session.read_line() == expected
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(refused=1)
    assert method.encode() not in session.upstream


def sdk_method_names() -> set[str]:
    """Every request and notification method the installed `mcp` package knows a client or a
    server to send, read from its own tables."""
    names: set[str] = set()
    for table in (
        sdk_methods.CLIENT_REQUESTS,
        sdk_methods.CLIENT_NOTIFICATIONS,
        sdk_methods.SERVER_REQUESTS,
        sdk_methods.SERVER_NOTIFICATIONS,
    ):
        names.update(method for method, _ in table)
    names.update(sdk_methods.MONOLITH_REQUESTS)
    names.update(sdk_methods.MONOLITH_NOTIFICATIONS)
    names.update(sdk_methods.SPEC_CLIENT_METHODS)
    names.update(sdk_methods.SPEC_CLIENT_NOTIFICATION_METHODS)
    return names


def test_the_sdk_knows_the_methods_this_test_reads():
    names = sdk_method_names()
    assert {"tools/call", "tools/list", "ping", "notifications/initialized"} <= names
    assert "notifications/roots/list_changed" in names and len(names) > 20


@pytest.mark.parametrize("method", sorted(sdk_method_names() - {"tools/call"}))
def test_no_method_of_the_sdk_but_tools_call_is_taken_for_it(method):
    made = make()
    assert_forwarded(made.decide({"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}))
    assert_forwarded(made.decide({"jsonrpc": "2.0", "method": method}))
    assert_forwarded(made.decide([{"jsonrpc": "2.0", "method": method}]))
    assert made.dropped == 0


DECODED = ("tools%2Fcall", "tools/call?x=1", "tools/call#a", "tools/call;v=1", "tools/call/1")


@pytest.mark.parametrize("method", DECODED)
def test_a_method_a_server_may_decode_as_a_path_is_another_method(method):
    """A server that decodes percent signs or paths is a documented limit, as for names."""
    assert_forwarded(make().decide(request(method)))


def test_the_limit_is_documented():
    import vetlayer.guard as guard_module

    text = " ".join((guard_module.__doc__ or "").split())
    for method in DECODED:
        assert f"`{method}`" in text, method


def test_looks_like_names_the_helper_each_part_of_a_message_goes_through():
    from vetlayer.guard import Guard, looks_like

    text = " ".join((looks_like.__doc__ or "").split())
    assert "`Guard._looks_like_method` (the method)" in text
    assert "`Guard._looks_like_protocol` (a key)" in text
    for helper in ("_looks_like", "_looks_like_method", "_looks_like_protocol"):
        assert hasattr(Guard, helper), helper


def test_a_method_with_another_connector_is_still_a_look_alike():
    for method in ("tools-call", "tools.call", "Tools/Call", "tools / call"):
        assert_refused_with_an_error(make().decide(request(method)), "lookalike", 1)


def test_a_guarded_call_still_works_beside_the_new_fold():
    made = make()
    held = made.decide(
        {**request("tools/call"), "params": {"name": "delete_ticket", "arguments": ARGS}}
    )
    assert held.guard == "held"
