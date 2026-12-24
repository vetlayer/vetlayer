"""What the recorded sessions show, read from the SQLite index.

Every sentence the report prints says only what the recordings contain: counts of calls,
errors and responses, the order of calls in a session, and the class the tool list gave a
tool. It states nothing about why a session went as it did.

The index is a cache on disk and is untrusted: a row whose values have the wrong type, a NULL
where a value is needed, or a negative count is skipped and counted, and the count is
reported to the caller. No content of the database is ever raised as an error.

Each section is a function over a `Source` (a connection and an optional window) that returns
plain data. The window selects whole sessions with `sessions.last_event >= since`, so a
session kept open for days is in a window its last event falls in, with every call it made.
Timestamps compare as text in the recorder's format. A session whose `last_event` is NULL is
outside every window and inside the report without one. The tools of section 6 use the
index's granularity: a tool is listed in a window when `tools_seen.listed` is 1 and its
`last_seen` is at or after the window's start, because the table keeps no per-session listing.
"""

import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

__all__ = [
    "SinceError",
    "Source",
    "last_call_errors",
    "never_called",
    "parse_since",
    "repeated_calls",
    "sequences",
    "tool_rows",
    "totals",
    "writes_without_read",
]

TOP = 10
SINCE_USAGE = (
    "--since must be a date (YYYY-MM-DD), a UTC moment (YYYY-MM-DDTHH:MM:SSZ), "
    "or a count of days or hours before now (Nd or Nh, N from 1 to 99999)."
)
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_SPAN = re.compile(r"([0-9]{1,5})([dh])")


class SinceError(Exception):
    """`--since` is not in an accepted form; the message is a fixed sentence."""


def _stamp(moment: datetime) -> str:
    """A moment in the recorder's timestamp format, to the millisecond."""
    moment = moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def parse_since(value: str, now: datetime) -> str:
    """The window start as a timestamp in the recorder's format.

    `value` is `YYYY-MM-DD` (that day, 00:00 UTC), `YYYY-MM-DDTHH:MM:SSZ`, or `Nd` / `Nh`
    (N from 1 to 99999) before `now`. Anything else raises `SinceError` without repeating it.
    """
    try:
        if _DAY.fullmatch(value):
            return _stamp(datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC))
        if _MOMENT.fullmatch(value):
            return _stamp(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC))
        span = _SPAN.fullmatch(value)
        if span and int(span[1]) > 0:
            unit = "days" if span[2] == "d" else "hours"
            return _stamp(now - timedelta(**{unit: int(span[1])}))
    except (ValueError, OverflowError):
        pass
    raise SinceError(SINCE_USAGE)


# Reading the index

_IN_WINDOW = "(?1 IS NULL OR last_event >= ?1)"
_SESSION_COUNT = f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW}"
_SESSION_SPAN = (
    "SELECT MIN(started), MAX(started) FROM sessions "
    f"WHERE {_IN_WINDOW} AND typeof(started) = 'text'"
)
_CALLS = (
    "SELECT session, seq, tool, ok, is_write, args_hash FROM calls "
    f"WHERE (?1 IS NULL OR session IN (SELECT id FROM sessions WHERE {_IN_WINDOW})) "
    "ORDER BY session, seq"
)
_CALLED = (
    "SELECT DISTINCT tool FROM calls "
    f"WHERE (?1 IS NULL OR session IN (SELECT id FROM sessions WHERE {_IN_WINDOW}))"
)
_LISTED = "SELECT name FROM tools_seen WHERE listed = 1 AND (?1 IS NULL OR last_seen >= ?1)"


class Call(NamedTuple):
    session: str
    seq: int
    tool: str
    ok: int | None
    is_write: int | None
    args_hash: str | None


def _flag(value: object) -> bool:
    return value is None or (type(value) is int and value in (0, 1))


def _call(row: tuple[Any, ...]) -> Call | None:
    session, seq, tool, ok, is_write, args_hash = row
    if (
        isinstance(session, str)
        and type(seq) is int
        and seq >= 0
        and isinstance(tool, str)
        and _flag(ok)
        and _flag(is_write)
        and (args_hash is None or isinstance(args_hash, str))
    ):
        return Call(session, seq, tool, ok, is_write, args_hash)
    return None


def _name(row: tuple[Any, ...]) -> str | None:
    return row[0] if isinstance(row[0], str) else None


class Source:
    """An open index and the window start (a timestamp, or None for every session).

    `skipped` is the number of rows the report could not use, each counted once however many
    sections read it.
    """

    def __init__(self, connection: sqlite3.Connection, since: str | None = None) -> None:
        connection.text_factory = lambda raw: raw.decode("utf-8", "replace")
        self.connection = connection
        self.since = since
        self._bad: dict[str, int] = {}

    @property
    def skipped(self) -> int:
        return sum(self._bad.values())

    def rows(self, key: str, sql: str, check: Callable[[tuple[Any, ...]], Any]) -> Iterator[Any]:
        bad = 0
        for row in self.connection.execute(sql, (self.since,)):
            checked = check(row)
            if checked is None:
                bad += 1
            else:
                yield checked
        self._bad[key] = bad

    def calls(self) -> Iterator[Call]:
        """Every usable call of the window, ordered by session and `seq`."""
        return self.rows("calls", _CALLS, _call)

    def sessions(self) -> Iterator[tuple[str, list[Call]]]:
        """The calls of one session at a time, in `seq` order."""
        group: list[Call] = []
        for call in self.calls():
            if group and group[0].session != call.session:
                yield group[0].session, group
                group = []
            group.append(call)
        if group:
            yield group[0].session, group


# Sections


def totals(source: Source) -> dict[str, Any]:
    """Section 1: sessions, calls, calls that returned an error, calls with no response."""
    (count,) = source.connection.execute(_SESSION_COUNT, (source.since,)).fetchone()
    first, last = source.connection.execute(_SESSION_SPAN, (source.since,)).fetchone()
    calls = errors = silent = 0
    for call in source.calls():
        calls += 1
        errors += call.ok == 0
        silent += call.ok is None
    return {
        "sessions": count,
        "tool_calls": calls,
        "errors": errors,
        "no_response": silent,
        "first_session_start": first if isinstance(first, str) else None,
        "last_session_start": last if isinstance(last, str) else None,
    }


def _tenths(errors: int, answered: int) -> float | None:
    """The error rate as a percentage rounded half up to one decimal; None without answers."""
    if answered == 0:
        return None
    return ((errors * 2000 + answered) // (2 * answered)) / 10


def tool_rows(source: Source) -> list[dict[str, Any]]:
    """Section 2: per tool, calls, errors, calls with no response and the error rate (errors
    over the calls that have a response). Most calls first, then by name."""
    counts: dict[str, list[int]] = {}
    for call in source.calls():
        row = counts.setdefault(call.tool, [0, 0, 0])
        row[0] += 1
        row[1] += call.ok == 0
        row[2] += call.ok is None
    rows = [
        {
            "tool": name,
            "calls": n,
            "errors": errors,
            "no_response": silent,
            "error_rate_percent": _tenths(errors, n - silent),
        }
        for name, (n, errors, silent) in counts.items()
    ]
    return sorted(rows, key=lambda row: (-row["calls"], row["tool"]))


def sequences(source: Source, length: int) -> list[dict[str, Any]]:
    """Section 3: the ten most frequent runs of `length` calls that follow one another in a
    session, counted over all sessions; ties by name."""
    found: Counter[tuple[str, ...]] = Counter()
    for _, calls in source.sessions():
        names = [call.tool for call in calls]
        for start in range(len(names) - length + 1):
            found[tuple(names[start : start + length])] += 1
    best = sorted(found.items(), key=lambda item: (-item[1], item[0]))[:TOP]
    return [{"tools": list(names), "count": count} for names, count in best]


def last_call_errors(source: Source) -> dict[str, Any]:
    """Section 4: sessions whose last recorded tool call returned an error, of the sessions
    with a recorded call, and how often each tool was that last call."""
    with_calls = 0
    by_tool: Counter[str] = Counter()
    for _, calls in source.sessions():
        with_calls += 1
        if calls[-1].ok == 0:
            by_tool[calls[-1].tool] += 1
    ordered = sorted(by_tool.items(), key=lambda item: (-item[1], item[0]))
    return {
        "sessions_with_calls": with_calls,
        "ending_in_error": sum(by_tool.values()),
        "tools": [{"tool": name, "count": count} for name, count in ordered],
    }


def writes_without_read(source: Source) -> list[dict[str, Any]]:
    """Section 5: per tool, calls to a tool the list marks as a write that have no earlier call
    in the session to a tool the list marks as a read, and the sessions they fall in. A call
    whose class is unknown is neither."""
    calls: Counter[str] = Counter()
    sessions: Counter[str] = Counter()
    for _, session_calls in source.sessions():
        read = False
        hit: set[str] = set()
        for call in session_calls:
            if call.is_write == 1 and not read:
                calls[call.tool] += 1
                hit.add(call.tool)
            read = read or call.is_write == 0
        sessions.update(hit)
    rows = [{"tool": name, "calls": n, "sessions": sessions[name]} for name, n in calls.items()]
    return sorted(rows, key=lambda row: (-row["calls"], row["tool"]))


def never_called(source: Source) -> dict[str, Any]:
    """Section 6: the number of tools listed in the window and the names, in name order, of
    those with no call in it."""
    listed = {name for name in source.rows("listed", _LISTED, _name)}
    called = set(source.rows("called", _CALLED, _name))
    return {"listed": len(listed), "tools": sorted(listed - called)}


def repeated_calls(source: Source) -> list[dict[str, Any]]:
    """Section 7: per tool, the repeated calls (every call after the first of a group of calls
    to the same tool with the same `args_hash` in one session), the sessions it happened in and
    the longest run of directly consecutive identical calls. A NULL hash never matches."""
    repeats: Counter[str] = Counter()
    sessions: Counter[str] = Counter()
    longest: dict[str, int] = {}
    for _, calls in source.sessions():
        seen: Counter[tuple[str, str]] = Counter()
        hit: set[str] = set()
        previous: tuple[str, str] | None = None
        run = 0
        for call in calls:
            if call.args_hash is None:
                previous, run = None, 0
                continue
            key = (call.tool, call.args_hash)
            run = run + 1 if key == previous else 1
            previous = key
            seen[key] += 1
            if seen[key] >= 2:
                repeats[call.tool] += 1
                hit.add(call.tool)
                longest[call.tool] = max(longest.get(call.tool, 1), run)
        sessions.update(hit)
    rows = [
        {
            "tool": name,
            "repeated_calls": n,
            "sessions": sessions[name],
            "longest_run": longest[name],
        }
        for name, n in repeats.items()
    ]
    return sorted(rows, key=lambda row: (-row["repeated_calls"], row["tool"]))


# The whole report

LOCKED = "the index is locked by another process; try again in a moment"
BUSY_WAIT_SECONDS = 1.0
_BUSY_CODES = (5, 6)  # SQLITE_BUSY, SQLITE_LOCKED
EMPTY_SENTENCE = "No recorded sessions."
EMPTY_WINDOW_SENTENCE = "No recorded session started in this window."
SCHEMA_NUMBER = 1
