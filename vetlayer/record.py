"""The session recorder: one JSONL file per proxied MCP session.

The file may later leave the machine, so the recorder writes nothing a client or server chose
unless a door below keeps it. Every string a client or a server chose is "outside text". The
rule: outside text reaches the file only through one of these doors; everything else is
replaced by a marker that carries only a type and a size (`<redacted:N>` for a string of N
characters, `<redacted:number>`, `<redacted:bool>`, `<redacted:null>`, `<redacted:object:N>`,
`<redacted:array:N>`, `<redacted:key>` for a count of keys, `<redacted:other>` for a value that
is not JSON).

The doors:

1. `method`: kept only when it is a method name of the pinned `mcp` SDK, else `"other"`.
2. `id`: an integer with 0 <= id < 2**31 (never a bool) is written as it is; any other id is
   written `"#k"`, k counting the distinct such ids of the session in order of first
   appearance, and `"#?"` once 100,000 have been numbered. The written id is only what is
   written. Pairing uses the raw id: a response is read through a request's doors only when
   exactly one request with that id is outstanding from the other side and the recorder has
   tracked that id without a gap. An integer is its value, an integral finite float is that
   integer, a bool is its own kind, a string is its exact characters; any other id (null, a
   container, a non-finite float, one too large) is never tracked or paired. A request on an
   id that is outstanding makes it ambiguous until every request on it has been answered. At
   most 10,000 requests are tracked; a request beyond that is untracked (counted, never
   displaced). A response that is not paired is written with no method, tool, identity or
   allowlisted value, and no `tools` event: everything in it is a marker.
3. `tool`: kept only when the name is exactly one that a `tools/list` result of this session
   listed. A name passes the tool-list door only when it is clean: printable ASCII
   (U+0021..U+007E, with single spaces between such characters), at most 200 characters, no
   `<` or `>`, and `one_line` leaves it unchanged. A clean name is written exactly as listed.
   A tool entry that is not registered (an unclean name, a name that is not a string, an entry
   that is not a valid tool, an entry beyond the first 2000) is counted in the `tools` event's
   `unclean` field and never written by name; its calls are `"<unlisted>"`. Properties with an
   unclean name are counted per tool in `params_unclean`. The registry holds at most 2000
   tools: a tool listed after that is written in its `tools` event but is not registered, so
   its calls are `"<unlisted>"`. The `tools` event writes each tool's read/write class and its
   declared top-level property names, never descriptions; when it would not fit one line it
   gives up `params_unclean`, then the property lists, then the names (a size marker), and the
   tools stay registered.
4. Argument keys: a top-level key of a tool call's arguments is kept only when its exact
   characters are those of a clean property name the tool declared; it is written as declared.
   The other keys are counted under `<redacted:key>`.
5. Argument values, structured result values and the error message: markers, unless their
   path is on the `Allowlist`. An allowlisted path keeps a scalar found exactly there: a string
   of at most 256 characters, an integer within +-(2**53 - 1), a finite float, a boolean or
   null; a string that starts with `<redacted` or is `<unlisted>` is not kept, so a marker is
   always a marker. Objects are entered only along allowlisted paths (their other keys are
   counted, not written); an array is entered only on the way to a deeper allowlisted key,
   and a scalar that is an array element is never kept; an event is looked into at most 8
   levels deep and 200 nodes wide. `error.data` and the rest of a message have no door.
6. Identity and protocol: client name, client version, server name and server version are
   written when they have at most 64 characters of `[A-Za-z0-9 ._/+()-]` starting with a
   letter or digit, else as a marker. Each can therefore carry up to 64 characters of that
   alphabet chosen by the peer. They are written only from the client's `initialize` request
   and the server's answer to it. A protocol version is written when it is `YYYY-MM-DD` or a
   dotted number of at most three parts of at most four digits, else `"other"`. Capability
   names are written only from the SDK's fixed set.
7. Content block types: kept only from a fixed set; the length of the block is a number.
   `error.code`: an integer within +-100000 is kept; anything else is the marker of its type.
8. `args_hash`: the first 16 hex characters of an HMAC-SHA256 over the canonical JSON of the
   full arguments (sorted keys, compact, ASCII), keyed with the local salt. The salt is never
   written to a session file.

There is no door for headers, tokens, environment variables or the upstream command line: the
event model has no field for them and the public API has no parameter that accepts them.
Descriptions of tools are never written.
"""

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

import mcp.types as mcp_types
from pydantic import BaseModel

from vetlayer import __version__
from vetlayer.rules.words import tool_class
from vetlayer.surface import Tool, one_line

__all__ = ["KNOWN_CAPABILITIES", "KNOWN_METHODS", "Allowlist", "Recorder", "load_salt"]

FORMAT_VERSION = 1
TRANSPORTS = ("stdio", "http")
MIN_SALT_BYTES = 16
SALT_BYTES = 32
MAX_TOOLS = 2000
MAX_PARAMS = 50
MAX_NAME = 200
MAX_CONTENT_BLOCKS = 20
MAX_PENDING = 10_000
MAX_ID_BITS = 1024
MAX_ID_TEXT = 100_000
MAX_ID_NUMBERS = 100_000
MAX_BATCH = 1000
MAX_NODES = 200
MAX_DEPTH = 8
MAX_KEPT_STRING = 256
MAX_IDENTITY = 64
MAX_LINE_BYTES = 64 * 1024
HEADER_ALLOWANCE = 512  # room for the common keys of a line
TAIL_RESERVE = 512  # room kept for the truncated event and the closing event
_SHRINKABLE = ("args", "result", "tools", "params", "error")
SAFE_INTEGER = 2**53 - 1
MAX_ID = 2**31
MAX_ERROR_CODE = 100_000
UNLISTED = "<unlisted>"
KEY_MARKER = "<redacted:key>"
TOO_LARGE = "<redacted:too-large>"
CONTENT_TYPES = frozenset({"text", "image", "audio", "resource", "resource_link"})
_PRIVATE_DIRECTORY = 0o700
_PRIVATE_FILE = 0o600

_ARGS = "args"
_RESULT = "result"
_ERROR = "error"
_PATH_ROOTS = (_ARGS, _RESULT)
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/+()-]*")
_PROTOCOL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}")
_CLEAN_NAME = re.compile(r"[!-~]+(?: [!-~]+)*")
_SIDES = {"client": "server", "server": "client"}
_REASONS = ("close", "timeout", "error")


def _known_methods() -> frozenset[str]:
    """The `method` literal of every request and notification type in `mcp.types`."""
    names: set[str] = set()
    for type_name, candidate in vars(mcp_types).items():
        if not (type_name.endswith(("Request", "Notification")) and isinstance(candidate, type)):
            continue
        if not issubclass(candidate, BaseModel):
            continue
        field = candidate.model_fields.get("method")
        if field is None:
            continue
        names.update(arg for arg in get_args(field.annotation) if isinstance(arg, str))
    return frozenset(names)


def _known_capabilities() -> frozenset[str]:
    """The top-level capability names the SDK declares for clients and for servers."""
    names: set[str] = set()
    for model in (mcp_types.ClientCapabilities, mcp_types.ServerCapabilities):
        for name, field in model.model_fields.items():
            names.add(field.alias or name)
    return frozenset(names)


KNOWN_METHODS = _known_methods()
KNOWN_CAPABILITIES = _known_capabilities()


@dataclass(frozen=True)
class Allowlist:
    """Paths whose scalar values may be written: `(tool, ("args"|"result"|"error", key, ...))`.

    The tool is a tool name as listed in the session, or `"*"` for every tool.
    """

    entries: frozenset[tuple[str, tuple[str, ...]]] = frozenset()

    @classmethod
    def empty(cls) -> "Allowlist":
        return cls(frozenset())

    @classmethod
    def parse(cls, entries: Iterable[object]) -> "Allowlist":
        """Read entries of the form `<tool>:<dotted path>`, for example `*:args.status`.

        The entry is split on its LAST colon, so a tool name may contain dots and colons. The
        path must be `args.` or `result.` followed by keys, or exactly `error.message`; a key
        is never empty. A bad entry raises `ValueError` that names its position (from 0) and
        never repeats the entry.
        """
        parsed: set[tuple[str, tuple[str, ...]]] = set()
        for position, entry in enumerate(entries):
            parsed.add(_parse_entry(entry, position))
        return cls(frozenset(parsed))


def _parse_entry(entry: object, position: int) -> tuple[str, tuple[str, ...]]:
    refusal = ValueError(
        f"allowlist entry {position} is not of the form <tool>:args.<key>, "
        "<tool>:result.<key> or <tool>:error.message"
    )
    if not isinstance(entry, str):
        raise refusal
    tool, colon, dotted = entry.rpartition(":")
    if not colon or not tool:
        raise refusal
    path = tuple(dotted.split("."))
    if path == (_ERROR, "message"):
        return tool, path
    if len(path) < 2 or path[0] not in _PATH_ROOTS or not all(path[1:]):
        raise refusal
    return tool, path


def load_salt(directory: Path) -> bytes:
    """The secret salt in `<directory>/salt`: 32 random bytes, made with mode 0600 on first use.

    A salt file shorter than 16 bytes is refused with `ValueError`.
    """
    directory = Path(directory)
    _make_private_directory(directory)
    path = directory / "salt"
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _PRIVATE_FILE)
    except FileExistsError:
        salt = path.read_bytes()
    else:
        salt = secrets.token_bytes(SALT_BYTES)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(salt)
    if len(salt) < MIN_SALT_BYTES:
        raise ValueError("the salt file is too short; delete it to make a new one")
    return salt


def _make_private_directory(directory: Path) -> None:
    """Create `directory` (and missing parents) with the leaf at mode 0700 when it is new."""
    if directory.is_dir():
        return
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        directory.mkdir(mode=_PRIVATE_DIRECTORY)
    except FileExistsError:
        pass


def _marker(value: object) -> str:
    """The text that stands for `value`: its type, and its size when it has one."""
    if isinstance(value, str):
        return f"<redacted:{len(value)}>"
    if isinstance(value, bool):
        return "<redacted:bool>"
    if isinstance(value, int | float):
        return "<redacted:number>"
    if value is None:
        return "<redacted:null>"
    if isinstance(value, dict):
        return f"<redacted:object:{len(value)}>"
    if isinstance(value, list):
        return f"<redacted:array:{len(value)}>"
    return "<redacted:other>"


@dataclass(frozen=True)
class _View:
    """The allowlisted paths that apply to one tool, and every proper prefix of them."""

    exact: frozenset[tuple[str, ...]]
    prefixes: frozenset[tuple[str, ...]]
    reach: frozenset[tuple[str, ...]]


def _view_of(entries: frozenset[tuple[str, tuple[str, ...]]], tool: str | None) -> _View:
    exact = frozenset(path for name, path in entries if name == "*" or name == tool)
    prefixes = frozenset(path[:size] for path in exact for size in range(1, len(path)))
    return _View(exact, prefixes, exact | prefixes)


class _Walk:
    """Redacts the values of one event: at most MAX_NODES nodes, at most MAX_DEPTH deep.

    A node is visited once; a node that would pass either limit becomes its marker without
    being looked into. Objects are entered only along allowlisted paths and arrays are
    transparent on the way to a deeper allowlisted key, so an array element has the path of the
    array; a scalar that is an array element is never kept. Recursion is bounded by
    MAX_DEPTH.
    """

    def __init__(self, view: _View) -> None:
        self._view = view
        self._nodes = 0

    def arguments(self, value: object, declared: frozenset[str]) -> object:
        """The arguments of a tool call: only declared top-level keys are written.

        A key counts as declared when its exact characters are those of a clean property name
        the tool listed (see `_is_clean`).
        """
        self._nodes += 1
        if not isinstance(value, dict):
            return _marker(value)
        written: dict[str, object] = {}
        counted = 0
        for key, item in value.items():
            if isinstance(key, str) and len(key) <= MAX_NAME and key in declared:
                written[key] = self.value(item, (_ARGS, key), 1)
            else:
                counted += 1
        if counted:
            written[KEY_MARKER] = counted
        return written

    def value(
        self, value: object, path: tuple[str, ...], depth: int, in_array: bool = False
    ) -> object:
        if self._nodes >= MAX_NODES or depth > MAX_DEPTH:
            return _marker(value)
        self._nodes += 1
        if isinstance(value, dict):
            return self._object(value, path, depth)
        if isinstance(value, list):
            return self._array(value, path, depth)
        return self._scalar(value, path, in_array)

    def _object(self, value: dict[Any, Any], path: tuple[str, ...], depth: int) -> object:
        if path not in self._view.prefixes:
            return _marker(value)
        written: dict[str, object] = {}
        counted = 0
        for key, item in value.items():
            below = path + (key,) if isinstance(key, str) else None
            if below is not None and key != KEY_MARKER and below in self._view.reach:
                written[key] = self.value(item, below, depth + 1)
            else:
                counted += 1
        if counted:
            written[KEY_MARKER] = counted
        return written

    def _array(self, value: list[Any], path: tuple[str, ...], depth: int) -> object:
        if path not in self._view.prefixes:
            return _marker(value)
        written: list[object] = []
        for index, item in enumerate(value):
            if self._nodes >= MAX_NODES or depth + 1 > MAX_DEPTH:
                written.append(f"<redacted:array:{len(value) - index}>")
                break
            written.append(self.value(item, path, depth + 1, True))
        return written

    def _scalar(self, value: object, path: tuple[str, ...], in_array: bool) -> object:
        if in_array or path not in self._view.exact:
            return _marker(value)
        if isinstance(value, str):
            return value if _keepable_string(value) else _marker(value)
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, int):
            return value if abs(value) <= SAFE_INTEGER else _marker(value)
        if isinstance(value, float):
            return value if math.isfinite(value) else _marker(value)
        return _marker(value)


@dataclass(frozen=True)
class _Listed:
    """A tool as a `tools/list` result of this session listed it."""

    name: str
    declared: frozenset[str]


def _is_clean(name: object) -> bool:
    """True for a name the tool-list door passes.

    A clean name is printable ASCII (U+0021..U+007E, with single spaces between such
    characters), at most MAX_NAME characters, with no `<` or `>` (so it is never spelled like a
    marker), and `one_line` leaves it unchanged. The length is checked before anything else.
    """
    return (
        isinstance(name, str)
        and 0 < len(name) <= MAX_NAME
        and _CLEAN_NAME.fullmatch(name) is not None
        and "<" not in name
        and ">" not in name
        and one_line(name, MAX_NAME) == name
    )


def _keepable_string(value: str) -> bool:
    """A kept string is short and never starts like a marker, so a marker is always a marker."""
    return len(value) <= MAX_KEPT_STRING and not value.startswith("<redacted") and value != UNLISTED


def _identity(value: object) -> object:
    """A client or server name or version: kept only when short and plain."""
    if (
        isinstance(value, str)
        and len(value) <= MAX_IDENTITY
        and _IDENTITY.fullmatch(value) is not None
    ):
        return value
    return _marker(value)


def _protocol(value: object) -> str:
    if isinstance(value, str) and len(value) <= MAX_IDENTITY and _PROTOCOL.fullmatch(value):
        return value
    return "other"


def _method(value: object) -> str:
    return value if isinstance(value, str) and value in KNOWN_METHODS else "other"


def _error_code(value: object) -> object:
    """A JSON-RPC error code: an integer in +-MAX_ERROR_CODE, else the marker of its type."""
    plain = isinstance(value, int) and not isinstance(value, bool)
    return value if plain and abs(value) <= MAX_ERROR_CODE else _marker(value)


def _encoded_size(member: object) -> int | None:
    """The length in UTF-8 bytes of `member` as compact JSON; None when it cannot be made."""
    try:
        text = json.dumps(member, separators=(",", ":"), ensure_ascii=False)
        return len(text.encode("utf-8", "surrogatepass"))
    except (ValueError, TypeError, RecursionError):
        return None


def _declared_properties(schema: object) -> tuple[list[str], int]:
    """The clean top-level property names of an input schema (at most MAX_PARAMS), and how many
    names were left out for not being clean."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    declared: list[str] = []
    unclean = 0
    if isinstance(properties, dict):
        for raw in properties:
            if not _is_clean(raw):
                unclean += 1
            elif raw not in declared and len(declared) < MAX_PARAMS:
                declared.append(raw)
    return declared, unclean


def _content_summary(result: dict[Any, Any]) -> tuple[list[dict[str, object]], int]:
    content = result.get("content")
    blocks = content if isinstance(content, list) else []
    summary: list[dict[str, object]] = []
    for block in blocks[:MAX_CONTENT_BLOCKS]:
        kind = block.get("type") if isinstance(block, dict) else None
        text = block.get("text") if isinstance(block, dict) else None
        data = block.get("data") if isinstance(block, dict) else None
        length = len(text) if isinstance(text, str) else len(data) if isinstance(data, str) else 0
        summary.append(
            {
                "type": kind if isinstance(kind, str) and kind in CONTENT_TYPES else "other",
                "len": length,
            }
        )
    return summary, max(0, len(blocks) - MAX_CONTENT_BLOCKS)


def _fit_tools(
    tools: list[dict[str, object]],
    params: dict[str, list[str]],
    params_unclean: dict[str, int],
    unclean: int,
) -> dict[str, object]:
    """The fields of a `tools` event that fit one line, shrunk in steps.

    The steps are: the per-tool counts of unclean properties go; then the property lists; then
    the tool names, which become a size marker. The tools stay registered whatever is written.
    """
    tail: dict[str, object] = {"unclean": unclean} if unclean else {}
    candidates: list[dict[str, object]] = [
        {
            "tools": tools,
            "params": params,
            **tail,
            **({"params_unclean": params_unclean} if params_unclean else {}),
        },
        {"tools": tools, "params": params, **tail},
        {"tools": tools, "params": TOO_LARGE, **tail},
        {"tools": _marker(tools), "params": TOO_LARGE, **tail},
    ]
    budget = MAX_LINE_BYTES - HEADER_ALLOWANCE
    for fields in candidates[:-1]:
        if len(json.dumps(fields, ensure_ascii=True, separators=(",", ":"))) <= budget:
            return fields
    return candidates[-1]


def _ulid(milliseconds: int) -> str:
    """A ULID: 48 bits of time, 80 random bits, as 26 Crockford base32 characters."""
    value = ((milliseconds & (2**48 - 1)) << 80) | secrets.randbits(80)
    return "".join(_CROCKFORD[(value >> shift) & 31] for shift in range(125, -1, -5))


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime) -> str:
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


_NO_ALLOWLIST = Allowlist.empty()
_NO_VIEW = _View(frozenset(), frozenset(), frozenset())


@dataclass
class _Pending:
    method: str
    started: float | None
    call: bool = False
    tool: str | None = None
    ambiguous: bool = False
    outstanding: int = 1


def _pair_key(raw: object) -> bytes | None:
    """The fixed-size key under which requests and responses with the same raw id meet.

    An integer is its value, an integral finite float is that integer (a JavaScript peer reads
    `1.0` as `1`), a bool is its own kind, a string is its exact characters. Anything else, and
    an id too large to key within a bound, has no key: it is never tracked or paired.
    """
    if isinstance(raw, bool):
        text = f"b:{raw}"
    elif isinstance(raw, int):
        if raw.bit_length() > MAX_ID_BITS:
            return None
        text = f"n:{raw}"
    elif isinstance(raw, float):
        if not math.isfinite(raw):
            return None
        if raw.is_integer():
            if int(raw).bit_length() > MAX_ID_BITS:
                return None
            text = f"n:{int(raw)}"
        else:
            text = f"f:{raw!r}"
    elif isinstance(raw, str):
        if len(raw) > MAX_ID_TEXT:
            return None
        text = f"s:{raw}"
    else:
        return None
    return hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()


class Recorder:
    """Writes one session as JSONL under `<directory>/sessions/<session_id>.jsonl`.

    `message` takes each JSON-RPC message as it is relayed, in either direction, and never
    raises. Only the doors in the module docstring let outside text through. A kept string is
    written with `ensure_ascii`, so the file is ASCII and a lone surrogate is written as a
    `\\ud800`-style escape: it neither crashes the writer nor is replaced, and it round-trips.

    The constructor raises `ValueError` only for a caller error: a salt shorter than 16 bytes,
    or a `transport` other than "stdio" and "http". An unusable directory of any kind never
    raises; the recorder then only counts dropped events. After a failed write the next line
    starts on a new line, so a torn line stands alone (a blank line is possible). There is no
    parameter for headers, URLs, environment variables or a command line.
    """

    def __init__(
        self,
        directory: Path,
        *,
        salt: bytes,
        allowlist: Allowlist = _NO_ALLOWLIST,
        clock: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        max_file_bytes: int = 64 * 1024 * 1024,
        transport: Literal["stdio", "http"] = "stdio",
    ) -> None:
        if not isinstance(salt, bytes) or len(salt) < MIN_SALT_BYTES:
            raise ValueError(f"the salt must be at least {MIN_SALT_BYTES} bytes")
        if not isinstance(transport, str) or transport not in TRANSPORTS:
            raise ValueError("the transport must be 'stdio' or 'http'")
        self._salt = salt
        self._allowlist = allowlist
        self._clock = clock
        self._monotonic = monotonic
        self._max_file_bytes = max_file_bytes
        self._views: dict[str | None, _View] = {}
        self._tools: dict[str, _Listed] = {}
        self._pending: dict[tuple[str, bytes], _Pending] = {}
        self._lost: dict[tuple[str, bytes], int] = {}
        self._pairing_off = False
        self._untracked = 0
        self._id_numbers: dict[bytes, int] = {}
        self._seq = 0
        self._written = 0
        self._requests = 0
        self._responses = 0
        self._dropped = 0
        self._closed = False
        self._last_stamp = ""
        self._next_stamp: str | None = ""
        self._failed = False
        self._truncated = False
        self._torn = False
        self._file: Any = None
        directory = Path(directory)
        self.session_id = "s_" + _ulid(self._milliseconds())
        self.path = directory / "sessions" / f"{self.session_id}.jsonl"
        try:
            self._open(directory)
        except (OSError, ValueError):
            self._failed = True
        self._write(
            "session_start",
            {"v": FORMAT_VERSION, "vetlayer": __version__, "transport": transport},
        )

    @property
    def untracked(self) -> int:
        """How many requests were not tracked for pairing because the limit was reached."""
        return self._untracked

    @property
    def dropped(self) -> int:
        """How many events were not written."""
        return self._dropped

    def _milliseconds(self) -> int:
        try:
            return int(self._clock().timestamp() * 1000)
        except Exception:
            return int(time.time() * 1000)

    def _open(self, directory: Path) -> None:
        """Create the directories and the session file; raise OSError when that is not possible."""
        sessions = directory / "sessions"
        _make_private_directory(directory)
        _make_private_directory(sessions)
        for _ in range(8):
            try:
                descriptor = os.open(
                    self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, _PRIVATE_FILE
                )
            except FileExistsError:
                self.session_id = "s_" + _ulid(self._milliseconds())
                self.path = sessions / f"{self.session_id}.jsonl"
                continue
            try:
                self._file = os.fdopen(descriptor, "ab", buffering=0)
            except BaseException:
                os.close(descriptor)
                raise
            return
        raise FileExistsError("could not find an unused session id")

    # Writing

    def _line(self, kind: str, fields: dict[str, object]) -> bytes:
        try:
            stamp: str | None = max(_stamp(self._clock()), self._last_stamp)
        except Exception:
            stamp = None
        self._next_stamp = stamp
        event: dict[str, object] = {
            "t": stamp,
            "session": self.session_id,
            "seq": self._seq,
            "kind": kind,
            **fields,
        }
        line = json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n"
        return line.encode("ascii")

    def _emit(self, data: bytes) -> None:
        """Write one whole line; any error marks the file as failed and is raised.

        After an error the file may end in half a line, so the next line starts on a new one.
        """
        if self._torn:
            data = b"\n" + data
        try:
            if self._file is None:
                raise OSError("no session file")
            view = memoryview(data)
            while view:
                count = self._file.write(view)
                if not count:
                    raise OSError("short write")
                view = view[count:]
        except Exception:
            self._failed = True
            self._torn = True
            raise
        self._torn = False
        self._seq += 1
        self._written += len(data)
        if self._next_stamp is not None:
            self._last_stamp = self._next_stamp

    def _write(self, kind: str, fields: dict[str, object], *, final: bool = False) -> None:
        """Write one event, or count it as dropped; never raises.

        After the first failed write, or once the file is full, events are only counted. The
        closing event (`final`) is always tried once.
        """
        if not final and (self._failed or self._truncated):
            self._dropped += 1
            return
        try:
            data = self._line(kind, fields)
            if len(data) > MAX_LINE_BYTES:
                shrunk = {k: TOO_LARGE if k in _SHRINKABLE else v for k, v in fields.items()}
                data = self._line(kind, shrunk)
                if len(data) > MAX_LINE_BYTES:
                    self._dropped += 1
                    return
            if not final and self._written + len(data) + TAIL_RESERVE > self._max_file_bytes:
                self._truncated = True
                self._dropped += 1
                data = self._line("truncated", {})
            self._emit(data)
        except Exception:
            self._dropped += 1

    # Entry points

    def message(self, sender: Literal["client", "server"], message: object) -> None:
        """Record one parsed JSON-RPC message, or each item of a batch. Never raises."""
        try:
            if self._closed:
                self._dropped += 1
                return
            items = message if isinstance(message, list) and message else [message]
            for item in items[:MAX_BATCH]:
                try:
                    self._handle(sender, item)
                except Exception:
                    self._dropped += 1
            self._dropped += max(0, len(items) - MAX_BATCH)
        except Exception:
            self._dropped += 1

    def close(self, reason: Literal["close", "timeout", "error"] = "close") -> None:
        """Write the closing event and release the file. Never raises; later calls do nothing."""
        if self._closed:
            return
        self._closed = True
        try:
            self._write(
                "session_end",
                {
                    "reason": reason if reason in _REASONS else "error",
                    "requests": self._requests,
                    "responses": self._responses,
                    "dropped": self._dropped,
                    "untracked": self._untracked,
                },
                final=True,
            )
        except Exception:
            self._dropped += 1
        try:
            if self._file is not None:
                self._file.close()
        except Exception:
            pass

    # Classifying a message

    def _handle(self, sender: object, message: object) -> None:
        side = sender if sender in _SIDES else "other"
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self._write("other", {"from": side})
        elif "method" in message:
            if not isinstance(message["method"], str):
                self._write("other", {"from": side})
            elif "id" in message:
                self._request(side, message)
            else:
                self._write("notification", {"from": side, "method": _method(message["method"])})
        elif "id" in message and ("result" in message or "error" in message):
            self._response(side, message)
        else:
            self._write("other", {"from": side})

    def _view(self, tool: str | None) -> _View:
        view = self._views.get(tool)
        if view is None:
            view = self._views[tool] = _view_of(self._allowlist.entries, tool)
        return view

    def _listed(self, name: object) -> _Listed | None:
        """The tool of this session whose name is exactly `name`, if one was listed."""
        if isinstance(name, str) and len(name) <= MAX_NAME:
            return self._tools.get(name)
        return None

    def _tick(self) -> float | None:
        try:
            return float(self._monotonic())
        except Exception:
            return None

    def _elapsed_ms(self, pending: _Pending | None) -> int | None:
        now = self._tick()
        if pending is None or pending.started is None or now is None:
            return None
        return max(0, round((now - pending.started) * 1000))

    def _door_id(self, value: object) -> object:
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < MAX_ID:
            return value
        try:
            canonical = json.dumps(value, sort_keys=True, ensure_ascii=True)
        except (ValueError, TypeError, RecursionError):
            return "#?"
        digest = hashlib.blake2b(canonical.encode("ascii"), digest_size=16).digest()
        number = self._id_numbers.get(digest)
        if number is None:
            if len(self._id_numbers) >= MAX_ID_NUMBERS:
                return "#?"
            number = self._id_numbers[digest] = len(self._id_numbers)
        return f"#{number}"

    def _args_hash(self, arguments: object) -> str | None:
        try:
            canonical = json.dumps(
                arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            )
        except (ValueError, TypeError, RecursionError):
            return None
        return hmac.new(self._salt, canonical.encode("ascii"), hashlib.sha256).hexdigest()[:16]

    # Requests

    def _request(self, side: str, message: dict[Any, Any]) -> None:
        self._requests += 1
        method = _method(message["method"])
        request_id = self._door_id(message["id"])
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        event: dict[str, object] = {"from": side, "method": method, "id": request_id}
        pending = _Pending(method, self._tick())
        if side == "client" and method == "tools/call":
            listed = self._listed(params.get("name"))
            tool = listed.name if listed is not None else None
            arguments = params.get("arguments", {})
            event["tool"] = tool if tool is not None else UNLISTED
            declared = listed.declared if listed is not None else frozenset()
            event["args"] = _Walk(self._view(tool)).arguments(arguments, declared)
            digest = self._args_hash(arguments)
            if digest is not None:
                event["args_hash"] = digest
            pending.call = True
            pending.tool = tool
        elif side == "client" and method == "initialize":
            info = params.get("clientInfo")
            info = info if isinstance(info, dict) else {}
            event["client"] = {
                "name": _identity(info.get("name")),
                "version": _identity(info.get("version")),
            }
            event["protocol"] = _protocol(params.get("protocolVersion"))
            capabilities = params.get("capabilities")
            names = list(capabilities) if isinstance(capabilities, dict) else []
            known = sorted(n for n in names if isinstance(n, str) and n in KNOWN_CAPABILITIES)
            event["capabilities"] = known
            if len(names) > len(known):
                event["capabilities_other"] = len(names) - len(known)
        self._track(side, message["id"], pending)
        self._write("request", event)

    def _track(self, side: str, raw_id: object, pending: _Pending) -> None:
        """Remember an outstanding request so its response can be paired; see `_pair`."""
        digest = _pair_key(raw_id)
        if side not in _SIDES or digest is None:
            return
        key = (side, digest)
        entry = self._pending.get(key)
        if entry is not None:
            entry.outstanding += 1
            entry.ambiguous = True
        elif key in self._lost:
            self._lost[key] += 1
            self._untracked += 1
        elif len(self._pending) < MAX_PENDING and not self._pairing_off:
            self._pending[key] = pending
        elif len(self._lost) < MAX_PENDING:
            self._lost[key] = 1
            self._untracked += 1
        else:
            self._pairing_off = True
            self._untracked += 1

    def _pair(self, requester: str | None, raw_id: object) -> _Pending | None:
        """The request that a response answers: only when exactly one with that id was
        outstanding and the id was tracked without a gap. Otherwise None."""
        digest = _pair_key(raw_id)
        if requester is None or digest is None:
            return None
        key = (requester, digest)
        entry = self._pending.get(key)
        if entry is None:
            lost = self._lost.get(key)
            if lost is not None:
                if lost <= 1:
                    del self._lost[key]
                else:
                    self._lost[key] = lost - 1
            return None
        entry.outstanding -= 1
        if entry.outstanding <= 0:
            del self._pending[key]
        return None if entry.ambiguous else entry

    # Responses

    def _response(self, side: str, message: dict[Any, Any]) -> None:
        self._responses += 1
        response_id = self._door_id(message["id"])
        requester = _SIDES.get(side)
        pending = self._pair(requester, message["id"])
        error = message.get("error")
        result = message.get("result")
        call = pending is not None and pending.call
        tool = pending.tool if pending is not None else None
        failed_result = call and isinstance(result, dict) and result.get("isError") is True
        ok = error is None and not failed_result
        event: dict[str, object] = {"from": side, "id": response_id}
        if pending is not None:
            event["method"] = pending.method
        if call:
            event["tool"] = tool if tool is not None else UNLISTED
        event["ok"] = ok
        event["bytes"] = _encoded_size(error if error is not None else result)
        elapsed = self._elapsed_ms(pending)
        if elapsed is not None:
            event["ms"] = elapsed
        walk = _Walk(self._view(tool) if pending is not None else _NO_VIEW)
        if not ok:
            event["error"] = self._error_event(walk, error)
        if call and isinstance(result, dict):
            event["content"], more = _content_summary(result)
            if more:
                event["content_more"] = more
            structured = result.get("structuredContent")
            if isinstance(structured, dict):
                event["result"] = walk.value(structured, (_RESULT,), 0)
        if pending is not None and pending.method == "initialize" and side == "server":
            info = result.get("serverInfo") if isinstance(result, dict) else None
            info = info if isinstance(info, dict) else {}
            event["server"] = {
                "name": _identity(info.get("name")),
                "version": _identity(info.get("version")),
            }
            event["protocol"] = _protocol(
                result.get("protocolVersion") if isinstance(result, dict) else None
            )
        self._write("response", event)
        if pending is not None and pending.method == "tools/list" and side == "server" and ok:
            self._tools_event(result)

    @staticmethod
    def _error_event(walk: _Walk, error: object) -> dict[str, object]:
        if isinstance(error, dict):
            message = walk.value(error.get("message"), (_ERROR, "message"), 0)
            return {"code": _error_code(error.get("code")), "message": message}
        return {"code": None, "message": _marker(error)}

    # Tool lists

    def _tools_event(self, result: object) -> None:
        listed = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(listed, list):
            return
        tools: list[dict[str, object]] = []
        params: dict[str, list[str]] = {}
        params_unclean: dict[str, int] = {}
        unclean = max(0, len(listed) - MAX_TOOLS)
        for raw in listed[:MAX_TOOLS]:
            name = raw.get("name") if isinstance(raw, dict) else None
            if not _is_clean(name):
                unclean += 1
                continue
            try:
                tool = Tool.model_validate(raw)
            except ValueError:
                unclean += 1
                continue
            declared, dropped = _declared_properties(tool.input_schema)
            kind = tool_class(name, tool.description[:1000], tool.annotations)
            tools.append({"name": name, "class": kind})
            params[name] = declared
            if dropped:
                params_unclean[name] = dropped
            if name in self._tools or len(self._tools) < MAX_TOOLS:
                self._tools[name] = _Listed(name, frozenset(declared))
        self._write("tools", _fit_tools(tools, params, params_unclean, unclean))
