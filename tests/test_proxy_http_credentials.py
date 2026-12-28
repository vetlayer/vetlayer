"""No value of a request or an answer is in a file, on stdout or stderr, or in a log record.

Each value below is looked for as it is, percent-encoded, and inside base64 text at each of the
three places a value can start in it."""

import base64
import json
import logging
import threading
from pathlib import Path
from urllib.parse import quote

import pytest
from http_proxy_support import (
    LAST_CHUNK,
    OK,
    STREAM_HEAD,
    Server,
    always,
    ask,
    chunk,
    closed_by_peer,
    command,
    forms,
    layer,
    post,
    reply,
    request,
    sent,
    server,
)
from http_trail_support import recordings
from url_servers import closed_port

from vetlayer.proxy.http import DIAGNOSTICS

MARKS = {
    "token": "zq?Token/31+a~token",
    "cookie": "zqCookie=32+acookie",
    "session": "zqSession-33-asession",
    "state": "zqState>34<astate",
    "unknown": "zqUnknown/35/unknown",
    "query": "zqQuery*36*aquery",
    "body": "zqBody 37 abody",
    "from the server": "zqAnswer?38?answer",
}
SECRETS = [
    f"Authorization: Bearer {MARKS['token']}",
    f"Cookie: sid={MARKS['cookie']}",
    f"Mcp-Session-Id: {MARKS['session']}",
    f"X-Bikeshop-Key: {MARKS['unknown']}",
]
TARGET = f"/mcp?key={MARKS['query']}&again={quote(MARKS['query'], safe='')}"
BODY = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": MARKS["body"],
        "method": "tools/call",
        "params": {"requestState": MARKS["state"], "arguments": {"note": MARKS["body"]}},
    }
).encode()
ANSWER = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": MARKS["body"],
        "result": {"content": [{"type": "text", "text": MARKS["body"]}], "x": MARKS["state"]},
    }
).encode()
FROM_SERVER = [
    "Content-Type: application/json",
    f"Mcp-Session-Id: {MARKS['session']}",
    f"Set-Cookie: {MARKS['from the server']}",
    f"Location: http://127.0.0.1/{MARKS['from the server']}",
]


def test_a_value_is_found_in_every_form_and_at_every_place():
    for value in MARKS.values():
        looked_for = forms(value)
        assert all(len(form) > 8 for form in looked_for)
        texts = [value, quote(value), quote(value, safe="")]
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            for before in range(6):
                for after in range(3):
                    padded = b"\xffrider"[:before] + value.encode() + b"\xfe\xfd"[:after]
                    texts.append(encode(padded).decode())
        for text in texts:
            assert any(form in text.encode() for form in looked_for), text
        assert not any(form in b"GET /mcp HTTP/1.1 200 OK" for form in looked_for)


def assert_no_mark(where: str, data: bytes) -> None:
    for name, value in MARKS.items():
        for form in forms(value):
            assert form not in data, f"the {name} is in {where}"


def assert_no_file(directory: Path) -> None:
    for path in directory.rglob("*"):
        assert_no_mark("a file name", str(path.relative_to(directory)).encode())
        if path.is_file():
            assert_no_mark("a file", path.read_bytes())


GOOD = post(TARGET, *SECRETS, body=BODY)


def exchanges(port: int, upstream: Server) -> None:
    """Good calls, refused ones, broken answers and requests that cannot be read."""
    for answer, status in (
        (reply("200 OK", *FROM_SERVER, body=ANSWER), 200),
        (STREAM_HEAD + chunk(b"data: " + ANSWER + b"\n\n") + LAST_CHUNK, 200),
        (reply("200 OK", *FROM_SERVER, body=BODY), 200),
        (reply("401 Unauthorized", *FROM_SERVER, body=BODY), 401),
        (reply(f"500 {MARKS['from the server']}", *FROM_SERVER, body=BODY), 500),
        (reply("307 Temporary Redirect", *FROM_SERVER), 307),
        (b"", 502),
        (MARKS["from the server"].encode(), 502),
        (f"HTTP/1.1 200 OK\r\nBad {MARKS['from the server']}\r\n\r\n".encode(), 502),
        (f"HTTP/1.1 777 {MARKS['from the server']}\r\n\r\n".encode(), 502),
        (reply("200 OK", *FROM_SERVER, "Content-Length: 9999", body=BODY, length=False), 200),
        (STREAM_HEAD + chunk(BODY), 200),
        (STREAM_HEAD + chunk(BODY) + BODY, 200),
    ):
        upstream.answer = always(answer)
        assert ask(port, GOOD).status == status
    upstream.answer = always(OK)
    for data, status in (
        (post(TARGET.replace("/mcp", f"/{MARKS['query']}"), *SECRETS, body=BODY), 404),
        (post(TARGET, *SECRETS, f"Origin: {MARKS['unknown']}", body=BODY), 403),
        (post(TARGET, *SECRETS, "Transfer-Encoding: chunked", body=LAST_CHUNK), 400),
        (post(TARGET, *SECRETS, "Connection: authorization", body=b""), 400),
        (request("POST", TARGET, *SECRETS, "Content-Length: 99999999"), 413),
        (post(TARGET, *SECRETS, f"Bad {MARKS['unknown']}", body=BODY), 400),
        (request("GET", f"/{MARKS['query']} x", *SECRETS), 400),
        (f"{MARKS['body']}\r\n\r\n".encode(), 400),
        (request("POST", TARGET, *SECRETS, "Transfer-Encoding: chunked", body=BODY + b"\r\n"), 400),
        (GOOD.replace(b"\r\nCookie", b"\nCookie"), 400),
        (GOOD.replace(b"\r\nCookie: ", b"\r\n Cookie: "), 400),
        (request("GET", "/mcp", f"Upgrade: {MARKS['unknown']}", "Connection: upgrade"), 200),
    ):
        assert ask(port, data).status == status


def stays_open(seen, connection) -> None:
    head = reply("200 OK", *FROM_SERVER, "Transfer-Encoding: chunked", length=False)
    connection.sendall(head + chunk(BODY))
    closed_by_peer(connection)


def test_the_command_writes_none_of_them(tmp_path):
    directory = tmp_path / "recorded"
    directory.mkdir()
    with server(always(OK)) as upstream, command(upstream.url, directory) as proxy:
        exchanges(proxy.port, upstream)
        upstream.answer = stays_open
        with sent(proxy.port, GOOD) as connection:
            assert connection.recv(10)
            assert proxy.stop() == 143
        printed = bytes(proxy.out + proxy.err)
        told = proxy.err.decode().splitlines()[1:]
        assert told == [DIAGNOSTICS["refused_one"]] and not proxy.out  # one answer is a 401
    with closed_port() as nobody:
        with command(f"http://127.0.0.1:{nobody}/mcp", directory) as proxy:
            assert ask(proxy.port, GOOD).status == 502
            proxy.stop()
            assert proxy.quiet
    assert_no_mark("the output", printed)
    assert_no_file(tmp_path)
    kinds = [event["kind"] for events in recordings(directory) for event in events]
    assert {"request", "response"} <= set(kinds), "nothing was recorded"


class Kept(logging.Handler):
    """Every record a logger gives, as the text a file would get, with its traceback."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []
        self.setFormatter(logging.Formatter("%(name)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))
        self.lines.append(repr(record.__dict__))


@pytest.fixture
def kept(monkeypatch):
    """The records of every logger of VetLayer, uvicorn and asyncio at DEBUG, and all that reaches
    the root logger from any other. (Below DEBUG, uvicorn has a level that logs the query; the
    command sets no level.)"""
    names = ["", "vetlayer", "uvicorn", "uvicorn.error", "uvicorn.access", "uvicorn.asgi"]
    handler = Kept()
    loggers = [logging.getLogger(name) for name in [*names, "asyncio"]]
    before = [logger.level for logger in loggers]
    httpcore = logging.getLogger("httpcore2")
    levels = httpcore.level
    httpcore.setLevel(logging.DEBUG)
    for logger in loggers:
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
    yield handler
    httpcore.setLevel(levels)
    for logger, level in zip(loggers, before, strict=True):
        logger.removeHandler(handler)
        logger.setLevel(level)


def test_no_log_record_holds_one_of_them(tmp_path, kept, capfd):
    arrived = threading.Event()

    def open_stream(seen, connection):
        arrived.set()
        stays_open(seen, connection)

    with server(always(OK)) as upstream:
        with layer(upstream.url, tmp_path / "recorded", shutdown=0) as port:
            exchanges(port, upstream)
            upstream.answer = open_stream
            waiting = sent(port, GOOD)
            connection = waiting.__enter__()
            assert arrived.wait(120) and connection.recv(10)
        waiting.__exit__(None, None, None)
    with closed_port() as nobody, layer(f"http://127.0.0.1:{nobody}/mcp") as port:
        assert ask(port, GOOD).status == 502
    assert any("uvicorn.error" in line for line in kept.lines), "no record was looked at"
    for line in kept.lines:
        assert_no_mark("a log record", line.encode())
    out, err = capfd.readouterr()
    assert_no_mark("the output", (out + err).encode())
    assert recordings(tmp_path / "recorded")
    assert_no_file(tmp_path)
