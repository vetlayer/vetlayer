"""The recording beside the HTTP proxy: what clients and server say to each other, in files like
those of the stdio proxy.

**What is recorded.** The body of each POST to the server's path and what comes back: a JSON body
whole, or the events of an event stream, those of a standing GET too. `vetlayer.record` decides
what is written of them. An exchange that breaks off leaves its request and its complete events.

**In which recording.**

1. With a session id, the one in the server's answer or else the one in the request: one recording
   for each. It has its callers: up to 16 of whom the server answered a request with that id with
   a 2xx, by their `Authorization` or without one. It ends when the server accepts a DELETE of the
   session or answers one of these with a 404. What anybody else sends with the id and is not
   answered with a 2xx is not recorded, and ends nothing.
2. Without one, but with an `Authorization` header: one recording for each caller. It ends after
   30 minutes without a request while none runs; the next request starts another.
3. With neither: one recording for all, marked `shared`, with the same 30 minutes.

A header with an empty value is none.

Only a request that the server answered with a 2xx opens a recording; an open one has every
request, answered or not. The end of the run closes them. At most 100 are open: when another is
needed, the one idle longest is closed if that is at least 60 seconds; otherwise the new one is not
recorded, and a sentence says so. A file that is full is closed, and the next message opens
another.

**The disk.** Nothing bounds how many files a run writes. When the disk of the folder has less than
512 MiB free, all recordings are closed and nothing is recorded until it has more; that is looked
at for each new recording and every 5 seconds while one is written. A disk that cannot be asked
counts as having room. A recording that cannot be written is closed, and new ones start after 60
seconds. A sentence says each of these, and the one about too many recordings, at most once an
hour.

**What is not recorded.** The layer's own answers, and answers of another type. A request answered
with a 401 or 403, unless a JSON-RPC response with its id says so: the client sends it again after
it has signed in. A message that is over 16 MiB, compressed or left out for want of room is told
as `lost`, in the next recording it belongs to when none is open; when that is so for too many
callers at once, in every one that opens later. Session ids and `Authorization` values only tell
callers apart, as a keyed hash: the key is made at start, and neither it nor a hash leaves the
memory. No other header is looked at but the two that say how a body is read.

**What it cannot tell.**

- An answer belongs to the request of its own exchange, so clients that share a recording do not
  confuse each other, whatever ids they use. An answer that comes on another stream, such as one
  that the client took up again, is written as `unpaired`. A request of the server is answered in
  another exchange, so those are paired by their ids in the whole recording, and two of the
  server's with one id at the same time are not paired.
- What several clients share is written as if it were of one: the tools, and who the client is.
  One caller with two clients shares a recording too.
- A new recording knows no tools: when the client does not list them again, its calls are written
  as `<unlisted>`.
- A client with a new token is a new caller.
- Requests that run at the same time stand in the order in which their answers began. An event has
  the time its request came or its answer was sent, but never one before that of the event above.

**The relay does not wait for it.** It hands over a copy after a part was sent. One thread owns
every recorder. That thread shares the interpreter with the relay, so while it reads a message of
many MiB other parts can be late by a fraction of a second. At the end it gets 3 seconds; what is
not written by then is missing, and the files it did not close have no `session_end`.
"""

import hashlib
import hmac
import itertools
import math
import queue
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.record import BLANK, Allowlist, Recorder, SaltRefused, load_salt, parse_message

__all__ = [
    "MAX_MESSAGE",
    "NO_KEEP",
    "OVERSIZE",
    "EventParser",
    "Form",
    "Trail",
    "TrailLimits",
    "Unrecorded",
]

MAX_MESSAGE = 16 * 1024 * 1024
MIN_FREE = 512 * 1024 * 1024
RETRY = 60.0
OVERSIZE: Final = object()
NO_KEEP: Final = Allowlist.empty()
TICK = 0.5  # how often the worker looks for idle recordings, in seconds
OVERHEAD = 256  # what a job weighs beside its bytes
SHARED = b"shared"  # the key of the requests that nothing tells apart
UNKNOWN = 0  # the number of an exchange of which nothing is recorded

_LINE_END = re.compile(rb"\r\n|\r|\n")
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"

_IDS = (int, str)  # the types an id that is answered can have

Form = Literal["json", "events"]
_Reason = Literal["close", "error"]
Moment = tuple[datetime, float]  # of the clock on the wall and of the one for durations


@dataclass(frozen=True)
class TrailLimits:
    """Bounds of the recording: counts, seconds and bytes."""

    recordings: int = 100  # open at once
    callers: int = 16  # of a session, that are remembered
    idle: float = 30 * 60.0  # without a request, before the recording of a caller ends
    spare: float = 60.0  # idle, before a recording is closed to make room
    message: int = MAX_MESSAGE
    held: int = 4 * MAX_MESSAGE  # of messages that are not complete, together
    jobs: int = 4096  # that wait for the worker
    bytes: int = 2 * MAX_MESSAGE  # that wait for the worker, unless nothing else does
    finish: float = 3.0  # for the worker at the end
    free: int = MIN_FREE  # that the disk must have
    look: float = 5.0  # how long what the disk has is believed while a recording is written
    retry: float = RETRY  # without a new recording, after one could not be written
    quiet: float = 3600.0  # before a sentence is said again


class EventParser:
    """Takes the messages out of an event stream that arrives in parts cut anywhere.

    `feed` returns the data of each event a part completes, if its type is `message` or none and
    the data is not empty, and `OVERSIZE` in place of an event over `cap`. `held` is how many bytes
    of an unfinished event are kept, never more than `cap`.
    """

    def __init__(self, cap: int = MAX_MESSAGE) -> None:
        self.held = 0
        self._cap = cap
        self._line = bytearray()  # a line whose end has not come
        self._data = bytearray()  # the `data` lines of the event in hand, each with an LF
        self._other = False  # the event is of another type
        self._after_cr = False  # an LF now belongs to the line end before it
        self._at_start = True
        self._skipping = False  # up to the next blank line
        self._inside = False  # while skipping: something of the line in hand has come

    def feed(self, data: bytes) -> list[object]:
        if self._after_cr and data:
            data = data.removeprefix(b"\n")
            self._after_cr = False
        if not data:
            return []
        self._after_cr = data.endswith(b"\r")
        *lines, rest = _LINE_END.split(data)
        found: list[object] = []
        for line in lines:
            self._end_line(line, found)
        if self._skipping:
            self._inside = self._inside or bool(rest)
        elif self.held + len(rest) > self._cap:
            self._skip(inside=True)
            found.append(OVERSIZE)
        else:
            self._line += rest
            self.held += len(rest)
        return found

    def resync(self) -> None:
        """A part is missing: forget the event in hand, and go on after the next blank line that
        cannot be the end of a line that is missing."""
        self._after_cr = False
        self._skip(inside=True)

    def give_up(self) -> None:
        """Forget the event in hand and go on with the next."""
        self._skip(inside=bool(self._line))

    def _skip(self, *, inside: bool) -> None:
        self._skipping, self._inside = True, inside
        self._at_start = False
        self._forget()

    def _forget(self) -> None:
        self._line.clear()
        self._data.clear()
        self._other = False
        self.held = 0

    def _end_line(self, line: bytes, found: list[object]) -> None:
        if self._skipping:
            self._skipping = self._inside or bool(line)
            self._inside = False
            return
        if self.held + len(line) > self._cap:
            self._skip(inside=False)
            found.append(OVERSIZE)
            return
        if self._line:
            line = bytes(self._line) + line
            self._line.clear()
        if self._at_start:
            line = line.removeprefix(_BYTE_ORDER_MARK)
            self._at_start = False
        if line:
            self._field(line)
            self.held = len(self._data)
            return
        if len(self._data) > 1 and not self._other:
            found.append(bytes(self._data[:-1]))
        self._forget()

    def _field(self, line: bytes) -> None:
        name, _, value = line.partition(b":")
        value = value.removeprefix(b" ")
        if name == b"data":
            self._data += value + b"\n"
        elif name == b"event":
            self._other = value not in (b"", b"message")


class _Body:
    """As `EventParser`, for an answer that is one message: `finish` gives it."""

    def __init__(self, cap: int) -> None:
        self.held = 0
        self._cap = cap
        self._data: bytearray | None = bytearray()

    def feed(self, data: bytes) -> list[object]:
        if self._data is None:
            return []
        if self.held + len(data) > self._cap:
            self.give_up()
            return [OVERSIZE]
        self._data += data
        self.held += len(data)
        return []

    def give_up(self) -> None:
        self._data = None
        self.held = 0

    def finish(self) -> list[object]:
        return [] if self._data is None else [bytes(self._data)]


class Unrecorded:
    """What the relay tells about one exchange. This one is not recorded."""

    def answered(
        self,
        status: int,
        form: Form | None = None,
        *,
        encoded: bool = False,
        session: bytes | None = None,
    ) -> None:
        """The status line is there. `form` says how the body is read, None that it is not;
        `session` is the key of the session id in the answer."""

    def part(self, data: bytes) -> None:
        """This part of the body was sent to the client."""

    def ended(self, *, whole: bool) -> None:
        """The exchange is over; `whole` when the answer came to its end. Later calls do
        nothing."""


@dataclass(eq=False)
class _Flight:
    """The exchanges that run for one key."""

    running: int = 0  # the event loop's
    ended: int = 0  # the worker's: those that began before this step are of an ended session


def _quiet(method: Callable[..., None]) -> Callable[..., None]:
    """The method of an exchange, with nothing raised into the relay."""

    @wraps(method)
    def call(self: "_Exchange", *args: Any, **options: Any) -> None:
        try:
            method(self, *args, **options)
        except Exception:
            self._trail.failures += 1

    return call


class _Exchange(Unrecorded):
    """One request and its answer. The event loop calls the methods and sets the fields; the
    worker reads them after it got a job, and owns the last ones."""

    def __init__(
        self, trail: "Trail", method: str, body: bytes, session: bytes | None, caller: bytes | None
    ) -> None:
        self._trail = trail
        self.number = next(trail.numbers)
        self._method = method
        self._request: bytes | None = body if method == "POST" else None
        self._came = trail.now()
        self._session = session
        self.caller = caller
        self._form: Form | None = None
        self._encoded = False
        self._gap = False  # a part since the last one that was handed over is missing
        self._known = False  # the worker got a job of this exchange
        self._over = False
        self.accepted = False
        self.reads_events = False
        self.signs_in = False  # the client will send the request again, unless it was answered
        self.ends_session = False  # if its caller has the session
        self.ended_at = 0
        # The worker's
        self.reader: EventParser | _Body | None = None
        self.withheld: tuple[bytes | None, Moment] | None = None
        self.asked: set[tuple[type, object]] | None = None  # the ids of the withheld requests
        self.skipped = False
        self._take_off(session or caller or SHARED)

    def _take_off(self, key: bytes) -> None:
        """This exchange runs from now on, for this key."""
        self.key = key
        self.began = self._trail.step()
        self.flight = self._trail.flying.setdefault(key, _Flight())
        self.flight.running += 1

    def _land(self) -> None:
        """This exchange does not run any more, or not for this key."""
        self.flight.running -= 1
        if not self.flight.running and self._trail.flying.get(self.key) is self.flight:
            del self._trail.flying[self.key]

    @_quiet
    def answered(
        self,
        status: int,
        form: Form | None = None,
        *,
        encoded: bool = False,
        session: bytes | None = None,
    ) -> None:
        self.accepted = 200 <= status <= 299
        self.signs_in = status in (401, 403)
        if self._session is not None:
            deleted = self._method == "DELETE" and self.accepted
            self.ends_session = deleted or status == 404
        if self._method == "POST" or (self._method == "GET" and self.accepted):
            self._form = form if self._method == "POST" or form == "events" else None
            self._encoded = encoded
            self.reads_events = form == "events"
            if self.accepted and session is not None and session != self.key:
                self._land()
                self._take_off(session)
        self._hand_over_request()
        if self._method == "GET" and self.accepted:
            self._hand_over("accepted", None)

    @_quiet
    def part(self, data: bytes) -> None:
        if self._form is None or self._over or not data:
            return
        if self._encoded:
            self._form = None
            if not self._hand_over("unreadable", None):
                self._trail.drop(self, "server")
            return
        if self._gap and self._form == "json":
            return
        if self._hand_over("part", data, len(data)):
            self._gap = False
        else:
            self._gap = True
            self._trail.drop(self, "server")

    @_quiet
    def ended(self, *, whole: bool) -> None:
        if self._over:
            return
        self._over = True
        self.ended_at = self._trail.step()
        try:
            self._hand_over_request()
            if self._known or self.ends_session:
                # The worker has to hear of the end of what it knows. Those jobs are few: each
                # stands for one the queue took or for an exchange that ran.
                self._hand_over("end", whole and not self._gap, always=self._known)
        finally:
            self._land()

    def _hand_over_request(self) -> None:
        body, self._request = self._request, None
        if body is None:
            return
        if len(body) > self._trail.limits.message:
            taken = self._hand_over("request", None, at=self._came)
        else:
            taken = self._hand_over("request", body, len(body), at=self._came)
        if not taken:
            # Nothing of the exchange is recorded, so both sides miss something.
            self._form = None
            self._trail.drop(self, "client")
            self._trail.drop(self, "server")

    def _hand_over(
        self,
        kind: str,
        data: object,
        size: int = 0,
        *,
        at: Moment | None = None,
        always: bool = False,
    ) -> bool:
        job = (kind, self, data, self._gap, at or self._trail.now(), size + OVERHEAD)
        taken = self._trail.submit(job, always)
        self._known = self._known or taken
        return taken


@dataclass(eq=False)
class _Group:
    """An open recording, and what its requests have in common."""

    key: bytes
    recorder: Recorder
    lasts: bool  # it is a session's, and does not end by being idle
    used: float
    callers: set[bytes | None] = field(default_factory=set)  # who has the session


class _Drop(NamedTuple):
    """Something the queue did not take. If its request was `accepted`, it has a recording or
    would have opened one. It has no key when nobody knows any more whose it was."""

    key: bytes | None
    side: str
    accepted: bool = True
    caller: bytes | None = None  # of what was not accepted


class Trail:
    """The recordings of one run of the proxy.

    `start` starts the worker, which makes the folder and reads the salt; `close` ends it. The
    methods between are for the event loop: they return at once and never raise. `say` prints
    the sentence with the key it is given.
    """

    def __init__(
        self,
        directory: Path,
        *,
        say: Callable[[str], None],
        allowlist: Allowlist = NO_KEEP,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        limits: TrailLimits = TrailLimits(),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limits = limits
        self.failures = 0
        self.off = False
        self.flying: dict[bytes, _Flight] = {}  # changed by the event loop only
        self.numbers = itertools.count(UNKNOWN + 1)  # of the exchanges
        self._directory = Path(directory)
        self._say = say
        self._allowlist = allowlist
        self._max_file_bytes = max_file_bytes
        self._clock = clock
        self._monotonic = monotonic
        self._key = secrets.token_bytes(32)
        self._jobs: queue.SimpleQueue[tuple | None] = queue.SimpleQueue()
        # What was put is counted by the loop, and what is done by the worker: no lock is needed.
        self._put = self._put_bytes = 0
        self._done = self._done_bytes = 0
        self._steps = 0
        self._dropped: dict[_Drop, int] = {}  # and how many jobs were put before each
        self._lock = threading.Lock()  # of `_dropped`, held for a moment
        self._worker: threading.Thread | None = None
        self._abandoned = False
        self._reason: _Reason = "close"
        # The worker's
        self._salt = b""
        self._groups: dict[bytes, _Group] = {}
        # The sides of which something is missing in the recording of a key that is not open.
        self._untold: dict[bytes | None, set[str]] = {}
        self._at: Moment = (datetime.now(UTC), 0.0)  # what the clocks of the recorders say
        self._held = 0
        self._told: dict[str, float] = {}  # when each sentence was said
        self._looked = 0.0  # at the disk
        self._resume = -math.inf  # no new recording before

    def start(self) -> None:
        self._worker = threading.Thread(target=self._work, name="vetlayer-proxy-trail", daemon=True)
        try:
            self._worker.start()
        except Exception:
            self._worker = None
            self.off = True
            self._say("recording_off")

    def close(self, reason: _Reason = "close") -> None:
        """Let the worker finish what waits and close every recording, for a few seconds. After
        that it calls no recorder any more. Called when the event loop has ended."""
        if self._worker is None:
            return
        self._reason = reason
        self._jobs.put(None)
        self._worker.join(self.limits.finish)
        self._abandoned = True

    # For the event loop

    def key(self, kind: bytes, values: Sequence[bytes]) -> bytes | None:
        """What stands for the values of a header, None when there are none but empty ones: the
        only place where such a value is seen here."""
        values = [value for value in values if value]
        if not values:
            return None
        digest = hmac.new(self._key, kind, hashlib.sha256)
        for value in values:
            digest.update(b"%d:" % len(value) + value)
        return kind + digest.digest()

    def exchange(
        self, method: str, body: bytes, *, session: bytes | None = None, caller: bytes | None = None
    ) -> Unrecorded:
        """An exchange that begins now. `session` and `caller` are keys of the request."""
        if self.off or method not in ("POST", "GET", "DELETE"):
            return Unrecorded()
        try:
            return _Exchange(self, method, body, session, caller)
        except Exception:
            self.failures += 1
            return Unrecorded()

    def now(self) -> Moment:
        return self._clock(), self._monotonic()

    def submit(self, job: tuple, always: bool) -> bool:
        """Queue a job for the worker; False when there is no room for it."""
        if self.off:
            return True
        size = job[-1]
        waiting = self._put - self._done
        if waiting and not always:
            too_large = self._put_bytes - self._done_bytes + size > self.limits.bytes
            if waiting >= self.limits.jobs or too_large:
                return False
        self._put += 1
        self._put_bytes += size
        self._jobs.put(job)
        return True

    def step(self) -> int:
        """A number after which everything that begins or ends has a greater one."""
        self._steps += 1
        return self._steps

    def drop(self, exchange: _Exchange, side: str) -> None:
        """Remember that something `side` said is missing. When too many drops are remembered,
        every open recording is told and, if the server accepted the request, every later one."""
        accepted = exchange.accepted
        what = _Drop(exchange.key, side, accepted, None if accepted else exchange.caller)
        with self._lock:
            if what not in self._dropped and len(self._dropped) >= self.limits.jobs:
                what = _Drop(None, side, accepted)
            self._dropped.setdefault(what, self._put)

    # The worker

    def _work(self) -> None:
        try:
            self._salt = load_salt(self._directory)
        except Exception as error:
            self.off = True
            self._say("salt_unusable" if isinstance(error, SaltRefused) else "recording_off")
            return
        looked = 0.0
        job: tuple | None = ()
        while job is not None and not self._abandoned:
            try:
                job = self._jobs.get(timeout=TICK)
            except queue.Empty:
                job = ()
            try:
                self._tell_drops()
                if job:
                    self._do(*job[:-1])
                if not job or time.monotonic() - looked > TICK:
                    looked = time.monotonic()
                    self._close_idle()
            except Exception:
                self.failures += 1
            finally:
                if job:
                    self._done_bytes += job[-1]
                    self._done += 1
        for group in list(self._groups.values()):
            self._close(group)

    def _tell_drops(self) -> None:
        """Tell the recordings what is missing, after all that was put before it, or keep it for
        one that will open."""
        if not self._dropped:
            return
        with self._lock:
            due = [what for what, put in self._dropped.items() if put <= self._done]
            for what in due:
                del self._dropped[what]
        for what in due:
            if what.key is None:
                if what.accepted:
                    self._keep(what)
                for group in list(self._groups.values()):
                    self._lose(group, what.side)
            elif what.key not in self._groups:
                if what.accepted:
                    self._keep(what)
            elif self._has_place(what):
                self._lose(self._groups[what.key], what.side)

    def _keep(self, what: _Drop) -> None:
        full = what.key not in self._untold and len(self._untold) >= self.limits.jobs
        self._untold.setdefault(None if full else what.key, set()).add(what.side)

    def _do(self, kind: str, exchange: _Exchange, data: Any, gap: bool, at: Moment) -> None:
        self._at = at
        if kind == "request":
            if exchange.signs_in and self._has_place(exchange):
                # Not counted as held: the relay keeps the same bytes while the exchange runs.
                exchange.withheld = (data, at)
            else:
                self._request(exchange, data)
        elif kind == "unreadable":
            self._answer(exchange, [OVERSIZE])
        elif kind == "part":
            self._part(exchange, data, gap)
        elif kind == "end":
            self._end(exchange, data)
        group = self._groups.get(exchange.key)
        if exchange.accepted and group is not None and len(group.callers) < self.limits.callers:
            group.callers.add(exchange.caller)

    def _has_place(self, what: "_Exchange | _Drop") -> bool:
        """Whether a request is recorded: the server accepted it, or its recording is open and,
        if that is a session's, its caller has the session."""
        group = self._groups.get(what.key) if what.key is not None else None
        known = group is not None and (not group.lasts or what.caller in group.callers)
        return what.accepted or known

    def _request(self, exchange: _Exchange, body: bytes | None) -> None:
        if not self._has_place(exchange):
            recorded = False
        elif body is None:
            recorded = self._tell(exchange, "lost", "client")
        else:
            message = parse_message(body, line=False)
            recorded = message is BLANK or self._tell(exchange, "message", "client", message)
        # An answer is not recorded without its request.
        exchange.skipped = not recorded

    def _part(self, exchange: _Exchange, data: bytes, gap: bool) -> None:
        if exchange.skipped:
            return
        if exchange.reader is None:
            made = EventParser if exchange.reads_events else _Body
            exchange.reader = made(self.limits.message)
        reader = exchange.reader
        before = reader.held
        if gap and isinstance(reader, EventParser):
            reader.resync()
        found = reader.feed(data)
        if self._held - before + reader.held > self.limits.held:
            reader.give_up()
            found.append(OVERSIZE)
        self._held += reader.held - before
        self._answer(exchange, found)

    def _answer(self, exchange: _Exchange, found: list[object]) -> None:
        for data in found:
            message = OVERSIZE if data is OVERSIZE else parse_message(data, line=False)
            if message is BLANK or (exchange.signs_in and not self._let_in(exchange, message)):
                continue
            if message is OVERSIZE:
                self._tell(exchange, "lost", "server")
            else:
                self._tell(exchange, "message", "server", message)

    def _let_in(self, exchange: _Exchange, message: object) -> bool:
        """Record a withheld request, if `message` is a response with its id or, for a batch, the
        id of one of its requests."""
        if exchange.withheld is None or type(message) is not dict or not _is_response(message):
            return False
        body, came = exchange.withheld
        if exchange.asked is None:
            asked = None if body is None else parse_message(body, line=False)
            exchange.asked = _request_ids(asked)
        number = message["id"]
        if type(number) not in _IDS or (type(number), number) not in exchange.asked:
            return False
        exchange.withheld = None
        exchange.signs_in = False
        sent, self._at = self._at, came
        self._request(exchange, body)
        self._at = sent
        return True

    def _end(self, exchange: _Exchange, whole: bool) -> None:
        reader = exchange.reader
        if reader is not None:
            self._held -= reader.held
            exchange.reader = None
            if whole and isinstance(reader, _Body):
                self._answer(exchange, reader.finish())
        exchange.withheld = None
        group = self._groups.get(exchange.key)
        if group is not None:
            group.used = max(group.used, self._at[1])
            self._call(group, "finish", exchange.number)
        if exchange.ends_session and self._has_place(exchange):
            exchange.flight.ended = max(exchange.flight.ended, exchange.ended_at)
            if group is not None:
                self._close(group)

    # The recordings

    def _tell(self, exchange: _Exchange, method: str, *args: object) -> bool:
        """Call the recorder of an exchange; False when it has none."""
        if exchange.skipped or exchange.began < exchange.flight.ended:
            return False
        if self._groups and self._monotonic() - self._looked >= self.limits.look:
            self._look_at_the_disk()
        group = self._groups.get(exchange.key)
        if group is None and exchange.accepted:
            group = self._open(exchange.key)
        if group is None:
            return False
        group.used = max(group.used, self._at[1])
        self._call(group, method, *args, exchange=exchange.number)
        return True

    def _say_at_times(self, key: str) -> None:
        now = self._monotonic()
        if now - self._told.get(key, -math.inf) >= self.limits.quiet:
            self._told[key] = now
            self._say(key)

    def _look_at_the_disk(self) -> bool:
        """Whether the disk has room; when it has not, every recording is closed."""
        self._looked = self._monotonic()
        try:
            room = shutil.disk_usage(self._directory).free >= self.limits.free
        except Exception:
            room = True
        if not room:
            for group in list(self._groups.values()):
                self._close(group)
            self._say_at_times("disk_low")
        return room

    def _open(self, key: bytes) -> _Group | None:
        if self._monotonic() < self._resume or not self._look_at_the_disk():
            return None
        if len(self._groups) >= self.limits.recordings:
            idle = [group for group in self._groups.values() if group.key not in self.flying]
            oldest = min(idle, key=lambda group: group.used, default=None)
            if oldest is None or self._monotonic() - oldest.used < self.limits.spare:
                self._say_at_times("recordings_full")
                return None
            self._close(oldest)
        recorder = Recorder(
            self._directory,
            salt=self._salt,
            allowlist=self._allowlist,
            clock=lambda: self._at[0],
            monotonic=lambda: self._at[1],
            max_file_bytes=self._max_file_bytes,
            transport="http",
            shared=key == SHARED,
        )
        group = _Group(key, recorder, key.startswith(b"session"), self._at[1])
        self._groups[key] = group
        if recorder.failed:
            self._give_up(group)
            return None
        for side in sorted(self._untold.pop(key, set()) | self._untold.get(None, set())):
            self._lose(group, side)
        return self._groups.get(key)

    def _close_idle(self) -> None:
        now = self._monotonic()
        for group in list(self._groups.values()):
            idle = now - group.used >= self.limits.idle and group.key not in self.flying
            if idle and not group.lasts:
                self._close(group)

    def _lose(self, group: _Group, side: str) -> None:
        """Tell a recording that something is missing of an exchange it does not know."""
        self._call(group, "lost", side, exchange=UNKNOWN)
        self._call(group, "finish", UNKNOWN)

    def _call(self, group: _Group, method: str, *args: object, **options: int) -> None:
        if self._abandoned:
            return
        try:
            getattr(group.recorder, method)(*args, **options)
        except Exception:
            self.failures += 1
        if group.recorder.failed:
            self._give_up(group)
        elif group.recorder.full:
            self._close(group)

    def _give_up(self, group: _Group) -> None:
        """A recording cannot be written: close it, and open no other for a while."""
        self._close(group, "error")
        self._resume = self._monotonic() + self.limits.retry
        self._say_at_times("write_failed")

    def _close(self, group: _Group, reason: _Reason | None = None) -> None:
        self._groups.pop(group.key, None)
        if self._abandoned:
            return
        before = self._at
        try:
            self._at = self.now()
            group.recorder.close(reason or self._reason)
        except Exception:
            self.failures += 1
        finally:
            self._at = before


def _request_ids(message: object) -> set[tuple[type, object]]:
    """The ids of the requests in a message, each with its type: 1 and true are equal here."""
    items = message if type(message) is list else [message]
    return {
        (type(item["id"]), item["id"])
        for item in items
        if type(item) is dict and "method" in item and type(item.get("id")) in _IDS
    }


def _is_response(message: dict[Any, Any]) -> bool:
    return (
        message.get("jsonrpc") == "2.0"
        and "id" in message
        and "method" not in message
        and ("result" in message) != ("error" in message)
    )
