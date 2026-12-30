"""`vetlayer proxy --upstream-url`: what it refuses at start, with which sentence, and how it
says where it listens and ends. A refusal binds nothing and records nothing."""

import contextlib
import json
import os
import resource
import select
import signal
import socket
import subprocess
import sys
import time

import pytest
from http_proxy_support import OK, WAIT, always, ask, command, command_words, post, request, server
from test_cli import plain_env
from test_config import REFUSED, SECRET, SENTENCES, put
from test_config_guard import BIKE_SHOP, guard
from test_proxy_config import USAGE as STDIO_USAGE
from test_proxy_require_guard import REQUIRED
from typer.testing import CliRunner

from vetlayer.cli import app
from vetlayer.proxy import http, stdio

PREFIX = "vetlayer proxy: "
EXPECTED = {
    "usage": PREFIX + "give the server's address with --upstream-url and the address to listen on "
    "with --listen, each once; --dir and --max-body-mb may be given once, and --rewrite-host, "
    "--allow-origin, --allow-host, --require-guard and --allow-anonymous may be added; --stdio may "
    "not; nothing else is accepted.",
    "max_calls": PREFIX + "[guard] in config.toml sets max_calls, which counts the calls of one "
    "session. Over HTTP no session is counted, so this limit would not hold: remove it.",
    "upstream_url": PREFIX + "--upstream-url must be an http or https address with a host.",
    "upstream_url_parts": PREFIX
    + "--upstream-url must not hold a user name, a password, a query or a fragment.",
    "upstream_url_path": PREFIX + "the path of --upstream-url must not have a . or .. segment.",
    "listen": PREFIX + "--listen must be an IP address and a port, with an IPv6 address in "
    "brackets; a host name is not accepted.",
    "allow_origin": PREFIX + "--allow-origin must be http or https, a host and an optional port, "
    "with nothing after it.",
    "allow_host": PREFIX + "--allow-host must be a host name or an IP address, without a scheme, a "
    "port, a path or a wildcard.",
    "max_body_mb": PREFIX + "--max-body-mb must be a whole number from 1 to 1024.",
    "bind": PREFIX + "the address given with --listen cannot be used.",
    "listening": PREFIX + "listening on port {0}.",
    "recording_off": PREFIX + "recording is off: the session directory cannot be used.",
    "salt_unusable": PREFIX
    + "recording is off: the salt file in the session directory cannot be used.",
    "recordings_full": PREFIX + "too many recordings are open; requests that need another one are "
    "not recorded until one can be closed.",
    "files_full": PREFIX + "too many files are open; requests that need a new recording are not "
    "recorded until one can be opened.",
    "disk_low": PREFIX + "recording has stopped: the disk of the session directory has less than "
    "512 MiB free. Requests are still relayed. Nothing is recorded until 640 MiB are free.",
    "budget_spent": PREFIX + "recording has stopped: the files in the sessions folder have reached "
    "max_total_mb of config.toml, or 10240 MiB where it is not set. Requests are still relayed. "
    "Nothing is recorded until there is room: VetLayer deletes no recording.",
    "write_failed": PREFIX + "recording has stopped: a recording could not be written. Requests "
    "are still relayed. Recording is tried again every 60 seconds.",
    "guarded_not_listed": PREFIX + "at least one name in the guard's list is not in the server's "
    "tool list, so the tool you meant may not be guarded; check the names in config.toml.",
    "recording_on": PREFIX + "recording has started again.",
    "not_recorded": PREFIX + "a call of a guarded tool was refused, because it could not be "
    "recorded first, or too many calls were waiting for that, and [guard] in config.toml has "
    "require_recording. This is said at most once an hour.",
    "refused": PREFIX + "{0} requests that the server refused with a 401 or 403 were not recorded.",
    "refused_one": PREFIX + "1 request that the server refused with a 401 or 403 was not recorded.",
    "not_loopback": PREFIX
    + "this address is not loopback: who can reach this port can reach the server behind it.",
    "allow_host_unused": PREFIX
    + "--allow-host does nothing here: the Host header is only checked on a loopback address.",
    "few_files": PREFIX + "this process may open only {0} files, too few for all the requests it "
    "takes at once; when they run out, requests fail. Raise the hard limit of open files "
    "(ulimit -Hn).",
    "in_flight_full": PREFIX
    + "too many requests are running at once; more of them get a 503 until "
    "some have ended. This is said at most once an hour.",
    "connection": PREFIX + "a connection failed inside the relay; later ones are not reported.",
    "internal": PREFIX + "the relay stopped because of an internal error.",
}
URL = f"http://127.0.0.1:9/{SECRET}"
LISTEN = "127.0.0.1:0"
GOOD = ["--upstream-url", URL, "--listen", LISTEN]


@pytest.fixture
def bound(monkeypatch) -> list:
    """Every address a socket was to be bound to while the test runs. None is: a command that
    is not refused would relay until a signal comes."""
    seen = []

    class Watched(socket.socket):
        def bind(self, address):
            seen.append(address)
            raise OSError

    monkeypatch.setattr(socket, "socket", Watched)
    return seen


def invoke(*words: str):
    return CliRunner().invoke(app, ["proxy", *words])


def assert_refused(result, sentence: str, bound: list, directory=None) -> None:
    assert (result.exit_code, result.stdout, result.stderr) == (2, "", sentence + "\n")
    assert bound == []
    assert SECRET not in result.output
    if directory is not None and directory.is_dir():
        assert [path.name for path in directory.iterdir()] in ([], ["config.toml"])


def test_the_table_of_sentences_is_the_one_in_these_tests():
    assert dict(http.DIAGNOSTICS) == EXPECTED
    # Each sentence that says that requests go on is another one when guarded calls do not.
    assert set(http.STRICT) == {"disk_low", "budget_spent", "write_failed"}
    for key, sentence in EXPECTED.items():
        assert ("still relayed" in sentence) == (key in http.STRICT)
    for key, sentence in http.STRICT.items():
        assert sentence == EXPECTED[key].replace(
            "still relayed.",
            "still relayed, but calls of guarded tools are refused until they can be recorded "
            "again.",
        )
    for key in ("recording_off", "salt_unusable"):
        assert EXPECTED[key] == stdio.DIAGNOSTICS[key]


@pytest.mark.parametrize(
    "words",
    [
        [*GOOD, "--stdio", "server"],
        ["--stdio", "server", "--upstream-url", URL],
        ["--stdio", "server", "--listen", LISTEN],
        ["--stdio", "server", "--rewrite-host"],
        ["--stdio", "server", "--allow-origin", "http://bikeshop.example"],
        ["--stdio", "server", "--max-body-mb", "1"],
        ["--stdio", "server", "--allow-anonymous"],
        ["--upstream-url", URL],
        ["--listen", LISTEN],
        ["--rewrite-host"],
        ["--allow-origin", "http://bikeshop.example"],
        ["--max-body-mb", "1"],
        ["--allow-anonymous"],
        [*GOOD, "--upstream-url", URL],
        [*GOOD, "--listen", LISTEN],
        [*GOOD, "--max-body-mb", "1", "--max-body-mb", "1"],
        [*GOOD, "--dir", "a", "--dir", "b"],
        [*GOOD, "--dir", ""],
        [*GOOD, SECRET],
        [*GOOD, f"--header={SECRET}"],
        [*GOOD, "--", SECRET],
    ],
)
def test_words_that_do_not_fit_get_the_usage_sentence(tmp_path, bound, words):
    assert_refused(invoke(*words), EXPECTED["usage"], bound)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("", "upstream_url"),
        (SECRET, "upstream_url"),
        (f"ftp://{SECRET}/mcp", "upstream_url"),
        ("http://", "upstream_url"),
        ("http:///mcp", "upstream_url"),
        ("http://:8080/mcp", "upstream_url"),
        (f"http://{SECRET}:port/mcp", "upstream_url"),
        (f"http://{SECRET}:65536/mcp", "upstream_url"),
        (f"http://bikeshop.example/{SECRET} x", "upstream_url"),
        ("http://bikeshop.example/\x00", "upstream_url"),
        ("--rewrite-host", "upstream_url"),
        (f"http://rider:{SECRET}@bikeshop.example/mcp", "upstream_url_parts"),
        (f"http://{SECRET}@bikeshop.example/mcp", "upstream_url_parts"),
        ("http://@bikeshop.example/mcp", "upstream_url_parts"),
        ("http://:@bikeshop.example/mcp", "upstream_url_parts"),
        ("http://a\\@bikeshop.example/mcp", "upstream_url_parts"),
        (f"http://bikeshop.example/mcp?key={SECRET}", "upstream_url_parts"),
        ("http://bikeshop.example/mcp?", "upstream_url_parts"),
        ("http://bikeshop.example?", "upstream_url_parts"),
        (f"http://bikeshop.example/mcp#{SECRET}", "upstream_url_parts"),
        ("http://bikeshop.example/mcp#", "upstream_url_parts"),
        ("http://bikeshop.example/a/../mcp", "upstream_url_path"),
        ("http://bikeshop.example/./mcp", "upstream_url_path"),
        ("http://bikeshop.example/..", "upstream_url_path"),
        ("http://bikeshop.example/a/%2e%2E/mcp", "upstream_url_path"),
        ("http://bikeshop.example/a/.%2e/mcp", "upstream_url_path"),
        ("http://bikeshop.example/%2e/mcp", "upstream_url_path"),
        ("http://bikeshop.example/a%2f..%2fmcp", "upstream_url_path"),
        ("http://bikeshop.example/a\\..\\mcp", "upstream_url_path"),
        ("http://bikeshop.example/a%5c..%5cmcp", "upstream_url_path"),
    ],
)
def test_an_upstream_address_that_is_not_plain_is_refused(tmp_path, bound, url, key):
    result = invoke("--upstream-url", url, "--listen", LISTEN, "--dir", str(tmp_path))
    assert_refused(result, EXPECTED[key], bound, tmp_path)


@pytest.mark.parametrize(
    "listen",
    [
        "",
        SECRET,
        "8080",
        ":8080",
        "127.0.0.1",
        "127.0.0.1:",
        "127.0.0.1:65536",
        "127.0.0.1:-1",
        "127.0.0.1:+1",
        "127.0.0.1:123456",
        "127.0.0.1:\u0661",
        "127.0.0.1:8080 ",
        "127.0.0.1:8080\n",
        "127.1:8080",
        "localhost:8080",
        "bikeshop.example:8080",
        "::1:8080",
        "[127.0.0.1]:8080",
        "[::1]",
        "[::1%lo0]:8080",
        "http://127.0.0.1:8080",
        "--rewrite-host",
    ],
)
def test_a_listen_address_that_is_not_an_ip_address_and_a_port_is_refused(tmp_path, bound, listen):
    result = invoke("--upstream-url", URL, "--listen", listen, "--dir", str(tmp_path))
    assert_refused(result, EXPECTED["listen"], bound, tmp_path)


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "*",
        "null",
        SECRET,
        "bikeshop.example",
        "ftp://bikeshop.example",
        "http://",
        "http://bikeshop.example/",
        "http://bikeshop.example/x",
        "http://bikeshop.example?x",
        "http://bikeshop.example#x",
        f"http://{SECRET}@bikeshop.example",
        "http://bikeshop.example:",
        "http://bikeshop.example:x",
        "http://bikeshop.example:65536",
        "http://bikeshop.example\n",
        "http://*.bikeshop.example",
        "http://a, http://b",
        "--require-guard",
    ],
)
def test_an_allowed_origin_that_is_not_an_origin_is_refused(tmp_path, bound, origin):
    good = ["--allow-origin", "https://bikeshop.example:8443"]
    result = invoke(*GOOD, *good, "--allow-origin", origin, "--dir", str(tmp_path))
    assert_refused(result, EXPECTED["allow_origin"], bound, tmp_path)


@pytest.mark.parametrize("size", ["", "0", "1025", "-1", "+4", "4.0", "4 ", "\u0664", SECRET])
def test_a_body_cap_that_is_not_a_number_in_range_is_refused(tmp_path, bound, size):
    result = invoke(*GOOD, "--max-body-mb", size, "--dir", str(tmp_path))
    assert_refused(result, EXPECTED["max_body_mb"], bound, tmp_path)


# The config, and the guard

GUARDED = guard('tools = ["delete_ticket"]')


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (BIKE_SHOP, []),
        (BIKE_SHOP, ["--require-guard"]),
        (BIKE_SHOP, ["--allow-anonymous"]),
        (guard("tools = []", "max_calls = 1"), []),
    ],
)
def test_a_limit_of_calls_stops_the_command(tmp_path, bound, text, words):
    directory = put(tmp_path, text)
    result = invoke(*GOOD, "--dir", str(directory), *words)
    assert_refused(result, EXPECTED["max_calls"], bound, directory)


def test_a_limit_of_calls_in_the_default_folder_stops_the_command(tmp_path, bound):
    (tmp_path / ".vetlayer").mkdir()
    (tmp_path / ".vetlayer" / "config.toml").write_text(BIKE_SHOP)
    assert_refused(invoke(*GOOD), EXPECTED["max_calls"], bound, tmp_path / ".vetlayer")


@pytest.mark.parametrize(
    ("text", "key"),
    [
        (None, "require_guard_no_file"),
        ("", "require_guard_no_table"),
        ("[record]\nmax_file_mb = 8\n", "require_guard_no_table"),
        ("[guard]\n", "require_guard_no_tools"),
        (guard("tools = []", "max_calls = 1"), "require_guard_no_tools"),
    ],
)
@pytest.mark.parametrize("times", [1, 2])
def test_a_guard_that_is_required_and_missing_stops_the_command(tmp_path, bound, text, key, times):
    directory = tmp_path if text is None else put(tmp_path, text)
    result = invoke(*GOOD, "--dir", str(directory), *["--require-guard"] * times)
    assert_refused(result, REQUIRED[key], bound, directory)


@pytest.mark.parametrize(
    ("text", "words", "tools", "anonymous"),
    [
        (None, [], None, False),
        ("[record]\nmax_file_mb = 8\n", ["--allow-anonymous"], None, True),
        ("[guard]\n", [], frozenset(), False),
        (GUARDED, [], {"delete_ticket"}, False),
        (GUARDED, ["--require-guard", "--allow-anonymous"], {"delete_ticket"}, True),
    ],
)
def test_the_guard_of_the_config_reaches_the_relay(
    tmp_path, monkeypatch, text, words, tools, anonymous
):
    given = {}

    def relay(settings, directory, **options):
        given.update(options)
        return 143

    monkeypatch.setattr(http, "relay_http", relay)
    directory = tmp_path if text is None else put(tmp_path, text)
    assert invoke(*GOOD, "--dir", str(directory), *words).exit_code == 143
    assert (given["guard"] and given["guard"].tools) == tools
    assert (given["guard"] is None) == (tools is None)
    assert given["allow_anonymous"] is anonymous


def test_a_guard_that_cannot_be_made_starts_nothing(tmp_path, monkeypatch, bound):
    def fail(*args, **options):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(http, "HttpGuard", fail)
    result = invoke(*GOOD, "--dir", str(put(tmp_path, GUARDED)))
    assert (result.exit_code, result.stderr) == (1, EXPECTED["internal"] + "\n")
    assert bound == []


CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "delete_ticket"}}


@pytest.mark.parametrize("anonymous", [False, True])
def test_the_command_guards(tmp_path, anonymous):
    directory = put(tmp_path, GUARDED)
    words = ["--require-guard", *(["--allow-anonymous"] if anonymous else [])]
    data = post("/mcp", "Content-Type: application/json", body=json.dumps(CALL).encode())
    with server(always(OK)) as upstream:
        with command(upstream.url, directory, *words) as proxy:
            told = ask(proxy.port, data).body.decode()
            assert proxy.stop() == 143 and proxy.quiet
        assert ("VetLayer is holding this call" in told) == anonymous
        # The one request is the layer's own question.
        assert [b"tools/call" in seen.body for seen in upstream.requests] == [False]


@pytest.mark.parametrize(("text", "total"), [("", None), ("max_total_mb = 3\n", 3 * 1024 * 1024)])
def test_the_total_budget_of_the_config_reaches_the_recording(tmp_path, monkeypatch, text, total):
    given = {}

    def relay(settings, directory, **options):
        given.update(options)
        return 143

    monkeypatch.setattr(http, "relay_http", relay)
    (tmp_path / "config.toml").write_text("[record]\n" + text)
    assert invoke(*GOOD, "--dir", str(tmp_path)).exit_code == 143
    assert given["max_total_bytes"] == total


@pytest.mark.parametrize("words", [[], ["--require-guard"]])
def test_a_config_that_is_refused_keeps_its_sentence(tmp_path, bound, words):
    for text, key in REFUSED:
        directory = put(tmp_path, text)
        result = invoke(*GOOD, "--dir", str(directory), *words)
        assert_refused(result, SENTENCES[key], bound, directory)


@pytest.mark.parametrize("folder", ["--require-guard", f"{SECRET} --require-guard"])
def test_a_require_guard_in_the_value_of_dir_is_looked_for_first(tmp_path, bound, folder):
    result = invoke("--upstream-url", SECRET, "--listen", SECRET, "--dir", folder)
    sentence = (
        PREFIX + "--require-guard was read as part of the value of --dir; give --dir a folder, "
        "and --require-guard as a word of its own."
    )
    assert_refused(result, sentence, bound)


def test_the_guard_is_looked_for_before_the_addresses_are_read(tmp_path, bound):
    directory = put(tmp_path, BIKE_SHOP)
    result = invoke("--upstream-url", SECRET, "--listen", SECRET, "--dir", str(directory))
    assert_refused(result, EXPECTED["max_calls"], bound, directory)


# What did not change


def test_without_an_http_option_the_usage_sentence_is_the_one_for_stdio(tmp_path):
    result = invoke("--dir", str(tmp_path))
    assert (result.exit_code, result.stderr) == (2, STDIO_USAGE)


HELP = """\
                                                                                
 Usage: vetlayer proxy [OPTIONS]                                                
                                                                                
 Relay an MCP stdio session between the client and COMMAND, recording it.       
                                                                                
╭─ Options ────────────────────────────────────────────────────────────────────╮
│ --stdio        COMMAND  The command that starts the MCP server; split        │
│                         shell-style, no shell runs. The only place the       │
│                         upstream command comes from.                         │
│ --dir          PATH     Where sessions are recorded; PATH/config.toml sets   │
│                         what is kept and the cap.                            │
│ --help         <bool>   Show this message and exit.                          │
╰──────────────────────────────────────────────────────────────────────────────╯

"""


def test_the_help_is_the_same_to_the_byte():
    shown = subprocess.run(
        [sys.executable, "-m", "vetlayer", "proxy", "--help"],
        capture_output=True,
        timeout=WAIT,
        env=plain_env() | {"COLUMNS": "80", "PYTHONIOENCODING": "utf-8"},
    )
    assert shown.returncode == 0
    assert shown.stdout.decode() == HELP


# Binding, listening and ending


def test_a_port_that_is_taken_is_refused_with_a_sentence(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as taken:
        listen = f"127.0.0.1:{taken.getsockname()[1]}"
        done = subprocess.run(
            command_words(URL, tmp_path, listen=listen), capture_output=True, timeout=WAIT
        )
    assert (done.returncode, done.stdout) == (2, b"")
    assert done.stderr.decode() == EXPECTED["bind"] + "\n"
    assert list(tmp_path.iterdir()) == []


def test_an_address_of_another_machine_cannot_be_bound(tmp_path):
    # 192.0.2.0/24 is reserved for documentation: no interface of this machine has it.
    result = invoke("--upstream-url", URL, "--listen", "192.0.2.1:0", "--dir", str(tmp_path))
    assert (result.exit_code, result.stderr) == (2, EXPECTED["bind"] + "\n")


@pytest.mark.parametrize(("number", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_a_signal_ends_the_command_with_its_code_and_without_a_word(tmp_path, number, code):
    with server(always(OK)) as upstream, command(upstream.url, tmp_path) as running:
        assert running.stop(number) == code
        assert running.quiet
        assert running.err.decode() == EXPECTED["listening"].format(running.port) + "\n"
    # The salt is made at the start of a run, as over stdio, and a recording by a request.
    assert [path.name for path in tmp_path.iterdir()] == ["salt"]


@pytest.mark.parametrize(("number", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_the_code_is_the_same_when_nobody_can_read_stderr(tmp_path, number, code):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    reader, writer = os.pipe()
    os.close(reader)
    with server(always(OK)) as upstream:
        words = command_words(upstream.url, tmp_path, listen=f"127.0.0.1:{port}")
        running = subprocess.Popen(words, stdout=subprocess.PIPE, stderr=writer)
        os.close(writer)
        try:
            deadline = time.monotonic() + WAIT
            while True:
                try:
                    assert ask(port, post("/mcp")).status == 200
                    break
                except OSError:
                    assert running.poll() is None and time.monotonic() < deadline
                    time.sleep(0.05)
            running.send_signal(number)
            assert running.wait(WAIT) == code
            assert running.stdout.read() == b""
        finally:
            running.kill()
            running.wait()
            running.stdout.close()


@pytest.mark.parametrize(("number", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
def test_the_command_ends_when_stderr_is_full_and_nobody_reads_it(tmp_path, number, code):
    # The 401 leaves a sentence to say at the end. Written to a full pipe it would wait forever.
    reader, writer = os.pipe()
    refusal = always(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
    with server(refusal) as upstream:
        words = command_words(upstream.url, tmp_path, listen="127.0.0.1:0")
        running = subprocess.Popen(words, stdout=subprocess.PIPE, stderr=writer)
        try:
            assert select.select([reader], [], [], WAIT)[0]
            said = os.read(reader, 4096).decode()
            port = int(said.rstrip(".\n").rsplit(" ", 1)[1])
            assert said == EXPECTED["listening"].format(port) + "\n"
            os.set_blocking(writer, False)
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(writer, b"x" * 512)
            os.set_blocking(writer, True)
            assert ask(port, post("/mcp")).status == 401
            running.send_signal(number)
            assert running.wait(WAIT) == code
            assert running.stdout.read() == b""
        finally:
            running.kill()
            running.wait()
            running.stdout.close()
            os.close(reader)
            os.close(writer)


def has_ipv6() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.bind(("::1", 0))
    except OSError:
        return False
    return True


@pytest.mark.parametrize(
    ("listen", "host", "warns"),
    [
        ("127.0.0.1:0", "127.0.0.1", False),
        ("0.0.0.0:0", "127.0.0.1", True),
        ("[::1]:0", "::1", False),
        ("[::]:0", "::1", True),
    ],
)
def test_an_address_that_is_not_loopback_gets_one_more_line(tmp_path, listen, host, warns):
    if ":" in host and not has_ipv6():
        pytest.skip("this machine has no IPv6 loopback address")
    with command(URL, tmp_path, listen=listen) as running:
        with socket.create_connection((host, running.port), timeout=WAIT):
            pass
        running.stop()
        lines = running.err.decode().splitlines()
    first = EXPECTED["listening"].format(running.port)
    assert lines == ([first, EXPECTED["not_loopback"]] if warns else [first])


def test_every_ipv6_address_is_not_every_ipv4_address_too():
    if not has_ipv6():
        pytest.skip("this machine has no IPv6 loopback address")
    proxy = http.HttpProxy(http.read_settings(URL, "[::]:0"))
    proxy.bind()
    with proxy._socket as listener:
        assert listener.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY)


def test_a_connection_is_kept_longer_than_a_load_balancer_keeps_it():
    """Many keep one for 60 seconds; one that VetLayer closed first would lose a request. Read
    from the web server's settings, because the only other way is to wait."""
    proxy = http.HttpProxy(http.read_settings(URL, LISTEN))
    assert proxy._server.config.timeout_keep_alive == 75


INFINITE = resource.RLIM_INFINITY


@pytest.mark.parametrize(
    ("limits", "set_to"),
    [
        ((256, INFINITE), (10_240, INFINITE)),
        ((256, 100_000), (10_240, 100_000)),
        ((256, 4096), (4096, 4096)),
        ((4096, 4096), None),
        ((10_240, 100_000), None),
        ((50_000, 100_000), None),
        ((INFINITE, INFINITE), None),
    ],
)
def test_the_limit_of_open_files_is_raised_and_never_lowered(monkeypatch, limits, set_to):
    given = []
    monkeypatch.setattr(resource, "getrlimit", lambda what: limits)
    monkeypatch.setattr(resource, "setrlimit", lambda what, value: given.append(value))
    http.raise_the_file_limit()
    assert given == ([] if set_to is None else [set_to])


@pytest.mark.parametrize("error", [ValueError("zq"), OSError("zq")])
def test_a_limit_that_cannot_be_raised_is_left_as_it_is(monkeypatch, capfd, error):
    def fail(what, value):
        raise error

    monkeypatch.setattr(resource, "getrlimit", lambda what: (256, INFINITE))
    monkeypatch.setattr(resource, "setrlimit", fail)
    http.raise_the_file_limit()
    assert capfd.readouterr() == ("", "")


def test_the_command_takes_more_connections_than_the_limit_of_the_shell_allows(tmp_path):
    def few() -> None:
        resource.setrlimit(
            resource.RLIMIT_NOFILE, (40, resource.getrlimit(resource.RLIMIT_NOFILE)[1])
        )

    with server(always(OK)) as upstream:
        with command(upstream.url, tmp_path, preexec_fn=few) as proxy:
            idle = [socket.create_connection(("127.0.0.1", proxy.port), WAIT) for _ in range(60)]
            try:
                assert ask(proxy.port, post("/mcp")).status == 200
            finally:
                for connection in idle:
                    connection.close()


def test_the_command_can_listen_again_on_the_port_it_had(tmp_path):
    with server(always(OK)) as upstream:
        with command(upstream.url, tmp_path) as first:
            ask(first.port, request("GET", "/nowhere"))
            first.stop()
        with command(upstream.url, tmp_path, listen=f"127.0.0.1:{first.port}") as second:
            assert second.port == first.port
