"""Whose `Host` the HTTP relay accepts on a loopback address.

A web page whose own name was made to point at 127.0.0.1 is of the same origin as the relay for
the browser, and its GET names no origin. What it cannot change is the name in `Host`."""

import pytest
from http_proxy_support import (
    LAST_CHUNK,
    OK,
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
    request,
    sent,
    server,
)
from test_config import SECRET
from test_proxy_http_start import EXPECTED, GOOD, URL, assert_refused, bound, has_ipv6, invoke

from vetlayer.proxy import http

__all__ = ["bound"]  # the fixture

TOLD = (
    b"VetLayer does not accept this Host header. "
    b"To allow another name, start VetLayer with --allow-host NAME.\n"
)
ALLOWED = ["bikeshop.example", "Repairs.Bikeshop.Example.", "192.0.2.7", "[2001:DB8::7]"]
FOREIGN = [
    "",
    "bikeshop.example.org",
    "www.bikeshop.example",
    "xbikeshop.example",
    "bikeshop.exampl",
    "rider.example",
    "rider.example:8080",
    "localhost.example",
    "localhost.example:80",
    "example.localhost",
    "xlocalhost",
    "localhostx",
    "127.0.0.1.example",
    "x127.0.0.1",
    "127.0.0.10",
    "127.0.0.2",
    "127x0y0z1",
    "192.0.2.70",
    "0.0.0.0",
    # Another spelling of this machine
    "127.1",
    "0x7f.1",
    "0x7f000001",
    "2130706433",
    "0177.0.0.1",
    "127.0.0.01",
    "[::ffff:127.0.0.1]",
    "[0:0:0:0:0:0:0:1]",
    "[::1%lo0]",
    "::1",
    "[::1",
    "::1]",
    "[::1].",
    "[localhost]",
    # Not one name
    "localhost, localhost",
    "localhost,rider.example",
    "localhost rider.example",
    "localhost;x",
    # More than a name and a port
    "rider@localhost",
    "localhost@rider.example",
    "localhost:80@rider.example",
    "http://localhost",
    "//localhost",
    "localhost/",
    "localhost/mcp",
    "localhost?",
    "localhost#x",
    "localhost\\",
    "*",
    "*.example",
    ".",
    ".localhost",
    "localhost..",
    "localhost:",
    "localhost:x",
    "localhost:-1",
    "localhost:80:80",
    "localhost:80.",
    "localhost:123456",
    "localhost: 80",
    ":80",
    "l\xf6calhost",
]


def assert_host_refused(answer, *, closes: bool = False) -> None:
    headers = [("content-type", "text/plain"), ("content-length", str(len(TOLD)))]
    if closes:
        headers.append(("connection", "close"))
    assert (answer.status, answer.body, answer.whole) == (403, TOLD, True)
    assert [(name.lower(), value) for name, value in answer.headers] == headers


@pytest.fixture(scope="module")
def running():
    with server(always(OK)) as upstream, layer(upstream.url, allow_host=ALLOWED) as port:
        yield upstream, port


@pytest.mark.parametrize("host", FOREIGN)
def test_a_host_that_is_not_of_this_machine_is_refused(running, host):
    upstream, port = running
    before = upstream.connections
    assert_host_refused(ask(port, request("GET", "/mcp", host=host)))
    assert_host_refused(ask(port, request("POST", "/mcp", "Content-Length: 0", host=host)))
    assert upstream.connections == before


@pytest.mark.parametrize("host", ["bikeshop.example", "192.0.2.7", "[2001:db8::7]"])
def test_a_name_is_refused_when_it_was_not_allowed(host):
    with server(always(OK)) as upstream, layer(upstream.url) as port:
        assert_host_refused(ask(port, request("GET", "/mcp", host=host)))
        assert upstream.connections == 0


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "POST", "DELETE", "PUT", "post"])
@pytest.mark.parametrize(
    "target",
    [
        "/mcp",
        "/mcp?x",
        "/other",
        "/.well-known/oauth-protected-resource",
        "/.well-known/../mcp",
        "*",
        "http://localhost/mcp",
        "http://rider.example/mcp",
    ],
)
def test_the_host_is_checked_first_for_every_method_and_path(running, method, target):
    upstream, port = running
    before = upstream.connections
    # Each of these is refused for something else too.
    odd = ["Origin: null", "Connection: x-mine"]
    for headers in ([], odd):
        with sent(port, request(method, target, *headers, host="rider.example")) as connection:
            answer = read_answer(connection, method)
        assert (answer.status, answer.body) == (403, b"" if method == "HEAD" else TOLD)
    assert upstream.connections == before


@pytest.mark.parametrize("hosts", [("localhost", "rider.example"), ("localhost", "localhost")])
@pytest.mark.parametrize("swapped", [False, True])
def test_two_hosts_are_refused(running, hosts, swapped):
    upstream, port = running
    before = upstream.connections
    first, second = reversed(hosts) if swapped else hosts
    # The web server refuses this head itself.
    assert ask(port, request("GET", "/mcp", f"Host: {second}", host=first)).status == 400
    assert upstream.connections == before


def test_an_old_request_without_a_host_is_refused(running):
    upstream, port = running
    before = upstream.connections
    for target, status in (("/mcp", 400), ("/other", 404)):
        assert ask(port, f"GET {target} HTTP/1.0\r\n\r\n".encode()).status == status
    old = b"GET /mcp HTTP/1.0\r\nHost: rider.example\r\n\r\n"
    assert ask(port, old).body == TOLD
    assert upstream.connections == before


@pytest.mark.parametrize("named", ["localhost", "127.0.0.1", "rider.example"])
def test_a_request_line_that_names_a_server_is_refused_with_a_good_host_too(running, named):
    upstream, port = running
    before = upstream.connections
    for target in (f"http://{named}/mcp", f"HTTP://{named}:80/mcp", f"//{named}/mcp"):
        assert ask(port, request("GET", target)).status == 404
    assert upstream.connections == before


@pytest.mark.parametrize(
    "framing", ["Content-Length: 5000", "Transfer-Encoding: chunked", "Content-Length: 99999999"]
)
def test_it_is_refused_before_the_body_is_read(running, framing):
    upstream, port = running
    before = upstream.connections
    data = request("POST", "/mcp", framing, host="rider.example")
    with sent(port, data) as connection:
        assert_host_refused(read_answer(connection), closes=True)
        assert closed_by_peer(connection)
    got = everything(port, request("POST", "/mcp", framing, "Expect: 100-continue", host="x"))
    assert got.startswith(b"HTTP/1.1 403 ") and b"100 Continue" not in got
    assert upstream.connections == before


def test_a_client_that_sends_a_large_body_gets_the_answer(running):
    body = b"x" * 3_000_000
    data = request("POST", "/mcp", f"Content-Length: {len(body)}", host="x", body=body)
    assert [ask(running[1], data).status for _ in range(20)] == [403] * 20
    in_chunks = chunk(body) + LAST_CHUNK
    data = request("POST", "/mcp", "Transfer-Encoding: chunked", host="x", body=in_chunks)
    assert ask(running[1], data).status == 403


def test_a_refusal_without_a_body_keeps_the_connection(running):
    with sent(running[1], request("GET", "/mcp", host="rider.example")) as connection:
        assert_host_refused(read_answer(connection))
        connection.sendall(request("GET", "/mcp"))
        assert read_answer(connection).status == 200


# What is accepted


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LocalHost",
        "localhost.",
        "localhost:1",
        "localhost.:65535",
        "127.0.0.1",
        "127.0.0.1:8080",
        "[::1]",
        "[::1]:8080",
        "bikeshop.example",
        "BIKESHOP.example.:443",
        "repairs.bikeshop.example",
        "192.0.2.7:80",
        "[2001:db8::7]",
        "[2001:DB8::7]:80",
    ],
)
@pytest.mark.parametrize("target", ["/mcp", "/.well-known/oauth-protected-resource"])
def test_a_host_of_this_machine_or_an_allowed_one_goes_on_as_it_came(running, host, target):
    upstream, port = running
    upstream.requests.clear()
    assert ask(port, request("GET", target, host=host)).status == 200
    assert [seen.all("host") for seen in upstream.requests] == [[host]]


def test_rewrite_host_changes_what_the_server_gets_and_not_what_is_checked():
    with server(always(OK)) as upstream, layer(upstream.url, rewrite_host=True) as port:
        assert_host_refused(ask(port, request("GET", "/mcp", host="rider.example")))
        assert ask(port, request("GET", "/mcp", host="localhost:1")).status == 200
        assert [seen.all("host") for seen in upstream.requests] == [[f"127.0.0.1:{upstream.port}"]]


@pytest.mark.parametrize(
    ("listen", "written", "other"),
    [
        ("127.0.0.2:0", "127.0.0.2", "127.0.0.3"),
        ("[0:0:0:0:0:0:0:1]:0", "[0:0:0:0:0:0:0:1]", "[0:0:0:0:0:0::1]"),
        ("[0:0:0:0:0:0:0:1]:0", "[::1]", "[::2]"),
    ],
)
def test_the_listen_address_is_accepted_as_it_was_written(listen, written, other):
    """Without a socket: not every machine has these addresses."""
    relay = http._Relay(http.read_settings("http://127.0.0.1:9/mcp", listen), None)
    scope = {
        "raw_path": b"/mcp",
        "method": "GET",
        "query_string": b"",
        "http_version": "1.1",
    }
    relay._check(scope | {"headers": [(b"host", written.encode() + b":80")]})
    with pytest.raises(http._Refused) as refused:
        relay._check(scope | {"headers": [(b"host", other.encode())]})
    assert refused.value.status == 403


def test_the_ipv6_loopback_address_checks_the_host_too():
    if not has_ipv6():
        pytest.skip("this machine has no IPv6 loopback address")
    import socket

    with server(always(OK)) as upstream, layer(upstream.url, listen="[::1]:0") as port:
        for host, status in (("rider.example", 403), ("[::1]", 200), ("localhost", 200)):
            with socket.create_connection(("::1", port), timeout=WAIT) as connection:
                connection.sendall(request("GET", "/mcp", host=host))
                assert read_answer(connection).status == status


def test_on_another_address_the_host_is_for_the_server_to_check():
    with server(always(OK)) as upstream, layer(upstream.url, listen="0.0.0.0:0") as port:
        for host in FOREIGN:
            assert ask(port, request("GET", "/mcp", host=host)).status == 200
        assert [seen.all("host") for seen in upstream.requests] == [[host] for host in FOREIGN]


# The option

NOT_A_NAME = [
    "",
    " ",
    ".",
    "*",
    "*.bikeshop.example",
    ".bikeshop.example",
    "bikeshop..example",
    "bikeshop.example..",
    "bikeshop.example:8080",
    "bikeshop.example:",
    "http://bikeshop.example",
    "//bikeshop.example",
    "bikeshop.example/",
    "bikeshop.example/mcp",
    "bikeshop.example?x",
    "bikeshop.example#x",
    f"{SECRET}@bikeshop.example",
    "bikeshop.example,rider.example",
    "bikeshop.example rider.example",
    "bikeshop.example\n",
    " bikeshop.example",
    "bikesh\xf6p.example",
    "192.0.2.7:80",
    "192.0.2",
    "192.0.2.256",
    "192.0.2.07",
    "127.1",
    "0x7f.1",
    "2130706433",
    "bikeshop.7",
    "bikeshop.0x1f",
    "bikeshop.0X1F.",
    "bikeshop.0x",
    "[192.0.2.7]",
    "[::1]:80",
    "[::1",
    "::1]",
    "[]",
    ":",
    "[::1%lo0]",
    "::1::",
    "--require-guard",
    "-",
]


@pytest.mark.parametrize("name", NOT_A_NAME)
def test_an_allowed_host_that_is_not_a_name_or_an_address_is_refused(tmp_path, bound, name):
    good = ["--allow-host", "bikeshop.example"]
    result = invoke(*GOOD, *good, "--allow-host", name, "--dir", str(tmp_path))
    assert_refused(result, EXPECTED["allow_host"], bound, tmp_path)


@pytest.mark.parametrize(
    ("name", "host"),
    [
        ("bikeshop.example", "bikeshop.example"),
        ("Bikeshop.Example.", "bikeshop.example"),
        ("bike_shop-2", "bike_shop-2"),
        ("xn--bikeshp-c1a.example", "xn--bikeshp-c1a.example"),
        ("192.0.2.7", "192.0.2.7"),
        ("2001:db8::7", "[2001:db8::7]"),
        ("[2001:DB8::7]", "[2001:db8::7]"),
    ],
)
def test_a_name_or_an_address_is_allowed(name, host):
    settings = http.read_settings(URL, "127.0.0.1:0", allow_host=[name])
    assert settings.hosts == {b"127.0.0.1", host.encode()}


LONG = "2001:DB8:0:0:0:0:0:7"


@pytest.mark.parametrize("name", [LONG, f"[{LONG}]"])
def test_an_ipv6_address_is_allowed_as_it_was_written_and_as_clients_write_it(name):
    """A client sends the short form, whatever the user of the option wrote."""
    with server(always(OK)) as upstream, layer(upstream.url, allow_host=[name]) as port:
        for host in (f"[{LONG}]", f"[{LONG.lower()}]:80", "[2001:db8::7]", "[2001:DB8::7]:80"):
            assert ask(port, request("GET", "/mcp", host=host)).status == 200
        before = upstream.connections
        for host in ("[2001:db8:0::7]", "[2001:0db8::7]", "[2001:db8::0.0.0.7]", "2001:db8::7"):
            assert_host_refused(ask(port, request("GET", "/mcp", host=host)))
        assert upstream.connections == before


def test_an_ipv6_listen_address_is_known_in_both_forms_too():
    settings = http.read_settings(URL, "[0:0:0:0:0:0:0:1]:0")
    assert settings.hosts == {b"[0:0:0:0:0:0:0:1]", b"[::1]"}


@pytest.mark.parametrize("words", [["--stdio", "server"], []])
def test_the_option_is_for_the_http_form(tmp_path, bound, words):
    result = invoke(*words, "--allow-host", "bikeshop.example")
    assert_refused(result, EXPECTED["usage"], bound)
    assert list(tmp_path.iterdir()) == []


def test_the_command_checks_the_host_and_takes_the_option_twice(tmp_path):
    words = ["--allow-host", "bikeshop.example", "--allow-host", "repairs.example"]
    with server(always(OK)) as upstream, command(upstream.url, tmp_path, *words) as proxy:
        for host, status in (
            ("bikeshop.example", 200),
            ("repairs.example:80", 200),
            (f"127.0.0.1:{proxy.port}", 200),
            ("rider.example", 403),
        ):
            data = post("/mcp").replace(b"localhost", host.encode())
            assert ask(proxy.port, data).status == status
        proxy.stop()
        assert proxy.quiet
        assert len(upstream.requests) == 3


@pytest.mark.parametrize("words", [[], ["--allow-host", "bikeshop.example"]])
def test_the_option_on_another_address_does_nothing_and_a_line_says_so(tmp_path, words):
    with server(always(OK)) as upstream:
        with command(upstream.url, tmp_path, *words, listen="0.0.0.0:0") as proxy:
            assert ask(proxy.port, request("GET", "/mcp", host="rider.example")).status == 200
            proxy.stop()
            lines = proxy.err.decode().splitlines()
    expected = [EXPECTED["listening"].format(proxy.port), EXPECTED["not_loopback"]]
    assert lines == expected + ([EXPECTED["allow_host_unused"]] if words else [])


def test_a_refused_host_is_not_recorded(tmp_path):
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as proxy:
        assert ask(proxy.port, request("GET", "/mcp", host="rider.example")).status == 403
        proxy.stop()
        assert proxy.quiet
    assert [path.name for path in tmp_path.iterdir()] == ["salt"]
