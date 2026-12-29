"""Playbooks: a Markdown file with YAML front matter that names the tools it uses.

A playbook file is untrusted input. It is read from a regular file of at most 256 KiB, its front
matter goes to `yaml.safe_load` and nothing else does, and a refusal is one of the fixed
sentences of `PLAYBOOK_ERRORS`: none of them holds text of the file, the path or an exception.

Nothing here prints, starts a process or opens a connection.
"""

import os
import re
import sqlite3
import stat
from bisect import bisect_right
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import yaml

from vetlayer.index import UNUSABLE
from vetlayer.report import (
    Call,
    ReportError,
    Source,
    files_left_out,
    open_recordings_counted,
    session_count,
)
from vetlayer.rules.finding import Finding, doc_url
from vetlayer.surface import Surface

__all__ = [
    "MAX_BYTES",
    "PLAYBOOK_ERRORS",
    "Playbook",
    "PlaybookError",
    "check",
    "code_spans",
    "count_followed",
    "followed",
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


_RUN = re.compile(r"`+")
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
_FENCE_LINE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def _without_fences(body: str) -> list[str]:
    """The lines of `body` outside fenced code blocks. A fence opens on a line of three or more
    backticks or tildes (at most three spaces in, and for backticks no backtick in the rest of
    the line) and closes on a line of the same character, at least as long, with only spaces
    after it; an unclosed fence runs to the end."""
    kept: list[str] = []
    fence: str | None = None
    for line in body.split("\n"):
        found = _FENCE_LINE.fullmatch(line.rstrip("\r"))
        if fence is None:
            if found and not (found.group(1)[0] == "`" and "`" in found.group(2)):
                fence = found.group(1)
                kept.append("")
            else:
                kept.append(line)
        elif found and found.group(1)[0] == fence[0] and len(found.group(1)) >= len(fence):
            if not found.group(2).strip(" \t"):
                fence = None
                kept.append("")
    return kept


def _backslashes_before(text: str, position: int) -> int:
    count = 0
    while position - count > 0 and text[position - count - 1] == "\\":
        count += 1
    return count


def _paragraph_spans(text: str) -> list[str]:
    runs = [(match.start(), match.end()) for match in _RUN.finditer(text)]
    by_length: dict[int, list[int]] = {}
    for number, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(number)
    spans: list[str] = []
    number = 0
    while number < len(runs):
        start, end = runs[number]
        length = end - start
        if _backslashes_before(text, start) % 2:
            # A backslash makes the first backtick of the run literal text.
            length -= 1
        same = by_length.get(length, []) if length else []
        at = bisect_right(same, number)
        if at < len(same):
            close = same[at]
            spans.append(text[end : runs[close][0]].replace("\n", " ").strip(" "))
            number = close + 1
        else:
            number += 1
    return spans


def code_spans(body: str) -> list[str]:
    """The contents of the inline code spans of a Markdown body, in order.

    A run of N backticks opens a span and the next run of exactly N closes it; line ends in the
    content count as spaces and spaces at both ends are dropped. A run with no such closer is
    text. A span does not cross a blank line. Fenced code blocks are skipped. The work is
    linear in the size of the body.
    """
    spans: list[str] = []
    for paragraph in _PARAGRAPH_BREAK.split("\n".join(_without_fences(body))):
        if "`" in paragraph:
            spans.extend(_paragraph_spans(paragraph))
    return spans


RULE_ID = "R13"
FIX_MISSING = "list only tools the server has, spelled exactly as it spells them"
FIX_UNLISTED = "add the tool to tools, or take it out of the text"


_STANDING = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def standing_text(value: object) -> str | None:
    """`value` when it may stand inside a sentence of ours, else None.

    A name or a tool entry comes from the playbook file, and the file's author is not the
    reader's source of truth: any punctuation, space or length would let it close a bracket or
    end a sentence and write a line of the report. Only 1 to 64 characters of letters, digits,
    underscore, dot and hyphen are repeated; the caller names anything else by position.
    """
    if type(value) is str and _STANDING.fullmatch(value):
        return value
    return None


def _named(entry: str) -> str:
    """` (name)` for an entry that is standing text, else nothing."""
    return f" ({entry})" if standing_text(entry) else ""


def check(playbook: Playbook, surface: Surface) -> list[Finding]:
    """Findings of R13 for a playbook against a server's tool list.

    A critical finding for each distinct entry of `tools` that is not exactly the name of a tool
    on the server, in list order; then a warning for each server tool that is not listed and
    whose exact name is the whole content of a code span of the body, in order of first
    appearance. An entry from the file is named by its position and, when it is clean text, by
    name; a tool of the server is named by name.
    """
    on_server = {tool.name for tool in surface.tools}
    findings: list[Finding] = []
    seen: set[str] = set()
    for position, entry in enumerate(playbook.tools, 1):
        if entry in on_server or entry in seen:
            continue
        seen.add(entry)
        findings.append(
            Finding(
                rule=RULE_ID,
                severity="critical",
                message=(
                    f"entry {position} of tools{_named(entry)} is not a tool on the server: "
                    f"{FIX_MISSING}"
                ),
                fix=FIX_MISSING,
                doc=doc_url(RULE_ID),
            )
        )
    listed = set(playbook.tools)
    for span in code_spans(playbook.body):
        if span in on_server and span not in listed:
            listed.add(span)
            findings.append(
                Finding(
                    rule=RULE_ID,
                    severity="warning",
                    tool=span,
                    message=f"the text names this tool but tools does not list it: {FIX_UNLISTED}",
                    fix=FIX_UNLISTED,
                    doc=doc_url(RULE_ID),
                )
            )
    return findings


_LISTABLE = re.compile(r"[!-~]+(?: [!-~]+)*")
MAX_TOOL_NAME = 200


def _listable(name: str) -> bool:
    """Whether the recorder could have written `name` as a listed tool: printable ASCII of at
    most 200 characters, with no `<` or `>` (the markers `<unlisted>` and `<redacted:N>` are
    spelled with them)."""
    return (
        len(name) <= MAX_TOOL_NAME
        and _LISTABLE.fullmatch(name) is not None
        and "<" not in name
        and ">" not in name
    )


class Counted(NamedTuple):
    """`following` of `total` sessions, `skipped` index rows that could not be used, and
    `left_out` calls that the guard held or refused, which are no step; `files_left_out` of the
    `files_read` session files the index reads gave it no session (see
    `vetlayer.report.files_left_out`), and `files` is how many session files the folder holds,
    more than `files_read` when the folder holds more than MAX_FILES."""

    following: int
    total: int
    skipped: int
    left_out: int = 0
    files_left_out: int = 0
    files_read: int = 0
    files: int = 0


def followed(tools: Sequence[str], calls: Iterable[Call]) -> tuple[int, int]:
    """How many sessions among `calls` have `tools` as a subsequence of their calls (other calls
    may come between, a repeated name needs a call for each repeat), and how many sessions the
    calls come from. A call that the proxy's guard held or refused never reached the server and is
    no step; its session counts. So a held call and the call that confirms it are one step, where
    it was confirmed.

    `calls` is ordered by session and then by position in the session, as the index gives it.
    One pass; memory for one session. An entry that is not a name the recorder could have
    listed (the `<unlisted>` marker, a marker of redaction, a name that is too long or not
    printable ASCII) never matches, so no session follows such a list.
    """
    following = total = 0
    possible = all(_listable(tool) for tool in tools)
    session: str | None = None
    matched = 0
    for call in calls:
        if call.session != session:
            if session is not None:
                following += matched == len(tools)
            session, matched = call.session, 0
            total += 1
        if not call.passed_on:
            continue
        if possible and matched < len(tools) and call.tool == tools[matched]:
            matched += 1
    if session is not None:
        following += matched == len(tools)
    return following, total


def count_followed(directory: Path, tools: Sequence[str]) -> Counted:
    """`followed` over the recordings in `directory`, as the report reads them: the index is
    rebuilt when it is stale and is otherwise opened read-only. `total` counts every session of
    the index, those with no tool call too, `skipped` the rows that could not be used, and
    `left_out` the calls the guard held or refused, how many of the session files the index
    reads it left out, and how many session files the folder holds.

    Raises `ReportError` with the report's fixed sentences when the directory or the index
    cannot be used, and with `NO_SESSION` when the directory has no recorded session.
    """
    connection, files = open_recordings_counted(Path(directory))
    left_out = 0

    def read() -> Iterator[Call]:
        nonlocal left_out
        for call in source.calls():
            left_out += not call.passed_on
            yield call

    try:
        source = Source(connection)
        following, _ = followed(tools, read())
        total = session_count(source)
        files_left, read = files_left_out(connection, files)
    except sqlite3.Error:
        raise ReportError(UNUSABLE) from None
    finally:
        connection.close()
    if type(total) is not int:
        total = 0
    return Counted(following, total, source.skipped, left_out, files_left, read, files)
