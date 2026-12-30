"""The HTTP proxy: a relay in front of one MCP server that is reached over HTTP.

It relays, and `vetlayer.proxy.http_trail` records a copy of the messages: what is recorded and
where is written there. With a guard, `vetlayer.proxy.http_guard` decides about every POST before
anything of it goes to the server: what it forwards, refuses, asks and changes is written there. It
is not an MCP server, and without a guard no message changes what it relays.

- Where it connects is fixed at start. No path, header or environment variable of a proxy
  changes it. Redirects are relayed, never followed.
- Two places are relayed: the path of the upstream address, compared as the bytes that were
  sent, for GET, HEAD, OPTIONS, POST and DELETE in just these letters, and plain paths under
  `/.well-known/`, for the first three. Another method at the first is a 405 of the layer, and
  everything else a 404. Only a POST can have a body: a server that does not look at the method
  must not get a message that the layer did not see. With the guard on, a request whose query or
  cookies have a name of a message in them is refused too, whatever its method.
- Where two readers could disagree, the layer does not guess. A head with a bare LF or a folded
  line is refused, and so is a body framed in two ways. A connection ends after a body in
  chunks, and after an answer that did not wait for the body. After such an answer the layer
  reads on for up to 2 seconds and keeps nothing of it, so that the client gets the answer; one
  that still sends then can lose it.
- A request is read whole, up to a cap, and then sent once, on a connection of its own; it is
  never sent again. The answer goes on part by part as it arrives, as fast as the client reads.
- A header goes on as it came, with these exceptions. Those that belong to one connection are
  dropped, and a request whose `Connection` names any other is refused; `Accept-Encoding`
  becomes `identity`; the body is sent with `Content-Length`; `Host` changes only with
  `--rewrite-host`. Header names reach the server in small letters, and the reason phrase of an
  answer is the web server's.
- When the client leaves, the request to the server is canceled. A client that closes its
  sending side after the request counts as having left. An answer that breaks off
  breaks off for the client too; an HTTP/1.0 client can take that for the end of a body whose
  length it was not given.
- An answer that the server gives before it has read a large body, such as a 401 right after the
  head, can be lost: the client then gets a 502, or waits as long as the server does not read.
- At most 500 POSTs and 2,000 other requests are in flight, counted apart: from the head of a
  request to the end of its answer, or until the client has gone and the exchange with the server
  is closed. One that the layer answers itself counts too, unless it is refused for its `Host` or
  its origin. One more than that gets a 503 before its body is read: the server gets nothing of
  it, the guard decides nothing, and a confirmation token in it is not spent. A decision of the
  guard that has begun ends in its thread, also when the client has left: that can be after the
  place was given back, and nothing goes to the server then. Slow and idle connections are the
  work of what stands in front of the layer: a client that never ends its body keeps its place,
  and connections are not counted. When this process may open too few files for that many
  requests, a sentence says so at start.
- On a loopback address `Host` must be `localhost`, `127.0.0.1`, `[::1]`, the listen address or
  a name given with `--allow-host`, with any port or none. An address is compared as text: as it
  was given, and an IPv6 address in its short form too. That is looked at before anything else,
  for every path. It is against a web page whose own name was made to point at this machine: for
  the browser the page and the relay are then one origin, and its GET names none.
- On a loopback address a request that names an origin must name one of this machine or an
  allowed one. That is against web pages, which name theirs with every POST; a request without
  an origin is relayed. Nobody is asked who they are: on any address, who can reach the port
  can reach the server.

The recording sees a part after the client was sent it, and nothing waits for it, with the one
exception below. When the folder cannot be used, a sentence says so and the relay goes on without a
recording. With a guard, the recording is told what the guard decided before the layer answers or
goes on: a confirmed call is told before it reaches the server, and a client that leaves before the
decision leaves nothing. Whatever the recording does or fails to do, the client and the server get
the same bytes. The exception is a guard with `require_recording`: a call that it held or confirmed
waits until it is recorded, and is refused when it is not. No other request waits for the disk. Up
to 250 such calls wait at once, 50 of one caller, and each holds one of the 500 places for POSTs
meanwhile. One more is refused, on a disk that works too. See "When a guarded call has to be
recorded" in `vetlayer.proxy.http_trail`.

The answers of the relay itself are the fixed bodies of `ANSWERS` and `HOST_REFUSED`, and what it
prints are the fixed sentences of `DIAGNOSTICS`: never a header, a query, a body, an address or the
text of an exception. A sentence is left out when stderr is full and nobody reads it. A request that
still waits for the server's status line when the command ends gets a 500 of the web server, also
with fixed text.
"""

import asyncio
import contextlib
import ipaddress
import logging
import math
import re
import signal
import socket
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import unquote, urlsplit

import h11
import httpx2
import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from vetlayer.config import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_TOTAL_BYTES
from vetlayer.guard import GuardConfig
from vetlayer.proxy.http_guard import (
    Forward,
    Headers,
    HttpGuard,
    Listed,
    Listing,
    Reply,
    Verdict,
    _values,
    names_a_message,
)
from vetlayer.proxy.http_trail import (
    FREE_AGAIN,
    MIN_FREE,
    NO_KEEP,
    RETRY,
    Form,
    Trail,
    TrailLimits,
    Unrecorded,
)
from vetlayer.proxy.stdio import _stderr_waits, say
from vetlayer.record import Allowlist
from vetlayer.surface import _check_url

__all__ = [
    "ANSWERS",
    "DIAGNOSTICS",
    "HOST_REFUSED",
    "HttpProxy",
    "Limits",
    "Settings",
    "StartRefused",
    "read_settings",
    "relay_http",
]

MIB = 1024 * 1024
MAX_BODY_MB = 1024
OPEN_FILES = 10_240  # what the limit of open files is raised to; connections count too
SPARE_FILES = 100  # for what this process opens beside the requests and the recordings
FEW_RECORDINGS = 100  # may be open at once however few files and bytes there are
BUDGET_EACH = 8 * 1024  # bytes of the budget for each recording that may be open at once
MAX_HEAD = 64 * 1024  # of a request whose end is not there yet
MAX_WAITING = 64 * 1024  # what a client may send behind a request that runs
MAX_REFUSAL = MIB  # of the server's 401, 403 or 404 to the guard's question

_PREFIX = "vetlayer proxy: "

DIAGNOSTICS: Final = {
    "usage": _PREFIX
    + "give the server's address with --upstream-url and the address to listen on with "
    "--listen, each once; --dir and --max-body-mb may be given once, and --rewrite-host, "
    "--allow-origin, --allow-host, --require-guard and --allow-anonymous may be added; --stdio may "
    "not; nothing else is accepted.",
    "max_calls": _PREFIX + "[guard] in config.toml sets max_calls, which counts the calls of one "
    "session. Over HTTP no session is counted, so this limit would not hold: remove it.",
    "upstream_url": _PREFIX + "--upstream-url must be an http or https address with a host.",
    "upstream_url_parts": _PREFIX
    + "--upstream-url must not hold a user name, a password, a query or a fragment.",
    "upstream_url_path": _PREFIX + "the path of --upstream-url must not have a . or .. segment.",
    "listen": _PREFIX + "--listen must be an IP address and a port, with an IPv6 address in "
    "brackets; a host name is not accepted.",
    "allow_origin": _PREFIX + "--allow-origin must be http or https, a host and an optional "
    "port, with nothing after it.",
    "allow_host": _PREFIX + "--allow-host must be a host name or an IP address, without a scheme, "
    "a port, a path or a wildcard.",
    "max_body_mb": _PREFIX + f"--max-body-mb must be a whole number from 1 to {MAX_BODY_MB}.",
    "bind": _PREFIX + "the address given with --listen cannot be used.",
    "listening": _PREFIX + "listening on port {0}.",
    "not_loopback": _PREFIX
    + "this address is not loopback: who can reach this port can reach the server behind it.",
    "allow_host_unused": _PREFIX
    + "--allow-host does nothing here: the Host header is only checked on a loopback address.",
    "few_files": _PREFIX
    + "this process may open only {0} files, too few for all the requests it takes at once; when "
    "they run out, requests fail. Raise the hard limit of open files (ulimit -Hn).",
    "in_flight_full": _PREFIX
    + "too many requests are running at once; more of them get a 503 until some have ended. This "
    "is said at most once an hour.",
    "connection": _PREFIX + "a connection failed inside the relay; later ones are not reported.",
    # The first two are those of the stdio proxy.
    "recording_off": _PREFIX + "recording is off: the session directory cannot be used.",
    "salt_unusable": _PREFIX
    + "recording is off: the salt file in the session directory cannot be used.",
    "recordings_full": _PREFIX + "too many recordings are open; requests that need another one are "
    "not recorded until one can be closed.",
    "files_full": _PREFIX + "too many files are open; requests that need a new recording are not "
    "recorded until one can be opened.",
    "refused": _PREFIX
    + "{0} requests that the server refused with a 401 or 403 were not recorded.",
    "refused_one": _PREFIX
    + "1 request that the server refused with a 401 or 403 was not recorded.",
    "disk_low": _PREFIX + "recording has stopped: the disk of the session directory has less than "
    f"{MIN_FREE // MIB} MiB free. Requests are still relayed. Nothing is recorded until "
    f"{FREE_AGAIN // MIB} MiB are free.",
    "budget_spent": _PREFIX + "recording has stopped: the files in the sessions folder have "
    f"reached max_total_mb of config.toml, or {DEFAULT_MAX_TOTAL_BYTES // MIB} MiB where it is not "
    "set. Requests are still relayed. Nothing is recorded until there is room: VetLayer deletes "
    "no recording.",
    "write_failed": _PREFIX + "recording has stopped: a recording could not be written. Requests "
    f"are still relayed. Recording is tried again every {RETRY:.0f} seconds.",
    "guarded_not_listed": _PREFIX  # as over stdio
    + "at least one name in the guard's list is not in the server's tool list, so the tool you "
    "meant may not be guarded; check the names in config.toml.",
    "recording_on": _PREFIX + "recording has started again.",
    "not_recorded": _PREFIX + "a call of a guarded tool was refused, because it could not be "
    "recorded first, or too many calls were waiting for that, and [guard] in config.toml has "
    "require_recording. This is said at most once an hour.",
    "internal": _PREFIX + "the relay stopped because of an internal error.",
}

# With `require_recording`, the sentences of a stop say what is true for guarded calls.
_RELAYED = "Requests are still relayed."
STRICT: Final = {
    key: text.replace(
        _RELAYED,
        "Requests are still relayed, but calls of guarded tools are refused until they can be "
        "recorded again.",
    )
    for key, text in DIAGNOSTICS.items()
    if _RELAYED in text
}

# The whole body of each answer the layer makes itself.
ANSWERS: Final = {
    400: b"VetLayer could not relay this request.\n",
    403: b"VetLayer does not accept this origin.\n",
    404: b"VetLayer does not relay this path.\n",
    405: b"VetLayer does not relay this method.\n",
    413: b"VetLayer does not relay a body of this size.\n",
    502: b"VetLayer got no answer from the server.\n",
    503: b"VetLayer has too many requests at once to take this one now.\n",
    504: b"VetLayer got no answer from the server in time.\n",
}

# The body of a 403 for the name in `Host`.
HOST_REFUSED: Final = (
    b"VetLayer does not accept this Host header. "
    b"To allow another name, start VetLayer with --allow-host NAME.\n"
)

_LISTEN = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([0-9.]+)):([0-9]{1,5})")
_ORIGIN = re.compile(r"https?://(?:[A-Za-z0-9._~-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?")
# A name, whose last part is not a number, for that is an IPv4 address in some spelling; or an IP
# address, which is parsed too.
_NAME = re.compile(
    r"(?:[A-Za-z0-9_][A-Za-z0-9_-]*\.)*(?!(?:[0-9]+|0[Xx][0-9A-Fa-f]*)\.?$)"
    r"[A-Za-z0-9_][A-Za-z0-9_-]*\.?"
)
_IP = re.compile(r"\[([0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*)\]|([0-9A-Fa-f:.]+)")
_MEGABYTES = re.compile(r"[0-9]{1,4}")
_CLOSE = (b"connection", b"close")  # makes the web server end the connection after an answer
_WELL_KNOWN = b"/.well-known/"
_SEGMENT = re.compile(rb"[A-Za-z0-9._~-]+")
_LOOPBACK_ORIGIN = re.compile(rb"https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?")
_LOOPBACK_HOSTS = frozenset({b"localhost", b"127.0.0.1", b"[::1]"})
# A name without the dot at its end, or an address in brackets; then any port or none.
_HOST = re.compile(rb"(?:(\[[^\]]+\])|([^:]+?)\.?)(?::[0-9]{1,5})?")
_SESSION = b"mcp-session-id"
_READS = ("GET", "HEAD", "OPTIONS")
_METHODS = (*_READS, "POST", "DELETE")
# A line end without a CR, or a line that goes on with the one before it.
_ODD_LINE = re.compile(rb"(?<!\r)\n|\n[ \t]")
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
# What a server says of the very bytes of an answer.
_OF_THE_BODY = frozenset(
    {b"content-length", b"etag", b"digest", b"content-digest", b"repr-digest", b"content-md5"}
)
# `HTTP2-Settings` offers HTTP/2, which is not taken up.
_HOP_BY_HOP_REQUEST = _HOP_BY_HOP | {b"http2-settings"}
# Loggers of the libraries below: some lines hold a traceback, a header or an address.
_LOGGERS = ("uvicorn", "asyncio", "httpcore2", "httpx2")


class StartRefused(Exception):
    """The command does not start; `key` names the sentence of `DIAGNOSTICS` that says why."""

    def __init__(self, key: str) -> None:
        super().__init__(DIAGNOSTICS[key])
        self.key = key


@dataclass(frozen=True)
class Limits:
    """Bounds of the relay: bytes for the body of a request, counts for the requests in flight,
    seconds for the others."""

    body: int = 4 * MIB
    posts: int = 500  # in flight at once
    others: int = 2000  # requests of any other method in flight at once: most are open streams
    connect: float = 5.0  # to reach the server
    first_byte: float = 300.0  # from the start of the exchange to the server's status line
    shutdown: int = 2  # what an open stream gets after a signal
    discard: float = 2.0  # to read on after an answer that did not wait for the body
    quiet: float = 3600.0  # before `in_flight_full` or `not_recorded` is said again


@dataclass(frozen=True)
class Settings:
    """What the command line says, checked. `host` is what `--rewrite-host` sends, else None.
    `hosts` are the names, in small letters, that `Host` may have besides those that every loopback
    address takes: the listen address, when it is loopback, and what `--allow-host` gives. An
    IPv6 address is there as it was written and in its short form."""

    upstream: httpx2.URL
    host: bytes | None
    address: ipaddress.IPv4Address | ipaddress.IPv6Address
    port: int
    origins: frozenset[bytes]
    hosts: frozenset[bytes]
    limits: Limits = field(default_factory=Limits)


def read_settings(
    upstream_url: str,
    listen: str,
    *,
    rewrite_host: bool = False,
    allow_origin: Sequence[str] = (),
    allow_host: Sequence[str] = (),
    max_body_mb: str = "4",
) -> Settings:
    """Check the options of the command; raises only `StartRefused`, and looks up no name."""
    upstream, host = _read_upstream(upstream_url)
    address, port = _read_listen(listen)
    for origin in allow_origin:
        found = _ORIGIN.fullmatch(origin)
        if found is None or int(found[1] or 0) > 65535:
            raise StartRefused("allow_origin")
    hosts: set[bytes] = set()
    for name in allow_host:
        hosts |= _read_host(name)
    if address.is_loopback:
        hosts |= _written(listen.rpartition(":")[0].strip("[]"), address)
    if not _MEGABYTES.fullmatch(max_body_mb) or not 1 <= int(max_body_mb) <= MAX_BODY_MB:
        raise StartRefused("max_body_mb")
    return Settings(
        upstream=upstream,
        host=host if rewrite_host else None,
        address=address,
        port=port,
        origins=frozenset(origin.encode() for origin in allow_origin),
        hosts=frozenset(hosts),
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


def _read_host(text: str) -> set[bytes]:
    """A name or an IP address as a request names it: in small letters, and a name without the
    dot at its end."""
    if _NAME.fullmatch(text):
        return {text.lower().removesuffix(".").encode()}
    found = _IP.fullmatch(text)
    if found is None:
        raise StartRefused("allow_host")
    try:
        address = ipaddress.ip_address(found[1] or found[2])
    except ValueError:
        raise StartRefused("allow_host") from None
    return _written(found[1] or found[2], address)


def _written(text: str, address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> set[bytes]:
    """An IP address as the user wrote it and in its short form, which is what clients send; an
    IPv6 address gets its brackets. The two differ for an IPv6 address only."""
    names = {text.lower(), str(address)}
    return {(name if address.version == 4 else f"[{name}]").encode() for name in names}


_saying = threading.Lock()


def _say(key: str, *values: int, strict: bool = False) -> bool:
    """Say a sentence, or leave it out when stderr takes nothing now: the event loop and the
    recording's thread both say things, and neither may wait for somebody to read them. True when
    it was said. `strict` is for a guard with `require_recording`."""
    sentence = STRICT.get(key, DIAGNOSTICS[key]) if strict else DIAGNOSTICS[key]
    with _saying:  # so that no other thread fills stderr between the look and the write
        return not _stderr_waits() and say(sentence.format(*values))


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


def _own_headers(status: int, close: bool, body: bytes | None = None) -> Headers:
    length = len(ANSWERS[status] if body is None else body)
    headers = [(b"content-type", b"text/plain"), (b"content-length", b"%d" % length)]
    if status == 405:
        headers.append((b"allow", ", ".join(_METHODS).encode()))
    if status == 503:
        headers.append((b"retry-after", b"5"))
    return headers + ([_CLOSE] if close else [])


async def _answer(
    send: Any, status: int, *, body: bytes | None = None, close: bool = False, rest: Any = None
) -> None:
    """Send one of the layer's own answers, with `body` in place of the one for its status; with
    `close`, the connection ends after it. `rest` runs between the last byte of the answer and its
    end."""
    headers = _own_headers(status, close, body)
    body = ANSWERS[status] if body is None else body
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": True})
    if rest is not None:
        await rest()
    await send({"type": "http.response.body", "body": b"", "more_body": False})


async def _discard(receive: Any, seconds: float) -> None:
    """Read what is left of a body and keep nothing of it. A connection that is closed with
    bytes unread is reset, and a reset can take the answer from the client."""
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            while (await receive()).get("more_body", False):
                pass


class _Refused(Exception):
    """The layer answers a request itself, with `status`, and with `body` when it is not the one
    of `ANSWERS`."""

    def __init__(self, status: int, body: bytes | None = None) -> None:
        super().__init__()
        self.status = status
        self.body = body


def _named(headers: Headers) -> frozenset[bytes]:
    """What `Connection` names, in small letters."""
    named = b",".join(_values(headers, b"connection")).split(b",")
    return frozenset(name.strip().lower() for name in named) - {b""}


def _length(headers: Headers) -> int:
    """The `Content-Length`, which the web server has checked, or 0."""
    return max((int(length) for length in _values(headers, b"content-length")), default=0)


def _form(headers: Headers) -> Form | None:
    """How the messages in the body of an answer are read, None when it holds none."""
    types = _values(headers, b"content-type")
    media = {value.partition(b";")[0].strip().lower() for value in types}
    forms: dict[bytes, Form] = {b"application/json": "json", b"text/event-stream": "events"}
    return forms.get(media.pop()) if len(media) == 1 else None


class _Room:
    """The places of the requests of one kind that are in flight. All of it runs in the event
    loop, so nothing comes between a look and a step."""

    def __init__(self, most: int) -> None:
        self.most = most
        self.taken: set[object] = set()

    def take(self) -> object | None:
        """A place, or None when all are taken."""
        if len(self.taken) >= self.most:
            return None
        place = object()
        self.taken.add(place)
        return place

    def give_back(self, place: object | None) -> None:
        """A place that was given back is no longer there, so a second time does nothing."""
        self.taken.discard(place)


class _Relay:
    """The application the web server runs for each request; it gives header names in small
    letters, and the path before any decoding in `scope["raw_path"]`."""

    def __init__(
        self, settings: Settings, trail: Trail | None, guard: HttpGuard | None = None
    ) -> None:
        self.settings = settings
        self.trail = trail
        self.guard = guard
        self.limits = settings.limits
        self.posts = _Room(self.limits.posts)
        self.others = _Room(self.limits.others)
        self._told: dict[str, float] = {}  # when a sentence was said that can come often
        # Made once, because it reads the certificates; without TLS it is not used.
        self.tls = httpx2.create_ssl_context(verify=settings.upstream.scheme == "https")

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        refused = self._refusal(scope)
        room = self.posts if scope["method"] == "POST" else self.others
        place = None
        if refused is None or refused.status != 403:
            place = room.take()
            if place is None:
                refused = _Refused(503)
                self._say_at_times("in_flight_full")

        async def sending(message: Any) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                # The answer has ended, and the exchange with the server before it. The client's
                # next request can already be here, so this place is not kept for the clean-up.
                room.give_back(place)

        try:
            await self._run(scope, receive, sending, refused)
        finally:
            room.give_back(place)

    def _refusal(self, scope: Any) -> _Refused | None:
        """What the head of a request is refused for, if it is."""
        try:
            self._check(scope)
            if _length(scope["headers"]) > self.limits.body:
                raise _Refused(413)
        except _Refused as refused:
            return refused
        return None

    def _say_at_times(self, key: str) -> None:
        now = time.monotonic()
        if now - self._told.get(key, -math.inf) >= self.limits.quiet and _say(key):
            self._told[key] = now

    async def _run(self, scope: Any, receive: Any, send: Any, refused: _Refused | None) -> None:
        """Answer a request that is refused, or relay it. When this ends there is no exchange with
        the server and no answer to the client. One thing can go on after it and after the place
        was given back: a decision of the guard that has begun ends in its thread."""
        headers = scope["headers"]
        # The end of a body in chunks is a place where readers disagree, on line ends and on
        # trailers: nothing is read behind one.
        in_chunks = bool(_values(headers, b"transfer-encoding"))
        # A client that waits for a 100 has sent no body, and `receive` would ask for it.
        waits = any(b"100-continue" in value.lower() for value in _values(headers, b"expect"))
        body = None
        if refused is None:
            waits = False
            try:
                body = await self._read_body(receive)
            except _Refused as too_long:
                refused = too_long
        if refused is not None:
            close = refused.status in (400, 413, 503) or in_chunks or _length(headers) > 0
            discard = partial(_discard, receive, self.limits.discard)
            rest = discard if close and not waits else None
            await _answer(send, refused.status, body=refused.body, close=close, rest=rest)
            return
        if body is not None:
            # A body comes with a POST only, and the check has let none pass but to the server's
            # own path, so this is every message there is.
            guarded = self.guard is not None and scope["method"] == "POST"
            exchange = (self._guarded if guarded else self._exchange)(
                scope, body, send, close=in_chunks
            )
            await self._until_the_client_leaves(exchange, receive)

    # What is relayed

    def _check(self, scope: Any) -> None:
        headers = scope["headers"]
        in_chunks = bool(_values(headers, b"transfer-encoding"))
        on_loopback = self.settings.address.is_loopback
        if on_loopback and not all(map(self._is_ours, _values(headers, b"host"))):
            raise _Refused(403, HOST_REFUSED)
        at_upstream = scope["raw_path"] == self.settings.upstream.raw_path
        if not at_upstream and not self._reads_well_known(scope):
            raise _Refused(404)
        if scope["method"] not in _METHODS:
            raise _Refused(405)
        if on_loopback and not all(
            _LOOPBACK_ORIGIN.fullmatch(origin) or origin in self.settings.origins
            for origin in _values(headers, b"origin")
        ):
            raise _Refused(403)
        if (
            (in_chunks and not self._chunks_are_clear(scope))
            or not _named(headers) <= _HOP_BY_HOP_REQUEST | {b"close"}
            or not _values(headers, b"host")
            or (scope["method"] != "POST" and (in_chunks or _length(headers) > 0))
            or self._has_a_message_beside_a_body(scope)
        ):
            raise _Refused(400)

    def _is_ours(self, host: bytes) -> bool:
        """Whether the value of a `Host` header is a name of this machine or an allowed one, as
        one of them is written: another spelling of an address is another name."""
        found = _HOST.fullmatch(host)
        name = found and (found[1] or found[2]).lower()
        return name in _LOOPBACK_HOSTS or name in self.settings.hosts

    def _has_a_message_beside_a_body(self, scope: Any) -> bool:
        """Whether a request that comes without a body, and so not to the guard, could be read as
        a message by its query or cookies. For a POST the guard says so itself."""
        return (
            self.guard is not None
            and scope["method"] != "POST"
            and names_a_message(scope["query_string"], scope["headers"])
        )

    @staticmethod
    def _chunks_are_clear(scope: Any) -> bool:
        """Whether nothing else also says where a body in chunks ends. The web server has
        refused a coding that is not `chunked`, in any letters."""
        return (
            _values(scope["headers"], b"transfer-encoding") == [b"chunked"]
            and not _values(scope["headers"], b"content-length")
            and scope["http_version"] == "1.1"
        )

    @staticmethod
    def _reads_well_known(scope: Any) -> bool:
        """A server that does not look at the path takes a POST to any for a message, and one
        that tidies paths reads `/mcp` in `/.well-known/../mcp` and its many forms."""
        path = scope["raw_path"]
        return (
            scope["method"] in _READS
            and path.startswith(_WELL_KNOWN)
            and all(
                _SEGMENT.fullmatch(part) and part not in (b".", b"..")
                for part in path.removeprefix(_WELL_KNOWN).split(b"/")
            )
        )

    async def _read_body(self, receive: Any) -> bytes | None:
        """The whole body, or None when the client left before its end."""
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

    # What the guard decides

    async def _guarded(self, scope: Any, body: bytes, send: Any, *, close: bool) -> None:
        """Send on what the guard gives in place of the request, or answer what it says. Only a
        `Forward` reaches the server.

        The recording is told what the guard decided before the request goes on or the answer is
        sent, and never before the guard has decided: a client that leaves before that leaves
        nothing. What it is told of a confirmed call is the call as the client sent it.

        With `require_recording`, a call that was held or confirmed waits here until it is
        recorded. One that is not gets a refusal in place of what the guard decided."""
        noted = self._noted(scope, body, withheld=True)
        try:
            decided = await self.guard.decide(
                scope["headers"], body, partial(self._ask, scope), query=scope["query_string"]
            )
            told = decided.verdict
            waits = self.guard.require_recording and self._of(told)[0] in ("held", "confirmed")
            if waits and not await noted.on_record(told.word, accepted=told.accepted):
                self._say_at_times("not_recorded")
                decided = decided.unrecorded
            if type(decided) is Forward:
                if not waits:
                    accepted = told is not None and told.accepted
                    noted.decided(*self._of(told), accepted=accepted, call=decided.call)
                sent = {**scope, "headers": decided.headers}
                await self._exchange(
                    sent, decided.body, send, close=close, listing=decided.listing, noted=noted
                )
                return
            if told is not None and told.status is not None:
                noted.refused_by_server(told.status)
            elif told is not None:
                if not waits:
                    noted.decided(told.word, told.cause, accepted=told.accepted)
                noted.replied(decided.body)
            headers = decided.headers + ([_CLOSE] if close else [])
            await send(
                {"type": "http.response.start", "status": decided.status, "headers": headers}
            )
            await send({"type": "http.response.body", "body": decided.body, "more_body": False})
            noted.ended(whole=True)
        finally:
            noted.ended(whole=False)  # unless it has ended whole

    @staticmethod
    def _of(told: Verdict | None) -> tuple[str | None, str | None]:
        return (None, None) if told is None else (told.word, told.cause)

    async def _ask(self, scope: Any, headers: Headers, body: bytes) -> tuple[int, Reply]:
        """Send the guard's own question to the server the way every request goes there. Returns
        the server's status, and for a 401, 403 or 404 what the client can get."""
        async with httpx2.AsyncHTTPTransport(verify=self.tls) as transport:
            request = self._request({**scope, "headers": headers}, body)
            response = await transport.handle_async_request(request)
            status = response.status_code
            if status not in (401, 403, 404):
                return status, Reply(status, [], b"")
            told = bytearray()
            async for part in response.stream:
                told += part
                if len(told) > MAX_REFUSAL:
                    return status, Reply(502, _own_headers(502, False), ANSWERS[502])
            return status, Reply(status, self._answer_headers(response.headers.raw), bytes(told))

    # The exchange with the server

    def _request(self, scope: Any, body: bytes) -> httpx2.Request:
        query = scope["query_string"]
        return httpx2.Request(
            scope["method"],
            self.settings.upstream,
            headers=self._request_headers(scope["headers"], len(body)),
            stream=httpx2.ByteStream(body),
            extensions={
                "target": scope["raw_path"] + (b"?" + query if query else b""),
                "timeout": {"connect": self.limits.connect},
            },
        )

    def _request_headers(self, headers: Headers, length: int) -> Headers:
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
            elif name not in _HOP_BY_HOP_REQUEST:
                sent.append((name, value))
        return sent + [(name, value) for name, value in own.items() if name not in written]

    async def _exchange(
        self,
        scope: Any,
        body: bytes,
        send: Any,
        *,
        close: bool,
        listing: Listing | None = None,
        noted: Unrecorded | None = None,
    ) -> None:
        """Send the request and relay the answer. Returning in the middle of an answer makes the
        web server break off the connection. With `listing`, the answer is a tool list, which the
        guard reads first. `noted` is the exchange of a request that the guard has decided about;
        else it is made here."""
        started = False
        status = 502
        if noted is None:
            noted = self._noted(scope, body)
        try:
            # A transport, and so a connection, for this request alone: a server can close one
            # that is kept while a POST is on its way, and nobody can tell whether it ran.
            async with httpx2.AsyncHTTPTransport(verify=self.tls) as transport:
                async with asyncio.timeout(self.limits.first_byte):
                    response = await transport.handle_async_request(self._request(scope, body))
                if not 200 <= response.status_code <= 599:
                    raise _Refused(502)
                headers = self._answer_headers(response.headers.raw) + ([_CLOSE] if close else [])
                parts = aiter(response.stream)
                listed = None
                if listing is not None and (form := self._form_of_a_list(response)) is not None:
                    listed = await self.guard.read_list(listing, form, parts)
                    headers = self._list_headers(headers, listed)
                started = True
                await send(
                    {
                        "type": "http.response.start",
                        "status": response.status_code,
                        "headers": headers,
                    }
                )
                self._note_answer(noted, response)
                if listed is not None:
                    # The client gets its own, and the recording what the server said.
                    body = listed.given
                    await send({"type": "http.response.body", "body": body, "more_body": True})
                    noted.part(listed.sent)
                    self.guard.tell()
                    if listed.broken:
                        raise _Refused(502)
                async for part in parts:
                    await send({"type": "http.response.body", "body": part, "more_body": True})
                    noted.part(part)
                noted.ended(whole=True)
        except (TimeoutError, httpx2.TimeoutException):
            status = 504
        except Exception:
            pass
        else:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        finally:
            noted.ended(whole=False)  # unless it has ended whole
        if not started:
            await _answer(send, status, close=close)

    @staticmethod
    def _form_of_a_list(response: httpx2.Response) -> Form | None:
        """How the answer to a `tools/list` is read, None when it is not."""
        headers = response.headers.raw
        readable = 200 <= response.status_code <= 299 and not _values(headers, b"content-encoding")
        return _form(headers) if readable else None

    @staticmethod
    def _list_headers(headers: Headers, listed: Listed) -> Headers:
        """The headers of a list, which has another length and other digests when it changed."""
        if listed.given == listed.sent:
            return headers
        kept = [(name, value) for name, value in headers if name.lower() not in _OF_THE_BODY]
        return kept + ([(b"content-length", b"%d" % len(listed.given))] if listed.ended else [])

    # What the recording is told

    def _noted(self, scope: Any, body: bytes, *, withheld: bool = False) -> Unrecorded:
        """The exchange of a request, as far as it is recorded. With `withheld`, nothing of the
        request is handed over before the guard has decided."""
        if self.trail is None or scope["raw_path"] != self.settings.upstream.raw_path:
            return Unrecorded()
        headers = scope["headers"]
        return self.trail.exchange(
            scope["method"],
            body,
            session=self.trail.key(b"session", _values(headers, _SESSION)),
            caller=self.trail.key(b"caller", _values(headers, b"authorization")),
            withheld=withheld,
        )

    def _note_answer(self, noted: Unrecorded, response: httpx2.Response) -> None:
        if self.trail is None:
            return
        headers = response.headers.raw
        noted.answered(
            response.status_code,
            _form(headers),
            encoded=bool(_values(headers, b"content-encoding")),
            session=self.trail.key(b"session", _values(headers, _SESSION)),
        )

    @staticmethod
    def _answer_headers(headers: Headers) -> Headers:
        dropped = _HOP_BY_HOP | _named(headers)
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


class _Connection(h11.Connection):
    """h11, but no head reaches it in which two readers could find different lines: it takes a
    bare LF for a line end, and joins folded lines."""

    _judged = 0  # how much of a head that is not complete was looked at

    def next_event(self) -> Any:
        waiting = self.trailing_data[0]
        if self.their_state is h11.IDLE:
            end = waiting.find(b"\r\n\r\n", max(0, self._judged - 3))
            if _ODD_LINE.search(
                waiting, max(0, self._judged - 1), len(waiting) if end < 0 else end
            ):
                raise h11.RemoteProtocolError("a head that can be read in two ways")
            self._judged = len(waiting) if end < 0 else 0
        elif self.their_state is h11.MUST_CLOSE and waiting:
            return h11.PAUSED  # it follows the last request of the connection: never read
        return super().next_event()


class _Protocol(H11Protocol):
    """uvicorn's side of one connection, with the layer's own 400, and without its pause: it
    stops reading when a client sends more behind a request that runs, and then cannot see
    that the client leaves."""

    def __init__(self, *args: Any, **options: Any) -> None:
        super().__init__(*args, **options)
        self.conn = _Connection(h11.SERVER, self.config.h11_max_incomplete_event_size)

    def handle_events(self) -> None:
        super().handle_events()
        if self.conn.their_state in (h11.DONE, h11.MUST_CLOSE, h11.MIGHT_SWITCH_PROTOCOL):
            if len(self.conn.trailing_data[0]) > MAX_WAITING:
                self.transport.abort()
            else:
                self.flow.resume_reading()

    def send_400_response(self, msg: str) -> None:
        if self.conn.our_state in (h11.IDLE, h11.SEND_RESPONSE):
            for event in (
                h11.Response(
                    status_code=400, headers=_own_headers(400, close=True), reason=b"Bad Request"
                ),
                h11.Data(data=ANSWERS[400]),
                h11.EndOfMessage(),
            ):
                self.transport.write(self.conn.send(event))
        self.transport.close()


class _Server(uvicorn.Server):
    """uvicorn's server without its signal handlers, which end the process by the signal."""

    def capture_signals(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()


class HttpProxy:
    """The relay with its listening socket: `bind`, then `run`, which returns after `stop`.
    Without a `trail` nothing is recorded, and without a `guard` nothing is guarded."""

    def __init__(
        self, settings: Settings, trail: Trail | None = None, guard: HttpGuard | None = None
    ) -> None:
        self.settings = settings
        self.trail = trail
        self.guard = guard
        if trail is not None and guard is not None:
            trail.guarded(guard.config.token_param, guard.config.tools)
        self._told = False
        self._socket: socket.socket | None = None
        self._server = _Server(
            uvicorn.Config(
                _Relay(settings, trail, guard),
                http=_Protocol,
                ws="none",
                lifespan="off",
                access_log=False,
                server_header=False,
                date_header=False,
                proxy_headers=False,
                log_config=None,
                h11_max_incomplete_event_size=MAX_HEAD,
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
        """Relay until `stop`; a stream that is open then gets `Limits.shutdown` seconds, and
        after that the recordings are closed."""
        if self.trail is not None:
            self.trail.start()
        reason: Literal["close", "error"] = "error"
        try:
            with _silent_libraries():
                asyncio.run(self._serve())
            reason = "close"
        finally:
            if self.guard is not None:
                self.guard.close()
            if self.trail is not None:
                self.trail.close(reason)

    def stop(self) -> None:
        """End `run`; may be called from another thread or a signal handler. A guarded call that
        waits to be recorded is not sent any more."""
        if self.trail is not None:
            self.trail.ending = True
        self._server.should_exit = True

    async def _serve(self) -> None:
        asyncio.get_running_loop().set_exception_handler(self._loop_failed)
        await self._server.serve(sockets=[self._socket])

    def _loop_failed(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        # `context` can quote what a client sent, so nothing of it is told.
        if not self._told:
            self._told = True
            _say("connection")


def files_needed(limits: Limits) -> int:
    """The open files of all the requests that can be in flight, with two connections each, and
    of what runs beside them, with as few recordings as `recordings_at_once` ever gives. A
    connection without a request is not among them."""
    return 2 * (limits.posts + limits.others) + FEW_RECORDINGS + SPARE_FILES


def recordings_at_once(limits: Limits, files: int | None, budget: int | None) -> int:
    """How many recordings may be open where this process may open `files` and all recordings
    together may have `budget` bytes: as many as `TrailLimits` says, but they take no file that the
    requests need, for a request without one fails, and they do not spend a small budget by being
    open, for that stops the recording of everybody. `files` is None when there is no limit or
    nobody can tell, and `budget` when it is not set."""
    most = TrailLimits().recordings
    if files is not None:
        most = min(most, files - files_needed(limits) + FEW_RECORDINGS)
    if budget is not None:
        most = min(most, budget // BUDGET_EACH)
    return max(FEW_RECORDINGS, most)


def raise_the_file_limit() -> int | None:
    """Allow this process more open files, as far as the system lets it: many shells give 256,
    and each connection takes one, or two while it runs a request, and each recording one.
    Returns how many it may open now, or None when there is no limit or nobody can tell."""
    soft = None
    try:
        import resource  # not on every system the package is imported on

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        most = OPEN_FILES if hard == resource.RLIM_INFINITY else min(hard, OPEN_FILES)
        if soft != resource.RLIM_INFINITY and soft < most:
            resource.setrlimit(resource.RLIMIT_NOFILE, (most, hard))
            soft = most
        return None if soft == resource.RLIM_INFINITY else soft
    except Exception:
        return soft


def relay_http(
    settings: Settings,
    directory: Path,
    *,
    allowlist: Allowlist = NO_KEEP,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_total_bytes: int | None = None,
    guard: GuardConfig | None = None,
    allow_anonymous: bool = False,
    require_recording: bool = False,
) -> int:
    """Listen, relay and record under `directory` until SIGINT or SIGTERM; the exit code of the
    command. With `guard`, the relay is guarded, `allow_anonymous` counts all callers that
    nothing tells apart as one, and `require_recording` refuses a guarded call that cannot be
    recorded first.

    Raises `StartRefused` when the address cannot be bound; nothing is written then. A guard that
    cannot be made starts nothing."""
    try:
        guarded = (
            None
            if guard is None
            else HttpGuard(
                guard,
                say=_say,
                allow_anonymous=allow_anonymous,
                require_recording=require_recording,
            )
        )
    except Exception:
        _say("internal")
        return 1
    files = raise_the_file_limit()
    trail = Trail(
        directory,
        say=partial(_say, strict=require_recording),
        allowlist=allowlist,
        max_file_bytes=max_file_bytes,
        max_total_bytes=max_total_bytes,
        limits=TrailLimits(recordings=recordings_at_once(settings.limits, files, max_total_bytes)),
    )
    proxy = HttpProxy(settings, trail, guarded)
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
            if settings.hosts:
                _say("allow_host_unused")
        if files is not None and files < files_needed(settings.limits):
            _say("few_files", files)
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
