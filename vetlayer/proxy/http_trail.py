"""The recording beside the HTTP proxy: what clients and server say to each other, in files like
those of the stdio proxy.

**What is recorded.** The body of each POST to the server's path and what comes back: a JSON body
whole, or the events of an event stream, those of a standing GET too. `vetlayer.record` decides
what is written of them. An exchange that breaks off leaves its request and its complete events.

**What the guard decided.** With a guard, `guarded` gives each recording the name of the token
parameter and the guarded tools, so it says `guard: true` and names the tools, as over stdio. A
request that the guard held, confirmed or refused is recorded as the client sent it, never as it
was forwarded, with the word and, for a refusal, the cause. So a held call and the call that
confirms it have one `args_hash`, whether the client used the token or the form. The layer's own
answer is recorded with the sender `proxy`, in the exchange of its request. In such a recording a
call without a word is one that was let through. Nothing of a request is handed over before the
guard has decided: a client that leaves first leaves nothing. A decision and its call go in one
job, so the call is never written without its word. If the queue has no room for the job, the call
is told as `lost`, as any other message, but with its word and nothing else of it: one event for
each, from a room of its own (`LOST_WORD_ROOM` words, apart from the queue and its limits), which
the file also has (`LOST_RESERVE`). What does not fit that room, or cannot be written, is counted,
and the next recording of its key, or the one that is open, says in its `session_end` that its
counts of guarded calls are not complete (`guard_unwritten`). A message that is lost in any of these
ways has its word told the same way: the queue does not take it, it is over 16 MiB or does not fit
the room for kept calls, it fills a file and does not fit an empty one, the recorder cannot write
it, or there is no place for a recording of its key, which has the word and the mark in its next.
A recording that stopped counts it as missed and its key says the same mark.

**In which recording.**

1. With a session id, the one in the server's answer or else the one in the request: one recording
   for each. It has its callers: up to 16 of whom the server answered a request with that id with
   a 2xx, by their `Authorization` or without one. With a guard they are the last 16: the one the
   server accepted last is the newest, and the oldest goes; without, the first 16. It ends when
   the server accepts a DELETE of the session or answers one of these with a 404. What anybody
   else sends with the id and is not answered with a 2xx is not recorded, and ends nothing. A
   request that the layer answers itself has no answer of the server, so the guard says whether
   the server has accepted its caller in this session (`Verdict.accepted` in `http_guard`). Only
   then it counts as a 2xx does here.
   With a guard, when the trail closes the recording of a session, because the file is full or
   another needs the place, it remembers its callers, for the last 4096 sessions. Their next
   request can be a held call, which the server never answers, and it opens another recording,
   whatever the server answers it, but for a 401 or a 403. A session that ends, with a DELETE or a
   404, is forgotten. A caller that the guard knows by its session id alone can still have calls
   held after the session has ended, for the server is not asked again; those are in a new
   recording of that session.
2. Without one, but with an `Authorization` header: one recording for each caller. It ends after
   30 minutes without a request while none runs; the next request starts another.
3. With neither: one recording for all, marked `shared`, with the same 30 minutes.

A header with an empty value is none.

Only a request that the server answered with a 2xx, or one that the guard answers itself for a
caller the server accepted, opens a recording, and so does one that filled a file, which goes on in
the next with the callers of the first; an open one has every request, answered or not, but those
refused with a 401 or 403. One exception: a call that the guard confirmed is handed over before it
goes to the server, so it is recorded whatever comes back, if its caller is accepted. A confirmed
call of a caller that its recording does not know yet is kept by the worker, with its moment, until
the server accepts it with a 2xx; then it is recorded before anything of the answer. Without a 2xx
it goes with the exchange; a kept call that the server refuses with a 401 or a 403 counts as a
refused request, for it is in no file. A 2xx wakes the worker at once, with the status line, and
the call is recorded even when its session ended meanwhile: in the recording that is open for that
session, or else in a new one for such calls. That ends with the last of them, unless a caller has
come to it by then. What is kept counts in what the trail holds, and one that does not fit is told
as `lost` when the 2xx comes. A caller whose access was withdrawn (accepted before, refused with a
401 or 403 now) can still add rows to a recording it had been in, until that ends. It runs nothing
by it. A confirmed call that was lost, for it did not fit, is told as `lost` with its word, and the
report counts it as one of the confirmed calls, with no tool. The body of a 401 or 403 stays out,
and the call does not count in the sentence about refused requests. The end of the run closes them.
At most 1,000 are open. There are fewer, but 100 at least, where the process may open so few files
that requests would lack them, and where `max_total_mb` is under 8. Each keeps in memory what the
tool list says of each tool, 1 to 6 KB for a tool, by its parameters, and the ids it has seen that
are text, about 130 bytes each and 100,000 at most. When another is needed, the one idle longest is
closed if that is at least 60 seconds; otherwise the new one is not recorded, and a sentence says
so, at most once an hour. It is the same when a file cannot be opened because too many are open; the
other recordings go on. A file that is full is closed, and the next message opens another. A single
message of a client that filled a file is told again, once, as the first of the next, so that its
answer pairs there; if it does not fit in an empty file either, it is lost. An answer of the server
that does not fit stays lost, and so does a batch, because a part of it can be in the file already.
The answer of the layer itself that fills a file is lost, as one of the server is.

**Room.** Recordings grow with use, and VetLayer deletes none of them. Whoever runs it needs a plan
for how long to keep them, and removes old ones themselves. A recording that has ended, one whose
last line is a `session_end` or that an earlier run left without one, can be removed from `sessions`
at any time. One that is still open can be too, but what is written to it after that is gone with
it, and the disk has its room back only when the recording ends. Nobody is told, with one exception:
with `require_recording`, the next confirmed call of that recording finds that its file or the
folder of it was removed or moved, that another file has its name, or that the file was emptied,
cut short or added to, as by a tool that copies a log and empties it. That call is refused and that
recording ends, no other. The next request of its caller or session opens a new file, which has the
word of the refused call.

**When recording stops.** For one of three reasons; requests are relayed as before, but for
guarded calls with `require_recording` (see below).

- The disk of the folder has less than 512 MiB free. It starts again at 640 MiB. That is looked at
  for each new recording, and every 5 seconds while one is written or recording is stopped for
  it. A disk that cannot be asked counts as having room.
- The files in `sessions` have as many bytes as `max_total_mb` of `config.toml` allows, 10 GiB
  where it is not set: all regular files there, of earlier runs and of other proxies too, and the
  notes and last lines that the open recordings still need. The folder is read at start, every 5
  minutes and before a start; between that, only what this run writes is added, so with other
  proxies there can be more for so long. It starts again when a twentieth of the budget is free,
  and 1 MiB at least, which is looked at every 60 seconds.
- A recording could not be written. The next one is tried after 60 seconds.

It starts again with a request that is recorded, never without one. What the server says before
that is not recorded, and an answer to a request that was not recorded is not either, later too.
That holds when the queue did not take the request: nothing of its answer is told, the server's
nor the layer's own.

Every open recording is closed then, with the note `recording_stopped` before its last line where
that can still be written. The first recording after it has the note `recording_started_again`,
with the time of the stop and how many requests were not recorded, those of all callers together.
So has the next one of each caller or session whose recording the stop had closed, for the last
4096 of them. A sentence says each stop and each start.

**When a guarded call has to be recorded.** With `require_recording = true` under `[guard]`, no
confirmed call reaches the server unless its request, with the word `confirmed`, is in a recording
and that file was flushed to the disk first. A call is held, and the user asked, only when its
request with the word `held` is in a recording; that is not flushed. The relay waits for it
(`on_record`), for up to 5 seconds (`TrailLimits.confirm`). Other requests do not wait for the disk.
Up to 250 calls (`TrailLimits.waiting`) wait at once, 50 of one caller (`TrailLimits.waiting_each`),
and each of them holds one of the 500 places for POSTs meanwhile. One more is refused at once, on a
disk that works too. A caller is here whom the guard takes for one: an `Authorization` value, or
else a session id, or else all.

A call that is not recorded first is refused with the cause `not_recorded`, and the token or the
form it came with is used up. The reason does not matter: there is no recording at all, it has
stopped, this write or the flush fails, somebody removed, moved, emptied or cut the file or added
to it, the queue is full, too many calls wait, no recording or no next file can be opened, the
session has ended, the worker does not answer in time, something is at fault, or the proxy is
ending. Three cases are stricter than without the option:

- A caller that has no place in a recording yet is refused, where its confirmed call is otherwise
  kept until the server accepts it. Any other request that the server accepts gives it a place.
- The request must be in the file whole. One that is told as `lost`, or that would be shortened to
  fit its line, is refused each time it is sent.
- While 1,000 recordings are open and in use, or as many as the process may have, the guarded
  calls of one more client are refused.

What is told of such a call, in the file or later, is `refused` with `not_recorded`, never `held` or
`confirmed`. The limit of that is a call that is in the file already when it is refused: the flush
failed, the worker was in the middle of it when the time was up, the proxy was told to end, or
somebody had cut the file at the end of a line, or added to it, before the call was written. The
file can then say `confirmed` or `held`, and has the layer's refusal as the answer, if that can
still be written. The report counts a `confirmed` call with an answer of the layer as refused. It
cannot tell a `held` one with a refusal from one with a proposal, so that stays `held`. Of a
`confirmed` one with no answer it says that it may not have been sent.

What this does not promise:

- `confirmed` in a file does not prove that the call ran. The client can have left, or the server
  can be down.
- The answer of the server is recorded as any other. It can be lost, and the call has run then.
- The flush is `os.fsync`. On macOS that does not empty the drive's own cache, so a loss of power
  can still take the last lines. The entry of a new file in its folder is not flushed either.
- Of the file only its place and its size are looked at. A file that somebody cut and filled up
  again to the same size is not noticed. Who can write in the folder can change what it says.
- The worker does the flush. A slow disk delays the recording of all other messages, never the
  messages.

**The guard's count.** With a guard, the last line of a recording ends with `guard_passed_on`, how
many of its tool calls the guard passed on: those it let through and those it confirmed. The worker
counts a call for the recording that it gives it to, before the recorder has it, so a call whose
message is lost or cannot be written is in the count and not in the file, and the report says how
many are. That is so for a call that the queue did not take, too; when nobody knows any more whose
it was, it is counted in one recording. A call that is in no recording is in no count: one that came
while recording was stopped, was refused by the server with a 401 or 403, or had no place. A
confirmed one of these whose word is told later counts where that is told, and one whose word there
was no room for is not counted, for the recording says that it is not complete. With
`require_recording`, a confirmed call counts once it is recorded and goes on, so a call that was
written as `confirmed` and then refused is not in it, and the file can show more than the count:
the disk did not take it in time, the client had left, or the proxy was ending. In the last two
cases the call can be counted already; it is taken off, unless its file had ended before that.

**What is not recorded.** The layer's own answers, but those that the guard gives to a request of
the client, and answers of another type. A guard answer that has no id answers no request, such as
the one to a batch, and is not recorded. The question that the layer asks the server, to learn
whether it accepts a caller, is not recorded, nor is the server's answer to it, nor is there a mark
that it was asked. The value of the token parameter, the `requestState` in `params` and the
layer's own answers, the text of a proposal among them, are never written. Elsewhere only what an
entry of the allowlist names is written, as of any text: a token or a state that a client puts in
another place is text like the rest. It is worth something only to the caller who was given it,
once, before it expires. A request that the server refused with a 401 or 403 and that
answer, whatever is in it: such requests are only counted, in memory, and one line says at the end
how many there were. So is a request of the client when the server refuses the question about it
with a 401 or 403, and with a 404 it ends the session of a caller who has it, but it is not
recorded: it would stand there without a word. A message that is over 16
MiB, compressed or left out for want of room is told as `lost`, in the next recording it belongs
to when none is open; when that is so for too many callers at once, in every one that opens later.
Session ids and `Authorization` values only tell callers apart, as a keyed hash: the key is made
at start, and neither it nor a hash leaves the memory. No other header is looked at but the two
that say how a body is read.

**What it cannot tell.**

- An answer belongs to the request of its own exchange, so clients that share a recording do not
  confuse each other, whatever ids they use. An answer that comes on another stream, such as one
  that the client took up again, is written as `unpaired`. A request of the server is answered in
  another exchange, so those are paired by their ids in the whole recording, and two of the
  server's with one id at the same time are not paired.
- What several clients share is written as if it were of one: the tools, and who the client is.
  One caller with two clients shares a recording too.
- A new recording knows no tools: when the client does not list them again, its calls are written
  as `<unlisted>`, but those of a guarded tool, which have its name (see door 3 of `record.py`).
- A client with a new token is a new caller.
- A client that leaves before the status line of its first call in a session counts as not
  accepted, so its call is in no file, also when it ran at the server: nothing tells the trail
  that the server accepted it.
- When recording stops and no file can say so, a short one is tried at once and at the end of the
  run. A disk that takes no first line either time cannot say anything: that is the limit.
- A server that refuses callers with a 200 and an error inside looks to the relay like one that
  accepted them, so such callers can cause recordings.
- Requests that run at the same time stand in the order in which their answers began; with a
  guard, those that it held, confirmed or refused stand in the order of the decisions, but a
  confirmed call that was kept stands where its answer began. An event has
  the time its request came or its answer was sent, but never one before that of the event above.

**The relay does not wait for it**, but for a guarded call with `require_recording`. It hands over a
copy after a part was sent. One thread owns every recorder. That thread shares the interpreter with
the relay, so while it reads a message of many MiB other parts can be late by a fraction of a
second. At the end it gets 3 seconds; what is not written by then is missing, and the files it did
not close have no `session_end`. With many recordings open and a slow disk those can be most of
them; what is owed for a guarded call is told first. A guarded call that has to be recorded can be
refused when the worker is busy with all of them for so long.
"""

import asyncio
import contextlib
import hashlib
import hmac
import itertools
import math
import os
import queue
import re
import secrets
import shutil
import stat
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any, Final, Literal, NamedTuple

from vetlayer.config import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_TOTAL_BYTES
from vetlayer.record import (
    BLANK,
    GUARD_WORDS,
    LOST_WORD_ROOM,
    Allowlist,
    Recorder,
    SaltRefused,
    load_salt,
    parse_message,
)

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
MIB = 1024 * 1024
MIN_FREE = 512 * MIB
FREE_AGAIN = 640 * MIB
RETRY = 60.0
OVERSIZE: Final = object()
NO_KEEP: Final = Allowlist.empty()
LEFT_SESSIONS = 4096  # the sessions whose callers are remembered, whatever the queue holds
TICK = 0.5  # how often the worker looks for idle recordings, in seconds
PASS = 0.1  # how long it closes idle ones at one look, in seconds
OVERHEAD = 256  # what a job weighs beside its bytes
ENDING = 1024  # bytes that are left under the budget for each open file, for its last two lines
_ASKED = {True: {"lose_word": False}, False: {}}  # see `Trail._tell`
# What is told of a guarded call that waited to be recorded and was not: it was not sent.
_NOT_RECORDED = {"guard": "refused", "cause": "not_recorded"}
SHARED = b"shared"  # the key of the requests that nothing tells apart
UNKNOWN = 0  # the number of an exchange of which nothing is recorded

_LINE_END = re.compile(rb"\r\n|\r|\n")
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"

Form = Literal["json", "events"]
_Reason = Literal["close", "error"]
_Cause = Literal["disk_low", "budget_spent", "write_failed"]  # and the key of its sentence
Moment = tuple[datetime, float]  # of the clock on the wall and of the one for durations


@dataclass(frozen=True)
class TrailLimits:
    """Bounds of the recording: counts, seconds and bytes."""

    recordings: int = 1000  # open at once; `recordings_at_once` in http.py can give fewer
    callers: int = 16  # of a session, that are remembered
    idle: float = 30 * 60.0  # without a request, before the recording of a caller ends
    spare: float = 60.0  # idle, before a recording is closed to make room
    message: int = MAX_MESSAGE
    held: int = 4 * MAX_MESSAGE  # of messages that are not complete, together
    jobs: int = 4096  # that wait for the worker
    bytes: int = 2 * MAX_MESSAGE  # that wait for the worker, unless nothing else does
    finish: float = 3.0  # for the worker at the end
    confirm: float = 5.0  # for the worker to record a guarded call that waits for that
    # Such calls that wait at once. Each holds one of the relay's 500 places for POSTs meanwhile, so
    # half of those are left for the rest.
    waiting: int = 250
    waiting_each: int = 50  # of these, those of one caller
    free: int = MIN_FREE  # that the disk must have
    free_again: int = FREE_AGAIN  # that it must have before recording starts again
    look: float = 5.0  # how long what the disk has is believed
    recount: float = 300.0  # how long the size of the folder is believed, but for what is added
    retry: float = RETRY  # before the next try, when recording stopped for the other two reasons
    quiet: float = 3600.0  # before `recordings_full` or `files_full` is said again


def free_space(directory: Path) -> int:
    return shutil.disk_usage(directory).free


def folder_size(directory: Path) -> int:
    """The sizes of all regular files in `<directory>/sessions`, whoever wrote them. A link is not
    followed, and a folder inside is not looked into."""
    total = 0
    try:
        found = os.scandir(directory / "sessions")
    except FileNotFoundError:
        return 0
    with found:
        for entry in found:
            try:
                status = entry.stat(follow_symlinks=False)
            except OSError:
                continue  # it was removed meanwhile
            if stat.S_ISREG(status.st_mode):
                total += status.st_size
    return total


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

    def decided(
        self,
        word: str | None,
        cause: str | None = None,
        *,
        accepted: bool = False,
        call: bool = False,
    ) -> None:
        """The guard decided about the request of this exchange, which was `withheld` until now:
        `word` is `held`, `confirmed` or `refused`, with `cause` for the last, or None for a
        request that goes on as it is; `call` says that this is a tool call. `accepted` says that
        the server has accepted this caller in this session."""

    async def on_record(self, word: str, *, accepted: bool = False) -> bool:
        """As `decided`, for a call that may only go on, or be asked about, when it is recorded:
        whether the request is in a file with its word (`held` or `confirmed`) and, for
        `confirmed`, the file on the disk. When it is not, the call counts as `refused` with
        `not_recorded`, and so does one whose client leaves meanwhile, or that comes while as many
        wait as may."""
        return False

    def replied(self, answer: bytes) -> None:
        """The layer answered the request itself, with these bytes, and the server got nothing."""

    def refused_by_server(self, status: int) -> None:
        """The server answered the guard's question with a 401, 403 or 404, and that is what the
        client gets. The request is not recorded."""


@dataclass(eq=False)
class _Flight:
    """The exchanges that run for one key."""

    running: int = 0  # the event loop's
    late: int = 0  # the worker's: kept calls recorded after the end of the session, and running
    ended: int = 0  # the worker's: those that began before this step are of an ended session


class _Promise:
    """Between the event loop, where a call waits, and the worker, which records it. The loop makes
    it, waits for its end and takes it back when it did not wait any longer."""

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._end: asyncio.Future[None] = self._loop.create_future()
        self._lock = threading.Lock()  # of the next two, held for a moment
        self._said: bool | None = None
        self._taken_back = False

    async def kept(self, seconds: float) -> bool:
        """What the worker said, or False when it says nothing for so long."""
        await asyncio.wait({self._end}, timeout=seconds)
        return self.take_back()

    def take_back(self) -> bool:
        """Nobody waits any longer: the call is refused, unless the worker had said that it is
        kept, which is what is returned. When the worker is in the middle of it, that is too late
        for the file."""
        with self._lock:
            self._taken_back = self._said is None
            return self._said is True

    def begin(self) -> bool:
        """The worker's turn; False when the call was refused already."""
        with self._lock:
            return not self._taken_back

    def settle(self, kept: bool) -> bool:
        """What the worker says; only the first time counts. False when that came too late or was
        said before."""
        with self._lock:
            if self._taken_back or self._said is not None:
                return False
            self._said = kept
        with contextlib.suppress(RuntimeError):  # the loop has ended
            self._loop.call_soon_threadsafe(self._wake)
        return True

    def _wake(self) -> None:
        if not self._end.done():
            self._end.set_result(None)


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
        self,
        trail: "Trail",
        method: str,
        body: bytes,
        session: bytes | None,
        caller: bytes | None,
        withheld: bool,
    ) -> None:
        self._trail = trail
        self.number = next(trail.numbers)
        self._method = method
        self._body: bytes | None = body if method == "POST" else None
        # With `withheld`, the request waits for the guard, and a client that leaves leaves nothing.
        self._request: bytes | None = None if withheld else self._body
        self.word: str | None = None  # what the guard decided about the request
        self.cause: str | None = None
        self.call = False  # it is a tool call that the guard let through and decided nothing about
        self._fixed = False  # the request was handed over, and so the key may not change
        self._untaken = False  # the queue did not take it, and so nothing of its answer is told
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
        self.ends_session = False  # if its caller has the session
        self.refused = False  # the server answered with a 401 or a 403
        self.ended_at = 0
        # The worker's
        self.reader: EventParser | _Body | None = None
        self.skipped = False
        # A confirmed call that had no place yet: its body and moment, until the server accepts it.
        self.waiting: tuple[bytes | None, Moment] | None = None
        # The queue did not take its confirmed request, and no place was known for its caller: the
        # word is told if the server accepts the request. See `Trail.lose_word`.
        self.owes = False
        self.told_word = False  # the worker's: the word of this request was told or kept
        self.late = False  # it was kept, and its session ended before it was recorded
        self.counted: _Group | None = None  # the recording whose callers its caller was added to
        # For a call that waits to be recorded; `kept` says that it is, and on the disk if it must.
        self.promise: _Promise | None = None
        self.kept = False
        self.passed_in: _Group | None = None  # the recording that counted that call
        self._take_off(session or caller or SHARED)

    @property
    def passes(self) -> bool:
        """Whether this is a tool call that the guard passed on."""
        return self.call or self.word == "confirmed"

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
        if status in (401, 403):
            self._request = None
            self.refused = True
            # A call that the guard confirmed was recorded before it went on, if its caller had a
            # place; one that was kept is counted by the worker, for it is in no file.
            if self.word is None:
                self._trail.refused += 1
            return
        ok = 200 <= status <= 299
        self.accepted = self.accepted or ok
        if ok and self.owes:
            self.owes = False
            self._trail.lose_word(self)  # it is accepted now, and so it has a place
        if self._session is not None:
            deleted = self._method == "DELETE" and ok
            self.ends_session = deleted or status == 404
        if self._method == "POST" or (self._method == "GET" and ok):
            self._form = form if self._method == "POST" or form == "events" else None
            self._encoded = encoded
            if self._untaken:
                self._form = None
            self.reads_events = form == "events"
            # What was handed over keeps its recording: the worker reads the key for each job.
            if ok and session is not None and session != self.key and not self._fixed:
                self._land()
                self._take_off(session)
        self._hand_over_request()
        if ok and (self._method == "GET" or self.word == "confirmed"):
            self._hand_over("accepted", None)

    @_quiet
    def decided(
        self,
        word: str | None,
        cause: str | None = None,
        *,
        accepted: bool = False,
        call: bool = False,
    ) -> None:
        self.call = call and word is None
        self._decide(word, cause, accepted)

    def _decide(self, word: str | None, cause: str | None, accepted: bool) -> None:
        if self._over or self._body is None:
            return
        self.word, self.cause = word, cause
        self.accepted = self.accepted or accepted
        # It counts from now: a session that ended while the guard decided is not its own.
        self.began = self._trail.step()
        self._request, self._body = self._body, None
        if word is not None:
            # Before the request goes on: its token is spent, and it may run.
            self._hand_over_request()

    async def on_record(self, word: str, *, accepted: bool = False) -> bool:
        trail, kept = self._trail, False
        who = self.caller or self._session or SHARED  # whom the guard takes for one
        already = trail.waiters.get(who, 0)
        if trail.waits >= trail.limits.waiting or already >= trail.limits.waiting_each:
            self.decided(_NOT_RECORDED["guard"], _NOT_RECORDED["cause"], accepted=accepted)
            return False
        trail.waits += 1
        trail.waiters[who] = already + 1
        try:
            self.promise = _Promise()
            self._decide(word, None, accepted)
            # Without a worker nobody says anything, and at the end of the run nothing is sent.
            handed = self._fixed and not self._untaken and not trail.off
            if handed and not trail.ending:
                kept = await self.promise.kept(trail.limits.confirm) and not trail.ending
        except Exception:
            trail.failures += 1
        finally:
            trail.waits -= 1
            trail.waiters[who] -= 1
            if not trail.waiters[who]:
                del trail.waiters[who]
            if not kept and self.promise is not None and self.promise.take_back():
                # It is recorded and counted, and is refused all the same: the proxy ends, or the
                # client has left.
                self._hand_over("back", None, always=True)
        return kept

    @_quiet
    def replied(self, answer: bytes) -> None:
        if self._over or not self._fixed or self._untaken:
            return
        if not self._hand_over("own", answer, len(answer)):
            self._trail.drop(self, "server")

    @_quiet
    def refused_by_server(self, status: int) -> None:
        if self._over:
            return
        self._request = self._body = None
        if status in (401, 403):
            self._trail.refused += 1
        elif status == 404 and self._session is not None:
            self.ends_session = True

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
        self._fixed = True
        if len(body) > self._trail.limits.message:
            taken = self._hand_over("request", None, at=self._came)
        else:
            taken = self._hand_over("request", body, len(body), at=self._came)
        if not taken:
            # Nothing of the exchange is recorded, so both sides miss something.
            self._form, self._untaken = None, True
            if self.word is None:
                self._trail.drop(self, "client", request=True)
            else:
                # The guard decided about it: the word is told, in a room of its own.
                if self.promise is not None:
                    self.word, self.cause = _NOT_RECORDED["guard"], _NOT_RECORDED["cause"]
                self._trail.lose_word(self)
            self._trail.drop(self, "server", request=True)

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
    # Who has the session, the last ones, the one who was accepted last at the end.
    callers: dict[bytes | None, None] = field(default_factory=dict)
    counted: int = 0  # how much of its file is in the size of the folder
    passed_on: int = 0  # the tool calls of it that the guard passed on


@dataclass(eq=False)
class _Stop:
    """Recording has stopped, and has not started again."""

    cause: _Cause
    since: datetime
    retry: float = 0.0  # not tried again before
    missed: int = 0  # requests that would have been recorded
    said: bool = False  # a file that can be read says that recording stopped
    closed: dict[bytes, _Group] = field(default_factory=dict)


@dataclass(eq=False)
class _Away:
    """What the next recording for a key says, after a stop closed the last one."""

    since: datetime
    missed: int


class _Drop(NamedTuple):
    """Something the queue did not take. If its request was `accepted`, it has a recording or
    would have opened one. It has no key when nobody knows any more whose it was."""

    key: bytes | None
    side: str
    accepted: bool = True
    caller: bytes | None = None  # of what was not accepted


@dataclass(eq=False)
class _Dropped:
    """How often that was dropped, and since when."""

    put: int  # how many jobs were put before
    requests: int = 0  # that were dropped, with all that belongs to them
    calls: int = 0  # of which are tool calls that the guard passed on
    # Of which only a part of the answer was: that is missing if the request is recorded.
    answers: set[_Exchange] = field(default_factory=set)

    def is_lost(self) -> bool:
        return self.requests > 0 or any(
            not exchange.skipped or exchange.waiting is not None for exchange in self.answers
        )


class Trail:
    """The recordings of one run of the proxy.

    `start` starts the worker, which makes the folder and reads the salt; `close` ends it. The
    methods between are for the event loop: they return at once and never raise. `say` prints
    the sentence with the key it is given, and with the number behind it if there is one.
    """

    def __init__(
        self,
        directory: Path,
        *,
        say: Callable[..., None],
        allowlist: Allowlist = NO_KEEP,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_total_bytes: int | None = None,
        limits: TrailLimits = TrailLimits(),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        free: Callable[[Path], int] = free_space,
        size: Callable[[Path], int] = folder_size,
    ) -> None:
        self.limits = limits
        self.failures = 0
        self.refused = 0  # requests, by the server with a 401 or 403
        self._refused_kept = 0  # of those, calls that were kept for the server: the worker counts
        self.off = False
        self.waits = 0  # the guarded calls that wait to be recorded: the event loop counts
        self.waiters: dict[bytes, int] = {}  # of these, those of each caller that has some
        self.ending = False  # set when the proxy is told to end: no call that waits is sent then
        self.flying: dict[bytes, _Flight] = {}  # changed by the event loop only
        self.numbers = itertools.count(UNKNOWN + 1)  # of the exchanges
        self._directory = Path(directory)
        self._say = say
        self._allowlist = allowlist
        self._max_file_bytes = max_file_bytes
        self._budget = DEFAULT_MAX_TOTAL_BYTES if max_total_bytes is None else max_total_bytes
        self._clock = clock
        self._monotonic = monotonic
        self._free = free
        self._size = size
        self._key = secrets.token_bytes(32)
        self._jobs: queue.SimpleQueue[tuple | None] = queue.SimpleQueue()
        # What was put is counted by the loop, and what is done by the worker: no lock is needed.
        self._put = self._put_bytes = 0
        self._done = self._done_bytes = 0
        self._steps = 0
        self._dropped: dict[_Drop, _Dropped] = {}
        self._lock = threading.Lock()  # of `_dropped`, held for a moment
        self._worker: threading.Thread | None = None
        self._abandoned = False
        self._reason: _Reason = "close"
        self._token_param: str | None = None  # with a guard
        self._guarded_tools: tuple[str, ...] = ()
        # The worker's
        self._salt = b""
        self._groups: dict[bytes, _Group] = {}
        # The sides of which something is missing in the recording of a key that is not open.
        self._untold: dict[bytes | None, set[str]] = {}
        self._untold_calls: dict[bytes | None, int] = {}  # the tool calls among it, passed on
        self._at: Moment = (datetime.now(UTC), 0.0)  # what the clocks of the recorders say
        self._held = 0
        self._told: dict[str, float] = {}  # when a sentence that is no stop was said
        self._looked = 0.0  # at the disk
        self._total = 0  # the size of the folder, as far as it is known
        self._recounted = 0.0
        self._promised = 0  # bytes a recorder was given room for in the call that runs
        self._stop: _Stop | None = None
        self._away: dict[bytes, _Away] = {}
        # The callers of the sessions whose recording the trail closed, as far as it was not their
        # end: the next event of one of them may be a call that the server never answers.
        self._left: dict[bytes, dict[bytes | None, int]] = {}
        self._loose = 0  # marks without a key that no recording has heard
        # The words of lost requests that the guard decided about. They have a room of their own,
        # of at most LOST_WORD_ROOM in the loop's `_words`, and as many that wait for a recording
        # to open (`_untold_words`): the queue and the memory limit that lost the request do not
        # lose them. What does not fit is counted for its key (`_overflow`, by the loop;
        # `_incomplete`, by the worker) and the recording says its counts are not complete.
        self._words: deque[tuple[int, _Drop, str, str | None, _Exchange]] = deque()
        self._overflow: dict[_Drop, int] = {}
        self._untold_words: dict[bytes, list[tuple[str, str | None]]] = {}
        self._kept_words = 0
        self._incomplete: dict[bytes | None, int] = {}

    def guarded(self, token_param: str, tools: Iterable[str]) -> None:
        """The proxy has a guard: its recordings say so, and name the tools it holds calls to.
        Called before `start`."""
        self._token_param = token_param
        self._guarded_tools = tuple(sorted(tools))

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
        if self._worker is not None:
            self._reason = reason
            self._jobs.put(None)
            self._worker.join(self.limits.finish)
            self._abandoned = True
        refused, self.refused = self.refused + self._refused_kept, 0
        self._refused_kept = 0
        if refused == 1:
            self._say("refused_one")
        elif refused:
            self._say("refused", refused)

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
        self,
        method: str,
        body: bytes,
        *,
        session: bytes | None = None,
        caller: bytes | None = None,
        withheld: bool = False,
    ) -> Unrecorded:
        """An exchange that begins now. `session` and `caller` are keys of the request. With
        `withheld`, nothing of the request is handed over before `decided` or `refused_by_server`
        is called: it is for a request that a guard decides about first."""
        if self.off or method not in ("POST", "GET", "DELETE"):
            return Unrecorded()
        try:
            return _Exchange(self, method, body, session, caller, withheld)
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

    def drop(self, exchange: _Exchange, side: str, *, request: bool = False) -> None:
        """Remember that something `side` said is missing, with the `request` or without. When
        too many drops are remembered, every open recording is told and, if the server accepted the
        request, every later one. What a stop counts as missed has of those only the accepted ones,
        so it can be too low by the refused requests of who has the session."""
        accepted = exchange.accepted
        if accepted and request:
            self.remember(exchange.key, exchange.caller, exchange.began)  # a caller all the same
        what = _Drop(exchange.key, side, accepted, None if accepted else exchange.caller)
        with self._lock:
            if what not in self._dropped and len(self._dropped) >= self.limits.jobs:
                what = _Drop(None, side, accepted)
            dropped = self._dropped.setdefault(what, _Dropped(self._put))
            if request:
                dropped.requests += 1
                dropped.calls += side == "client" and exchange.passes
            else:
                dropped.answers.add(exchange)

    def lose_word(self, exchange: _Exchange) -> None:
        """Remember the word of a request that the guard decided about and the queue did not take.
        It is told after all that was put before it, as a drop is. With no room left, only that
        one is missing is counted, for the key of the request.

        A request that the server has not accepted is in a recording only if its caller has a
        place there, which the worker knows and the loop does not. So it is queued as it is, and
        if its caller has no place it is owed: when the server accepts the request (a 2xx) it is
        queued again, accepted, and the worker tells it unless it told it the first time. Of the
        three words only `confirmed` can be owed, for it is the only one whose request goes on to
        the server, and so the only one that can make its caller accepted. A held or refused call
        of a caller with no place is in no recording, as it is not when its message is not lost."""
        accepted = exchange.accepted
        if accepted:
            self.remember(exchange.key, exchange.caller, exchange.began)  # a caller all the same
        else:
            exchange.owes = exchange.word == "confirmed"
        what = _Drop(exchange.key, "client", accepted, None if accepted else exchange.caller)
        with self._lock:
            if len(self._words) < LOST_WORD_ROOM and exchange.word in GUARD_WORDS:
                self._words.append((self._put, what, exchange.word, exchange.cause, exchange))
            else:
                # Counted whether or not the server accepted it: whether its caller has a place in
                # a recording is for the worker to say (`_tell_incomplete`). A confirmed call that
                # is owed and is counted here is counted again when its 2xx comes, which makes the
                # count too high, never too low: the recording is not complete either way.
                if what not in self._overflow and len(self._overflow) >= self.limits.jobs:
                    what = _Drop(None, "client", accepted)
                self._overflow[what] = (self._put, self._overflow.get(what, (0, 0))[1] + 1)

    # The worker

    def _work(self) -> None:
        try:
            self._salt = load_salt(self._directory)
        except Exception as error:
            self.off = True
            self._give_up_the_jobs()
            self._say("salt_unusable" if isinstance(error, SaltRefused) else "recording_off")
            return
        try:
            self._recount()
        except Exception:
            self.failures += 1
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
                    if job[1].promise is not None and job[0] == "request":
                        job[1].promise.settle(False)  # after a fault; else it was told already
                    self._done_bytes += job[-1]
                    self._done += 1
        self._finish()

    def _give_up_the_jobs(self) -> None:
        """Nothing is recorded: no call has to wait for it. One that is handed over after `off` was
        set does not wait, see `on_record`."""
        with contextlib.suppress(queue.Empty):
            while True:
                job = self._jobs.get_nowait()
                if job and job[1].promise is not None:
                    job[1].promise.settle(False)

    def _finish(self) -> None:
        """The run ends: tell what is due and close every recording, the last one last. What is
        still owed for a key whose recording is not open (words and marks) is told in one recording
        for all of them, with the shared key, which is then closed. That comes before the others
        are closed, for the time can end among them when they are many and the disk is slow; only
        one is closed before, so that a file can be opened. If that one cannot be opened,
        the last recording that is open says that its counts are not complete, and stays open until
        then: with the time out (`_abandoned`) it has no closing line, and that says it. While
        recording is stopped no file is opened: the note `recording_stopped` in the recordings that
        were open says it, or a short file of its own (`_say_a_stop_alone`), which is tried here
        again if it could not be written; a disk that takes no file at all is the limit. The sides
        of lost requests without a word that wait for a recording (`_untold`) are not told here."""
        try:
            self._tell_drops()
        except Exception:
            self.failures += 1
        keyed = {key: n for key, n in self._incomplete.items() if key is not None}
        if self._untold_words or keyed or self._loose:
            try:
                group = self._groups.get(SHARED)
                if group is None and not self._abandoned and self._stop is None:
                    if len(self._groups) > 1:
                        self._close(next(iter(self._groups.values())))
                    if not self._abandoned:  # the time can end in that closing
                        group = self._open(SHARED, ending=True)
                if group is not None:
                    for key in list(self._untold_words):
                        for word, cause in self._untold_words.pop(key):
                            self._kept_words -= 1
                            self._lose_word(group, word, cause)
                    if count := sum(keyed.values()) + self._loose:
                        self._incomplete, self._loose = {}, 0
                        self._call(group, "guard_incomplete", count)
                    self._close(group)
                elif self._groups:
                    self._call(list(self._groups.values())[-1], "guard_incomplete")
            except Exception:
                self.failures += 1
        for group in list(self._groups.values()):
            self._close(group)
        if self._stop is not None and not self._abandoned:
            self._say_a_stop_alone(self._stop)

    def _tell_drops(self) -> None:
        """Tell the recordings what is missing, after all that was put before it, or keep it for
        one that will open. While recording is stopped nothing is lost, and the requests are
        counted with the others that are missed."""
        self._tell_words()
        if not self._dropped:
            return
        with self._lock:
            due = [
                (what, dropped)
                for what, dropped in self._dropped.items()
                if dropped.put <= self._done
            ]
            for what, _ in due:
                del self._dropped[what]
        for what, dropped in due:
            if self._stop is None and dropped.is_lost():
                self._tell_a_drop(what, dropped.calls)
            # Also when recording stopped because that could not be written.
            if self._stop is not None and what.side == "client" and self._has_place(what):
                self._stop.missed += dropped.requests

    def _tell_words(self) -> None:
        """Tell the recordings the words of the requests the queue did not take, and which
        recordings are not complete for want of room for a word."""
        if not self._words and not self._overflow:
            return
        with self._lock:
            due = []
            while self._words and self._words[0][0] <= self._done:
                due.append(self._words.popleft())
            over = {w: n for w, (put, n) in self._overflow.items() if put <= self._done}
            for w in over:
                del self._overflow[w]
        for _, what, word, cause, exchange in due:
            if not exchange.told_word and self._tell_a_word(what, word, cause):
                exchange.told_word = True
        for what, count in over.items():
            self._tell_incomplete(what, count)

    def _tell_a_word(self, what: _Drop, word: str, cause: str | None) -> bool:
        """Tell a word, or keep it; False when its request has no place in any recording."""
        if not self._has_place(what):
            return False
        if self._stop is not None:
            # Recording has stopped: it is one of the requests that are missed, and its word is
            # told by the next recording of its key.
            self._stop.missed += 1
            self._keep_a_word(what, word, cause)
            return True
        group = self._groups.get(what.key) if what.key is not None else None
        if group is not None:
            self._lose_word(group, word, cause)
        else:
            self._keep_a_word(what, word, cause)
        return True

    def _keep_a_word(self, what: _Drop, word: str, cause: str | None) -> None:
        """Keep a word for the next recording of its key; with no room for it, or no key, count
        it in a mark. That is the only case for a mark."""
        if what.key is not None and self._kept_words < LOST_WORD_ROOM:
            self._untold_words.setdefault(what.key, []).append((word, cause))
            self._kept_words += 1
        else:
            self._tell_incomplete(what, 1)

    def _tell_incomplete(self, what: _Drop, count: int) -> None:
        """Say, in the recording of the key, or in the next one that opens, that a word of
        `count` requests could not be written. A mark without a key is for every recording, as a
        drop without one is: the open ones are told now."""
        group = self._groups.get(what.key) if what.key is not None else None
        told_now = what.key is None and bool(self._groups)
        if what.key is None:
            for open_group in list(self._groups.values()):
                self._call(open_group, "guard_incomplete", count)
        if group is not None and self._has_place(what):
            self._call(group, "guard_incomplete", count)
        elif what.key is None or self._has_place(what):
            full = what.key not in self._incomplete and len(self._incomplete) >= self.limits.jobs
            key = None if full or what.key is None else what.key
            self._incomplete[key] = self._incomplete.get(key, 0) + count
            if key is None and not told_now:
                self._loose += count  # a mark without a key that no recording has heard yet

    def _lose_word(self, group: _Group, word: str, cause: str | None) -> None:
        before = group.recorder.guard_unwritten
        told = self._call(
            group, "lost", "client", guard=word, cause=cause, exchange=UNKNOWN, after=False
        )
        if word == "confirmed" and told and group.recorder.guard_unwritten == before:
            group.passed_on += 1  # one that is not written is told in the next, or is a mark
        self._call(group, "finish", UNKNOWN)

    def _tell_a_drop(self, what: _Drop, calls: int) -> None:
        """Tell what was dropped, with the tool `calls` in it that the guard passed on: those are
        counted in one recording, also when every one is told."""
        if what.key is None:
            groups = list(self._groups.values())
            if what.accepted:
                self._keep(what, 0 if groups else calls)
            for group in groups:
                group.passed_on += calls
                calls = 0
                self._lose(group, what.side)
        elif what.key not in self._groups:
            if what.accepted:
                self._keep(what, calls)
        elif self._has_place(what):
            self._groups[what.key].passed_on += calls
            self._lose(self._groups[what.key], what.side)

    def _keep(self, what: _Drop, calls: int) -> None:
        full = what.key not in self._untold and len(self._untold) >= self.limits.jobs
        key = None if full else what.key
        self._untold.setdefault(key, set()).add(what.side)
        if calls:
            self._untold_calls[key] = self._untold_calls.get(key, 0) + calls

    def _do(self, kind: str, exchange: _Exchange, data: Any, gap: bool, at: Moment) -> None:
        if exchange.waiting is not None and exchange.accepted:
            # The server accepted the confirmed call: it is recorded before anything of the answer.
            (body, self._at), exchange.waiting = exchange.waiting, None
            self._held -= len(body or b"")
            exchange.skipped = False
            # It ran, whatever became of its session meanwhile. Such calls are counted for the
            # session: they do not make their caller one of it, and a recording that only they
            # needed ends with the last of them.
            if exchange.began < exchange.flight.ended:
                exchange.began = exchange.flight.ended
                exchange.late = True
                exchange.flight.late += 1
            self._request(exchange, body)
        self._at = at
        if kind == "request":
            if exchange.promise is not None and not exchange.promise.begin():
                # The relay did not wait any longer, and has refused the call.
                exchange.word, exchange.cause = _NOT_RECORDED["guard"], _NOT_RECORDED["cause"]
                exchange.promise = None
            self._request(exchange, data)
            if exchange.promise is not None:
                exchange.promise.settle(exchange.kept)
        elif kind == "back":
            group = self._groups.get(exchange.key)
            if group is not None and group is exchange.passed_in:
                group.passed_on -= 1
        elif kind == "own":
            self._own(exchange, data)
        elif kind == "unreadable":
            self._answer(exchange, [OVERSIZE])
        elif kind == "part":
            self._part(exchange, data, gap)
        elif kind == "end":
            self._end(exchange, data)
        group = self._groups.get(exchange.key)
        if (
            exchange.accepted
            and group is not None
            and exchange.counted is not group
            and not exchange.late
        ):
            exchange.counted = group  # callers belong to a recording, not to an exchange
            self._add_a_caller(group, exchange.caller)
        elif (
            group is None
            and exchange.accepted
            and not exchange.late
            and not exchange.ends_session
            and exchange.began >= exchange.flight.ended  # not one that outlives its session
        ):
            self.remember(exchange.key, exchange.caller, exchange.began)

    def remember(self, key: bytes, caller: bytes | None, at: int = 0) -> None:
        """The server accepted this caller in the session of a recording that is not open, or
        accepted a request that the queue did not take: it has the session when its recording
        opens. With a guard only, and for the last callers, as an open recording has them. `at` is
        the step at which it began: the end of the session forgets what was before it only."""
        if self._token_param is None or not key.startswith(b"session"):
            return
        with self._lock:
            callers = self._left.pop(key, {})
            callers[caller] = max(at, callers.pop(caller, 0))
            for old in list(callers)[: -self.limits.callers]:
                del callers[old]
            self._left[key] = callers
            for old in list(self._left)[:-LEFT_SESSIONS]:
                del self._left[old]

    def _add_a_caller(self, group: _Group, caller: bytes | None) -> None:
        """The server accepted this caller in the session. With a guard the last callers are kept,
        for the one who is accepted moves to the end and the oldest goes; without, the first."""
        if self._token_param is None:
            if len(group.callers) < self.limits.callers:
                group.callers[caller] = None
            return
        group.callers.pop(caller, None)
        group.callers[caller] = None
        for old in list(group.callers)[: -self.limits.callers]:
            del group.callers[old]

    def _has_place(self, what: "_Exchange | _Drop") -> bool:
        """Whether a request is recorded: the server accepted it, or its recording is open and,
        if that is a session's, its caller has the session, or the caller had it in a recording
        that the trail closed. One that is closed because recording stopped counts as open for
        that."""
        group = self._groups.get(what.key) if what.key is not None else None
        if group is None and what.key is not None and self._stop is not None:
            group = self._stop.closed.get(what.key)
        known = group is not None and (not group.lasts or what.caller in group.callers)
        return what.accepted or known or self._left_by(what)

    def _left_by(self, what: "_Exchange | _Drop") -> bool:
        """Whether this is a caller of a session whose recording the trail closed."""
        with self._lock:  # `remember` takes the callers of a session out and puts them back
            return what.key is not None and what.caller in self._left.get(what.key, ())

    def _request(self, exchange: _Exchange, body: bytes | None) -> None:
        has_place = self._has_place(exchange)
        if not has_place:
            # One that has to be recorded first is not kept for the server: it does not get there.
            if (
                exchange.word == "confirmed"
                and exchange.waiting is None
                and exchange.promise is None
            ):
                self._wait_for_the_server(exchange, body)
            recorded = False
        elif body is None:
            # Told as lost, with the word the guard decided: nothing of the request.
            told = {"guard": exchange.word, "cause": exchange.cause}
            if exchange.promise is not None:
                told = _NOT_RECORDED
            recorded = self._tell(exchange, "lost", "client", **told)
        else:
            message = parse_message(body, line=False)
            recorded = message is BLANK or self._tell(
                exchange, "message", "client", message, guard=exchange.word, cause=exchange.cause
            )
        # An answer is not recorded without its request.
        exchange.skipped = not recorded
        if has_place and not recorded and self._stop is not None:
            self._stop.missed += 1

    def _wait_for_the_server(self, exchange: _Exchange, body: bytes | None) -> None:
        """A confirmed call may have run, and its caller is not known to its recording yet: keep
        it until the server accepts it. What is kept counts in what is held; what does not fit is
        told as lost then."""
        if body is not None and self._held + len(body) > self.limits.held // 2:
            body = None
        exchange.waiting = (body, self._at)
        self._held += len(body or b"")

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
            if message is BLANK:
                continue
            if message is OVERSIZE:
                self._tell(exchange, "lost", "server")
            else:
                self._tell(exchange, "message", "server", message)

    def _own(self, exchange: _Exchange, data: bytes) -> None:
        """The layer's own answer. One that answers no request, with no id, is not recorded: it
        stands for nothing the client asked. One with an id that pairing does not accept is, as
        over stdio, and the recorder writes no more of that id than of a server's."""
        message = parse_message(data, line=False)
        if type(message) is dict and type(message.get("id")) in (int, str):
            self._tell(exchange, "message", "proxy", message)

    def _end(self, exchange: _Exchange, whole: bool) -> None:
        if exchange.waiting is not None:
            self._held -= len(exchange.waiting[0] or b"")
            exchange.waiting = None  # it was not accepted
            if exchange.refused:
                self._refused_kept += 1  # it is in no file: it is one of those that are counted
        reader = exchange.reader
        if reader is not None:
            self._held -= reader.held
            exchange.reader = None
            if whole and isinstance(reader, _Body):
                self._answer(exchange, reader.finish())
        group = self._groups.get(exchange.key)
        if group is not None:
            group.used = max(group.used, self._at[1])
            self._call(group, "finish", exchange.number)
        if exchange.late:
            exchange.flight.late -= 1
            if group is not None and not group.callers and not exchange.flight.late:
                self._close(group)  # nobody has the session: it was for such calls only
        if exchange.ends_session and self._has_place(exchange):
            exchange.flight.ended = max(exchange.flight.ended, exchange.ended_at)
            if group is not None:
                self._close(group)
            with self._lock:  # what was heard before its end only
                heard = self._left.get(exchange.key, {})
                for caller in [c for c, at in heard.items() if at <= exchange.ended_at]:
                    del heard[caller]
                if not heard:
                    self._left.pop(exchange.key, None)

    # The recordings

    def _tell(self, exchange: _Exchange, method: str, *args: object, **options: object) -> bool:
        """Call the recorder of an exchange; False when it has none, or could not write that.
        While recording is stopped, only a request opens one."""
        if exchange.skipped:
            return False
        # A call that has to be recorded first is not sent when it is not: `owed` is what is told
        # of a message that does not get into a file.
        first = exchange.promise is not None and method == "message" and args[0] == "client"
        owed = _NOT_RECORDED if first else options
        if exchange.began < exchange.flight.ended:
            # It began before its session ended: it is not recorded, and if the guard decided
            # about it its word is kept for the next recording of its key.
            self._keep_the_word(exchange, method, args, owed)
            return False
        if self._groups and self._monotonic() - self._looked >= self.limits.look:
            cause = self._no_room()
            if cause is not None:
                self._stop_recording(cause)
        group = self._groups.get(exchange.key)
        opens = exchange.accepted or self._left_by(exchange)
        if group is None and opens and (self._stop is None or args[0] == "client"):
            group = self._open(exchange.key)
        if group is None:
            self._keep_the_word(exchange, method, args, owed)
            return False
        group.used = max(group.used, self._at[1])
        # A tool call that the guard passed on counts from here, whatever the recorder makes of it.
        # One that has to be recorded first counts when it is (`_record_first`), or not at all.
        passes = args[0] == "client" and exchange.passes and exchange.promise is None
        group.passed_on += passes
        dropped = group.recorder.dropped
        # A single message of the client with a word that is not written is told again, or its
        # word is told as lost, by the trail: the recorder is asked not to do that itself.
        single = method == "message" and args[0] == "client" and type(args[1]) is not list
        again = single and self._token_param is not None
        if first:
            missing = not self._record_first(group, exchange, args, options)
        else:
            self._call(
                group,
                method,
                *args,
                exchange=exchange.number,
                after=False,
                **options,
                **_ASKED[again],
            )
            missing = again and group.recorder.word_missing
        cut = self._cut(group, method, args, dropped)
        if missing and not cut:
            # It cannot be written, and nothing more is done with it: only its word, or, with
            # none, that it is lost.
            self._lose_message(group, exchange.number, owed)
        written = not (group.recorder.failed or group.recorder.no_room or group.recorder.removed)
        guarded = self._token_param is not None
        if not cut or not guarded:
            self._after_a_call(group)
        if group.recorder.removed:
            self._keep_the_word(exchange, method, args, owed)
        if cut:
            # The message filled the file and is not in it: it is the first of the next, once.
            # With a guard the full file is closed only then, for if no next one opens it has to
            # say so.
            callers, full = group.callers, group
            if guarded:
                del self._groups[full.key]
                self._leave(full)
            group = self._open(exchange.key)
            if guarded:
                if group is not None:
                    full.passed_on -= passes
                    group.passed_on += passes
                else:
                    self._lose_message(full, exchange.number, owed)
                    if self._stop is not None:
                        self._call(full, "guard_incomplete", after=False)
                self._end_file(full)
            if group is None:
                return False
            # The same recording goes on, with who was heard of since.
            group.callers = callers | group.callers
            if first:
                if not self._record_first(group, exchange, args, options):
                    self._lose_message(group, exchange.number, owed)
                self._after_a_call(group)
                if group.recorder.removed:
                    self._keep_the_word(exchange, method, args, owed)
            else:
                self._call(group, method, *args, exchange=exchange.number, **options)
            told = group.recorder
            written = written and not (told.full or told.failed or told.no_room or told.removed)
        if written and self._stop is not None:
            self._start_again(group)
        return written

    def _record_first(
        self, group: _Group, exchange: _Exchange, args: tuple, options: dict[str, object]
    ) -> bool:
        """Write the request of a call that waits for it, whole or not at all, and have the disk
        take it when it is confirmed. Whether it is in the file; `kept` says whether the call may go
        on. The recorder says so itself: that nothing failed is not enough."""
        there = (
            self._call(
                group,
                "message",
                *args,
                exchange=exchange.number,
                after=False,
                lose_word=False,
                whole=True,
                **options,
            )
            and group.recorder.request_written
        )
        if there:
            exchange.kept = options["guard"] == "held" or group.recorder.flush()
            # The relay is told here, for only now it is sure whether the call goes on.
            if exchange.kept and exchange.promise.settle(True) and exchange.passes:
                group.passed_on += 1
                exchange.passed_in = group
        return there

    def _lose_message(self, group: _Group, number: int, options: dict[str, object]) -> None:
        """A message of the client that cannot be written is told as lost, with its word and the
        cause of a refusal if the guard decided about it, and nothing else of it."""
        word = options.get("guard")
        told = {"guard": word, "cause": options.get("cause")} if word in GUARD_WORDS else {}
        self._call(group, "lost", "client", exchange=number, after=False, **told)

    def _keep_the_word(
        self, exchange: _Exchange, method: str, args: tuple, options: dict[str, object]
    ) -> None:
        """A message of the client that the guard decided about is in no recording, and no
        recording is open to say so: its word is kept for the next recording of its key."""
        word = options.get("guard")
        if method in ("message", "lost") and args[0] == "client" and word in GUARD_WORDS:
            caller = None if exchange.accepted else exchange.caller
            what = _Drop(exchange.key, "client", exchange.accepted, caller)
            cause = options.get("cause")
            self._keep_a_word(what, str(word), cause if type(cause) is str else None)

    @staticmethod
    def _cut(group: _Group, method: str, args: tuple, dropped: int) -> bool:
        """Whether a single message of a client was not written because it filled the file. A
        server's answer and a batch are not told again: a part of a batch can be in the file."""
        recorder = group.recorder
        single = method == "message" and args[0] == "client" and type(args[1]) is not list
        return single and recorder.full and recorder.dropped > dropped

    def _recorder(self, shared: bool, room: Callable[[int], bool] | None) -> Recorder:
        return Recorder(
            self._directory,
            salt=self._salt,
            allowlist=self._allowlist,
            clock=lambda: self._at[0],
            monotonic=lambda: self._at[1],
            max_file_bytes=self._max_file_bytes,
            transport="http",
            shared=shared,
            room=room,
            token_param=self._token_param,
            guarded_tools=self._guarded_tools,
        )

    def _open(self, key: bytes, *, ending: bool = False) -> _Group | None:
        stop = self._stop
        if stop is not None and self._monotonic() < stop.retry:
            return None
        cause = self._no_room(stop)
        if cause is not None:
            self._stop_recording(cause)
            return None
        if len(self._groups) >= self.limits.recordings and not ending:
            idle = [group for group in self._groups.values() if group.key not in self.flying]
            oldest = min(idle, key=lambda group: group.used, default=None)
            if oldest is None or self._monotonic() - oldest.used < self.limits.spare:
                self._say_at_times("recordings_full")
                return None
            self._close(oldest)
        recorder = self._recorder(key == SHARED, self._gives_room)
        if recorder.out_of_files:
            # Nothing is wrong with the recordings that are open, so they go on.
            if stop is not None:
                self._wait(stop)
            self._say_at_times("files_full")
            return None
        group = _Group(key, recorder, key.startswith(b"session"), self._at[1])
        group.callers.update(dict.fromkeys(self._left.pop(key, {})))
        self._groups[key] = group
        self._after_a_call(group)
        if key in self._groups:
            self._tell_of_a_stop(group)
        if key not in self._groups:
            return None
        for kept in (key, None):
            group.passed_on += self._untold_calls.pop(kept, 0)
        for side in sorted(self._untold.pop(key, set()) | self._untold.get(None, set())):
            self._lose(group, side)
        # What was kept is taken off only when it was told in a recording that is still open: one
        # that failed while it opened leaves the rest for the next.
        for word, cause in list(self._untold_words.get(key, [])):
            if key not in self._groups:
                break
            self._lose_word(self._groups[key], word, cause)
            if key in self._groups:
                self._untold_words[key].pop(0)
                self._kept_words -= 1
        if not self._untold_words.get(key, True):
            del self._untold_words[key]
        for kept in (key, None):
            count = self._incomplete.get(kept, 0)
            if count and key in self._groups:
                self._call(self._groups[key], "guard_incomplete", count)
                self._loose = 0 if kept is None else self._loose
                if kept is not None and key in self._groups:
                    del self._incomplete[kept]
        return self._groups.get(key)

    def _say_at_times(self, key: str) -> None:
        now = self._monotonic()
        if now - self._told.get(key, -math.inf) >= self.limits.quiet:
            self._told[key] = now
            self._say(key)

    def _close_idle(self) -> None:
        """Close the idle recordings, for `PASS` seconds: many can be idle at once, and a guarded
        call can wait for the worker. The rest are closed at the next looks."""
        now, began = self._monotonic(), time.monotonic()
        for group in list(self._groups.values()):
            idle = now - group.used >= self.limits.idle and group.key not in self.flying
            if idle and not group.lasts:
                self._close(group)
                if time.monotonic() - began >= PASS:
                    break

    def _lose(self, group: _Group, side: str) -> None:
        """Tell a recording that something is missing of an exchange it does not know."""
        self._call(group, "lost", side, exchange=UNKNOWN)
        self._call(group, "finish", UNKNOWN)

    def _call(
        self, group: _Group, method: str, *args: object, after: bool = True, **options: object
    ) -> bool:
        """Call a method of the recorder of a group, and then look at what became of it, unless
        the caller has more to say to it first (`after` False) and looks itself. False when it was
        not called, or raised."""
        if self._abandoned:
            return False
        done = True
        try:
            getattr(group.recorder, method)(*args, **options)
        except Exception:
            self.failures += 1
            done = False
        if after:
            self._after_a_call(group)
        return done

    def _after_a_call(self, group: _Group) -> None:
        self._count(group)
        if group.recorder.failed:
            self._stop_recording("write_failed")
        elif group.recorder.no_room:
            self._stop_recording("budget_spent")
        elif group.recorder.full or group.recorder.removed:
            self._close(group)

    def _close(self, group: _Group, reason: _Reason | None = None) -> None:
        self._groups.pop(group.key, None)
        self._leave(group)
        self._end_file(group, reason)

    def _end_file(self, group: _Group, reason: _Reason | None = None) -> None:
        if self._abandoned:
            return
        before = self._at
        try:
            self._at = self.now()
            group.recorder.close(reason or self._reason, self._count_of(group))
        except Exception:
            self.failures += 1
        finally:
            self._at = before
            self._count(group)

    def _count_of(self, group: _Group | None) -> int | None:
        """The guard's count for the closing line; without a guard there is none."""
        if self._token_param is None:
            return None
        return 0 if group is None else group.passed_on

    def _leave(self, group: _Group) -> None:
        """Remember who had the session of a recording that is closed. A session that ends forgets
        them: `_end` does that after this."""
        if self._token_param is None or not group.lasts or not group.callers:
            return
        for caller in group.callers:
            self.remember(group.key, caller)

    # The room

    def _recount(self) -> None:
        """Read the size of the folder; one that cannot be read is as large as it was. What this
        run wrote is in the files by now, those that are open too."""
        self._recounted = self._monotonic()
        try:
            self._total = self._size(self._directory)
        except Exception:
            pass

    def _count(self, group: _Group) -> None:
        """Add what was written since the last time."""
        self._promised = 0
        self._total += group.recorder.written - group.counted
        group.counted = group.recorder.written

    def _gives_room(self, size: int) -> bool:
        """For the recorders, before each line. The one that opens is not among the groups yet."""
        endings = ENDING * (len(self._groups) + 1)
        if self._total + self._promised + size + endings > self._budget:
            return False
        self._promised += size
        return True

    def _no_room(self, stop: _Stop | None = None) -> _Cause | None:
        """Why nothing can be recorded now, if so. What a `stop` came from must be better by a
        margin, so that recording does not stop and start all the time."""
        self._looked = self._monotonic()
        was = None if stop is None else stop.cause
        try:
            low = self.limits.free_again if was == "disk_low" else self.limits.free
            if self._free(self._directory) < low:
                return "disk_low"
        except Exception:
            pass  # a disk that cannot be asked counts as having room
        if stop is not None or self._looked - self._recounted >= self.limits.recount:
            self._recount()
        if was == "budget_spent":
            spent = self._total > self._budget - max(self._budget // 20, MIB)
        else:
            spent = not self._gives_room(ENDING)
            self._promised = 0
        return "budget_spent" if spent else None

    def _stop_recording(self, cause: _Cause) -> None:
        """Close every recording, each with a note where that can still be written. During a stop
        this is a try that failed, and says something only when the reason is another one."""
        if self._abandoned:
            return
        try:
            self._at = self.now()
        except Exception:
            self.failures += 1
        stop, new = self._stop, self._stop is None
        told = stop is not None and stop.cause == cause
        if stop is None:
            stop = self._stop = _Stop(cause, self._at[0])
        stop.cause = cause
        for group in list(self._groups.values()):
            self._note_a_stop(stop, group.recorder)
            self._close(group, "error" if group.recorder.failed else None)
            stop.closed[group.key] = group
        if new:
            self._say_a_stop_alone(stop)
        self._wait(stop)
        if not told:
            self._say(cause)

    def _note_a_stop(self, stop: _Stop, recorder: Recorder) -> None:
        """The note that recording stopped; if it cannot be written, the closing line says that
        the counts are not complete, for it can still be written once. Without that line too the
        file has no end, which says it as well; only one without its first line says nothing."""
        try:
            stop.said = stop.said or recorder.written > 0
            before = recorder.dropped
            if not recorder.failed:
                recorder.note("recording_stopped")
            if (recorder.failed or recorder.dropped > before) and not recorder.guard_unwritten:
                recorder.guard_incomplete()
        except Exception:
            self.failures += 1

    def _say_a_stop_alone(self, stop: _Stop) -> None:
        """With a guard, when no file says that recording stopped: one short file, of the shared
        key, says it. It asks the budget for no room. It is tried when recording stops and once
        more at the end of the run; a disk that takes it neither time is the limit."""
        if stop.said or self._token_param is None:
            return
        try:
            recorder = self._recorder(True, None)
            if not recorder.out_of_files:
                self._note_a_stop(stop, recorder)
                recorder.close(self._reason, self._count_of(None))
                self._total += recorder.written
        except Exception:
            self.failures += 1

    def _wait(self, stop: _Stop) -> None:
        """Set when recording is tried again."""
        wait = self.limits.look if stop.cause == "disk_low" else self.limits.retry
        stop.retry = self._monotonic() + wait

    def _tell_of_a_stop(self, group: _Group) -> None:
        """What a new recording says when it is the first after a stop, or its key had one that a
        stop closed. That it was said is kept once a message is written too."""
        stop, away = self._stop, self._away.get(group.key)
        if stop is None and away is None:
            return
        since = away.since if away is not None else stop.since
        missed = sum(what.missed for what in (stop, away) if what is not None)
        self._call(group, "note", "recording_started_again", stopped=since, missed=missed)
        if self._stop is None:
            self._away.pop(group.key, None)

    def _start_again(self, group: _Group) -> None:
        """The first recording after a stop has its first message."""
        stop, self._stop = self._stop, None
        if stop is None:
            return
        for away in self._away.values():
            away.missed += stop.missed
        for key in stop.closed:
            self._away.setdefault(key, _Away(stop.since, stop.missed))
        self._away.pop(group.key, None)
        for key in list(self._away)[: -self.limits.jobs]:
            del self._away[key]
        self._say("recording_on")
