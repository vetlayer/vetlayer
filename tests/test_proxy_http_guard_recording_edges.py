"""What the first version left out, through a real layer in front of the bike shop: a confirmed call
that ran in a session the recording did not know, a call that fills a file, and a session that
ends while a call waits."""

import threading
import time

import pytest
from http_guard_support import RIDER, call, rig, rpc, with_token
from http_trail_support import recordings

from vetlayer.report import make_report

A, B = "Mcp-Session-Id: window-a", "Mcp-Session-Id: window-b"


def events_of(directory) -> list[list[dict]]:
    return recordings(directory)


def test_a_confirmed_call_that_ran_in_a_session_of_another_window_is_in_a_file(tmp_path):
    """One API key in two windows: the guard knows the caller from the first, and the recording of
    the second has not met it. The call was held in the second, so the server never answered it."""
    with rig(tmp_path) as shop:
        shop.hold(None, A)
        token = shop.hold(None, B)
        answer = shop.send(with_token(call(number=2), token), B)
        assert answer.status == 200 and len(shop.shop.ran) == 1
    (events,) = [
        events
        for events in events_of(tmp_path)
        if any(e.get("guard") == "confirmed" for e in events)
    ]
    after = [(e["kind"], e.get("from")) for e in events[events.index(_confirmed(events)) :]][:2]
    assert after == [("request", "client"), ("response", "server")]


def _confirmed(events: list[dict]) -> dict:
    return next(e for e in events if e.get("guard") == "confirmed")


def test_a_confirmed_call_of_the_seventeenth_caller_of_a_session_is_in_the_file(tmp_path):
    with rig(tmp_path, limits={"callers": 40}) as shop:
        for number in range(16):
            shop.send(rpc("ping", number=number), A, who=f"Authorization: Bearer rider-{number}")
        last = "Authorization: Bearer rider-17"
        token = shop.hold(call(number=50), A, who=last)
        shop.send(with_token(call(number=51), token), A, who=last)
        assert len(shop.shop.ran) == 1
    found = [e for events in events_of(tmp_path) for e in events if e["kind"] == "request"]
    assert [e.get("guard") for e in found if e.get("method") == "tools/call"] == [
        "held",
        "confirmed",
    ]


def test_a_confirmed_call_that_ran_while_its_session_ended_is_in_a_file(tmp_path):
    from http_guard_support import rig as guarded
    from http_proxy_support import ask as raw
    from http_proxy_support import request

    with guarded(tmp_path) as shop:
        shop.shop.answers[None] = None
        shop.send(rpc("ping", number=0), A)
        token = shop.hold(call(number=1), A)
        old = shop.guard._read

        def slow(headers, body, *rest):
            if b"slow" in body:
                time.sleep(1)
            return old(headers, body, *rest)

        shop.guard._read = slow
        done = []
        slow_one = threading.Thread(target=lambda: shop.send(rpc("ping", {"slow": 1}, number=5), A))
        slow_one.start()
        time.sleep(0.2)
        confirm = threading.Thread(
            target=lambda: done.append(shop.send(with_token(call(number=20), token), A))
        )
        confirm.start()
        time.sleep(0.2)
        assert raw(shop.port, request("DELETE", "/mcp", RIDER, A)).status == 200
        confirm.join(30)
        slow_one.join(30)
        assert done[0].status == 200 and len(shop.shop.ran) == 1
    assert any(
        e.get("guard") == "confirmed"
        for events in events_of(tmp_path)
        for e in events
        if e["kind"] == "request"
    )


CAPS = (3000, 3090, 3190)


@pytest.mark.parametrize("cap", CAPS)
def test_a_held_and_a_confirmed_call_are_each_in_one_file_where_the_file_turns(tmp_path, cap):
    turned = 0
    for pings in range(0, 14):
        directory = tmp_path / str(pings)
        with rig(directory, trail={"max_file_bytes": cap}) as shop:
            shop.send(rpc("tools/list", number=1), A)
            for number in range(pings):
                shop.send(rpc("ping", number=10 + number), A)
            token = shop.hold(call(number=2), A)
            shop.send(with_token(call(number=3), token), A)
            shop.send(rpc("ping", number=9), A)
            shop.send(rpc("ping", number=8), A)
            assert len(shop.shop.ran) == 1
        files = events_of(directory)
        every = [
            (e["kind"], e["from"], e["id"])
            for events in files
            for e in events
            if e["kind"] in ("request", "response")
        ]
        assert len(every) == len(set(every)), (pings, every)
        assert ("request", "client", 2) in every and ("request", "client", 3) in every
        for events in files:
            kinds = {(e["kind"], e["id"]) for e in events if e["kind"] in ("request", "response")}
            for number in (2, 3):
                if ("response", number) in kinds:
                    assert ("request", number) in kinds, (pings, number)
        data = make_report(directory).data["guard"]
        assert (data["held"], data["confirmed"]) == (1, 1), pings
        turned += len(files) > 1
    assert turned
