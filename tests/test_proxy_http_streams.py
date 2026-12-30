"""Streams through the HTTP relay: each part goes on as it arrives, and an end on one side is an
end on the other."""

import signal
import socket
import struct
import threading
import time
from http.client import HTTPResponse

import pytest
from http_proxy_support import (
    LAST_CHUNK,
    STREAM_HEAD,
    WAIT,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    everything,
    layer,
    post,
    read_answer,
    reply,
    request,
    sent,
    server,
)

LISTEN = request("GET", "/mcp", "Accept: text/event-stream")


def opened(connection: socket.socket) -> HTTPResponse:
    """The answer once its headers are there."""
    answer = HTTPResponse(connection)
    answer.begin()
    return answer


def test_a_part_reaches_the_client_before_the_next_one_is_sent():
    parts = [b"id: 1\ndata: a\n\n", b": a comment\n\n", b"data: b\r\n", b"\r\n", b"d", b"ata: c"]
    read = [threading.Semaphore(0) for _ in range(len(parts) + 1)]

    def answer(seen, connection):
        connection.sendall(STREAM_HEAD)
        for before, part in zip(read, parts, strict=False):
            assert before.acquire(timeout=WAIT)
            connection.sendall(chunk(part))
        assert read[-1].acquire(timeout=WAIT)
        connection.sendall(LAST_CHUNK)

    with server(answer) as upstream, layer(upstream.url) as port, sent(port, LISTEN) as connection:
        stream = opened(connection)
        assert stream.status == 200
        for before, part in zip(read, parts, strict=False):
            before.release()
            assert stream.read1(65536) == part
        read[-1].release()
        assert stream.read1(65536) == b""


def test_a_client_that_does_not_read_holds_the_server_back():
    piece, pieces = b"x" * 65536, 1024  # 64 MiB, far more than all the buffers on the way
    written = 0
    finished = threading.Event()

    def answer(seen, connection):
        nonlocal written
        connection.sendall(STREAM_HEAD)
        for _ in range(pieces):
            connection.sendall(chunk(piece))
            written += 1
        connection.sendall(LAST_CHUNK)
        finished.set()

    with server(answer) as upstream, layer(upstream.url) as port, sent(port, LISTEN) as connection:
        stream = opened(connection)
        assert not finished.wait(1)
        assert written < pieces // 2
        total = 0
        while part := stream.read1(1 << 20):
            total += len(part)
        assert finished.wait(WAIT)
    assert total == len(piece) * pieces


@pytest.mark.parametrize(
    ("data", "first"),
    [
        (post("/mcp"), b""),
        (LISTEN, b""),
        (LISTEN, STREAM_HEAD),
        (LISTEN, STREAM_HEAD + chunk(b": hello\n\n")),
        (post("/mcp"), b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhalf"),
    ],
    ids=["post without an answer", "get without an answer", "headers", "one event", "half a body"],
)
@pytest.mark.parametrize("abruptly", [False, True])
def test_a_client_that_leaves_ends_the_request_to_the_server(data, first, abruptly):
    arrived, left = threading.Event(), threading.Event()

    def answer(seen, connection):
        connection.sendall(first)
        arrived.set()
        if closed_by_peer(connection):
            left.set()

    with server(answer) as upstream, layer(upstream.url) as port:
        with sent(port, data) as connection:
            assert arrived.wait(WAIT)
            if first:
                opened(connection)
            if abruptly:
                linger = struct.pack("ii", 1, 0)
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        assert left.wait(WAIT)
        assert upstream.connections == 1


def test_a_client_that_leaves_inside_its_body_sends_the_server_nothing():
    with server(always(reply("200 OK"))) as upstream, layer(upstream.url) as port:
        for data in (
            request("POST", "/mcp", "Content-Length: 10", body=b"half"),
            request("POST", "/mcp", "Transfer-Encoding: chunked", body=chunk(b"half")),
        ):
            with sent(port, data):
                pass
        assert ask(port, post("/mcp", body=b"whole")).status == 200
    assert [seen.body for seen in upstream.requests] == [b"whole"]


@pytest.mark.parametrize(
    ("answer", "body"),
    [
        (STREAM_HEAD, b""),
        (STREAM_HEAD + chunk(b"data: 1\n\n"), b"data: 1\n\n"),
        (STREAM_HEAD + b"ff\r\nhalf", b"half"),
        (STREAM_HEAD + chunk(b"data: 1\n\n") + b"zz\r\n", b"data: 1\n\n"),
        (b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhalf", b"half"),
    ],
)
def test_an_answer_that_breaks_off_breaks_off_for_the_client(answer, body):
    with server(always(answer)) as upstream, layer(upstream.url) as port:
        with sent(port, LISTEN) as connection:
            got = read_answer(connection)
            assert (got.status, got.body, got.whole) == (200, body, False)
            assert closed_by_peer(connection)
        assert upstream.connections == 1


def test_many_open_streams_do_not_use_up_a_limit():
    """More than the 100 connections the HTTP library allows by itself."""
    streams = 130

    def answer(seen, connection):
        if seen.method == "GET":
            connection.sendall(STREAM_HEAD + chunk(b"data: 1\n\n"))
            closed_by_peer(connection)
        else:
            connection.sendall(reply("202 Accepted"))

    with server(answer) as upstream, layer(upstream.url) as port:
        connections = []
        try:
            for _ in range(streams):
                connection = socket.create_connection(("127.0.0.1", port), timeout=WAIT)
                connections.append(connection)
                connection.sendall(LISTEN)
                assert opened(connection).read1(100) == b"data: 1\n\n"
            assert ask(port, post("/mcp")).status == 202
        finally:
            for connection in connections:
                connection.close()


@pytest.mark.parametrize(("number", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_a_signal_ends_a_stream_that_is_open_without_a_clean_end(tmp_path, number, code):
    left = threading.Event()

    def answer(seen, connection):
        connection.sendall(STREAM_HEAD + chunk(b"data: 1\n\n"))
        if closed_by_peer(connection):
            left.set()

    with server(answer) as upstream, command(upstream.url, tmp_path) as proxy:
        with sent(proxy.port, LISTEN) as connection:
            stream = opened(connection)
            assert stream.read1(100) == b"data: 1\n\n"
            before = time.monotonic()
            assert proxy.stop(number) == code
            assert time.monotonic() - before < 30  # 2 seconds, and a machine that is busy
            assert left.wait(WAIT)
            assert proxy.quiet
            with pytest.raises(Exception, match="IncompleteRead"):
                stream.read1(100)


def test_an_answer_that_ends_soon_after_the_signal_is_whole(tmp_path):
    stopping = threading.Event()

    def answer(seen, connection):
        connection.sendall(STREAM_HEAD + chunk(b"one"))
        assert stopping.wait(WAIT)
        connection.sendall(chunk(b"two") + LAST_CHUNK)

    with server(answer) as upstream, command(upstream.url, tmp_path) as proxy:
        with sent(proxy.port, LISTEN) as connection:
            stream = opened(connection)
            assert stream.read1(100) == b"one"
            proxy.process.send_signal(signal.SIGTERM)
            stopping.set()
            assert stream.read1(100) == b"two" and stream.read1(100) == b""
            assert proxy.stop() == 143
            assert proxy.quiet


def test_a_request_that_waits_when_the_command_ends_is_told_so_by_the_web_server(tmp_path):
    arrived = threading.Event()

    def answer(seen, connection):
        arrived.set()
        closed_by_peer(connection)

    with server(answer) as upstream, command(upstream.url, tmp_path) as proxy:
        with sent(proxy.port, post("/mcp")) as connection:
            assert arrived.wait(WAIT)
            assert proxy.stop() == 143
            got = read_answer(connection)
        assert proxy.quiet
        assert upstream.connections == 1
    assert (got.status, got.body) == (500, b"Internal Server Error")
    assert got.all("content-type") == ["text/plain; charset=utf-8"]


# What a client sends behind a request that runs

STRAY = {
    "a line end": b"\r\n",
    "a second request": request("GET", "/mcp?second"),
    "no request at all": b"\x00\x01",
}


@pytest.mark.parametrize("last", ["", "Connection: close", "Connection: Upgrade", "HTTP/1.0"])
@pytest.mark.parametrize("name", STRAY)
@pytest.mark.parametrize("started", [False, True])
@pytest.mark.parametrize("abruptly", [False, True])
def test_a_client_that_sent_more_and_leaves_is_noticed(name, last, started, abruptly):
    arrived, left = threading.Event(), threading.Event()

    def answer(seen, connection):
        if started:
            connection.sendall(STREAM_HEAD)
        arrived.set()
        if closed_by_peer(connection):
            left.set()

    data = LISTEN
    if last == "HTTP/1.0":
        data = data.replace(b"HTTP/1.1", b"HTTP/1.0")
    elif last:
        data = request("GET", "/mcp", last, "Upgrade: h2c")
    with server(answer) as upstream, layer(upstream.url) as port:
        with sent(port, data) as connection:
            assert arrived.wait(WAIT)
            if started:
                opened(connection)
            connection.sendall(STRAY[name])
            if abruptly:
                linger = struct.pack("ii", 1, 0)
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        assert left.wait(20), "the request to the server goes on without a client"
        assert upstream.connections == 1


@pytest.mark.parametrize("last", ["Connection: keep-alive", "Connection: close"])
def test_a_stray_line_end_does_not_touch_the_request_that_runs(last):
    arrived, gone = threading.Event(), []

    def answer(seen, connection):
        arrived.set()
        connection.settimeout(0.5)
        try:
            gone.append(connection.recv(1))
        except TimeoutError:
            connection.sendall(reply("200 OK", body=b"answer"))

    with server(answer) as upstream, layer(upstream.url) as port:
        with sent(port, post("/mcp", last)) as connection:
            assert arrived.wait(WAIT)
            connection.sendall(b"\r\n")
            got = read_answer(connection)
    assert (got.status, got.body, gone) == (200, b"answer", [])


def test_a_client_can_pile_up_64_kib_behind_a_request_and_no_more():
    arrived, go, left = threading.Event(), threading.Event(), threading.Event()

    def answer(seen, connection):
        if seen.target.endswith("runs"):
            arrived.set()
            if not go.wait(0.5) and closed_by_peer(connection):
                left.set()
                return
        connection.sendall(reply("200 OK", body=b"answer"))

    with server(answer) as upstream, layer(upstream.url) as port:
        go.set()
        behind = post("/mcp?behind", "Connection: close", body=b"x" * 65_000)
        got = everything(port, request("GET", "/mcp?runs") + behind)
        assert got.count(b"HTTP/1.1 200 OK") == 2 and got.endswith(b"answer")
        assert [len(seen.body) for seen in upstream.requests] == [0, 65_000]
        go.clear()
        arrived.clear()
        with sent(port, request("GET", "/mcp?runs")) as connection:
            assert arrived.wait(WAIT)
            try:
                connection.sendall(b"x" * 65_537)
            except OSError:
                pass
            assert left.wait(20), "the connection was not dropped"
            assert closed_by_peer(connection)
        assert upstream.connections == 3


# What the relay cannot do; its docstring says so


def test_an_answer_given_before_a_large_body_was_read_is_lost():
    """The body must not fit into the buffers between the two: once all of it is sent, the layer
    reads the answer and passes it on."""
    listener = socket.create_server(("127.0.0.1", 0))
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)

    def refuse_at_once():
        connection, _ = listener.accept()
        with connection:
            connection.recv(1024)
            connection.sendall(reply("401 Unauthorized", "WWW-Authenticate: Bearer"))

    thread = threading.Thread(target=refuse_at_once)
    thread.start()
    with listener, layer(f"http://127.0.0.1:{listener.getsockname()[1]}/mcp") as port:
        assert ask(port, post("/mcp", body=b"x" * 3_000_000)).status == 502
        thread.join(WAIT)


def test_a_client_that_closes_its_sending_side_counts_as_gone():
    arrived, left = threading.Event(), threading.Event()

    def answer(seen, connection):
        arrived.set()
        if closed_by_peer(connection):
            left.set()

    with server(answer) as upstream, layer(upstream.url) as port:
        with sent(port, post("/mcp")) as connection:
            assert arrived.wait(WAIT)
            connection.shutdown(socket.SHUT_WR)
            assert left.wait(WAIT)
            assert connection.recv(1) == b""
