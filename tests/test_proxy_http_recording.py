"""The relay over HTTP with its recording on: what is in the files, and that nothing the
recording does or fails to do can be seen by the client."""

import asyncio
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import pytest
from http_proxy_support import (
    LAST_CHUNK,
    OK,
    STREAM_HEAD,
    WAIT,
    Answer,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    command_words,
    forms,
    layer,
    post,
    reply,
    request,
    sent,
    server,
)
from http_trail_support import (
    NOTED,
    NOTICE,
    answer,
    event,
    message,
    ping,
    pong,
    recordings,
    refusal,
    said,
)
from proxy_support import UPSTREAM, kill_pid_file, proxy_argv, read_line, wait_until
from recording import BIKESHOP_TOOLS
from test_cli import invoke
from test_proxy_http_start import EXPECTED

from vetlayer.proxy import http, http_trail
from vetlayer.record import Recorder

JSON = "Content-Type: application/json"
SESSION = "Mcp-Session-Id: bikeshop-1"
ALICE, BOB = "Authorization: Bearer zq-alice", "Authorization: Bearer zq-bob"


def echo(seen, connection) -> None:
    """Answers each request with an empty result for its id."""
    number = json.loads(seen.body).get("id")
    connection.sendall(reply("200 OK", JSON, body=answer(number)))


def written(directory) -> int:
    """How many whole lines there are in all recordings."""
    return sum(path.read_bytes().count(b"\n") for path in directory.glob("sessions/*.jsonl"))


# The same script over both


def line(value: dict) -> str:
    return json.dumps(value)


CALL = {"jsonrpc": "2.0", "id": 4, "method": "tools/call"}
FIND = {"name": "search_tickets", "arguments": {"status": "open", "query": "zq-query"}}
FOUND = {"content": [{"type": "text", "text": "zq-text"}], "structuredContent": {"count": 3}}
WHO = {"name": "bikeshop", "version": "1.2"}
# What the client sends, and what the server says before the client goes on.
SCRIPT = [
    (
        message(1, "initialize", clientInfo={"name": "rider", "version": "7"}, capabilities={}),
        [answer(1, serverInfo=WHO, protocolVersion="2025-11-25", capabilities={"tools": {}})],
    ),
    (b'{"jsonrpc":"2.0","method":"notifications/initialized"}', []),
    (message(2, "tools/list"), [answer(2, tools=BIKESHOP_TOOLS)]),
    (line(CALL | {"id": 3, "params": FIND}).encode(), [NOTICE, answer(3, **FOUND)]),
    (
        line(CALL | {"params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}}}).encode(),
        [b'{"jsonrpc":"2.0","id":4,"error":{"code":-32001,"message":"zq-error"}}'],
    ),
    (message(5, "tools/call", name="fly", arguments={}), [message(1, "sampling/createMessage")]),
    (answer(1, role="assistant"), [answer(5, content=[], isError=True)]),
    (b'{"jsonrpc":"2.0","id":6,"id":7,"method":"ping"}', [answer(6)]),
    (message(8), [b'{"jsonrpc":"2.0","id":8,"result":{},"extra":1}']),
    (message(9), [answer(9)]),
]
CONFIG = '[record]\nkeep = ["*:args.status", "search_tickets:result.count"]\n'


def over_stdio(tmp_path) -> list[dict]:
    directory = tmp_path / "stdio"
    canned, pid = tmp_path / "canned.json", tmp_path / "upstream.pid"
    canned.write_text(json.dumps([b"\n".join(said).decode() for _, said in SCRIPT]))
    running = subprocess.Popen(
        proxy_argv(shlex.join([sys.executable, str(UPSTREAM), "canned"]), directory),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, "PROXY_CANNED": str(canned), "PROXY_PID_FILE": str(pid)},
    )
    try:
        for data, answers in SCRIPT:
            running.stdin.write(data + b"\n")
            running.stdin.flush()
            for expected in answers:
                assert read_line(running.stdout) == expected + b"\n"
        running.stdin.close()
        assert running.wait(WAIT) == 0
    finally:
        running.kill()
        running.wait(WAIT)
        running.stdout.close()
        kill_pid_file(pid)
    (events,) = recordings(directory)
    return events


def over_http(tmp_path, form: str) -> list[dict]:
    """The script with a session id. A request of the server comes on the stream that answers the
    call, and the client's answer to it is a POST of its own."""
    directory = tmp_path / form
    said = {data: answers for data, answers in SCRIPT}
    answered = threading.Event()

    def shop(seen, connection):
        answers = said.get(seen.body, [])
        if seen.method == "DELETE":
            connection.sendall(reply("200 OK"))
        elif b"sampling" in b"".join(answers):
            connection.sendall(STREAM_HEAD + chunk(event(*answers)))
            assert answered.wait(WAIT)
            last = said[message_after(seen.body)]
            connection.sendall(chunk(event(*last)) + LAST_CHUNK)
        elif not answers or b"assistant" in seen.body:
            connection.sendall(reply("202 Accepted", SESSION))
        elif form == "events" or len(answers) > 1:
            connection.sendall(STREAM_HEAD + chunk(event(*answers)) + LAST_CHUNK)
        else:
            connection.sendall(reply("200 OK", JSON, SESSION, body=answers[0]))

    def message_after(body: bytes) -> bytes:
        order = [data for data, _ in SCRIPT]
        return order[order.index(body) + 1]

    with server(shop) as upstream, command(upstream.url, directory) as proxy:
        first, waiting = post("/mcp", JSON, SESSION, body=SCRIPT[0][0]), None
        assert ask(proxy.port, first).status == 200
        for data, answers in SCRIPT[1:]:
            whole = post("/mcp", JSON, SESSION, body=data)
            if b"sampling" in b"".join(answers):
                waiting = socket.create_connection(("127.0.0.1", proxy.port), timeout=WAIT)
                waiting.sendall(whole)
                while b"sampling" not in waiting.recv(65536):
                    pass
            elif b"assistant" in data:
                assert ask(proxy.port, whole).status == 202
                answered.set()
                assert closed_or_ended(waiting)
            else:
                assert ask(proxy.port, whole).status in (200, 202)
        assert ask(proxy.port, request("DELETE", "/mcp", SESSION)).status == 200
        proxy.stop()
        assert proxy.quiet
    (events,) = recordings(directory)
    return events


def closed_or_ended(connection: socket.socket) -> bytes:
    got = b""
    with connection:
        while not got.endswith(LAST_CHUNK):
            got += connection.recv(65536)
    return got


def with_one_salt(tmp_path) -> None:
    """The hash of the arguments depends on the salt of the folder."""
    for name in ("stdio", "json", "events"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "config.toml").write_text(CONFIG)
        (tmp_path / name / "salt").write_bytes(bytes(range(32)))
        (tmp_path / name / "salt").chmod(0o600)


def comparable(events: list[dict]) -> list[dict]:
    dropped = {"t", "ms", "session", "transport"}
    return [{key: value for key, value in e.items() if key not in dropped} for e in events]


@pytest.mark.parametrize("form", ["json", "events"])
def test_the_same_script_over_stdio_and_over_http_gives_the_same_events(tmp_path, form):
    with_one_salt(tmp_path)
    stdio, http = over_stdio(tmp_path), over_http(tmp_path, form)
    assert (stdio[0]["transport"], http[0]["transport"]) == ("stdio", "http")
    assert len(http) == 23, "the script lost its events"
    # Over HTTP a message that is not plain stops the pairing of its own exchange only.
    (last_stdio, end_stdio), (last_http, end_http) = stdio[-2:], http[-2:]
    assert end_stdio["pairing_stopped"].pop("client")["cause"] == "parse"
    assert end_http["pairing_stopped"].pop("client") is None
    assert (last_stdio.pop("unpaired"), last_http.pop("method")) == ("gap", "ping")
    assert comparable(http) == comparable(stdio)
    calls = [e for e in http if e.get("method") == "tools/call" and e["kind"] == "request"]
    assert calls[0]["args"] == {"status": "open", "query": "<redacted:8>"}
    assert all("ms" in e for e in http if e["kind"] == "response" and "method" in e)


# In front of the file: which requests


def test_two_callers_at_once_do_not_mix(tmp_path):
    turns, rounds = threading.Barrier(2, timeout=WAIT), 15

    def shop(seen, connection):
        number = json.loads(seen.body)["id"]
        turns.wait()  # both requests are here before either is answered
        connection.sendall(reply("200 OK", JSON, body=answer(number)))

    def caller(who: str, first: int) -> None:
        for number in range(first, first + rounds):
            told.append(ask(port, post("/mcp", who, body=message(number))).body == answer(number))

    told: list[bool] = []
    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        callers = [threading.Thread(target=caller, args=who) for who in ((ALICE, 100), (BOB, 200))]
        for thread in callers:
            thread.start()
        for thread in callers:
            thread.join(WAIT)
    assert told == [True] * rounds * 2
    found = sorted((said(events) for events in recordings(tmp_path)), key=lambda e: e[0][-1])
    assert found == [
        [row for n in range(first, first + rounds) for row in (ping(n), pong(n))]
        for first in (100, 200)
    ]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ([ALICE], [ALICE, BOB]),
        ([ALICE, BOB], [BOB, ALICE]),
        (["Authorization: Basic zq"], ["Authorization: Bearer zq"]),
        ([ALICE], []),
    ],
)
def test_all_authorization_headers_together_are_the_caller(tmp_path, first, second):
    with server(echo) as upstream, layer(upstream.url, tmp_path) as port:
        for headers in (first, second, [h.replace("Auth", "auTH") for h in first]):
            assert ask(port, post("/mcp", *headers, body=message(1))).status == 200
    lengths = [sum(e["kind"] == "request" for e in events) for events in recordings(tmp_path)]
    assert lengths == [2, 1]


@pytest.mark.parametrize("header", ["Authorization:", "Authorization: \t ", "Mcp-Session-Id:"])
def test_an_empty_header_of_a_request_names_nobody(tmp_path, header):
    with server(echo) as upstream, layer(upstream.url, tmp_path) as port:
        for headers in ([header], [], [ALICE, header], [ALICE]):
            number = len(upstream.requests)
            assert ask(port, post("/mcp", *headers, body=message(number))).status == 200
    first, second = recordings(tmp_path)
    assert said(first) == [ping(0), pong(0), ping(1), pong(1)]
    assert said(second) == [ping(2), pong(2), ping(3), pong(3)]
    assert first[0]["shared"] is True and "shared" not in second[0]


def test_an_empty_session_id_of_the_server_is_none(tmp_path):
    def shop(seen, connection):
        number = json.loads(seen.body)["id"]
        connection.sendall(reply("200 OK", JSON, "Mcp-Session-Id:", body=answer(number)))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        for number, who in enumerate((ALICE, BOB)):
            assert ask(port, post("/mcp", who, body=message(number))).status == 200
    assert [said(events) for events in recordings(tmp_path)] == [
        [ping(0), pong(0)],
        [ping(1), pong(1)],
    ]


def test_only_the_path_of_the_server_is_recorded(tmp_path):
    with server(echo) as upstream, layer(upstream.url, tmp_path) as port:
        upstream.answer = always(STREAM_HEAD + chunk(event(NOTICE)) + LAST_CHUNK)
        assert ask(port, request("GET", "/.well-known/x")).status == 200
        upstream.answer = always(reply("200 OK", JSON, body=answer(1)))
        assert ask(port, post("/other", body=message(1))).status == 404
        assert ask(port, post("/mcp", "Origin: null", body=message(1))).status == 403
        assert ask(port, request("HEAD", "/mcp")).status == 200
        assert ask(port, request("PUT", "/mcp", "Content-Length: 2", body=b"{}")).status == 405
    assert recordings(tmp_path) == []
    assert [path.name for path in tmp_path.iterdir()] == ["salt"]


@pytest.mark.parametrize(
    ("headers", "read"),
    [
        (["Content-Type: application/json"], True),
        (["content-type: Application/JSON ;charset=utf-8"], True),
        (["Content-Type: application/json", "Content-Type: application/json"], True),
        (["Content-Type: text/plain"], False),
        (["Content-Type: application/jsonl"], False),
        (["Content-Type: text/plain", "Content-Type: application/json"], False),
        ([], False),
        (["Content-Type: application/json", "Content-Encoding: gzip"], "lost"),
        (["Content-Type: application/json", "Content-Encoding: identity"], "lost"),
        (["Content-Type: text/plain", "Content-Encoding: gzip"], False),
    ],
)
def test_the_type_of_an_answer_says_whether_it_is_read(tmp_path, headers, read):
    data = reply("200 OK", *headers, body=answer(1))
    with server(always(data)) as upstream, layer(upstream.url, tmp_path) as port:
        assert ask(port, post("/mcp", body=message(1))).body == answer(1)
    (events,) = recordings(tmp_path)
    expected = {True: [pong(1)], False: [], "lost": [("other", "server", "lost")]}[read]
    assert said(events) == [ping(1), *expected]


def test_a_request_is_recorded_once_when_the_client_signs_in(tmp_path):
    def shop(seen, connection):
        if seen.all("authorization"):
            echo(seen, connection)
        else:
            body = b'{"error":"invalid_token"}'
            connection.sendall(reply("401 Unauthorized", JSON, "WWW-Authenticate: x", body=body))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        assert ask(port, post("/mcp", body=message(1))).status == 401
        assert ask(port, post("/mcp", ALICE, body=message(1))).status == 200
    (events,) = recordings(tmp_path)
    assert said(events) == [ping(1), pong(1)] and "shared" not in events[0]


def test_the_command_says_at_its_end_how_many_requests_were_refused(tmp_path):
    def shop(seen, connection):
        if seen.all("authorization") == ["Bearer zq-alice"]:
            echo(seen, connection)
        else:
            number = json.loads(seen.body)["id"]
            connection.sendall(reply("403 Forbidden", JSON, body=refusal(number)))

    call = message(1, "tools/call", name="zq_tool", arguments={"zq_name": 1})
    for times, key in ((0, None), (1, "refused_one"), (3, "refused")):
        folder = tmp_path / f"{times}"
        with server(shop) as upstream, command(upstream.url, folder) as proxy:
            for number in range(times):
                who = [BOB] if number % 2 else []
                assert ask(proxy.port, post("/mcp", *who, body=call)).status == 403
            assert proxy.stop() == 143
            told = proxy.err.decode().splitlines()[1:]
        assert told == ([EXPECTED[key].format(times)] if key else [])
        assert [path.name for path in folder.iterdir()] == ["salt"]


# An exchange that ends early


def opened(port: int, data: bytes, until: bytes) -> socket.socket:
    connection = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
    connection.sendall(data)
    got = b""
    while until not in got:
        got += connection.recv(65536)
    return connection


def half(seen, connection) -> None:
    """One whole event and the start of another, on a stream that stays open."""
    connection.sendall(STREAM_HEAD + chunk(event(NOTICE) + event(answer(1))[:20]))
    closed_by_peer(connection)


def test_a_client_that_leaves_leaves_its_request_and_the_whole_events(tmp_path):
    with server(half) as upstream, layer(upstream.url, tmp_path) as port:
        opened(port, post("/mcp", body=message(1)), b"data: ").close()
        wait_until(lambda: written(tmp_path) == 3, what="the events")
    (events,) = recordings(tmp_path)
    assert said(events) == [ping(1), NOTED]


def test_a_server_that_breaks_off_leaves_the_same(tmp_path):
    def shop(seen, connection):
        connection.sendall(STREAM_HEAD + chunk(event(NOTICE) + event(answer(1))[:20]))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        assert not ask(port, post("/mcp", body=message(1))).whole
        upstream.answer = always(
            reply("200 OK", JSON, "Content-Length: 99", body=b"{", length=False)
        )
        assert not ask(port, post("/mcp", body=message(2))).whole
        upstream.answer = always(b"")
        assert ask(port, post("/mcp", body=message(3))).status == 502
    (events,) = recordings(tmp_path)
    assert said(events) == [ping(1), NOTED, ping(2), ping(3)]


def test_a_client_that_leaves_before_the_answer_leaves_its_request(tmp_path):
    arrived = threading.Event()

    def shop(seen, connection):
        arrived.set()
        closed_by_peer(connection)

    with server(echo) as upstream, layer(upstream.url, tmp_path) as port:
        assert ask(port, post("/mcp", body=message(1))).status == 200
        upstream.answer = shop
        with sent(port, post("/mcp", body=message(2))):
            assert arrived.wait(WAIT)
        wait_until(lambda: written(tmp_path) == 4, what="the request")
    assert said(recordings(tmp_path)[0]) == [ping(1), pong(1), ping(2)]


@pytest.mark.parametrize(("number", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_a_signal_closes_the_recordings_with_a_stream_open(tmp_path, number, code):
    with server(half) as upstream, command(upstream.url, tmp_path) as proxy:
        with opened(proxy.port, post("/mcp", SESSION, body=message(1)), b"data: "):
            assert proxy.stop(number) == code
        assert proxy.quiet
    (events,) = recordings(tmp_path)
    assert said(events) == [ping(1), NOTED]
    assert events[-1]["kind"] == "session_end" and events[-1]["reason"] == "close"


def test_a_relay_that_fails_closes_its_recordings_as_an_error(tmp_path, monkeypatch):
    trail = http_trail.Trail(tmp_path, say=lambda key: None)
    with server(echo) as upstream:
        proxy = http.HttpProxy(http.read_settings(upstream.url, "127.0.0.1:0"), trail)
        port, asked = proxy.bind(), []
        real = proxy._server.on_tick

        async def tick(counter: int) -> bool:
            if asked and trail._groups:
                raise RuntimeError("zq")
            return await real(counter)

        def client() -> None:
            asked.append(ask(port, post("/mcp", body=message(1))).status)

        monkeypatch.setattr(proxy._server, "on_tick", tick)
        thread = threading.Thread(target=client)
        thread.start()
        with pytest.raises(RuntimeError):
            proxy.run()
        thread.join(WAIT)
        proxy._socket.close()
    assert asked == [200]
    (events,) = recordings(tmp_path)
    assert said(events) == [ping(1), pong(1)]
    assert events[-1]["kind"] == "session_end" and events[-1]["reason"] == "error"


# What the client gets does not depend on it


def script_of(port: int) -> list[Answer]:
    """What a client gets for a few requests. The sizes of the chunks are left out: they follow
    from how much of a long answer had arrived at once, with and without a recording."""
    return [ask(port, post("/mcp", ALICE, body=message(number))) for number in range(4)]


def mixed(seen, connection) -> None:
    number = json.loads(seen.body)["id"]
    if number % 2:
        parts = [event(NOTICE), b": wait\r\n\r\n", event(answer(number, text="x" * 70_000))]
        connection.sendall(STREAM_HEAD + b"".join(map(chunk, parts)) + LAST_CHUNK)
    else:
        connection.sendall(reply("200 OK", JSON, body=answer(number, text="y" * 70_000)))


class Broken(Recorder):
    def message(self, *args, **options) -> None:
        raise RuntimeError("zq")

    lost = close = message


class NoRoom(Recorder):
    """As on a full disk: every write fails."""

    def _emit(self, data: bytes) -> None:
        raise OSError(28, "No space left on device")


class Slow(Recorder):
    """A recorder that waits inside `message` while `gate` is closed."""

    gate = threading.Event()

    def message(self, *args, **options) -> None:
        assert Slow.gate.wait(60)
        super().message(*args, **options)


@pytest.fixture
def slow(monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", Slow)
    monkeypatch.setattr(Slow, "gate", threading.Event())
    yield Slow.gate
    Slow.gate.set()


@pytest.mark.parametrize("fault", [None, Broken, NoRoom, "queue", "folder"])
def test_the_client_gets_the_same_bytes_whatever_the_recording_does(tmp_path, monkeypatch, fault):
    directory, trail = tmp_path / "d", {}
    if fault == "queue":
        monkeypatch.setattr(http_trail, "Recorder", Slow)
        monkeypatch.setattr(Slow, "gate", threading.Event())
        trail = {"jobs": 1, "finish": 0.1}
    elif fault == "folder":
        directory.write_text("a file")
    elif fault is not None:
        monkeypatch.setattr(http_trail, "Recorder", fault)
    with server(mixed) as upstream:
        with layer(upstream.url) as port:
            without = script_of(port)
        with layer(upstream.url, directory, trail=trail) as port:
            recorded = script_of(port)
    if fault == "queue":
        Slow.gate.set()
    assert recorded == without
    assert [got.whole and len(got.body) > 70_000 for got in without] == [True] * 4
    if fault is None:
        assert len(said(recordings(directory)[0])) == 10


def test_a_worker_that_waits_holds_up_no_part_and_no_request(tmp_path, slow):
    """The next event is sent only after the client has the one before it."""
    read = threading.Semaphore(0)

    def shop(seen, connection):
        connection.sendall(STREAM_HEAD)
        for _ in range(20):
            connection.sendall(chunk(event(NOTICE)))
            assert read.acquire(timeout=WAIT)
        connection.sendall(LAST_CHUNK)

    with server(shop) as upstream, layer(upstream.url, tmp_path, trail={"finish": 0.1}) as port:
        with opened(port, post("/mcp", body=message(1)), b"\r\n\r\n") as connection:
            read.release()
            got = b""
            while LAST_CHUNK not in got:
                read.release()
                got += connection.recv(65536)


def test_a_worker_that_hangs_does_not_keep_the_command_from_ending(tmp_path, slow):
    with server(echo) as upstream:
        with layer(upstream.url, tmp_path, trail={"finish": 0.2}) as port:
            assert ask(port, post("/mcp", body=message(1))).status == 200
            before = time.monotonic()
        assert time.monotonic() - before < 30


def test_a_recording_does_not_keep_an_exchange_alive(tmp_path, slow):
    left = threading.Event()

    def shop(seen, connection):
        connection.sendall(STREAM_HEAD + chunk(event(NOTICE)))
        if closed_by_peer(connection):
            left.set()

    with server(shop) as upstream, layer(upstream.url, tmp_path, trail={"finish": 0.1}) as port:
        opened(port, post("/mcp", body=message(1)), b"data: ").close()
        assert left.wait(WAIT)


# The command


ROOT_WRITES = pytest.mark.skipif(os.geteuid() == 0, reason="root can write in any directory")


@pytest.mark.parametrize("key", [pytest.param("recording_off", marks=ROOT_WRITES), "salt_unusable"])
def test_a_folder_that_cannot_be_used_is_told_once_and_relaying_goes_on(tmp_path, key):
    folder = tmp_path / "folder"
    folder.mkdir()
    if key == "recording_off":
        folder.chmod(0o500)
    else:
        (folder / "salt").write_text("short")
    before = sorted(path.name for path in folder.iterdir())
    try:
        with server(echo) as upstream, command(upstream.url, folder) as proxy:
            wait_until(lambda: proxy.err.count(b"\n") == 2, what="the sentence")
            for number in range(3):
                assert ask(proxy.port, post("/mcp", body=message(number))).body == answer(number)
            assert proxy.stop() == 143
            sentences = [EXPECTED["listening"].format(proxy.port), EXPECTED[key]]
            assert proxy.err.decode().splitlines() == sentences and not proxy.out
        assert sorted(path.name for path in folder.iterdir()) == before
    finally:
        folder.chmod(0o700)


def test_a_start_that_is_refused_makes_no_folder(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as taken:
        listen = f"127.0.0.1:{taken.getsockname()[1]}"
        words = command_words("http://127.0.0.1:9/mcp", tmp_path / "new", listen=listen)
        assert subprocess.run(words, capture_output=True, timeout=WAIT).returncode == 2
    assert list(tmp_path.iterdir()) == []


def test_the_folder_and_the_files_are_the_users_own(tmp_path):
    folder = tmp_path / "new"
    with server(echo) as upstream, command(upstream.url, folder) as proxy:
        assert ask(proxy.port, post("/mcp", body=message(1))).status == 200
        proxy.stop()
    (path,) = (folder / "sessions").iterdir()
    modes = [found.stat().st_mode & 0o777 for found in (folder, folder / "salt", path.parent, path)]
    assert modes == [0o700, 0o600, 0o700, 0o600]


def test_the_cap_of_the_config_is_the_cap_of_a_file(tmp_path):
    (tmp_path / "config.toml").write_text("[record]\nmax_file_mb = 1\n")
    many = b"[" + b",".join(message(n) for n in range(900)) + b"]"
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as proxy:
        for _ in range(12):
            assert ask(proxy.port, post("/mcp", body=many)).status == 200
        proxy.stop()
    sizes = [path.stat().st_size for path in (tmp_path / "sessions").iterdir()]
    assert len(sizes) > 1 and max(sizes) <= 1024 * 1024


def test_a_folder_over_the_budget_of_the_config_gets_no_recording(tmp_path):
    (tmp_path / "config.toml").write_text("[record]\nmax_total_mb = 1\n")
    (tmp_path / "sessions").mkdir()
    old = tmp_path / "sessions" / "old.jsonl"
    old.write_bytes(b"\n" * 1024 * 1024)
    with server(echo) as upstream, command(upstream.url, tmp_path) as proxy:
        for number in range(3):
            assert ask(proxy.port, post("/mcp", body=message(number))).body == answer(number)
        assert proxy.stop() == 143
        assert proxy.err.decode().splitlines()[1:] == [EXPECTED["budget_spent"]]
    assert [path.name for path in old.parent.iterdir()] == ["old.jsonl"]
    assert old.stat().st_size == 1024 * 1024


# Reading the files again


@contextmanager
def shop_of_the_sdk():
    from url_servers import BikeshopServer

    shop = BikeshopServer().start()
    try:
        yield shop
    finally:
        shop.stop()


@pytest.mark.parametrize("who", [[SESSION], [ALICE], []], ids=["session", "caller", "shared"])
def test_the_reports_read_a_recording_over_http(tmp_path, who):
    script = [
        (message(1, "tools/list"), answer(1, tools=BIKESHOP_TOOLS)),
        (message(2, "tools/call", **FIND), answer(2, **FOUND)),
        (message(3, "tools/call", name="delete_ticket", arguments={}), answer(3, content=[])),
    ]
    answers = dict(script)

    def shop(seen, connection):
        connection.sendall(reply("200 OK", JSON, body=answers[seen.body]))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        for body, _ in script:
            assert ask(port, post("/mcp", *who, body=body)).status == 200
    assert ("shared" in recordings(tmp_path)[0][0]) == (who == [])
    indexed = invoke("reindex", "--dir", str(tmp_path))
    assert indexed.stdout == (
        "sessions indexed: 1\nfiles skipped: 0\nlines skipped: 0\ncalls: 2\ndistinct tools: 3\n"
    )
    report = invoke("report", "--dir", str(tmp_path), "--json")
    assert report.exit_code == 0 and report.stderr == ""
    data = json.loads(report.stdout)
    assert data["totals"]["tool_calls"] == 2 and data["totals"]["unpaired"] == 0
    assert data["pairing"]["sessions_stopped"] == 0
    linted = invoke("lint", "--from-recording", str(tmp_path), "--format", "json")
    assert linted.exit_code in (0, 1) and linted.stderr == ""


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_sdk_client_and_the_bike_shop_leave_a_whole_recording(tmp_path, mode):
    from test_proxy_http_clients import visit

    with shop_of_the_sdk() as shop, layer(shop.url, tmp_path) as port:
        asyncio.run(visit(f"http://127.0.0.1:{port}/mcp", mode))
    (events,) = recordings(tmp_path)
    assert ("shared" in events[0]) == (mode == "auto")
    requests = [e for e in events if e["kind"] == "request"]
    calls = [e for e in requests if e["method"] == "tools/call"]
    assert [e["tool"] for e in calls] == [
        "get_ticket_by_id",
        "get_tickets",
        "post_ticket_comments",
        "get_ticket_by_id",
        "get_ticket_by_id",
        "<unlisted>",
    ]
    responses = [e for e in events if e["kind"] == "response"]
    assert len(responses) == len(requests)
    assert all("unpaired" not in e for e in responses)
    assert events[-1]["pairing_stopped"] == {"client": None, "server": None}
    assert events[-1]["dropped"] == 0
    assert any("client" in e for e in requests) and any("server" in e for e in responses)


# Who called is in no file


def test_no_value_of_a_caller_and_no_hash_of_one_is_in_a_file(tmp_path, monkeypatch):
    keys = []
    real = http_trail.Trail.key

    def kept(self, kind, values):
        keys.append(real(self, kind, values))
        return keys[-1]

    monkeypatch.setattr(http_trail.Trail, "key", kept)
    marks = ["zqToken-1/a+b", "zqSession-2/c+d", "zqGiven-3/e+f"]

    def shop(seen, connection):
        number = json.loads(seen.body)["id"]
        given = [f"Mcp-Session-Id: {marks[2]}"] if number == 3 else []
        connection.sendall(reply("200 OK", JSON, *given, body=answer(number)))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        token, session = f"Authorization: Bearer {marks[0]}", f"Mcp-Session-Id: {marks[1]}"
        for number, who in ((1, [token]), (2, [token, session]), (3, [token])):
            assert ask(port, post("/mcp", *who, body=message(number))).status == 200
    assert len(recordings(tmp_path)) == 3
    digests = {key[-32:] for key in keys if key}
    assert len(digests) == 3
    looked_for = [form for mark in marks for form in forms(mark)]
    for digest in digests:
        looked_for += [digest, digest.hex()[:16].encode(), digest.hex().upper()[:16].encode()]
        looked_for += list(forms(digest.decode("latin-1")))
    for path in tmp_path.rglob("*"):
        data = path.name.encode() + (path.read_bytes() if path.is_file() else b"")
        assert not [form for form in looked_for if form in data], path.name


# The order of sending and copying


def test_a_part_is_copied_after_it_was_sent_and_the_end_before_the_last_word(tmp_path):
    """The client can only answer what it has: its next request comes after the copy."""
    steps = []

    class Watched(http_trail.Unrecorded):
        def answered(self, status, form=None, **more):
            steps.append(("answered", status))

        def part(self, data):
            steps.append(("copied", data))

        def ended(self, *, whole):
            steps.append(("ended", whole))

    trail = http_trail.Trail(tmp_path, say=steps.append)
    trail.exchange = lambda *args, **more: Watched()

    async def send(told):
        steps.append((told["type"].removeprefix("http.response."), told.get("body")))

    with server(always(reply("200 OK", JSON, body=b"{}"))) as upstream:
        relay = http._Relay(http.read_settings(upstream.url, "127.0.0.1:0"), trail)
        scope = {
            "method": "POST",
            "headers": [(b"host", b"bikeshop.example"), (b"content-length", b"2")],
            "query_string": b"",
            "raw_path": b"/mcp",
        }
        asyncio.run(relay._exchange(scope, b"{}", send, close=False))
    assert steps == [
        ("start", None),
        ("answered", 200),
        ("body", b"{}"),
        ("copied", b"{}"),
        ("ended", True),
        ("body", b""),
        ("ended", False),
    ]
