"""A recording is closed only when all that it owes is told somewhere, and the last file that can
still speak is closed last. Through the real layer, in front of the scripted bike shop: whatever
goes wrong with the files, a confirmed call that ran at the shop is in the report as a call, or the
report says that its counts are not complete. Each of these ran in silence before."""

import errno
import threading

import pytest
from http_guard_support import OTHER, call, rig, rpc, with_token
from http_proxy_support import TRAILS, reply
from http_trail_support import wait_until
from test_proxy_http_recording import Slow

from vetlayer.proxy import http_trail
from vetlayer.record import Recorder
from vetlayer.report import make_report

SESS = "Mcp-Session-Id: s-A"
SESS2 = "Mcp-Session-Id: s-B"


def trail():
    return TRAILS[-1]


def idle(tr) -> None:
    """No request runs and the worker has nothing left. That it has nothing is not enough: the
    client has its answer a moment before the recording is told of it."""
    wait_until(lambda: not tr.flying and tr._done == tr._put, what="the worker")


def told(directory, shop) -> bool:
    """Whether what ran at the shop is counted, or the report says that it is not complete."""
    guard = make_report(directory).data.get("guard") or {}
    said = any(guard.get(k) for k in ("incomplete_sessions", "unsaid_sessions", "open_sessions"))
    return (guard.get("confirmed") or 0) >= len(shop.ran) or said


def confirmed_calls(s, first: int, count: int, *headers: str) -> None:
    for number in range(first, first + count):
        token = s.hold(call(number=number), *headers)
        s.send(with_token(call(number=number), token), *headers)


class FailsOnce(Recorder):
    """The first write of the answer of the server with a body fails, as a full disk does."""

    armed = False
    failed_once = False

    def _emit(self, data):
        if FailsOnce.armed and not FailsOnce.failed_once and b'"from":"server"' in data:
            if b'"kind":"response"' in data:
                FailsOnce.failed_once = True
                whole = self._file

                class Bad:
                    def write(self, data):
                        raise OSError(errno.ENOSPC, "zq")

                self._file = Bad()
                try:
                    super()._emit(data)
                finally:
                    self._file = whole
                return
        super()._emit(data)


def test_a_failed_write_of_an_answer_then_confirmed_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", FailsOnce)
    FailsOnce.armed, FailsOnce.failed_once = False, False
    with rig(tmp_path) as s:
        s.send(rpc("tools/list", {}, 1))
        tr = trail()
        confirmed_calls(s, 2, 1)
        idle(tr)
        FailsOnce.armed = True
        s.send(rpc("ping", None, 3))
        idle(tr)
        confirmed_calls(s, 50, 3)
        shop = s.shop
    assert told(tmp_path, shop)


def full_for(s, size: int, cap: int) -> None:
    """Fill the one open file until `size` bytes no longer fit. Each notification is one line,
    smaller than `size`, and has no answer: an answer that fills the file closes it, and then no
    recording is open before the next request."""
    tr, before = trail(), None
    s.shop.answers["notifications/zq"] = reply("202 Accepted")
    while True:
        idle(tr)
        (group,) = tr._groups.values()
        assert before in (None, group), "the file was full too early"
        before = group
        if cap - group.recorder.written - 512 - group.recorder._reserve < size:
            return
        s.send({"jsonrpc": "2.0", "method": "notifications/zq"})


@pytest.mark.parametrize("why", ["disk", "budget", "open_fails", "too_many_files"])
def test_the_file_fills_at_the_confirmed_call_and_no_next_opens(tmp_path, why, monkeypatch):
    with rig(tmp_path, trail={"max_file_bytes": 3000}) as s:
        tr = trail()
        s.send(rpc("tools/list", {}, 1))
        token = s.hold(call(number=2))
        full_for(s, 185, 3000)
        if why == "disk":
            tr._free = lambda directory: 0
        if why == "budget":
            tr._budget = tr._total + 185 + 2048 + 20
        if why in ("open_fails", "too_many_files"):

            def bad(self, directory):
                raise OSError(errno.EMFILE if why == "too_many_files" else errno.EACCES, "zq")

            monkeypatch.setattr(Recorder, "_open", bad)
        s.send(with_token(call(number=2), token))
        idle(tr)
        shop = s.shop
    assert told(tmp_path, shop)


def test_the_rollover_when_the_disk_is_low(tmp_path):
    with rig(tmp_path, trail={"max_file_bytes": 3000}) as s:
        tr = trail()
        s.send(rpc("tools/list", {}, 1))
        token = s.hold(call(number=2))
        full_for(s, 185, 3000)
        tr._free = lambda directory: 0
        s.send(with_token(call(number=2), token))
        confirmed_calls(s, 50, 3)
        idle(tr)
        assert tr._stop is not None and tr._stop.cause == "disk_low"
        shop = s.shop
    assert told(tmp_path, shop)


@pytest.mark.parametrize("why", ["ok", "disk", "files", "write"])
def test_a_word_waits_for_the_end_and_the_last_file_cannot_be_opened(tmp_path, why, monkeypatch):
    """As many recordings as may be open are open and busy: the confirmed call of one more session
    waits by its word."""
    with rig(tmp_path, trail={"recordings": 1}) as s:
        tr = trail()
        s.send(rpc("ping", None, 1), SESS2, who=OTHER)
        confirmed_calls(s, 2, 1, SESS)
        idle(tr)

        def bad(self, directory):
            raise OSError(errno.EMFILE if why == "files" else errno.EACCES, "zq")

        if why == "disk":
            tr._free = lambda directory: 0
        if why in ("files", "write"):
            monkeypatch.setattr(Recorder, "_open", bad)
        shop = s.shop
    assert told(tmp_path, shop)


def test_the_note_of_a_stop_does_not_fit(tmp_path):
    with rig(tmp_path, trail={"max_file_bytes": 4000}) as s:
        tr = trail()
        s.send(rpc("tools/list", {}, 1))
        full_for(s, 130, 4000)
        tr._free = lambda directory: 0
        tr._looked = -1e9
        confirmed_calls(s, 50, 3)
        shop = s.shop
    assert told(tmp_path, shop)


@pytest.mark.parametrize("ran_back", ["200", "broken"])
@pytest.mark.parametrize("room", [1024, 2])
def test_the_words_overflow_while_the_session_is_not_open_yet(
    tmp_path, monkeypatch, room, ran_back
):
    """The worker stalls on another session; the queue and the room for words are full; the
    first request of the session still waits."""
    monkeypatch.setattr(http_trail, "Recorder", Slow)
    monkeypatch.setattr(Slow, "gate", threading.Event())
    monkeypatch.setattr(http_trail, "LOST_WORD_ROOM", room)
    with rig(tmp_path, trail={"jobs": 6, "finish": 20}) as s:
        s.send(rpc("ping", None, 1), SESS2, who=OTHER)
        s.send(rpc("tools/list", {}, 2), SESS)
        if ran_back == "broken":
            s.shop.answers["tools/call"] = lambda seen, conn: conn.close()
        confirmed_calls(s, 10, 6, SESS)
        shop = s.shop
        Slow.gate.set()
    assert told(tmp_path, shop)


@pytest.mark.parametrize("busy", [False, True])
def test_the_request_that_made_the_caller_known_was_lost(tmp_path, monkeypatch, busy):
    monkeypatch.setattr(http_trail, "Recorder", Slow)
    monkeypatch.setattr(Slow, "gate", threading.Event())
    Slow.gate.set()
    with rig(tmp_path, trail={"jobs": 3, "finish": 20}) as s:
        tr = trail()
        s.hold(call(number=1), SESS2)
        idle(tr)
        if busy:
            Slow.gate.clear()
            s.send(rpc("ping", None, 20), SESS2)
        s.send(rpc("ping", None, 2), SESS)  # the server accepts the caller in this session
        Slow.gate.set()
        idle(tr)
        token = s.hold(call(number=3), SESS)
        s.shop.answers["tools/call"] = lambda seen, conn: conn.close()
        s.send(with_token(call(number=3), token), SESS)
        idle(tr)
        shop = s.shop
    assert told(tmp_path, shop)
