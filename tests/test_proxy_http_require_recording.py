"""With `require_recording`, no guarded call goes on that is not recorded first: every way in which
it cannot be. A layer in front of the scripted bike shop, whose recording is broken in one way for
each test. The call that is to be held and the one that confirms it are both looked at, with the
token and with a form: the client gets the refusal, the server nothing, and no file and no later
recording says that the call was held or confirmed."""

import asyncio
import contextlib
import errno
import json
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
from http_guard_support import (
    FORMS,
    OTHER,
    RIDER,
    SESSION,
    Rig,
    call,
    encoded,
    rig,
    rpc,
    text_of,
    with_answer,
    with_token,
)
from http_proxy_support import LAYERS, TRAILS, ask, places, post, request, sent
from http_trail_support import recordings
from proxy_support import wait_until
from recording import tool
from test_proxy_http_guard_refusals import SENTENCES, together

from vetlayer.proxy import http, http_trail
from vetlayer.record import Allowlist, Recorder

REFUSED = SENTENCES["not_recorded"]
WAIT = 30.0  # for something that has to happen
HOWS = ("held", "confirmed", "form held", "form confirmed")


def strict(directory: Path | None, **options: Any):
    """A layer that requires a recording. Unless a test sets the limit, a call waits so long that
    only what the worker says ends it."""
    trail = {"confirm": WAIT, **options.pop("trail", {})}
    return rig(directory, require_recording=True, trail=trail, **options)


def words(directory: Path) -> list[tuple]:
    """What the files say that the guard decided, in no order: the word and the cause."""
    kinds = ("request", "other", "notification", "response")
    return [
        (event["guard"], event.get("cause"))
        for events in recordings(directory)
        for event in events
        if event["kind"] in kinds and "guard" in event
    ]


def settled(trail) -> None:
    wait_until(lambda: trail._done == trail._put, what="the worker")


def confirming(shop: Rig, message: dict) -> dict:
    """The confirmation of the call that the guard holds now, also when nobody was given its
    token: the last secret that was made is the token, or the end of the state of a form."""
    if "_meta" in message["params"]:
        return with_answer(message, "vetlayer-confirm:" + shop.secrets.made[-1])
    return with_token(message, shop.secrets.made[-1])


# The recorder of the tests whose worker is held up


class Gated(Recorder):
    """A recorder that waits inside `message` while `gate` is closed."""

    gate = threading.Event()
    inside = threading.Event()

    def message(self, *args, **options) -> None:
        if not Gated.gate.is_set():
            Gated.inside.set()
            assert Gated.gate.wait(WAIT)
        super().message(*args, **options)


@pytest.fixture(autouse=True)
def gated(monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", Gated)
    monkeypatch.setattr(Gated, "gate", threading.Event())
    monkeypatch.setattr(Gated, "inside", threading.Event())
    Gated.gate.set()
    yield
    Gated.gate.set()


def hold_up_the_worker(shop: Rig) -> None:
    """The worker is in the middle of a read of another caller, and stays there."""
    settled(TRAILS[-1])
    Gated.gate.clear()
    shop.send(rpc("ping"), who=OTHER)
    assert Gated.inside.wait(WAIT)


def limit_the_wait(seconds: float) -> None:
    """From now on a call waits at most this long for the recording. A test sets it after its
    setup, which needs the usual wait: on a slow machine the worker takes longer than a short
    limit to record the call that the setup holds."""
    trail = TRAILS[-1]
    trail.limits = replace(trail.limits, confirm=seconds)


# The faults


def nothing(*given: Any) -> None:
    pass


@dataclass
class Fault:
    """How recording is broken. `first` is run before the layer starts, `breaks` once the caller
    has a recording and, for a confirmation, once the call is held, and `heals` at the end.
    `early` breaks it before the call is held. `told` says that a file has the refusal."""

    first: Callable = nothing
    breaks: Callable = nothing
    heals: Callable = nothing
    early: bool = False
    told: bool = True
    message: dict = field(default_factory=call)
    trail: dict = field(default_factory=dict)


def bad_salt(directory: Path, monkeypatch) -> None:
    directory.mkdir()
    (directory / "salt").write_text("short")


def no_folder(directory: Path, monkeypatch) -> None:
    directory.write_text("a file")


def no_worker(directory: Path, monkeypatch) -> None:
    real = threading.Thread.start

    def start(thread) -> None:
        if thread.name == "vetlayer-proxy-trail":
            raise RuntimeError("zq: can't start new thread")
        real(thread)

    monkeypatch.setattr(threading.Thread, "start", start)


def off(shop, trail, monkeypatch) -> None:
    trail.off = True


def no_exchange(shop, trail, monkeypatch) -> None:
    def boom(*given):
        raise RuntimeError("zq")

    monkeypatch.setattr(http_trail, "_Exchange", boom)


def disk_low(shop, trail, monkeypatch) -> None:
    trail._free = lambda directory: 0
    trail._looked = -1e9


def budget_spent(shop, trail, monkeypatch) -> None:
    trail._budget = 1


class Refuses:
    """The file of a recorder that takes no line with one of these words in it."""

    def __init__(self, file, *marks: bytes) -> None:
        self.file, self.marks = file, marks

    def write(self, data) -> int:
        if any(mark in bytes(data) for mark in self.marks):
            raise OSError(errno.ENOSPC, "zq")
        return self.file.write(data)

    def __getattr__(self, name):
        return getattr(self.file, name)


def the_recorder(trail) -> Recorder:
    (group,) = trail._groups.values()
    return group.recorder


def stopped_by_a_write(shop, trail, monkeypatch) -> None:
    recorder = the_recorder(trail)
    recorder._file = Refuses(recorder._file, b"ping")
    shop.send(rpc("ping"))
    settled(trail)
    assert trail._stop is not None and trail._stop.cause == "write_failed"


def the_write_fails(shop, trail, monkeypatch) -> None:
    recorder = the_recorder(trail)
    recorder._file = Refuses(recorder._file, b"tools/call")


def queue_full(shop, trail, monkeypatch) -> None:
    hold_up_the_worker(shop)
    trail.limits = replace(trail.limits, jobs=1)


def queue_heavy(shop, trail, monkeypatch) -> None:
    hold_up_the_worker(shop)
    trail.limits = replace(trail.limits, bytes=1)


def open_gate(shop, trail) -> None:
    Gated.gate.set()


def another_took_the_place(shop, trail, monkeypatch) -> None:
    """One recording may be open, and it is that of another caller, who uses it."""
    trail.limits = replace(trail.limits, recordings=1, spare=0.0)
    shop.send(rpc("ping"), who=OTHER)
    settled(trail)
    assert len(trail._groups) == 1
    trail.limits = replace(trail.limits, spare=60.0)


NUMBERS = {"too_many_files": errno.EMFILE, "not_allowed": errno.EACCES}
FAILS_TO_OPEN: list[str] = []  # why the next recordings cannot be opened


@pytest.fixture(autouse=True)
def opening(monkeypatch):
    real = Recorder._open
    FAILS_TO_OPEN.clear()

    def opened(recorder, directory) -> None:
        if FAILS_TO_OPEN:
            raise OSError(NUMBERS[FAILS_TO_OPEN[0]], "zq")
        real(recorder, directory)

    monkeypatch.setattr(Recorder, "_open", opened)


def too_many_files(shop, trail, monkeypatch) -> None:
    another_took_the_place(shop, trail, monkeypatch)
    trail.limits = replace(trail.limits, recordings=100)
    FAILS_TO_OPEN.append("too_many_files")


def files_can_be_opened(shop, trail) -> None:
    FAILS_TO_OPEN.clear()


def small_messages(shop, trail, monkeypatch) -> None:
    trail.limits = replace(trail.limits, message=300)


NOTES = [f"note_{number}" for number in range(50)]
WIDE = call({name: "\u00e9" * 256 for name in NOTES})  # six characters each in the file


def fills_the_file(trail) -> None:
    """The file has room for the word of a lost call, and for no other event."""
    settled(trail)
    recorder = the_recorder(trail)
    recorder._max_file_bytes = recorder.written + 512 + recorder._reserve


def full_and_no_next(shop, trail, monkeypatch) -> None:
    fills_the_file(trail)
    FAILS_TO_OPEN.append("not_allowed")


def full_and_the_next_is_too_small(shop, trail, monkeypatch) -> None:
    fills_the_file(trail)
    trail._max_file_bytes = 1200


def session_ended(shop, trail, monkeypatch) -> None:
    """The worker hears of the end of the session before it has the request."""
    real = trail.submit

    def submit(job, always):
        if job[0] == "request" and job[1].word is not None:
            job[1].flight.ended = job[1].began + 1
        return real(job, always)

    trail.submit = submit


def long_queue(shop, trail, monkeypatch) -> None:
    hold_up_the_worker(shop)
    limit_the_wait(0.2)


def broken(what: str, at: Any = None) -> Callable:
    """A method of the trail, or of `at`, that raises."""

    def breaks(shop, trail, monkeypatch) -> None:
        def boom(*given, **options):
            raise RuntimeError("zq")

        monkeypatch.setattr(at or trail, what, boom)

    return breaks


LONG = call({"ticket_id": 7, "note": "zq-note" * 100})
FAULTS = {
    "a: the salt cannot be used": Fault(first=bad_salt, told=False),
    "a: the folder cannot be made": Fault(first=no_folder, told=False),
    "a: the worker does not start": Fault(first=no_worker, told=False),
    "a: it is off": Fault(breaks=off, told=False),
    "a: the exchange is not recorded": Fault(breaks=no_exchange, told=False),
    "b: the disk is low": Fault(breaks=disk_low, told=False),
    "b: the budget is spent": Fault(breaks=budget_spent),
    "b: a write failed before": Fault(breaks=stopped_by_a_write, told=False),
    "c: this write fails": Fault(breaks=the_write_fails, told=False),
    "d: too many jobs": Fault(breaks=queue_full, heals=open_gate),
    "d: too many bytes": Fault(breaks=queue_heavy, heals=open_gate),
    "e: too many recordings": Fault(breaks=another_took_the_place),
    "e: too many files": Fault(breaks=too_many_files, heals=files_can_be_opened),
    "g: the body is too long": Fault(breaks=small_messages, message=LONG),
    "g: the event is too long": Fault(
        early=True,
        message=WIDE,
        trail={"allowlist": Allowlist.parse([f"delete_ticket:args.{name}" for name in NOTES])},
    ),
    "h: full, and no next file opens": Fault(breaks=full_and_no_next),
    "h: full, and the next is too small": Fault(breaks=full_and_the_next_is_too_small),
    "i: the session ended": Fault(breaks=session_ended),
    "j: a long queue": Fault(breaks=long_queue, heals=open_gate),
    "k: the recorder raises": Fault(breaks=broken("message", Gated)),
    "k: the worker raises": Fault(breaks=broken("_request"), told=False),
    "k: the worker raises before it": Fault(breaks=broken("_tell_drops"), told=False),
    "k: the queue raises": Fault(breaks=broken("submit"), told=False),
    "k: the loop raises": Fault(breaks=broken("step"), told=False),
}


@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("name", FAULTS)
def test_a_call_that_is_not_recorded_first_is_refused(tmp_path, monkeypatch, name, how):
    fault, directory = FAULTS[name], tmp_path / "d"
    message = fault.message
    if how.startswith("form"):
        message = {**message, "params": {**message["params"], "_meta": FORMS}}
    fault.first(directory, monkeypatch)
    with strict(directory, trail=fault.trail) as shop:
        trail = TRAILS[-1]
        listed = {"tools": [tool("delete_ticket", NOTES)]}
        shop.shop.answers["tools/list"] = answered(listed)
        shop.send(rpc("tools/list"))
        early = fault.early or fault.first is not nothing
        if early:
            fault.breaks(shop, trail, monkeypatch)
        if how.endswith("confirmed"):
            shop.send(message)
            message = confirming(shop, message)
        if not early:
            if not trail.off:
                settled(trail)
            fault.breaks(shop, trail, monkeypatch)
        try:
            assert text_of(shop.send(message)) == REFUSED
        finally:
            fault.heals(shop, trail)
        assert shop.shop.ran == []
    found = words(directory)
    assert ("confirmed", None) not in found
    held_before = how.endswith("confirmed") and not early
    assert found.count(("held", None)) == held_before
    assert (("refused", "not_recorded") in found) == fault.told
    assert {cause for word, cause in found if word == "refused"} <= {"not_recorded"}


def answered(result: dict) -> Callable:
    """An answer of the shop with this result."""

    def answer(seen, connection) -> None:
        body = json.dumps({"jsonrpc": "2.0", "id": json.loads(seen.body)["id"], "result": result})
        head = f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}"
        connection.sendall(f"{head}\r\n\r\n{body}".encode())

    return answer


@pytest.mark.parametrize("how", HOWS)
def test_a_layer_without_a_recording_refuses_every_guarded_call(how):
    message = call(_meta=FORMS) if how.startswith("form") else call()
    with strict(None) as shop:
        if how.endswith("confirmed"):
            shop.send(message)
            message = confirming(shop, message)
        assert text_of(shop.send(message)) == REFUSED
        assert shop.shop.ran == []


@pytest.mark.parametrize("how", HOWS)
def test_a_call_does_not_wait_when_the_recording_goes_off_meanwhile(tmp_path, monkeypatch, how):
    """It goes off while the guard decides, and the worker with it: nobody would answer the call."""
    message = call(_meta=FORMS) if how.startswith("form") else call()
    with strict(tmp_path, trail={"confirm": 2 * WAIT}) as shop:
        if how.endswith("confirmed"):
            shop.send(message)
            message = confirming(shop, message)
        settled(TRAILS[-1])
        decide = http_trail._Exchange._decide

        def and_off(exchange, *given) -> None:
            TRAILS[-1].off = True
            decide(exchange, *given)

        monkeypatch.setattr(http_trail._Exchange, "_decide", and_off)
        began = time.monotonic()
        assert text_of(shop.send(message)) == REFUSED
        assert time.monotonic() - began < WAIT
        assert shop.shop.ran == []


# c: the flush


@pytest.mark.parametrize("how", ["confirmed", "form confirmed"])
def test_a_confirmed_call_whose_file_cannot_be_flushed_is_refused(tmp_path, monkeypatch, how):
    """The file can say `confirmed` then, for the line was written before the flush."""
    message = call(_meta=FORMS) if how.startswith("form") else call()
    with strict(tmp_path) as shop:
        shop.send(message)
        settled(TRAILS[-1])
        monkeypatch.setattr(os, "fsync", no_flush)
        assert text_of(shop.send(confirming(shop, message))) == REFUSED
        settled(TRAILS[-1])
        assert TRAILS[-1]._stop.cause == "write_failed"
        assert shop.shop.ran == []


def no_flush(descriptor) -> None:
    raise OSError(errno.EIO, "zq")


def test_a_flush_that_fails_in_the_next_file_stops_recording_at_once(tmp_path, monkeypatch, capfd):
    """The call filled its file and is the first of the next one. Recording has stopped before the
    call is answered, and not only when something else comes."""
    stopped, real = [], http_trail._Promise.settle

    def settle(promise, kept: bool) -> None:
        stopped.append((kept, TRAILS[-1]._stop is not None))
        real(promise, kept)

    monkeypatch.setattr(http_trail._Promise, "settle", settle)
    with strict(tmp_path) as shop:
        token = shop.hold()
        fills_the_file(TRAILS[-1])
        first = the_recorder(TRAILS[-1])
        stopped.clear()
        monkeypatch.setattr(os, "fsync", no_flush)
        assert text_of(shop.send(with_token(call(), token))) == REFUSED
        settled(TRAILS[-1])
        assert first.full and len(recordings(tmp_path)) == 2
        assert stopped[0] == (False, True)
        assert TRAILS[-1]._stop is not None and TRAILS[-1]._stop.cause == "write_failed"
        assert TRAILS[-1]._groups == {}
        assert shop.shop.ran == []
    assert capfd.readouterr().err.count("a recording could not be written") == 1


@pytest.mark.parametrize("how", ["confirmed", "form confirmed"])
@pytest.mark.parametrize("next_file", [False, True])
def test_a_removed_file_costs_only_its_own_call(tmp_path, monkeypatch, capfd, how, next_file):
    """Somebody removes the file of one caller, and only that recording ends. The word of the call
    is in the next one of this caller, which its next request opens; nobody else notices."""
    message = call(_meta=FORMS) if how.startswith("form") else call()
    with strict(tmp_path) as shop:
        trail = TRAILS[-1]
        shop.send(message)
        mine = confirming(shop, message)
        settled(trail)
        recorder = the_recorder(trail)
        shop.send(message, who=OTHER)
        theirs = confirming(shop, message)
        settled(trail)
        if next_file:  # the call fills its file, and it is the next that is gone
            recorder._max_file_bytes = recorder.written + 512 + recorder._reserve
            real = os.fsync

            def gone(descriptor) -> None:
                monkeypatch.setattr(os, "fsync", real)
                sorted((tmp_path / "sessions").iterdir())[-1].unlink()
                real(descriptor)

            monkeypatch.setattr(os, "fsync", gone)
        else:
            recorder.path.unlink()
        assert text_of(shop.send(mine)) == REFUSED
        settled(trail)
        assert shop.shop.ran == []
        assert trail._stop is None and len(trail._groups) == 1
        files = len(recordings(tmp_path))
        shop.send(theirs, who=OTHER)
        assert len(shop.shop.ran) == 1, "the call of the other caller was refused"
        shop.send(message)
        shop.send(confirming(shop, message))
        assert len(shop.shop.ran) == 2
        settled(trail)
        assert len(recordings(tmp_path)) == files + 1
    assert capfd.readouterr().err.count("recording has stopped") == 0
    found = words(tmp_path)
    assert found.count(("refused", "not_recorded")) == 1
    assert found.count(("confirmed", None)) == 2


@pytest.mark.parametrize(
    "how",
    [
        *("removed", "replaced", "folder moved", "folder removed", "a link"),
        *("emptied", "cut to half", "added to"),
    ],
)
def test_a_recording_that_is_not_where_the_report_looks_records_nothing_first(tmp_path, capfd, how):
    """Somebody moves the file or its folder away, or empties the file, cuts it or adds to it. The
    call is refused, and the next one opens a recording where it belongs. A folder that is reached
    through a link is where it belongs."""
    directory = tmp_path / "d"
    if how == "a link":
        (tmp_path / "real").mkdir(mode=0o700)
        directory.symlink_to(tmp_path / "real")
    with strict(directory) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        path = the_recorder(TRAILS[-1]).path
        if how == "removed":
            path.unlink()
        if how == "replaced":
            (tmp_path / "copy").write_bytes(path.read_bytes())
            (tmp_path / "copy").replace(path)
        if how == "folder moved":
            path.parent.rename(tmp_path / "old")
        if how == "folder removed":
            shutil.rmtree(path.parent)
        if how == "emptied":
            os.truncate(path, 0)
        if how == "cut to half":
            os.truncate(path, path.stat().st_size // 2)
        if how == "added to":
            with path.open("ab") as file:
                file.write(b"{}\n")
        answer = text_of_none(shop.send(with_token(call(), token)))
        assert (REFUSED in answer) == (how != "a link")
        assert len(shop.shop.ran) == (how == "a link")
        again = shop.hold(call(number=2))
        shop.send(with_token(call(number=2), again))
        assert shop.shop.ran[-1] == call(number=2)
        assert len(shop.shop.ran) == 1 + (how == "a link")
    assert "recording has stopped" not in capfd.readouterr().err
    if how in ("emptied", "cut to half", "added to"):
        path.unlink()  # what is left of it is no recording: the next one has to say it all
    found = words(directory)
    assert found[-2:] == [("held", None), ("confirmed", None)]
    assert found.count(("refused", "not_recorded")) == (how != "a link")


# f: a caller without a place


@pytest.mark.parametrize("form", [False, True])
def test_a_call_of_a_caller_without_a_place_in_the_recording_is_refused(tmp_path, form):
    """The guard knows the caller, and the server has not answered it in this session. It is not
    kept for the server either: nothing says later that it was confirmed."""
    message = call(_meta=FORMS) if form else call()
    with strict(tmp_path) as shop:
        shop.send(message)
        assert text_of(shop.send(confirming(shop, message), SESSION)) == REFUSED
        shop.send(rpc("ping"), who=None)
        assert text_of(shop.send(message, SESSION)) == REFUSED
        settled(TRAILS[-1])
        assert TRAILS[-1]._held == 0
        assert shop.shop.ran == []
        # A read that the server accepts gives the caller its place.
        shop.send(rpc("ping"), SESSION)
        assert text_of_none(shop.send(message, SESSION)) != REFUSED
        shop.send(confirming(shop, message), SESSION)
        assert len(shop.shop.ran) == 1
    found = words(tmp_path)
    assert sorted(found, key=str) == [("confirmed", None), ("held", None), ("held", None)]


def text_of_none(answer) -> str:
    """The text of an answer, whatever it is."""
    return answer.body.decode()


@pytest.mark.parametrize("form", [False, True])
def test_a_call_whose_session_was_deleted_meanwhile_is_refused(tmp_path, form):
    message = call(_meta=FORMS) if form else call()
    with strict(tmp_path) as shop:
        shop.send(message, SESSION)
        assert ask(shop.port, request("DELETE", "/mcp", RIDER, SESSION)).status == 200
        assert text_of(shop.send(confirming(shop, message), SESSION)) == REFUSED
        assert shop.shop.ran == []


# j and l: a call that waits


class Flush:
    """`os.fsync` that waits while `gate` is closed; `inside` says that it was called."""

    def __init__(self, monkeypatch) -> None:
        self.gate, self.inside = threading.Event(), threading.Event()
        real = os.fsync

        def fsync(descriptor):
            self.inside.set()
            assert self.gate.wait(WAIT)
            real(descriptor)

        monkeypatch.setattr(os, "fsync", fsync)


@contextlib.contextmanager
def sending(shop: Rig, message: dict, *headers: str, **who: Any):
    """A request that is sent in a thread; the answers it got, none when it broke off."""
    got: list = []

    def run() -> None:
        with contextlib.suppress(OSError, Exception):
            got.append(shop.send(message, *headers, **who))

    thread = threading.Thread(target=run)
    thread.start()
    try:
        yield got
    finally:
        thread.join(WAIT)
        assert not thread.is_alive()


def test_j_a_disk_that_hangs_is_not_waited_for_longer_than_the_limit(tmp_path, monkeypatch):
    """The worker is in the middle of it, so the file can say `confirmed`: the refusal of the layer
    is then the answer to that request."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        limit_the_wait(0.2)
        disk = Flush(monkeypatch)
        real = http_trail._Promise.kept

        async def kept(promise, seconds: float) -> bool:
            await asyncio.to_thread(disk.inside.wait, WAIT)  # the limit runs from then
            return await real(promise, seconds)

        monkeypatch.setattr(http_trail._Promise, "kept", kept)
        try:
            assert text_of(shop.send(with_token(call(number=2), token))) == REFUSED
            assert disk.inside.is_set()
        finally:
            disk.gate.set()
        settled(TRAILS[-1])
        assert shop.shop.ran == []
    (events,) = recordings(tmp_path)
    asked, said = [event for event in events if event.get("id") == 2]
    assert (asked["kind"], asked["guard"]) == ("request", "confirmed")
    assert (said["kind"], said["from"], said["ok"]) == ("response", "proxy", False)


def test_l_a_call_that_waits_when_the_proxy_ends_is_not_sent(tmp_path, monkeypatch):
    """The layer is told to end while the disk takes the call, and the disk has it before the layer
    has ended."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        with sending(shop, with_token(call(), token)) as got:
            wait_until(lambda: disk.inside.is_set() or shop.shop.ran, WAIT, "the flush")
            assert shop.shop.ran == [], "the call did not wait for the disk"
            LAYERS[-1].stop()
            disk.gate.set()
        assert [text_of(answer) for answer in got] == [REFUSED]
    assert shop.shop.ran == []


def test_l_a_call_that_still_waits_when_the_loop_ends_is_not_sent(tmp_path, monkeypatch):
    with strict(tmp_path, shutdown=1, trail={"finish": 0.1, "confirm": WAIT}) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        with sending(shop, with_token(call(), token)):
            wait_until(lambda: disk.inside.is_set() or shop.shop.ran, WAIT, "the flush")
            assert shop.shop.ran == [], "the call did not wait for the disk"
            LAYERS[-1].stop()
        assert TRAILS[-1].flying == {}
        disk.gate.set()
    assert shop.shop.ran == []


# How many may wait


def test_more_calls_than_may_wait_are_refused_at_once(tmp_path, monkeypatch):
    """The next one does not wait at all, and is told as refused. A place among those that wait is
    given back when the call goes on."""
    with strict(tmp_path, trail={"confirm": 10 * WAIT, "waiting": 2}) as shop:
        trail = TRAILS[-1]
        shop.send(rpc("ping"))
        hold_up_the_worker(shop)
        with sending(shop, call(number=2)) as one, sending(shop, call(number=3)) as two:
            wait_until(lambda: trail.waits == 2, WAIT, "the two calls")
            assert text_of(shop.send(call(number=4))) == REFUSED
            assert text_of(shop.send(call(number=5, _meta=FORMS))) == REFUSED
            assert one == two == []
            Gated.gate.set()
        assert all(text_of(answer) != REFUSED for answer in one + two)
        assert trail.waits == 0 and trail.waiters == {}
        assert text_of(shop.send(call(number=6))) != REFUSED
        assert trail.waits == 0 and trail.waiters == {} and trail.failures == 0
    asked = [e for events in recordings(tmp_path) for e in events if e["kind"] == "request"]
    found = {e["id"]: (e["guard"], e.get("cause")) for e in asked if "guard" in e}
    held, refused = ("held", None), ("refused", "not_recorded")
    assert found == {2: held, 3: held, 4: refused, 5: refused, 6: held}


@pytest.mark.parametrize("why", ["the limit", "a fault", "the queue", "the client leaves"])
def test_a_call_that_does_not_go_on_makes_room_for_another(tmp_path, monkeypatch, why):
    limit = 0.1 if why == "the limit" else 10 * WAIT
    with strict(tmp_path, trail={"confirm": limit, "waiting": 1}) as shop:
        trail = TRAILS[-1]
        shop.send(rpc("ping"))
        settled(trail)
        if why in ("the limit", "the client leaves"):
            hold_up_the_worker(shop)
        if why == "a fault":
            monkeypatch.setattr(http_trail, "_Promise", nothing_at_all)
        if why == "the queue":
            trail.submit = lambda job, always: False
        if why == "the client leaves":
            with sent(
                shop.port,
                post("/mcp", "Content-Type: application/json", RIDER, body=encoded(call())),
            ):
                wait_until(lambda: trail.waits == 1, WAIT, "the call")
            wait_until(lambda: trail.waits == 0, WAIT, "the room")
        else:
            assert text_of(shop.send(call())) == REFUSED
        assert trail.waits == 0 and trail.waiters == {}
        Gated.gate.set()


def nothing_at_all():
    raise RuntimeError("zq")


HEAD = ("/mcp", "Content-Type: application/json")


def test_one_caller_does_not_take_the_places_of_the_others(tmp_path, monkeypatch):
    """One caller has as many calls waiting as one may, on a disk that hangs. Its next one is
    refused at once, and the confirmation of another caller goes through when the disk answers."""
    with contextlib.ExitStack() as stack:
        shop = stack.enter_context(strict(tmp_path))
        trail = TRAILS[-1]
        theirs, token = shop.hold(who=OTHER), shop.hold()
        settled(trail)
        disk = Flush(monkeypatch)
        stack.callback(disk.gate.set)
        body = encoded(with_token(call(), token))
        stack.enter_context(sent(shop.port, post(*HEAD, RIDER, body=body)))
        assert disk.inside.wait(WAIT)
        for number in range(60):
            body = encoded(call({"ticket_id": number}, number=number + 10))
            stack.enter_context(sent(shop.port, post(*HEAD, RIDER, body=body)))
        wait_until(lambda: trail.waits == places()[0] == 50, WAIT, "the fifty that wait")
        assert text_of(shop.send(call())) == REFUSED
        with sending(shop, with_token(call(number=2), theirs), who=OTHER) as got:
            wait_until(lambda: trail.waits == 51 or got, WAIT, "the other caller")
            assert got == [], "the call of the other caller was refused"
            assert sorted(trail.waiters.values()) == [1, 50]
            disk.gate.set()
        assert [text_of_none(answer) for answer in got if REFUSED in text_of_none(answer)] == []
        assert call(number=2) in shop.shop.ran
        wait_until(lambda: trail.waits == 0, WAIT, "the calls")
        assert trail.waiters == {}


def test_the_caller_that_is_counted_is_the_one_of_the_guard(tmp_path):
    """The credential, also in several sessions; else the session; else all are one."""
    session, other = "Mcp-Session-Id: s-1", "Mcp-Session-Id: s-2"
    with strict(tmp_path, allow_anonymous=True, trail={"waiting_each": 1}) as shop:
        trail = TRAILS[-1]
        for who, heads in ((RIDER, (session,)), (RIDER, (other,)), (None, (session,))):
            shop.send(rpc("ping"), *heads, who=who)
        shop.send(rpc("ping"), who=None)
        hold_up_the_worker(shop)
        with contextlib.ExitStack() as stack:
            stack.callback(Gated.gate.set)
            for count, (who, heads) in enumerate(
                ((RIDER, (session,)), (None, (session,)), (None, (other,)), (None, ()))
            ):
                stack.enter_context(sending(shop, call(), *heads, who=who))
                wait_until(lambda n=count: trail.waits == n + 1, WAIT, "the call")
                stack.callback(Gated.gate.set)
            for who, heads in ((RIDER, (other,)), (RIDER, ()), (None, (session,)), (None, ())):
                assert text_of(shop.send(call(), *heads, who=who)) == REFUSED
            assert list(trail.waiters.values()) == [1] * 4
        assert trail.waits == 0 and trail.waiters == {}


def test_half_of_the_places_are_left_for_reads(tmp_path):
    """As many calls wait as may in all, of several callers. One more is refused, whoever sends it,
    and a read is answered."""
    http.raise_the_file_limit()
    with strict(tmp_path) as shop, contextlib.ExitStack() as stack:
        trail = TRAILS[-1]
        hold_up_the_worker(shop)
        stack.callback(Gated.gate.set)
        for number in range(250):
            who = f"Authorization: Bearer reader-{number // 50}"
            body = encoded(call({"ticket_id": number}, number=number))
            stack.enter_context(sent(shop.port, post(*HEAD, who, body=body)))
        wait_until(lambda: trail.waits == 250, WAIT, "the calls that wait")
        assert len(trail.waiters) == 5
        assert text_of(shop.send(call())) == REFUSED
        assert shop.send(rpc("ping")).status == 200
        wait_until(lambda: places()[0] == 250, WAIT, "the places of the two")
        assert trail.waits == 250 and http.Limits().posts == 500
    assert trail.waits == 0 and trail.waiters == {}


def test_many_callers_at_once_go_through_on_a_disk_that_works(tmp_path, monkeypatch):
    real = os.fsync

    def fsync(descriptor) -> None:
        threading.Event().wait(0.005)
        real(descriptor)

    http.raise_the_file_limit()
    with strict(tmp_path) as shop:
        callers = [f"Authorization: Bearer reader-{number}" for number in range(90)]
        tokens = [shop.hold(who=who) for who in callers]
        monkeypatch.setattr(os, "fsync", fsync)
        waiting = iter(list(zip(callers, tokens, strict=True)))

        def confirm() -> bool:
            who, token = next(waiting)
            return REFUSED not in text_of_none(shop.send(with_token(call(), token), who=who))

        assert together(90, confirm).count(True) == 90
        assert len(shop.shop.ran) == 90
        assert TRAILS[-1].waits == 0 and TRAILS[-1].waiters == {}


@pytest.mark.parametrize("how", HOWS)
def test_a_call_that_the_queue_does_not_take_is_refused_at_once(tmp_path, how):
    """Nobody will answer it, so it does not wait: the limit is ten times what the client waits."""
    message = call(_meta=FORMS) if how.startswith("form") else call()
    with strict(tmp_path, trail={"confirm": 10 * WAIT}) as shop:
        if how.endswith("confirmed"):
            shop.send(message)
            message = confirming(shop, message)
        settled(TRAILS[-1])
        TRAILS[-1].submit = lambda job, always: False
        began = time.monotonic()
        assert text_of(shop.send(message)) == REFUSED
        assert time.monotonic() - began < WAIT
        assert shop.shop.ran == []
