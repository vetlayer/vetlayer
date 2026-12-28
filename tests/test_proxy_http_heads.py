"""What the HTTP relay does where two readers could find a different end: of a line of the head, of
a body in chunks, or of a body nobody read. It refuses the head, or ends the connection, so that
nothing can hide behind the first request."""

import re
import socket
import time

import h11
import pytest
from http_proxy_support import (
    LAST_CHUNK,
    OK,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    everything,
    layer,
    post,
    read_answer,
    request,
    sent,
    server,
)
from test_proxy_http_relay import OWN, assert_closed_after, assert_own

from vetlayer.proxy import http

CHUNKED = "Transfer-Encoding: chunked"
SECOND = request("GET", "/mcp?second", "Connection: close")


@pytest.fixture(scope="module")
def running():
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        yield upstream, port


@pytest.fixture(autouse=True)
def nothing_seen_yet(running):
    running[0].requests.clear()


def statuses(answers: bytes) -> list[int]:
    return [int(status) for status in re.findall(rb"HTTP/1\.1 (\d{3}) ", answers)]


# A head: (up to the byte that makes it odd, the rest)

ODD = {
    "every line": (b"POST /mcp HTTP/1.1\n", b"Host: a\nContent-Length: 2\n\n{}"),
    "the first line": (b"GET /mcp HTTP/1.1\n", b"Host: a\r\n\r\n"),
    "a header": (
        b"POST /mcp HTTP/1.1\r\nHost: a\r\nX: b\n",
        b"Content-Length: 2\r\n\r\n{}",
    ),
    "the last line": (b"GET /mcp HTTP/1.1\r\nHost: a\r\nX: b\n", b"\r\n" + SECOND),
    "the end": (b"GET /mcp HTTP/1.1\r\nHost: a\r\n\n", SECOND),
    "a hidden request": (
        b"GET /mcp?a HTTP/1.1\r\nHost: a\r\nX: b\n",
        b"\nPOST /mcp?hidden HTTP/1.1\nHost: a\r\nContent-Length: 2\r\n\r\n{}",
    ),
    "folded with spaces": (b"GET /mcp HTTP/1.1\r\nHost: a\r\nX: 1\r\n ", b" two\r\n\r\n"),
    "folded with a tab": (b"GET /mcp HTTP/1.1\r\nHost: a\r\nX: 1\r\n\t", b"two\r\n\r\n"),
    "folded coding": (
        b"POST /mcp HTTP/1.1\r\nHost: a\r\nTransfer-Encoding:\r\n ",
        b"chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
    ),
    "a coding in a fold": (
        b"POST /mcp HTTP/1.1\r\nHost: a\r\nContent-Length: 2\r\nX: 1\r\n ",
        b"Transfer-Encoding: chunked\r\n\r\n{}",
    ),
    "folded length": (
        b"POST /mcp HTTP/1.1\r\nHost: a\r\nContent-Length:\r\n ",
        b"2\r\n\r\n{}",
    ),
    "folded origin": (
        b"POST /mcp HTTP/1.1\r\nHost: a\r\nOrigin: http://localhost\r\n ",
        b".example\r\nContent-Length: 2\r\n\r\n{}",
    ),
    "a fold after the first line": (b"GET /mcp HTTP/1.1\r\n ", b"X: 1\r\nHost: a\r\n\r\n"),
    "a line of a space": (b"GET /mcp HTTP/1.1\r\nHost: a\r\n ", b"\r\n\r\n"),
}


@pytest.mark.parametrize("name", ODD)
def test_a_head_that_two_readers_read_differently_is_refused(running, name):
    upstream, port = running
    assert_closed_after(port, b"".join(ODD[name]), 400)
    assert upstream.requests == []


@pytest.mark.parametrize("name", ODD)
def test_such_a_head_is_refused_before_it_is_complete_and_byte_by_byte(running, name):
    upstream, port = running
    with sent(port, b"") as connection:
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for byte in ODD[name][0]:
            connection.sendall(bytes([byte]))
        assert_own(read_answer(connection), 400, closes=True)
        assert closed_by_peer(connection)
    assert upstream.requests == []


@pytest.mark.parametrize("name", ODD)
def test_such_a_head_behind_a_good_request_is_refused_too(running, name):
    upstream, port = running
    got = everything(port, request("GET", "/mcp?first") + b"".join(ODD[name]))
    assert statuses(got) == [200, 400] and got.endswith(OWN[400])
    assert [seen.target for seen in upstream.requests] == ["/mcp?first"]


def test_good_requests_sent_together_are_answered_in_order(running):
    upstream, port = running
    # The body holds what a head may not.
    data = [post("/mcp?1", body=b"a\n\n b\r\n c"), request("GET", "/x"), post("/mcp?2"), SECOND]
    assert statuses(everything(port, b"".join(data))) == [200, 404, 200, 200]
    assert [seen.target for seen in upstream.requests] == ["/mcp?1", "/mcp?2", "/mcp?second"]


def test_a_good_head_that_comes_byte_by_byte_is_relayed(running):
    upstream, port = running
    with sent(port, b"") as connection:
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for byte in post("/mcp", "X-A: 1", "X-B:"):
            connection.sendall(bytes([byte]))
        assert read_answer(connection).status == 200
    assert upstream.requests[0].body == b"{}"


@pytest.mark.parametrize("cut", [1, 2, 3])
def test_a_head_cut_in_its_last_four_bytes_ends_before_the_body(running, cut):
    """The body holds what a head may not; it comes in one piece with the end of the head."""
    upstream, port = running
    body = b"a\n\n b\n c"
    data = post("/mcp", body=body)
    at = data.index(b"\r\n\r\n") + cut
    with sent(port, data[:at]) as connection:
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        time.sleep(0.05)  # so that the two are not read as one; if they are, nothing is tested
        connection.sendall(data[at:])
        assert read_answer(connection).status == 200
    assert upstream.requests[0].body == body


def test_a_head_is_judged_up_to_its_end_wherever_it_was_cut():
    """As above, without the wire: here the cut is certain."""
    data = b"POST /mcp HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\n\n\n "
    for at in range(1, len(data)):
        connection = http._Connection(h11.SERVER)
        events = []
        for part in (data[:at], data[at:]):
            connection.receive_data(part)
            while (event := connection.next_event()) not in (h11.NEED_DATA, h11.PAUSED):
                events.append(event)
        assert [type(event) for event in events if type(event) is not h11.Data] == [
            h11.Request,
            h11.EndOfMessage,
        ], at
        assert b"".join(e.data for e in events if type(e) is h11.Data) == b"\n\n "


def test_a_body_that_cannot_be_read_after_its_answer_began_gets_no_second_answer(tmp_path):
    """The layer has sent a 404 and reads on; what comes is no chunk."""
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as proxy:
        data = request("POST", "/other", CHUNKED, body=chunk(b"{}"))
        with sent(proxy.port, data) as connection:
            got = b""
            while OWN[404] not in got:
                got += connection.recv(65536)
            connection.sendall(b"no chunk\r\n")
            assert closed_by_peer(connection)
        assert ask(proxy.port, request("GET", "/mcp")).status == 200
        proxy.stop()
        assert proxy.quiet, "the layer tried to answer twice"
        assert upstream.connections == 1


# The size of a head


def test_a_long_head_that_comes_in_pieces_is_relayed(running):
    upstream, port = running
    token = "t" * 40 * 1024
    data = request("GET", "/mcp", f"Authorization: Bearer {token}")
    with sent(port, b"") as connection:
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for start in range(0, len(data), 500):
            connection.sendall(data[start : start + 500])
        assert read_answer(connection).status == 200
    assert upstream.requests[0].all("authorization") == [f"Bearer {token}"]


def test_a_head_without_an_end_is_refused_at_64_kib(running):
    upstream, port = running
    data = b"GET /mcp HTTP/1.1\r\nHost: a\r\nX: "
    assert_closed_after(port, data.ljust(64 * 1024 + 1, b"x"), 400)
    assert upstream.requests == []


# The end of a body in chunks


@pytest.mark.parametrize(
    "end",
    [b"0\r\n\r\n", b"0\r\n\n", b"0\r\nX: a\n\n", b"0\r\nX: a\r\n\r\n", b"0\r\nX: a\n\r\n"],
)
@pytest.mark.parametrize("path", ["/mcp", "/other"])
def test_nothing_is_read_behind_a_body_in_chunks(running, end, path):
    upstream, port = running
    first = request("POST", path, CHUNKED, body=chunk(b"{}") + end)
    got = everything(port, first + SECOND)
    assert statuses(got) == [200 if path == "/mcp" else 404]
    assert b"\r\nconnection: close\r\n" in got.lower()
    assert got.endswith(b'{"ok":true}' if path == "/mcp" else OWN[404])
    assert [seen.body for seen in upstream.requests] == ([b"{}"] if path == "/mcp" else [])


@pytest.mark.parametrize("answer", [b"", b"HTTP/1.1 777 x\r\n\r\n"])
def test_a_502_to_a_body_in_chunks_ends_the_connection_too(answer):
    with server(always(answer)) as upstream, layer(upstream.url) as port:
        first = request("POST", "/mcp", CHUNKED, body=LAST_CHUNK)
        assert statuses(everything(port, first + SECOND)) == [502]
        assert upstream.connections == 1


# A body that was not read


@pytest.mark.parametrize(
    "framing", [[CHUNKED], ["Content-Length: 56"], ["Expect: 100-continue", "Content-Length: 56"]]
)
@pytest.mark.parametrize(("path", "status"), [("/other", 404), ("/mcp", 403)])
def test_an_answer_before_the_body_ends_the_connection(running, framing, path, status):
    upstream, port = running
    assert_closed_after(port, request("POST", path, "Origin: null", *framing), status)
    assert upstream.requests == []


@pytest.mark.parametrize("framing", [[], ["Content-Length: 0"], ["Content-Length: 00"]])
@pytest.mark.parametrize(("path", "status"), [("/other", 404), ("/mcp", 403)])
def test_an_answer_to_a_request_without_a_body_keeps_the_connection(running, framing, path, status):
    upstream, port = running
    with sent(port, request("POST", path, "Origin: null", *framing)) as connection:
        assert_own(read_answer(connection), status)
        connection.sendall(request("GET", "/mcp"))
        assert read_answer(connection).status == 200


# What `Connection` may name


@pytest.mark.parametrize(
    "named",
    [
        "x-mine",
        "X-Forwarded-For",
        "forwarded",
        "Content-Encoding",
        "content-length",
        "host",
        "Authorization",
        "cookie",
        "origin",
        "content-type",
        "last-event-id",
        "accept-encoding",
        "Mcp-Session-Id",
        "MCP-",
        "close;x",
        "close x",
    ],
)
def test_connection_may_not_name_a_header_of_the_request(running, named):
    upstream, port = running
    for data in (
        request("POST", "/mcp", f"Connection: {named}"),
        request("POST", "/mcp", f"Connection: close, {named}"),
        request("POST", "/mcp", "Connection: keep-alive", f"connection:\t{named} ,"),
    ):
        assert_closed_after(port, data, 400)
    assert upstream.requests == []


def test_connection_may_name_every_header_of_the_connection(running):
    upstream, port = running
    names = "Close,, keep-alive ,TE,\tTrailer, Transfer-Encoding, Proxy-Connection, Upgrade, "
    names += "Proxy-Authorization, HTTP2-Settings, connection,"
    assert ask(port, request("GET", "/mcp", f"Connection: {names}", "TE: x")).status == 200
    assert upstream.requests[0].names() == ["host", "accept-encoding"]


def test_an_offer_of_http_2_is_answered_as_http_1_1(running):
    """What Java's HttpClient sends with every request to a plain http address."""
    upstream, port = running
    offer = ["Connection: Upgrade, HTTP2-Settings", "Upgrade: h2c", "HTTP2-Settings: AAMAAABk"]
    with sent(port, post("/mcp", *offer)) as connection:
        for _ in range(2):
            assert read_answer(connection).status == 200
            connection.sendall(post("/mcp", *offer))
    assert upstream.requests[0].names() == ["host", "content-length", "accept-encoding"]
