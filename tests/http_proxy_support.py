"""Helpers for the tests of `vetlayer proxy` over HTTP: a scripted server, a raw client, and the
layer between them, as the command or inside this process.

Everything is on `127.0.0.1`, on ports the system picks. The server and the client work on
sockets, so a test sees the bytes that were sent and not what a library made of them. Every wait
has a bound.
"""

import base64
import re
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from http.client import HTTPException, HTTPResponse
from pathlib import Path
from urllib.parse import quote

WAIT = 120.0

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}

Headers = list[tuple[str, str]]


@dataclass
class Seen:
    """One request as a server got it: the line, the headers in order, and the body."""

    method: str
    target: str
    headers: Headers
    body: bytes

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name]

    def names(self) -> list[str]:
        return [key.lower() for key, _ in self.headers]


def _read_request(stream) -> Seen | None:
    line = stream.readline()
    if not line.strip():
        return None
    method, target, _ = line.decode("latin-1").rstrip("\r\n").split(" ", 2)
    headers: Headers = []
    while (raw := stream.readline()) not in (b"\r\n", b"\n", b""):
        name, _, value = raw.decode("latin-1").rstrip("\r\n").partition(":")
        headers.append((name, value.strip()))
    seen = Seen(method, target, headers, b"")
    if seen.all("transfer-encoding"):
        while size := int(stream.readline(), 16):
            seen.body += stream.read(size)
            stream.readline()
        stream.readline()
    elif lengths := seen.all("content-length"):
        seen.body = stream.read(int(lengths[0]))
    return seen


class Server:
    """A loopback server that hands each request to `answer(seen, connection)`, which writes the
    whole answer itself, bytes as it likes; the connection is then closed. `requests` holds what
    came, and `connections` how many connections were accepted."""

    def __init__(
        self,
        answer: Callable[[Seen, socket.socket], None],
        tls: ssl.SSLContext | None = None,
    ) -> None:
        self.answer = answer
        self.tls = tls
        self.requests: list[Seen] = []
        self.connections = 0
        self.stopping = threading.Event()
        self._listener = socket.create_server(("127.0.0.1", 0), backlog=64)
        self.port = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def _accept(self) -> None:
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            if self.stopping.is_set():
                connection.close()
                return
            self.connections += 1
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection: socket.socket) -> None:
        connection.settimeout(WAIT)
        if self.tls is not None:
            try:
                connection = self.tls.wrap_socket(connection, server_side=True)
            except OSError:
                connection.close()
                return
        with connection, connection.makefile("rb") as stream:
            try:
                seen = _read_request(stream)
                if seen is not None:
                    self.requests.append(seen)
                    self.answer(seen, connection)
            except (OSError, ValueError):
                pass

    def stop(self) -> None:
        self.stopping.set()
        with socket.socket() as wake:  # `accept` is not ended by closing the socket under it
            wake.connect_ex(("127.0.0.1", self.port))
        self._thread.join(WAIT)
        self._listener.close()


@contextmanager
def server(
    answer: Callable[[Seen, socket.socket], None], tls: ssl.SSLContext | None = None
) -> Iterator[Server]:
    running = Server(answer, tls)
    try:
        yield running
    finally:
        running.stop()


def reply(status: str, *headers: str, body: bytes = b"", length: bool = True) -> bytes:
    """A whole answer: `status` is the code and the reason, each header a line."""
    lines = [f"HTTP/1.1 {status}", *headers]
    if length:
        lines.append(f"Content-Length: {len(body)}")
    return "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body


def always(answer: bytes) -> Callable[[Seen, socket.socket], None]:
    return lambda seen, connection: connection.sendall(answer)


OK = reply("200 OK", "Content-Type: application/json", body=b'{"ok":true}')


def chunk(data: bytes) -> bytes:
    return f"{len(data):x}\r\n".encode() + data + b"\r\n"


STREAM_HEAD = (
    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
)
LAST_CHUNK = b"0\r\n\r\n"


def closed_by_peer(connection: socket.socket) -> bool:
    """Wait for the other side to go; False when it is still there after `WAIT`."""
    connection.settimeout(WAIT)
    try:
        while connection.recv(65536):
            pass
    except TimeoutError:
        return False
    except OSError:
        pass
    return True


# The client


@dataclass
class Answer:
    """What a client got. `whole` is false when the body broke off."""

    status: int
    headers: Headers
    body: bytes
    whole: bool = True

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name]


def request(
    method: str, target: str, *headers: str, body: bytes = b"", host: str = "localhost"
) -> bytes:
    """The bytes of a request with exactly these headers after `Host`. A body gets no length
    unless `headers` has one."""
    lines = [f"{method} {target} HTTP/1.1", f"Host: {host}", *headers]
    return "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body


def post(target: str, *headers: str, body: bytes = b"{}") -> bytes:
    return request("POST", target, *headers, f"Content-Length: {len(body)}", body=body)


@contextmanager
def sent(port: int, data: bytes) -> Iterator[socket.socket]:
    """A connection on which `data` was sent and nothing was read."""
    with socket.create_connection(("127.0.0.1", port), timeout=WAIT) as connection:
        connection.sendall(data)
        yield connection


def read_answer(connection: socket.socket, method: str = "GET") -> Answer:
    answer = HTTPResponse(connection, method=method)
    answer.begin()
    headers = answer.getheaders()
    body = bytearray()
    try:
        while part := answer.read1(65536):
            body += part
        whole = not answer.length  # what is missing of a body with a length
    except (HTTPException, OSError):
        whole = False
    return Answer(answer.status, headers, bytes(body), whole)


def ask(port: int, data: bytes) -> Answer:
    with sent(port, data) as connection:
        return read_answer(connection, data.split(b" ", 1)[0].decode())


def everything(port: int, data: bytes) -> bytes:
    """All the bytes that come back until the layer ends the connection."""
    with sent(port, data) as connection:
        got = bytearray()
        while part := connection.recv(65536):
            got += part
        return bytes(got)


def end_to_end(headers: Headers, *also: str) -> Headers:
    """The headers, names in small letters, without those that belong to one connection."""
    left_out = HOP_BY_HOP | set(also)
    return [(name.lower(), value) for name, value in headers if name.lower() not in left_out]


# The layer as the command

LISTENING = re.compile(rb"vetlayer proxy: listening on port (\d+)\.\n")


@dataclass
class Command:
    process: subprocess.Popen
    port: int = 0
    err: bytearray = field(default_factory=bytearray)
    out: bytearray = field(default_factory=bytearray)
    readers: list[threading.Thread] = field(default_factory=list)

    @property
    def quiet(self) -> bool:
        """Whether the command printed nothing but the line that says where it listens."""
        return not self.out and LISTENING.fullmatch(bytes(self.err)) is not None

    def stop(self, number: int = signal.SIGTERM) -> int:
        """End the command with a signal; its exit code. All it printed is then in `out`, `err`."""
        if self.process.poll() is None:
            self.process.send_signal(number)
        code = self.process.wait(WAIT)
        for reader in self.readers:
            reader.join(WAIT)
        return code


def _keep(stream, into: bytearray, ready: threading.Event | None = None) -> None:
    while line := stream.readline():
        into += line
        if ready is not None and LISTENING.search(into):
            ready.set()
    if ready is not None:
        ready.set()


def command_words(url: str, directory: Path, *more: str, listen: str = "127.0.0.1:0") -> list[str]:
    words = [sys.executable, "-m", "vetlayer", "proxy", "--upstream-url", url]
    return [*words, "--listen", listen, "--dir", str(directory), *more]


@contextmanager
def command(url: str, directory: Path, *more: str, **options) -> Iterator[Command]:
    """`vetlayer proxy` in front of `url`, running and listening; ended when the block ends."""
    listen = options.pop("listen", "127.0.0.1:0")
    process = subprocess.Popen(
        command_words(url, directory, *more, listen=listen),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **options,
    )
    running = Command(process)
    ready = threading.Event()
    try:
        for args in ((process.stderr, running.err, ready), (process.stdout, running.out)):
            reader = threading.Thread(target=_keep, args=args, daemon=True)
            reader.start()
            running.readers.append(reader)
        assert ready.wait(WAIT), "the command printed no line in time"
        found = LISTENING.search(running.err)
        assert found, f"the command did not listen: {bytes(running.err)!r}"
        running.port = int(found.group(1))
        yield running
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(WAIT)
        for reader in running.readers:
            reader.join(WAIT)
        process.stdout.close()
        process.stderr.close()


# The layer inside this process, for a test that lowers a limit or reads the log


TRAILS: list = []  # the trail of each layer made, the last one last
LAYERS: list = []  # each layer made, the last one last


def places() -> tuple[int, int]:
    """How many POSTs and how many other requests the last layer has in flight."""
    relay = LAYERS[-1]._server.config.app
    return len(relay.posts.taken), len(relay.others.taken)


@contextmanager
def layer(
    url: str, directory: Path | None = None, *, listen: str = "127.0.0.1:0", **changed
) -> Iterator[int]:
    """The port of a layer in front of `url`, which records when it has a `directory`. `changed`
    names what differs from the defaults: a field of `Limits`, or an option of the command;
    `trail` has the options of the trail, and among them the fields of `TrailLimits`, and `guard`
    is the `HttpGuard` of the layer."""
    from vetlayer.proxy import http, http_trail

    limits = {name: changed.pop(name) for name in list(changed) if hasattr(http.Limits(), name)}
    options = dict(changed.pop("trail", {}))
    guard = changed.pop("guard", None)
    settings = http.read_settings(url, listen, **changed)
    trail = None
    if directory is not None:
        bounds = {n: options.pop(n) for n in list(options) if hasattr(http_trail.TrailLimits(), n)}
        bounds = http_trail.TrailLimits(**bounds)
        options.setdefault("free", lambda directory: 2**40)  # not what this machine has
        say = partial(http._say, strict=guard is not None and guard.require_recording)
        trail = http_trail.Trail(directory, say=say, limits=bounds, **options)
    settings = replace(settings, limits=replace(settings.limits, **limits))
    proxy = http.HttpProxy(settings, trail, guard)
    TRAILS.append(trail)
    LAYERS.append(proxy)
    relay = proxy._server.config.app
    port = proxy.bind()
    thread = threading.Thread(target=proxy.run)
    thread.start()
    try:
        yield port
    finally:
        if trail is not None and trail._worker is not None:
            # On a slow disk the worker is behind; the trail gives it only 3 seconds at the end.
            deadline = time.monotonic() + 8
            while trail._done != trail._put and time.monotonic() < deadline:
                if not trail._worker.is_alive():
                    break
                time.sleep(0.01)
        proxy.stop()
        thread.join(WAIT)
        assert not thread.is_alive(), "the layer did not stop"
        assert not relay.posts.taken | relay.others.taken, "a request kept its place"


# Looking for a value that must not be there


def forms(value: str) -> set[bytes]:
    """`value` as it is, percent-encoded, and as the middle of any base64 text that holds it."""
    raw = value.encode()
    found = {raw, quote(value).encode(), quote(value, safe="").encode()}
    found.add("".join(f"%{byte:02X}" for byte in raw).encode())
    found.add("".join(f"%{byte:02x}" for byte in raw).encode())
    for offset in range(3):
        # The characters at both ends also depend on the bytes around the value.
        start = [0, 2, 3][offset]
        whole = (offset + len(raw)) * 8 // 6
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            found.add(encode(b"\0" * offset + raw)[start:whole])
    return found
