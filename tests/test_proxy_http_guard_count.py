"""The guard's own count over HTTP: each recording ends with how many of its tool calls the guard
passed on, and the report compares that with the calls the recording shows. First every way in
which a call is not passed on, or is in no recording, and is not counted; then every way in which
one is passed on and the recording does not show it, which the count does; then the plain case.

A count that is lower than what a file shows means that the file was changed, or that a call was
written as confirmed and then refused: nothing else may make it so."""

import asyncio
import json
import os
from dataclasses import replace
from typing import Any

import pytest
from http_guard_support import (
    FORMS,
    OTHER,
    RIDER,
    SESSION,
    call,
    encoded,
    rig,
    rpc,
    text_of,
    with_answer,
    with_token,
)
from http_proxy_support import LAYERS, TRAILS, post, reply, sent
from http_trail_support import Sync, answer, desk, message, recordings, shown
from proxy_support import wait_until
from test_proxy_http_guard_refusals import SENTENCES
from test_proxy_http_require_recording import Flush, no_flush, sending, settled, strict

from vetlayer.proxy import http_trail
from vetlayer.report import SENTENCES as REPORT
from vetlayer.report import make_report

REFUSED = SENTENCES["not_recorded"]
OPEN = {"session": "s-1", "caller": "a"}
WAIT = 30.0


def counts(files: list[list[dict]]) -> list[int | None]:
    """What the closing line of each recording says that the guard passed on."""
    return [events[-1].get("guard_passed_on") for events in files]


def tcall(number: int = 1, name: str = "get_ticket", **more: Any) -> bytes:
    return message(number, "tools/call", name=name, arguments={"ticket_id": 7, **more})


@pytest.fixture
def sync(tmp_path, monkeypatch):
    def make(**limits) -> Sync:
        return Sync(tmp_path, monkeypatch, **limits)

    return make


def opened(at: Sync, number: int = 100, **who: str) -> None:
    who = who or {"gives": "s-1", "caller": "a"}
    at.ask(message(number), answer(number), **who)


def passes(at: Sync, body: bytes, word: str | None = None, status: int | None = 200, **who) -> None:
    """One whole exchange of a tool call that the guard passed on, unguarded without a `word`."""
    exchange = at.begin(body, withheld=True, **(who or OPEN))
    exchange.decided(word, call=True)
    if status is not None:
        exchange.answered(status, "json")
        exchange.part(answer(json.loads(body)["id"]))
    exchange.ended(whole=status is not None)


def closed(at: Sync) -> list[list[dict]]:
    """End the trail; the events of each recording, in the order in which they were opened."""
    at.trail._finish()
    assert at.trail.failures == 0
    return [
        [json.loads(line) for line in b"".join(made._file.parts).splitlines() if line]
        for made in at.made
    ]


class Refuses:
    """A file in memory that takes no line with this in it."""

    def __init__(self, file, mark: bytes) -> None:
        self.file, self.mark, self.parts = file, mark, file.parts

    def write(self, data) -> int:
        if self.mark in bytes(data):
            raise OSError(28, "zq")
        return self.file.write(data)

    def close(self) -> None:
        pass


# A call that is not passed on


def test_what_the_guard_holds_or_refuses_is_not_counted(tmp_path):
    with rig(tmp_path, config={"max_calls": 1}) as shop:
        first = call(number=2)
        token = shop.hold(first)
        shop.send(with_token(call({"ticket_id": 9}, number=3), token))  # of another call
        shop.send(with_token(first, "zq-unknown"))
        form = call(number=4, _meta=FORMS)
        shop.send(with_answer(form, shop.ask(form), {"action": "decline"}))
        shop.send([rpc("ping", number=8), call(number=9)])
        shop.send(call(name="Delete_Ticket", number=5))
        shop.send(call(name="get_ticket", number=6))
        shop.send(call(name="get_ticket", number=7))  # over the limit of calls
        assert len(shop.shop.ran) == 1
    (events,) = recordings(tmp_path)
    assert counts([events]) == [1] == [shown(events)]


def test_what_is_no_tool_call_is_not_counted(tmp_path):
    with rig(tmp_path) as shop:
        for method in ("ping", "tools/list", "resources/list"):
            shop.send(rpc(method))
        shop.send({"jsonrpc": "2.0", "method": "notifications/cancelled"})
        shop.send({"jsonrpc": "2.0", "id": 5, "result": {}})
    assert counts(recordings(tmp_path)) == [0]


@pytest.mark.parametrize("status", ["401 Unauthorized", "403 Forbidden"])
@pytest.mark.parametrize("word", [None, "confirmed"])
def test_a_call_that_the_server_refuses_to_its_caller_is_in_no_recording_and_no_count(
    tmp_path, status, word
):
    """But a confirmed one whose caller has a place is in its recording before the server says so,
    and is counted there."""
    with rig(tmp_path) as shop:
        shop.send(rpc("ping"))
        shop.shop.answers["tools/call"] = reply(
            status, "Content-Type: application/json", body=b"{}"
        )
        if word is None:
            shop.send(call(name="get_ticket"))
        else:
            shop.send(with_token(call(), shop.hold()))
        assert len(shop.shop.ran) == 1
    (events,) = recordings(tmp_path)
    assert counts([events]) == [int(word is not None)] == [shown(events)]


def test_a_confirmed_call_of_a_caller_without_a_place_that_the_server_refuses(sync):
    at = sync()
    opened(at)
    passes(at, tcall(2, "delete_ticket"), "confirmed", 401, session="s-1", caller="b")
    passes(at, tcall(3), None, 500, session="s-1", caller="b")
    files = closed(at)
    assert counts(files) == [0]


@pytest.mark.parametrize("next_file", [False, True])
def test_a_call_that_was_written_as_confirmed_and_not_flushed_is_not_counted(
    tmp_path, monkeypatch, next_file
):
    """The file says `confirmed` and the server got nothing. The count does not have the call, and
    the report says why a recording can show more than the count."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        if next_file:
            (group,) = TRAILS[-1]._groups.values()
            group.recorder._max_file_bytes = group.recorder.written + 512 + group.recorder._reserve
        monkeypatch.setattr(os, "fsync", no_flush)
        assert text_of(shop.send(with_token(call(number=2), token))) == REFUSED
        assert shop.shop.ran == []
    files = recordings(tmp_path)
    assert set(counts(files)) == {0} and sum(map(shown, files)) == 1
    found = make_report(tmp_path).data["guard"]["guard_count"]
    assert (found["recorded_beyond"], found["not_recorded"]) == (1, 0)


def test_a_call_that_is_too_large_to_be_recorded_first_is_not_counted(tmp_path):
    """Its message is over the limit, so it is told as lost and refused."""
    with strict(tmp_path) as shop:
        message = call({"ticket_id": 7, "note": "zq" * 600})
        token = shop.hold(message)
        settled(TRAILS[-1])
        TRAILS[-1].limits = replace(TRAILS[-1].limits, message=1000)
        assert text_of(shop.send(with_token(message, token))) == REFUSED
        assert shop.shop.ran == []
    (events,) = recordings(tmp_path)
    assert counts([events]) == [0] == [shown(events)]


def test_a_call_that_the_worker_wrote_too_late_is_not_counted(tmp_path, monkeypatch):
    """The time is up while the disk is at it, and the layer has refused the call."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        TRAILS[-1].limits = replace(TRAILS[-1].limits, confirm=0.3)  # not for the call above
        disk = Flush(monkeypatch)
        try:
            assert text_of(shop.send(with_token(call(number=2), token))) == REFUSED
        finally:
            disk.gate.set()
        settled(TRAILS[-1])
        assert shop.shop.ran == []
    (events,) = recordings(tmp_path)
    assert counts([events]) == [0] == [shown(events)]


def test_a_call_that_is_on_the_disk_when_the_proxy_ends_is_not_counted(tmp_path, monkeypatch):
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        with sending(shop, with_token(call(number=2), token)) as got:
            wait_until(disk.inside.is_set, WAIT, "the flush")
            LAYERS[-1].stop()
            wait_until(lambda: TRAILS[-1].ending, WAIT, "the end")
            disk.gate.set()
        assert [text_of(one) for one in got] == [REFUSED]
        assert shop.shop.ran == []
    (events,) = recordings(tmp_path)
    assert counts([events]) == [0] == [shown(events)]


def test_a_call_whose_client_leaves_while_the_disk_takes_it_is_not_counted(tmp_path, monkeypatch):
    """The disk works. The file says `confirmed`, nobody is there to be answered, and the report
    names this among the reasons why a recording can show more than the count."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        body = encoded(with_token(call(number=2), token))
        with sent(shop.port, post("/mcp", "Content-Type: application/json", RIDER, body=body)):
            wait_until(disk.inside.is_set, WAIT, "the flush")
        wait_until(lambda: TRAILS[-1].waits == 0, WAIT, "the end of the waiting")
        disk.gate.set()
        settled(TRAILS[-1])
        assert shop.shop.ran == []
    (events,) = recordings(tmp_path)
    assert (counts([events]), shown(events)) == ([0], 1)
    assert make_report(tmp_path).data["guard"]["guard_count"]["recorded_beyond"] == 1


def test_the_report_says_when_a_recording_shows_more():
    assert REPORT["guard_count_beyond"] == (
        "Of the calls that belong to a session's recording, the proxy counts each one its guard "
        "passed on, also when its line could not be written. So a recording shows more calls "
        "passed on than the guard's count only when its session file was changed after the proxy "
        "wrote it, or holds more than the proxy wrote, or, over HTTP with require_recording, when "
        "a call was written as confirmed and then refused: the disk did not take it in time, the "
        "client had left, or the proxy was ending."
    )


def test_a_call_that_is_taken_back_after_its_file_closed_is_not_taken_off_the_next_file(tmp_path):
    """The file has ended with the call in its count: the docstring says so. The next one of the
    same session keeps its own."""

    async def run(at) -> None:
        at.ask(message(1), answer(1), gives="s-1", caller="a")
        at.settle()
        waits = at.begin(tcall(2, "delete_ticket"), withheld=True, **OPEN)
        kept = asyncio.ensure_future(waits.on_record("confirmed", accepted=True))
        await asyncio.sleep(0)  # it is handed over, and the loop does nothing until the worker did
        at.ask(b"", method="DELETE", **OPEN)
        opened(at, 3)
        passes(at, tcall(4))
        at.settle()
        at.trail.ending = True
        assert await kept is False
        waits.ended(whole=True)

    with desk(tmp_path, guard=True) as at:
        asyncio.run(run(at))
        at.settle()
    assert counts(recordings(tmp_path)) == [1, 1]
    text = " ".join(http_trail.__doc__.split())
    assert "unless its file had ended before that" in text


def test_what_the_worker_says_in_time_counts_though_the_loop_hears_it_late(monkeypatch):
    """The worker and the relay cannot disagree about whether a call goes on."""

    async def both() -> list[tuple[bool, bool]]:
        found = []
        for first in ("worker", "relay"):
            promise = http_trail._Promise()
            assert promise.begin()
            if first == "worker":
                counted = promise.settle(True)
                went = await promise.kept(0.0)
            else:
                went = await promise.kept(0.0)
                counted = promise.settle(True)
            found.append((counted, went))
        return found

    assert asyncio.run(both()) == [(True, True), (False, False)]


# A call that is passed on while its caller has no recording


def test_what_is_passed_on_while_recording_is_stopped_is_in_no_count(sync):
    """The note in the files says how many requests were missed. A confirmed call is told by its
    word in the next recording, and counted there."""
    at = sync(retry=60.0)
    opened(at)
    passes(at, tcall(1))
    at.disk.free = 0
    at.trail._looked = -1e9
    passes(at, tcall(2))
    passes(at, tcall(3))
    passes(at, tcall(4, "delete_ticket"), "confirmed")
    at.disk.free = 2**40
    at.mono.value += 100
    passes(at, tcall(5))
    files = closed(at)
    assert counts(files) == [1, 2] and [shown(events) for events in files] == [1, 2]


def test_the_short_file_that_says_a_stop_alone_counts_none(sync):
    at = sync()
    at.disk.free = 0
    passes(at, tcall(1), None, 200, caller="a")
    files = closed(at)
    assert counts(files) == [0]


# A call that is passed on and is not shown


def test_a_call_over_the_limit_of_a_message_is_counted_and_not_shown(sync):
    at = sync(message=2000)
    opened(at)
    passes(at, tcall(1, note="zq" * 2000))
    passes(at, tcall(2, "delete_ticket", note="zq" * 2000), "confirmed")
    at.ask(message(3, note="zq" * 2000), answer(3), **OPEN)  # no call
    (events,) = closed(at)
    assert counts([events]) == [2] and shown(events) == 1


@pytest.mark.parametrize("word", [None, "confirmed"])
def test_calls_that_the_queue_does_not_take_are_counted_each(sync, word):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    for number in range(5):
        passes(at, tcall(number, "delete_ticket" if word else "get_ticket"), word)
    at.ask(message(9), answer(9), **OPEN)  # lost too, and no call
    at.refuse = set()
    (events,) = closed(at)
    assert counts([events]) == [5] and shown(events) == (5 if word else 0)


@pytest.mark.parametrize("word, cause", [("held", None), ("refused", "cap")])
def test_a_lost_call_that_was_held_or_refused_is_told_and_not_counted(sync, word, cause):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    at.decide(tcall(1, "delete_ticket"), word, cause, accepted=True, **OPEN)
    at.refuse = set()
    (events,) = closed(at)
    assert [e["guard"] for e in events if "guard" in e and e["kind"] == "other"] == [word]
    assert counts([events]) == [0]


def test_calls_lost_before_their_recording_opens_are_counted_in_it_once(sync):
    at = sync()
    at.refuse = {"request"}
    for number in range(3):
        passes(at, tcall(number), None, 200, caller="a")
    at.refuse = set()
    at.trail._tell_drops()
    assert at.made == []
    opened(at, caller="a")
    at.trail._close(at.trail._groups[at.key("caller", "a")])
    opened(at, caller="a")
    assert counts(closed(at)) == [3, 0]


def test_a_lost_call_that_nobody_knows_whose_it_was_is_counted_in_one_recording(sync):
    """Every open recording is told of something missing, and the counts add up to the calls."""
    at = sync(jobs=1)
    opened(at)
    opened(at, caller="z")
    at.refuse = {"request"}
    for who in ("b", "c", "d"):
        passes(at, tcall(1), None, 200, caller=who)
    at.refuse = set()
    at.trail._tell_drops()
    opened(at, caller="b")
    files = closed(at)
    assert sum(counts(files)) == 3 and sum(map(shown, files)) == 0


def test_lost_calls_that_nobody_knows_whose_they_were_wait_for_the_next_recording(sync):
    at = sync(jobs=1)
    at.refuse = {"request"}
    for who in ("b", "c", "d"):
        passes(at, tcall(1), None, 200, caller=who)
    at.refuse = set()
    at.trail._tell_drops()
    assert at.made == []
    opened(at, caller="z")
    opened(at, caller="y")
    opened(at, caller="b")
    assert counts(closed(at)) == [2, 0, 1]


def test_a_lost_word_that_cannot_be_written_is_a_mark_and_is_not_counted(sync):
    at = sync()
    opened(at)
    at.made[0]._file = Refuses(at.made[0]._file, b'"reason":"lost"')
    at.refuse = {"request"}
    passes(at, tcall(1, "delete_ticket"), "confirmed")
    at.refuse = set()
    events = closed(at)[0]
    assert events[-1]["guard_unwritten"] == 1
    assert counts([events]) == [0] == [shown(events)]


def test_a_call_that_no_recording_hears_of_stays_out_of_every_count(sync):
    at = sync()
    opened(at)
    at.refuse = {"request"}
    passes(at, tcall(1), None, 500, session="s-1", caller="b")  # nobody accepted this caller
    at.refuse = set()
    assert counts(closed(at)) == [0]


@pytest.mark.parametrize("word", [None, "confirmed"])
def test_a_call_whose_line_cannot_be_written_is_counted_in_the_file_that_missed_it(sync, word):
    at = sync()
    opened(at)
    at.made[0]._file = Refuses(at.made[0]._file, b"tools/call")
    passes(at, tcall(1, "delete_ticket" if word else "get_ticket"), word)
    events = closed(at)[0]
    assert counts([events]) == [1]


# Files that fill up


@pytest.mark.parametrize("word", [None, "confirmed"])
def test_each_call_is_counted_in_the_one_file_it_is_in(tmp_path, monkeypatch, word):
    """Whatever event fills the file."""
    turned = 0
    for cap in range(1500, 4200, 90):
        with monkeypatch.context() as patch:
            at = Sync(tmp_path, patch, options={"max_file_bytes": cap})
            opened(at)
            for number in range(1, 7):
                passes(at, tcall(number, "delete_ticket" if word else "get_ticket"), word)
            files = closed(at)
        turned += len(files) > 1
        assert counts(files) == [shown(events) for events in files], cap
        assert sum(counts(files)) == 6, cap
    assert turned > 10


def test_a_call_that_no_next_file_can_take_is_counted_in_the_full_one(sync):
    at = sync(options={"max_file_bytes": 4000})
    opened(at)
    at.made[0]._max_file_bytes = at.made[0].written + 512 + at.made[0]._reserve
    at.trail._open = lambda key, ending=False: None
    passes(at, tcall(1, "delete_ticket"), "confirmed")
    (events,) = closed(at)
    assert counts([events]) == [1] == [shown(events)]


def test_with_require_recording_a_call_is_counted_in_the_next_file_when_it_fills_one(tmp_path):
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        (group,) = TRAILS[-1]._groups.values()
        group.recorder._max_file_bytes = group.recorder.written + 512 + group.recorder._reserve
        shop.send(with_token(call(number=2), token))
        assert len(shop.shop.ran) == 1
    files = recordings(tmp_path)
    assert counts(files) == [0, 1] == [shown(events) for events in files]


# The plain case, and the report


@pytest.mark.parametrize("made", [rig, strict])
def test_the_count_is_that_of_the_calls_the_server_got(tmp_path, made):
    with made(tmp_path) as shop:
        for who in ({}, {"who": OTHER}):
            shop.send(rpc("tools/list"), **who)
            shop.send(call(name="get_ticket", number=3), **who)
            shop.send(with_token(call(number=4), shop.hold(**who)), **who)
            form = call(number=5, _meta=FORMS)
            shop.send(with_answer(form, shop.ask(form, **who)), **who)
        shop.send(rpc("ping"), SESSION)
        shop.send(call(name="get_ticket", number=6), SESSION)
        assert len(shop.shop.ran) == 7
    files = recordings(tmp_path)
    assert counts(files) == [3, 3, 1] == [shown(events) for events in files]
    guard = make_report(tmp_path).data["guard"]
    assert guard["sessions"] == 3 and "guard_count" not in guard


def test_the_report_says_how_many_more_calls_the_guard_counted(tmp_path):
    with rig(tmp_path, trail={"message": 3000}) as shop:
        shop.send(rpc("ping"))
        shop.send(call({"ticket_id": 7, "note": "zq" * 3000}, name="get_ticket"))
        shop.send(call(name="get_ticket"))
        assert len(shop.shop.ran) == 2
    guard = make_report(tmp_path).data["guard"]
    found = guard["guard_count"]
    assert (found["passed_on_by_guard"], found["passed_on_recorded"]) == (2, 1)
    assert (found["not_recorded"], found["sessions_without_count"]) == (1, 0)
    assert guard["unsaid_sessions_with_count"] == 1


def test_a_layer_without_a_guard_writes_no_count(sync):
    at = sync(guard=False)
    opened(at)
    at.ask(tcall(1), answer(1), **OPEN)
    (events,) = closed(at)
    assert "guard_passed_on" not in events[-1] and events[-1]["dropped"] == 0


def test_the_text_says_what_the_count_is_of():
    text = " ".join(http_trail.__doc__.split())
    section = text.partition("**The guard's count.**")[2].partition("**What is not recorded.**")[0]
    for sentence in (
        "`guard_passed_on`",
        "A call that is in no recording is in no count",
        "a call that was written as `confirmed` and then refused is not in it",
    ):
        assert sentence in section, sentence
