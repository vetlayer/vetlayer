"""An answer the layer gives without having read the body still reaches the client: the layer
reads what the client sends for a while, keeps none of it, and then ends the connection."""

import socket
import threading
import time

import pytest
from http_proxy_support import (
    OK,
    WAIT,
    always,
    ask,
    chunk,
    closed_by_peer,
    everything,
    layer,
    post,
    read_answer,
    request,
    sent,
    server,
)

EXPECT = "Expect: 100-continue"


@pytest.mark.parametrize(("size", "times"), [(300_000, 60), (3_000_000, 25)])
@pytest.mark.parametrize(
    ("path", "header", "status"),
    [
        ("/other", "X-A: 1", 404),
        ("/mcp", "Origin: http://bikeshop.example", 403),
        ("/mcp", "Connection: authorization", 400),
        ("/mcp?cap", "X-A: 1", 413),
    ],
)
def test_a_client_that_sends_a_large_body_gets_the_answer_every_time(
    size, times, path, header, status
):
    data = post(path, header, body=b"x" * size)
    cap = {"body": 1000} if status == 413 else {}
    with server(always(OK)) as upstream, layer(upstream.url, **cap) as port:
        told = []
        for _ in range(times):
            try:
                answer = ask(port, data)
                told.append((answer.status, answer.whole))
            except OSError as error:
                told.append(type(error).__name__)
        assert upstream.connections == 0
    assert told == [(status, True)] * times


def test_a_body_in_chunks_that_passes_the_cap_is_read_on_too():
    body = b"".join(chunk(b"x" * 50_000) for _ in range(20)) + b"0\r\n\r\n"
    data = request("POST", "/mcp", "Transfer-Encoding: chunked", body=body)
    with server(always(OK)) as upstream, layer(upstream.url, body=1000) as port:
        assert [ask(port, data).status for _ in range(30)] == [413] * 30
        assert upstream.connections == 0


def test_a_client_that_never_ends_its_body_is_cut_off_at_the_limit():
    data = request("POST", "/other", "Content-Length: 99999999", body=b"x")
    stop = threading.Event()

    def drip(connection: socket.socket) -> None:
        try:
            while not stop.wait(0.02):
                connection.sendall(b"x")
        except OSError:
            pass

    with server(always(OK)) as upstream, layer(upstream.url, discard=0.5) as port:
        with sent(port, data) as connection:
            before = time.monotonic()
            dripping = threading.Thread(target=drip, args=(connection,))
            dripping.start()
            try:
                answer = read_answer(connection)
                assert (answer.status, answer.whole) == (404, True)
                assert closed_by_peer(connection)
                assert time.monotonic() - before > 0.4, "the layer did not read on"
            finally:
                stop.set()
                dripping.join(WAIT)
        assert upstream.connections == 0


def test_the_limit_is_two_seconds():
    from vetlayer.proxy import http

    assert http.Limits().discard == 2


@pytest.mark.parametrize("path", ["/other", "/mcp"])
def test_a_client_that_waits_for_a_100_is_not_asked_for_its_body(path):
    data = request("POST", path, "Content-Length: 5000", EXPECT)
    with server(always(OK)) as upstream, layer(upstream.url, body=1000, discard=WAIT) as port:
        before = time.monotonic()
        got = everything(port, data)
        assert time.monotonic() - before < WAIT / 2, "the layer waited for a body"
        assert upstream.connections == 0
    assert got.startswith(b"HTTP/1.1 404 " if path == "/other" else b"HTTP/1.1 413 ")
    assert b"100 Continue" not in got and got.count(b"HTTP/1.1") == 1


def test_a_client_that_was_given_its_100_is_read_on():
    head = request("POST", "/mcp", "Transfer-Encoding: chunked", EXPECT)
    with server(always(OK)) as upstream, layer(upstream.url, body=1000) as port:
        with sent(port, head) as connection:
            assert connection.recv(1000).startswith(b"HTTP/1.1 100 ")
            connection.sendall(chunk(b"x" * 2_000_000) + b"0\r\n\r\n")
            assert read_answer(connection).status == 413
        assert upstream.connections == 0
