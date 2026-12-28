"""The HTTP proxy: stands in front of one MCP server reached over HTTP.

It relays nothing yet: every request is answered 404.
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
    404: b"VetLayer does not relay this path.\n",
}

_LISTEN = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([0-9.]+)):([0-9]{1,5})")
_ORIGIN = re.compile(r"https?://(?:[A-Za-z0-9._~-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?")
_MEGABYTES = re.compile(r"[0-9]{1,4}")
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


class _Relay:
    """The application the web server runs for each request."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            await _answer(send, 404)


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
