"""The input of the lint rules that read recordings, made from the index and the session files.

The recordings are opened as `vetlayer report` opens them: the index is rebuilt when it is
stale, and a directory or index that cannot be used raises `ReportError` with one of the fixed
sentences of the index. A directory with no recorded session raises it with `NO_SESSION`.

With the guard on, a call the proxy held or refused never reached the server and its answer is the
proxy's own, so all three rules are given the calls that were passed on and nothing of the others,
by the definition the report uses (`vetlayer.index.passed_on`).

Only counts, tool names and yes-or-no facts leave this module. The per-session and per-call numbers
are rows of the index, each checked for its type; a row with a value of the wrong type is left out
and counted in `Loaded.skipped`. What is known about the text of an error comes from `error_facts`,
which reads it from the session files. Nothing here prints or writes.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from vetlayer.index import (
    CANNOT_READ,
    KNOWN_PASSED_ON,
    MAX_COUNT,
    MAX_FILES,
    PASSED_ON,
    UNUSABLE,
    error_facts,
)
from vetlayer.record import GUARD_WORDS, MAX_NAME
from vetlayer.report import ReportError, Source, files_left_out, open_recordings_counted
from vetlayer.rules import r8, r12, r14, sort_findings
from vetlayer.rules.finding import Finding
from vetlayer.rules.recorded import Answer, ErrorFact, Recorded

__all__ = ["SENTENCES", "Loaded", "RecordingRun", "read_recordings", "run_recording_rules"]

# The sentences of `lint --from-recording` that are fixed text: its refusals and the statements
# its reports make.
SENTENCES = {
    "empty": "--from-recording needs the name of a directory.",
    "over_cap": (
        "The folder holds {files} session files and the index reads {read} of them, "
        "so the rest are left out of this report."
    ),
    "none_read": "No recorded session was read, so R8, R12 and R14 were not checked.",
    "twice": "--from-recording was given more than once; give it once.",
    "limits_alone": "--max-calls and --max-result-bytes are valid only with --from-recording.",
    "needs_tool_list": "R1 to R7, R9 and R11 need a tool list, which this run did not read.",
    "no_list": "no tool list was read",
}

# Binds the four values of `Source.scope`: the sessions the report would read.
_WINDOW = (
    "(? IS NULL OR s.last_event >= ?) AND "
    "(? IS NULL OR (typeof(s.client) = 'text' AND s.client = ? COLLATE BINARY))"
)
# The calls of a session, and how many of them are not known to have been passed on to the server.
# A guard value that is none of the recorder's words is among them, and `_ANSWERS` counts that row
# as one that cannot be used.
_SESSIONS = (
    "SELECT s.tool_calls, "
    f"(SELECT COUNT(*) FROM calls AS c WHERE c.session = s.id AND NOT {KNOWN_PASSED_ON}) "
    f"FROM sessions AS s WHERE {_WINDOW} ORDER BY s.id"
)
# `calls` is the outer loop so that its primary key (session, seq) gives the order.
_ANSWERS = (
    "SELECT c.tool, c.bytes, c.guard FROM calls AS c "
    "CROSS JOIN sessions AS s ON s.id = c.session "
    f"WHERE {PASSED_ON} AND {_WINDOW} ORDER BY c.session, c.seq"
)


def _count(value: object) -> int | None:
    if type(value) is int and 0 <= value <= MAX_COUNT:
        return value
    return None


def _session(row: tuple[Any, ...]) -> int | None:
    calls, left_out = _count(row[0]), row[1]
    return None if calls is None else _count(calls - left_out)


def _answer(row: tuple[Any, ...]) -> Answer | None:
    tool, size, guard = row
    if not (isinstance(tool, str) and 0 < len(tool) <= MAX_NAME and tool.isprintable()):
        return None
    if guard is not None and not (isinstance(guard, str) and guard in GUARD_WORDS):
        return None
    if size is None:
        return Answer(tool, None)
    checked = _count(size)
    return None if checked is None else Answer(tool, checked)


def _unusable[T](rows: Iterator[T]) -> Iterator[T]:
    """`rows`, with a failure of the database made the index's fixed refusal."""
    try:
        yield from rows
    except sqlite3.Error:
        raise ReportError(UNUSABLE) from None


_LEFT_OUT = (
    "SELECT COUNT(*) FROM calls AS c CROSS JOIN sessions AS s ON s.id = c.session "
    f"WHERE NOT {PASSED_ON} AND {_WINDOW}"
)
_ERROR_CALLS = (
    "SELECT COUNT(*) FROM calls AS c CROSS JOIN sessions AS s ON s.id = c.session "
    f"WHERE c.ok = 0 AND {KNOWN_PASSED_ON} AND {_WINDOW}"
)


def _calls(source: Source, sql: str) -> int:
    """The number of calls that `sql` counts: `_LEFT_OUT`, those the guard held or refused, or
    `_ERROR_CALLS`, those passed on and answered with an error."""
    try:
        (count,) = source.connection.execute(sql, source.scope).fetchone()
    except sqlite3.Error:
        raise ReportError(UNUSABLE) from None
    return count if type(count) is int and count >= 0 else 0


def _errors(directory: Path) -> Iterator[ErrorFact]:
    try:
        for facts in error_facts(directory):
            yield ErrorFact(*facts)
    except OSError:
        raise ReportError(CANNOT_READ) from None


@dataclass(frozen=True)
class Loaded:
    """The rules' input and the number of index rows that could not be used so far (final once
    every stream has been read)."""

    recorded: Recorded
    skipped: Callable[[], int]
    files: int = 0  # how many session files the folder holds; the index reads at most MAX_FILES
    # how many calls the index says were passed on and answered with an error
    indexed_errors: Callable[[], int] = lambda: 0


@contextmanager
def read_recordings(directory: Path) -> Iterator[Loaded]:
    """The recordings in `directory` as `Recorded`, valid inside the `with` block.

    Each stream is read once, lazily. Raises `ReportError` with a fixed sentence, on entry or
    while a stream is read, when the directory or the index cannot be used, and on entry when
    the directory has no recorded session.
    """
    directory = Path(directory)
    connection, files = open_recordings_counted(directory)
    try:
        source = Source(connection)
        recorded = Recorded(
            sessions=_unusable(source.rows("sessions", _SESSIONS, _session)),
            answers=_unusable(source.rows("answers", _ANSWERS, _answer)),
            errors=_errors(directory),
            left_out=_calls(source, _LEFT_OUT),
            files_left_out=files_left_out(connection, files)[0],
        )
        yield Loaded(recorded, lambda: source.skipped, files, lambda: _calls(source, _ERROR_CALLS))
    finally:
        connection.close()


class RecordingRun(NamedTuple):
    """What R8, R12 and R14 made of a directory: the findings (sorted), the ids of the rules that
    could check something, the fixed sentences about what was not checked or not read, how many
    index rows could not be used, how many session files the folder holds, how many of them
    the index reads, and how many of those it left out (see `vetlayer.report.files_left_out`)."""

    findings: list[Finding]
    ran: frozenset[str]
    notes: tuple[str, ...]
    skipped: int
    files: int
    files_read: int
    files_left_out: int = 0


def run_recording_rules(directory: Path, max_calls: int, max_result_bytes: int) -> RecordingRun:
    """R12 with a limit of `max_calls`, R14 with a limit of `max_result_bytes` and R8 over the
    recordings in `directory`. With no session row that can be used, none of them is checked. A
    folder with more session files than the index reads says so in the notes. Raises `ReportError`
    as `read_recordings` does."""
    with read_recordings(directory) as loaded:
        read = min(loaded.files, MAX_FILES)
        notes: list[str] = []
        if loaded.files > read:
            notes.append(SENTENCES["over_cap"].format(files=loaded.files, read=read))
        calls = r12.check(loaded.recorded, limit=max_calls)
        if not calls.checked:
            notes.insert(0, SENTENCES["none_read"])
            return RecordingRun(
                [],
                frozenset(),
                tuple(notes),
                loaded.skipped(),
                loaded.files,
                read,
                loaded.recorded.files_left_out,
            )
        results = r14.check(loaded.recorded, limit=max_result_bytes)
        errors = r8.check(loaded.recorded, indexed=loaded.indexed_errors())
        skipped = loaded.skipped()
        files = loaded.files
        left = loaded.recorded.files_left_out
    ran = {"R12"} | ({"R14"} if results.checked else set()) | ({"R8"} if errors.checked else set())
    said = (*errors.notes, *results.notes)
    findings = sort_findings([*calls.findings, *results.findings, *errors.findings])
    return RecordingRun(findings, frozenset(ran), (*said, *notes), skipped, files, read, left)
