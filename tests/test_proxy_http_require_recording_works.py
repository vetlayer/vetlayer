"""With `require_recording`, a guarded call that is recorded goes on, and nothing else waits: what
is on the disk when the server gets a call, who goes on while the disk hangs, and what is said of
the calls that were refused."""

import asyncio
import errno
import json
import os
import random
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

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
from http_proxy_support import (
    LAYERS,
    TRAILS,
    ask,
    command,
    places,
    post,
    reply,
    request,
    sent,
    server,
)
from http_trail_support import notes, recordings
from proxy_support import wait_until
from test_proxy_http_guard_refusals import SENTENCES, together
from test_proxy_http_require_recording import (
    REFUSED,
    WAIT,
    Flush,
    Gated,
    Refuses,
    confirming,
    gated,  # noqa: F401  (a fixture)
    hold_up_the_worker,
    limit_the_wait,
    sending,
    settled,
    strict,
    the_recorder,
    words,
)
from test_proxy_http_start import EXPECTED

from vetlayer.guard import REFUSALS
from vetlayer.proxy import http, http_trail
from vetlayer.record import Recorder
from vetlayer.report import SENTENCES as SENTENCES_OF_THE_REPORT
from vetlayer.report import make_report, render_text

FORM_CALL = call(_meta=FORMS)
CONFIG = '[guard]\ntools = ["delete_ticket"]\nrequire_recording = true\n'


def on_file(directory: Path, number: int) -> list[str]:
    """The words of the requests with this id that the files have at this moment."""
    found = []
    for path in (directory / "sessions").glob("*.jsonl"):
        for line in path.read_bytes().split(b"\n"):
            event = json.loads(line) if line else {}
            if event.get("kind") == "request" and event["id"] == number and "guard" in event:
                found.append(event["guard"])
    return found


def ok(seen) -> bytes:
    number = json.loads(seen.body).get("id")
    body = json.dumps({"jsonrpc": "2.0", "id": number, "result": {"content": []}}).encode()
    return reply("200 OK", "Content-Type: application/json", body=body)


def ran(answer) -> bool:
    return b'"isError"' not in answer.body and answer.status == 200


# The order


@pytest.mark.parametrize("message", [call(number=2), {**FORM_CALL, "id": 2}], ids=["token", "form"])
@pytest.mark.parametrize(
    "who", [(RIDER,), (None, SESSION), (RIDER, SESSION), (None,)], ids=["r", "s", "rs", "nobody"]
)
def test_the_server_finds_the_confirmed_request_in_the_file_when_the_call_arrives(
    tmp_path, message, who
):
    """Whoever asks and however it is confirmed: by its `Authorization`, by its session, by both,
    or by neither with `allow_anonymous`."""
    who, *headers = who
    found = []

    def looks(seen, connection) -> None:
        found.append(on_file(tmp_path, 2))
        connection.sendall(ok(seen))

    with strict(tmp_path, allow_anonymous=who is None and not headers) as shop:
        shop.shop.answers["tools/call"] = looks
        shop.send(message, *headers, who=who)
        assert on_file(tmp_path, 2) == ["held"]  # nobody is asked about a call that has no place
        assert ran(shop.send(confirming(shop, message), *headers, who=who))
        assert len(shop.shop.ran) == 1
    assert found == [["held", "confirmed"]]
    assert words(tmp_path) == [("held", None), ("confirmed", None)]


def test_without_the_option_the_call_does_not_wait_for_the_file(tmp_path):
    """The other side of the test above: the worker stands still, and the call goes on."""
    found = []

    def looks(seen, connection) -> None:
        found.append(on_file(tmp_path, 2))
        connection.sendall(ok(seen))

    with rig(tmp_path) as shop:
        shop.shop.answers["tools/call"] = looks
        token = shop.hold(call(number=2))
        hold_up_the_worker(shop)
        assert ran(shop.send(with_token(call(number=2), token)))
        Gated.gate.set()
    assert found == [["held"]]
    assert ("confirmed", None) in words(tmp_path)


@pytest.mark.parametrize("option", [True, False])
def test_only_a_confirmed_call_has_the_disk_flushed_and_before_the_server_gets_it(
    tmp_path, monkeypatch, option
):
    flushed: list[int] = []
    at_arrival: list[list[int]] = []
    real = os.fsync

    def noted(descriptor) -> None:
        flushed.append(os.fstat(descriptor).st_ino)
        real(descriptor)

    def looks(seen, connection) -> None:
        at_arrival.append(list(flushed))
        connection.sendall(ok(seen))

    with rig(tmp_path, require_recording=option) as shop:
        shop.shop.answers["tools/call"] = looks
        shop.send(rpc("ping"))
        settled(TRAILS[-1])
        monkeypatch.setattr(os, "fsync", noted)
        ask(shop.port, request("DELETE", "/mcp", RIDER))
        shop.send(rpc("tools/list"))
        shop.send(call(name="get_ticket"))
        shop.send(with_token(call(), "zq"))  # refused by the guard
        token = shop.hold(call())
        settled(TRAILS[-1])
        assert flushed == []
        shop.send(with_token(call(), token))
        (path,) = (tmp_path / "sessions").glob("*.jsonl")
        file = path.stat().st_ino
        shop.send(rpc("ping"))
    assert flushed == ([file] if option else [])
    assert at_arrival == [[], flushed]


# Nobody else waits


def test_reads_get_their_answers_while_the_disk_hangs(tmp_path, monkeypatch):
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        with sending(shop, with_token(call(), token)) as got:
            assert disk.inside.wait(WAIT)
            numbers = iter(range(50))

            def read() -> bool:
                who = f"Authorization: Bearer reader-{next(numbers)}"
                return ran(shop.send(rpc("ping"), who=who))

            assert together(50, read) == [True] * 50
            assert ran(shop.send(rpc("ping")))
            assert ran(shop.send(call(name="get_ticket")))
            listed = shop.send(rpc("tools/list"))
            assert listed.status == 200
            assert not disk.gate.is_set() and got == []
            assert [message["params"]["name"] for message in shop.shop.ran] == ["get_ticket"]
            disk.gate.set()
        assert [ran(answer) for answer in got] == [True]
        assert len(shop.shop.ran) == 2


def test_of_two_calls_with_one_token_one_reaches_the_server(tmp_path, monkeypatch):
    """The second comes while the first waits for the disk."""
    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        with sending(shop, with_token(call(), token)) as got:
            assert disk.inside.wait(WAIT)
            assert text_of(shop.send(with_token(call(), token))) == REFUSALS["used"]
            assert shop.shop.ran == [] and got == []
            disk.gate.set()
        assert [ran(answer) for answer in got] == [True]
        assert len(shop.shop.ran) == 1


@pytest.mark.parametrize("begun", [True, False])
@pytest.mark.parametrize("form", [False, True])
def test_a_client_that_leaves_while_its_call_waits_leaves_nothing_behind(
    tmp_path, monkeypatch, begun, form
):
    """Neither a place among the requests, nor a turn of the guard, nor a task, nor a call that is
    kept. The file says that it was refused, unless the worker was in the middle of it."""
    loops = []
    real = http_trail._Promise.__init__

    def made(promise) -> None:
        real(promise)
        loops.append(promise._loop)

    monkeypatch.setattr(http_trail._Promise, "__init__", made)
    message = FORM_CALL if form else call()
    with strict(tmp_path) as shop:
        shop.send(message)
        settled(TRAILS[-1])
        tasks = len(asyncio.all_tasks(loops[0]))
        disk = Flush(monkeypatch)
        if not begun:
            hold_up_the_worker(shop)
        else:
            shop.send(rpc("ping"), who=OTHER)
        handed = TRAILS[-1]._put
        body = encoded(confirming(shop, message))
        with sent(shop.port, post("/mcp", "Content-Type: application/json", RIDER, body=body)):
            if begun:
                assert disk.inside.wait(WAIT)
            else:
                wait_until(lambda: TRAILS[-1]._put > handed, WAIT, "the call")
        wait_until(lambda: places() == (0, 0), WAIT, "the place")
        wait_until(lambda: len(asyncio.all_tasks(loops[0])) <= tasks, WAIT, "the tasks")
        assert shop.guard._turns == {} and TRAILS[-1].flying == {}
        disk.gate.set()
        Gated.gate.set()
        settled(TRAILS[-1])
        assert TRAILS[-1]._held == 0
        assert shop.shop.ran == []
    last = ("confirmed", None) if begun else ("refused", "not_recorded")
    assert words(tmp_path) == [("held", None), last]


# After recording could not go on


def test_a_guarded_call_goes_through_again_when_recording_starts_again(tmp_path):
    """The first of them starts it. The calls that were refused meanwhile are told as refused."""
    with strict(tmp_path) as shop:
        trail = TRAILS[-1]
        token = shop.hold()
        settled(trail)
        trail._free, trail._looked = lambda directory: 0, -1e9
        assert text_of(shop.send(with_token(call(), token))) == REFUSED
        assert text_of(shop.send(call())) == REFUSED
        assert text_of(shop.send(FORM_CALL)) == REFUSED
        assert text_of(shop.send(with_token(call(), token))) == REFUSALS["used"]
        trail._free, trail._stop.retry = lambda directory: 2**40, 0.0
        again = shop.hold()
        assert trail._stop is None
        assert ran(shop.send(with_token(call(), again)))
        assert shop.shop.ran == [call()]
    first, second = recordings(tmp_path)
    assert notes(first) == [{"what": "recording_stopped"}]
    assert notes(second)[0]["what"] == "recording_started_again"
    assert [(e["kind"], e.get("cause")) for e in second if e.get("guard") == "refused"] == [
        ("other", "not_recorded"),
        ("other", "not_recorded"),
        ("other", "not_recorded"),
        ("other", "used"),
    ]
    found = words(tmp_path)
    assert (found.count(("held", None)), found.count(("confirmed", None))) == (2, 1)
    guard = make_report(tmp_path).data["guard"]
    assert (guard["held"], guard["confirmed"], guard["refused"]) == (2, 1, 4)
    assert {"cause": "not_recorded", "calls": 3} in guard["refused_by_cause"]
    said = " ".join(render_text(make_report(tmp_path).data).split())
    assert "not_recorded: the call could not be recorded first, which require_recording" in said


@pytest.mark.parametrize("message", [call(), FORM_CALL], ids=["token", "form"])
def test_a_call_that_fills_its_file_is_recorded_in_the_next_and_goes_on(tmp_path, message):
    with strict(tmp_path) as shop:
        for held in (True, False):
            settled(TRAILS[-1])
            if TRAILS[-1]._groups:
                recorder = the_recorder(TRAILS[-1])
                recorder._max_file_bytes = recorder.written + 512 + recorder._reserve
            answer = shop.send(message if held else confirming(shop, message))
            assert held or ran(answer)
        assert len(shop.shop.ran) == 1
    first, second = recordings(tmp_path)
    assert first[-2]["kind"] == "truncated" or first[-3]["kind"] == "truncated"
    assert words(tmp_path) == [("held", None), ("confirmed", None)]


def test_a_refused_call_that_was_not_begun_has_the_refusal_as_its_answer(tmp_path):
    with strict(tmp_path) as shop:
        token = shop.hold()
        hold_up_the_worker(shop)
        limit_the_wait(0.1)
        assert text_of(shop.send(with_token(call(number=2), token))) == REFUSED
        Gated.gate.set()
    events = [e for events in recordings(tmp_path) for e in events if e.get("id") == 2]
    assert [(e["kind"], e["from"], e.get("cause")) for e in events] == [
        ("request", "client", "not_recorded"),
        ("response", "proxy", None),
    ]


# What is said


def test_the_first_call_that_is_refused_is_said_and_not_the_next(tmp_path, capfd):
    with strict(None) as shop:
        for _ in range(3):
            assert text_of(shop.send(call())) == REFUSED
        relay = LAYERS[-1]._server.config.app
        relay._told["not_recorded"] -= 3600
        shop.send(call())
    assert capfd.readouterr().err == 2 * (EXPECTED["not_recorded"] + "\n")


@pytest.mark.parametrize("option", [True, False])
@pytest.mark.parametrize("cause", ["disk_low", "budget_spent", "write_failed"])
def test_the_sentence_of_a_stop_says_what_is_true_for_guarded_calls(tmp_path, capfd, option, cause):
    with rig(tmp_path, require_recording=option) as shop:
        trail = TRAILS[-1]
        shop.send(rpc("ping"))
        settled(trail)
        if cause == "disk_low":
            trail._free, trail._looked = lambda directory: 0, -1e9
        elif cause == "budget_spent":
            trail._budget = 1
        else:
            recorder = the_recorder(trail)
            recorder._file = Refuses(recorder._file, b"ping")
        shop.send(rpc("ping"))
        settled(trail)
    sentence = http.STRICT[cause] if option else EXPECTED[cause]
    assert capfd.readouterr().err == sentence + "\n"
    assert ("calls of guarded tools are refused" in sentence) == option


MARK = "zq-value-of-an-argument"


@pytest.mark.parametrize("fault", ["none", "disk", "write", "late", "queue", "flush"])
def test_no_secret_and_no_value_is_in_a_file_or_on_stderr_or_in_the_refusal(
    tmp_path, monkeypatch, capfd, fault
):
    """The body that a call waits with has its token; what is told of a call that is refused has
    neither that nor a value."""
    refusals = []
    with strict(tmp_path) as shop:
        trail = TRAILS[-1]
        for message in (call({"ticket_id": MARK}), call({"ticket_id": MARK}, _meta=FORMS)):
            Gated.gate.set()
            limit_the_wait(WAIT)
            shop.send(message)
            settled(trail)
            if fault == "disk":
                trail._free, trail._looked = lambda directory: 0, -1e9
            if fault == "write" and trail._groups:
                recorder = the_recorder(trail)
                recorder._file = Refuses(recorder._file, b"tools/call")
            if fault == "late":
                hold_up_the_worker(shop)
                limit_the_wait(0.2)
            if fault == "queue":
                trail.submit = lambda job, always: False
            if fault == "flush":

                def fails(descriptor):
                    raise OSError(errno.EIO, MARK)

                monkeypatch.setattr(os, "fsync", fails)
            answer = shop.send(confirming(shop, message))
            if fault != "none":
                refusals.append(answer.body)
                assert text_of(answer) == REFUSED
        Gated.gate.set()
        secrets = [MARK, *shop.secrets.made]
        assert len(secrets) == 4
        assert len(shop.shop.ran) == (2 if fault == "none" else 0)
    files = b"".join(path.read_bytes() for path in (tmp_path / "sessions").iterdir())
    printed = "".join(capfd.readouterr()).encode()
    assert files and (fault == "none") == (printed == b"")
    for secret in secrets:
        for kept in (files, printed, *refusals):
            assert secret.encode() not in kept


def test_the_refusal_has_the_id_of_the_request_and_says_that_nothing_was_done():
    assert REFUSED.startswith("Nothing was done. ")
    assert "was not sent to the server" in REFUSED and REFUSED == SENTENCES["not_recorded"]
    assert REFUSED.endswith("A call that is too large to be recorded whole is refused each time.")
    with strict(None) as shop:
        for number in (5, "zq-5"):
            answer = shop.send(call(number=number))
            assert json.loads(answer.body)["id"] == number


# The command


def test_the_command_reads_the_key_and_keeps_to_it(tmp_path):
    """With a folder that takes recordings a call goes through, and with a salt that cannot be used
    none does."""
    seen = []

    def shop(got, connection) -> None:
        if b"tools/call" in got.body:
            seen.append(on_file(tmp_path / "good", 2))
        connection.sendall(ok(got))

    def said(port: int, message: dict) -> str:
        data = post("/mcp", "Content-Type: application/json", RIDER, body=encoded(message))
        return ask(port, data).body.decode()

    for name in ("good", "bad"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "config.toml").write_text(CONFIG)
    (tmp_path / "bad" / "salt").write_text("short")
    with server(shop) as upstream:
        with command(upstream.url, tmp_path / "good", "--require-guard") as proxy:
            held = said(proxy.port, call(number=2))
            token = held.partition("Confirmation token: ")[2].partition("\\n")[0]
            assert "isError" not in said(proxy.port, with_token(call(number=2), token))
            assert proxy.stop() == 143 and proxy.quiet
        assert seen == [["held", "confirmed"]]
        with command(upstream.url, tmp_path / "bad") as proxy:
            wait_until(lambda: proxy.err.count(b"\n") == 2, what="the sentence")
            for _ in range(2):
                assert json.loads(said(proxy.port, call()))["result"]["content"][0]["text"] == (
                    REFUSED
                )
            assert "isError" not in said(proxy.port, rpc("ping"))
            assert proxy.stop() == 143
            assert proxy.err.decode().splitlines()[1:] == [
                EXPECTED["salt_unusable"],
                EXPECTED["not_recorded"],
            ]
        assert len(seen) == 1


@pytest.mark.parametrize("option", [True, False])
def test_the_command_says_of_a_stop_what_is_true_for_guarded_calls(tmp_path, option):
    """The real command, whose folder has more than the config allows from the start."""
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / "old.jsonl").write_bytes(b"x" * 2**20)
    config = CONFIG if option else CONFIG.replace("true", "false")
    (tmp_path / "config.toml").write_text(config + "[record]\nmax_total_mb = 1\n")
    with server(lambda got, connection: connection.sendall(ok(got))) as upstream:
        with command(upstream.url, tmp_path) as proxy:
            body = encoded(rpc("ping"))
            assert ask(proxy.port, post("/mcp", "Content-Type: application/json", body=body))
            wait_until(lambda: proxy.err.count(b"\n") == 2, what="the sentence")
            proxy.stop()
    sentences = http.STRICT if option else http.DIAGNOSTICS
    assert proxy.err.decode().splitlines()[1] == sentences["budget_spent"].strip()


# What the report makes of it


def test_a_call_that_the_file_has_as_confirmed_and_the_layer_refused_is_a_refused_one(
    tmp_path, monkeypatch
):
    """The time was up while the worker was in the middle of it. The server did not get it."""
    with strict(tmp_path) as shop:
        shop.send(rpc("tools/list"))
        token = shop.hold()
        settled(TRAILS[-1])
        disk = Flush(monkeypatch)
        real = http_trail._Promise.kept

        async def kept(promise, seconds: float) -> bool:
            await asyncio.to_thread(disk.inside.wait, WAIT)
            return await real(promise, 0)

        monkeypatch.setattr(http_trail._Promise, "kept", kept)
        assert text_of(shop.send(with_token(call(number=2), token))) == REFUSED
        disk.gate.set()
        assert shop.shop.ran == []
    assert words(tmp_path) == [("held", None), ("confirmed", None)]
    data = make_report(tmp_path).data
    guard, totals = data["guard"], data["totals"]
    assert (guard["held"], guard["confirmed"], guard["refused"]) == (1, 0, 1)
    assert guard["refused_by_cause"] == [{"cause": "not_recorded", "calls": 1}]
    assert "confirmed_no_response" not in guard
    assert (totals["tool_calls"], totals["errors"], totals["no_response"]) == (0, 0, 0)
    assert totals["calls_answered_by_guard"] == 2


def test_a_confirmed_call_whose_flush_failed_is_said_to_be_perhaps_not_sent(tmp_path, monkeypatch):
    def fails(descriptor):
        raise OSError(errno.EIO, "zq")

    with strict(tmp_path) as shop:
        token = shop.hold()
        settled(TRAILS[-1])
        monkeypatch.setattr(os, "fsync", fails)
        assert text_of(shop.send(with_token(call(), token))) == REFUSED
    data = make_report(tmp_path).data
    assert data["guard"]["confirmed"] == data["guard"]["confirmed_no_response"] == 1
    assert SENTENCES_OF_THE_REPORT["guard_no_response"] in " ".join(render_text(data).split())


# When the worker cannot do it


def test_a_worker_that_gives_up_answers_the_calls_that_wait_at_once(tmp_path, monkeypatch):
    """A call that comes while the salt is read waits for the worker, which then finds that nothing
    can be recorded."""
    gate, real = threading.Event(), http_trail.load_salt

    def slow(directory):
        assert gate.wait(WAIT)
        (directory / "salt").write_text("short")
        return real(directory)

    monkeypatch.setattr(http_trail, "load_salt", slow)
    with strict(tmp_path, trail={"confirm": 10 * WAIT}) as shop:
        with sending(shop, call()) as got:
            wait_until(lambda: TRAILS[-1]._put, WAIT, "the call")
            gate.set()
        assert [text_of(answer) for answer in got] == [REFUSED]


@pytest.mark.parametrize("method", ["_request", "_tell_drops"])
def test_a_fault_of_the_worker_answers_the_call_that_waits_at_once(tmp_path, monkeypatch, method):
    def raises(*given):
        raise RuntimeError("zq")

    with strict(tmp_path, trail={"confirm": 10 * WAIT}) as shop:
        shop.send(rpc("ping", number=1))
        settled(TRAILS[-1])
        monkeypatch.setattr(TRAILS[-1], method, raises)
        assert text_of(shop.send(call())) == REFUSED
        monkeypatch.undo()


# Everything at once


@pytest.mark.parametrize("seed", range(6))
def test_no_call_reaches_the_server_that_the_file_does_not_have_whatever_happens(
    tmp_path, monkeypatch, seed
):
    """Callers that hold and confirm at the same time while writes and flushes fail, recordings
    fill up, the disk is low now and then, and the limit runs out. A call is known by the
    hash of its arguments: the recorder can write another id for one that is in use."""
    luck = random.Random(seed)
    lock = threading.Lock()
    trouble = threading.Event()
    trouble.set()

    def happens(chance: float) -> bool:
        with lock:
            return trouble.is_set() and luck.random() < chance

    def recorded(ticket: int) -> list[str]:
        lines = b"".join(path.read_bytes() for path in (tmp_path / "sessions").iterdir())
        events = [json.loads(line) for line in lines.split(b"\n") if line.endswith(b"}")]
        asked = [event for event in events if event["kind"] == "request" and "guard" in event]
        salt = SimpleNamespace(_salt=(tmp_path / "salt").read_bytes())
        its = Recorder._args_hash(salt, {"ticket_id": ticket})
        return [event["guard"] for event in asked if event["args_hash"] == its]

    class Unlucky(Recorder):
        def _emit(self, data: bytes) -> None:
            if happens(0.05):
                self._failed = self._torn = True  # as a write that the disk refuses
                raise OSError(errno.ENOSPC, "zq")
            super()._emit(data)

        def message(self, *args, **options) -> None:
            if happens(0.03):
                raise RuntimeError("zq")
            super().message(*args, **options)

    real = os.fsync

    def fsync(descriptor) -> None:
        if happens(0.1):
            raise OSError(errno.EIO, "zq")
        if happens(0.1):
            threading.Event().wait(0.03)
        real(descriptor)

    monkeypatch.setattr(http_trail, "Recorder", Unlucky)
    monkeypatch.setattr(os, "fsync", fsync)
    arrived: list[tuple[int, list[str]]] = []

    def looks(seen, connection) -> None:
        ticket = json.loads(seen.body)["params"]["arguments"]["ticket_id"]
        arrived.append((ticket, recorded(ticket)))
        connection.sendall(ok(seen))

    options = {
        "retry": 0.0,
        "look": 0.0,
        "recordings": 4,
        "spare": 0.0,
        "max_file_bytes": 9000,
    }
    numbers = iter(range(1, 10_000))
    with strict(tmp_path, trail=options) as shop:
        TRAILS[-1]._free = lambda directory: 0 if happens(0.02) else 2**40
        shop.shop.answers["tools/call"] = looks

        def client(name: int) -> dict:
            got = {"ran": 0, "refused": 0}  # each call is one of the two
            who = f"Authorization: Bearer rider-{name % 5}"
            for _ in range(12):
                with lock:
                    number = next(numbers)
                shop.send(rpc("ping", number=20_000 + number), who=who)
                message = call({"ticket_id": number}, number=number)
                text = text_of(shop.send(message, who=who))
                if text == REFUSED:
                    got["refused"] += 1
                    continue
                token = text.partition("Confirmation token: ")[2].partition("\n")[0]
                answer = shop.send(with_token(message, token), who=who)
                if ran(answer):
                    got["ran"] += 1
                else:
                    assert text_of(answer) == REFUSED
                    got["refused"] += 1
            assert sum(got.values()) == 12
            return got

        found: list[dict] = []
        # On a slow machine the first limits can refuse every call.
        for limit, jobs in ((0.02, 12), (0.1, 25), (0.5, 100), (2.5, 1000)):
            TRAILS[-1].limits = replace(TRAILS[-1].limits, confirm=limit, jobs=jobs)
            names = iter(range(8))
            found += together(8, lambda names=names: client(next(names)))
            settled(TRAILS[-1])
            if sum(got["ran"] for got in found) >= 4:
                break
        assert sum(got["ran"] for got in found) >= 1, "the random part refused every call"
        assert sum(got["refused"] for got in found) >= 1, "nothing went wrong"
        trouble.clear()  # and then a call goes through again
        TRAILS[-1].limits = replace(TRAILS[-1].limits, confirm=WAIT)
        assert ran(shop.send(with_token(call(), shop.hold())))
    assert [call for call in arrived if "confirmed" not in call[1]] == []
    assert len(arrived) == sum(got["ran"] for got in found) + 1


def test_a_layer_without_the_option_makes_no_promise(tmp_path, monkeypatch):
    """With the option off the path of a call is the one from before: nothing is made or awaited
    for it."""

    def never(*given):
        raise AssertionError("zq")

    monkeypatch.setattr(http_trail, "_Promise", never)
    monkeypatch.setattr(http_trail._Exchange, "on_record", never)
    with rig(tmp_path) as shop:
        assert ran(shop.send(with_token(call(), shop.hold())))
        assert ran(shop.send(with_answer(FORM_CALL, shop.ask())))
    assert words(tmp_path).count(("confirmed", None)) == 2


def test_the_limits_of_the_wait():
    limits = http_trail.TrailLimits()
    assert limits.confirm == 5.0
    assert limits.waiting_each == 50 and 2 * limits.waiting == http.Limits().posts
    assert http.Limits().quiet == limits.quiet


def test_what_the_wait_does_not_promise_is_written_down():
    text = " ".join(http_trail.__doc__.split())
    section = text.partition("**When a guarded call has to be recorded.**")[2]
    section = section.partition("**What is not recorded.**")[0]
    limits = http_trail.TrailLimits()
    for sentence in (
        f"for up to {limits.confirm:.0f} seconds (`TrailLimits.confirm`)",
        f"While {limits.recordings:,} recordings are open and in use, or as many as the process "
        "may have, the guarded calls of one more client are refused.",
        "The limit of that is a call that is in the file already when it is refused",
        "or somebody had cut the file at the end of a line, or added to it",
        "A file that somebody cut and filled up again to the same size is not noticed",
        "Other requests do not wait for the disk.",
        f"Up to {limits.waiting} calls (`TrailLimits.waiting`) wait at once, "
        f"{limits.waiting_each} of one caller (`TrailLimits.waiting_each`), and each of them holds "
        f"one of the {http.Limits().posts} places for POSTs meanwhile. One more is refused at "
        "once, on a disk that works too.",
        "`confirmed` in a file does not prove that the call ran.",
        "The entry of a new file in its folder is not flushed",
        "It can be lost, and the call has run then.",
        "On macOS that does not empty the drive's own cache",
        "A slow disk delays the recording of all other messages, never the messages",
    ):
        assert sentence in section, sentence
