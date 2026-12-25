"""Playbooks: a Markdown file with YAML front matter that names the tools it uses.

A playbook file is untrusted input. It is read from a regular file of at most 256 KiB, its front
matter goes to `yaml.safe_load` and nothing else does, and a refusal is one of the fixed
sentences of `PLAYBOOK_ERRORS`: none of them holds text of the file, the path or an exception.

Nothing here prints, starts a process or opens a connection.
"""

import os
import stat
from dataclasses import dataclass

import yaml

__all__ = [
    "MAX_BYTES",
    "PLAYBOOK_ERRORS",
    "Playbook",
    "PlaybookError",
    "load_playbook",
]

MAX_BYTES = 256 * 1024
KEYS = frozenset({"name", "description", "tools"})
FENCE = "---"

PLAYBOOK_ERRORS = {
    "not_a_file": "vetlayer playbook: the path is not a regular file that can be read.",
    "too_large": "vetlayer playbook: the file is larger than 256 KiB.",
    "not_text": "vetlayer playbook: the file is not UTF-8 text.",
    "no_front_matter": (
        "vetlayer playbook: the file must start with a line `---`, YAML front matter, and a "
        "closing line `---`."
    ),
    "front_matter_unreadable": (
        "vetlayer playbook: the front matter is not YAML, or is not a mapping."
    ),
    "unknown_key": (
        "vetlayer playbook: the front matter may have only the keys name, description and tools."
    ),
    "tools_not_strings": (
        "vetlayer playbook: tools must be a list with at least one tool name, each a "
        "non-empty string."
    ),
    "name_not_text": "vetlayer playbook: name must be a string.",
    "description_not_text": "vetlayer playbook: description must be a string.",
}


class PlaybookError(Exception):
    """The playbook file cannot be used; `str()` is the fixed sentence of `key`."""

    def __init__(self, key: str) -> None:
        super().__init__(PLAYBOOK_ERRORS[key])
        self.key = key


@dataclass(frozen=True)
class Playbook:
    """A playbook's front matter and the Markdown after it. `tools` keeps order and repeats."""

    name: str | None
    description: str | None
    tools: tuple[str, ...]
    body: str


def _refuse(key: str) -> PlaybookError:
    error = PlaybookError(key)
    error.__suppress_context__ = True
    return error


def _read(path: str | os.PathLike[str]) -> bytes:
    """At most MAX_BYTES + 1 bytes of a regular file. The file is opened without waiting for a
    writer, and its type is read from the open descriptor, so a path that changes between a
    check and the read cannot send the read to a pipe or a device."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
    try:
        descriptor = os.open(path, flags | getattr(os, "O_CLOEXEC", 0))
    except (OSError, ValueError):
        raise _refuse("not_a_file") from None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise _refuse("not_a_file")
        chunks: list[bytes] = []
        left = MAX_BYTES + 1
        while left:
            chunk = os.read(descriptor, min(left, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    except OSError:
        raise _refuse("not_a_file") from None
    finally:
        os.close(descriptor)
    data = b"".join(chunks)
    if len(data) > MAX_BYTES:
        raise _refuse("too_large")
    return data


def _split(text: str) -> tuple[str, str]:
    """The front matter and the body: the file starts with a line that is exactly `---` and the
    front matter ends at the next such line. A line ends in `\\n` or `\\r\\n`."""
    lines = text.split("\n")
    if lines[0].removesuffix("\r") != FENCE:
        raise _refuse("no_front_matter")
    for number in range(1, len(lines)):
        if lines[number].removesuffix("\r") == FENCE:
            return "\n".join(lines[1:number]), "\n".join(lines[number + 1 :])
    raise _refuse("no_front_matter")


def _mapping(front: str) -> dict[object, object]:
    try:
        loaded = yaml.safe_load(front)
    except Exception:  # noqa: BLE001 - any failure of the loader is one refusal
        raise _refuse("front_matter_unreadable") from None
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise _refuse("front_matter_unreadable")
    return loaded


def load_playbook(path: str | os.PathLike[str]) -> Playbook:
    """Read a playbook. Raises `PlaybookError` for a file that is not usable."""
    try:
        text = _read(path).decode("utf-8")
    except UnicodeDecodeError:
        raise _refuse("not_text") from None
    front, body = _split(text)
    fields = _mapping(front)
    if any(not isinstance(key, str) or key not in KEYS for key in fields):
        raise _refuse("unknown_key")
    tools = fields.get("tools")
    if (
        not isinstance(tools, list)
        or not tools
        or any(type(entry) is not str or not entry for entry in tools)
    ):
        raise _refuse("tools_not_strings")
    name = fields.get("name")
    if "name" in fields and type(name) is not str:
        raise _refuse("name_not_text")
    description = fields.get("description")
    if "description" in fields and type(description) is not str:
        raise _refuse("description_not_text")
    return Playbook(name, description, tuple(tools), body)
