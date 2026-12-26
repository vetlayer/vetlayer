"""Connect to an MCP server, list its tools and normalize them into models."""

import json
import logging
import os
import re
import shlex
from collections.abc import AsyncGenerator, AsyncIterator, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, Literal
from urllib.parse import urlsplit

import anyio
import httpx2
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_PAGES = 100
MAX_TOOLS = 2000
MAX_READ_BYTES = 16 * 1024 * 1024
_MAX_ECHOED_PROGRAM = 200
# Program names and paths only: anything else (credentials in URLs, assignments, shell
# syntax) is never echoed back.
_ECHOABLE_PROGRAM = re.compile(r"(?:[A-Za-z]:)?[A-Za-z0-9_./\\~+ -]+")
_MAX_ECHOED_HOST = 200
# Ordinary hostnames, or the digits, colons and dots of a bracketed IPv6 literal. A host
# outside this set is never echoed.
_ECHOABLE_HOST = re.compile(r"[A-Za-z0-9.-]+")
_ECHOABLE_IPV6 = re.compile(r"[0-9A-Fa-f:.]+")
_HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+\-.^_`|~]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Tool(BaseModel):
    """One tool as a server advertises it. Accepts wire names and Python names."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    name: str
    title: str | None = None
    description: str = ""
    input_schema: dict[str, Any] = Field(alias="inputSchema")
    output_schema: dict[str, Any] | None = Field(default=None, alias="outputSchema")
    annotations: dict[str, Any] | None = None

    @field_validator("description", mode="before")
    @classmethod
    def _null_description_is_empty(cls, value: Any) -> Any:
        return "" if value is None else value


class Surface(BaseModel):
    """What a server exposes: identity, negotiated protocol version, and tools in order."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    server_name: str | None = None
    server_version: str | None = None
    protocol_version: str | None = None
    tools: list[Tool]


class SurfaceError(Exception):
    """The surface could not be read. The message is one line saying what to do next.

    `kind` is "auth" when the server refused the credentials (HTTP 401 or 403); "unreachable"
    when the connection failed (name lookup, refusal, TLS) or was reset before an answer came;
    "timeout" when no answer came in time, including a connect that took too long;
    "stalled" when the server had already answered some request of this read and then ran out
    of time or reset the connection (the message is the one "timeout" or "unreachable" gives);
    "compressed" when the server sent a compressed reply although none was asked for; and
    "error" for everything else.
    """

    def __init__(
        self,
        message: str,
        kind: Literal["auth", "unreachable", "timeout", "stalled", "compressed", "error"] = "error",
    ):
        super().__init__(message)
        self.kind = kind


def one_line(text: str, limit: int = 200) -> str:
    """Make server-supplied text safe to print: first line, printable characters, cut to `limit`.

    The result may be empty.
    """
    lines = text.splitlines()
    first = lines[0] if lines else ""
    return "".join(ch for ch in first if ch.isprintable()).strip()[:limit]


def split_command(command: str) -> list[str]:
    """The words of a `--stdio` command, split shell-style; unbalanced quotes are refused with a
    `SurfaceError`."""
    try:
        return shlex.split(command)
    except ValueError as exc:
        raise SurfaceError(
            "Could not parse the server command (unbalanced quotes); check it and try again."
        ) from exc


def parse_command(command: str) -> list[str]:
    """Split a `--stdio` command shell-style (no shell runs) into program and arguments.

    An empty command, a URL, and a command that starts with an assignment or an option are
    refused with a `SurfaceError`. Rejected words are deliberately not echoed: they may carry
    a credential.
    """
    argv = split_command(command)
    if not argv:
        raise SurfaceError("The server command is empty; pass the command that starts the server.")
    if "://" in argv[0]:
        raise SurfaceError(
            "The server command looks like a URL; --stdio takes the command that starts "
            "a stdio server. To read a server over HTTP, use --url."
        )
    if "=" in argv[0] or argv[0].startswith("-"):
        raise SurfaceError(
            "The server command must start with the program to run, not an assignment or "
            "an option; set variables in your environment first, then pass only the command."
        )
    return argv


async def read_stdio(command: str, *, timeout_s: float = 30.0) -> Surface:
    """Start `command` as an MCP server over stdio and return its tool surface.

    `command` is split shell-style; no shell runs. The server inherits the full
    environment and working directory of this process.
    """
    argv = parse_command(command)
    program = argv[0]

    params = StdioServerParameters(command=program, args=argv[1:], env=dict(os.environ))
    try:
        with _quiet_logging(), anyio.fail_after(timeout_s):
            # "auto" probes server/discover and falls back to initialize when the server
            # rejects it, so it reaches both current and older servers.
            async with Client(params, mode="auto") as client:
                surface = await _surface_of(client, show_names=True)
    except TimeoutError as exc:
        raise SurfaceError(
            f"No answer from {_program_label(program)} within {timeout_s:g}s; check that it "
            "speaks MCP over stdio, or raise the timeout."
        ) from exc
    except Exception as exc:
        if isinstance(exc, SurfaceError):
            raise
        for leaf in _leaf_exceptions(exc):
            if isinstance(leaf, SurfaceError):
                raise leaf from leaf.__cause__
        raise _describe_failure(exc, program) from exc
    return surface


def load_stdio(command: str, *, timeout_s: float = 30.0) -> Surface:
    """Synchronous wrapper around `read_stdio`."""
    return anyio.run(_read_stdio_kw, command, timeout_s)


_URL_MESSAGE = "The URL given to --url must start with http:// or https:// and name a host."


async def read_url(
    url: str,
    *,
    headers: Iterable[tuple[str, str]] = (),
    timeout_s: float = 30.0,
    max_read_bytes: int = MAX_READ_BYTES,
) -> Surface:
    """Connect to an MCP server over streamable HTTP and return its tool surface.

    `headers` are sent on every request, except that replies are always requested uncompressed;
    a repeated name is sent as given. All the HTTP response bodies of one read together may
    not carry more than `max_read_bytes` bytes; the read stops as soon as they do. Failures are
    `SurfaceError`s whose messages name at most the origin of `url`, never its userinfo,
    path or query, a header, or any text the server or the HTTP library produced.
    """
    _check_url(url)
    pairs = [_check_header(name, value) for name, value in headers]
    label = _url_label(url)
    tap = _ResponseGuard(max_read_bytes)
    try:
        with _quiet_logging(), anyio.fail_after(timeout_s):
            async with (
                httpx2.AsyncClient(
                    headers=pairs,
                    timeout=httpx2.Timeout(timeout_s),
                    event_hooks={"request": [tap.on_request], "response": [tap.on_response]},
                ) as http,
                Client(streamable_http_client(url, http_client=http), mode="auto") as client,
            ):
                return await _surface_of(client, quote_server=False, show_names=False)
    except TimeoutError:
        raise tap.failure(label) or SurfaceError(
            f"No answer from {label} within {timeout_s:g}s; check that it speaks MCP over "
            "streamable HTTP, or raise the timeout.",
            kind="stalled" if tap.answered else "timeout",
        ) from None
    except Exception as exc:
        failure = tap.failure(label)
        if failure is not None:
            raise failure from None
        # A SurfaceError is already clean text; its cause chain is not, so it is not kept.
        for leaf in _leaf_exceptions(exc):
            if isinstance(leaf, SurfaceError):
                raise SurfaceError(str(leaf), kind=leaf.kind) from None
        raise _describe_url_failure(exc, label, tap.status, tap.answered) from None


def load_url(
    url: str, *, headers: Iterable[tuple[str, str]] = (), timeout_s: float = 30.0
) -> Surface:
    """Synchronous wrapper around `read_url`."""
    return anyio.run(_read_url_kw, url, list(headers), timeout_s)


def parse_header(text: str) -> tuple[str, str]:
    """Split one `Name: value` string into a pair.

    The name must be an HTTP token; the value is stripped of surrounding spaces and tabs and
    may be empty. Messages never include the name or the value.
    """
    name, colon, value = text.partition(":")
    if not colon:
        raise SurfaceError(
            'A --header must look like "Name: value"; the text given has no colon. '
            "Check it and try again."
        ) from None
    return _check_header(name, value.strip(" \t"))


def load_file(path: str | os.PathLike[str]) -> Surface:
    """Read a saved tool surface from a JSON file.

    Accepts a bare `tools/list` result, a saved surface (the same plus server_name,
    server_version and protocol_version), or a full JSON-RPC response whose `result` holds
    the tools. Messages never include the path or any of the file's content.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise SurfaceError(
            "Could not find the file given to --file; check the path and try again."
        ) from exc
    except IsADirectoryError as exc:
        raise SurfaceError(
            "The path given to --file is a directory; pass a JSON file holding a tools/list result."
        ) from exc
    except UnicodeDecodeError as exc:
        raise SurfaceError(
            "The file given to --file is not UTF-8 text; save the tools/list result as UTF-8 JSON."
        ) from exc
    except json.JSONDecodeError as exc:
        raise SurfaceError(
            "The file given to --file is not valid JSON; save a tools/list result as JSON."
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise SurfaceError(
            "The file given to --file is too large or too deeply nested to read; "
            "save a plain tools/list result."
        ) from exc
    except OSError as exc:
        raise SurfaceError(
            "Could not read the file given to --file; check its permissions and try again."
        ) from exc

    if not isinstance(data, dict):
        raise SurfaceError(
            "The file given to --file must hold a JSON object with a `tools` list, "
            "such as a tools/list result."
        )
    if "tools" not in data and isinstance(data.get("result"), dict):
        data = data["result"]
    if "tools" not in data:
        raise SurfaceError(
            "The file given to --file has no `tools` list; save a tools/list result "
            '(`{"tools": [...]}`) and try again.'
        )
    try:
        return Surface.model_validate(data)
    except ValidationError as exc:
        raise SurfaceError(
            f"The file given to --file is not a valid tools/list result "
            f"({_locations(exc, (), show_names=True)}); "
            "check its tool definitions."
        ) from exc


def surface_json(surface: Surface) -> str:
    """The surface as one line of ASCII JSON, ending in a newline, that `load_file` reads back.

    Compact ASCII JSON is at most a small multiple of the bytes that were read, which the read
    limit already bounds; indenting would multiply the size of a deeply nested schema.
    A field that is not set is left out.
    """
    document: dict[str, Any] = {
        key: value
        for key in ("server_name", "server_version", "protocol_version")
        if (value := getattr(surface, key)) is not None
    }
    document["tools"] = [_tool_document(tool) for tool in surface.tools]
    return json.dumps(document, ensure_ascii=True, separators=(",", ":")) + "\n"


def _tool_document(tool: Tool) -> dict[str, Any]:
    document: dict[str, Any] = {"name": tool.name}
    if tool.title is not None:
        document["title"] = tool.title
    document["description"] = tool.description
    document["inputSchema"] = tool.input_schema
    if tool.output_schema is not None:
        document["outputSchema"] = tool.output_schema
    if tool.annotations is not None:
        document["annotations"] = tool.annotations
    return document


async def _read_stdio_kw(command: str, timeout_s: float) -> Surface:
    return await read_stdio(command, timeout_s=timeout_s)


async def _read_url_kw(url: str, headers: list[tuple[str, str]], timeout_s: float) -> Surface:
    return await read_url(url, headers=headers, timeout_s=timeout_s)


async def _surface_of(client: Client, *, quote_server: bool = True, show_names: bool) -> Surface:
    """The identity, negotiated protocol version and every tool of a connected client.

    `quote_server` lets a tools/list error message carry the server's own text, and
    `show_names` lets the location in an invalid-result message name a parameter.
    """
    server_info = client.server_info
    return Surface(
        server_name=server_info.name if server_info else None,
        server_version=server_info.version if server_info else None,
        protocol_version=client.protocol_version,
        tools=await _list_tools(client, quote_server=quote_server, show_names=show_names),
    )


async def _list_tools(client: Client, *, quote_server: bool = True, show_names: bool) -> list[Tool]:
    """List and validate every tool; failures here happen after a successful handshake."""
    try:
        raw_tools = await _list_all_tools(client)
        tools: list[Tool] = []
        for index, raw in enumerate(raw_tools):
            try:
                tools.append(Tool.model_validate(raw))
            except ValidationError as exc:
                raise _invalid_result(exc, ("tools", index), show_names=show_names) from exc
        return tools
    except MCPError as exc:
        detail = (
            f"error {exc.code}: {one_line(exc.message)}" if quote_server else f"error {exc.code}"
        )
        raise SurfaceError(
            f"The server completed the handshake but tools/list failed "
            f"({detail}); check the server's tools/list handler."
        ) from exc
    except ValidationError as exc:
        raise _invalid_result(exc, (), show_names=show_names) from exc


def _invalid_result(
    exc: ValidationError, prefix: tuple[str | int, ...], *, show_names: bool
) -> SurfaceError:
    """Name where a tools/list result is invalid, never what it contained."""
    return SurfaceError(
        "The server completed the handshake but its tools/list result is not valid "
        f"({_locations(exc, prefix, show_names=show_names)}); check the server's tool definitions."
    )


def _locations(exc: ValidationError, prefix: tuple[str | int, ...], *, show_names: bool) -> str:
    """Up to three `location: error type` pairs from a validation failure, without values.

    A location holds list indexes and field names from `_LOCATION_WORDS`. Every other part,
    including a dictionary key the server chose, is written as `*`, or with `show_names` as the
    key cleaned and cut (see `_format_loc`).
    """
    locations: list[str] = []
    for error in exc.errors(include_input=False, include_url=False):
        location = f"{_format_loc(prefix + tuple(error['loc']), show_names)}: {error['type']}"
        if location not in locations:
            locations.append(location)
    return "; ".join(locations[:3])


def _field_names(model: type[BaseModel]) -> set[str]:
    return {
        name for field, info in model.model_fields.items() for name in (field, info.alias) if name
    }


# The only text a location may echo: the wire and Python names of the fields of `Tool` and
# `Surface`, and the fixed field names of the SDK's tools/list result that a location can name.
_LOCATION_WORDS = frozenset(
    _field_names(Tool)
    | _field_names(Surface)
    | {"tools", "properties", "required", "result", "nextCursor", "type", "items", "enum"}
)


LOCATION_NAME_LIMIT = 60  # a name shown in a location is cut to this many characters


def _format_loc(loc: tuple[str | int, ...], show_names: bool = False) -> str:
    """A location such as `tools[0].inputSchema`, cut to 100 characters.

    An integer is a list index. A string in `_LOCATION_WORDS` is echoed. Any other string is
    written as `*`, so no text from the server appears however deeply nested; with `show_names`
    it is instead cleaned like any served string and cut to `LOCATION_NAME_LIMIT` characters,
    and still written as `*` when nothing is left.
    """
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            if part in _LOCATION_WORDS:
                word = part
            else:
                word = (one_line(part, LOCATION_NAME_LIMIT) or "*") if show_names else "*"
            text += f".{word}" if text else word
    return text[:100]


async def _list_all_tools(client: Client) -> list[dict[str, Any]]:
    """Follow `nextCursor` to the end, up to MAX_PAGES pages and MAX_TOOLS tools, as dicts.

    No page is requested once the running total has passed MAX_TOOLS.
    """
    tools: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        page = await client.list_tools(cursor=cursor, cache_mode="refresh")
        tools.extend(tool.model_dump(by_alias=True, exclude_none=True) for tool in page.tools)
        if len(tools) > MAX_TOOLS:
            raise SurfaceError(
                f"The server listed more than {MAX_TOOLS} tools; VetLayer reads at most "
                f"{MAX_TOOLS}."
            )
        cursor = page.next_cursor
        if cursor is None:
            return tools
    raise SurfaceError(
        f"The server kept returning more pages after {MAX_PAGES} pages of tools; "
        "check that it ends its tools/list pagination."
    )


def _program_label(word: str, *, capitalize: bool = False) -> str:
    """Name the program in backticks if it looks like a plain name or path, else describe it.

    This is the only way a message may mention the first word of the command.
    """
    if len(word) <= _MAX_ECHOED_PROGRAM and _ECHOABLE_PROGRAM.fullmatch(word):
        label = f"`{word}`"
    else:
        label = "the server command"
    return label[0].upper() + label[1:] if capitalize else label


def _check_url(url: str) -> None:
    """Reject anything but an http(s) URL with a host, before any connection is made."""
    try:
        if any(ch.isspace() or not ch.isprintable() for ch in url):
            raise ValueError
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise ValueError
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number in range
        httpx2.URL(url)
    except (ValueError, httpx2.InvalidURL):
        raise SurfaceError(_URL_MESSAGE) from None


def _check_header(name: str, value: str) -> tuple[str, str]:
    """Validate one header pair by the HTTP token and field-value rules."""
    if not _HEADER_NAME.fullmatch(name):
        raise SurfaceError(
            "A --header name must be made of letters, digits and the characters "
            "!#$%&'*+-.^_`|~ before the first colon; check it and try again."
        ) from None
    if _CONTROL.search(value):
        raise SurfaceError(
            "A --header value must not contain control characters such as a line break; "
            "check it and try again."
        ) from None
    return name, value


def _url_label(url: str, *, capitalize: bool = False) -> str:
    """Name the server by scheme, host and port if the host is ordinary, else describe it.

    Never userinfo, path, query or fragment. This is the only way a message may mention the
    server URL.
    """
    label = "the server URL"
    try:
        parts = urlsplit(url)
        scheme, host, port = parts.scheme.lower(), parts.hostname or "", parts.port
    except ValueError:
        scheme, host, port = "", "", None
    if scheme in ("http", "https") and 0 < len(host) <= _MAX_ECHOED_HOST:
        if _ECHOABLE_HOST.fullmatch(host):
            shown = host
        elif ":" in host and _ECHOABLE_IPV6.fullmatch(host):
            shown = f"[{host}]"
        else:
            shown = ""
        if shown:
            label = f"{scheme}://{shown}" + (f":{port}" if port is not None else "")
    return label[0].upper() + label[1:] if capitalize and label.startswith("the ") else label


def _start(label: str) -> str:
    """`label` ready to open a sentence."""
    return label[0].upper() + label[1:] if label.startswith("the ") else label


def _mib(size: int) -> str:
    return f"{size / (1024 * 1024):g} MiB"


class _CountedStream(httpx2.AsyncByteStream):
    """A response body that ends the read with an error once the read passes the guard's limit."""

    def __init__(self, stream: httpx2.AsyncByteStream, guard: "_ResponseGuard") -> None:
        self._stream = stream
        self._guard = guard

    @property
    def elapsed(self) -> Any:
        return getattr(self._stream, "elapsed", None)

    async def __aiter__(self) -> AsyncIterator[bytes]:
        stream = self._stream.__aiter__()
        try:
            async for chunk in stream:
                self._guard.received += len(chunk)
                if self._guard.received > self._guard.max_bytes:
                    self._guard.too_large = True
                    raise httpx2.ReadError("The read is larger than the limit.")
                yield chunk
        finally:
            if isinstance(stream, AsyncGenerator):
                await stream.aclose()

    async def aclose(self) -> None:
        await self._stream.aclose()


class _ResponseGuard:
    """Watches every HTTP exchange of one read.

    It remembers whether any response arrived at all, the status code of the answer to the
    last POST sent, as an integer, and none while that POST is unanswered; asks for
    uncompressed replies and refuses any other; and ends the read once the bodies of all its
    responses together pass `max_bytes`, by a declared length that exceeds what is left up
    front or by counting what arrives.
    """

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        self.status: int | None = None
        self.answered = False
        self.received = 0
        self.too_large = False
        self.compressed = False

    async def on_request(self, request: httpx2.Request) -> None:
        request.headers["Accept-Encoding"] = "identity"
        if request.method == "POST":
            self.status = None

    async def on_response(self, response: httpx2.Response) -> None:
        self.answered = True
        if response.request.method == "POST":
            self.status = response.status_code
        encoding = response.headers.get("content-encoding", "").strip().lower()
        if encoding not in ("", "identity"):
            self.compressed = True
            raise httpx2.ReadError("The response is compressed.")
        declared = response.headers.get("content-length", "").strip()
        if (
            declared.isascii()
            and declared.isdigit()
            and int(declared) > self.max_bytes - self.received
        ):
            self.too_large = True
            raise httpx2.ReadError("The read is larger than the limit.")
        response.stream = _CountedStream(response.stream, self)  # type: ignore[arg-type]

    def failure(self, label: str) -> SurfaceError | None:
        """The error this exchange calls for whatever else went wrong, or None."""
        if self.status in (401, 403):
            return _auth_error(label, self.status)
        if self.too_large:
            limit = _mib(self.max_bytes)
            return SurfaceError(
                f"{_start(label)} sent more than {limit} in all; VetLayer reads at most "
                f"{limit} from a server."
            )
        if self.compressed:
            return SurfaceError(
                f"{_start(label)} sent a compressed reply although VetLayer asks for none; "
                "VetLayer reads uncompressed replies only.",
                kind="compressed",
            )
        return None


def _auth_error(label: str, status: int) -> SurfaceError:
    return SurfaceError(
        f"{_start(label)} refused the request (HTTP {status}); pass credentials "
        'with --header "Name: value".',
        kind="auth",
    )


@contextmanager
def _quiet_logging() -> Iterator[None]:
    """Keep every library's log records away from the last-resort stderr handler.

    Records quote server-supplied text, redirect targets and response details. A null handler
    on the root logger gives each propagating logger a handler, whatever its name, so the
    last-resort handler never fires; handlers the application installed itself still see the
    records, and the root logger's handler list is as it was afterwards.
    """
    root = logging.getLogger()
    handler = logging.NullHandler()
    root.addHandler(handler)
    try:
        yield
    finally:
        root.removeHandler(handler)


def _describe_url_failure(
    exc: BaseException, label: str, status: int | None, answered: bool = False
) -> SurfaceError:
    """Map a failed connection or handshake to fixed text, by exception type and status code.

    The SDK reports an HTTP error as a JSON-RPC error whose code is a stand-in, so the status
    comes from the response itself. No text from `exc` is used.
    """
    leaves = _leaf_exceptions(exc)
    if any(isinstance(leaf, httpx2.TimeoutException) for leaf in leaves):
        return SurfaceError(
            f"No answer from {label}; check that it speaks MCP over streamable HTTP, "
            "or raise the timeout.",
            kind="stalled" if answered else "timeout",
        )
    if any(isinstance(leaf, httpx2.ConnectError) for leaf in leaves):
        return SurfaceError(
            f"Could not connect to {label}; check the URL and that the server is reachable.",
            kind="stalled" if answered else "unreachable",
        )
    if any(isinstance(leaf, httpx2.NetworkError) for leaf in leaves):
        return SurfaceError(
            f"The connection to {label} was reset before an answer came; "
            "check that the server is up and try again.",
            kind="stalled" if answered else "unreachable",
        )
    if any(isinstance(leaf, MCPError) for leaf in leaves) and status is not None:
        if 300 <= status < 400:
            return SurfaceError(
                f"{_start(label)} redirected to a different address; pass the server's "
                "final URL to --url."
            )
        if status in (401, 403):
            return _auth_error(label, status)
        if status >= 400:
            return SurfaceError(
                f"{_start(label)} answered HTTP {status}; check that the URL is the "
                "server's MCP endpoint."
            )
    return SurfaceError(
        f"{_start(label)} did not complete the MCP handshake; check that the URL is a "
        "streamable HTTP MCP endpoint."
    )


def _describe_failure(exc: BaseException, program: str) -> SurfaceError:
    leaves = _leaf_exceptions(exc)
    label = _program_label(program)
    if any(isinstance(leaf, FileNotFoundError) for leaf in leaves):
        return SurfaceError(f"Could not find {label}; check the spelling and that it is on PATH.")
    if any(isinstance(leaf, PermissionError) for leaf in leaves):
        return SurfaceError(
            f"{_program_label(program, capitalize=True)} is not executable; check its permissions."
        )
    if any(isinstance(leaf, OSError) for leaf in leaves):
        return SurfaceError(f"Could not start {label}; check that the command runs by hand.")
    return SurfaceError(
        f"{_program_label(program, capitalize=True)} did not complete the MCP handshake; run "
        "it by hand and check that it speaks MCP over stdio."
    )


def _leaf_exceptions(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for inner in exc.exceptions for leaf in _leaf_exceptions(inner)]
    return [exc]
