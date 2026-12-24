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

import json
import os
import re
import sqlite3
import textwrap
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from vetlayer.index import (
    CANNOT_READ,
    MAX_FILES,
    SCHEMA_VERSION,
    UNUSABLE,
    ReindexError,
    reindex,
)

__all__ = [
    "LOCKED",
    "Report",
    "ReportError",
    "SinceError",
    "Source",
    "build_data",
    "last_call_errors",
    "make_report",
    "never_called",
    "parse_since",
    "render_json",
    "render_text",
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


class ReportError(Exception):
    """The report cannot be made; the message is a fixed sentence."""


class SinceError(ReportError):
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
    "SELECT DISTINCT tool FROM calls WHERE typeof(tool) = 'text' "
    f"AND (?1 IS NULL OR session IN (SELECT id FROM sessions WHERE {_IN_WINDOW}))"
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


# The whole report

LOCKED = "the index is locked by another process; try again in a moment"
BUSY_WAIT_SECONDS = 1.0
_BUSY_CODES = (5, 6)  # SQLITE_BUSY, SQLITE_LOCKED
SCHEMA_NUMBER = 1


@dataclass
class Report:
    """The report as plain data (`data`) and how many index rows could not be used."""

    data: dict[str, Any]
    skipped: int = 0


def build_data(source: Source, folder: Path | None = None) -> dict[str, Any]:
    """Every section, in the order the report prints them, under the keys of the JSON output.

    With no session in the window the report holds zeros and empty lists and, when `folder` is
    given, a `directory` key with it.
    """
    head = totals(source)
    data: dict[str, Any] = {"schema": SCHEMA_NUMBER, "since": source.since, "totals": head}
    if head["sessions"] == 0:
        data["totals"] = {**head, "tool_calls": 0, "errors": 0, "no_response": 0}
        if folder is not None:
            data["directory"] = str(folder)
        data.update(
            tools=[],
            pairs=[],
            triples=[],
            sessions_ending_in_error={"sessions_with_calls": 0, "ending_in_error": 0, "tools": []},
            writes_without_prior_read=[],
            never_called={"listed": 0, "tools": []},
            repeated_calls=[],
        )
        return data
    data.update(
        tools=tool_rows(source),
        pairs=sequences(source, 2),
        triples=sequences(source, 3),
        sessions_ending_in_error=last_call_errors(source),
        writes_without_prior_read=writes_without_read(source),
        never_called=never_called(source),
        repeated_calls=repeated_calls(source),
    )
    return data


# Opening the index


def _session_files_newest(directory: Path) -> tuple[int, int]:
    """The newest `st_mtime_ns` among the sessions directory and its first MAX_FILES session
    files (0 when there is none), and how many session files were seen."""
    sessions = directory / "sessions"
    try:
        newest = os.stat(sessions).st_mtime_ns
    except OSError:
        return 0, 0
    seen = 0
    try:
        with os.scandir(sessions) as entries:
            for entry in entries:
                if not entry.name.endswith(".jsonl") or len(entry.name) <= len(".jsonl"):
                    continue
                seen += 1
                try:
                    newest = max(newest, entry.stat(follow_symlinks=False).st_mtime_ns)
                except OSError:
                    continue
                if seen >= MAX_FILES:
                    break
    except OSError:
        pass
    return newest, seen


def _rebuild(directory: Path) -> None:
    try:
        reindex(directory)
    except ReindexError as exc:
        raise ReportError(str(exc)) from None


def _busy(exc: sqlite3.Error) -> bool:
    return getattr(exc, "sqlite_errorcode", 0) & 0xFF in _BUSY_CODES


def _connect(path: Path) -> sqlite3.Connection:
    """The index opened read-only; `ReportError` when it is locked or cannot be used."""
    connection = None
    try:
        connection = sqlite3.connect(
            f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_WAIT_SECONDS
        )
        row = connection.execute("PRAGMA user_version").fetchone()
        if row is not None and row[0] == SCHEMA_VERSION:
            return connection
        message = UNUSABLE
    except sqlite3.Error as exc:
        message = LOCKED if _busy(exc) else UNUSABLE
    except (ValueError, OSError):
        message = UNUSABLE
    if connection is not None:
        connection.close()
    raise ReportError(message)


def _open(directory: Path) -> sqlite3.Connection:
    """The index of `directory`, rebuilt first when it is missing, older than the sessions
    directory or any session file (an equal time counts as older), or not usable while session
    files exist."""
    if not directory.is_dir():
        raise ReportError(CANNOT_READ)
    path = directory / "index.db"
    newest, files = _session_files_newest(directory)
    try:
        built = os.stat(path).st_mtime_ns
    except OSError:
        built = None
    if built is None or built <= newest:
        _rebuild(directory)
    try:
        return _connect(path)
    except ReportError as exc:
        if str(exc) == LOCKED or files == 0:
            raise
    _rebuild(directory)
    return _connect(path)


def make_report(directory: Path, since: str | None = None, now: datetime | None = None) -> Report:
    """The report of the recordings in `directory`, for the sessions whose last event is at or
    after `since` (see `parse_since`; `now` is the clock it counts back from).

    Raises `ReportError` with a fixed sentence when `since` is not accepted, the directory
    cannot be read, the index cannot be rebuilt or used, or the index is locked.
    """
    start = None if since is None else parse_since(since, now or datetime.now(UTC))
    directory = Path(directory)
    connection = _open(directory)
    try:
        source = Source(connection, start)
        data = build_data(source, directory.resolve() / "sessions")
        return Report(data, source.skipped)
    except sqlite3.Error as exc:
        raise ReportError(LOCKED if _busy(exc) else UNUSABLE) from None
    finally:
        connection.close()


# Rendering

NAME_LIMIT = 60
WIDTH = 100
TITLE = "Vetlayer report"
SENTENCES = {
    "tools": (
        "Calls per tool. Err rate is the errors over the calls that have a recorded response; "
        "No resp is the calls with no recorded response."
    ),
    "tools_empty": "No tool calls are recorded.",
    "pairs": "Two tool calls that follow one another in a session, the ten most frequent.",
    "pairs_empty": "No session has two tool calls.",
    "triples": "Three tool calls that follow one another in a session, the ten most frequent.",
    "triples_empty": "No session has three tool calls.",
    "ending": (
        "Sessions whose last recorded tool call returned an error, and how often each tool "
        "was that last call."
    ),
    "ending_empty": "No session has a last recorded tool call that returned an error.",
    "writes": (
        "Calls to a tool the list marks as a write, with no call to a tool the list marks as a "
        "read earlier in the same session."
    ),
    "writes_empty": (
        "No call to a tool the list marks as a write came without an earlier call to a tool "
        "the list marks as a read."
    ),
    "never": "Tools the list names that no call in the window used.",
    "never_empty": "No tool was listed and never called.",
    "repeats": (
        "Identical means the same tool and the same arguments. Repeated is every call after "
        "the first of its group in a session; Longest run is the most identical calls directly "
        "one after another."
    ),
    "repeats_empty": "No call was repeated with the same tool and the same arguments in a session.",
}
HEADINGS = (
    "Totals",
    "Tools",
    "Pairs and triples of calls",
    "Sessions whose last tool call returned an error",
    "Writes with no earlier read",
    "Tools listed and never called",
    "Repeated identical calls",
)


def _ascii(value: object) -> str:
    """Text for printing: only U+0020..U+007E, anything else becomes `?`."""
    return "".join(ch if " " <= ch <= "~" else "?" for ch in str(value))


def _show(value: object) -> str:
    """A name for printing: printable ASCII only, cut to 60 characters."""
    text = _ascii(value)
    return text if len(text) <= NAME_LIMIT else text[: NAME_LIMIT - 3] + "..."


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """Indented lines: the first column left-aligned, the others right-aligned, padded to the
    longest value."""
    cells = [headers, *rows]
    widths = [max(len(cell[i]) for cell in cells) for i in range(len(headers))]
    lines = []
    for cell in cells:
        parts = [cell[0].ljust(widths[0])]
        parts += [text.rjust(width) for text, width in zip(cell[1:], widths[1:], strict=True)]
        lines.append(("  " + "  ".join(parts)).rstrip())
    return lines


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}%"


def _sequence_lines(items: list[dict[str, Any]]) -> list[str]:
    """One line per sequence when it fits in the width; else the names one under another."""
    width = max(len(str(item["count"])) for item in items)
    lines = []
    for item in items:
        names = [_show(name) for name in item["tools"]]
        count = str(item["count"]).rjust(width)
        one = f"  {count}  " + " > ".join(names)
        if len(one) <= WIDTH:
            lines.append(one)
            continue
        pad = " " * (width + 4)
        lines.append(f"  {count}  {names[0]}")
        lines.extend(f"{pad}> {name}" for name in names[1:])
    return lines


def _paragraph(text: str) -> list[str]:
    return textwrap.wrap(text, WIDTH - 2, initial_indent="  ", subsequent_indent="  ")


def _section(number: int, body: list[str]) -> list[str]:
    return [f"{number}. {HEADINGS[number - 1]}", *body, ""]


def _empty_sentence(data: dict[str, Any]) -> str:
    folder = _ascii(data.get("directory", ""))
    if data["since"] is None:
        return f"No recorded sessions in {folder}.\n"
    return (
        f"No recorded session in {folder} has a last recorded event at or after "
        f"{_show(data['since'])}.\n"
    )


def render_text(data: dict[str, Any]) -> str:
    """The report as plain ASCII text ending in a newline."""
    head = data["totals"]
    if head["sessions"] == 0:
        return _empty_sentence(data)
    lines = [TITLE]
    if data["since"] is not None:
        lines.append(
            "Window: sessions whose last recorded event is at or after "
            f"{_show(data['since'])}; each is counted whole."
        )
    lines.append("")
    lines += _section(
        1,
        [
            f"  Sessions: {head['sessions']}",
            f"  Tool calls: {head['tool_calls']}",
            f"  Calls that returned an error: {head['errors']}",
            f"  Calls with no recorded response: {head['no_response']}",
            f"  First session start: {_show(head['first_session_start'] or 'none')}",
            f"  Last session start: {_show(head['last_session_start'] or 'none')}",
        ],
    )
    if data["tools"]:
        rows = [
            [
                _show(row["tool"]),
                str(row["calls"]),
                str(row["errors"]),
                str(row["no_response"]),
                _percent(row["error_rate_percent"]),
            ]
            for row in data["tools"]
        ]
        body = [
            *_paragraph(SENTENCES["tools"]),
            "",
            *_table(["Tool", "Calls", "Errors", "No resp", "Err rate"], rows),
        ]
    else:
        body = _paragraph(SENTENCES["tools_empty"])
    lines += _section(2, body)
    body = []
    for key in ("pairs", "triples"):
        items = data[key]
        if body:
            body.append("")
        body += _paragraph(SENTENCES[key] if items else SENTENCES[key + "_empty"])
        if items:
            body += ["", *_sequence_lines(items)]
    lines += _section(3, body)
    ending = data["sessions_ending_in_error"]
    if ending["ending_in_error"]:
        rows = [[_show(row["tool"]), str(row["count"])] for row in ending["tools"]]
        body = [
            *_paragraph(SENTENCES["ending"]),
            "",
            f"  {ending['ending_in_error']} of {ending['sessions_with_calls']} sessions "
            "with a recorded tool call.",
            "",
            *_table(["Tool", "Times last"], rows),
        ]
    else:
        body = _paragraph(SENTENCES["ending_empty"])
    lines += _section(4, body)
    if data["writes_without_prior_read"]:
        rows = [
            [_show(row["tool"]), str(row["calls"]), str(row["sessions"])]
            for row in data["writes_without_prior_read"]
        ]
        body = [*_paragraph(SENTENCES["writes"]), "", *_table(["Tool", "Calls", "Sessions"], rows)]
    else:
        body = _paragraph(SENTENCES["writes_empty"])
    lines += _section(5, body)
    never = data["never_called"]
    if never["tools"]:
        body = [
            *_paragraph(SENTENCES["never"]),
            "",
            f"  Tools listed: {never['listed']}",
            f"  Listed and never called: {len(never['tools'])}",
            "",
            *(f"  {_show(name)}" for name in never["tools"]),
        ]
    else:
        body = _paragraph(SENTENCES["never_empty"])
    lines += _section(6, body)
    if data["repeated_calls"]:
        rows = [
            [
                _show(row["tool"]),
                str(row["repeated_calls"]),
                str(row["sessions"]),
                str(row["longest_run"]),
            ]
            for row in data["repeated_calls"]
        ]
        body = [
            *_paragraph(SENTENCES["repeats"]),
            "",
            *_table(["Tool", "Repeated", "Sessions", "Longest run"], rows),
        ]
    else:
        body = _paragraph(SENTENCES["repeats_empty"])
    lines += _section(7, body)
    return "\n".join(lines[:-1]) + "\n"


def render_json(data: dict[str, Any]) -> str:
    """The report as one JSON object, indented by two spaces, ASCII only, ending in a newline."""
    text = json.dumps(data, indent=2, ensure_ascii=True)
    return text.replace("\x7f", "\\u007f") + "\n"
