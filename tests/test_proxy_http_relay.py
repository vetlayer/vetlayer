"""The HTTP relay changes nothing it does not name: a request reaches the server, and the answer
the client, as without the layer. And the answers the layer makes itself."""

import gzip
import json
import logging
import re

import pytest
from http_proxy_support import (
    LAST_CHUNK,
    OK,
    STREAM_HEAD,
    Answer,
    Headers,
    Seen,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    end_to_end,
    layer,
    post,
    read_answer,
    reply,
    request,
    sent,
    server,
)
from url_servers import closed_port

JSON = "Content-Type: application/json"
BOTH = "Accept: application/json, text/event-stream"
SESSION = "Mcp-Session-Id: bikeshop-session-1"
NEW = "Mcp-Protocol-Version: 2026-07-28"


def rpc(method: str, params: dict | None = None, number: int | None = 1) -> bytes:
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    return json.dumps(message if number is None else message | {"id": number}).encode()


def result(value: dict) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "result": value}).encode()


def events(*parts: bytes) -> bytes:
    return STREAM_HEAD + b"".join(chunk(part) for part in parts) + LAST_CHUNK


CALL = rpc("tools/call", {"name": "get_ticket", "arguments": {"ticket_id": 1}})
TOOLS = {"tools": [{"name": "get_ticket", "inputSchema": {"type": "object"}}]}
ASKS = {"resultType": "input_required", "requestState": "s-1", "inputRequests": {"ok": {}}}

# (what it is, the request, the server's answer)
OLD_STYLE = [
    (
        "initialize",
        post("/mcp", JSON, BOTH, body=rpc("initialize", {"protocolVersion": "2025-11-25"})),
        reply("200 OK", JSON, SESSION, body=result({"protocolVersion": "2025-11-25"})),
    ),
    (
        "notification",
        post("/mcp", JSON, BOTH, SESSION, body=rpc("notifications/initialized", number=None)),
        reply("202 Accepted"),
    ),
    (
        "json answer",
        post("/mcp", JSON, BOTH, SESSION, body=rpc("tools/list")),
        reply("200 OK", JSON, body=result(TOOLS)),
    ),
    (
        "stream answer",
        post("/mcp", JSON, BOTH, SESSION, body=CALL),
        events(b"event: message\nid: 1\ndata: {}\n\n", b": still here\r\n\r\n", b"data: a\r\rb"),
    ),
    (
        "standing stream",
        request("GET", "/mcp", "Accept: text/event-stream", SESSION, "Last-Event-ID: 7"),
        events(b"id: 8\ndata: {}\n\n"),
    ),
    ("delete", request("DELETE", "/mcp", SESSION), reply("200 OK")),
    (
        "ended session",
        post("/mcp", JSON, BOTH, SESSION, body=rpc("tools/list")),
        reply("404 Not Found", JSON, body=b'{"jsonrpc":"2.0","id":null,"error":{}}'),
    ),
]
NEW_STYLE = [
    (
        "discover",
        post("/mcp", JSON, BOTH, NEW, "Mcp-Method: server/discover", body=rpc("server/discover")),
        reply("200 OK", JSON, body=result({"supportedVersions": ["2026-07-28"]})),
    ),
    (
        "list",
        post("/mcp", JSON, BOTH, NEW, "Mcp-Method: tools/list", body=rpc("tools/list")),
        reply("200 OK", JSON, body=result(TOOLS)),
    ),
    (
        "call",
        post(
            "/mcp",
            JSON,
            BOTH,
            NEW,
            "Mcp-Method: tools/call",
            "Mcp-Name: get_ticket",
            "Mcp-Param-Ticket-Id: 1",
            body=CALL,
        ),
        reply("200 OK", JSON, body=result({"content": []})),
    ),
    (
        "input required",
        post("/mcp", JSON, BOTH, NEW, "Mcp-Method: tools/call", "Mcp-Name: x", body=CALL),
        reply("200 OK", JSON, body=result(ASKS)),
    ),
]
ANSWERS = [
    (
        "sign in",
        post("/mcp", JSON),
        reply(
            "401 Unauthorized",
            'WWW-Authenticate: Bearer resource_metadata="https://bikeshop.example/x"',
            "Www-Authenticate: Basic",
            body=b"{}",
        ),
    ),
    ("server error", post("/mcp", JSON), reply("500 Internal Server Error", body=b"oops")),
    (
        "compressed although not asked for",
        post("/mcp", "Accept-Encoding: gzip, br"),
        reply("200 OK", JSON, "Content-Encoding: gzip", body=gzip.compress(b"{}" * 99, mtime=0)),
    ),
    (
        "two cookies",
        post("/mcp"),
        reply("200 OK", "Set-Cookie: a=1; Path=/", "X-Between: 1", "Set-Cookie: b=2"),
    ),
    ("odd status", post("/mcp"), reply("499 Client Went Home", body=b"x")),
    ("highest status", post("/mcp"), reply("599 ", body=b"x")),
    (
        "head",
        request("HEAD", "/mcp"),
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 90\r\n\r\n",
    ),
    ("options", request("OPTIONS", "/mcp"), reply("204 No Content", "Allow: POST", length=False)),
    ("not modified", request("GET", "/mcp"), reply("304 Not Modified", "Etag: x", length=False)),
    ("no length", request("GET", "/mcp"), b"HTTP/1.1 200 OK\r\nX-A: 1\r\n\r\nuntil the end"),
    ("empty stream", request("GET", "/mcp"), events()),
    (
        "odd characters",
        request("GET", "/mcp", "X-Name: caf\xe9 \t x"),
        reply("200 OK", "X-B: \xff"),
    ),
    ("empty value", request("GET", "/mcp", "X-Empty:"), reply("200 OK", "X-None:")),
    ("large body", post("/mcp", body=b"q" * 3_000_000), reply("200 OK", body=b"a" * 3_000_000)),
    (
        "metadata",
        request("GET", "/.well-known/oauth-protected-resource/mcp"),
        reply("200 OK", JSON, body=b"{}"),
    ),
    (
        "forwarded headers and repeats",
        request(
            "GET",
            "/mcp",
            "X-Forwarded-For: 192.0.2.7",
            "Cookie: a=1",
            "Forwarded: for=192.0.2.7",
            "X-Forwarded-For: 192.0.2.8",
            "Cookie: b=2",
            "User-Agent: rider",
            "Via: 1.1 door",
            "X-Forwarded-Proto: https",
        ),
        OK,
    ),
]


@pytest.fixture(scope="module")
def running(tmp_path_factory):
    """A server whose `answer` a test sets, and the command in front of it."""
    directory = tmp_path_factory.mktemp("relay")
    with server(always(OK)) as upstream, command(upstream.url, directory) as proxy:
        yield upstream, proxy.port
        proxy.stop()
        # Under pytest-xdist a worker runs some of the tests, so there can be any number of 401s.
        counted = rb"vetlayer proxy: \d+ requests? that [^\n]* not recorded\.\n"
        told = re.sub(counted, b"", proxy.err)
        assert told.count(b"\n") == 1 and not proxy.out, "it printed something about a request"


def expected_request(direct: Seen) -> tuple[str, str, Headers, bytes]:
    """What the server gets through the layer, from what it got without."""
    headers = end_to_end(direct.headers)
    if "accept-encoding" not in direct.names():
        headers.append(("accept-encoding", "identity"))
    headers = [(n, "identity" if n == "accept-encoding" else v) for n, v in headers]
    return direct.method, direct.target, headers, direct.body


def as_received(seen: Seen) -> tuple[str, str, Headers, bytes]:
    return seen.method, seen.target, [(n.lower(), v) for n, v in seen.headers], seen.body


def as_told(answer: Answer) -> tuple[int, Headers, bytes, bool]:
    return answer.status, end_to_end(answer.headers), answer.body, answer.whole


@pytest.mark.parametrize(
    "script", [OLD_STYLE, NEW_STYLE, *([row] for row in ANSWERS)], ids=lambda s: s[0][0]
)
def test_both_sides_get_what_they_get_without_the_layer(running, script):
    upstream, port = running
    for name, data, answer in script:
        upstream.answer = always(answer)
        upstream.requests.clear()
        direct, relayed = ask(upstream.port, data), ask(port, data)
        first, second = upstream.requests
        assert as_told(relayed) == as_told(direct), name
        assert as_received(second) == expected_request(first), name


def test_the_names_of_the_answers_headers_keep_their_letters(running):
    upstream, port = running
    upstream.answer = always(reply("200 OK", "X-MiXed: 1", "ETag: x"))
    names = [name for name, _ in ask(port, request("GET", "/mcp")).headers]
    assert names[:2] == ["X-MiXed", "ETag"]


def test_a_redirect_is_relayed_and_not_followed(running):
    upstream, port = running
    with server(always(OK)) as other:
        location = f"Location: {other.url}"
        upstream.answer = always(reply("307 Temporary Redirect", location))
        answer = ask(port, post("/mcp"))
        assert (answer.status, answer.all("location")) == (307, [other.url])
        assert other.connections == 0


@pytest.mark.parametrize(
    "query", ["a=1", "a=%6d&&=&b=a%2Fb+c", "/../?x??", "%", "a=#b", "a;b='\"<>\\^`{|}", "%00%ff"]
)
def test_the_query_is_passed_on_as_it_came(running, query):
    upstream, port = running
    upstream.answer = always(OK)
    upstream.requests.clear()
    assert ask(port, request("GET", f"/mcp?{query}")).status == 200
    assert [seen.target for seen in upstream.requests] == [f"/mcp?{query}"]


# The headers of the request


def relayed(running, data: bytes) -> Seen:
    upstream, port = running
    upstream.answer = always(OK)
    upstream.requests.clear()
    assert ask(port, data).status == 200
    (seen,) = upstream.requests
    return seen


HOST = ("host", "localhost")
IDENTITY = ("accept-encoding", "identity")


def test_the_server_gets_these_headers_and_no_other(running):
    assert as_received(relayed(running, request("GET", "/mcp")))[2] == [HOST, IDENTITY]


def test_headers_of_one_connection_are_dropped(running):
    seen = relayed(
        running,
        request(
            "GET",
            "/mcp",
            "X-First: 1",
            "Connection: keep-alive, TE",
            "Keep-Alive: timeout=5",
            "Proxy-Authorization: Basic eDp5",
            "Proxy-Connection: keep-alive",
            "TE: trailers",
            "Trailer: X-End",
            "Upgrade: h2c",
            "connection: Proxy-Connection ,close",
            "HTTP2-Settings: AAMAAABk",
            "X-Last: 1",
        ),
    )
    assert as_received(seen)[2] == [HOST, ("x-first", "1"), ("x-last", "1"), IDENTITY]


def test_the_wish_for_a_compressed_answer_is_replaced_where_it_stands(running):
    seen = relayed(
        running,
        request("GET", "/mcp", "Accept-Encoding: gzip", "X-A: 1", "Accept-Encoding: br, zstd"),
    )
    assert as_received(seen)[2] == [HOST, IDENTITY, ("x-a", "1")]


@pytest.mark.parametrize("parts", [[], [b"{}"], [b'{"a"', b":1}", b" "]])
def test_a_chunked_body_is_sent_with_its_length(running, parts):
    data = b"".join(map(chunk, parts)) + LAST_CHUNK
    seen = relayed(running, request("POST", "/mcp", "Transfer-Encoding: chunked", body=data))
    body = b"".join(parts)
    assert seen.body == body
    assert sorted(as_received(seen)[2]) == [IDENTITY, ("content-length", str(len(body))), HOST]


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_a_request_without_a_body_or_a_length_gets_none(running, method):
    assert "content-length" not in relayed(running, request(method, "/mcp")).names()


def test_a_length_of_zero_is_kept(running):
    assert relayed(running, post("/mcp", body=b"")).all("content-length") == ["0"]


def test_an_answer_with_a_length_and_chunks_is_relayed_without_the_length(running):
    upstream, port = running
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 999\r\nX-A: 1\r\nTransfer-Encoding: chunked\r\n\r\n"
    upstream.answer = always(head + chunk(b"whole") + LAST_CHUNK)
    answer = ask(port, request("GET", "/mcp"))
    assert (answer.status, answer.body, answer.whole) == (200, b"whole", True)
    assert end_to_end(answer.headers) == [("x-a", "1")]


def test_what_the_connection_of_an_answer_names_is_dropped(running):
    upstream, port = running
    upstream.answer = always(reply("200 OK", "X-Mine: 1", "Connection: close, x-mine", "X-A: 1"))
    assert end_to_end(ask(port, request("GET", "/mcp")).headers, "content-length") == [("x-a", "1")]


@pytest.mark.parametrize(
    ("url_host", "sent_host"),
    [
        ("127.0.0.1:{port}", "127.0.0.1:{port}"),
        ("localhost:{port}", "localhost:{port}"),
        ("LOCALHOST:0{port}", "localhost:{port}"),
    ],
)
def test_rewrite_host_sends_the_host_of_the_upstream_address(url_host, sent_host):
    with server(always(OK)) as upstream:
        url = f"http://{url_host.format(port=upstream.port)}/mcp"
        with layer(url, rewrite_host=True) as port:
            assert ask(port, request("GET", "/mcp", "X-Forwarded-Host: a.example")).status == 200
    (seen,) = upstream.requests
    assert as_received(seen)[2] == [
        ("host", sent_host.format(port=upstream.port)),
        ("x-forwarded-host", "a.example"),
        IDENTITY,
    ]


# The answers of the layer itself

OWN = {
    400: b"VetLayer could not relay this request.\n",
    403: b"VetLayer does not accept this origin.\n",
    404: b"VetLayer does not relay this path.\n",
    405: b"VetLayer does not relay this method.\n",
    413: b"VetLayer does not relay a body of this size.\n",
    502: b"VetLayer got no answer from the server.\n",
    504: b"VetLayer got no answer from the server in time.\n",
}


def assert_own(answer: Answer, status: int, *, closes: bool = False) -> None:
    headers = [("content-type", "text/plain"), ("content-length", str(len(OWN[status])))]
    if status == 405:
        headers.append(("allow", "GET, HEAD, OPTIONS, POST, DELETE"))
    if closes:
        headers.append(("connection", "close"))
    assert (answer.status, answer.body, answer.whole) == (status, OWN[status], True)
    assert [(name.lower(), value) for name, value in answer.headers] == headers


def assert_closed_after(port: int, data: bytes, status: int) -> None:
    """The layer answers `data` with `status` and ends the connection."""
    with sent(port, data) as connection:
        assert_own(read_answer(connection), status, closes=True)
        assert closed_by_peer(connection)


def refused(running, data: bytes, status: int) -> None:
    upstream, port = running
    before = upstream.connections
    assert_closed_after(port, data, status)
    assert upstream.connections == before


CHUNKED = "Transfer-Encoding: chunked"
NO_BODY = LAST_CHUNK


@pytest.mark.parametrize(
    "headers",
    [
        [CHUNKED, "Content-Length: 5"],
        ["Content-Length: 5", CHUNKED],
        ["Content-Length: 0", CHUNKED],
        ["Content-Length: 5", "Transfer-Encoding: Chunked"],
    ],
)
def test_a_body_framed_in_two_ways_is_refused(running, headers):
    refused(running, request("POST", "/mcp", *headers, body=NO_BODY), 400)


@pytest.mark.parametrize("path", ["/other", "/mcp"])
def test_a_body_framed_in_two_ways_ends_the_connection_whatever_the_answer(running, path):
    """What follows such a body is a request to one reader and a part of the body to another."""
    data = request("POST", path, "Origin: null", CHUNKED, "Content-Length: 5", body=NO_BODY)
    refused(running, data, 404 if path == "/other" else 403)


@pytest.mark.parametrize(
    "headers",
    [
        ["Transfer-Encoding: gzip"],
        ["Transfer-Encoding: gzip, chunked"],
        ["Transfer-Encoding: chunked, chunked"],
        ["Transfer-Encoding: identity"],
        ["Transfer-Encoding:"],
        [CHUNKED, CHUNKED],
        ["Content-Length: 5", "Content-Length: 6"],
        ["Content-Length: +5"],
        ["Content-Length: 5 5"],
        ["Host: other.example"],
        ["Bad Name: 1"],
        ["Transfer-Encoding : chunked"],
    ],
)
def test_a_request_the_web_server_cannot_read_is_refused(running, headers):
    refused(running, request("POST", "/mcp", *headers, body=NO_BODY), 400)


def test_a_chunked_body_in_an_old_request_is_refused(running):
    data = b"POST /mcp HTTP/1.0\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
    refused(running, data, 400)


def test_an_old_request_without_a_host_is_refused(running):
    refused(running, b"GET /mcp HTTP/1.0\r\n\r\n", 400)


# The methods

RELAYED = ["GET", "HEAD", "OPTIONS", "POST", "DELETE"]
OTHERS = ["post", "Post", "POSt", "get", "delete", "PUT", "PATCH", "TRACE", "QUERY", "m-SEARCH"]
OTHERS += ["CONNECT", "POST1", "XPOST", "*"]


@pytest.mark.parametrize("method", RELAYED)
def test_these_methods_are_relayed_as_they_came(running, method):
    assert relayed(running, request(method, "/mcp", "Content-Length: 0")).method == method


@pytest.mark.parametrize("method", OTHERS)
def test_any_other_method_is_a_405_and_the_server_is_not_contacted(running, method):
    """A server that does not look at the method would take the body for a message, and the layer
    would not have seen it."""
    upstream, port = running
    before = upstream.connections
    with sent(port, request(method, "/mcp")) as connection:
        assert_own(read_answer(connection), 405)
        connection.sendall(request(method, "/mcp?x", "Content-Length: 0"))
        assert_own(read_answer(connection), 405)
    for framing, body in (("Content-Length: 2", b"{}"), (CHUNKED, chunk(b"{}") + LAST_CHUNK)):
        assert_closed_after(port, request(method, "/mcp", framing, body=body), 405)
    assert upstream.connections == before


@pytest.mark.parametrize("method", [m for m in RELAYED if m != "POST"])
@pytest.mark.parametrize(
    ("framing", "body"),
    [("Content-Length: 2", b"{}"), (CHUNKED, chunk(b"{}") + LAST_CHUNK), (CHUNKED, LAST_CHUNK)],
)
def test_a_body_that_does_not_come_with_a_post_is_refused(running, method, framing, body):
    upstream, port = running
    before = upstream.connections
    with sent(port, request(method, "/mcp", framing, body=body)) as connection:
        answer = read_answer(connection, method)
        assert (answer.status, answer.body) == (400, b"" if method == "HEAD" else OWN[400])
        assert closed_by_peer(connection)
    assert upstream.connections == before


def test_another_path_is_a_404_whatever_the_method(running):
    for method in ("CONNECT", "PUT", "post"):
        assert_own(ask(running[1], request(method, "/other")), 404)


# The size of a body


def test_a_body_at_the_cap_is_relayed_and_one_over_it_is_not():
    with server(always(OK)) as upstream, layer(upstream.url, body=1000) as port:
        assert ask(port, post("/mcp", body=b"a" * 1000)).status == 200
        in_chunks = chunk(b"a" * 600) + chunk(b"a" * 400) + LAST_CHUNK
        assert ask(port, request("POST", "/mcp", CHUNKED, body=in_chunks)).status == 200
        assert [len(seen.body) for seen in upstream.requests] == [1000, 1000]
        # The length alone is enough: no byte of the body is waited for.
        assert_closed_after(port, request("POST", "/mcp", "Content-Length: 1001"), 413)
        expects = request("POST", "/mcp", "Content-Length: 1001", "Expect: 100-continue")
        assert_closed_after(port, expects, 413)
        too_long = chunk(b"a" * 600) + b"191\r\n" + b"a" * 401
        assert_closed_after(port, request("POST", "/mcp", CHUNKED, body=too_long), 413)
        assert upstream.connections == 2


def test_the_cap_is_the_one_the_command_was_given():
    from vetlayer.proxy import http

    assert http.read_settings("http://a", "127.0.0.1:0").limits.body == 4 * 1024 * 1024
    settings = http.read_settings("http://a", "127.0.0.1:0", max_body_mb="1024")
    assert settings.limits.body == 1024 * 1024 * 1024


# The origin of a request

OTHER = "https://bikeshop.example:8443"


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["http://127.0.0.1"],
        ["http://127.0.0.1:1", "https://localhost", "http://localhost:65535"],
        ["https://[::1]:8080"],
        [OTHER],
    ],
)
def test_an_origin_of_this_machine_or_an_allowed_one_is_relayed(origins):
    with server(always(OK)) as upstream, layer(upstream.url, allow_origin=[OTHER]) as port:
        assert ask(port, post("/mcp", *(f"Origin: {o}" for o in origins))).status == 200
        assert upstream.requests[0].all("origin") == origins


FOREIGN = [
    "",
    "null",
    "*",
    "http://bikeshop.example",
    "http://bikeshop.example:8443",
    "https://bikeshop.example:84431",
    "https://bikeshop.example:8443/",
    "http://localhost.bikeshop.example",
    "http://localhost:80.example",
    "http://localhost:",
    "http://localhost/",
    "http://a@localhost",
    "http://127.0.0.10",
    "http://127x0y0z1",
    "http://[::1",
    "ftp://localhost",
    "localhost",
    "http://localhost, http://localhost",
    "http://localhost:123456",
]


@pytest.mark.parametrize("path", ["/mcp", "/.well-known/x"])
def test_an_origin_of_somewhere_else_is_refused_on_loopback(path):
    with server(always(OK)) as upstream, layer(upstream.url, allow_origin=[OTHER]) as port:
        for origin in FOREIGN:
            assert_own(ask(port, request("GET", path, f"Origin: {origin}")), 403)
            both = request("GET", path, "Origin: http://localhost", f"Origin: {origin}")
            assert_own(ask(port, both), 403)
        assert upstream.connections == 0


def test_on_another_address_the_origin_is_for_the_server_to_check():
    with server(always(OK)) as upstream, layer(upstream.url, listen="0.0.0.0:0") as port:
        for origin in FOREIGN:
            assert ask(port, request("GET", "/mcp", f"Origin: {origin}")).status == 200
        assert [seen.all("origin") for seen in upstream.requests] == [[o] for o in FOREIGN]


def test_the_path_is_checked_first_then_the_origin_then_the_framing():
    odd = [CHUNKED, "Content-Length: 9999"]
    with server(always(OK)) as upstream, layer(upstream.url, body=10) as port:
        for path, origin, status in (
            ("/x", "null", 404),
            ("/mcp", "null", 403),
            ("/mcp", "http://localhost", 400),
        ):
            assert ask(port, request("POST", path, f"Origin: {origin}", *odd)).status == status
        assert upstream.connections == 0


# A server that does not answer


def test_a_server_that_cannot_be_reached_is_a_502():
    with closed_port() as nobody, layer(f"http://127.0.0.1:{nobody}/mcp") as port:
        assert_own(ask(port, post("/mcp")), 502)


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"HTTP/1.1 200 OK\r\nX-Half: ",
        b"SSH-2.0-OpenSSH_9.0\r\n",
        b"HTTP/1.1 200 OK\r\nBad Header Line\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\n",
        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: x\r\nConnection: upgrade\r\n\r\n",
        b"HTTP/1.1 100 Continue\r\n\r\n",
        b"HTTP/1.1 600 Far Out\r\nContent-Length: 1\r\n\r\nx",
        b"HTTP/1.1 999 \r\n\r\n",
    ],
)
def test_an_answer_without_a_status_a_client_can_get_is_a_502_and_not_asked_again(running, answer):
    upstream, port = running
    upstream.answer = always(answer)
    before = upstream.connections
    assert_own(ask(port, post("/mcp")), 502)
    assert upstream.connections == before + 1


def test_a_server_that_says_nothing_in_time_is_a_504():
    def silent(seen, connection):
        closed_by_peer(connection)

    with server(silent) as upstream, layer(upstream.url, first_byte=0.2) as port:
        assert_own(ask(port, post("/mcp")), 504)
        assert upstream.connections == 1


def test_a_server_that_cannot_be_reached_in_time_is_a_504(monkeypatch):
    import anyio

    async def never(*args, **options):
        await anyio.sleep_forever()

    with server(always(OK)) as upstream, layer(upstream.url, connect=0.2) as port:
        monkeypatch.setattr("anyio.connect_tcp", never)
        assert_own(ask(port, post("/mcp")), 504)
        assert upstream.connections == 0


def test_the_first_byte_limit_does_not_cut_a_body():
    def slow(seen, connection):
        connection.sendall(STREAM_HEAD + chunk(b"one"))
        upstream.stopping.wait(1)  # well past the limit
        connection.sendall(chunk(b"two") + LAST_CHUNK)

    with server(slow) as upstream, layer(upstream.url, first_byte=0.4) as port:
        answer = ask(port, request("GET", "/mcp"))
    assert (answer.body, answer.whole) == (b"onetwo", True)


# Connections


def test_a_connection_to_the_server_is_used_for_one_request():
    """A server can close a connection that is kept while a POST is on its way to it."""
    left = []

    def answer_and_stay(seen, connection):
        connection.sendall(OK)
        left.append(closed_by_peer(connection))

    with server(answer_and_stay) as upstream, layer(upstream.url) as port:
        for number in (1, 2):
            assert ask(port, post("/mcp")).status == 200
            assert upstream.connections == number
    assert left == [True, True]


def test_the_client_can_send_more_than_one_request_on_a_connection():
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        data = [post("/mcp"), request("GET", "/other"), post("/mcp", "Connection: close")]
        with sent(port, b"") as connection:
            statuses = []
            for part in data:
                connection.sendall(part)
                statuses.append(read_answer(connection).status)
            assert closed_by_peer(connection)
    assert statuses == [200, 404, 200] and len(upstream.requests) == 2


# What the command prints


def test_a_fault_of_a_connection_is_told_once_with_a_fixed_sentence(monkeypatch, capfd):
    """No request that is known makes the web server fail inside, so this test does."""
    from vetlayer.proxy import http

    def fail(self, data):
        raise ValueError("zq-planted-" + data.decode())

    monkeypatch.setattr(http._Protocol, "data_received", fail)
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        for _ in range(3):
            with sent(port, request("GET", "/mcp")) as connection:
                assert closed_by_peer(connection)
    out, err = capfd.readouterr()
    sentence = "vetlayer proxy: a connection failed inside the relay; later ones are not reported."
    assert (out, err) == ("", sentence + "\n")


def test_the_loggers_of_the_libraries_are_as_before_when_the_layer_has_ended():
    names = ("uvicorn", "asyncio", "httpcore2", "httpx2")
    before = [(logging.getLogger(n).propagate, list(logging.getLogger(n).handlers)) for n in names]
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        assert ask(port, post("/mcp")).status == 200
    after = [(logging.getLogger(n).propagate, list(logging.getLogger(n).handlers)) for n in names]
    assert after == before
