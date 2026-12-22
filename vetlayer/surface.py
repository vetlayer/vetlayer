"""Connect to an MCP server, list its tools and normalize them into models."""

import json
import os
import re
import shlex
from typing import Any

import anyio
from mcp import Client, StdioServerParameters
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

MAX_PAGES = 100
_MAX_ECHOED_PROGRAM = 200
# Program names and paths only: anything else (credentials in URLs, assignments, shell
# syntax) is never echoed back.
_ECHOABLE_PROGRAM = re.compile(r"(?:[A-Za-z]:)?[A-Za-z0-9_./\\~+ -]+")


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
    """The surface could not be read. The message is one line saying what to do next."""


def one_line(text: str, limit: int = 200) -> str:
    """Make server-supplied text safe to print: first line, printable characters, cut to `limit`.

    The result may be empty.
    """
    lines = text.splitlines()
    first = lines[0] if lines else ""
    return "".join(ch for ch in first if ch.isprintable()).strip()[:limit]


async def read_stdio(command: str, *, timeout_s: float = 30.0) -> Surface:
    """Start `command` as an MCP server over stdio and return its tool surface.

    `command` is split shell-style; no shell runs. The server inherits the full
    environment and working directory of this process.
    """
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise SurfaceError(
            "Could not parse the server command (unbalanced quotes); check it and try again."
        ) from exc
    if not argv:
        raise SurfaceError("The server command is empty; pass the command that starts the server.")
    # Rejected words are deliberately not echoed: they may carry a credential.
    if "://" in argv[0]:
        raise SurfaceError(
            "The server command looks like a URL; --stdio takes the command that starts "
            "a stdio server."
        )
    if "=" in argv[0] or argv[0].startswith("-"):
        raise SurfaceError(
            "The server command must start with the program to run, not an assignment or "
            "an option; set variables in your environment first, then pass only the command."
        )
    program = argv[0]

    params = StdioServerParameters(command=program, args=argv[1:], env=dict(os.environ))
    try:
        with anyio.fail_after(timeout_s):
            # "auto" probes server/discover and falls back to initialize when the server
            # rejects it, so it reaches both current and older servers.
            async with Client(params, mode="auto") as client:
                server_info = client.server_info
                protocol_version = client.protocol_version
                tools = await _list_tools(client)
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

    return Surface(
        server_name=server_info.name if server_info else None,
        server_version=server_info.version if server_info else None,
        protocol_version=protocol_version,
        tools=tools,
    )


def load_stdio(command: str, *, timeout_s: float = 30.0) -> Surface:
    """Synchronous wrapper around `read_stdio`."""
    return anyio.run(_read_stdio_kw, command, timeout_s)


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
            f"The file given to --file is not a valid tools/list result ({_locations(exc, ())}); "
            "check its tool definitions."
        ) from exc


async def _read_stdio_kw(command: str, timeout_s: float) -> Surface:
    return await read_stdio(command, timeout_s=timeout_s)


async def _list_tools(client: Client) -> list[Tool]:
    """List and validate every tool; failures here happen after a successful handshake."""
    try:
        raw_tools = await _list_all_tools(client)
        tools: list[Tool] = []
        for index, raw in enumerate(raw_tools):
            try:
                tools.append(Tool.model_validate(raw))
            except ValidationError as exc:
                raise _invalid_result(exc, ("tools", index)) from exc
        return tools
    except MCPError as exc:
        message = one_line(exc.message)
        raise SurfaceError(
            f"The server completed the handshake but tools/list failed "
            f"(error {exc.code}: {message}); check the server's tools/list handler."
        ) from exc
    except ValidationError as exc:
        raise _invalid_result(exc, ()) from exc


def _invalid_result(exc: ValidationError, prefix: tuple[str | int, ...]) -> SurfaceError:
    """Name where a tools/list result is invalid, never what it contained."""
    return SurfaceError(
        "The server completed the handshake but its tools/list result is not valid "
        f"({_locations(exc, prefix)}); check the server's tool definitions."
    )


def _locations(exc: ValidationError, prefix: tuple[str | int, ...]) -> str:
    """Up to three `location: error type` pairs from a validation failure, without values."""
    locations: list[str] = []
    for error in exc.errors(include_input=False, include_url=False):
        location = f"{_format_loc(prefix + tuple(error['loc']))}: {error['type']}"
        if location not in locations:
            locations.append(location)
    return "; ".join(locations[:3])


def _format_loc(loc: tuple[str | int, ...]) -> str:
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text[:100]


async def _list_all_tools(client: Client) -> list[dict[str, Any]]:
    """Follow `nextCursor` to the end, up to MAX_PAGES pages, as wire-shaped dicts."""
    tools: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        page = await client.list_tools(cursor=cursor, cache_mode="refresh")
        tools.extend(tool.model_dump(by_alias=True, exclude_none=True) for tool in page.tools)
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
