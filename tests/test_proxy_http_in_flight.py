"""How many requests the HTTP relay takes at once: so many POSTs, so many others, and a 503 for
one more, before anything of it is read. A place is given back once, however its request ends."""

import asyncio
import contextlib
import json
import resource
import socket
import struct
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import httpx2
import pytest
from http_guard_support import (
    FORMS,
    JSON,
    RIDER,
    Rig,
    call,
    rig,
    rpc,
    token_of,
    with_answer,
    with_token,
)
from http_proxy_support import (
    LAST_CHUNK,
    OK,
    STREAM_HEAD,
    WAIT,
    Answer,
    Seen,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    everything,
    layer,
    places,
    post,
    read_answer,
    reply,
    request,
    sent,
    server,
)
from http_trail_support import recordings
from test_proxy_http_start import EXPECTED
from url_servers import closed_port

from vetlayer.proxy import http

FULL = b"VetLayer has too many requests at once to take this one now.\n"
CHUNKED = "Transfer-Encoding: chunked"
LISTEN = request("GET", "/mcp?waits", "Accept: text/event-stream")
WAITS = post("/mcp?waits")
KINDS = {"posts": WAITS, "others": LISTEN}


def until(holds: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + WAIT
    while not holds():
        assert time.monotonic() < deadline, what
        time.sleep(0.005)


def assert_full(answer: Answer) -> None:
    assert (answer.status, answer.body, answer.whole) == (503, FULL, True)
    assert [(name.lower(), value) for name, value in answer.headers] == [
        ("content-type", "text/plain"),
        ("content-length", str(len(FULL))),
        ("retry-after", "5"),
        ("connection", "close"),
    ]


class Slow:
    """A server that answers at once, but for a target that ends in `waits`: that one gets its
    answer when `go` is set, or when the test ends."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.waiting = 0

    def __call__(self, seen: Seen, connection: socket.socket) -> None:
        if seen.target.endswith("waits"):
            self.waiting += 1
            assert self.go.wait(WAIT)
        connection.sendall(OK)


@contextlib.contextmanager
def slow(**changed) -> Iterator[tuple]:
    """A slow server, what it saw, and the port of a layer in front of it."""
    answer = Slow()
    with server(answer) as upstream:
        try:
            with layer(upstream.url, **changed) as port:
                try:
                    yield answer, upstream, port
                finally:
                    answer.go.set()
        finally:
            answer.go.set()


@contextlib.contextmanager
def running(answer: Slow, port: int, data: bytes) -> Iterator[socket.socket]:
    """A request that the server has and has not answered."""
    before = answer.waiting
    with sent(port, data) as connection:
        until(lambda: answer.waiting > before, "the request did not reach the server")
        yield connection


def test_the_numbers():
    limits = http.Limits()
    assert (limits.posts, limits.others, limits.quiet) == (500, 2000, 3600)


# Over a cap


@pytest.mark.parametrize("kind", KINDS)
def test_one_more_than_the_cap_is_a_503_and_the_other_kind_goes_on(kind):
    other = {"posts": "others", "others": "posts"}[kind]
    good = {"posts": post("/mcp"), "others": request("GET", "/mcp")}
    with slow(**{kind: 2}) as (answer, upstream, port):
        with running(answer, port, KINDS[kind]) as first, running(answer, port, KINDS[kind]):
            for _ in range(3):
                assert_full(ask(port, good[kind]))
                assert ask(port, good[other]).status == 200
            assert len(upstream.requests) == upstream.connections == 5
            answer.go.set()
            assert read_answer(first).status == 200
        until(lambda: places() == (0, 0), "a place was kept")
        assert ask(port, good[kind]).status == 200


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "DELETE", "PUT", "post"])
def test_every_method_but_post_is_of_the_other_kind(method):
    with slow(posts=1, others=1) as (answer, _, port):
        with running(answer, port, WAITS):
            expected = 405 if method in ("PUT", "post") else 200
            assert ask(port, request(method, "/mcp")).status == expected
        with running(answer, port, LISTEN):
            assert ask(port, request(method, "/mcp")).status == 503


@pytest.mark.parametrize("framing", ["Content-Length: 5000", CHUNKED, "Content-Length: 99999999"])
def test_the_503_does_not_wait_for_the_body(framing):
    with slow(posts=1, discard=WAIT) as (answer, upstream, port), running(answer, port, WAITS):
        with sent(port, request("POST", "/mcp", framing)) as connection:
            got = b""
            while not got.endswith(FULL):
                got += connection.recv(65536)
        assert got.startswith(b"HTTP/1.1 503 ")
        got = everything(port, request("POST", "/mcp", framing, "Expect: 100-continue"))
        assert got.startswith(b"HTTP/1.1 503 ") and b"100 Continue" not in got
        assert upstream.connections == 1


def test_a_client_that_sends_a_large_body_gets_the_503():
    data = post("/mcp", body=b"x" * 3_000_000)
    with slow(posts=1) as (answer, upstream, port), running(answer, port, WAITS):
        assert [ask(port, data).status for _ in range(20)] == [503] * 20
        assert upstream.connections == 1


def test_a_503_ends_the_connection():
    with slow(others=1) as (answer, _, port), running(answer, port, LISTEN):
        with sent(port, request("GET", "/mcp")) as connection:
            assert_full(read_answer(connection))
            assert closed_by_peer(connection)


def test_what_the_layer_answers_itself_needs_a_place_too():
    with slow(posts=1, others=1) as (answer, _, port):
        with running(answer, port, WAITS), running(answer, port, LISTEN):
            for data in (
                post("/other"),
                request("GET", "/other"),
                request("PUT", "/mcp"),
                post("/mcp", "Connection: x-mine"),
                request("POST", "/mcp", "Content-Length: 99999999"),
            ):
                assert_full(ask(port, data))
            # But for these two, which are looked at first.
            foreign = post("/mcp").replace(b"localhost", b"rider.example")
            assert ask(port, foreign).status == 403
            assert ask(port, post("/mcp", "Origin: null")).status == 403


@pytest.mark.parametrize(
    ("data", "taken"),
    [
        (request("POST", "/mcp", "Content-Length: 5", host="rider.example"), 0),
        (request("POST", "/other", "Content-Length: 5", host="rider.example"), 0),
        (request("POST", "/mcp", "Content-Length: 5", "Origin: null"), 0),
        (request("POST", "/other", "Content-Length: 5"), 1),
        (request("POST", "/mcp", "Content-Length: 5", "Connection: x-mine"), 1),
        (request("POST", "/mcp", "Content-Length: 99999999"), 1),
    ],
    ids=["host", "host and path", "origin", "path", "framing", "size"],
)
def test_who_is_refused_for_a_name_has_no_place_and_who_is_refused_for_the_rest_has(data, taken):
    """The layer has answered and still reads on, for as long as the client is there."""
    with server(always(OK)) as upstream, layer(upstream.url, posts=1, discard=WAIT) as port:
        with sent(port, data) as connection:
            got = b""
            while not got.endswith(b".\n"):
                got += connection.recv(65536)
            assert places() == (taken, 0)
            assert ask(port, post("/mcp")).status == (503 if taken else 200)
        until(lambda: places() == (0, 0), "a place was kept")
        assert ask(port, post("/mcp")).status == 200


def test_a_cap_holds_for_many_clients_at_once():
    lock = threading.Lock()
    now, most, told = 0, 0, []

    def answer(seen, connection):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.02)
        with lock:
            now -= 1
        connection.sendall(OK)

    with server(answer) as upstream, layer(upstream.url, posts=5) as port:

        def client() -> None:
            for _ in range(10):
                told.append(ask(port, post("/mcp")).status)

        threads = [threading.Thread(target=client) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT)
        until(lambda: places() == (0, 0), "a place was kept")
        assert len(upstream.requests) == told.count(200)
    assert most <= 5 and len(told) == 200 and set(told) == {200, 503}


# The place is given back, once, whatever happens


def left(connection: socket.socket) -> None:
    """Leave with a reset, not with an end."""
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    connection.close()


def leaves(data: bytes, first: bytes = b"", *, abruptly: bool = False) -> Callable:
    """A client that sends `data`, reads until it has `first`, and leaves."""

    def run(port: int, before: tuple[int, int]) -> None:
        with sent(port, data) as connection:
            # Now it has its place.
            until(lambda: places() != before, "the request took no place")
            got = b""
            while first not in got:
                got += connection.recv(65536)
            if abruptly:
                left(connection)

    return run


def gets(status: int, data: bytes) -> Callable:
    def run(port: int, before: tuple[int, int]) -> None:
        with sent(port, data) as connection:
            assert read_answer(connection, data.split(b" ")[0].decode()).status == status

    return run


def breaks_its_body(port: int, before: tuple[int, int]) -> None:
    with sent(port, request("POST", "/mcp", CHUNKED, body=chunk(b"{}"))) as connection:
        until(lambda: places() != before, "the request took no place")
        connection.sendall(b"no chunk\r\n")
        assert read_answer(connection).status == 400


HALF = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhalf"


def stays(begins: bytes) -> Callable:
    """A server that sends `begins` and nothing more until the layer leaves."""

    def answer(seen, connection):
        connection.sendall(begins)
        closed_by_peer(connection)

    return answer


# (what happens, what the server does, what the client does)
ENDS = {
    "an answer": (always(OK), gets(200, post("/mcp"))),
    "an answer to a get": (always(OK), gets(200, request("GET", "/mcp"))),
    "an answer to a head": (always(OK), gets(200, request("HEAD", "/mcp"))),
    "a stream": (always(STREAM_HEAD + chunk(b"a") + LAST_CHUNK), gets(200, post("/mcp"))),
    "a body in chunks": (
        always(OK),
        gets(200, request("POST", "/mcp", CHUNKED, body=chunk(b"{}") + LAST_CHUNK)),
    ),
    "another path": (always(OK), gets(404, post("/other"))),
    "another method": (always(OK), gets(405, request("PUT", "/mcp"))),
    "an odd frame": (always(OK), gets(400, post("/mcp", "Connection: x-mine"))),
    "a length over the size": (always(OK), gets(413, post("/mcp", body=b"x" * 2000))),
    "chunks over the size": (
        always(OK),
        gets(413, request("POST", "/mcp", CHUNKED, body=chunk(b"x" * 2000) + LAST_CHUNK)),
    ),
    "a refused host": (always(OK), gets(403, request("GET", "/mcp", host="rider.example"))),
    "a refused origin": (always(OK), gets(403, post("/mcp", "Origin: null"))),
    "a body that is no body": (always(OK), breaks_its_body),
    "no whole head": (always(b"HTTP/1.1 200 OK\r\nX: "), gets(502, post("/mcp"))),
    "an odd status": (always(b"HTTP/1.1 777 x\r\n\r\n"), gets(502, post("/mcp"))),
    "a server that breaks off": (always(HALF), gets(200, post("/mcp"))),
    "a stream that breaks off": (always(STREAM_HEAD), gets(200, request("GET", "/mcp"))),
    "gone in the body": (
        always(OK),
        leaves(request("POST", "/mcp", "Content-Length: 10", body=b"half")),
    ),
    "gone in the body, abruptly": (
        always(OK),
        leaves(request("POST", "/mcp", CHUNKED, body=chunk(b"half")), abruptly=True),
    ),
    "gone while the layer reads on": (
        always(OK),
        leaves(request("POST", "/other", "Content-Length: 10"), b"path.\n"),
    ),
    "gone before the answer": (stays(b""), leaves(post("/mcp"))),
    "gone before the answer, abruptly": (stays(b""), leaves(post("/mcp"), abruptly=True)),
    "gone in the answer": (stays(HALF), leaves(post("/mcp"), b"half")),
    "gone in a stream": (
        stays(STREAM_HEAD + chunk(b"data: 1\n\n")),
        leaves(request("GET", "/mcp"), b"data: 1"),
    ),
    "gone in a stream, abruptly": (
        stays(STREAM_HEAD + chunk(b"data: 1\n\n")),
        leaves(request("GET", "/mcp"), b"data: 1", abruptly=True),
    ),
}


@pytest.mark.parametrize("name", ENDS)
def test_the_place_comes_back_and_only_that_one(name):
    """Two others run all the time; the places they have are not given to anybody."""
    does, client = ENDS[name]
    steady = Slow()

    def answer(seen, connection):
        (steady if seen.target.endswith("waits") else does)(seen, connection)

    with server(answer) as upstream, layer(upstream.url, body=1000, posts=2, others=2) as port:
        try:
            with running(steady, port, WAITS), running(steady, port, LISTEN):
                for _ in range(3):
                    assert places() == (1, 1)
                    client(port, (1, 1))
                    until(lambda: places() == (1, 1), "a place was kept or given twice")
                # One more of each kind has a place, and the next has none.
                with running(steady, port, WAITS), running(steady, port, LISTEN):
                    assert places() == (2, 2)
                    assert ask(port, post("/mcp")).status == 503
                    assert ask(port, request("GET", "/mcp")).status == 503
            until(lambda: places() == (0, 0), "a place was kept")
        finally:
            steady.go.set()


def test_the_place_comes_back_when_there_is_no_answer_in_time():
    with server(stays(b"")) as upstream:
        with layer(upstream.url, posts=1, first_byte=0.2) as port:
            for _ in range(3):
                assert ask(port, post("/mcp")).status == 504
                until(lambda: places() == (0, 0), "a place was kept")


def test_the_place_comes_back_when_nobody_can_be_reached():
    with closed_port() as nobody, layer(f"http://127.0.0.1:{nobody}/mcp", posts=1) as port:
        assert [ask(port, post("/mcp")).status for _ in range(5)] == [502] * 5
        until(lambda: places() == (0, 0), "a place was kept")


@pytest.mark.parametrize("where", ["_exchange", "_until_the_client_leaves", "_read_body"])
def test_the_place_comes_back_after_a_fault_of_the_layer(monkeypatch, where):
    def fail(*args, **options):
        for given in filter(asyncio.iscoroutine, args):
            given.close()
        raise RuntimeError("zq")

    with server(always(OK)) as upstream, layer(upstream.url, posts=1) as port:
        with monkeypatch.context() as patch:
            patch.setattr(http._Relay, where, fail)
            assert [ask(port, post("/mcp")).status for _ in range(3)] == [500] * 3
        until(lambda: places() == (0, 0), "a place was kept")
        assert ask(port, post("/mcp")).status == 200


def test_the_place_is_kept_until_the_exchange_with_the_server_is_closed(monkeypatch):
    closing, go = threading.Event(), threading.Event()
    close = httpx2.AsyncHTTPTransport.__aexit__

    async def slowly(self, *args):
        closing.set()
        while not go.is_set():
            await asyncio.sleep(0.005)
        return await close(self, *args)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "__aexit__", slowly)
    with server(stays(b"")) as upstream, layer(upstream.url, posts=1) as port:
        try:
            with sent(port, post("/mcp")):
                until(lambda: upstream.requests, "the request did not reach the server")
            assert closing.wait(WAIT)
            for _ in range(3):
                assert ask(port, post("/mcp")).status == 503
            assert places() == (1, 0)
        finally:
            go.set()
        until(lambda: places() == (0, 0), "a place was kept")
        assert upstream.connections == 1


def test_requests_that_were_sent_together_need_one_place():
    """The next one of a connection begins when the answer before it has ended."""
    data = [
        post("/mcp?1"),
        post("/mcp?2"),
        post("/other", body=b""),
        post("/mcp?3", "Connection: close"),
    ]
    with server(always(OK)) as upstream, layer(upstream.url, posts=1) as port:
        for _ in range(20):
            got = everything(port, b"".join(data))
            assert [got.count(b"HTTP/1.1 %d " % status) for status in (200, 404, 503)] == [3, 1, 0]


def test_a_client_that_asks_one_after_the_other_needs_one_place():
    with server(always(OK)) as upstream, layer(upstream.url, posts=1) as port:
        with sent(port, b"") as connection:
            for _ in range(200):
                connection.sendall(post("/mcp"))
                assert read_answer(connection).status == 200


def test_the_place_is_kept_until_a_client_that_reads_slowly_has_the_answer():
    piece = b"x" * 65536

    def answer(seen, connection):
        connection.sendall(STREAM_HEAD)
        for _ in range(512):
            connection.sendall(chunk(piece))
        connection.sendall(LAST_CHUNK)

    with server(answer) as upstream, layer(upstream.url, others=1) as port:
        with sent(port, request("GET", "/mcp")) as connection:
            time.sleep(0.5)
            assert places() == (0, 1) and ask(port, request("GET", "/mcp")).status == 503
            assert len(read_answer(connection).body) == 512 * len(piece)
        until(lambda: places() == (0, 0), "a place was kept")


def test_the_stop_gives_every_place_back():
    """Each at another point: in the body, before the answer, in a stream, reading on."""
    stream = threading.Event()

    def answer(seen, connection):
        if seen.method == "GET":
            connection.sendall(STREAM_HEAD + chunk(b"data: 1\n\n"))
            stream.set()
        closed_by_peer(connection)

    unread = request("POST", "/other", "Content-Length: 10")
    in_the_body = request("POST", "/mcp", "Content-Length: 10", body=b"half")
    with server(answer) as upstream, contextlib.ExitStack() as open_ones:
        with layer(upstream.url, shutdown=0, discard=WAIT) as port:
            for data in (unread, in_the_body, post("/mcp"), request("GET", "/mcp")):
                open_ones.enter_context(sent(port, data))
            assert stream.wait(WAIT)
            until(lambda: places() == (3, 1), "not every request took its place")
        assert places() == (0, 0)


# With a guard


def stuck(shop: Rig) -> tuple[threading.Event, contextlib.AbstractContextManager]:
    """A message that no guard holds, which the server answers when the event is set."""
    go, arrived = threading.Event(), threading.Event()

    def wait(seen, connection):
        arrived.set()
        go.wait(WAIT)
        connection.sendall(OK)

    shop.shop.answers["resources/list"] = wait
    body = json.dumps(rpc("resources/list")).encode()

    @contextlib.contextmanager
    def filled():
        with sent(shop.port, post("/mcp", JSON, body=body)) as connection:
            assert arrived.wait(WAIT)
            yield
            go.set()
            assert read_answer(connection).status == 200

    return go, filled()


@pytest.mark.parametrize("form", [False, True])
def test_a_503_spends_no_token_and_decides_nothing(form):
    with rig(posts=1) as shop:
        # The layer's own question to the server is asked inside this one place.
        if form:
            confirmed = with_answer(call(_meta=FORMS), shop.ask())
        else:
            confirmed = with_token(call(), shop.hold())
        questions, connections = len(shop.shop.questions), shop.upstream.connections
        go, filled = stuck(shop)
        try:
            with filled:
                for message in (confirmed, call(), confirmed, with_token(call(), "x" * 43)):
                    assert_full(shop.send(message))
                assert (len(shop.shop.questions), shop.shop.ran) == (questions, [])
                assert shop.upstream.connections == connections + 1
        finally:
            go.set()
        until(lambda: places() == (0, 0), "a place was kept")
        assert shop.send(confirmed).status == 200
        assert len(shop.shop.ran) == 1


def test_the_place_comes_back_whatever_the_guard_decides():
    refuses = reply("401 Unauthorized")
    with rig(posts=1, limits={"ask": 0.3}) as shop:

        def answers(message, status: int = 200, question: object = None, **more) -> None:
            shop.shop.question = question
            assert shop.send(message, **more).status == status
            until(lambda: places() == (0, 0), "a place was kept")

        token = token_of(shop.send(call()))
        answers(with_token(call(), token))  # confirmed
        answers(with_token(call(), token))  # used
        answers(b"no message", 400)
        answers(call(), 401, refuses, who="Authorization: Bearer rider-3")
        answers(call(), 200, stays(b""), who="Authorization: Bearer rider-4")  # not in time
        answers(call(), who=None)
        answers(rpc("tools/list"))
        assert len(shop.shop.ran) == 1


def test_the_place_comes_back_when_the_client_leaves_before_the_decision():
    asked = threading.Event()

    def silent(seen, connection):
        asked.set()
        closed_by_peer(connection)

    with rig(posts=1, limits={"ask": WAIT}) as shop:
        shop.shop.question = silent
        body = json.dumps(call()).encode()
        with sent(shop.port, post("/mcp", RIDER, JSON, body=body)):
            assert asked.wait(WAIT)
            assert places() == (1, 0)
        until(lambda: places() == (0, 0), "a place was kept")
        shop.shop.question = None
        assert token_of(shop.send(call()))


def test_the_place_comes_back_after_a_fault_of_the_guard(monkeypatch):
    async def fail(*args, **options):
        raise RuntimeError("zq")

    with rig(posts=1) as shop:
        with monkeypatch.context() as patch:
            patch.setattr(shop.guard, "decide", fail)
            assert shop.send(call()).status == 500
        until(lambda: places() == (0, 0), "a place was kept")
        assert token_of(shop.send(call())) and shop.shop.ran == []


# What is said and recorded


def test_the_sentence_is_said_once_for_both_kinds(capfd):
    with slow(posts=1, others=1) as (answer, _, port):
        with running(answer, port, WAITS), running(answer, port, LISTEN):
            assert capfd.readouterr() == ("", "")  # the last place that is taken is no news
            for _ in range(3):
                assert ask(port, post("/mcp")).status == 503
                assert ask(port, request("GET", "/mcp")).status == 503
    assert capfd.readouterr() == ("", EXPECTED["in_flight_full"] + "\n")


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_says_the_sentence_by_itself(capfd, kind):
    with slow(**{kind: 1}) as (answer, _, port), running(answer, port, KINDS[kind]):
        assert ask(port, KINDS[kind]).status == 503
    assert capfd.readouterr() == ("", EXPECTED["in_flight_full"] + "\n")


def test_the_sentence_is_said_on_a_machine_that_has_just_started(monkeypatch, capfd):
    """Its monotonic clock can begin at 0, and then the quiet time has not passed yet."""
    monkeypatch.setattr(http, "time", SimpleNamespace(monotonic=lambda: 1.0))
    with slow(posts=1) as (answer, _, port), running(answer, port, WAITS):
        assert ask(port, WAITS).status == 503
    assert capfd.readouterr() == ("", EXPECTED["in_flight_full"] + "\n")


def test_the_sentence_is_said_again_after_the_quiet_time(capfd):
    with slow(posts=1, quiet=0.2) as (answer, _, port), running(answer, port, WAITS):
        for _ in range(2):
            assert ask(port, post("/mcp")).status == 503
            time.sleep(0.25)
    assert capfd.readouterr() == ("", 2 * (EXPECTED["in_flight_full"] + "\n"))


def test_a_sentence_that_could_not_be_said_is_said_later(monkeypatch):
    said = []
    can = [False, True, True]
    monkeypatch.setattr(http, "_say", lambda key: said.append(key) or can[len(said) - 1])
    with slow(posts=1) as (answer, _, port), running(answer, port, WAITS):
        for _ in range(4):
            assert ask(port, post("/mcp")).status == 503
    assert said == ["in_flight_full"] * 2


def test_a_503_is_not_recorded(tmp_path):
    ping = json.dumps(rpc("ping", number=7)).encode()
    data = post("/mcp", JSON, RIDER, body=ping)
    with slow(directory=tmp_path, posts=1) as (answer, _, port):
        assert ask(port, data).status == 200
        until(lambda: places() == (0, 0), "a place was kept")
        with running(answer, port, WAITS):
            for _ in range(3):
                assert ask(port, data).status == 503
    events = [event for events in recordings(tmp_path) for event in events]
    assert [event.get("method") for event in events if event["kind"] == "request"] == ["ping"]


# The files the places need


@pytest.mark.parametrize(
    ("limits", "raised", "found"),
    [
        ((256, resource.RLIM_INFINITY), True, 10_240),
        ((256, 100_000), True, 10_240),
        ((256, 4096), True, 4096),
        ((4096, 4096), True, 4096),
        ((50_000, 100_000), True, 50_000),
        ((resource.RLIM_INFINITY, resource.RLIM_INFINITY), True, None),
        ((256, 100_000), False, 256),
    ],
)
def test_the_limit_of_open_files_that_was_reached(monkeypatch, limits, raised, found):
    now = [limits]

    def change(what, value) -> None:
        if not raised:
            raise ValueError
        now[0] = value

    monkeypatch.setattr(resource, "getrlimit", lambda what: now[0])
    monkeypatch.setattr(resource, "setrlimit", change)
    assert http.raise_the_file_limit() == found


def test_a_limit_that_cannot_be_read_is_not_known(monkeypatch):
    def fail(what):
        raise OSError

    monkeypatch.setattr(resource, "getrlimit", fail)
    assert http.raise_the_file_limit() is None


def test_the_files_for_every_place():
    """Two connections for each request, a few of the process, and as many recordings as there are
    at least."""
    assert http.files_needed(http.Limits()) == 2 * 2500 + 100 + 100
    assert http.files_needed(http.Limits(posts=1, others=2)) == 6 + 200


@pytest.mark.parametrize(
    ("files", "found"),
    [
        (0, 100),
        (300, 100),
        (5200, 100),
        (5201, 101),
        (5350, 250),
        (6099, 999),
        (6100, 1000),
        (http.OPEN_FILES, 1000),
        (None, 1000),
    ],
)
def test_recordings_take_no_file_from_the_requests(files, found):
    assert http.recordings_at_once(http.Limits(), files, None) == found


@pytest.mark.parametrize(
    ("mib", "found"), [(1, 128), (2, 256), (7, 896), (8, 1000), (10_240, 1000), (None, 1000)]
)
def test_recordings_do_not_spend_the_budget_by_being_open(mib, found):
    budget = None if mib is None else mib * http.MIB
    assert http.recordings_at_once(http.Limits(), None, budget) == found
    assert http.recordings_at_once(http.Limits(), 300, budget) == 100


def test_many_clients_do_not_stop_the_recording_of_all_with_the_smallest_budget(tmp_path):
    (tmp_path / "config.toml").write_text("[record]\nmax_total_mb = 1\n")
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as proxy:
        for number in range(1000):
            who = f"Authorization: Bearer zq-{number}"
            body = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
            assert ask(proxy.port, post("/mcp", who, body=body)).status == 200
        proxy.stop()
        lines = proxy.err.decode().splitlines()
    assert lines[-1] == EXPECTED["recordings_full"]


@pytest.mark.parametrize(("files", "most"), [(300, 100), (5350, 250), (http.OPEN_FILES, 1000)])
def test_how_many_recordings_the_command_opens(tmp_path, files, most):
    """Each caller has a recording, up to the limit; the next one is relayed and not recorded."""

    def allowed() -> None:
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, files))

    with server(always(OK)) as upstream:
        with command(upstream.url, tmp_path, preexec_fn=allowed) as proxy:
            for number in range(most + 1):
                who = f"Authorization: Bearer zq-{number}"
                body = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
                assert ask(proxy.port, post("/mcp", who, body=body)).status == 200
            proxy.stop()
            lines = proxy.err.decode().splitlines()
    assert len(list((tmp_path / "sessions").iterdir())) == most
    assert lines[-1] == EXPECTED["recordings_full"]


@pytest.mark.parametrize(("files", "enough"), [(300, False), (5199, False), (5200, True)])
def test_the_command_says_that_the_files_are_too_few_for_the_places(tmp_path, files, enough):
    def few() -> None:
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(files, 256), files))

    with server(always(OK)) as upstream, command(upstream.url, tmp_path, preexec_fn=few) as proxy:
        assert ask(proxy.port, post("/mcp")).status == 200
        proxy.stop()
        lines = proxy.err.decode().splitlines()
    listening = EXPECTED["listening"].format(proxy.port)
    assert lines == [listening] + ([] if enough else [EXPECTED["few_files"].format(files)])
