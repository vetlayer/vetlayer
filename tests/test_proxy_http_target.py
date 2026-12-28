"""Where the HTTP relay connects, and which paths it relays, is not for a request to choose.

The command of these tests runs with the proxy variables of its environment set to a second
server, which nobody may ever connect to."""

import os

import pytest
from conftest import PROXY_VARIABLES
from http_proxy_support import OK, Seen, always, ask, command, layer, request, server


@pytest.fixture(scope="module")
def running(tmp_path_factory):
    """The upstream, a second server that must stay alone, and the port of the command."""
    with server(always(OK)) as upstream, server(always(OK)) as other:
        elsewhere = f"http://127.0.0.1:{other.port}"
        kept = {n: v for n, v in os.environ.items() if n.upper() not in PROXY_VARIABLES}
        env = kept | {
            name: elsewhere
            for upper in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
            for name in (upper, upper.lower())
        }
        directory = tmp_path_factory.mktemp("target")
        with command(upstream.url, directory, env=env) as proxy:
            yield upstream, other, proxy.port
            proxy.stop()
            assert proxy.quiet
        assert other.connections == 0


NOT_RELAYED = [
    "/",
    "/other",
    "/mcp/",
    "/mcp/x",
    "/MCP",
    "/%6dcp",
    "/mc%70",
    "/mcp%20",
    "/mcp%00",
    "/mcp;x",
    "/mcp#x",
    "/mcp\\",
    "\\mcp",
    "//mcp",
    "/./mcp",
    "/x/../mcp",
    "/%2e/mcp",
    "mcp",
    "*",
    "?x",
    "/?/mcp",
    "/.well-known",
    "/.well-known/",
    "/.well-known/x/",
    "/.well-known//x",
    "/.well-known/.",
    "/.well-known/..",
    "/.well-known/./x",
    "/.well-known/../mcp",
    "/.well-known/x/../../mcp",
    "/.well-known/%2e%2e/mcp",
    "/.well-known/.%2e/mcp",
    "/.well-known//../mcp",
    "/.well-known/..;/mcp",
    "/.well-known/x;y",
    "/.well-known/..\\mcp",
    "/.well-known/\\..\\mcp",
    "/.well-known/%5c..%5cmcp",
    "/.well-known/..%2fmcp",
    "/.well-known/%78",
    "/.well-known/x:y",
    "/.well-known/x#y",
    "/.WELL-KNOWN/x",
    "/%2ewell-known/x",
    "//.well-known/x",
    "/x/.well-known/x",
]
RELAYED = [
    "/mcp",
    "/mcp?x=/other",
    "/mcp?http://other.example/",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-authorization-server/a.b_c~d-E/9",
    "/.well-known/...",
    "/.well-known/.hidden/..x",
    "/.well-known/x?y=../mcp",
]


@pytest.mark.parametrize("target", NOT_RELAYED)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_another_path_is_a_404_and_the_server_is_not_contacted(running, method, target):
    upstream, _, port = running
    before = upstream.connections
    answer = ask(port, request(method, target))
    assert (answer.status, answer.body) == (404, b"VetLayer does not relay this path.\n")
    assert upstream.connections == before


@pytest.mark.parametrize("target", RELAYED)
def test_these_paths_are_relayed_as_they_came(running, target):
    upstream, _, port = running
    upstream.requests.clear()
    assert ask(port, request("GET", target)).status == 200
    assert [seen.target for seen in upstream.requests] == [target]


WELL_KNOWN = "/.well-known/oauth-protected-resource/mcp"


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_a_well_known_path_is_relayed_for_what_reads_it(running, method):
    upstream, _, port = running
    upstream.requests.clear()
    assert ask(port, request(method, WELL_KNOWN, "Content-Length: 0")).status == 200
    assert [(seen.method, seen.target) for seen in upstream.requests] == [(method, WELL_KNOWN)]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "get", "GETS", "QUERY"])
def test_a_well_known_path_carries_no_message(running, method):
    """A server that does not look at the path would take one for a message to its MCP address."""
    upstream, _, port = running
    before = upstream.connections
    for headers in ([], ["Content-Length: 2"], ["Transfer-Encoding: chunked"]):
        assert ask(port, request(method, WELL_KNOWN, *headers)).status == 404
    assert upstream.connections == before


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
@pytest.mark.parametrize("framing", ["Content-Length: 2", "Transfer-Encoding: chunked"])
def test_a_body_to_a_well_known_path_is_a_400(running, method, framing):
    upstream, _, port = running
    before = upstream.connections
    assert ask(port, request(method, WELL_KNOWN, framing)).status == 400
    assert upstream.connections == before


def test_an_upstream_path_that_is_well_known_carries_messages():
    with server(always(OK)) as upstream:
        with layer(f"http://127.0.0.1:{upstream.port}/.well-known/mcp") as port:
            data = request("POST", "/.well-known/mcp", "Content-Length: 2", body=b"{}")
            assert ask(port, data).status == 200
            assert ask(port, data.replace(b"/mcp", b"/other", 1)).status == 404
    assert [seen.body for seen in upstream.requests] == [b"{}"]


@pytest.mark.parametrize("scheme", ["http", "https", "HTTP", "ftp"])
@pytest.mark.parametrize("path", ["/mcp", "/.well-known/x", ""])
def test_a_request_line_that_names_a_server_is_a_404(running, scheme, path):
    upstream, other, port = running
    before = upstream.connections
    for named in (upstream.port, other.port):
        target = f"{scheme}://127.0.0.1:{named}{path}"
        assert ask(port, request("GET", target)).status == 404
    assert (upstream.connections, other.connections) == (before, 0)


def test_no_header_moves_the_target(running):
    upstream, other, port = running
    upstream.requests.clear()
    place = f"127.0.0.1:{other.port}"
    moving = [
        f"X-Forwarded-Host: {place}",
        f"X-Forwarded-Server: {place}",
        f"X-Forwarded-Port: {other.port}",
        f"X-Host: {place}",
        "X-Original-URL: /other",
        "X-Rewrite-URL: /other",
        "X-Forwarded-Prefix: /other",
        f"Forwarded: host={place};proto=https",
        f"Location: http://{place}/mcp",
    ]
    assert ask(port, request("GET", "/mcp", *moving, host=place)).status == 200
    (seen,) = upstream.requests
    assert isinstance(seen, Seen) and seen.target == "/mcp" and seen.all("host") == [place]
    assert other.connections == 0


@pytest.mark.parametrize(
    ("path", "target", "status"),
    [
        ("", "/", 200),
        ("", "/mcp", 404),
        ("/", "/", 200),
        ("/", "", 400),
        ("/mcp/", "/mcp/", 200),
        ("/mcp/", "/mcp", 404),
        ("/%6dcp", "/%6dcp", 200),
        ("/%6dcp", "/mcp", 404),
        ("//mcp", "//mcp", 200),
        ("//mcp", "/mcp", 404),
        ("/caf\xe9", "/caf%C3%A9", 200),
        ("/caf\xe9", "/caf%c3%a9", 404),
        ("/a/b", "/a/b", 200),
        ("/a/b", "/b", 404),
    ],
)
def test_the_path_is_the_one_of_the_upstream_address_to_the_byte(path, target, status):
    with server(always(OK)) as upstream:
        with layer(f"http://127.0.0.1:{upstream.port}{path}") as port:
            assert ask(port, request("GET", target)).status == status
        assert [seen.target for seen in upstream.requests] == ([target] if status == 200 else [])
