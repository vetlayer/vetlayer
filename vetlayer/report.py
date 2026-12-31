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
outside every window and inside the report without one. Section 6 goes by sessions too: a tool
is listed when a session in scope has a `session_tools` row for it, and is never called when no
call in scope names it.

The guard. A call the proxy's guard held or refused was not passed on to the server. Sections 1 to 5
and 7 count the calls that were passed on: the rows of `calls` whose `guard` is NULL or `confirmed`,
and in section 1 also the calls confirmed on lines not recorded as a request, each as one with no
recorded response (see `totals`). Sections 2 to 7 need a call's tool or its place among the others,
which such a line does not have, and count the rows alone (section 6 counts held and refused rows as
calls too); when there are such calls, the text says so under section 1 and at the head of each of
these sections, and section 6 says so also when the only such lines are of held calls. Section 2
counts the rows of lost confirmed calls too (the tool `<lost>`, below), and section 4 counts their
sessions among those with a call passed on; sections 3, 5 and 7 leave them out, for such a row has
no tool and no place among the others, and section 6 leaves out a lost call of any word, held,
confirmed or refused, for its tool is not on record. Whenever a lost confirmed call is in scope, a
sentence under section 1 says which sections count such calls and which do not, and the line at the
head of sections 3, 5 and 7 counts them among the calls those sections leave out, also when they are
the only ones, and that of section 3 says that no pair or triple is counted across one, that of
section 7 that a run ends at one; the line at the head of section 2 and of section 4, which prints
when they leave out other calls, says that they count them. Section 6's line names the lost calls of
every word, also when they are all it leaves out, and says that a tool it lists may have been
called. Section 1 and the scope lines also speak of the calls passed on that the guard's count has
and the recording does not show as calls passed on (`not_recorded` of the guard's count), for their
lines were written as another kind of event, were lost with no word of the guard or with a word that
could not be written, or were left out by the index: section 1 gives their number, the sections that
count the rows count them among the calls they leave out, and the sentences of section 9 on calls to
write tools say they are not judged there. A call is recorded before it is written to the server, so
one whose write failed counts as passed on. Over stdio a session with the guard on has at most one:
its lines are written to the server one by one, no batch with a call is passed on, and nothing is
written to it after a write to it failed. With `require_recording` a `confirmed` call that has no
response may have been refused, when the flush of its file failed. So the section "The guard" has a
sentence when the recording has no response that can be matched to a confirmed call of the rows,
because there is none or it is unpaired (`confirmed_no_response` in the JSON counts them). One that
the proxy answered itself was not sent, and the index has it as refused. A held one that was refused
in that way counts as held. A call is passed on whether or not the recorder could take its message,
unless the config of a proxy over HTTP has `require_recording`: one that it could not take is told
by its word alone, as below. Over HTTP a session can have more: each confirmed call whose connection
to the server failed. A held or refused call is counted in a line of its own in the totals and in
the section "The guard", so that a held call does not read as a tool error, nor a held call and the
call that confirms it as a repeated call. A call that was held in one session and confirmed in
another, by the same caller, counts in its own session as one that was never confirmed. A call that
the guard decided about and that was lost, for it did not fit in a recording, is told by its word
alone, and the report counts it under that word as a call of the tool `<lost>`, which is no tool: a
confirmed one is among the calls passed on, with no response; it is in no pair, triple or run and is
no last call, so a pair or triple across it is not counted and a session that ends with it does not
end in an error; and as it has no tool and no arguments on record, it counts among the held calls
never confirmed as a call on a line not recorded as a request does (below). A recording says that
its counts are not complete (`session_end.guard_unwritten`) when it could not write such a word;
those sessions are counted. A call that was lost with no word is not counted. The report says so,
whatever the transport, only when a session in scope that ran with the guard lost something of the
client without a word (`session_end.guard_unsaid`), missed requests or stopped recording; a lost
message of the server alone is no reason, for the sentence is about calls that are missing. When the
guard's count states a difference in the same report and a session that lost something with no word
has the count itself (`unsaid_sessions_with_count`), the sentence says that the guard's own count
has such a call when it was a call passed on in a session with the count. A session that has no
closing line gets a sentence of its own, that it is counted as far as it was written. Section 6
takes a tool for called when any call names it, held and refused ones included, and section 8 counts
the proxy's own answers among the responses. When a session in scope ran with the guard on, the
sentences say what is counted (`GUARDED_SENTENCES`, `GUARDED_HEADINGS`); without one the report has
no word of it but the one sentence of section 9. That section also names the tools of the guard list
that no recorded tool list of their session names, over the sessions that hold a recorded tool list;
a session without one shows nothing about them and is only counted. A guarded tool that no tool list
names can still have calls: the recorder writes its name on them, so its row in "The guard" counts
them, and it stays in that list.

A call the guard held or confirmed on a line the recorder could not write as a request is an `other`
event of the client that carries the guard's word and no tool; the index counts such events per
session (`held_outside_calls`, `confirmed_outside_calls`). The report counts them with the others: a
confirmed one is a call passed on in the totals, and both are among the guard's held and confirmed
calls, in a line of their own beside the table per tool. A lost call told by its word, a row of the
tool `<lost>`, has no tool and no arguments on record either, and counts as such a call does here. A
held call with no later confirmed call is counted as never confirmed only when no call confirmed in
its session can have settled it, whichever call that was (see `_never_confirmed`); a held call that
one may have settled is counted apart, as one whose confirmation is not known, and so is a call of
either kind held in a session with a confirmed call. A call of either kind held in a session with no
confirmed call was never confirmed. In a session over stdio with every held and confirmed call on
record (`sessions.guard_whole`), each confirmed call used up one held call, so its range ends at its
held calls less its confirmed ones when that is lower, and where nothing is left between the two
ends the count is exact. Whenever that brought the upper end down, the report says why, in one
sentence beside a range that is left and in a paragraph of its own for a count that became exact;
that paragraph speaks of such sessions alone, for a session of another kind in scope can have a
caveat of its own. A held call counted as never confirmed may have been confirmed by a call that is
not on record, and the report says so, a sentence for each reason, when a session in scope says its
counts are not complete (a word it could not write), lost calls with no word of the guard, or has no
closing line (a call after its last line), and only when such a session has a held call of its own
counted as never confirmed. When a session ends, the proxy writes its guard's own count of the calls
it passed on, the calls it neither held nor refused (`sessions.guard_passed_on`); over HTTP that is
of the calls that belong to the recording. Per session in scope that has it, the report compares it
with the calls it counts as passed on there, the rows passed on and the confirmed calls outside
them, and states how many more the guard counted and how many more the recording shows; for a
session without the count it states no difference and only counts the session.
"""

import heapq
import json
import os
import re
import sqlite3
import textwrap
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from vetlayer.index import (
    CANNOT_READ,
    CAUSES,
    LOCKED,
    LOST_CALL,
    MAX_COUNT,
    MAX_FILES,
    OTHER,
    OVER_CAP,
    UNUSABLE,
    IndexLocked,
    IndexUnavailable,
    ReindexError,
    built_from,
    is_session_file,
    open_index,
    passed_on,
    reindex,
)
from vetlayer.record import (
    GUARD_CAUSES,
    GUARD_WORDS,
    MAX_GUARD_PASSED_ON,
    UNLISTED,
    is_plain_identity,
)

__all__ = [
    "LOCKED",
    "NO_SESSION",
    "NoSessionError",
    "Report",
    "ReportError",
    "SinceError",
    "Source",
    "build_data",
    "empty_data",
    "files_left_out",
    "files_left_out_line",
    "guard",
    "last_call_errors",
    "left_out_line",
    "make_report",
    "never_called",
    "open_recordings",
    "open_recordings_counted",
    "over_cap_line",
    "pairing",
    "parse_since",
    "render_json",
    "render_text",
    "repeated_calls",
    "sequences",
    "session_count",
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


# What a command that needs a recorded session says of a directory without one. `make_report` gives
# the empty report for it.
NO_SESSION = (
    "no recorded session could be read; give the directory that has the sessions folder in it, "
    "and check that its files can be read."
)


class ReportError(Exception):
    """The report cannot be made; the message is a fixed sentence."""


class NoSessionError(ReportError):
    """The directory has no recorded session; the message is `NO_SESSION`. `files` is how many
    session files the sessions folder holds and `files_read` how many of them the index reads,
    every one of those left out (both 0 without any)."""

    def __init__(self, files: int = 0, files_read: int = 0) -> None:
        super().__init__(NO_SESSION)
        self.files = files
        self.files_read = files_read


CLIENT_USAGE = (
    "--client must be 1 to 64 characters: letters, digits, spaces and . _ / + ( ) -, "
    "starting with a letter or digit."
)


class ClientError(ReportError):
    """`--client` is not a name the recorder could have written; the message is a fixed sentence."""


class SinceError(ReportError):
    """`--since` is not in an accepted form; the message is a fixed sentence."""


def _stamp(moment: datetime) -> str:
    """A moment in the recorder's timestamp format, to the millisecond."""
    moment = moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
        f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
        f".{moment.microsecond // 1000:03d}Z"
    )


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

# The sessions in scope are the window and, when one is given, the client. The four placeholders
# are bound with `Source.scope`: `(since, since, client, client)`. `client` is bound, never
# formatted into the SQL, and is matched exactly.
# The match ignores how the column is declared: only a text value, compared byte for byte.
_IN_WINDOW = (
    "(? IS NULL OR last_event >= ?) AND "
    "(? IS NULL OR (typeof(client) = 'text' AND client = ? COLLATE BINARY))"
)
_ANY_SESSION = "SELECT EXISTS (SELECT 1 FROM sessions)"
_ALL_SESSIONS = "SELECT COUNT(*) FROM sessions"
_SESSION_COUNT = f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW}"
# Sessions of the window with no recorded client name (NULL: the recording holds no name the
# recorder kept), and those with a client that is not text.
_WITHOUT_CLIENT = (
    "SELECT COUNT(*) FROM sessions WHERE (? IS NULL OR last_event >= ?) AND client IS NULL"
)
_ODD_CLIENT = (
    "SELECT COUNT(*) FROM sessions WHERE (? IS NULL OR last_event >= ?) "
    "AND client IS NOT NULL AND typeof(client) <> 'text'"
)
_SESSION_SPAN = (
    "SELECT MIN(started), MAX(started) FROM sessions "
    f"WHERE {_IN_WINDOW} AND typeof(started) = 'text'"
)
# `calls` is the outer loop so that its primary key (session, seq) gives the order without a sort.
_CALLS = (
    "SELECT c.session, c.seq, c.tool, c.ok, c.is_write, c.args_hash, c.guard, c.guard_cause,"
    " s.guard FROM calls AS c "
    "CROSS JOIN sessions AS s ON s.id = c.session "
    "WHERE (? IS NULL OR s.last_event >= ?) AND "
    "(? IS NULL OR (typeof(s.client) = 'text' AND s.client = ? COLLATE BINARY)) "
    "ORDER BY c.session, c.seq"
)
_PAIRING = (
    "SELECT id, pairing_stopped_client, pairing_stopped_server, responses, unpaired FROM sessions "
    f"WHERE {_IN_WINDOW}"
)
_ORPHANS = (
    "SELECT COUNT(*) FROM calls AS c "
    "WHERE NOT EXISTS (SELECT 1 FROM sessions AS s WHERE s.id = c.session)"
)
_LISTED = (
    "SELECT DISTINCT t.name FROM session_tools AS t CROSS JOIN sessions AS s ON s.id = t.session "
    "WHERE (? IS NULL OR s.last_event >= ?) AND "
    "(? IS NULL OR (typeof(s.client) = 'text' AND s.client = ? COLLATE BINARY))"
)
_ORPHAN_LISTINGS = (
    "SELECT COUNT(*) FROM session_tools AS t "
    "WHERE NOT EXISTS (SELECT 1 FROM sessions AS s WHERE s.id = t.session)"
)

_GUARD_SESSIONS = (
    f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW} AND typeof(guard) = 'integer' AND guard = 1"
)
_GUARD_INCOMPLETE = (
    f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW} AND typeof(guard) = 'integer' AND guard = 1"
    " AND typeof(guard_unwritten) = 'integer' AND guard_unwritten > 0"
)
_GUARD_UNSAID = (
    f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW} AND typeof(guard) = 'integer' AND guard = 1"
    " AND (typeof(guard_unsaid) != 'integer' OR guard_unsaid > 0)"
)
_GUARD_OPEN = (
    f"SELECT COUNT(*) FROM sessions WHERE {_IN_WINDOW} AND typeof(guard) = 'integer' AND guard = 1"
    " AND ended IS NULL"
)
# The sessions of each reason a confirmation may be nowhere on record, by id.
_GUARD_REASON_IDS = {
    key: query.replace("SELECT COUNT(*)", "SELECT id", 1)
    for key, query in (
        ("incomplete_sessions", _GUARD_INCOMPLETE),
        ("unsaid_sessions", _GUARD_UNSAID),
        ("open_sessions", _GUARD_OPEN),
    )
}
_GUARD_OTHER = (
    "SELECT g.cause, g.n FROM guard_other AS g CROSS JOIN sessions AS s ON s.id = g.session "
    "WHERE (? IS NULL OR s.last_event >= ?) AND "
    "(? IS NULL OR (typeof(s.client) = 'text' AND s.client = ? COLLATE BINARY))"
)
_ORPHAN_GUARD_OTHER = (
    "SELECT COUNT(*) FROM guard_other AS g "
    "WHERE NOT EXISTS (SELECT 1 FROM sessions AS s WHERE s.id = g.session)"
)
# The guard's own count of calls passed on, the calls it held or confirmed on lines that are no
# rows of `calls`, and whether every held and confirmed call is on record, per session recorded with
# the guard on.
_GUARD_COUNTS = (
    "SELECT id, guard_passed_on, held_outside_calls, confirmed_outside_calls, guard_whole"
    f" FROM sessions WHERE {_IN_WINDOW} AND typeof(guard) = 'integer' AND guard = 1"
)
_LISTS_RECORDED = "typeof(tool_lists) = 'integer' AND tool_lists > 0"
_GUARD_SESSIONS_WITH_LIST = f"{_GUARD_SESSIONS} AND {_LISTS_RECORDED}"
# Leaves out the names whose `listed` is 1; a value that is neither 0 nor 1 is a row not used.
_GUARDED_NOT_LISTED = (
    "SELECT DISTINCT g.name, g.session, g.listed FROM sessions AS s "
    "CROSS JOIN guarded_tools AS g ON g.session = s.id "
    "WHERE (? IS NULL OR s.last_event >= ?) AND "
    "(? IS NULL OR (typeof(s.client) = 'text' AND s.client = ? COLLATE BINARY)) "
    "AND typeof(s.guard) = 'integer' AND s.guard = 1 "
    f"AND {_LISTS_RECORDED} AND NOT (typeof(g.listed) = 'integer' AND g.listed = 1)"
)
_ORPHAN_GUARDED_TOOLS = (
    "SELECT COUNT(*) FROM guarded_tools AS g "
    "WHERE NOT EXISTS (SELECT 1 FROM sessions AS s WHERE s.id = g.session)"
)

MAX_SEQUENCES = 1_000_000
_SHIFT = 32


class Call(NamedTuple):
    session: str
    seq: int
    tool: str
    ok: int | None
    is_write: int | None
    args_hash: str | None
    guard: str | None = None  # what the guard decided about the call, if it decided anything
    cause: str | None = None  # why it refused the call: one of the fixed causes, else `other`
    guard_on: bool = False  # the call's session was recorded with the guard on

    @property
    def passed_on(self) -> bool:
        """Whether the call was passed on to the server: the guard did not hold or refuse it."""
        return passed_on(self.guard)


def _guard_cause(word: str) -> str:
    """The cause of a refusal as printed: one of the guard's fixed words, else `other`."""
    return word if word in GUARD_CAUSES else OTHER


def _flag(value: object) -> bool:
    return value is None or (type(value) is int and value in (0, 1))


def _call(row: tuple[Any, ...]) -> Call | None:
    session, seq, tool, ok, is_write, args_hash, guard, cause, guard_on = row
    if (
        isinstance(session, str)
        and type(seq) is int
        and seq >= 0
        and isinstance(tool, str)
        and _flag(ok)
        and _flag(is_write)
        and (args_hash is None or isinstance(args_hash, str))
        and (guard is None or (isinstance(guard, str) and guard in GUARD_WORDS))
        and (cause is None or isinstance(cause, str))
        and _flag(guard_on)
    ):
        refused = guard == "refused"
        cause = _guard_cause(cause) if refused and cause is not None else None
        return Call(session, seq, tool, ok, is_write, args_hash, guard, cause, guard_on == 1)
    return None


def _guard_other_row(row: tuple[Any, ...]) -> tuple[str, int] | None:
    cause, n = row
    if isinstance(cause, str) and type(n) is int and 0 < n <= MAX_COUNT:
        return _guard_cause(cause), n
    return None


def _plain_count(value: object) -> bool:
    return type(value) is int and 0 <= value <= MAX_COUNT


class GuardCount(NamedTuple):
    """What the index holds of the guard for a session, beside its rows of `calls`."""

    passed_on: int | None  # the guard's own count, None when the recording has none
    held: int  # calls held on lines not recorded as a request
    confirmed: int  # calls confirmed on such lines
    whole: bool  # every call the guard held or confirmed is on record; False when in doubt


def _guard_count_row(row: tuple[Any, ...]) -> tuple[str, GuardCount] | None:
    session, count, held, confirmed, whole = row
    if (
        isinstance(session, str)
        and (count is None or type(count) is int and 0 <= count <= MAX_GUARD_PASSED_ON)
        and _plain_count(held)
        and _plain_count(confirmed)
    ):
        whole = type(whole) is int and whole == 1
        return session, GuardCount(count, held, confirmed, whole)
    return None


def _name(row: tuple[Any, ...]) -> str | None:
    return row[0] if isinstance(row[0], str) else None


def _not_listed_name(row: tuple[Any, ...]) -> str | None:
    name, _, listed = row
    return name if isinstance(name, str) and type(listed) is int and listed == 0 else None


class Source:
    """An open index, the window start (a timestamp, or None for every session) and the client
    name (None for every client; otherwise only the sessions whose recorded client name is
    exactly it are read).

    `skipped` is the number of rows the report could not use: rows with a value of the wrong
    type, and calls whose session has no row in `sessions`. Each is counted once however many
    sections read it. `ids_left_out` counts stopped sessions whose id is not in the recorder's
    format: only the `--json` list leaves them out, so it is not part of `skipped`.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        since: str | None = None,
        client: str | None = None,
    ) -> None:
        connection.text_factory = lambda raw: raw.decode("utf-8", "replace")
        self.connection = connection
        self.since = since
        self.client = client
        self.scope = (since, since, client, client)
        self._bad: dict[str, int] = {}
        self.ids_left_out = 0
        self._scan: Scan | None = None
        self._pairing: dict[str, Any] | None = None
        self._guard: dict[str, Any] | None = None
        self._guard_counts: dict[str, GuardCount] | None = None
        self._orphan_calls: int | None = None

    @property
    def skipped(self) -> int:
        return sum(self._bad.values())

    def rows(self, key: str, sql: str, check: Callable[[tuple[Any, ...]], Any]) -> Iterator[Any]:
        bad = 0
        for row in self.connection.execute(sql, self.scope):
            checked = check(row)
            if checked is None:
                bad += 1
            else:
                yield checked
        self._bad[key] = bad

    def calls(self) -> Iterator[Call]:
        """Every usable call of the window, ordered by session and `seq`."""
        return self.rows("calls", _CALLS, _call)

    def orphan_calls(self) -> int:
        """The calls whose session has no row in `sessions`, in scope or not, for their session
        cannot say (read once)."""
        if self._orphan_calls is None:
            (self._orphan_calls,) = self.connection.execute(_ORPHANS).fetchone()
        return self._orphan_calls

    def calls_left_out(self) -> int:
        """The rows of `calls` the report could not use: those of the window with a value of the
        wrong type, and those of no session. Each can be a call the guard held."""
        self.result()  # the pass over the calls counts the first kind
        return self._bad["calls"] + self.orphan_calls()

    def guard_counts(self) -> dict[str, GuardCount]:
        """Per session of the window recorded with the guard on, its `GuardCount` (read once)."""
        if self._guard_counts is None:
            self._guard_counts = dict(self.rows("guard_counts", _GUARD_COUNTS, _guard_count_row))
        return self._guard_counts

    def outside_calls(self) -> tuple[int, int]:
        """The calls the guard held and confirmed on lines not recorded as a request."""
        counts = self.guard_counts().values()
        held = min(MAX_COUNT, sum(count.held for count in counts))
        return held, min(MAX_COUNT, sum(count.confirmed for count in counts))

    def result(self) -> "Scan":
        """What one pass over the calls adds up to (made once)."""
        if self._scan is None:
            self._scan = _scan(self)
        return self._scan


def _pairing_row(row: tuple[Any, ...]) -> tuple[Any, str | None, str | None, int, int] | None:
    session, client, server, responses, unpaired = row
    if (
        (client is None or isinstance(client, str))
        and (server is None or isinstance(server, str))
        and type(responses) is int
        and type(unpaired) is int
        and 0 <= unpaired <= responses <= MAX_COUNT
    ):
        return session, client, server, responses, unpaired
    return None


# The recorder's own form of a session id: "s_" and 26 characters of its Crockford alphabet.
_SESSION_ID = re.compile(r"s_[0-9A-HJKMNP-TV-Z]{26}")


def _session_id(value: object) -> str | None:
    """The id when it is in the recorder's format, else None."""
    if isinstance(value, str) and len(value) == 28 and _SESSION_ID.fullmatch(value):
        return value
    return None


def _cause(word: str) -> str:
    """The cause as printed: one of the index's fixed words, else `other`."""
    return word if word in CAUSES else OTHER


# One pass over the calls


class HeldRows(NamedTuple):
    """The held and confirmed rows of a session, lost ones included, and how many of the held ones
    are counted as never confirmed and as not known."""

    held: int
    confirmed: int
    never: int
    not_known: int


@dataclass
class Scan:
    """The counts of every call-based section."""

    calls: int = 0
    errors: int = 0
    no_response: int = 0
    names: list[str] = field(default_factory=list)
    stats: list[list[int]] = field(default_factory=list)  # per name: calls, errors, no response
    pairs: dict[int, int] = field(default_factory=dict)
    triples: dict[int, int] = field(default_factory=dict)
    limit_reached: bool = False
    sessions_with_calls: int = 0
    ending: dict[int, int] = field(default_factory=dict)
    write_calls: dict[int, int] = field(default_factory=dict)
    write_sessions: dict[int, int] = field(default_factory=dict)
    repeat_calls: dict[int, int] = field(default_factory=dict)
    repeat_sessions: dict[int, int] = field(default_factory=dict)
    longest_run: dict[int, int] = field(default_factory=dict)
    # The guard: per tool name the calls held, confirmed and refused; the refused calls per
    # cause; per tool the held calls never confirmed; the held calls without a hash; and per
    # tool the write-classed calls the guard decided nothing about, by whether it was on.
    # A held call with a hash and no later confirmed call, which a call of its session with no
    # tool on record that was confirmed may have confirmed, is in `not_known` instead (see
    # `_never_confirmed`). Such a call is one confirmed on a line not recorded as a request or a
    # lost one (`LOST_CALL`). A lost held call has no tool either: in a session with a confirmed
    # call it is in `not_known`, else in `lost_never`. `confirmed_rows` holds the sessions with
    # a confirmed row, a lost one included.
    guarded: dict[str, list[int]] = field(default_factory=dict)
    refused_causes: dict[str, int] = field(default_factory=dict)
    never_confirmed: dict[str, int] = field(default_factory=dict)
    held_without_hash: int = 0
    confirmed_no_response: int = 0  # those may not have been sent
    not_known: int = 0
    lost_never: int = 0
    # Per session with a held or a confirmed row, what its rows say (see `HeldRows`).
    held_rows: dict[str, HeldRows] = field(default_factory=dict)
    # The sessions with a held call of their own counted as never confirmed.
    never_sessions: set[str] = field(default_factory=set)
    confirmed_rows: set[str] = field(default_factory=set)
    # Per session recorded with the guard on, its calls passed on.
    passed_by_session: dict[str, int] = field(default_factory=dict)
    open_writes: dict[bool, dict[str, int]] = field(default_factory=lambda: {True: {}, False: {}})


def _bump(counts: dict[int, int], key: int) -> None:
    counts[key] = counts.get(key, 0) + 1


def _count_sequence(counts: dict[int, int], key: int, scan: Scan) -> None:
    if key in counts:
        counts[key] += 1
    elif len(counts) < MAX_SEQUENCES:
        counts[key] = 1
    else:
        scan.limit_reached = True


def _scan(source: Source) -> Scan:
    scan = Scan()
    ids: dict[str, int] = {}
    session: str | None = None
    one = two = -1  # the tool ids of the previous call and the one before it
    last_ok: int | None = None
    read = False
    seen: dict[tuple[int, str], int] = {}
    wrote: set[int] = set()
    repeated: set[int] = set()
    previous: tuple[int, str] | None = None
    run = 0
    sent = False  # the session has a call that was passed on to the server
    waiting: dict[tuple[str, str], int] = {}  # held calls not confirmed yet, by tool and hash
    unhashed: dict[str, int] = {}  # held calls without a hash, by tool
    lost = dict.fromkeys(("held", "confirmed"), 0)  # the session's lost held and confirmed calls
    words = dict.fromkeys(("held", "confirmed"), 0)  # its held and confirmed calls, lost or not
    # Per session, the calls confirmed on lines not recorded as a request.
    counts = source.guard_counts()
    outside = {name: count.confirmed for name, count in counts.items() if count.confirmed}

    def end_session() -> None:
        # A confirmed call with no tool on record, on a line not recorded as a request or lost,
        # can have settled the held calls of one tool and arguments; a lost held call can have
        # been settled by any confirmed call of its session.
        confirmed_there = outside.get(session, 0)  # type: ignore[arg-type]
        before = sum(scan.never_confirmed.values()) + scan.lost_never
        not_known = scan.not_known
        _never_confirmed(scan, waiting, confirmed_there + lost["confirmed"])
        for name, n in unhashed.items():
            scan.never_confirmed[name] = scan.never_confirmed.get(name, 0) + n
            scan.held_without_hash += n
        if confirmed_there or session in scan.confirmed_rows:
            scan.not_known += lost["held"]
        else:
            scan.lost_never += lost["held"]
        never = sum(scan.never_confirmed.values()) + scan.lost_never - before
        if never:
            scan.never_sessions.add(session)  # type: ignore[arg-type]
        if any(words.values()):
            scan.held_rows[session] = HeldRows(  # type: ignore[index]
                words["held"], words["confirmed"], never, scan.not_known - not_known
            )
        waiting.clear()
        unhashed.clear()
        lost.update(held=0, confirmed=0)
        words.update(held=0, confirmed=0)
        if not sent:
            return
        scan.sessions_with_calls += 1
        if last_ok == 0:
            _bump(scan.ending, one)
        for tool in wrote:
            _bump(scan.write_sessions, tool)
        for tool in repeated:
            _bump(scan.repeat_sessions, tool)

    for call in source.calls():
        if call.session != session:
            if session is not None:
                end_session()
            session, one, two, read, previous, run = call.session, -1, -1, False, None, 0
            sent, last_ok = False, None
            seen.clear()
            wrote.clear()
            repeated.clear()
        if call.guard is not None:
            _guarded(scan, call, waiting, unhashed)
            if call.guard == "confirmed":
                scan.confirmed_rows.add(call.session)
                scan.confirmed_no_response += call.ok is None
            if call.guard in words:
                words[call.guard] += 1
                if call.tool == LOST_CALL:
                    lost[call.guard] += 1
        if not call.passed_on:
            continue
        sent = True
        if call.guard_on:
            scan.passed_by_session[session] = scan.passed_by_session.get(session, 0) + 1
        if call.guard is None and call.is_write == 1:
            found = scan.open_writes[call.guard_on]
            found[call.tool] = found.get(call.tool, 0) + 1
        tool = ids.get(call.tool)
        if tool is None:
            tool = ids[call.tool] = len(scan.names)
            scan.names.append(call.tool)
            scan.stats.append([0, 0, 0])
        stat = scan.stats[tool]
        stat[0] += 1
        scan.calls += 1
        if call.ok == 0:
            stat[1] += 1
            scan.errors += 1
        elif call.ok is None:
            stat[2] += 1
            scan.no_response += 1
        if call.tool == LOST_CALL:
            # Nothing is known of where it stood or what it did: no pair, run or last call.
            two, one, last_ok, previous, run = -1, -1, None, None, 0
            continue
        if one >= 0:
            _count_sequence(scan.pairs, one << _SHIFT | tool, scan)
            if two >= 0:
                _count_sequence(scan.triples, (two << _SHIFT | one) << _SHIFT | tool, scan)
        if call.is_write == 1 and not read:
            _bump(scan.write_calls, tool)
            wrote.add(tool)
        read = read or call.is_write == 0
        if call.args_hash is None:
            previous, run = None, 0
        else:
            key = (tool, call.args_hash)
            run = run + 1 if key == previous else 1
            previous = key
            seen[key] = seen.get(key, 0) + 1
            if seen[key] >= 2:
                _bump(scan.repeat_calls, tool)
                repeated.add(tool)
                scan.longest_run[tool] = max(scan.longest_run.get(tool, 1), run)
        two, one, last_ok = one, tool, call.ok
    if session is not None:
        end_session()
    return scan


def _never_confirmed(scan: Scan, waiting: dict[tuple[str, str], int], outside: int) -> None:
    """Count the held calls of a session that no later confirmed row matched (`waiting`, by
    tool and hash), given the session's `outside` calls confirmed on lines not recorded as a
    request.

    By the report's definition a confirmed call settles every earlier held call of its tool
    with its hash. A call confirmed on such a line is one call, of one tool with one set of
    arguments, so it can settle the held calls of at most one (tool, hash) group. So of a tool's
    groups, at most the `outside` largest can have been settled there: their calls are not
    known, and every other held call of the tool was never confirmed whichever calls were
    confirmed there. With no such call, every one of them was never confirmed.

    That gives the lower end of the session's range, and with the calls that are not known the
    upper end. A second rule can only bring the upper end down: the guard confirms a call by using
    up one earlier held call of the same tool and arguments, each at most once, so the confirmed
    calls of a session settled at least as many held calls as they are, and at most held minus
    confirmed were never confirmed, over every held and confirmed call of the session, whatever
    line told it. It is not the count itself: one confirmed call settles every earlier held call
    of its group and uses up one. It holds only where every held and confirmed call is on record,
    so `_settled` applies it per session, to a session that is whole (`sessions.guard_whole`)."""
    groups: dict[str, list[int]] = {}
    for (name, _), n in waiting.items():
        groups.setdefault(name, []).append(n)
    for name, sizes in groups.items():
        sizes.sort(reverse=True)
        open_ = sum(sizes[:outside])
        if certain := sum(sizes) - open_:
            scan.never_confirmed[name] = scan.never_confirmed.get(name, 0) + certain
        scan.not_known += open_


def _guarded(
    scan: Scan, call: Call, waiting: dict[tuple[str, str], int], unhashed: dict[str, int]
) -> None:
    """Count a call the guard decided. One that was not passed on is no call of the other
    sections. A held call waits for the end of its session to be counted as never confirmed."""
    counts = scan.guarded.setdefault(call.tool, [0, 0, 0])
    counts[GUARD_WORDS.index(call.guard)] += 1  # type: ignore[arg-type]
    if call.guard == "confirmed":
        if call.args_hash is not None:
            waiting.pop((call.tool, call.args_hash), None)
    elif call.guard == "refused":
        cause = call.cause or OTHER
        scan.refused_causes[cause] = scan.refused_causes.get(cause, 0) + 1
    elif call.tool == LOST_CALL:
        pass  # a held call that was lost has no tool and no hash: counted at its session's end
    elif call.args_hash is None:
        unhashed[call.tool] = unhashed.get(call.tool, 0) + 1
    else:
        key = (call.tool, call.args_hash)
        waiting[key] = waiting.get(key, 0) + 1


# Sections


def files_left_out(connection: sqlite3.Connection, files: int) -> tuple[int, int]:
    """How many of the session files the index reads gave it no session row, and how many it
    reads: the first MAX_FILES of the `files` in the folder. `reindex` writes one row per file it
    could read as a recording, so the first number counts files that could not be read as one:
    unreadable, or not a recording the index takes. Every row of the index counts, whatever the
    window. `files` is counted before a rebuild lists the folder, so a file added or deleted in
    between is miscounted in that one run and counted right in the next. Over a folder with no
    session row at all, `lint --from-recording` and `playbook test --dir` get `NoSessionError`,
    which carries the number of files in the folder and the number the index reads. Raises
    `ReportError` with `UNUSABLE` when the index cannot be read."""
    read = min(files, MAX_FILES)
    try:
        (rows,) = connection.execute(_ALL_SESSIONS).fetchone()
    except sqlite3.Error:
        raise ReportError(UNUSABLE) from None
    return max(0, read - rows), read


def files_left_out_line(left: int, read: int) -> str:
    """The line a command prints on stderr when the index left out `left` of the `read` session
    files it reads (those within MAX_FILES): files that could not be read as a recording."""
    return (
        "vetlayer: Session files left out of the index because they could not be read as a "
        f"recording: {left} of {read}."
    )


def left_out_line(count: int) -> str:
    """The line a command prints on stderr when `count` rows of the index could not be used."""
    return f"vetlayer: Rows of the index left out because a value cannot be used: {count}."


def session_count(source: Source) -> int:
    """The number of sessions in scope (every session when the source has no window and no
    client), from one query that reads no call rows."""
    (count,) = source.connection.execute(_SESSION_COUNT, source.scope).fetchone()
    return count


def totals(source: Source) -> dict[str, Any]:
    """Section 1: sessions, the calls that were passed on to the server, those that returned
    an error and those with no response, and the calls the guard held or refused
    (`calls_answered_by_guard`; a call in a refused batch is one of them and got no answer).
    With a client, also how many sessions of the window have no recorded client name.
    The calls passed on and those held include the ones on lines not recorded as a request; when
    some confirmed calls are, `tool_calls_not_recorded_as_request` says how many. Such a call
    also counts in `no_response`: no response is ever paired with it, for the recorder stops
    pairing the client's requests at the line it could not write as a request, and the index
    pairs a response only with a row of `calls`. Whether it returned an error is not known."""
    count = session_count(source)
    first, last = source.connection.execute(_SESSION_SPAN, source.scope).fetchone()
    scan = source.result()
    held_outside, confirmed_outside = source.outside_calls()
    head = {
        "sessions": count,
        "tool_calls": scan.calls + confirmed_outside,
        **({"tool_calls_not_recorded_as_request": confirmed_outside} if confirmed_outside else {}),
        "errors": scan.errors,
        "no_response": min(MAX_COUNT, scan.no_response + confirmed_outside),
        "calls_answered_by_guard": held_outside
        + sum(held + refused for held, _, refused in scan.guarded.values()),
        "pairing_stopped": pairing(source)["sessions_stopped"],
        "unpaired": pairing(source)["unpaired"],
        "first_session_start": first if isinstance(first, str) else None,
        "last_session_start": last if isinstance(last, str) else None,
    }
    if source.client is not None:
        head["sessions_without_client_name"] = without_client(source)
    return head


def without_client(source: Source) -> int:
    """How many sessions of the window have no recorded client. A client that is neither text
    nor NULL is counted once as a row that cannot be used."""
    window = (source.since, source.since)
    (odd,) = source.connection.execute(_ODD_CLIENT, window).fetchone()
    source._bad["client"] = odd
    (count,) = source.connection.execute(_WITHOUT_CLIENT, window).fetchone()
    return int(count)


def pairing(source: Source) -> dict[str, Any]:
    """Section 8: of the sessions in scope, how many had pairing stopped for a side, the
    responses recorded and how many of them are unpaired, per side and cause the sessions that
    stopped, and (`stopped`, in id order) each session that stopped with its causes and counts.
    A cause outside the index's fixed set is `other`. A stopped session whose id is not in the
    recorder's format is left out of `stopped` and counted as a left-out row; the list holds at
    most one entry per session row, which the index itself bounds."""
    if source._pairing is None:
        stopped = 0
        responses = unpaired = sessions = bad_ids = 0
        causes: dict[tuple[str, str], int] = {}
        listed: list[dict[str, Any]] = []
        for session, client, server, n, lone in source.rows("pairing", _PAIRING, _pairing_row):
            sessions += 1
            responses += n
            unpaired += lone
            sides = (("client", client), ("server", server))
            if not any(word is not None for _, word in sides):
                continue
            stopped += 1
            for side, word in sides:
                if word is not None:
                    key = (side, _cause(word))
                    causes[key] = causes.get(key, 0) + 1
            name = _session_id(session)
            if name is None:
                bad_ids += 1
                continue
            listed.append(
                {
                    "session": name,
                    "client": None if client is None else _cause(client),
                    "server": None if server is None else _cause(server),
                    "responses": n,
                    "unpaired": lone,
                }
            )
        source.ids_left_out = bad_ids
        ordered = sorted(causes.items(), key=lambda item: (-item[1], item[0]))
        source._pairing = {
            "sessions": sessions,
            "sessions_stopped": stopped,
            "responses": responses,
            "unpaired": unpaired,
            "causes": [{"side": s, "cause": c, "sessions": n} for (s, c), n in ordered],
            "stopped": sorted(listed, key=lambda row: row["session"]),
        }
    return source._pairing


def _tenths(errors: int, answered: int) -> float | None:
    """The error rate as a percentage rounded half up to one decimal; None without answers."""
    if answered == 0:
        return None
    return ((errors * 2000 + answered) // (2 * answered)) / 10


def tool_rows(source: Source) -> list[dict[str, Any]]:
    """Section 2: per tool, calls, errors, calls with no response and the error rate (errors
    over the calls that have a response). Most calls first, then by name."""
    scan = source.result()
    rows = [
        {
            "tool": name,
            "calls": n,
            "errors": errors,
            "no_response": silent,
            "error_rate_percent": _tenths(errors, n - silent),
        }
        for name, (n, errors, silent) in zip(scan.names, scan.stats, strict=True)
    ]
    return sorted(rows, key=lambda row: (-row["calls"], row["tool"]))


def _names_of(scan: Scan, key: int, length: int) -> tuple[str, ...]:
    mask = (1 << _SHIFT) - 1
    return tuple(scan.names[(key >> (_SHIFT * place)) & mask] for place in reversed(range(length)))


def sequences(source: Source, length: int) -> list[dict[str, Any]]:
    """Section 3: the ten most frequent runs of `length` calls that follow one another in a
    session, counted over all sessions; ties by name. At most MAX_SEQUENCES distinct runs are
    counted; later new ones are left out (`Scan.limit_reached`)."""
    scan = source.result()
    counts = scan.pairs if length == 2 else scan.triples
    if not counts:
        return []
    cut = heapq.nlargest(TOP, counts.values())[-1]
    best = heapq.nsmallest(
        TOP,
        ((_names_of(scan, key, length), n) for key, n in counts.items() if n >= cut),
        key=lambda item: (-item[1], item[0]),
    )
    return [{"tools": list(names), "count": n} for names, n in best]


def last_call_errors(source: Source) -> dict[str, Any]:
    """Section 4: sessions whose last recorded tool call returned an error, of the sessions
    with a recorded call, and how often each tool was that last call. A held or refused call is
    none of them."""
    scan = source.result()
    ordered = sorted(
        ((scan.names[tool], n) for tool, n in scan.ending.items()),
        key=lambda item: (-item[1], item[0]),
    )
    return {
        "sessions_with_calls": scan.sessions_with_calls,
        "ending_in_error": sum(scan.ending.values()),
        "tools": [{"tool": name, "count": n} for name, n in ordered],
    }


def writes_without_read(source: Source) -> list[dict[str, Any]]:
    """Section 5: per tool, calls to a tool the index classes as a write that have no earlier
    call in the session to a tool it classes as a read, and the sessions they fall in. A call
    whose class is unknown is neither."""
    scan = source.result()
    rows = [
        {"tool": scan.names[tool], "calls": n, "sessions": scan.write_sessions[tool]}
        for tool, n in scan.write_calls.items()
    ]
    return sorted(rows, key=lambda row: (-row["calls"], row["tool"]))


def never_called(source: Source) -> dict[str, Any]:
    """Section 6: the number of tools listed in the window and the names, in name order, of
    those with no call in it."""
    listed = set(source.rows("listed", _LISTED, _name))
    scan = source.result()
    return {"listed": len(listed), "tools": sorted(listed - set(scan.names) - set(scan.guarded))}


def repeated_calls(source: Source) -> list[dict[str, Any]]:
    """Section 7: per tool, the repeated calls (every call after the first of a group of calls
    to the same tool with the same `args_hash` in one session), the sessions it happened in and
    the longest run of directly consecutive identical calls. A NULL hash never matches."""
    scan = source.result()
    rows = [
        {
            "tool": scan.names[tool],
            "repeated_calls": n,
            "sessions": scan.repeat_sessions[tool],
            "longest_run": scan.longest_run[tool],
        }
        for tool, n in scan.repeat_calls.items()
    ]
    return sorted(rows, key=lambda row: (-row["repeated_calls"], row["tool"]))


def _most(counts: dict[str, int], key: str, value: str, top: int | None = None) -> list[dict]:
    """Counts as rows, the largest first and equal ones in name order; at most `top`."""
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{key: name, value: n} for name, n in ordered[:top]]


def guard(source: Source) -> dict[str, Any]:
    """Section 9: of the sessions in scope, how many were recorded with the guard on; the
    calls the guard held, confirmed and refused, in total and per tool; the refused calls and
    the refused lines that are no calls, per cause; the held calls with no later confirmed
    call of the same tool and argument hash in their session, per tool, and how many held
    calls have no hash (each is counted as never confirmed); how many held calls are of tools
    the recording does not name (`held_unlisted`, only when there are any), which share the name
    `<unlisted>` and so are matched by their arguments alone. A held call of a guarded tool is
    written with its name even when no tool list names it, and counts under that name; only a
    guarded name the recorder could not write (an unclean one) is `<unlisted>`; and, per tool,
    the calls to a tool the index classes as a write that the guard decided nothing about, for
    the sessions with the guard on and for those without, the TOP tools of each. A cause outside
    the guard's fixed set, or none, is `other`. When a session in scope ran with the guard on,
    `guarded_not_listed` is there too (see `_guarded_not_listed`), and `confirmed_no_response`
    when there are such calls among the rows.
    The held and confirmed calls include those on lines not recorded as a request, which have no
    tool and so no row in `tools`; `outside_requests` counts them, only when there are any. A lost
    call told by its word has no tool or arguments on record either, and is a row of the tool
    `<lost>` in `tools`. A held call that a confirmed call of either kind may have settled, and a
    call of either kind held in a session with any confirmed call, is in
    `never_confirmed.confirmation_not_known` (only when there are any) and not among the calls never
    confirmed, less those that were settled for certain (see `_settled`): it is how far the range
    goes above its lower end, and `never_confirmed.at_most_held_minus_confirmed` is there whenever
    that brought the upper end down, also when it closed the range; a call of either kind held in a
    session with no confirmed call is never confirmed, and
    `never_confirmed.never_confirmed_tool_not_known` counts those (only when there are any). When
    calls are counted as never confirmed, `never_confirmed.lost_may_confirm` is there when a session
    in scope says that its counts of guarded calls are not complete, `unsaid_may_confirm` when one
    lost calls with no word of the guard (`unsaid_sessions`), and `open_may_confirm` when one has no
    closing line (`open_sessions`): each is a session where a confirmation may be nowhere on record,
    and each flag is there only when such a session has a held call of its own counted as never
    confirmed.
    `guard_count` compares the guard's own count of calls passed on with the recording's (see
    `_guard_count`), only when they differ or a session has no count."""
    if source._guard is None:
        scan = source.result()
        (on,) = source.connection.execute(_GUARD_SESSIONS, source.scope).fetchone()
        outside: dict[str, int] = {}
        for cause, n in source.rows("guard_other", _GUARD_OTHER, _guard_other_row):
            outside[cause] = min(MAX_COUNT, outside.get(cause, 0) + n)
        rows = [
            {"tool": name, "held": held, "confirmed": confirmed, "refused": refused}
            for name, (held, confirmed, refused) in scan.guarded.items()
        ]
        rows.sort(key=lambda row: (-(row["held"] + row["confirmed"] + row["refused"]), row["tool"]))
        never = [
            {"tool": name, "held": scan.guarded[name][0], "never_confirmed": n}
            for name, n in scan.never_confirmed.items()
        ]
        never.sort(key=lambda row: (-row["never_confirmed"], row["tool"]))
        held_outside, confirmed_outside = source.outside_calls()
        held = sum(row["held"] for row in rows) + held_outside
        # A call held on a line not recorded as a request has no tool and no hash: any confirmed
        # call of its session, recorded either way, may have settled it. In a session with none,
        # it was never confirmed. So with a lost held call (see `_scan`).
        never_outside, open_outside = scan.lost_never, 0
        settled = 0  # of the calls that are not known, how many were settled for certain
        all_read = not source.calls_left_out()
        for session, count in source.guard_counts().items():
            rows_ = scan.held_rows.get(session, HeldRows(0, 0, 0, 0))
            if count.confirmed or rows_.confirmed:
                open_outside += count.held
                settled += _settled(rows_, count, all_read)
            else:
                never_outside += count.held
                if count.held:
                    scan.never_sessions.add(session)
        source._guard = {
            "sessions": on,
            "held": held,
            "confirmed": sum(row["confirmed"] for row in rows) + confirmed_outside,
            "refused": sum(row["refused"] for row in rows),
            "tools": rows,
            "refused_by_cause": _most(scan.refused_causes, "cause", "calls"),
            "refused_outside_calls": _most(outside, "cause", "count"),
            "never_confirmed": {
                "held": held,
                "never_confirmed": min(
                    MAX_COUNT, sum(scan.never_confirmed.values()) + never_outside
                ),
                "without_hash": scan.held_without_hash,
                "tools": never,
            },
            "writes_not_guarded": {
                "guard_on": _most(scan.open_writes[True], "tool", "calls", TOP),
                "guard_off": _most(scan.open_writes[False], "tool", "calls", TOP),
            },
        }
        if scan.confirmed_no_response:
            source._guard["confirmed_no_response"] = scan.confirmed_no_response
        if unlisted := scan.guarded.get(UNLISTED, [0])[0]:
            source._guard["never_confirmed"]["held_unlisted"] = unlisted
        if not_known := min(MAX_COUNT, scan.not_known + open_outside - settled):
            never_ = source._guard["never_confirmed"]
            never_["confirmation_not_known"] = not_known
            never_["never_confirmed_at_most"] = min(
                MAX_COUNT, never_["never_confirmed"] + not_known
            )
        if settled:
            source._guard["never_confirmed"]["at_most_held_minus_confirmed"] = True
        if never_outside:
            source._guard["never_confirmed"]["never_confirmed_tool_not_known"] = min(
                MAX_COUNT, never_outside
            )
        if lost := scan.guarded.get(LOST_CALL):
            source._guard["lost"] = dict(zip(GUARD_WORDS, lost, strict=True))
        (incomplete,) = source.connection.execute(_GUARD_INCOMPLETE, source.scope).fetchone()
        if type(incomplete) is int and incomplete > 0:
            source._guard["incomplete_sessions"] = incomplete
        for key, query in (("unsaid_sessions", _GUARD_UNSAID), ("open_sessions", _GUARD_OPEN)):
            (found,) = source.connection.execute(query, source.scope).fetchone()
            if type(found) is int and found > 0:
                source._guard[key] = found
        if "unsaid_sessions" in source._guard:
            # The sessions that lost something with no word and end with the guard's count,
            # whose count can have such a call.
            counts = source.guard_counts()
            query = source.connection.execute(_GUARD_REASON_IDS["unsaid_sessions"], source.scope)
            counted = sum(
                1 for (name,) in query if name in counts and counts[name].passed_on is not None
            )
            if counted:
                source._guard["unsaid_sessions_with_count"] = min(MAX_COUNT, counted)
        # A word that could not be written, a call lost with no word and a call after the last
        # line of a session with no closing line can each be a confirmation that is nowhere on
        # record, which no range covers.
        # Each is said only of a session that has a held call of its own counted as never
        # confirmed.
        never_confirmed = source._guard["never_confirmed"]
        if never_confirmed["never_confirmed"]:
            for reason, flag in (
                ("incomplete_sessions", "lost_may_confirm"),
                ("unsaid_sessions", "unsaid_may_confirm"),
                ("open_sessions", "open_may_confirm"),
            ):
                if reason not in source._guard:
                    continue
                query = source.connection.execute(_GUARD_REASON_IDS[reason], source.scope)
                if any(name in scan.never_sessions for (name,) in query):
                    never_confirmed[flag] = True
        if on:
            source._guard["guarded_not_listed"] = _guarded_not_listed(source, on)
        if held_outside or confirmed_outside:
            source._guard["outside_requests"] = {
                "held": held_outside,
                "confirmed": confirmed_outside,
            }
        compared = _guard_count(source, scan)
        if any(compared[key] for key in ("sessions_without_count", *_DIFFERENCES)):
            source._guard["guard_count"] = compared
    return source._guard


def _settled(rows: HeldRows, count: GuardCount, all_read: bool) -> int:
    """Of the held calls of a session with a confirmed call whose confirmation is not known, how
    many were settled for certain, though not which: as many as the range of the session is above
    its held calls less its confirmed ones (see `_never_confirmed`).

    0 when a held or confirmed call may be off the record, for a held call that is missing makes
    the difference too small; 0 for every session when a row of `calls` was left out (`all_read` is
    False, see `Source.calls_left_out`), for `guard_whole` speaks of the recording and not of the
    rows this report could use; and 0 when the difference is below the calls that were never
    confirmed whatever happened, which no recorder writes."""
    if not count.whole or not all_read:
        return 0
    difference = rows.held + count.held - rows.confirmed - count.confirmed
    if difference < rows.never:
        return 0
    return max(0, rows.never + rows.not_known + count.held - difference)


_DIFFERENCES = ("not_recorded", "recorded_beyond")


def _guard_count(source: Source, scan: Scan) -> dict[str, int]:
    """The guard's own count of calls passed on beside the calls the report counts as passed on,
    over the sessions in scope recorded with the guard on that end with the count: per session,
    its calls passed on and those confirmed on lines not recorded as a request. `not_recorded`
    adds up, per session, how many more the guard counted, and `recorded_beyond` how many more
    the recording shows; a session without the count is only counted."""
    found = dict.fromkeys(
        (
            "sessions_with_count",
            "sessions_without_count",
            "passed_on_by_guard",
            "passed_on_recorded",
            "not_recorded",
            "recorded_beyond",
        ),
        0,
    )
    for session, count in source.guard_counts().items():
        if count.passed_on is None:
            found["sessions_without_count"] += 1
            continue
        recorded = scan.passed_by_session.get(session, 0) + count.confirmed
        found["sessions_with_count"] += 1
        found["passed_on_by_guard"] += count.passed_on
        found["passed_on_recorded"] += recorded
        found["not_recorded"] += max(0, count.passed_on - recorded)
        found["recorded_beyond"] += max(0, recorded - count.passed_on)
    return {key: min(MAX_COUNT, value) for key, value in found.items()}


def _guarded_not_listed(source: Source, on: int) -> dict[str, Any]:
    """Of the `on` sessions recorded with the guard on, how many hold a recorded tool list and
    how many do not; and, over those that do, the guarded tools that no recorded tool list of
    the session names, each with the number of such sessions: the TOP of them, and how many
    more there are."""
    (looked_at,) = source.connection.execute(_GUARD_SESSIONS_WITH_LIST, source.scope).fetchone()
    counts: dict[str, int] = {}
    for name in source.rows("guarded_tools", _GUARDED_NOT_LISTED, _not_listed_name):
        counts[name] = counts.get(name, 0) + 1
    return {
        "sessions": looked_at,
        "sessions_without_tool_list": on - looked_at,
        "tools": _most(counts, "tool", "sessions", TOP),
        "more_tools": max(0, len(counts) - TOP),
    }


def _empty_guard() -> dict[str, Any]:
    return {
        "sessions": 0,
        "held": 0,
        "confirmed": 0,
        "refused": 0,
        "tools": [],
        "refused_by_cause": [],
        "refused_outside_calls": [],
        "never_confirmed": {"held": 0, "never_confirmed": 0, "without_hash": 0, "tools": []},
        "writes_not_guarded": {"guard_on": [], "guard_off": []},
    }


# The whole report

BUSY_WAIT_SECONDS = 1.0
SCHEMA_NUMBER = 1


@dataclass
class Report:
    """The report as plain data (`data`), how many index rows could not be used, and how many
    stopped sessions the `--json` list leaves out for an id that is not in the recorder's
    format. `session_files` is how many session files the folder holds, `session_files_read` how
    many of them the index reads (at most MAX_FILES), and `session_files_left_out` how many of
    those the index left out (see `files_left_out`)."""

    data: dict[str, Any]
    skipped: int = 0
    ids_left_out: int = 0
    session_files: int = 0
    session_files_read: int = 0
    session_files_left_out: int = 0


def empty_data(
    since: str | None, folder: Path, client: str | None = None, without: int = 0
) -> dict[str, Any]:
    """The report of no sessions: zeros and empty lists. With a `client` it names it and holds
    the count of sessions with no recorded client name (`without`)."""
    data = {
        "schema": SCHEMA_NUMBER,
        "since": since,
        **({} if client is None else {"client": client}),
        "directory": str(folder),
        "totals": {
            "sessions": 0,
            "tool_calls": 0,
            "errors": 0,
            "no_response": 0,
            "calls_answered_by_guard": 0,
            "pairing_stopped": 0,
            "unpaired": 0,
            "first_session_start": None,
            "last_session_start": None,
        },
        "tools": [],
        "pairs": [],
        "triples": [],
        "sequence_limit_reached": False,
        "sessions_ending_in_error": {"sessions_with_calls": 0, "ending_in_error": 0, "tools": []},
        "writes_without_prior_read": [],
        "never_called": {"listed": 0, "tools": []},
        "repeated_calls": [],
        "pairing": {
            "sessions": 0,
            "sessions_stopped": 0,
            "responses": 0,
            "unpaired": 0,
            "causes": [],
            "stopped": [],
        },
        "guard": _empty_guard(),
    }
    if client is not None:
        data["totals"]["sessions_without_client_name"] = without
    return data


def build_data(source: Source, folder: Path | str) -> dict[str, Any]:
    """Every section, in the order the report prints them, under the keys of the JSON output.

    `folder` is the sessions folder the report was made for. With no session in the window the
    report holds zeros and empty lists.
    """
    head = totals(source)
    if head["sessions"] == 0:
        return empty_data(
            source.since, Path(folder), source.client, head.get("sessions_without_client_name", 0)
        )
    scan = source.result()
    (orphan_listings,) = source.connection.execute(_ORPHAN_LISTINGS).fetchone()
    (orphan_refusals,) = source.connection.execute(_ORPHAN_GUARD_OTHER).fetchone()
    (orphan_names,) = source.connection.execute(_ORPHAN_GUARDED_TOOLS).fetchone()
    source._bad["orphans"] = (
        source.orphan_calls() + orphan_listings + orphan_refusals + orphan_names
    )
    return {
        "schema": SCHEMA_NUMBER,
        "since": source.since,
        **({} if source.client is None else {"client": source.client}),
        "directory": str(folder),
        "totals": head,
        "tools": tool_rows(source),
        "pairs": sequences(source, 2),
        "triples": sequences(source, 3),
        "sequence_limit_reached": scan.limit_reached,
        "sessions_ending_in_error": last_call_errors(source),
        "writes_without_prior_read": writes_without_read(source),
        "never_called": never_called(source),
        "repeated_calls": repeated_calls(source),
        "pairing": pairing(source),
        "guard": guard(source),
    }


# Opening the index


def _session_files_newest(directory: Path) -> tuple[int, int]:
    """The newest `st_mtime_ns` among the sessions directory and its first MAX_FILES session
    files (0 when there is none), and how many session files the directory holds. Files past
    MAX_FILES are counted and not examined."""
    sessions = directory / "sessions"
    try:
        newest = os.stat(sessions).st_mtime_ns
    except OSError:
        return 0, 0
    seen = 0
    try:
        with os.scandir(sessions) as entries:
            for entry in entries:
                if not is_session_file(entry.name):
                    continue
                seen += 1
                if seen > MAX_FILES:
                    continue
                try:
                    newest = max(newest, entry.stat(follow_symlinks=False).st_mtime_ns)
                except OSError:
                    continue
    except OSError:
        pass
    return newest, seen


def _rebuild(directory: Path) -> None:
    try:
        reindex(directory)
    except ReindexError as exc:
        raise ReportError(str(exc)) from None


def _connect(path: Path) -> sqlite3.Connection:
    """The index opened read-only by `open_index`; `ReportError` with its sentence otherwise."""
    try:
        return open_index(path, busy_wait_s=BUSY_WAIT_SECONDS)
    except IndexUnavailable as exc:
        raise ReportError(str(exc)) from None


# The `built_from` row of an index, with a value of the wrong type read as NULL. A text reaches
# Python cut to one character more than a digest has, though SQLite loads the whole value before
# it cuts it. Two rows are fetched to tell one from several.
_BUILT_FROM = (
    "SELECT CASE WHEN typeof(files) = 'integer' THEN files END, "
    "CASE WHEN typeof(digest) = 'text' THEN substr(digest, 1, 65) END FROM built_from LIMIT 2"
)
_HEX = frozenset("0123456789abcdef")


def _recorded_listing(connection: sqlite3.Connection) -> tuple[int, str] | None:
    """The one `built_from` row of the index, or None when it cannot be read."""
    try:
        rows = connection.execute(_BUILT_FROM).fetchall()
    except sqlite3.Error:
        return None
    if len(rows) != 1:
        return None
    files, digest = rows[0]
    if type(files) is not int or not 0 <= files <= MAX_COUNT:
        return None
    if not (isinstance(digest, str) and len(digest) == 64 and set(digest) <= _HEX):
        return None
    return files, digest


def _folder_changed(connection: sqlite3.Connection, directory: Path) -> bool:
    """Whether the sessions folder no longer holds the files the index was built from. A row
    that cannot be read counts as changed when the folder holds session files. Without a sessions
    folder that can be listed there is nothing to compare, and the index stands as it is."""
    try:
        if not (directory / "sessions").is_dir():
            return False
        listed = built_from(directory)
    except OSError:
        return False
    recorded = _recorded_listing(connection)
    if recorded is None:
        return listed[0] > 0
    return recorded != listed


def _open(directory: Path) -> tuple[sqlite3.Connection | None, int]:
    """The index of `directory`, rebuilt first when it is missing, older than the sessions
    directory or any session file (an equal time counts as older; the index carries the file
    system's time at which its build began), or not usable while session files exist. An index
    that is otherwise used is rebuilt once when its `built_from` row does not match the sessions
    folder (see `_folder_changed`): files copied with their times can be older than an index that
    has not read them. The connection is None when there is no index and no sessions directory:
    nothing is built then. The number is how many session files the sessions directory holds (0
    when it was not counted)."""
    path = directory / "index.db"
    try:
        if not directory.is_dir():
            raise ReportError(CANNOT_READ)
        try:
            built: int | None = os.stat(path).st_mtime_ns
        except (FileNotFoundError, NotADirectoryError):
            built = None
        no_sessions = built is None and not (directory / "sessions").is_dir()
    except OSError:
        raise ReportError(CANNOT_READ) from None
    if no_sessions:
        return None, 0
    newest, files = _session_files_newest(directory)
    stale = built is None or built <= newest
    if stale:
        _rebuild(directory)
    try:
        connection = open_index(path, busy_wait_s=BUSY_WAIT_SECONDS)
    except IndexLocked as exc:
        raise ReportError(str(exc)) from None
    except IndexUnavailable as exc:
        if files == 0:
            raise ReportError(str(exc)) from None
        connection = None
    if connection is not None:
        try:
            changed = not stale and _folder_changed(connection, directory)
        except BaseException:
            connection.close()
            raise
        if not changed:
            return connection, files
        connection.close()
    _rebuild(directory)
    return _connect(path), files


def over_cap_line(files: int, read: int) -> str:
    """The line a command prints on stderr when the folder holds `files` session files and the
    index reads only `read` of them."""
    return f"vetlayer: {OVER_CAP} ({files} in the folder, {read} read)"


def _with_a_session(connection: sqlite3.Connection) -> sqlite3.Connection | None:
    """`connection` when its index has a session row; otherwise it is closed and None is given."""
    try:
        (found,) = connection.execute(_ANY_SESSION).fetchone()
    except sqlite3.Error:
        connection.close()
        raise ReportError(UNUSABLE) from None
    if found:
        return connection
    connection.close()
    return None


def open_recordings_counted(directory: Path) -> tuple[sqlite3.Connection, int]:
    """The index of the recordings in `directory`, opened read-only, for the caller to close, and
    how many session files the sessions folder holds (the index reads at most MAX_FILES of them).

    The index is rebuilt first when it is missing, stale or unusable while session files exist,
    or does not match the files of the sessions folder, as `make_report` does. An index with no
    session row is rebuilt once more when the folder holds session files: a file made readable
    keeps its time and size, and its name and permission bits may not be what changed. Raises
    `ReportError` with a fixed sentence when the directory cannot be read, the index cannot be
    rebuilt or used, or it is locked, and raises `NoSessionError` when the index has no session
    row or the directory has no index and no sessions folder; nothing is written in the last case.
    """
    directory = Path(directory)
    opened, files = _open(directory)
    connection = None if opened is None else _with_a_session(opened)
    if connection is None and files > 0:
        _rebuild(directory)
        connection = _with_a_session(_connect(directory / "index.db"))
    if connection is None:
        raise NoSessionError(files, min(files, MAX_FILES))
    return connection, files


def open_recordings(directory: Path) -> sqlite3.Connection:
    """The index that `open_recordings_counted` gives, without the number of session files."""
    return open_recordings_counted(directory)[0]


def make_report(
    directory: Path,
    since: str | None = None,
    now: datetime | None = None,
    client: str | None = None,
) -> Report:
    """The report of the recordings in `directory`, for the sessions whose last event is at or
    after `since` (see `parse_since`; `now` is the clock it counts back from) and, with `client`,
    whose recorded client name is exactly it. A `client` the recorder could not have written
    raises `ClientError` before the index is looked at. Every section then counts only those
    sessions, `totals` and the report carry the client name, and `totals` counts the sessions of
    the window that have no recorded client name and were left out.

    Raises `ReportError` with a fixed sentence when `since` is not accepted, the directory
    cannot be read, the index cannot be rebuilt or used, or the index is locked. A directory
    with no `sessions` folder and no index gives the empty report and writes nothing.
    """
    start = None if since is None else parse_since(since, now or datetime.now(UTC))
    if client is not None and not is_plain_identity(client):
        raise ClientError(CLIENT_USAGE)
    directory = Path(directory)
    try:
        folder = directory.resolve() / "sessions"
    except (OSError, RuntimeError):
        raise ReportError(CANNOT_READ) from None
    connection, files = _open(directory)
    if connection is None:
        return Report(empty_data(start, folder, client))
    try:
        source = Source(connection, start, client)
        data = build_data(source, folder)
        left, read = files_left_out(connection, files)
        return Report(data, source.skipped, source.ids_left_out, files, read, left)
    except sqlite3.Error:
        raise ReportError(UNUSABLE) from None
    finally:
        connection.close()


# Rendering

NAME_LIMIT = 60
WIDTH = 100
TITLE = "VetLayer report"
SENTENCES = {
    "tools": (
        "Calls per tool. Err rate is the errors over the calls that have a recorded response; "
        "No resp is the calls with no recorded response."
    ),
    "tools_empty": "No tool calls are recorded.",
    "pairs": (
        "Two tool calls that follow one another in a session: most frequent first, at most ten; "
        "equal counts in name order."
    ),
    "pairs_empty": "No session has two tool calls.",
    "triples": (
        "Three tool calls that follow one another in a session: most frequent first, at most "
        "ten; equal counts in name order."
    ),
    "triples_empty": "No session has three tool calls.",
    "limit": "The counts of pairs and triples cover only the first million distinct sequences.",
    "ending": "How often each tool was the last recorded tool call of such a session.",
    "ending_empty": "No session has a last recorded tool call that returned an error.",
    "writes": (
        "Calls to a tool VetLayer classes as a write from its tool list entry, with no call to a "
        "tool it classes as a read earlier in the same session."
    ),
    "writes_empty": (
        "No call to a tool VetLayer classes as a write came without an earlier call to a tool "
        "it classes as a read."
    ),
    "never": "Tools a tool list named that no recorded call used.",
    "never_window": (
        "Tools named in a tool list of a session in the window that no call in the window used."
    ),
    "never_empty": "No tool was listed and never called.",
    "repeats": (
        "Identical means the same tool and the same arguments. Repeated is every call after "
        "the first of its group in a session; Longest run is the most identical calls directly "
        "one after another."
    ),
    "pairing": (
        "The recorder pairs a response with its request until, on the requesting side, a line is "
        "not plain, a line is reported lost, or more requests are outstanding than it tracks. A "
        "response it did not pair is recorded as unpaired. While pairing runs, a single response "
        "is unpaired too when it matches no single outstanding request, or when its result has a "
        "key that looks like one the recorder reads or has keys too long to be compared. A tool "
        "call whose response was not paired is counted above as a call with no recorded response: "
        "whether it returned an error is not known."
    ),
    "pairing_none": "No session records a stop of pairing.",
    "side": (
        "Side is the side whose requests are no longer paired. From the line that stopped it, no "
        "response to that side's requests is paired, including responses to its earlier "
        "requests."
    ),
    "causes": "Meaning of the causes shown:",
    "repeats_empty": "No call was repeated with the same tool and the same arguments in a session.",
    "guard": (
        "With the guard on, the proxy decides about a call before it passes it on. For a held "
        "call it made a proposal and a confirmation token in place of passing the call on; a "
        "confirmed call carried such a token and was passed on; a refused call was not passed "
        "on, and got a refusal where the proxy could answer it. The sections above that count "
        "calls passed on count confirmed calls and leave held and refused ones out."
    ),
    "guard_none": "No session in scope was recorded with the guard on.",
    "guard_lost": (
        "A call that the guard decided about, and whose message could not be recorded, is told by "
        "its word alone: it is counted here, and as <lost>, which is no tool, in the tables. A "
        "confirmed one is among the calls passed on. A line told by its word alone counts as one "
        "call, also when it was a batch or no call at all."
    ),
    "guard_unsaid": (
        "A call that was lost with no word of the guard is not counted, here or above, so a call "
        "that was confirmed or let through can be missing from these counts."
    ),
    "guard_no_response": (
        "A confirmed call may not have been sent when the recording has no response that can be "
        "matched to it: the recording cannot tell."
    ),
    "guard_unsaid_count": (
        "A call that was lost with no word of the guard is not counted in the recording's counts, "
        "here or above, so a call that was confirmed or let through can be missing from them; the "
        "guard's own count below has it when it was a call passed on in a session with the count."
    ),
    "guard_open": "A session that has no closing line is counted as far as it was written.",
    "guard_incomplete": (
        "A recording says that its counts of guarded calls are not complete when it could not "
        "write the word of a call that the guard decided about. Such a session can have more held, "
        "confirmed or refused calls than are counted."
    ),
    "guard_maybe": (
        "A held call counted as never confirmed may have been confirmed by a call whose word the "
        "recording could not write, in a session whose counts of guarded calls are not complete: "
        "such a call is not on record, so it cannot be matched with it."
    ),
    "guard_maybe_unsaid": (
        "A held call counted as never confirmed in a session that lost messages of the client with "
        "no word of the guard may have been confirmed by one of them: such a call is not on "
        "record, so it cannot be matched with it."
    ),
    "guard_maybe_open": (
        "A held call counted as never confirmed in a session that has no closing line may have "
        "been confirmed after the last line that was written: such a call is not on record, so it "
        "cannot be matched with it."
    ),
    "guard_tools_empty": (
        "No line recorded as a request for a tool call was held, confirmed or refused."
    ),
    "guard_count": (
        "When a session recorded with the guard on ends, the proxy writes how many tool calls its "
        "guard passed on, the calls it neither held nor refused, which is what the counts above "
        "count as passed on. A call the guard passed on that the recording does not show as passed "
        "on was recorded on a line that is not a request for a tool call, was lost with no word of "
        "the guard or with a word that could not be written, or is on a line the index left out."
    ),
    "guard_count_beyond": (
        "Of the calls that belong to a session's recording, the proxy counts each one its guard "
        "passed on, also when its line could not be written. So a recording shows more calls "
        "passed on than the guard's count only when its session file was changed after the proxy "
        "wrote it, or holds more than the proxy wrote, or, over HTTP with require_recording, when "
        "a call was written as confirmed and then refused: the disk did not take it in time, the "
        "client had left, or the proxy was ending."
    ),
    "guard_count_missing": (
        "The proxy writes the guard's count when a session ends, so a session that did not end has "
        "none, and so has one recorded by a proxy that does not write it. No difference is stated "
        "for a session without the count."
    ),
    "outside_scope": (
        "Sections 2 to 7 are about the calls recorded as requests: a call on a line not "
        "recorded as a request has no tool and no arguments in the recording, and is not counted "
        "there."
    ),
    "outside_scope_unrecorded": (
        "Sections 2 to 7 are about the calls recorded as requests. A call passed on that is not "
        "among them, because its line was written as another kind of event, was lost with no word "
        "of the guard or with a word that could not be written, or was left out by the index, has "
        "no tool and no arguments in what the report reads, and is not counted there."
    ),
    "outside_scope_lost": (
        "A confirmed call told by the guard's word alone, whose message was lost, has no tool and "
        "no arguments in the recording. Sections 2 and 4 count such calls, section 2 as <lost>, "
        "which is no tool; sections 3, 5, 6 and 7 do not."
    ),
    "outside_scope_held": (
        "Section 6 is about the calls recorded as requests: a call held on a line not recorded as "
        "a request has no tool and no arguments in the recording, and is not counted there."
    ),
    "guard_outside_calls": (
        "A tool call is not recorded as a request when the recorder cannot read its line plainly, "
        "for example when its id is of the other kind than the client's earlier ids, a key of its "
        "params looks like one the recorder reads, or the keys of its params are too long to be "
        "compared."
    ),
    "guard_causes": "Refused calls by cause, most frequent first.",
    "guard_outside": (
        "Lines of the client that the guard refused and that are not recorded as a request for a "
        "tool call, by cause."
    ),
    "guard_never": (
        "A held call counts as never confirmed when no later call in the same session, of the "
        "same tool with the same arguments, was confirmed. This is counted from the recording, "
        "by tool and argument hash; the value of a call's token parameter is not recorded."
    ),
    "guard_never_unlisted": (
        "Tools the recording does not name are counted together as <unlisted>, so a confirmed "
        "call of one also counts for another with the same arguments, and a call held before the "
        "recording named its tool and confirmed after that counts as never confirmed."
    ),
    "guard_never_none": "No held call is without a later confirmed call.",
    "guard_never_unknown": (
        "The count is a range when a call was confirmed on a line not recorded as a request or in "
        "a message that was lost, or a call held on such a line or in such a message has a "
        "confirmed call in its session: such a line or message has no tool and no arguments in "
        "the recording, so which held calls it settled is not known. A call confirmed there is "
        "one call, of one tool with one set of arguments, so by the definition above it settles "
        "the held calls of at most one tool and arguments, and so at least as many held calls as "
        "the lower end were never confirmed, whichever calls were confirmed there. A call held "
        "there may have been settled by any confirmed call of its session."
    ),
    "guard_never_at_most": (
        "In a session over stdio whose recording has every held and confirmed call, each confirmed "
        "call used up one held call, so the number never confirmed is at most held minus confirmed."
    ),
    "guard_never_exact": (
        "The recording has no tool and no arguments for one or more of the held and confirmed "
        "calls, so these cannot be matched by tool and arguments. In a session over stdio whose "
        "recording has every held and confirmed call, each confirmed call used up one held call, "
        "and that makes the number never confirmed exact there."
    ),
    "guard_writes_on": (
        "In sessions recorded with the guard on: calls to a tool VetLayer classes as a write "
        "from its tool list entry that the guard neither held, confirmed nor refused. Most "
        "calls first, at most ten tools."
    ),
    "guard_writes_on_none": (
        "In sessions recorded with the guard on, no call to a tool VetLayer classes as a write "
        "went without a decision of the guard."
    ),
    "guard_writes_off": (
        "In sessions recorded without the guard: calls to a tool VetLayer classes as a write "
        "from its tool list entry. Most calls first, at most ten tools."
    ),
    "guard_writes_off_none": (
        "In sessions recorded without the guard, no call went to a tool VetLayer classes as a "
        "write."
    ),
    "guard_names": (
        "Guarded tools that no recorded tool list of the session names, in sessions recorded with "
        "the guard on that hold a recorded tool list. This says what the recordings hold; a name "
        "the recorder left out of a tool list is not named there. Most sessions first, at most "
        "ten tools."
    ),
    "guard_names_none": (
        "In sessions recorded with the guard on that hold a recorded tool list, every recorded "
        "name of a guarded tool is in a recorded tool list of its session."
    ),
}
# What stands in place of a sentence of the same key when a session in scope ran with the guard
# on: there a recorded call need not have been passed on to the server.
GUARDED_SENTENCES = {
    "tools": (
        "Tool calls passed on, per tool; calls the guard held or refused are left out. Err rate "
        "is the errors over the calls that have a recorded response; No resp is the calls with "
        "no recorded response."
    ),
    "tools_empty": "No tool call was passed on.",
    "pairs": (
        "Two calls that follow one another among the tool calls passed on in a session: most "
        "frequent first, at most ten; equal counts in name order."
    ),
    "pairs_empty": "No session has two tool calls passed on.",
    "triples": (
        "Three calls that follow one another among the tool calls passed on in a session: most "
        "frequent first, at most ten; equal counts in name order."
    ),
    "triples_empty": "No session has three tool calls passed on.",
    "ending": "How often each tool's call was the last one passed on in such a session.",
    "ending_empty": "In no session did the last tool call passed on return an error.",
    "writes": (
        "Calls passed on to a tool VetLayer classes as a write from its tool list entry, with no "
        "call passed on to a tool it classes as a read earlier in the same session."
    ),
    "writes_empty": (
        "No call passed on to a tool VetLayer classes as a write came without an earlier call "
        "passed on to a tool it classes as a read."
    ),
    "never": (
        "Tools a tool list named that no recorded call used; calls the guard held or refused "
        "count as calls here."
    ),
    "never_window": (
        "Tools named in a tool list of a session in the window that no call in the window used; "
        "calls the guard held or refused count as calls here."
    ),
    "repeats": (
        "Identical means the same tool and the same arguments, the confirmation token left out. "
        "Only calls passed on are looked at. Repeated is every call after the first of its group "
        "in a session; Longest run is the most identical calls directly one after another."
    ),
    "repeats_empty": (
        "No call passed on was repeated with the same tool and the same arguments in a session."
    ),
    "pairing": (
        "The recorder pairs a response with its request until, on the requesting side, a line is "
        "not plain, a line is reported lost, or more requests are outstanding than it tracks. A "
        "response it did not pair is recorded as unpaired. While pairing runs, a single response "
        "is unpaired too when it matches no single outstanding request, or when its result has a "
        "key that looks like one the recorder reads or has keys too long to be compared. A tool "
        "call that was passed on and whose response was not paired is counted above as a call with "
        "no recorded response: whether it returned an error is not known. The responses include "
        "the proxy's own answers to calls it held or refused."
    ),
}
HEADINGS = (
    "Totals",
    "Tools",
    "Pairs and triples of calls",
    "Sessions whose last recorded tool call returned an error",
    "Calls to write tools with no earlier read call",
    "Tools listed and never called",
    "Repeated identical calls",
    "Pairing of responses with requests",
    "The guard",
)
GUARDED_HEADINGS = {
    "Sessions whose last recorded tool call returned an error": (
        "Sessions whose last tool call passed on returned an error"
    ),
}
GUARD_CAUSE_MEANINGS = {
    "expired": "the call carried a confirmation token that was too old",
    "used": "the call carried a confirmation token that was already spent",
    "unknown_token": "the call carried a confirmation token the guard had no proposal for",
    "other_tool": "the call carried a confirmation token that was given for another tool",
    "other_arguments": "the call was not the one its confirmation token was given for",
    "lookalike": (
        "a key, the method or a name looked like another one without being it, or could not be "
        "compared safely (too long, or with a character that may be read in more than one way)"
    ),
    "unreadable": "the line could not be read as one tool call",
    "not_a_message": (
        "the line was neither clearly a request or a notification, with a method that is a "
        "string, nor an answer, with an id and either a result or an error"
    ),
    "unsafe_key": (
        "a message had a key that some readers of JSON take for a change to the object it is in "
        "(__proto__, <<, json_class, or constructor with a prototype in it)"
    ),
    "extra_key": (
        "a message had a key at its top that does not belong to its kind: a request or a "
        "notification has only jsonrpc, id, method and params, an answer only jsonrpc, id, "
        "result and error"
    ),
    "jsonrpc_version": 'a message did not have "jsonrpc": "2.0" at its top',
    "call_id": "a tool call had no id, or an id that is neither a string nor a whole number",
    "call_id_range": (
        "a call of a guarded tool had an id that VetLayer does not answer with a proposal: a whole "
        "number below 0 or above 2147483647, or a string that is empty, longer than 128 "
        "characters, with a character outside printable ASCII, or with a space at either end"
    ),
    "cap": "the session had reached its limit of tool calls",
    "token_param_taken": (
        "the tool has a parameter of its own that the guard cannot tell from the confirmation "
        "token parameter"
    ),
    "internal": "the guard could not check the line because of a fault of its own",
    "declined": "a person was asked and did not agree to the call",
    "unknown_caller": (
        "the proxy could not tell who was asking, or the upstream did not accept them"
    ),
    "not_recorded": (
        "the call could not be recorded first, which require_recording in the config asks for"
    ),
    OTHER: "a cause this version does not know, or no recorded cause",
}
CAUSE_MEANINGS = {
    "parse": "a line was not one unambiguous JSON value",
    "keys": "a message had a top-level key outside jsonrpc, id, method, params, result, error",
    "shape": "a message did not have the shape of a request, a notification or a response",
    "id": (
        "a request had an id that is not an integer from 0 to 2147483647 or a string of 1 to "
        "128 printable ASCII characters with no space at either end"
    ),
    "kind": "a request id was of the other kind (integer or string) than the side's first",
    "limit": "more requests were outstanding than the recorder tracks",
    "batch": "a batch had an item that is not an object, or items past the batch limit",
    "lookalike": (
        "a client tools/call or initialize request had a key in params or clientInfo that looks "
        "like one the recorder reads, without being exactly it, or had keys too long to be compared"
    ),
    "lost": "a line was reported as lost before it could be recorded",
    OTHER: (
        "a cause this version does not know, or a record of pairing in the session end that "
        "could not be read"
    ),
}


def _ascii(value: object) -> str:
    """Text for printing: only U+0020..U+007E, anything else becomes `?`."""
    return "".join(ch if " " <= ch <= "~" else "?" for ch in str(value))


def _show(value: object) -> str:
    """A name for printing: printable ASCII only, cut to 60 characters."""
    text = _ascii(value)
    return text if len(text) <= NAME_LIMIT else text[: NAME_LIMIT - 3] + "..."


def _namer(names: list[str]) -> Callable[[str], str]:
    """How to print the names of one table: cut to 60 characters, except names that the cut
    would make equal to another name of the table, which print in full."""
    sources: dict[str, set[str]] = {}
    for name in names:
        sources.setdefault(_show(name), set()).add(name)
    clashing = {name for group in sources.values() if len(group) > 1 for name in group}
    return lambda name: _ascii(name) if name in clashing else _show(name)


def _table(headers: list[str], rows: list[list[str]], text: int = 1) -> list[str]:
    """Indented lines padded to the longest value: the first `text` columns left-aligned, the
    others right-aligned."""
    cells = [headers, *rows]
    widths = [max(len(cell[i]) for cell in cells) for i in range(len(headers))]
    lines = []
    for cell in cells:
        parts = [
            value.ljust(width) if place < text else value.rjust(width)
            for place, (value, width) in enumerate(zip(cell, widths, strict=True))
        ]
        lines.append(("  " + "  ".join(parts)).rstrip())
    return lines


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}%"


def _sequence_lines(items: list[dict[str, Any]], show: Callable[[str], str]) -> list[str]:
    """One line per sequence when it fits in the width; else the names one under another."""
    width = max(len(str(item["count"])) for item in items)
    lines = []
    for item in items:
        names = [show(name) for name in item["tools"]]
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


def _section(number: int, body: list[str], guarded: bool = False) -> list[str]:
    heading = HEADINGS[number - 1]
    if guarded:
        heading = GUARDED_HEADINGS.get(heading, heading)
    return [f"{number}. {heading}", *body, ""]


def _client_line(data: dict[str, Any]) -> str:
    """The line that says which client the report is for and how many sessions with no recorded
    client it leaves out."""
    return (
        f"Sessions recorded for the client {_ascii(data['client'])}: {data['totals']['sessions']}. "
        "Sessions with no recorded client name, left out: "
        f"{data['totals']['sessions_without_client_name']}."
    )


def _empty_sentence(data: dict[str, Any]) -> str:
    folder = _ascii(data["directory"])
    if "client" in data:
        name = _ascii(data["client"])
        if data["since"] is None:
            sentence = f"No recorded session in {folder} has the recorded client name {name}.\n"
        else:
            sentence = (
                f"No recorded session in {folder} with a last recorded event at or after "
                f"{_show(data['since'])} has the recorded client name {name}.\n"
            )
        return f"{sentence}{_client_line(data)}\n"
    if data["since"] is None:
        sentence = f"No recorded sessions in {folder}.\n"
    else:
        sentence = (
            f"No recorded session in {folder} has a last recorded event at or after "
            f"{_show(data['since'])}.\n"
        )
    return sentence


def _pairing_sentence(say: dict[str, str], unrecorded: int) -> str:
    """The sentence of section 8, which says where an unpaired response to a call passed on is
    counted; with `unrecorded` calls the guard passed on that the recording does not show as
    calls passed on, it says that those are not counted there."""
    sentence = say["pairing"]
    if not unrecorded:
        return sentence
    if unrecorded == 1:
        added = (
            "The 1 call the guard passed on that is not recorded as a call passed on is not "
            "counted there: whether it was answered is not known."
        )
    else:
        added = (
            f"The {unrecorded} calls the guard passed on that are not recorded as calls passed on "
            "are not counted there: whether they were answered is not known."
        )
    after = "whether it returned an error is not known."
    place = sentence.index(after) + len(after)
    return f"{sentence[:place]} {added}{sentence[place:]}"


def _pairing_body(found: dict[str, Any], sentence: str) -> list[str]:
    body = [
        *_paragraph(sentence),
        "",
        f"  Sessions in which pairing stopped: {found['sessions_stopped']} of {found['sessions']}",
        f"  Responses recorded: {found['responses']}",
        f"  Responses recorded as unpaired: {found['unpaired']}",
        "",
    ]
    if not found["causes"]:
        return [*body, *_paragraph(SENTENCES["pairing_none"])]
    rows = [[row["side"], row["cause"], str(row["sessions"])] for row in found["causes"]]
    body += [
        *_paragraph(SENTENCES["side"]),
        "",
        *_table(["Side", "Cause", "Sessions"], rows, 2),
        "",
        f"  {SENTENCES['causes']}",
    ]
    shown = {row["cause"] for row in found["causes"]}
    for cause, meaning in CAUSE_MEANINGS.items():
        if cause in shown:
            body += textwrap.wrap(
                f"{cause}: {meaning}", WIDTH - 4, initial_indent="    ", subsequent_indent="      "
            )
    return body


def _cause_lines(shown: set[str]) -> list[str]:
    lines = [f"  {SENTENCES['causes']}"]
    for cause, meaning in GUARD_CAUSE_MEANINGS.items():
        if cause in shown:
            lines += textwrap.wrap(
                f"{cause}: {meaning}", WIDTH - 4, initial_indent="    ", subsequent_indent="      "
            )
    return lines


def _guard_ran(found: dict[str, Any]) -> bool:
    """True when the index holds anything of a guard for the sessions in scope."""
    return bool(found["sessions"] or found["tools"] or found["refused_outside_calls"])


def _guard_body(found: dict[str, Any], sessions: int) -> list[str]:
    if not _guard_ran(found):
        return _paragraph(SENTENCES["guard_none"])
    body = [
        *_paragraph(SENTENCES["guard"]),
        "",
        f"  Sessions recorded with the guard on: {found['sessions']} of {sessions}",
        f"  Calls held: {found['held']}",
        f"  Calls confirmed: {found['confirmed']}",
        f"  Calls refused: {found['refused']}",
        "",
    ]
    if "lost" in found:
        lost = found["lost"]
        body += [
            *_paragraph(SENTENCES["guard_lost"]),
            "",
            "  Calls whose message was lost, told by their word: "
            f"{sum(lost.values())} (held {lost['held']}, confirmed {lost['confirmed']}, "
            f"refused {lost['refused']})",
            "",
        ]
    if "unsaid_sessions" in found:
        # When the guard's count below states a difference and is had by a session that lost
        # something with no word, it can have such a call.
        compared = found.get("guard_count", {})
        stated = "unsaid_sessions_with_count" in found and (
            compared.get("not_recorded") or compared.get("recorded_beyond")
        )
        body += [*_paragraph(SENTENCES["guard_unsaid_count" if stated else "guard_unsaid"]), ""]
    if "incomplete_sessions" in found:
        body += [
            *_paragraph(SENTENCES["guard_incomplete"]),
            "",
            "  Sessions whose counts of guarded calls are not complete: "
            f"{found['incomplete_sessions']}",
            "",
        ]
    if "confirmed_no_response" in found:
        body += [*_paragraph(SENTENCES["guard_no_response"]), ""]
    if "open_sessions" in found:
        body += [*_paragraph(SENTENCES["guard_open"]), ""]
    outside = found.get("outside_requests")
    if found["tools"]:
        show = _namer([row["tool"] for row in found["tools"]])
        rows = [
            [show(row["tool"]), str(row["held"]), str(row["confirmed"]), str(row["refused"])]
            for row in found["tools"]
        ]
        body += _table(["Tool", "Held", "Confirmed", "Refused"], rows)
    elif outside is None:
        body += _paragraph(SENTENCES["guard_tools_empty"])
    if outside is not None:
        body += [
            *([""] if found["tools"] else []),
            "  Calls on lines not recorded as a request, tool not known: "
            f"held {outside['held']}, confirmed {outside['confirmed']}",
            "",
            *_paragraph(SENTENCES["guard_outside_calls"]),
        ]
    if "guard_count" in found:
        # Below the totals and their table, so the two stay together.
        body += ["", *_guard_count_lines(found["guard_count"])]
    shown: set[str] = set()
    for key, sentence, header, count in (
        ("refused_by_cause", "guard_causes", "Calls", "calls"),
        ("refused_outside_calls", "guard_outside", "Lines", "count"),
    ):
        if found[key]:
            rows = [[row["cause"], str(row[count])] for row in found[key]]
            body += ["", *_paragraph(SENTENCES[sentence]), "", *_table(["Cause", header], rows)]
            shown |= {row["cause"] for row in found[key]}
    if shown:
        body += ["", *_cause_lines(shown)]
    never = found["never_confirmed"]
    if never["held"]:
        body += [
            "",
            *_paragraph(SENTENCES["guard_never"]),
            "",
            f"  Held calls never confirmed: {_never_figure(never)} of {never['held']}",
        ]
        if "never_confirmed_tool_not_known" in never:
            body.append(
                "  Of them, with no tool on record (on lines not recorded as a request, or lost): "
                f"{never['never_confirmed_tool_not_known']}"
            )
        if never["without_hash"]:
            verb = "has" if never["without_hash"] == 1 else "have"
            body += _paragraph(
                f"{never['without_hash']} of them {verb} no recorded argument hash, so no "
                "later call could be matched with them."
            )
        if "confirmation_not_known" in never:
            said = [SENTENCES["guard_never_unknown"]]
            if never.get("at_most_held_minus_confirmed"):
                said.append(SENTENCES["guard_never_at_most"])
            body += ["", *_paragraph(" ".join(said))]
        elif never.get("at_most_held_minus_confirmed"):
            body += ["", *_paragraph(SENTENCES["guard_never_exact"])]
        for flag, key in (
            ("lost_may_confirm", "guard_maybe"),
            ("unsaid_may_confirm", "guard_maybe_unsaid"),
            ("open_may_confirm", "guard_maybe_open"),
        ):
            if never.get(flag):
                body += ["", *_paragraph(SENTENCES[key])]
        if "held_unlisted" in never:
            body += ["", *_paragraph(SENTENCES["guard_never_unlisted"])]
        if never["tools"]:
            show = _namer([row["tool"] for row in never["tools"]])
            rows = [
                [show(row["tool"]), str(row["never_confirmed"]), str(row["held"])]
                for row in never["tools"]
            ]
            header = "Never confirmed, at least" if "confirmation_not_known" in never else None
            body += ["", *_table(["Tool", header or "Never confirmed", "Held"], rows)]
        elif not never["never_confirmed"] and not (
            {"held_unlisted", "confirmation_not_known"} & set(never)
        ):
            body += ["", *_paragraph(SENTENCES["guard_never_none"])]
    for key in ("guard_on", "guard_off"):
        rows_ = found["writes_not_guarded"][key]
        name = "guard_writes_" + key[len("guard_") :]
        body += ["", *_paragraph(SENTENCES[name if rows_ else name + "_none"])]
        if rows_:
            show = _namer([row["tool"] for row in rows_])
            body += [
                "",
                *_table(["Tool", "Calls"], [[show(r["tool"]), str(r["calls"])] for r in rows_]),
            ]
        if key == "guard_on" and (unrecorded := found.get("guard_count", {}).get("not_recorded")):
            body += ["", *_paragraph(_writes_unrecorded(unrecorded))]
    if "guarded_not_listed" in found:
        body += _guard_names(found["guarded_not_listed"])
    return body


def _writes_unrecorded(unrecorded: int) -> str:
    """What the sentences on calls to write tools without a decision of the guard leave out: the
    calls the guard passed on that the recording does not show as calls passed on."""
    if unrecorded == 1:
        return (
            "This is judged from the calls recorded as requests. 1 call the guard passed on is not "
            "recorded as a call passed on and is not judged here; it may be a call to a tool "
            "VetLayer classes as a write that the guard does not guard."
        )
    return (
        f"This is judged from the calls recorded as requests. {unrecorded} calls the guard passed "
        "on are not recorded as calls passed on and are not judged here; among them may be calls "
        "to tools VetLayer classes as a write that the guard does not guard."
    )


def _never_figure(never: dict[str, Any]) -> str:
    """The held calls never confirmed: a number, or a range when the recording cannot settle
    some of them."""
    if "confirmation_not_known" not in never:
        return str(never["never_confirmed"])
    return f"at least {never['never_confirmed']} and at most {never['never_confirmed_at_most']}"


def _guard_count_lines(found: dict[str, int]) -> list[str]:
    """The guard's own count of calls passed on beside the recording's, when they differ or a
    session has no count."""
    sessions = found["sessions_with_count"] + found["sessions_without_count"]
    body = [
        "  Sessions with the guard's count of calls passed on: "
        f"{found['sessions_with_count']} of {sessions}"
    ]
    if found["not_recorded"] or found["recorded_beyond"]:
        body += [
            "  Calls passed on by the guard's count, in the sessions with the count: "
            f"{found['passed_on_by_guard']}",
            "  Calls passed on as the recording shows them, in the sessions with the count: "
            f"{found['passed_on_recorded']}",
        ]
        if found["not_recorded"]:
            body.append(
                "  Calls passed on by the guard and not recorded as a call passed on: "
                f"{found['not_recorded']}"
            )
        if found["recorded_beyond"]:
            body.append(
                "  Calls recorded as passed on beyond the guard's count: "
                f"{found['recorded_beyond']}"
            )
        body += ["", *_paragraph(SENTENCES["guard_count"])]
        if found["recorded_beyond"]:
            body += ["", *_paragraph(SENTENCES["guard_count_beyond"])]
    if found["sessions_without_count"]:
        body += ["", *_paragraph(SENTENCES["guard_count_missing"])]
    return body


def _guard_names(found: dict[str, Any]) -> list[str]:
    """The guarded tools that no recorded tool list of their session names."""
    looked_at, without = found["sessions"], found["sessions_without_tool_list"]
    body = [""]
    if looked_at:
        body += _paragraph(SENTENCES["guard_names" if found["tools"] else "guard_names_none"])
        body += ["", f"  Sessions with the guard on and a recorded tool list: {looked_at}"]
    if without:
        body.append(f"  Sessions with the guard on and no recorded tool list: {without}")
    if found["tools"]:
        show = _namer([row["tool"] for row in found["tools"]])
        rows = [[show(row["tool"]), str(row["sessions"])] for row in found["tools"]]
        body += ["", *_table(["Tool", "Sessions"], rows)]
    if found["more_tools"]:
        body += ["", f"  Further such tools: {found['more_tools']}"]
    return body


def _may_have_more(scope: str, without_count: bool) -> str:
    """A scope line, and when a session in scope recorded with the guard on has no count of the
    guard, the sentence that says the line's numbers leave that session's calls out."""
    if not without_count:
        return scope
    return f"{scope} A session without the guard's count (section 9) may have more."


_COUNTS = {
    None: "the calls recorded as requests",
    "rows": "the calls recorded as requests and, as <lost>, the confirmed calls told by their word "
    "alone",
    "sessions": "the calls recorded as requests and the confirmed calls told by their word alone",
}


def _scoped(
    body: list[str], outside: int, without_count: bool, lost: str | None = None, also: str = ""
) -> list[str]:
    """The body of a section that counts the calls recorded as requests, headed by a line that
    says so when `outside` calls passed on are not among them. With `lost`, the section also
    counts the confirmed calls told by their word alone, and the line says so: "rows" for
    section 2, which shows them as rows of `<lost>`, "sessions" for section 4, which counts
    their sessions among those with a call passed on. `also` is said after the line's own
    sentences: what the section does at a call it leaves out."""
    if not outside:
        return body
    among = "1 call" if outside == 1 else f"{outside} calls"
    verb = "is" if outside == 1 else "are"
    counts = _COUNTS[lost]
    scope = f"This section counts {counts}. {among} passed on (section 1) {verb} not among them."
    if also:
        scope += f" {also}"
    return [*_paragraph(_may_have_more(scope, without_count)), "", *body]


def _lost_tools(lost: int) -> str:
    """Why section 6 says no more of the `lost` calls told by the guard's word alone."""
    if lost == 1:
        return "its tool is not on record, so a tool listed here may have been called."
    return "their tools are not on record, so a tool listed here may have been called."


def _scoped_listed(
    body: list[str], held: int, confirmed: int, unrecorded: int, without_count: bool, lost: int = 0
) -> list[str]:
    """The body of section 6, which counts the calls recorded as requests, held ones too,
    headed by a line that says so when `held` and `confirmed` lines of calls the guard held or
    confirmed are not recorded as a request, `unrecorded` calls the guard passed on are not
    recorded as calls passed on, or `lost` calls are told by the guard's word alone, whatever
    the word. A call held and confirmed on such lines is one call on two lines, so the lines are
    counted and not the calls. A lost call has no tool on record, so a tool listed as never
    called may have been called."""
    if not (held or confirmed or unrecorded or lost):
        return body
    told = (
        "1 call told by the guard's word alone"
        if lost == 1
        else f"{lost} calls told by the guard's word alone"
    )
    if not (held or confirmed or unrecorded):
        verb = "is" if lost == 1 else "are"
        scope = (
            f"This section counts the calls recorded as requests. {told} (section 9) {verb} not "
            f"among them: {_lost_tools(lost)}"
        )
        return [*_paragraph(_may_have_more(scope, without_count)), "", *body]
    nor = f" Nor {'is' if lost == 1 else 'are'} {told}: {_lost_tools(lost)}" if lost else ""
    calls = (
        "1 call passed on by the guard and not recorded as a call passed on"
        if unrecorded == 1
        else f"{unrecorded} calls passed on by the guard and not recorded as calls passed on"
    )
    if not (held or confirmed):
        verb = "is" if unrecorded == 1 else "are"
        scope = (
            f"This section counts the calls recorded as requests. {calls} (section 9) {verb} not "
            f"among them.{nor}"
        )
        return [*_paragraph(_may_have_more(scope, without_count)), "", *body]
    parts = []
    if held:
        parts.append("1 line of a held call" if held == 1 else f"{held} lines of held calls")
    if confirmed:
        if held:
            parts.append(
                "1 of a confirmed call" if confirmed == 1 else f"{confirmed} of confirmed calls"
            )
        else:
            parts.append(
                "1 line of a confirmed call"
                if confirmed == 1
                else f"{confirmed} lines of confirmed calls"
            )
    scope = (
        "This section counts the calls recorded as requests. Lines not recorded as a request are "
        f"not among them (section 9): {' and '.join(parts)}."
    )
    if unrecorded:
        scope += f" Nor {'is' if unrecorded == 1 else 'are'} {calls}."
    scope += nor
    return [*_paragraph(_may_have_more(scope, without_count)), "", *body]


def render_text(data: dict[str, Any]) -> str:
    """The report as plain ASCII text ending in a newline."""
    head = data["totals"]
    if head["sessions"] == 0:
        return _empty_sentence(data)
    guarded = _guard_ran(data["guard"])
    say = {**SENTENCES, **GUARDED_SENTENCES} if guarded else SENTENCES
    lines = [TITLE]
    if data["since"] is not None:
        lines.append(
            "Window: sessions whose last recorded event is at or after "
            f"{_show(data['since'])}; each is counted whole."
        )
    if "client" in data:
        lines.append(_client_line(data))
    lines.append("")
    passed = " passed on" if guarded else ""
    outside = head.get("tool_calls_not_recorded_as_request", 0)
    lines_outside = data["guard"].get("outside_requests", {})
    held_outside = lines_outside.get("held", 0)
    confirmed_outside = lines_outside.get("confirmed", 0)
    unrecorded = data["guard"].get("guard_count", {}).get("not_recorded", 0)
    without_count = bool(data["guard"].get("guard_count", {}).get("sessions_without_count"))
    # The calls passed on that are not rows: those confirmed on lines not recorded as a request,
    # and those the guard's count has beyond what the recording shows, which counts them already.
    not_rows = min(MAX_COUNT, outside + unrecorded)
    # The calls told by the guard's word alone. A confirmed one is passed on: sections 2 and 4
    # count it, section 2 as a row of the tool `<lost>`, section 4 its session among those with a
    # call passed on; sections 3, 5 and 7 leave it out, for it has no tool and no place among the
    # others (see `_scan`). Section 6 leaves out every lost word, whatever the word.
    lost_words = data["guard"].get("lost", {})
    lost_passed = lost_words.get("confirmed", 0)
    lost_all = min(MAX_COUNT, sum(lost_words.values()))
    not_known_rows = min(MAX_COUNT, not_rows + lost_passed)
    scope_key = (
        "outside_scope_unrecorded"
        if unrecorded
        else "outside_scope"
        if outside
        else "outside_scope_held"
        if held_outside
        else None
    )
    lines += _section(
        1,
        [
            f"  Sessions: {head['sessions']}",
            f"  Tool calls{passed}: {head['tool_calls']}",
            *(
                [
                    "  Of them, on lines not recorded as a request for a tool call: "
                    f"{head['tool_calls_not_recorded_as_request']}"
                ]
                if "tool_calls_not_recorded_as_request" in head
                else []
            ),
            *(
                [
                    "  Calls passed on by the guard's count and not recorded as a call passed on: "
                    f"{unrecorded} (section 9)"
                ]
                if unrecorded
                else []
            ),
            f"  Calls{passed} that returned an error: {head['errors']}",
            f"  Calls{passed} with no recorded response: {head['no_response']}",
            *(
                [
                    "  Tool calls held or refused by the guard and not passed on: "
                    f"{head['calls_answered_by_guard']}"
                ]
                if head["calls_answered_by_guard"]
                else []
            ),
            f"  Sessions in which pairing stopped: {head['pairing_stopped']}",
            f"  Responses recorded as unpaired: {head['unpaired']}",
            f"  First session start: {_show(head['first_session_start'] or 'none')}",
            f"  Last session start: {_show(head['last_session_start'] or 'none')}",
            *(["", *_paragraph(SENTENCES[scope_key])] if scope_key else []),
            *(["", *_paragraph(SENTENCES["outside_scope_lost"])] if lost_passed else []),
        ],
    )
    if data["tools"]:
        show = _namer([row["tool"] for row in data["tools"]])
        rows = [
            [
                show(row["tool"]),
                str(row["calls"]),
                str(row["errors"]),
                str(row["no_response"]),
                _percent(row["error_rate_percent"]),
            ]
            for row in data["tools"]
        ]
        body = [
            *_paragraph(say["tools"]),
            "",
            *_table(["Tool", "Calls", "Errors", "No resp", "Err rate"], rows),
        ]
    else:
        body = _paragraph(say["tools_empty"])
    lines += _section(2, _scoped(body, not_rows, without_count, "rows" if lost_passed else None))
    body = []
    for key in ("pairs", "triples"):
        items = data[key]
        if body:
            body.append("")
        body += _paragraph(say[key] if items else say[key + "_empty"])
        if items:
            show = _namer([name for item in items for name in item["tools"]])
            body += ["", *_sequence_lines(items, show)]
    if data["sequence_limit_reached"]:
        body += ["", *_paragraph(say["limit"])]
    pairs = (
        "A pair or a triple is not counted across a confirmed call told by the guard's word alone."
        if lost_passed
        else ""
    )
    lines += _section(3, _scoped(body, not_known_rows, without_count, also=pairs))
    ending = data["sessions_ending_in_error"]
    figure = (
        f"  {ending['ending_in_error']} of {ending['sessions_with_calls']} sessions "
        f"with a {'tool call passed on' if guarded else 'recorded tool call'}."
    )
    if ending["ending_in_error"]:
        show = _namer([row["tool"] for row in ending["tools"]])
        rows = [[show(row["tool"]), str(row["count"])] for row in ending["tools"]]
        body = [
            figure,
            "",
            *_paragraph(say["ending"]),
            "",
            *_table(["Tool", "Times last"], rows),
        ]
    else:
        body = [figure, "", *_paragraph(say["ending_empty"])]
    lost_sessions = "sessions" if lost_passed else None
    lines += _section(4, _scoped(body, not_rows, without_count, lost_sessions), guarded)
    if data["writes_without_prior_read"]:
        show = _namer([row["tool"] for row in data["writes_without_prior_read"]])
        rows = [
            [show(row["tool"]), str(row["calls"]), str(row["sessions"])]
            for row in data["writes_without_prior_read"]
        ]
        body = [*_paragraph(say["writes"]), "", *_table(["Tool", "Calls", "Sessions"], rows)]
    else:
        body = _paragraph(say["writes_empty"])
    lines += _section(5, _scoped(body, not_known_rows, without_count))
    never = data["never_called"]
    listed = f"  Tools listed: {never['listed']}"
    if never["tools"]:
        show = _namer(never["tools"])
        sentence = say["never" if data["since"] is None else "never_window"]
        body = [
            *_paragraph(sentence),
            "",
            listed,
            f"  Listed and never called: {len(never['tools'])}",
            "",
            *(f"  {show(name)}" for name in never["tools"]),
        ]
    else:
        body = [listed, "", *_paragraph(say["never_empty"])]
    lines += _section(
        6,
        _scoped_listed(body, held_outside, confirmed_outside, unrecorded, without_count, lost_all),
    )
    if data["repeated_calls"]:
        show = _namer([row["tool"] for row in data["repeated_calls"]])
        rows = [
            [
                show(row["tool"]),
                str(row["repeated_calls"]),
                str(row["sessions"]),
                str(row["longest_run"]),
            ]
            for row in data["repeated_calls"]
        ]
        body = [
            *_paragraph(say["repeats"]),
            "",
            *_table(["Tool", "Repeated", "Sessions", "Longest run"], rows),
        ]
    else:
        body = _paragraph(say["repeats_empty"])
    runs = "A run ends at a confirmed call told by the guard's word alone." if lost_passed else ""
    lines += _section(7, _scoped(body, not_known_rows, without_count, also=runs))
    lines += _section(8, _pairing_body(data["pairing"], _pairing_sentence(say, unrecorded)))
    lines += _section(9, _guard_body(data["guard"], head["sessions"]))
    return "\n".join(lines[:-1]) + "\n"


def render_json(data: dict[str, Any]) -> str:
    """The report as one JSON object, indented by two spaces, ASCII only, ending in a newline."""
    return json.dumps(data, indent=2, ensure_ascii=True) + "\n"
