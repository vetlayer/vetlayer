"""Reads a tool surface over streamable HTTP, and never echoes a credential back.

Every server here is on 127.0.0.1 with a port the operating system chose.
"""

import subprocess
import sys
from contextlib import ExitStack

import httpx2
import pytest
from test_surface import SERVER, command_for
from url_servers import (
    BAD_HEADER_LINE,
    GENEROUS_TIMEOUT_S,
    NOT_HTTP,
    NOTIFIED,
    REFLECTED,
    closed_port,
    raw_reply_server,
    stub_server,
)

from vetlayer.surface import (
    SurfaceError,
    _describe_url_failure,
    _quiet_logging,
    _ResponseGuard,
    _url_label,
    load_file,
    load_stdio,
    load_url,
    parse_header,
    read_url,
)

FIXTURE = SERVER.parent.parent.parent / "tests" / "fixtures" / "bikeshop.json"

USERNAME = "usermark-7101"
PASSWORD = "passmark-7102"
PATH_MARKER = "pathmark-7103"
QUERY_MARKER = "querymark-7104"
VALUE_MARKER = "valuemark-7105"
FRAGMENT_MARKER = "fragmark-7106"
MARKERS = [USERNAME, PASSWORD, PATH_MARKER, QUERY_MARKER, VALUE_MARKER, FRAGMENT_MARKER]
HEADERS = [("Authorization", f"Bearer {VALUE_MARKER}"), ("X-VetLayer-Probe", VALUE_MARKER)]
HEADER_NAMES = ["Authorization", "X-VetLayer-Probe"]


def decorated(origin: str) -> str:
    """A URL for `origin` carrying a secret in its userinfo, path, query and fragment."""
    scheme, rest = origin.split("://")
    return (
        f"{scheme}://{USERNAME}:{PASSWORD}@{rest}/{PATH_MARKER}/mcp"
        f"?key={QUERY_MARKER}#{FRAGMENT_MARKER}"
    )


# --- the real server -------------------------------------------------------------------


def test_url_surface_matches_the_fixture_and_stdio(bikeshop):
    surface = load_url(bikeshop.url)
    assert surface.server_name == "bikeshop"
    assert surface.protocol_version
    assert surface.tools == load_file(FIXTURE).tools
    assert surface.tools == load_stdio(command_for(SERVER)).tools


def test_read_url_is_awaitable(bikeshop):
    import anyio

    async def go():
        return await read_url(bikeshop.url)

    assert len(anyio.run(go).tools) == 9


def request_headers(requests, name):
    """Every value sent under `name`, across lines and comma-joined lists, per request."""
    return [
        [v.strip() for k, line in req if k.lower() == name.lower() for v in line.split(",")]
        for req in requests
    ]


def test_headers_arrive_on_every_request_and_repeats_are_sent_as_given(bikeshop):
    bikeshop.app.requests.clear()
    load_url(
        bikeshop.url,
        headers=[
            ("Authorization", f"Bearer {VALUE_MARKER}"),
            ("X-Probe", "one"),
            ("X-Probe", "two"),
        ],
    )
    requests = list(bikeshop.app.requests)
    assert len(requests) >= 2
    assert all(
        values == [f"Bearer {VALUE_MARKER}"]
        for values in request_headers(requests, "Authorization")
    )
    assert all(values == ["one", "two"] for values in request_headers(requests, "X-Probe"))


def test_a_call_without_headers_sends_none_of_them(bikeshop):
    bikeshop.app.requests.clear()
    load_url(bikeshop.url)
    requests = list(bikeshop.app.requests)
    assert requests
    for name in ("Authorization", "X-Probe"):
        assert all(values == [] for values in request_headers(requests, name))


# --- one clean line for every failure ----------------------------------------------------

# (mode, fragments the message must contain). The last three messages are fixed text that does
# not name the server.
UNLABELLED = {"rpc-error", "invalid-result", "endless"}
FAILURES = [
    ("401", ["HTTP 401", '--header "Name: value"']),
    ("403", ["HTTP 403", '--header "Name: value"']),
    ("list-401", ["HTTP 401", '--header "Name: value"']),
    ("list-403", ["HTTP 403", '--header "Name: value"']),
    ("404", ["HTTP 404", "MCP endpoint"]),
    ("500", ["HTTP 500", "MCP endpoint"]),
    ("redirect", ["redirected", "different address"]),
    ("html", ["did not complete the MCP handshake", "streamable HTTP MCP endpoint"]),
    ("bad-json", ["did not complete the MCP handshake", "streamable HTTP MCP endpoint"]),
    ("refused", ["Could not connect to", "reachable"]),
    ("tls", ["Could not connect to", "reachable"]),
    ("hang", ["No answer from", "within 1s"]),
    ("rpc-error", ["tools/list failed", "error -32603"]),
    ("invalid-result", ["tools/list result is not valid", "tools[0].inputSchema: missing"]),
    ("endless", ["100 pages"]),
]


# Only the mode whose subject is the timeout gets a short one; the stub never answers it, so a
# longer wait could not change the outcome. The page limit takes 100 round trips to reach, so
# that mode gets more than the rest.
TIMEOUT_S = {"hang": 1, "endless": 4 * GENEROUS_TIMEOUT_S}


def failing_call(mode: str, stack: ExitStack):
    """Start whatever `mode` needs; return (url to pass, the origin a message may name)."""
    if mode == "refused":
        origin = f"http://127.0.0.1:{stack.enter_context(closed_port())}"
    elif mode == "tls":
        origin = f"https://127.0.0.1:{stack.enter_context(stub_server('html')).port}"
    else:
        origin = stack.enter_context(stub_server(mode)).origin
    return decorated(origin), origin


@pytest.mark.parametrize(("mode", "fragments"), FAILURES, ids=[row[0] for row in FAILURES])
def test_every_failure_is_one_clean_line(mode, fragments):
    with ExitStack() as stack:
        url, origin = failing_call(mode, stack)
        with pytest.raises(SurfaceError) as excinfo:
            load_url(
                url,
                headers=HEADERS,
                timeout_s=TIMEOUT_S.get(mode, GENEROUS_TIMEOUT_S),
            )
    exc = excinfo.value
    message = str(exc)
    assert type(exc) is SurfaceError
    assert "\n" not in message and "\r" not in message
    assert 0 < len(message) <= 300
    for text in [*MARKERS, *HEADER_NAMES, REFLECTED, "other.invalid", "Location"]:
        assert text.lower() not in message.lower()
    assert (origin in message) == (mode not in UNLABELLED)
    assert "127.0.0.1" not in message.replace(origin, "")
    assert "/mcp" not in message
    for fragment in fragments:
        assert fragment in message
    # The CLI prints the message only; nothing the SDK or HTTP library said hangs off it.
    assert exc.__cause__ is None and exc.__suppress_context__


def test_a_timeout_of_the_http_library_is_a_timeout():
    # The client's own read timeout is never shorter than the read's overall one, so only a
    # direct call reaches this branch.
    request = httpx2.Request("POST", "https://a.example/mcp")
    group = ExceptionGroup("failed", [httpx2.ReadTimeout("slow", request=request)])
    exc = _describe_url_failure(group, "https://a.example", None)
    assert exc.kind == "timeout"
    assert str(exc) == (
        "No answer from https://a.example; check that it speaks MCP over streamable HTTP, "
        "or raise the timeout."
    )


def test_unknown_failures_are_a_handshake_failure_without_their_text():
    exc = _describe_url_failure(
        RuntimeError(f"{VALUE_MARKER} {REFLECTED}"), "https://a.example", None
    )
    assert "did not complete the MCP handshake" in str(exc)
    assert VALUE_MARKER not in str(exc) and REFLECTED not in str(exc)


# --- nothing is logged -----------------------------------------------------------------

LOGGING_SCRIPT = """
import sys
from vetlayer.surface import SurfaceError, load_url
try:
    surface = load_url(sys.argv[1], headers=[("Authorization", sys.argv[2])], timeout_s=120)
except SurfaceError:
    print("failed")
else:
    print("tools:", [tool.name for tool in surface.tools])
"""

# (mode, whether the read succeeds). "notify" sends the client a notification it rejects
# and still answers; the library logs the rejected text.
LOGGING_ROWS = [
    ("redirect", False),
    ("html", False),
    ("bad-json", False),
    ("401", False),
    ("rpc-error", False),
    ("notify", True),
]


@pytest.mark.parametrize(("mode", "succeeds"), LOGGING_ROWS, ids=[row[0] for row in LOGGING_ROWS])
def test_nothing_reaches_stderr_whether_a_read_succeeds_or_fails(mode, succeeds):
    # A subprocess, because pytest's own log handlers would hide the logging module's
    # last-resort stderr output.
    with stub_server(mode) as stub:
        done = subprocess.run(
            [
                sys.executable,
                "-c",
                LOGGING_SCRIPT,
                decorated(stub.origin),
                f"Bearer {VALUE_MARKER}",
            ],
            capture_output=True,
            text=True,
            timeout=600,
        )
    assert done.stderr == ""
    assert NOTIFIED not in done.stdout
    assert done.stdout == ("tools: ['t0']\n" if succeeds else "failed\n")


def test_logger_handlers_are_left_as_they_were():
    import logging

    before = list(logging.getLogger().handlers)
    with stub_server("html") as stub, pytest.raises(SurfaceError):
        load_url(stub.origin)
    assert list(logging.getLogger().handlers) == before


def test_handlers_an_application_installed_still_see_the_records():
    import logging

    class Collect(logging.Handler):
        def __init__(self) -> None:
            super().__init__()
            self.records: list[logging.LogRecord] = []

        def emit(self, record: logging.LogRecord) -> None:
            self.records.append(record)

    collector = Collect()
    root = logging.getLogger()
    root.addHandler(collector)
    try:
        with _quiet_logging():
            logging.getLogger("client").warning("seen")
    finally:
        root.removeHandler(collector)
    assert [record.getMessage() for record in collector.records] == ["seen"]


# --- input is checked before the network is touched ------------------------------------------

BAD_VALUE = f"x\r\nInjected: {VALUE_MARKER}"


def test_bad_headers_never_reach_the_network():
    with stub_server("401") as stub:
        for headers in (
            [("Bad Name", VALUE_MARKER)],
            [("X-Ok", "fine"), ("X-Bad", BAD_VALUE)],
            [("", VALUE_MARKER)],
        ):
            with pytest.raises(SurfaceError):
                load_url(stub.origin, headers=headers)
        assert stub.requests == []


def test_bad_urls_never_reach_the_network():
    with stub_server("401") as stub:
        for url in (
            f"ftp://127.0.0.1:{stub.port}/mcp",
            f"{stub.origin}/mcp with space",
            f"127.0.0.1:{stub.port}/mcp",
        ):
            with pytest.raises(SurfaceError):
                load_url(url, headers=[("X-Ok", "fine")])
        assert stub.requests == []


# --- URL validation --------------------------------------------------------------------

BAD = "badmark-8801"
URL_MESSAGE = "The URL given to --url must start with http:// or https:// and name a host."


@pytest.mark.parametrize(
    "url",
    [
        f"ftp://{BAD}@host.example/mcp",
        f"{BAD}.example.com/mcp",
        f"//{BAD}.example.com/mcp",
        f"http:///{BAD}",
        f"https://?{BAD}",
        f"http://host.example/{BAD} x",
        f"http://host.example/{BAD}\nx",
        f"http://host.example/{BAD}\x00",
        f"http://host.example/{BAD}\t",
        f"http://{BAD}:{BAD}@",
        f"http://{BAD}@/mcp",
        f"http://host.example:{BAD}/mcp",
        f"http://host.example:99999/{BAD}",
        f"http://[::1/{BAD}",
        f"mailto:{BAD}@example.com",
        f"file:///{BAD}",
        "",
        "   ",
        "http://",
    ],
)
def test_bad_urls_are_rejected_without_echo(url):
    with pytest.raises(SurfaceError) as excinfo:
        load_url(url)
    message = str(excinfo.value)
    assert message == URL_MESSAGE
    assert BAD not in message
    assert excinfo.value.__cause__ is None and excinfo.value.__suppress_context__


@pytest.mark.parametrize(
    "url",
    [
        "HTTP://127.0.0.1:1/mcp",
        "Https://user:pw@127.0.0.1:1/a/b?c=d#e",
        "http://[::1]:1/mcp",
        "http://localhost:1",
    ],
)
def test_good_urls_get_past_validation(url):
    # Nothing listens on port 1, so these fail at connect, never at validation.
    with pytest.raises(SurfaceError) as excinfo:
        load_url(url, timeout_s=GENEROUS_TIMEOUT_S)
    assert str(excinfo.value) != URL_MESSAGE


# --- the label ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "label"),
    [
        ("https://mcp.example.com/mcp", "https://mcp.example.com"),
        ("https://user:pw@mcp.example.com/path/SECRET?key=S#frag", "https://mcp.example.com"),
        ("HTTPS://MCP.Example.COM/x", "https://mcp.example.com"),
        ("http://127.0.0.1:8765/mcp", "http://127.0.0.1:8765"),
        ("https://mcp.example.com:443", "https://mcp.example.com:443"),
        ("http://[::1]:8080/x", "http://[::1]:8080"),
        ("http://[2001:db8::1]/x", "http://[2001:db8::1]"),
        ("http://my-host.internal./x", "http://my-host.internal."),
        ("http://" + "a" * 200 + "/x", "http://" + "a" * 200),
        ("http://" + "a" * 201 + "/x", "the server URL"),
        ("http://exa_mple.com/", "the server URL"),
        ("http://ex%61mple.com/", "the server URL"),
        ("http://m\u00fcnchen.example/", "the server URL"),
        ("http://[fe80::1%25eth0]/", "the server URL"),
        ("http://a'b.example/", "the server URL"),
        ("not a url", "the server URL"),
        ("", "the server URL"),
        ("http://", "the server URL"),
        ("http://host:notaport/", "the server URL"),
    ],
)
def test_url_label(url, label):
    assert _url_label(url) == label


def test_url_label_can_start_a_sentence():
    assert _url_label("ftp://x", capitalize=True) == "The server URL"
    assert _url_label("http://a.example", capitalize=True) == "http://a.example"


# --- headers -------------------------------------------------------------------------------

BAD_NAME_MESSAGE = "name"
NO_COLON_MESSAGE = "no colon"
BAD_VALUE_MESSAGE = "control characters"


@pytest.mark.parametrize(
    ("text", "pair"),
    [
        ("Authorization: Bearer abc", ("Authorization", "Bearer abc")),
        ("X-A:b", ("X-A", "b")),
        ("X-A:   spaced \t ", ("X-A", "spaced")),
        ("X-Empty:", ("X-Empty", "")),
        ("X-Empty:  \t", ("X-Empty", "")),
        ("X-A: a:b:c", ("X-A", "a:b:c")),
        ("!#$%&'*+-.^_`|~aZ09: v", ("!#$%&'*+-.^_`|~aZ09", "v")),
        ("X-Utf: caf\u00e9", ("X-Utf", "caf\u00e9")),
    ],
)
def test_parse_header_good(text, pair):
    assert parse_header(text) == pair


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        (f"Bearer {BAD}", NO_COLON_MESSAGE),
        (BAD, NO_COLON_MESSAGE),
        ("", NO_COLON_MESSAGE),
        (f": {BAD}", BAD_NAME_MESSAGE),
        (f"   : {BAD}", BAD_NAME_MESSAGE),
        (f"Bad Name{BAD}: v", BAD_NAME_MESSAGE),
        (f"X{BAD}\t: v", BAD_NAME_MESSAGE),
        (f"X-\u00dcn{BAD}: v", BAD_NAME_MESSAGE),
        (f"X(){BAD}: v", BAD_NAME_MESSAGE),
        (f"X-A: {BAD}\rb", BAD_VALUE_MESSAGE),
        (f"X-A: {BAD}\nb", BAD_VALUE_MESSAGE),
        (f"X-A: a\r\nInjected: {BAD}", BAD_VALUE_MESSAGE),
        (f"X-A: {BAD}\x00", BAD_VALUE_MESSAGE),
        (f"X-A: {BAD}\x7f", BAD_VALUE_MESSAGE),
        (f"X-A: {BAD}\x1b[2K", BAD_VALUE_MESSAGE),
        (f"X-A: {BAD}\tinner", BAD_VALUE_MESSAGE),
    ],
)
def test_parse_header_bad_is_rejected_without_echo(text, fragment):
    with pytest.raises(SurfaceError) as excinfo:
        parse_header(text)
    message = str(excinfo.value)
    assert fragment in message
    assert BAD not in message
    assert "\n" not in message
    assert excinfo.value.__cause__ is None and excinfo.value.__suppress_context__


@pytest.mark.parametrize(
    "pair",
    [("Bad Name", BAD), ("", BAD), ("X-A", f"{BAD}\r\nX: y"), ("X-A", f"{BAD}\x00"), ("X\n", BAD)],
)
def test_read_url_applies_the_same_header_rules(pair):
    with pytest.raises(SurfaceError) as excinfo:
        load_url("http://127.0.0.1:1/mcp", headers=[pair])
    assert BAD not in str(excinfo.value)
    assert pair[0] not in str(excinfo.value) or pair[0] == ""


# --- the kind of a failure ---------------------------------------------------------------


def test_a_surface_error_is_an_error_unless_told_otherwise():
    assert SurfaceError("x").kind == "error"
    assert SurfaceError("x", kind="auth").kind == "auth"
    assert str(SurfaceError("x", kind="auth")) == "x"


@pytest.mark.parametrize(
    ("mode", "kind"),
    [
        ("401", "auth"),
        ("403", "auth"),
        ("list-401", "auth"),
        ("list-403", "auth"),
        ("404", "error"),
        ("500", "error"),
        ("redirect", "error"),
        ("html", "error"),
        ("bad-json", "error"),
        ("rpc-error", "error"),
        ("invalid-result", "error"),
    ],
)
def test_url_failures_carry_their_kind(mode, kind):
    with stub_server(mode) as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == kind


@pytest.mark.parametrize("status", [401, 403])
def test_a_refusal_after_the_handshake_says_the_same_as_one_during_it(status):
    messages = []
    for mode in (str(status), f"list-{status}"):
        with stub_server(mode) as stub, pytest.raises(SurfaceError) as caught:
            load_url(stub.origin, timeout_s=GENEROUS_TIMEOUT_S)
        messages.append(str(caught.value).replace(stub.origin, ""))
    assert messages[0] == messages[1]


def test_a_refused_tools_list_follows_an_answered_handshake():
    with stub_server("list-401") as stub, pytest.raises(SurfaceError):
        load_url(stub.origin, timeout_s=GENEROUS_TIMEOUT_S)
    assert "initialize" in stub.methods and "tools/list" in stub.methods


def test_a_json_rpc_error_at_http_200_is_an_error():
    with stub_server("rpc-error") as stub, pytest.raises(SurfaceError) as caught:
        load_url(stub.origin, timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "error"
    assert "tools/list failed" in str(caught.value)


def test_a_refused_connection_is_unreachable():
    with closed_port() as port, pytest.raises(SurfaceError) as caught:
        load_url(f"http://127.0.0.1:{port}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "unreachable"


def test_a_silent_server_is_a_timeout():
    with stub_server("hang") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=0.3)
    assert caught.value.kind == "timeout"


def test_a_reset_connection_is_unreachable():
    with stub_server("reset") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "unreachable"
    assert str(caught.value) == (
        f"The connection to {stub.origin} was reset before an answer came; "
        "check that the server is up and try again."
    )


HANDSHAKE_MESSAGE = (
    "did not complete the MCP handshake; check that the URL is a streamable HTTP MCP endpoint."
)


def test_a_clean_close_without_an_answer_is_a_handshake_error():
    with stub_server("close") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "error"
    assert str(caught.value) == f"{stub.origin} {HANDSHAKE_MESSAGE}"


@pytest.mark.parametrize("reply", [NOT_HTTP, BAD_HEADER_LINE], ids=["not-http", "bad-header"])
def test_a_malformed_or_non_http_reply_is_a_handshake_error(reply):
    with raw_reply_server(reply) as server, pytest.raises(SurfaceError) as caught:
        load_url(f"{server.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "error"
    assert str(caught.value) == f"{server.origin} {HANDSHAKE_MESSAGE}"


def test_a_connect_timeout_is_a_timeout_not_unreachable():
    request = httpx2.Request("POST", "https://a.example/mcp")
    group = ExceptionGroup("failed", [httpx2.ConnectTimeout("slow", request=request)])
    assert _describe_url_failure(group, "https://a.example", None).kind == "timeout"


def test_a_compressed_reply_is_kind_compressed():
    guard = _ResponseGuard(1024)
    guard.compressed = True
    failure = guard.failure("https://a.example")
    assert failure is not None and failure.kind == "compressed"


def test_a_malformed_url_is_an_error():
    with pytest.raises(SurfaceError) as caught:
        load_url("ftp://127.0.0.1/mcp")
    assert caught.value.kind == "error"


# --- the status of the last POST sent decides `auth` ----------------------------------------


def probed(stub, status=401, *, initialize="ok"):
    stub.discover_status = status
    stub.initialize_mode = initialize
    return stub


def test_a_refused_probe_then_a_silent_initialize_is_a_timeout_not_auth():
    with stub_server("tools") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{probed(stub, initialize='hang').origin}/mcp", timeout_s=1)
    assert "server/discover" in stub.methods and "initialize" in stub.methods
    assert caught.value.kind == "stalled"
    assert str(caught.value).startswith("No answer from")
    assert "401" not in str(caught.value).replace(stub.origin, "")


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_probe_then_a_working_handshake_is_a_success(status):
    with stub_server("tools") as stub:
        stub.tools = [{"name": "t0", "inputSchema": {"type": "object"}}]
        surface = load_url(f"{probed(stub, status).origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert [tool.name for tool in surface.tools] == ["t0"]


def test_a_refused_probe_then_a_refused_initialize_is_auth():
    with stub_server("tools") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{probed(stub, initialize='401').origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "auth"
    assert "HTTP 401" in str(caught.value)


def test_a_refused_probe_then_a_good_handshake_then_a_refused_tools_list_is_auth():
    with stub_server("list-403") as stub, pytest.raises(SurfaceError) as caught:
        load_url(f"{probed(stub).origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert caught.value.kind == "auth"
    assert "HTTP 403" in str(caught.value)


@pytest.mark.parametrize("status", [401, 403, 405])
def test_a_stream_or_close_answer_after_a_good_read_does_not_matter(status):
    with stub_server("tools") as stub:
        stub.tools = [{"name": "t0", "inputSchema": {"type": "object"}}]
        stub.sessions = True
        stub.get_status = stub.delete_status = status
        surface = load_url(f"{stub.origin}/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    assert [tool.name for tool in surface.tools] == ["t0"]
    assert {"GET", "DELETE"} <= {method for method, _, _ in stub.requests}


def test_a_refused_stream_or_close_does_not_turn_a_timeout_into_auth():
    # The GET and DELETE answers land after the tools/list POST went out; that POST is never
    # answered.
    with stub_server("tools") as stub, pytest.raises(SurfaceError) as caught:
        stub.sessions = True
        stub.get_status = stub.delete_status = 401
        stub.hang_list = True
        load_url(f"{stub.origin}/mcp", timeout_s=2)
    assert caught.value.kind == "stalled"


# --- a location in an error message never holds text the server chose ----------------------

LOCATION_MARKER = "MARKER-" + "xyz-4417"


def serving_a_tool_with_a_bad_property(stack: ExitStack):
    """A stub whose tool lists a property whose definition is the number 5.

    The handshake succeeds, then the SDK validates the tools/list result and names the
    property by its key.
    """
    stub = stack.enter_context(stub_server("tools"))
    stub.tools = [
        {
            "name": "get_thing",
            "description": "d",
            "inputSchema": {"type": "object", "properties": {LOCATION_MARKER: 5}},
        }
    ]
    return stub


def test_a_location_names_fields_and_never_a_key_the_server_chose():
    with ExitStack() as stack:
        stub = serving_a_tool_with_a_bad_property(stack)
        with pytest.raises(SurfaceError) as excinfo:
            load_url(stub.origin + "/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    message = str(excinfo.value)
    assert LOCATION_MARKER not in message
    assert "tools[0].inputSchema.properties.*" in message


def test_lint_url_does_not_print_a_key_the_server_chose():
    from test_cli import invoke

    with ExitStack() as stack:
        stub = serving_a_tool_with_a_bad_property(stack)
        result = invoke("lint", "--url", stub.origin + "/mcp")
    assert result.exit_code == 2
    assert LOCATION_MARKER not in result.stdout + result.stderr
    assert "tools[0].inputSchema.properties.*" in result.stderr


def test_format_loc_echoes_only_known_field_names():
    from vetlayer.surface import _format_loc

    loc = ("tools", 0, "inputSchema", "properties", LOCATION_MARKER, "dict[str,any]")
    assert _format_loc(loc) == "tools[0].inputSchema.properties.*.*"
    assert _format_loc(("tools", 12, "input_schema")) == "tools[12].input_schema"
    assert _format_loc((LOCATION_MARKER,)) == "*"


def test_format_loc_is_cut_at_one_hundred_characters():
    from vetlayer.surface import _format_loc

    assert len(_format_loc(("tools", *(0,) * 60))) == 100
