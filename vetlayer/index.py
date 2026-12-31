"""The SQLite index over recorded sessions: a cache that `reindex` rebuilds from the JSONL files.

The session files in `<dir>/sessions/*.jsonl` are the source of truth and are untrusted input:
a file can be torn, truncated, edited by hand, from another format version, or not a session
file at all. `reindex` never raises on file content. A line that is not JSON, not an object, of
an unknown kind or without what its kind needs is skipped and counted. A file whose first event
is not a `session_start` of the recorder's `FORMAT_VERSION`, whose `session` is not its own
name, that is not a regular file (a symlink is not followed), or that cannot be read is skipped
whole and counted (so is one whose name cannot be encoded). The recorder writes nothing after
`session_end`, so every line after the first one is a skipped line. A blank line, which the
recorder writes after a torn write, is not counted.
A value is stored only when it has the expected JSON type; anything else is stored as NULL. A
string is stored only when it has at most 200 characters (the recorder's own name cap) and can
be encoded; a tool name must also be printable, except in `guarded_tools`, and a call without a
usable tool name or `seq` is skipped. Nothing read from a file is ever printed.

Each session is written as soon as its file has been read, so memory holds one session and
the totals per tool, not the whole record. A file is read once, or once more when it has a name
of a guarded tool after a tool list, where the recorder writes none.

The database is `<dir>/index.db`. `reindex` writes a new file beside it, in one transaction,
and replaces the old index atomically only when the build succeeded. The files are read in
sorted name order and nothing else enters the rows, so the same files give the same rows.

Tables (a `NULL` is an unknown):

- `sessions`: one row per indexed file. `client`, `client_version` and the client's offered
  protocol come from the first request event of the client that has a `client` or a `protocol`
  field, whatever its method (the recorder writes them on the `initialize` request, or on the
  first request of a client that carries them in `_meta`, such as the one that opens with
  `server/discover`). `protocol` is the server's answer to `initialize` when it gave a usable
  one, else that offer; only a value of the shape the recorder can write is stored (a name or
  version of up to 64 characters of `[A-Za-z0-9 ._/+()-]` starting with a letter or digit; a
  protocol that is `YYYY-MM-DD` or a dotted number), so a marker such as `<redacted:9>` or
  `other` is never stored. Identity is taken only from a request line the index accepts.
  Beyond the design's columns, `last_event` is the timestamp of the last event of the file that
  was accepted and whose timestamp has the recorder's format (`YYYY-MM-DDTHH:MM:SS.mmmZ`); for
  a closed session it equals `ended`. It is NULL when no accepted event had one.
  `tool_calls` is the number of rows in `calls`, `errors` the number of those with `ok` 0.
  Also beyond the design: `responses` is the number of accepted `response` events (those with
  a usable `id`) and `unpaired` the number of them whose `unpaired` value is one of the
  recorder's three words (`gap`, `ambiguous`, `unknown`); any other `unpaired` value still
  counts in `responses` and is not counted as unpaired. `pairing_stopped_client` and
  `pairing_stopped_server` hold the cause word of that side from `session_end`'s
  `pairing_stopped`: NULL when that side's value is null, when the `session_end` has no
  `pairing_stopped`, or when the session has no `session_end`; the word itself when it is one
  of `CAUSES`; and the fixed word `other` for anything else (a `pairing_stopped` that is not an
  object, a side that is missing or that is neither null nor an object, a cause that is not a
  string in `CAUSES`). No text of a file reaches these columns except through those fixed sets.
  `guard` is 1 when the `session_start` event's `guard` is exactly `true`, which the recorder
  writes for a session of a proxy whose guard is on, else 0. `guard_unwritten` is the number
  that `session_end` gives as `guard_unwritten` when it is a positive integer (at most MAX_COUNT),
  else 0: how many words of lost guarded messages the recording could not write, so that its
  counts of guarded calls are not complete. `guard_unsaid` is, for a session with the guard on
  (else 0), what gives reason to say that a call can be missing from the counts: the number that
  `session_end` gives as `guard_unsaid` (messages of the client that are in no file and have no
  word there), plus the requests that `recording_started_again` notes give as `missed`, plus 1
  for a `recording_stopped` note. A `session_end` of before, with no `guard_unsaid`, gives 1 when
  its `lost.client` or `dropped` is above 0, or when the file has a `truncated` event. A value
  that is there and cannot be read (not an integer from 0 to MAX_COUNT) counts as 1. A lost
  message of the server alone is no reason. A tool named `LOST_CALL` is no tool, in a call or
  in a tool list. `tool_lists` is the number of
  accepted `tools` events whose `tools` is a list, an empty one included; one that shrank to a
  size marker names no tool and is not counted.
  `guard_passed_on` is the `session_end` event's `guard_passed_on`, the number of `tools/call` lines
  the guard of its proxy passed on, when the session is one with `guard` 1 and the value is an
  integer from 0 to MAX_GUARD_PASSED_ON (not a boolean); else NULL, as it is for a session with no
  `session_end` and for one whose proxy did not write the count. `held_outside_calls` and
  `confirmed_outside_calls` count the accepted `other` events of the client, in a session with
  `guard` 1, that carry `held` or `confirmed`: calls the guard held or confirmed that the recorder
  could not write as a request (the guard holds and confirms `tools/call` lines alone, so such a
  word on a request of another method, a notification or an answer is not counted, nor is one on an
  event of another side). They are no rows of `calls`, so their tool is not known. An event that
  tells a lost message by its word is a row of `calls` (below) and is not counted here, unless it
  cannot be one: then it is counted here as the others are, so that each word is counted once.
  `guard_whole` is 1 when every call the guard held or confirmed in the session is on this record,
  so that the confirmed ones can be subtracted from the held ones, else 0; whatever leaves a doubt
  gives 0. It is 1 only when all of this is so: `guard` is 1; the `session_start` event's
  `transport` is exactly `stdio` (over HTTP a call can be held in one recording and confirmed in
  another); the session has an `ended`, and its `session_end` says what was lost with no word
  (`guard_unsaid`); `guard_unsaid` and `guard_unwritten` are 0; no line of the file was skipped; the
  `seq` of its events runs from 0 without a gap or a repeat, as the recorder writes it, so no line
  is missing or there twice; no call came after the session's bound of calls; no note says that the
  recording stopped or started again; each `guard` of an event is one of the recorder's words, and
  each `held` or `confirmed` is in a row with an `args_hash`, in a row of a lost message or counted
  outside the rows; and no more calls are recorded as passed on than `guard_passed_on` says, when it
  is there. A full file (`truncated`) and a `dropped` above 0 are no doubt of their own: a message
  of the client that was not written is told by its word or counted in one of the two numbers, and
  the stdio proxy gives the recorder no word but the three.
- `calls`: one row per `tools/call` request the client made, paired by the recorder with its
  response (a response is attached only when it carries no `unpaired` field and its `method`
  and `tool` match the request). `ok`, `ms`, `bytes` and `error_code` are NULL without one.
  `is_write` is 1 or 0 from the `class` of the call's own request event (`write` 1, `read` 0),
  NULL when that is null, missing or anything else.
  `guard` is the request event's `guard` when it is one of the recorder's three words (`held`,
  `confirmed`, `refused`), else NULL. `guard_cause` is the event's `cause` when `guard` is
  `refused` and the cause is one of the recorder's `GUARD_CAUSES`, the fixed word `other` for
  any other value there, and NULL without one or beside another word. `guarded` is 1 when
  `guard` is not NULL, else 0; `confirmed` is 1 for `confirmed`, 0 for `held` and `refused`,
  and NULL when `guarded` is 0. A response whose `from` is `proxy`, the proxy's own answer to
  a call it held or refused, is attached to its call as a server's is, so `ok`, `ms` and
  `bytes` of such a call are those of the proxy's answer, and it counts in
  `sessions.responses`. The proxy answers no call that it passes on, so a request with the word
  `confirmed` that has an answer of the proxy was not sent: `require_recording` refused it after
  its line was written. It is `refused` with the cause `not_recorded` here. A `held` request that
  was refused in the same way stays `held`: its answer is the proxy's in both cases, and the
  recording has too little of an answer to tell the two apart.
  Beyond the design's columns the table holds `args_hash` (the request's argument hash) and
  `t` (the request's timestamp).
  A message of the client that the guard decided about and that could not be recorded is told by
  the recorder as an `other` event with `reason` `lost`, the word and, for a refusal, the cause.
  Of a session with the guard on, each such event with one of the three words is a row of its own,
  with `tool` `LOST_CALL` (`<lost>`, which no tool is written with), the word, the cause and
  `guarded`, `confirmed` as for any call, and NULL for all else: it has no response, class or
  hash, and its place among the calls is where the recorder wrote it, which is near where the
  message would have stood. It is no tool: it is in no row of `tools_seen`. A lost event without
  a word, or of a session without the guard, is no row. Nor is one whose `seq` cannot be read or
  that comes after the session's bound of calls: its word is counted in `held_outside_calls`,
  `confirmed_outside_calls` or `guard_other` instead. One whose `seq` is a row's already is a
  copy of that line and a skipped line.
- `guard_other`: beyond the design document, one row `(session, cause, n)` per session and
  cause: how many accepted events of the session that are no row of `calls`, whatever their
  kind, carry `guard` `refused`: an `other` event, a request that is not a `tools/call`, a
  `tools/call` without an id (a notification), or the first event of a refused batch that
  holds no call. The cause is one of `GUARD_CAUSES`, or `other` for any other value and for
  none. An event the index skips is not counted here either.
- `guarded_tools`: beyond the design document, one row `(session, name, listed)` for each name
  in the `guard` events of the session, the tools whose calls the guard of its proxy held. They
  are the names of the user's config: a name here is in `tools_seen` or `session_tools` only
  when a tool list or a call has it. Every string of 1 to 200 characters that can be encoded is
  a name here, whatever its characters, so a reader that prints one must make it safe; any other
  value is left out. `listed` is 1 when an entry of an accepted `tools` event of the session has
  exactly this `name`, else 0. It is decided from the entries as they stand in the file, every
  one of them, wherever the `guard` event stands: a name that `session_tools` leaves out, for
  its characters or for a cap, is listed here all the same. A session has at most
  `MAX_SESSION_GUARDED` (1000, as many as the config takes) distinct names, and a `guard` line
  that has a name past the cap is counted once as a skipped line, as is one whose `tools` is not
  a list.
- `tools_seen`: one row per tool name that a `tools` event listed or a call named. `calls`
  and `errors` add up over the sessions; a tool listed and never called has `calls` 0.
  Beyond the design's columns, `listed` is 1 when some `tools` event listed it (0 for a name
  only ever called by name, such as `<unlisted>` or a guarded tool that no tool list of the
  session named: the recorder writes that name on its calls), and `is_write` comes from the
  most recent `tools` event that listed it by name; a tool no `tools` event named (its event had
  shrunk to a size marker) takes the class on its most recent call that has one (a call with no
  class leaves it as it was), and a listing wins over a call. The most recent is by timestamp,
  then session id, then `seq`. `first_seen` and `last_seen` are the earliest and latest
  timestamps of a listing or a call request.
- `session_tools`: beyond the design document, one row `(session, name)` for each tool name
  that some `tools` event of the session listed by name (the names `tools_seen` validates; a
  `tools` event that shrank to a size marker lists none). A session lists at most
  `MAX_SESSION_TOOLS` (2000) distinct names; a `tools` line that has a name past the cap is
  counted once as a skipped line and the name is dropped everywhere but in
  `guarded_tools.listed`. `tools_seen.listed` is 1 exactly for the names that some
  `session_tools` row holds.
- `built_from`: one row `(files, digest)` that says which files the index was built from, as
  `built_from` gives it when `reindex` lists the folder: `files` is the number of session files
  in the sessions folder (those past MAX_FILES too), `digest` the SHA-256, in lowercase hex, of
  the names of the MAX_FILES session files that are read, in sorted order, each with its size
  and its permission bits. Both come from `lstat` (a symlink is not followed) and a file that
  cannot be stat'ed has a fixed marker instead. No time and nothing inside a file enters the row.
  A reader compares it with the folder to find files that the index has not read, whatever their
  times; a file replaced, under its old time, by other content of the same name, size and
  permission bits is not found that way.

A timestamp (`started`, `ended`, `last_event`, `calls.t`, `first_seen`, `last_seen`) is stored
only in the recorder's format (`YYYY-MM-DDTHH:MM:SS.mmmZ`), else NULL, so that it compares and
prints as text. A `note` event whose `what` is one of the recorder's `NOTES` is known and
ignored by the tables; any other `note` is a skipped line.

The index's modification time is the file system's own time at which its build began: the
build's temporary file is created, and its modification time read, before the session
directory is listed. Of the MAX_FILES session files with the smallest names (the others are
not read), one modified before that time is in the index; one modified at or after it is not
guaranteed to be. Both times come from the file system's clock, so a reader
that compares them never misses a line that was appended while the build ran. The `built_from`
row is taken when the folder is listed, before a file is read, so a file that grows while the
build runs no longer matches its size there, and a reader that compares the row with the folder
rebuilds the index and reads it.

`PRAGMA user_version` holds `SCHEMA_VERSION`; `open_index` refuses any other.
"""

import hashlib
import heapq
import json
import os
import re
import secrets
import sqlite3
import stat
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vetlayer.record import (
    FORMAT_VERSION,
    GUARD_CAUSES,
    GUARD_WORDS,
    MAX_ERROR_CODE,
    MAX_ERROR_TEXT,
    MAX_GUARD_PASSED_ON,
    MAX_KEPT_STRING,
    MAX_NAME,
    MAX_TOOLS,
    NOTES,
    UNLISTED,
)

__all__ = [
    "SCHEMA",
    "LOST_CALL",
    "SCHEMA_VERSION",
    "IndexLocked",
    "IndexUnavailable",
    "ReindexError",
    "ReindexResult",
    "built_from",
    "error_facts",
    "is_session_file",
    "open_index",
    "reindex",
]

SCHEMA_VERSION = 8
LOST_CALL = "<lost>"  # the `tool` of a lost message that the guard decided about; no tool has it
MAX_LINE_BYTES = 1024 * 1024
MAX_FILES = 100_000
MAX_DISTINCT_TOOLS = 100_000
MAX_CALLS_PER_SESSION = 500_000
MAX_SESSION_TOOLS = 2000
MAX_SESSION_GUARDED = 1000  # `vetlayer.config.MAX_GUARD_TOOLS`; a test holds the two equal
MAX_COUNT = 2**53
MAX_QUERY_STEPS = 1_000_000_000
TABLE_NAMES = (
    "sessions",
    "calls",
    "tools_seen",
    "session_tools",
    "guard_other",
    "guarded_tools",
    "built_from",
)
END_REASONS = ("close", "timeout", "error")
CAUSES = frozenset(
    {"parse", "keys", "shape", "id", "kind", "limit", "batch", "lookalike", "lost"}
)  # why the recorder stopped pairing a side, as its module docstring lists them
UNPAIRED = frozenset({"gap", "ambiguous", "unknown"})  # the values of a response's `unpaired`
# What the guard decided about a call that the server never got (see `passed_on`), and the same
# as a condition on a row `c` of `calls`, whatever collation the column is declared with. A value
# that is none of the recorder's words passes `PASSED_ON`, so a reader that checks each row leaves
# it out and counts it; `KNOWN_PASSED_ON` is for a reader that only counts, and leaves it out.
NOT_PASSED_ON = ("held", "refused")
PASSED_ON = f"(c.guard IS NULL OR c.guard COLLATE BINARY NOT IN {NOT_PASSED_ON})"
KNOWN_PASSED_ON = "(c.guard IS NULL OR c.guard COLLATE BINARY = 'confirmed')"
OTHER = "other"  # stored for a pairing cause that is not one of CAUSES, or a malformed value
KINDS = frozenset(
    {"session_start", "request", "response", "notification", "tools", "session_end", "other"}
    | {"truncated", "note", "guard"}
)
SCHEMA = (
    "CREATE TABLE sessions (id TEXT PRIMARY KEY, started TEXT, ended TEXT, client TEXT,"
    " client_version TEXT, protocol TEXT, tool_calls INTEGER NOT NULL, errors INTEGER NOT NULL,"
    " end_reason TEXT, last_event TEXT, pairing_stopped_client TEXT,"
    " pairing_stopped_server TEXT, responses INTEGER NOT NULL, unpaired INTEGER NOT NULL,"
    " guard INTEGER NOT NULL, tool_lists INTEGER NOT NULL, guard_unwritten INTEGER NOT NULL,"
    " guard_unsaid INTEGER NOT NULL, guard_passed_on INTEGER,"
    " held_outside_calls INTEGER NOT NULL, confirmed_outside_calls INTEGER NOT NULL,"
    " guard_whole INTEGER NOT NULL)",
    "CREATE TABLE calls (session TEXT NOT NULL, seq INTEGER NOT NULL, tool TEXT NOT NULL,"
    " ok INTEGER, ms INTEGER, bytes INTEGER, error_code INTEGER, is_write INTEGER,"
    " guarded INTEGER, confirmed INTEGER, guard TEXT, guard_cause TEXT, args_hash TEXT, t TEXT,"
    " PRIMARY KEY (session, seq))",
    "CREATE TABLE tools_seen (name TEXT PRIMARY KEY, first_seen TEXT, last_seen TEXT,"
    " calls INTEGER NOT NULL, errors INTEGER NOT NULL, listed INTEGER NOT NULL,"
    " is_write INTEGER)",
    "CREATE TABLE session_tools (session TEXT NOT NULL, name TEXT NOT NULL,"
    " PRIMARY KEY (session, name))",
    "CREATE TABLE guard_other (session TEXT NOT NULL, cause TEXT NOT NULL, n INTEGER NOT NULL,"
    " PRIMARY KEY (session, cause))",
    "CREATE TABLE guarded_tools (session TEXT NOT NULL, name TEXT NOT NULL,"
    " listed INTEGER NOT NULL, PRIMARY KEY (session, name))",
    "CREATE TABLE built_from (files INTEGER NOT NULL, digest TEXT NOT NULL)",
)
_INSERT_SESSION = "INSERT INTO sessions VALUES (" + ", ".join(["?"] * 22) + ")"
_INSERT_CALL = "INSERT INTO calls VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
_INSERT_GUARD_OTHER = "INSERT INTO guard_other VALUES (?, ?, ?)"
_INSERT_SESSION_TOOL = "INSERT INTO session_tools VALUES (?, ?)"
_INSERT_GUARDED_TOOL = "INSERT INTO guarded_tools VALUES (?, ?, ?)"
_INSERT_TOOL = "INSERT INTO tools_seen VALUES (?, ?, ?, ?, ?, ?, ?)"
_INSERT_BUILT_FROM = "INSERT INTO built_from VALUES (?, ?)"
_SET_VERSION = f"PRAGMA user_version = {SCHEMA_VERSION}"
_GET_VERSION = "PRAGMA user_version"
_TRUSTED_SCHEMA_OFF = "PRAGMA trusted_schema = OFF"
_SCHEMA_ROWS = "SELECT type, name, sql FROM sqlite_master"
_PRIVATE_FILE = 0o600
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
# Whose request a response answers, by the response's `from`: the proxy answers the client.
_ANSWERS = {"client": "server", "server": "client", "proxy": "client"}

CANNOT_READ = "the directory does not exist or cannot be read"
CANNOT_WRITE = "the index cannot be written there"
UNUSABLE = (
    "the index is missing, damaged or from another version of VetLayer; "
    "run `vetlayer reindex` to build it again"
)
FAILED = "the index could not be built"
LOCKED = "the index is locked by another process; try again in a moment"
OVER_CAP = "too many session files; the rest were skipped"


class ReindexError(Exception):
    """The index could not be built; the message is a fixed sentence."""


class IndexUnavailable(Exception):
    """The index file cannot be used; the message is a fixed sentence."""


class IndexLocked(IndexUnavailable):
    """Another process holds the database; the message is a fixed sentence. Try again."""


@dataclass
class ReindexResult:
    sessions: int = 0
    files_skipped: int = 0
    lines_skipped: int = 0
    calls: int = 0
    tools: int = 0
    over_cap: int = 0  # files beyond MAX_FILES; also counted in files_skipped


# Reading values


def _text(value: object) -> str | None:
    """A string of at most MAX_NAME characters that can be encoded, else None."""
    if not isinstance(value, str) or len(value) > MAX_NAME:
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def _stamp(value: object) -> str | None:
    """A timestamp in the recorder's format, else None; such stamps compare as text."""
    return value if isinstance(value, str) and _STAMP.fullmatch(value) else None


# What the recorder's identity door can write for a name or a version (up to 64 characters of
# this alphabet, starting with a letter or a digit), and what its protocol door can write
# (`YYYY-MM-DD` or a dotted number); a test ties both to the recorder's own patterns.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._/+()-]{0,63}")
_PROTOCOL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}")


def _name_label(value: object) -> str | None:
    """A client name or version exactly as the recorder can write one; a marker is NULL."""
    if isinstance(value, str) and _NAME.fullmatch(value):
        return value
    return None


def _protocol_label(value: object) -> str | None:
    """A protocol version exactly as the recorder can write one; `other` is NULL."""
    if isinstance(value, str) and _PROTOCOL.fullmatch(value):
        return value
    return None


def _kept_words(value: object) -> int | None:
    """The number of whitespace-separated words of an error message the recorder kept, else None.

    A message is kept when it is a string the recorder could have written as one: at most
    MAX_KEPT_STRING characters, and neither a marker (`<redacted...`) nor `<unlisted>`. The
    text is counted and not returned.
    """
    if not isinstance(value, str) or len(value) > MAX_KEPT_STRING:
        return None
    if value.startswith("<redacted") or value == UNLISTED:
        return None
    return len(value.split())


def _text_facts(error: dict[str, Any]) -> tuple[int | None, bool | None, bool | None]:
    """The number of words of an error text, and whether it names a tool other than the called one
    and a parameter, as the recorder wrote them in `error`; None for what is not known.

    `words` is an integer from 0 to MAX_ERROR_TEXT, as many words as the recorder can count, and
    a fact is exactly true or false. Without such a `words`, the two facts are not read and the
    words are those of a kept message, when there is one.
    """
    words = _count(error.get("words"), 0, MAX_ERROR_TEXT)
    if words is None:
        return _kept_words(error.get("message")), None, None
    names_tool, names_param = (
        value if isinstance(value, bool) else None
        for value in (error.get("names_tool"), error.get("names_param"))
    )
    return words, names_tool, names_param


def _tool_name(value: object) -> str | None:
    """A tool name that can be trusted; `LOST_CALL` is no name of a tool, so a file that has it
    for one does not mix its calls with the lost ones."""
    text = _text(value)
    return text if text and text.isprintable() and text != LOST_CALL else None


def _count(value: object, low: int = 0, high: int = MAX_COUNT) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return None


_NONE = object()  # a `session_end` that has no `lost` at all


def _unreadable_is_one(event: dict[str, Any], name: str) -> int:
    """The count that `event` gives as `name`: 0 when there is none, and 1 when there is one that
    cannot be read."""
    if name not in event:
        return 0
    return _count(event[name]) or (0 if event[name] == 0 and type(event[name]) is int else 1)


def _lost_client(value: object) -> int:
    """What `session_end` gives as `lost.client`: the count, 0 when it tells none, and 1 when
    it is there and cannot be read, which is a reason to say that something may be lost."""
    if value is _NONE:
        return 0
    if not isinstance(value, dict):
        return 1
    if "client" not in value:
        return 0
    count = _count(value["client"])
    return 1 if count is None else count


def passed_on(guard: str | None) -> bool:
    """Whether a call was passed on to the server, by what the guard decided about it (None
    when it decided nothing). The answer to any other call, when it has one, is the proxy's
    own. With `PASSED_ON` this is the one definition for whatever counts such calls."""
    return guard not in NOT_PASSED_ON


def _guard_word(event: dict[str, Any]) -> str | None:
    """The `guard` of an event when it is one of the recorder's three words, else None."""
    word = event.get("guard")
    return word if isinstance(word, str) and word in GUARD_WORDS else None


def _guard_cause(event: dict[str, Any]) -> str | None:
    """The cause of a refused event: one of the recorder's causes, `other` for any other
    value, None without one."""
    cause = event.get("cause")
    if cause is None:
        return None
    return cause if isinstance(cause, str) and cause in GUARD_CAUSES else OTHER


def _outside_call(event: dict[str, Any]) -> bool:
    """Whether an event can be a `tools/call` line of the client that the recorder did not
    write as a request: an `other` event of the client. The guard holds and confirms nothing
    but `tools/call` lines, so a word on a request of another method, a notification or an
    answer is not of a call."""
    return event.get("kind") == "other" and event.get("from") == "client"


def _write_flag(kind: object) -> int | None:
    return {"write": 1, "read": 0}.get(kind) if isinstance(kind, str) else None


# Reading files


def _lines(handle: Any) -> Iterator[bytes | None]:
    """The lines of a binary file; None for a line over the cap, which is never held whole."""
    while True:
        chunk = handle.readline(MAX_LINE_BYTES + 1)
        if not chunk:
            return
        if len(chunk) > MAX_LINE_BYTES and not chunk.endswith(b"\n"):
            while True:
                rest = handle.readline(MAX_LINE_BYTES)
                if not rest or rest.endswith(b"\n"):
                    break
            yield None
            continue
        yield chunk


def _event(line: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


@dataclass(slots=True)
class _Tool:
    first: str | None = None
    last: str | None = None
    calls: int = 0
    errors: int = 0
    listed: int = 0
    write: int | None = None
    listing: tuple[str, str, int] | None = None  # (t, session, seq) of the latest listing
    call_write: int | None = None  # the class on the most recent call that has one
    call_key: tuple[str, str, int] | None = None

    def touch(self, moment: str | None) -> None:
        if moment is not None:
            self.first = moment if self.first is None else min(self.first, moment)
            self.last = moment if self.last is None else max(self.last, moment)


@dataclass(slots=True)
class _Call:
    seq: int
    tool: str
    t: str | None
    args_hash: str | None
    is_write: int | None
    guard: str | None = None
    guard_cause: str | None = None
    ok: int | None = None
    ms: int | None = None
    bytes: int | None = None
    error_code: int | None = None
    # what is known about the text of an error (see `_text_facts`); the text itself is never held
    words: int | None = None
    names_tool: bool | None = None
    names_param: bool | None = None


@dataclass(slots=True)
class _Open:
    method: str
    call: _Call | None = None


@dataclass
class _Session:
    """What one session file adds up to.

    `guarded` holds each name of a guarded tool and whether a tool list read so far names it.
    `late` is True when a name was added after a tool list, which was then not compared with it.
    `doubt` is True when something read so far leaves a doubt that every held and confirmed call is
    on the record, other than what a field of its own says (see `guard_whole`).
    """

    id: str
    started: str | None = None
    ended: str | None = None
    end_reason: str | None = None
    last_event: str | None = None
    stopped_client: str | None = None
    stopped_server: str | None = None
    responses: int = 0
    unpaired: int = 0
    guard: int = 0
    stdio: bool = False
    tool_lists: int = 0
    guard_unwritten: int = 0
    says_unsaid: bool = False  # the closing event has a `guard_unsaid`
    unsaid: int = 0  # what the closing event says, or what a recording of before gives reason for
    missed: int = 0
    stopped_notes: int = 0
    cut: bool = False
    guard_passed_on: int | None = None
    held_outside: int = 0
    confirmed_outside: int = 0
    doubt: bool = False
    guard_other: dict[str, int] = field(default_factory=dict)
    guarded: dict[str, int] = field(default_factory=dict)
    late: bool = False
    client: str | None = None
    client_version: str | None = None
    offered: str | None = None
    answered: str | None = None
    calls: list[_Call] = field(default_factory=list)
    listed: set[str] = field(default_factory=set)
    tools: dict[str, _Tool] = field(default_factory=dict)
    lines_skipped: int = 0
    _seqs: set[int] = field(default_factory=set)
    _open: dict[tuple[str, object], _Open] = field(default_factory=dict)
    _initialized: bool = False
    _identified: bool = False
    _ended: bool = False
    _next_seq: int = 0

    @property
    def guard_unsaid(self) -> int:
        """Of a session recorded with the guard on, what gives reason to say that a call that was
        confirmed or let through can be missing from the counts: the `guard_unsaid` of its closing
        event, the requests that a recording started again says were missed, and the note that a
        recording stopped. 0 for a session without the guard, and when there is none. A lost
        message of the server alone is no reason."""
        if not self.guard:
            return 0
        return self.unsaid + self.missed + self.stopped_notes

    @property
    def guard_whole(self) -> int:
        """1 when every call the guard held or confirmed is on the record of this session, else 0:
        the conditions are in the module's docstring. To be read after the last line."""
        passed = self.confirmed_outside + sum(passed_on(call.guard) for call in self.calls)
        return int(
            self.guard == 1
            and self.stdio
            and self.ended is not None
            and self.says_unsaid
            and not self.guard_unsaid
            and not self.guard_unwritten
            and not self.lines_skipped
            and not self.doubt
            and (self.guard_passed_on is None or passed <= self.guard_passed_on)
        )

    @property
    def protocol(self) -> str | None:
        return self.answered or self.offered

    def tool(self, name: str) -> _Tool | None:
        found = self.tools.get(name)
        if found is None and len(self.tools) < MAX_DISTINCT_TOOLS:
            found = self.tools[name] = _Tool()
        return found

    def see(self, event: dict[str, Any]) -> None:
        """Note the time of an accepted event if it is in the recorder's format, and whether its
        `seq` is the next one."""
        if _count(event.get("seq")) != self._next_seq:
            self.doubt = True
        self._next_seq += 1
        moment = _stamp(event.get("t"))
        if moment is not None:
            self.last_event = moment

    def take(self, event: dict[str, Any]) -> bool:
        """Add one event of a known kind; False when it lacks what its kind needs. An accepted
        event that is no row of `calls` and carries `refused` is counted in `guard_other`; one
        that carries `held` or `confirmed` is counted outside the calls when it is an `other`
        event of the client in a session recorded with the guard on.

        So each `other` event of the client with a word of the guard, in such a session, is
        counted once: a lost message told by its word (`reason` `lost`) is a row of `calls` with
        the tool `LOST_CALL` (see `_lost`) and is not counted outside the rows; any other, such
        as a call the recorder wrote as an `other` event because it could not read its line
        plainly, is counted in `held_outside`, `confirmed_outside` or `guard_other`, and so is a
        lost one that cannot be a row."""
        calls = len(self.calls)
        accepted = self._take(event)
        word = _guard_word(event)
        if word is None and "guard" in event:
            self.doubt = True  # a word that is not known
        if not accepted or len(self.calls) != calls:
            return accepted
        if word == "refused":
            cause = _guard_cause(event) or OTHER
            self.guard_other[cause] = self.guard_other.get(cause, 0) + 1
        elif word is not None and self.guard and _outside_call(event):
            if word == "held":
                self.held_outside += 1
            else:
                self.confirmed_outside += 1
        elif word is not None:
            self.doubt = True  # counted nowhere
        return accepted

    def _take(self, event: dict[str, Any]) -> bool:
        kind = event["kind"]
        if self._ended:
            return False
        moment = _stamp(event.get("t"))
        if kind == "request":
            return self._request(event, moment)
        if kind == "response":
            return self._response(event)
        if kind == "tools":
            return self._tools(event, moment)
        if kind == "guard":
            return self._guarded(event.get("tools"))
        if kind == "other":
            return self._lost(event, moment)
        if kind == "note":
            what = event.get("what")
            if what == "recording_started_again":
                missed = _count(event.get("missed"))
                self.missed += 1 if missed is None else missed
                self.doubt = True  # what came before is in another file
            elif what == "recording_stopped":
                self.stopped_notes = 1
            return isinstance(what, str) and what in NOTES
        if kind == "session_end":
            self._ended = True
            self.ended = moment
            if "pairing_stopped" in event:
                self.stopped_client, self.stopped_server = _stopped(event["pairing_stopped"])
            reason = event.get("reason")
            self.end_reason = reason if isinstance(reason, str) and reason in END_REASONS else None
            if self.guard:
                self.guard_passed_on = _count(
                    event.get("guard_passed_on"), high=MAX_GUARD_PASSED_ON
                )
            self.guard_unwritten = _unreadable_is_one(event, "guard_unwritten")
            self.says_unsaid = "guard_unsaid" in event
            if self.says_unsaid:
                self.unsaid = _unreadable_is_one(event, "guard_unsaid")
            else:
                # A recording of before says what it lost only in numbers.
                self.unsaid = int(
                    bool(
                        _lost_client(event.get("lost", _NONE))
                        or _unreadable_is_one(event, "dropped")
                        or self.cut
                    )
                )
        elif kind == "truncated":
            self.cut = True
        return kind != "session_start"

    def _lost(self, event: dict[str, Any], moment: str | None) -> bool:
        """An `other` event. One that tells a lost message of the client with a word of the
        guard, in a session with the guard on, is a call of its own: see `LOST_CALL`. One whose
        `seq` cannot be read, or that comes after the session's bound of calls, is no row and is
        accepted, so that `take` counts its word as it counts the words outside the rows; one
        whose `seq` is a row's already is a copy of that line and is skipped."""
        word = _guard_word(event)
        if (
            word is None
            or not self.guard
            or event.get("reason") != "lost"
            or event.get("from") != "client"
        ):
            return True
        seq = _count(event.get("seq"))
        if seq is not None and seq in self._seqs:
            return False  # a copy of a line that is a row already
        if seq is None or len(self.calls) >= MAX_CALLS_PER_SESSION:
            self.doubt = True
            return True  # no row: `take` counts the word as one outside the rows
        self._seqs.add(seq)
        call = _Call(seq, LOST_CALL, moment, None, None)
        call.guard = word
        if word == "refused":
            call.guard_cause = _guard_cause(event)
        self.calls.append(call)
        return True

    def _request(self, event: dict[str, Any], moment: str | None) -> bool:
        method = event.get("method")
        pair_id = _pair_id(event.get("id"))
        if not isinstance(method, str) or pair_id is None:
            return False
        side = event.get("from")
        key = (side, pair_id[0]) if isinstance(side, str) else None
        if key is not None:
            self._open.pop(key, None)
        if side == "client" and method == "tools/call":
            accepted = self._call(event, moment, key if pair_id[1] else None)
            if accepted:
                self._identify(event)
            return accepted
        if side == "client":
            self._identify(event)
        if side == "client" and method == "initialize" and not self._initialized:
            self._initialized = True
            if key is not None and pair_id[1]:
                self._open[key] = _Open(method)
        return True

    def _identify(self, event: dict[str, Any]) -> None:
        """Take the client's name, version and offered protocol from the first request event
        that has a `client` or a `protocol` field, whatever its method."""
        if self._identified or not ("client" in event or "protocol" in event):
            return
        self._identified = True
        client = event.get("client")
        if isinstance(client, dict):
            self.client = _name_label(client.get("name"))
            self.client_version = _name_label(client.get("version"))
        self.offered = _protocol_label(event.get("protocol"))

    def _call(
        self, event: dict[str, Any], moment: str | None, key: tuple[Any, object] | None
    ) -> bool:
        tool = _tool_name(event.get("tool"))
        seq = _count(event.get("seq"))
        if tool is None or seq is None or seq in self._seqs:
            return False
        if len(self.calls) >= MAX_CALLS_PER_SESSION:
            return False
        self._seqs.add(seq)
        call = _Call(
            seq, tool, moment, _text(event.get("args_hash")), _write_flag(event.get("class"))
        )
        call.guard = _guard_word(event)
        if call.guard == "refused":
            call.guard_cause = _guard_cause(event)
        elif call.guard is not None and call.args_hash is None:
            self.doubt = True  # no other call can be matched with it
        self.calls.append(call)
        stat_ = self.tool(tool)
        if stat_ is not None:
            stat_.calls += 1
            stat_.touch(moment)
            key_ = (moment or "", self.id, seq)
            if call.is_write is not None and (stat_.call_key is None or key_ > stat_.call_key):
                stat_.call_key, stat_.call_write = key_, call.is_write
        if key is not None:
            self._open[key] = _Open("tools/call", call)
        return True

    def _response(self, event: dict[str, Any]) -> bool:
        pair_id = _pair_id(event.get("id"))
        if pair_id is None:
            return False
        self.responses += 1
        word = event.get("unpaired")
        if isinstance(word, str) and word in UNPAIRED:
            self.unpaired += 1
        side = event.get("from")
        requester = _ANSWERS.get(side) if isinstance(side, str) else None
        entry = self._open.get((requester, pair_id[0])) if pair_id[1] else None
        if entry is None or "unpaired" in event or event.get("method") != entry.method:
            return True
        call = entry.call
        if call is not None and event.get("tool") != call.tool:
            return True
        del self._open[(requester, pair_id[0])]
        flag = event.get("ok")
        ok = flag if isinstance(flag, bool) else None
        if call is None:
            if ok:
                self.answered = _protocol_label(event.get("protocol"))
            return True
        if side == "proxy" and call.guard == "confirmed":
            call.guard, call.guard_cause = "refused", "not_recorded"  # it was not sent
        call.ok = None if ok is None else int(ok)
        call.ms = _count(event.get("ms"))
        call.bytes = _count(event.get("bytes"))
        error = event.get("error")
        if isinstance(error, dict):
            call.error_code = _count(error.get("code"), -MAX_ERROR_CODE, MAX_ERROR_CODE)
            if ok is False:
                call.words, call.names_tool, call.names_param = _text_facts(error)
        if ok is False:
            found = self.tools.get(call.tool)
            if found is not None:
                found.errors += 1
        return True

    def _tools(self, event: dict[str, Any], moment: str | None) -> bool:
        if "tools" not in event:
            return False
        listed = event["tools"]
        if not isinstance(listed, list):
            return True
        self.tool_lists += 1
        self._mark_listed(listed)
        seq = _count(event.get("seq"), -1) or 0
        key = (moment or "", self.id, seq)
        dropped = False
        for entry in listed[:MAX_TOOLS]:
            name = _tool_name(entry.get("name")) if isinstance(entry, dict) else None
            if name is None:
                continue
            if name not in self.listed and len(self.listed) >= MAX_SESSION_TOOLS:
                dropped = True
                continue
            found = self.tool(name)
            if found is None:
                continue
            self.listed.add(name)
            write = _write_flag(entry.get("class"))
            found.listed = 1
            found.touch(moment)
            if found.listing is None or key > found.listing:
                found.listing, found.write = key, write
        return not dropped

    def _mark_listed(self, entries: list[Any]) -> None:
        """Mark the guarded tools that `entries` name: every entry, by its exact `name`."""
        if not self.guarded:
            return
        for entry in entries:
            name = entry.get("name") if isinstance(entry, dict) else None
            if isinstance(name, str) and name in self.guarded:
                self.guarded[name] = 1

    def _guarded(self, names: object) -> bool:
        if not isinstance(names, list):
            return False
        dropped = False
        for value in names:
            name = _text(value)
            if not name or name == LOST_CALL or name in self.guarded:
                continue
            if len(self.guarded) >= MAX_SESSION_GUARDED:
                dropped = True
            else:
                self.guarded[name] = 0
                self.late = self.late or self.tool_lists > 0
        return not dropped


def _cause(side: object) -> str | None:
    """The cause word of one side of `pairing_stopped`: None while pairing ran, a fixed word."""
    if side is None:
        return None
    cause = side.get("cause") if isinstance(side, dict) else None
    return cause if isinstance(cause, str) and cause in CAUSES else OTHER


def _stopped(value: object) -> tuple[str | None, str | None]:
    if not isinstance(value, dict):
        return OTHER, OTHER
    return (
        _cause(value["client"]) if "client" in value else OTHER,
        _cause(value["server"]) if "server" in value else OTHER,
    )


def _pair_id(value: object) -> tuple[object, bool] | None:
    """A request or response id as `(key, pairable)`; None when it is not an id at all.

    The recorder numbers ids it cannot count any further as "#?"; two different requests share
    that written id, so it is never used to pair.
    """
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    if isinstance(value, str) and (len(value) > MAX_NAME or _text(value) is None):
        return None
    return value, value != "#?"


def _read(handle: Any, name: str) -> _Session | None:
    """The session in an open file; None when the file is not an acceptable session file.

    A file with a name of a guarded tool after a tool list is read again with every such name
    known from the start, so that each list is compared with all of them. It ends: a name is
    added by each reading that asks for another, and a session has a bounded number of them.
    """
    session = _read_once(handle, name, ())
    while session is not None and session.late:
        known = tuple(session.guarded)
        handle.seek(0)
        session = _read_once(handle, name, known)
    return session


def _read_once(handle: Any, name: str, known: tuple[str, ...]) -> _Session | None:
    """One reading of the file from where `handle` stands, with `known` names of guarded tools."""
    session: _Session | None = None
    skipped = 0
    for line in _lines(handle):
        if line is None:
            skipped += 1
            continue
        if not line.strip():
            continue
        event = _event(line)
        if event is None:
            skipped += 1
            continue
        if session is None:
            version = event.get("v")
            acceptable = (
                event.get("kind") == "session_start"
                and type(version) is int
                and version == FORMAT_VERSION
                and event.get("session") == name
            )
            if not acceptable:
                return None
            session = _Session(name, started=_stamp(event.get("t")))
            session.guarded = dict.fromkeys(known, 0)
            session.guard = 1 if event.get("guard") is True else 0
            session.stdio = event.get("transport") == "stdio"
            session.see(event)
            continue
        kind = event.get("kind")
        if (
            not isinstance(kind, str)
            or kind not in KINDS
            or event.get("session") != name
            or not session.take(event)
        ):
            skipped += 1
        else:
            session.see(event)
    if session is not None:
        session.lines_skipped = skipped
    return session


def _open_regular(path: Path) -> Any:
    """The file opened for reading, or None when it is not a regular file (never a symlink)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            return None
        return os.fdopen(descriptor, "rb")
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise


def is_session_file(name: str) -> bool:
    """Whether an entry of the sessions folder is a session file, by its name alone."""
    return name.endswith(".jsonl") and len(name) > len(".jsonl")


def _session_files(directory: Path) -> tuple[list[str], int]:
    """The first MAX_FILES session file names in sorted order, and how many came after."""
    total = 0
    sessions = directory / "sessions"
    if not sessions.exists() and not sessions.is_symlink():
        return [], 0

    def names() -> Iterator[str]:
        nonlocal total
        with os.scandir(sessions) as entries:
            for entry in entries:
                if is_session_file(entry.name):
                    total += 1
                    yield entry.name

    chosen = heapq.nsmallest(MAX_FILES, names())
    return chosen, total - len(chosen)


def _digest(entries: Iterable[tuple[str, tuple[int, int] | None]]) -> str:
    """The SHA-256, in hex, of names, each with its size and permission bits, in the order given.
    A name is its bytes from `os.fsencode` after their length; a size and its bits are a flag
    byte, eight bytes and four bytes, or the flag alone for the marker (None), so no two lists
    give the same bytes."""
    digest = hashlib.sha256()
    for name, measured in entries:
        encoded = os.fsencode(name)
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        if measured is None:
            digest.update(b"\x00")
        else:
            size, bits = measured
            digest.update(b"\x01" + size.to_bytes(8, "big") + bits.to_bytes(4, "big"))
    return digest.hexdigest()


def _measured(path: Path) -> tuple[int, int] | None:
    """The size and permission bits of a file by `lstat`; None when it cannot be stat'ed."""
    try:
        found = os.lstat(path)
    except OSError:
        return None
    return found.st_size, stat.S_IMODE(found.st_mode)


def _built_from(directory: Path, names: list[str], over: int) -> tuple[int, str]:
    sessions = directory / "sessions"
    return len(names) + over, _digest((name, _measured(sessions / name)) for name in names)


def built_from(directory: Path) -> tuple[int, str]:
    """The row of the table `built_from` for the sessions folder of `directory` as it is now:
    how many session files it holds and the digest of the names, sizes and permission bits of
    those the index reads. No sessions folder is a folder with no file. Raises `OSError` when
    the folder cannot be listed."""
    directory = Path(directory)
    return _built_from(directory, *_session_files(directory))


def _load(directory: Path, file_name: str) -> _Session | None:
    """The session of one file, or None when the file is skipped, whatever went wrong."""
    stem = file_name[: -len(".jsonl")]
    if _text(file_name) is None:
        return None
    try:
        handle = _open_regular(directory / "sessions" / file_name)
        if handle is None:
            return None
        with handle:
            return _read(handle, stem)
    except Exception:
        return None


def _merge(merged: dict[str, _Tool], session: _Session) -> None:
    """Add the tool totals of one session to the totals over the sessions read so far."""
    for name, tool in session.tools.items():
        into = merged.get(name)
        if into is None:
            if len(merged) >= MAX_DISTINCT_TOOLS:
                continue
            into = merged[name] = _Tool()
        into.touch(tool.first)
        into.touch(tool.last)
        into.calls += tool.calls
        into.errors += tool.errors
        into.listed = max(into.listed, tool.listed)
        if tool.listing is not None and (into.listing is None or tool.listing > into.listing):
            into.listing, into.write = tool.listing, tool.write
        if tool.call_key is not None and (into.call_key is None or tool.call_key > into.call_key):
            into.call_key, into.call_write = tool.call_key, tool.call_write


def _insert_session(connection: sqlite3.Connection, session: _Session) -> None:
    errors = sum(1 for call in session.calls if call.ok == 0)
    connection.execute(
        _INSERT_SESSION,
        (
            session.id,
            session.started,
            session.ended,
            session.client,
            session.client_version,
            session.protocol,
            len(session.calls),
            errors,
            session.end_reason,
            session.last_event,
            session.stopped_client,
            session.stopped_server,
            session.responses,
            session.unpaired,
            session.guard,
            session.tool_lists,
            session.guard_unwritten,
            session.guard_unsaid,
            session.guard_passed_on,
            session.held_outside,
            session.confirmed_outside,
            session.guard_whole,
        ),
    )
    connection.executemany(
        _INSERT_GUARD_OTHER,
        ((session.id, cause, n) for cause, n in sorted(session.guard_other.items())),
    )
    connection.executemany(
        _INSERT_SESSION_TOOL, ((session.id, name) for name in sorted(session.listed))
    )
    connection.executemany(
        _INSERT_GUARDED_TOOL,
        ((session.id, name, listed) for name, listed in sorted(session.guarded.items())),
    )
    connection.executemany(
        _INSERT_CALL,
        (
            (
                session.id,
                call.seq,
                call.tool,
                call.ok,
                call.ms,
                call.bytes,
                call.error_code,
                call.is_write,
                0 if call.guard is None else 1,
                None if call.guard is None else int(call.guard == "confirmed"),
                call.guard,
                call.guard_cause,
                call.args_hash,
                call.t,
            )
            for call in session.calls
        ),
    )


def _tool_write(tool: _Tool) -> int | None:
    """The class of a listed tool comes from its latest listing, else from its latest call."""
    return tool.write if tool.listing is not None else tool.call_write


def _insert_tools(connection: sqlite3.Connection, tools: dict[str, _Tool]) -> None:
    connection.executemany(
        _INSERT_TOOL,
        (
            (name, t.first, t.last, t.calls, t.errors, t.listed, _tool_write(t))
            for name, t in sorted(tools.items())
        ),
    )


def _build(
    path: Path,
    directory: Path,
    names: list[str],
    listed: tuple[int, str],
    result: ReindexResult,
) -> None:
    """Write the index to `path` in one transaction, one session at a time.

    A session's rows are inserted right after its file is read and the session is then
    dropped, so only the totals per tool outlive a file.
    """
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.execute("PRAGMA journal_mode = OFF")
        connection.execute("BEGIN")
        for statement in SCHEMA:
            connection.execute(statement)
        merged: dict[str, _Tool] = {}
        for file_name in names:
            session = _load(directory, file_name)
            if session is None:
                result.files_skipped += 1
                continue
            _insert_session(connection, session)
            _merge(merged, session)
            result.sessions += 1
            result.calls += len(session.calls)
            result.lines_skipped += session.lines_skipped
        _insert_tools(connection, merged)
        connection.execute(_INSERT_BUILT_FROM, listed)
        result.tools = len(merged)
        connection.execute(_SET_VERSION)
        connection.execute("COMMIT")
    finally:
        connection.close()


def reindex(directory: Path) -> ReindexResult:
    """Rebuild `<directory>/index.db` from `<directory>/sessions/*.jsonl`.

    Raises `ReindexError` and nothing else, with a fixed sentence: the directory cannot be
    read, the index cannot be written, or the build failed in a way not named. The previous
    index is then untouched and no temporary file of this build is left.

    The temporary file is created before the session files are listed, and its modification
    time, read from the file system, is the one the finished index carries. The `built_from` row
    is taken when the files are listed, before any is read.
    """
    directory = Path(directory)
    try:
        if not directory.is_dir():
            raise ReindexError(CANNOT_READ)
    except OSError:
        raise ReindexError(CANNOT_READ) from None
    temporary = directory / f".index-{os.getpid()}-{secrets.token_hex(6)}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _PRIVATE_FILE)
    except OSError:
        raise ReindexError(CANNOT_WRITE) from None
    try:
        try:
            begun = os.fstat(descriptor).st_mtime_ns
        finally:
            os.close(descriptor)
        try:
            names, over = _session_files(directory)
            listed = _built_from(directory, names, over)
        except OSError:
            raise ReindexError(CANNOT_READ) from None
        result = ReindexResult(files_skipped=over, over_cap=over)
        _build(temporary, directory, names, listed, result)
        os.utime(temporary, ns=(begun, begun))
        os.replace(temporary, directory / "index.db")
    except ReindexError:
        raise
    except (OSError, sqlite3.Error):
        raise ReindexError(CANNOT_WRITE) from None
    except Exception:
        raise ReindexError(FAILED) from None
    finally:
        temporary.unlink(missing_ok=True)
    return result


def open_index(path: Path | str, *, busy_wait_s: float = 1.0) -> sqlite3.Connection:
    """The index at `path`, opened read-only and checked; for any file content it raises only
    `IndexUnavailable` (the file cannot be used) or `IndexLocked` (a subclass: another process
    holds the database; the wait is bounded by `busy_wait_s`).

    Nothing is opened that could block or be created: the path must be a regular file by
    `os.lstat` (a symlink, directory, pipe or socket is refused) and is opened with `mode=ro`.
    The database must carry `SCHEMA_VERSION`, hold `sessions`, `calls`, `tools_seen`,
    `session_tools`, `guard_other`, `guarded_tools` and `built_from` as ordinary tables, and hold
    no view and
    no trigger at all; it may hold other tables, and the columns of the tables are the reader's
    concern. The returned connection cannot load extensions and aborts any statement once the
    connection has run `MAX_QUERY_STEPS` virtual-machine steps: the abort surfaces as
    `sqlite3.OperationalError` ("interrupted") from the query that crossed the limit.
    """
    connection = None
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise IndexUnavailable(UNUSABLE)
        uri = f"{Path(path).absolute().as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=max(0.0, float(busy_wait_s)))
        _limit(connection)
        connection.execute(_TRUSTED_SCHEMA_OFF)
        row = connection.execute(_GET_VERSION).fetchone()
        if row is None or row[0] != SCHEMA_VERSION:
            raise IndexUnavailable(UNUSABLE)
        if not _has_expected_schema(connection):
            raise IndexUnavailable(UNUSABLE)
        return connection
    except IndexUnavailable:
        _close(connection)
        raise
    except sqlite3.OperationalError as error:
        _close(connection)
        code = getattr(error, "sqlite_errorcode", None)  # absent on errors Python raises itself
        if code is not None and code & 0xFF in (5, 6):
            raise IndexLocked(LOCKED) from None
        raise IndexUnavailable(UNUSABLE) from None
    except Exception:
        _close(connection)
        raise IndexUnavailable(UNUSABLE) from None


def _close(connection: sqlite3.Connection | None) -> None:
    if connection is not None:
        try:
            connection.close()
        except sqlite3.Error:
            pass


def _limit(connection: sqlite3.Connection) -> None:
    """No extension loading, and an abort after MAX_QUERY_STEPS virtual-machine steps."""
    if hasattr(connection, "enable_load_extension"):
        connection.enable_load_extension(False)
    interval = 10_000
    budget = [max(1, MAX_QUERY_STEPS // interval)]

    def tick() -> int:
        budget[0] -= 1
        return 1 if budget[0] < 0 else 0

    connection.set_progress_handler(tick, interval)


def _has_expected_schema(connection: sqlite3.Connection) -> bool:
    kinds: dict[str, str] = {}
    for kind, name, sql in connection.execute(_SCHEMA_ROWS):
        if kind in ("view", "trigger"):
            return False
        if kind == "table":
            kinds[name] = sql or ""
    for name in TABLE_NAMES:
        sql = kinds.get(name)
        if sql is None or sql.lstrip().upper().startswith("CREATE VIRTUAL"):
            return False
    return True


def error_facts(
    directory: Path,
) -> Iterator[tuple[str, int | None, bool | None, bool | None]]:
    """For each call that was passed on to the server and answered with an error, in the order of
    the session files and of the calls in each: the tool, the number of words of the error's text,
    and whether the text names a tool other than the called one and whether it names a parameter;
    None for each of the three that the recording does not hold.

    The session files are read as `reindex` reads them (the same files, the same checks, one
    session in memory at a time) and nothing is written. Only a tool name the index accepts, a
    count and the two facts leave this function: the text of a kept message is counted and
    dropped. A folder that cannot be listed raises `OSError`; a file that cannot be read is
    skipped, as `reindex` skips it.
    """
    names, _ = _session_files(directory)
    for name in names:
        session = _load(directory, name)
        if session is None:
            continue
        for call in session.calls:
            if call.ok == 0 and passed_on(call.guard):
                yield call.tool, call.words, call.names_tool, call.names_param
