"""The HTTP proxy: a relay in front of one MCP server that is reached over HTTP.

It only relays. Nothing is recorded, and there is no guard: `vetlayer proxy` refuses to start it
when a guard is asked for. It is not an MCP server and reads no message.

- Where it connects is fixed at start. No path, header or environment variable of a proxy
  changes it. Redirects are relayed, never followed.
- Two places are relayed: the path of the upstream address, compared as the bytes that were
  sent, and plain paths under `/.well-known/`. Everything else is a 404 of the layer.
- A request is read whole, up to a cap, and then sent once, on a connection of its own; it is
  never sent again. The answer goes on part by part as it arrives, as fast as the client reads.
- A header goes on as it came, with these exceptions. Those that belong to one connection are
  dropped, with those that `Connection` names; `Accept-Encoding` becomes `identity`; the body
  is sent with `Content-Length`; `Host` changes only with `--rewrite-host`. Header names reach
  the server in small letters, and the reason phrase of an answer is the web server's.
- When the client leaves, the request to the server is canceled. An answer that breaks off
  breaks off for the client too; an HTTP/1.0 client can take that for the end of a body whose
  length it was not given.
- On a loopback address a request that names an origin must name one of this machine or an
  allowed one. That is against web pages, which name theirs with every POST; a request without
  an origin is relayed. Nobody is asked who they are: on any address, who can reach the port
  can reach the server.

The answers of the layer itself are the fixed bodies of `ANSWERS`, and what it prints are the
fixed sentences of `DIAGNOSTICS`: never a header, a query, a body, an address or the text of an
exception. The web server answers by itself, also with fixed text, a request it cannot read
(400) and one that still waits for the server's status line when the command ends (500).
"""

import asyncio
import contextlib
import ipaddress
import logging
import re
import signal
import socket
import sys
import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import unquote, urlsplit

import httpx2
import uvicorn

from vetlayer.surface import _check_url

__all__ = [
    "ANSWERS",
    "DIAGNOSTICS",
    "HttpProxy",
    "Limits",
    "Settings",
    "StartRefused",
    "read_settings",
    "relay_http",
]

Headers = list[tuple[bytes, bytes]]

MIB = 1024 * 1024
MAX_BODY_MB = 1024

_PREFIX = "vetlayer proxy: "

DIAGNOSTICS: Final = {
    "usage": _PREFIX
    + "give the server's address with --upstream-url and the address to listen on with "
    "--listen, each once; --dir and --max-body-mb may be given once, and --rewrite-host and "
    "--allow-origin may be added; --stdio may not; nothing else is accepted.",
    "guard": _PREFIX + "the guard does not work over HTTP yet; nothing was started, because the "
    "config file has a [guard] table or --require-guard is given.",
    "upstream_url": _PREFIX + "--upstream-url must be an http or https address with a host.",
    "upstream_url_parts": _PREFIX
    + "--upstream-url must not hold a user name, a password, a query or a fragment.",
    "upstream_url_path": _PREFIX + "the path of --upstream-url must not have a . or .. segment.",
    "listen": _PREFIX + "--listen must be an IP address and a port, with an IPv6 address in "
    "brackets; a host name is not accepted.",
    "allow_origin": _PREFIX + "--allow-origin must be http or https, a host and an optional "
    "port, with nothing after it.",
    "max_body_mb": _PREFIX + f"--max-body-mb must be a whole number from 1 to {MAX_BODY_MB}.",
    "bind": _PREFIX + "the address given with --listen cannot be used.",
    "listening": _PREFIX + "listening on port {0}.",
    "not_loopback": _PREFIX
    + "this address is not loopback: who can reach this port can reach the server behind it.",
    "connection": _PREFIX + "a connection failed inside the relay; later ones are not reported.",
    "internal": _PREFIX + "the relay stopped because of an internal error.",
}

# The whole body of each answer the layer makes itself.
ANSWERS: Final = {
    400: b"VetLayer could not relay this request.\n",
    403: b"VetLayer does not accept this origin.\n",
    404: b"VetLayer does not relay this path.\n",
    413: b"VetLayer does not relay a body of this size.\n",
    502: b"VetLayer got no answer from the server.\n",
    504: b"VetLayer got no answer from the server in time.\n",
}

_LISTEN = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([0-9.]+)):([0-9]{1,5})")
_ORIGIN = re.compile(r"https?://(?:[A-Za-z0-9._~-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?")
_MEGABYTES = re.compile(r"[0-9]{1,4}")
_WELL_KNOWN = b"/.well-known/"
_SEGMENT = re.compile(rb"[A-Za-z0-9._~-]+")
_LOOPBACK_ORIGIN = re.compile(rb"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?")
# The headers of one connection; `Content-Length` is handled on its own.
_HOP_BY_HOP = frozenset(
    {
        b"connection",
        b"keep-alive",
        b"proxy-authorization",
        b"proxy-connection",
        b"te",
        b"trailer",
        b"transfer-encoding",
        b"upgrade",
    }
)
# What a client's `Connection` header may not take out of its request, nor `mcp-*`.
_NEEDED = frozenset(
    {b"host", b"authorization", b"cookie", b"origin", b"content-type", b"last-event-id"}
)
# Loggers of the libraries below: some lines hold a traceback, a header or an address.
_LOGGERS = ("uvicorn", "asyncio", "httpcore2", "httpx2")


class StartRefused(Exception):
    """The command does not start; `key` names the sentence of `DIAGNOSTICS` that says why."""

    def __init__(self, key: str) -> None:
        super().__init__(DIAGNOSTICS[key])
        self.key = key


@dataclass(frozen=True)
class Limits:
    """Bounds of the relay: bytes for the body of a request, seconds for the others."""

    body: int = 4 * MIB
    connect: float = 5.0  # to reach the server
    first_byte: float = 300.0  # from the start of the exchange to the server's status line
    shutdown: int = 2  # what an open stream gets after a signal


@dataclass(frozen=True)
class Settings:
    """What the command line says, checked. `host` is what `--rewrite-host` sends, else None."""

    upstream: httpx2.URL
    host: bytes | None
    address: ipaddress.IPv4Address | ipaddress.IPv6Address
    port: int
    origins: frozenset[bytes]
    limits: Limits = field(default_factory=Limits)


def read_settings(
    upstream_url: str,
    listen: str,
    *,
    rewrite_host: bool = False,
    allow_origin: Sequence[str] = (),
    max_body_mb: str = "4",
) -> Settings:
    """Check the options of the command; raises only `StartRefused`, and looks up no name."""
    upstream, host = _read_upstream(upstream_url)
    address, port = _read_listen(listen)
    for origin in allow_origin:
        found = _ORIGIN.fullmatch(origin)
        if found is None or int(found[1] or 0) > 65535:
            raise StartRefused("allow_origin")
    if not _MEGABYTES.fullmatch(max_body_mb) or not 1 <= int(max_body_mb) <= MAX_BODY_MB:
        raise StartRefused("max_body_mb")
    return Settings(
        upstream=upstream,
        host=host if rewrite_host else None,
        address=address,
        port=port,
        origins=frozenset(origin.encode() for origin in allow_origin),
        limits=Limits(body=int(max_body_mb) * MIB),
    )


def _read_upstream(text: str) -> tuple[httpx2.URL, bytes]:
    """The server's address, and its host with the port when the address has one."""
    try:
        _check_url(text)
        parts = urlsplit(text)
        url = httpx2.URL(text)
        port = parts.port
    except Exception:
        raise StartRefused("upstream_url") from None
    if "@" in parts.netloc or "?" in text or "#" in text:
        raise StartRefused("upstream_url_parts")
    # Read from the text: `httpx2.URL` has already taken plain dot segments out of its path.
    if {".", ".."} & set(re.split(r"[/\\]", unquote(parts.path))):
        raise StartRefused("upstream_url_path")
    host = b"[" + url.raw_host + b"]" if b":" in url.raw_host else url.raw_host
    return url, host if port is None else host + b":%d" % port


def _read_listen(text: str) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, int]:
    found = _LISTEN.fullmatch(text)
    if found is None or int(found[3]) > 65535:
        raise StartRefused("listen")
    try:
        if found[1]:
            return ipaddress.IPv6Address(found[1]), int(found[3])
        return ipaddress.IPv4Address(found[2]), int(found[3])
    except ValueError:
        raise StartRefused("listen") from None


def _say(key: str, *values: int) -> None:
    try:
        sys.stderr.write(DIAGNOSTICS[key].format(*values) + "\n")
        sys.stderr.flush()
    except Exception:
        pass


@contextlib.contextmanager
def _silent_libraries() -> Iterator[None]:
    """Keep what the libraries log from every handler above them, and from Python's handler of
    last resort, which writes warnings to stderr when there is no other."""
    nowhere = logging.NullHandler()
    loggers = [logging.getLogger(name) for name in _LOGGERS]
    before = [logger.propagate for logger in loggers]
    for logger in loggers:
        logger.addHandler(nowhere)
        logger.propagate = False
    try:
        yield
    finally:
        for logger, propagate in zip(loggers, before, strict=True):
            logger.removeHandler(nowhere)
            logger.propagate = propagate


async def _answer(send: Any, status: int, *, close: bool = False) -> None:
    """Send one of the layer's own answers; with `close`, the connection ends after it."""
    body = ANSWERS[status]
    headers = [(b"content-type", b"text/plain"), (b"content-length", b"%d" % len(body))]
    if close:
        headers.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


class _Refused(Exception):
    """The layer answers a request itself, with `status`."""

    def __init__(self, status: int) -> None:
        super().__init__()
        self.status = status


def _values(headers: Headers, name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def _dropped(headers: Headers) -> frozenset[bytes]:
    """The names of the headers that belong to the connection these headers came on."""
    named = b",".join(_values(headers, b"connection")).split(b",")
    return _HOP_BY_HOP | {name.strip().lower() for name in named}


class _Relay:
    """The application the web server runs for each request; it gives header names in small
    letters, and the path before any decoding in `scope["raw_path"]`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.limits = settings.limits
        # Made once, because it reads the certificates; without TLS it is not used.
        self.tls = httpx2.create_ssl_context(verify=settings.upstream.scheme == "https")

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        framed = self._framed_one_way(scope)
        try:
            self._check(scope, framed)
            body = await self._read_body(scope["headers"], receive)
        except _Refused as refused:
            # Where a body framed in two ways ends is unclear, so nothing after it is read.
            close = refused.status in (400, 413) or not framed
            await _answer(send, refused.status, close=close)
            return
        if body is not None:
            await self._until_the_client_leaves(self._exchange(scope, body, send), receive)

    # What is relayed

    @staticmethod
    def _framed_one_way(scope: Any) -> bool:
        """Whether every reader finds the same end of the body. The web server has refused a
        length that is not one number and a coding that is not `chunked` in any letters."""
        coded = _values(scope["headers"], b"transfer-encoding")
        return not coded or (
            coded == [b"chunked"]
            and not _values(scope["headers"], b"content-length")
            and scope["http_version"] == "1.1"
        )

    def _check(self, scope: Any, framed: bool) -> None:
        headers = scope["headers"]
        # The target of CONNECT is a server, never a path.
        if not self._relays(scope["raw_path"]) or scope["method"] == "CONNECT":
            raise _Refused(404)
        if self.settings.address.is_loopback and not all(
            _LOOPBACK_ORIGIN.fullmatch(origin) or origin in self.settings.origins
            for origin in _values(headers, b"origin")
        ):
            raise _Refused(403)
        taken = _dropped(headers)
        if (
            not framed
            or taken & _NEEDED
            or any(name.startswith(b"mcp-") for name in taken)
            or not _values(headers, b"host")
        ):
            raise _Refused(400)

    def _relays(self, path: bytes) -> bool:
        if path == self.settings.upstream.raw_path:
            return True
        # A server that tidies paths reads `/mcp` in `/.well-known/../mcp` and its many forms.
        return path.startswith(_WELL_KNOWN) and all(
            _SEGMENT.fullmatch(part) and part not in (b".", b"..")
            for part in path.removeprefix(_WELL_KNOWN).split(b"/")
        )

    async def _read_body(self, headers: Headers, receive: Any) -> bytes | None:
        """The whole body, or None when the client left before its end."""
        if any(int(length) > self.limits.body for length in _values(headers, b"content-length")):
            raise _Refused(413)
        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return None
            body += message.get("body", b"")
            if len(body) > self.limits.body:
                raise _Refused(413)
            more = message.get("more_body", False)
        return bytes(body)

    # The exchange with the server

    def _request(self, scope: Any, body: bytes) -> httpx2.Request:
        query = scope["query_string"]
        request = httpx2.Request(
            scope["method"],
            self.settings.upstream,
            headers=self._request_headers(scope["headers"], len(body)),
            stream=httpx2.ByteStream(body),
            extensions={
                "target": scope["raw_path"] + (b"?" + query if query else b""),
                "timeout": {"connect": self.limits.connect},
            },
        )
        request.method = scope["method"]  # `Request` has put it in capital letters
        return request

    def _request_headers(self, headers: Headers, length: int) -> Headers:
        dropped = _dropped(headers)
        # The headers of the layer's own, each put where the client's stands or at the end.
        own = {b"accept-encoding": b"identity"}
        if _values(headers, b"content-length") or _values(headers, b"transfer-encoding"):
            own[b"content-length"] = b"%d" % length
        if self.settings.host is not None:
            own[b"host"] = self.settings.host
        written = set()
        sent = []
        for name, value in headers:
            if name in own:
                if name not in written:
                    sent.append((name, own[name]))
                    written.add(name)
            elif name not in dropped:
                sent.append((name, value))
        return sent + [(name, value) for name, value in own.items() if name not in written]

    async def _exchange(self, scope: Any, body: bytes, send: Any) -> None:
        """Send the request and relay the answer. Returning in the middle of an answer makes the
        web server break off the connection."""
        started = False
        status = 502
        try:
            # A transport, and so a connection, for this request alone: a server can close one
            # that is kept while a POST is on its way, and nobody can tell whether it ran.
            async with httpx2.AsyncHTTPTransport(verify=self.tls) as transport:
                async with asyncio.timeout(self.limits.first_byte):
                    response = await transport.handle_async_request(self._request(scope, body))
                if not 200 <= response.status_code <= 599:
                    raise _Refused(502)
                headers = self._answer_headers(response.headers.raw)
                started = True
                await send(
                    {
                        "type": "http.response.start",
                        "status": response.status_code,
                        "headers": headers,
                    }
                )
                async for part in response.stream:
                    await send({"type": "http.response.body", "body": part, "more_body": True})
        except (TimeoutError, httpx2.TimeoutException):
            status = 504
        except Exception:
            pass
        else:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        if not started:
            await _answer(send, status)

    @staticmethod
    def _answer_headers(headers: Headers) -> Headers:
        dropped = _dropped(headers)
        if _values(headers, b"transfer-encoding"):
            dropped |= {b"content-length"}
        return [(name, value) for name, value in headers if name.lower() not in dropped]

    @staticmethod
    async def _until_the_client_leaves(exchange: Any, receive: Any) -> None:
        async def left() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        tasks = [asyncio.create_task(exchange), asyncio.create_task(left())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


class _Server(uvicorn.Server):
    """uvicorn's server without its signal handlers, which end the process by the signal."""

    def capture_signals(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()


class HttpProxy:
    """The relay with its listening socket: `bind`, then `run`, which returns after `stop`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._told = False
        self._socket: socket.socket | None = None
        self._server = _Server(
            uvicorn.Config(
                _Relay(settings),
                http="h11",
                ws="none",
                lifespan="off",
                access_log=False,
                server_header=False,
                date_header=False,
                proxy_headers=False,
                log_config=None,
                timeout_keep_alive=75,  # longer than the 60 s many load balancers keep one
                timeout_graceful_shutdown=settings.limits.shutdown,
            )
        )

    def bind(self) -> int:
        """Listen on the address and return the port; raises `StartRefused`."""
        address = self.settings.address
        family = socket.AF_INET if address.version == 4 else socket.AF_INET6
        try:
            listener = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            raise StartRefused("bind") from None
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if address.version == 6:
                # `[::]` is the IPv6 addresses only, as it says.
                listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            listener.bind((str(address), self.settings.port))
            listener.listen(2048)
        except OSError:
            listener.close()
            raise StartRefused("bind") from None
        self._socket = listener
        return listener.getsockname()[1]

    def run(self) -> None:
        """Relay until `stop`; a stream that is open then gets `Limits.shutdown` seconds."""
        with _silent_libraries():
            asyncio.run(self._serve())

    def stop(self) -> None:
        """End `run`; may be called from another thread or a signal handler."""
        self._server.should_exit = True

    async def _serve(self) -> None:
        asyncio.get_running_loop().set_exception_handler(self._loop_failed)
        await self._server.serve(sockets=[self._socket])

    def _loop_failed(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        # `context` can quote what a client sent, so nothing of it is told.
        if not self._told:
            self._told = True
            _say("connection")


def relay_http(settings: Settings) -> int:
    """Listen and relay until SIGINT or SIGTERM; the exit code of the command.

    Raises `StartRefused` when the address cannot be bound."""
    proxy = HttpProxy(settings)
    caught: list[int] = []

    def stop(number: int, frame: object) -> None:
        caught.append(number)
        proxy.stop()

    before = {}
    if threading.current_thread() is threading.main_thread():
        before = {number: signal.signal(number, stop) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        _say("listening", proxy.bind())
        if not settings.address.is_loopback:
            _say("not_loopback")
        proxy.run()
    except StartRefused:
        raise
    except Exception:
        caught.clear()
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if not caught:
        _say("internal")
        return 1
    return 128 + caught[0]
