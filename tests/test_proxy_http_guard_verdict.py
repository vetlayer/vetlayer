"""Whether the server has accepted a caller, as the guard tells the recording: what a request that
names its caller in no way, or in two ways, or not at all, may say of it. Each test reads the
verdict of the last decision of a layer in front of the bike shop."""

import pytest
from http_guard_support import OTHER, SESSION, call, rig, rpc
from http_proxy_support import reply

from vetlayer.guard import Guard
from vetlayer.proxy import http_guard


@pytest.fixture
def verdicts(monkeypatch):
    """What the guard decided, each time: the verdict of the answer."""
    found = []
    real = http_guard.HttpGuard.decide

    async def spy(guard, *args, **options):
        decided = await real(guard, *args, **options)
        found.append(decided.verdict)
        return decided

    monkeypatch.setattr(http_guard.HttpGuard, "decide", spy)
    return found


def test_a_caller_who_names_nobody_is_not_accepted_when_the_server_does_not_accept_it(
    tmp_path, verdicts
):
    with rig(tmp_path) as shop:
        shop.shop.question = reply("500 Internal Server Error", body=b"zq")
        shop.send(call(), who=None)
    assert verdicts[-1].cause == "unknown_caller" and verdicts[-1].accepted is False


def test_a_caller_who_names_nobody_is_accepted_when_the_server_accepts_it_and_the_layer_does_not(
    tmp_path, verdicts
):
    """The server answered the question of the layer with a 2xx, and that is what counts."""
    with rig(tmp_path) as shop:
        shop.send(call(), who=None)
    assert verdicts[-1].cause == "unknown_caller" and verdicts[-1].accepted is True


def test_a_fault_is_told_as_accepted_for_a_caller_who_is_known_and_not_for_one_who_is_not(
    tmp_path, monkeypatch, verdicts
):
    def fail(guard, message):
        raise RuntimeError("zq-fault")

    with rig(tmp_path) as shop:
        shop.hold()  # known
        monkeypatch.setattr(Guard, "decide", fail)
        shop.send(call())
        shop.send(call(), who=OTHER)  # not known
    assert [(v.cause, v.accepted) for v in verdicts[-2:]] == [
        ("internal", True),
        ("internal", False),
    ]


def test_a_known_caller_who_names_an_empty_session_is_known_by_its_authorization(
    tmp_path, verdicts
):
    with rig(tmp_path) as shop:
        shop.hold()
        shop.send(call(), "Mcp-Session-Id: ")
    assert verdicts[-1].word == "held" and verdicts[-1].accepted is True


def test_a_caller_known_by_its_session_who_names_an_empty_authorization_is_known_by_it(
    tmp_path, verdicts
):
    with rig(tmp_path) as shop:
        shop.hold(who=SESSION)
        shop.send(call(), "Authorization: ", who=SESSION)
    assert verdicts[-1].word == "held" and verdicts[-1].accepted is True


def test_a_known_caller_who_names_a_session_and_an_authorization_is_not_known_by_both(
    tmp_path, verdicts
):
    with rig(tmp_path) as shop:
        shop.hold()
        shop.send(rpc("ping"), "Mcp-Session-Id: b-session")
        shop.send(call(), "Mcp-Session-Id: b-session")
    assert verdicts[-1].word == "held" and verdicts[-1].accepted is False
