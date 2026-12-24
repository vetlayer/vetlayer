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
2. `id`: an integer in the JSON-safe range is kept; any other id is `"#k"`, k counting the
   distinct such ids of the session in order of first appearance.
3. `tool`: kept (cleaned by `one_line`, cut at 200 characters) only when a `tools/list` result
   of this session listed it, else `"<unlisted>"`.
4. Argument keys: a top-level key of a tool call's arguments is kept only when it is a property
   name that the tool declared in this session; the others are counted under `<redacted:key>`.
5. Argument values, structured result values and the error message: markers, unless their path
   is on the `Allowlist`; an allowlisted path keeps a scalar found exactly there.
6. Client and server name and version, protocol version and capability names: kept only when
   they match a fixed pattern or set.
7. Content block types: kept only from a fixed set; the length of the block is a number.
8. `args_hash`: a keyed hash (HMAC-SHA256 with a secret salt) of the full arguments, which is
   never written into any session file.

There is no door for headers, tokens, environment variables or the upstream command line: the
event model has no field for them and the public API has no parameter that accepts them.
Descriptions of tools are never written.
"""

import os
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import mcp.types as mcp_types
from pydantic import BaseModel

__all__ = ["KNOWN_CAPABILITIES", "KNOWN_METHODS", "Allowlist", "load_salt"]

MIN_SALT_BYTES = 16
SALT_BYTES = 32
_PRIVATE_DIRECTORY = 0o700
_PRIVATE_FILE = 0o600

_ARGS = "args"
_RESULT = "result"
_ERROR = "error"
_PATH_ROOTS = (_ARGS, _RESULT)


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
