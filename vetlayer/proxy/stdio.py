"""The stdio proxy: relays a client's MCP stream to a child process and records it.

Without a guard the relay moves bytes. It reads whatever is available from the client and
writes it to the child at once, and does the same from the child to the client; it never
splits, decodes, parses or re-encodes, it has no size limit, and it never writes anything of
its own to the client or to the child. With a guard the relay works in lines and writes lines
of its own: see "With the guard on" below. Everything else here holds for both. The client's
descriptors may be blocking or not. The child's stderr is the proxy's stderr, and the child
inherits the environment and the working directory. The child is started in a session of its
own, so it leads a process group; "the child" below means that group, and a descendant that
moved itself into a session of its own is outside what the proxy can end.

Recording is beside the relay. Before a chunk is written, a reference to it goes to a bounded
queue, so a response can never be recorded ahead of its request; a full queue drops the event
and counts it, so the relay never waits for the recorder. A chunk whose write then fails is
still recorded. One worker thread keeps the order in which chunks were relayed across both
directions, cuts each direction into lines on `\n` only (a trailing `\r` stays in the line,
where it is JSON whitespace; a last line without a newline is a line) and hands each line to
the `Recorder`: `parse_message` on the raw bytes, then `Recorder.message`. The proxy is the
caller that owes the recorder every line, so it calls `Recorder.lost(side)` for what it does
not hand over whole: a line over `MAX_LINE` (once per line), a line the splitter fails on,
and the chunks dropped from a full queue. A drop is counted per side at the moment it
happens, and the worker reports it (`lost` for each side whose count moved: several drops
between two reports are told with one call, so `session_end.lost` counts reports, not
chunks) before it hands over anything else, from either side, so a line the peer answered
is never recorded ahead of the loss of what it answered; the partial line a drop cut is
discarded, and at the end of the stream it is discarded before the last line is flushed.
The one `Recorder.note` is `upstream_stdin_closed`: it is queued in order with the lines
around it, or, when the queue is full, flagged and written the next time the worker acts;
it is written once.
`Outcome.dropped` counts every line of the stream that was not handed to `Recorder.message`:
dropped, skipped, over the cap, still queued or unprocessed when the session ended. After a
drop, the part of the stream that is lost is skipped up to the next line start, so no two
pieces of different lines are ever joined. Exceptions from the recorder are swallowed and
counted in `Outcome.failures`.
The worker is the only caller of the recorder, and calls `Recorder.close` once, after its last
call, so the recorder is never entered by two threads at once. A worker that has not finished
within `Timings.recorder` is abandoned: it starts no further call, and the recorder is left
unclosed.

How a session ends. The proxy ends when the child has exited and everything the child wrote
has been written to the client, or when the client's read end is gone. There is no time bound
on that while the client can still read: a client that reads slowly gets every byte.

- The client closes its stdin: the child's stdin is closed and nothing more. Ending a server
  that does not stop at EOF is then the client's job, as it is without the proxy: it signals
  the proxy, which ends the child's group. With the guard on, the end of the client's input is
  seen only when no answer of the proxy waits to be written: see "With the guard on".
- The child stops reading its stdin but keeps it open. Once the bytes relayed to it fill the
  pipe, the thread that reads the client waits inside its write to the child and reads the client
  no further. While it waits it looks whether the client has left: hung up on its stdin, which is
  found without reading what still waits there, with nobody to read the proxy's stdout. The child
  then has `Timings.grace` seconds, counted from the later of the client's leaving and the last
  byte the child took, so a byte taken while a write waits starts the grace again. After that the
  session ends as in the next bullet. Once the end of the client's input has been read, what is
  left in the pipe falls under the grace of the next bullet, which runs once, whatever the child
  reads meanwhile. When the child writes after the client has left, that write fails, the client
  is read no further, and the one grace of that ending runs. A client that has closed only one of
  its two streams has not left, and the session waits for the child. When it cannot be told
  whether the client has left, it has not. A write to the child that has begun is not cut by
  another ending while a process of the child's group can read it. One that only a process
  outside the group can read is given up when the session's threads are stopped, also inside a
  line.
- The client is gone on both streams: its stdin is at EOF (or has been closed by the proxy, see
  below) and nobody reads the proxy's stdout, which is found without writing, by polling
  `client_out` for hang-up. The child then has `Timings.grace` seconds to exit; after that its
  group gets SIGTERM, and SIGKILL after `Timings.kill_after`. The recorder's reason is then
  `timeout`. Once the group's leader has exited, what is left of the group is ended at once,
  without the grace, except while a write to the child waits, when the grace of the bullet above
  runs first; the reason is then `close` and the exit code the leader's.
- Some clients leave unseen. The proxy's stdout shows no hang-up when it is a TCP socket whose
  client closes it with nothing left to read, nor when it is a file or `/dev/null`. A stdin that
  is a regular file shows it only once the end of the file has been read. On macOS a named pipe
  does not show that its other end has been closed, so not even the end of the client's input is
  seen. The proxy and the child then stay until the child ends by itself, the proxy is signaled,
  or, for the TCP socket and the named pipe, a line is written to the client, by the child or by
  the proxy: that shows that the client has left, and the child has the one grace. A write to a
  file or `/dev/null` does not fail and ends nothing. To end such a session, send the proxy
  SIGTERM. With the guard on, nothing gets past it meanwhile.
- The client stops reading (a write fails with EPIPE) or the child closes its stdout: the
  client is no longer read, and the same grace and kill ladder runs for a child that lingers.
- SIGTERM, SIGINT or SIGHUP to the proxy: the child's group gets SIGTERM at once and SIGKILL
  after `Timings.kill_after`; what the child had already written is relayed for at most
  `Timings.drain`; the exit code is 128 plus the signal. This is the one place where the
  relay's output is cut by a bound. After `relay_stdio` returns, no thread writes to the
  client, except one that is blocked inside a write to a blocking descriptor at that bound.
- The command cannot be started: nothing is recorded and the exit code is 127 (not found) or
  126 (not runnable).
- A client descriptor that is not open is refused with exit code 2 before anything starts.

Every ending leaves the child's group gone: survivors of the leader's exit are ended too. The
exit code is the child's, as a shell reports it: 128 plus the signal for a child that died of
a signal.

If the child closes its stdin but keeps running, a write to it fails. The proxy then closes
its own descriptor `client_in`, so the client gets the same broken pipe it would get on a
direct connection; the child's output is still relayed and the session ends by the rules
above. This is the one case in which `relay_stdio` closes `client_in`; the thread that polls
it closes it, and client EOF cannot be observed afterward.

With the guard on (`relay_stdio` given a `GuardConfig`), one `vetlayer.guard.Guard` is made
for the session and both directions are relayed in lines, cut on `\\n` only. A `tools/call`
for a guarded tool reaches the child only when this session was given a proposal for that
tool with those arguments and the call carries that proposal's token, unused and not expired;
when the proxy cannot tell, it does not forward. So a call of a tool that is not guarded can be
refused for its name: see "Tool names" in `vetlayer.guard`. Which relay runs is chosen once,
when the session starts.

- Client to child. Nothing of a client line is written to the child before the line is
  complete and the guard has decided it: `Guard.decide_line` for the line without its
  newline, `Guard.decide` with the guard's `OVERSIZE` for a line over the limit below, whose
  bytes are not kept. An unfinished last line at the client's EOF is a line and is decided
  too. A `forward` gives the child exactly the bytes the client sent for the line, with the
  newline when the client sent one (a trailing `\\r` stays, and no newline is added to a last
  line that had none). A `rewrite` gives the child a line of the proxy's own and nothing of
  the client's bytes. An `answer` gives the client a line of the proxy's own and the child
  nothing. A `drop` gives nobody anything. Whatever is not one of these, an exception
  included, is handled as a drop: the line is counted in `GuardCounts.dropped` and the
  session goes on. These are the only writes to the child.
- The limit. This direction has a line limit, `MAX_LINE`: a longer line is dropped, never
  relayed.
- The lines the proxy writes itself are of three kinds: to the child, a confirmed call (the
  client's call without its token); to the client, the guard's answer to a call it holds
  (the proposal and its token) or to a request it refuses (a tool result for a `tools/call`,
  a JSON-RPC error with the code -32600 for a request of another method); to the client, a
  tool list the guard extended.
  The first two are the bytes of `Decision.line`, which the guard made once, from the values
  it checked; the proxy writes them as they are and neither reads nor serializes the
  decision's message. The third the proxy makes itself, with `serialize`, from the message
  `Guard.tool_list_answer` gave it, before it reads anything else. So each of the three is
  what `serialize` gives for a message: `json.dumps(message, ensure_ascii=True,
  separators=(",", ":"), allow_nan=False).encode("ascii") + b"\\n"`. The keys stand in the
  order of the parsed message, there is no white space between tokens, a number is written
  from its parsed value and not as the sender spelled it, every character outside ASCII is a
  `\\uXXXX` escape, and the line can be longer than the one it stands for and longer than
  `MAX_LINE`. A decision whose `line` is not exactly `bytes` that end in a newline and hold
  no other is not carried out: the client's line is dropped. A tool list that cannot be
  written is relayed as the server sent it.
- Child to client. A line of the server is written to the client when it is complete, as the
  bytes the server sent, and the lines one read completes go out in one write; an unfinished
  last line at the server's EOF is relayed as it is. One lock orders the two writers to the
  client, the thread that relays the server and the thread that answers for the guard, and
  each writes whole lines under it, so an answer of the proxy stands between two lines of the
  server, never inside one, and does not wait for a server that is slow inside a line. When the
  server's stream ends inside a line, the client's stream ends there too: no newline is added,
  an answer of the proxy that has not been written by then is not written, though the request
  it is for is counted as held or refused, and the client is not read any more. Once a write to
  the client has failed, by either of the two writers, whatever the error and even if a later
  write would succeed, neither writes anything more to the client, because the failed write can
  have stopped inside a line. The client then counts as gone, and its lines after a request
  whose answer was not written whole are neither decided nor forwarded. Waiting for that lock
  ends when the session is stopped, and so does writing under it, except a write that is
  blocked on a blocking descriptor: it ends when the client reads or closes its end. Waiting
  for the lock to answer also ends when nobody can read the client's output. The lock and the
  one that is held for every call into the guard are never held together.
- A server line over `MAX_LINE` cannot be kept whole. From the byte that passes the cap, what
  was kept and what follows up to the line's newline are relayed as they arrive, unchanged,
  with the writers' lock held throughout: an answer of the proxy waits for the end of that
  line, and the client is not read while it waits. So the end of the client's input is not
  seen then, and the child's stdin stays open, until the line or the server's stream ends, the
  client stops reading or the session is signaled. The same holds while an answer waits for a
  client that is slow to read. While a write to a child that does not read its stdin waits, the
  client is not read either, but that it has left is seen: see "How a session ends". A line over
  the cap is never parsed or changed; while a `tools/list` is remembered it may be the answer,
  so it is counted in `GuardCounts.lists_as_sent`, and the request stays remembered.
- The tool list. When a forwarded line is a request whose `method` is exactly `tools/list`,
  with an id that pairing accepts, its id is remembered by kind and value before the line is
  written; at most `MAX_LISTS` are remembered, the oldest forgotten first. While none is
  remembered no server line is parsed. While one is, each whole server line is parsed, and a
  message without a `method` key that has a remembered id is that request's answer, whatever
  else it holds; the id is forgotten. A line that no strict reader reads, such as an object
  with a repeated key, has no id to match: it is relayed as sent and not counted, and the
  request it may answer stays remembered. A message with a `method` key is a request or a
  notification of the server, which numbers its requests on its own: it is relayed as sent,
  and an id it shares with a remembered request stays remembered. `Guard.tool_list_answer`
  then adds the token parameter and one fixed sentence to the entry of each guarded tool
  whose schema it can extend safely, and marks a guarded tool whose own schema has a
  parameter that is the token parameter or looks like it: every later call of that tool is
  refused. A changed answer is made of the same parsed values, in dicts and a list the guard
  made, written by `serialize`; an answer in which no entry changed, one that cannot be read
  and one over `MAX_LINE` are relayed as the server's own bytes. None of this is needed for
  the rule above: a call of a guarded tool is forwarded only when it is confirmed, whatever
  the tool's schema says and whatever the server answered.
- A guarded name the server does not have. When the server's first complete tool list, which can
  come in pages, lacks a guarded name, the `guarded_not_listed` sentence goes to stderr, once in
  a session, after the client has been given the list and with no lock held. What counts as that
  list, and which answers do not decide, is in `vetlayer.guard.FirstToolList`; an answer that is
  not looked at above, such as one over `MAX_LINE`, does not decide either, nor does the answer
  to a request whose id was that of a remembered one. While stderr takes nothing, or the write to
  it fails, the sentence is not said, and it is tried again after the next lines of the server
  have been written to the client; so the relay does not wait for stderr, unless the child, which
  shares it, fills it between the look and the write. It changes no decision, no byte that is
  relayed, no count and nothing that is recorded.
- The recorder is given the client's side in lines, each with what was decided about it.
  After the guard has decided a line and before anything the decision causes is written, the
  line is queued for the worker with a word and a cause: `held` or `refused` for a line the
  proxy answered, as the decision names it, `confirmed` for a call that was rewritten,
  `refused` for a line that went nowhere, each with the decision's cause, and nothing for a
  line that was forwarded as it came. A line that went nowhere without a `drop` of the guard,
  an exception included, is handed over as `refused`, cause `internal`. For an answer, the
  proxy's own line is part of the same item, and the worker hands it over right after the
  client's, as sender `proxy`. So a response is never recorded ahead of its request, and an
  answer of the proxy never ahead of the request it answers. A confirmed call is recorded as the
  client sent it: the rewritten line is not handed over, and the recorder, which is given the
  name of the token parameter, never writes that argument. A line over the limit is told as
  `lost`. A blank line (empty, or only JSON white space), for which the recorder writes
  nothing, is not queued. The server's chunks are queued as they are read, as without a guard,
  so the server's own tool list is what is recorded.
  The recorder is also given the names of the guarded tools when it is made, and writes them
  before anything of the session. When the worker closes it, it is given the guard's
  `forwarded_calls`, the `tools/call` lines the guard passed on, as `guard_passed_on`, which
  ends the closing event; the count is read without `deciding`, and a guard that cannot give it
  gives nothing.
- The queue keeps one order over both sides and has a room for each, so neither side can use up
  the other's. At most `QUEUE_CHUNKS` chunks of the server wait. The client's lines are bounded
  by weight: an item weighs the bytes of the line and of the proxy's answer to it and
  `LINE_OVERHEAD` more for the objects that hold them, and it is not taken when it would bring
  the weight of the lines that wait over `QUEUE_CHUNKS * CHUNK`, unless none waits. A line the
  queue does not take is a lost line, and the proxy's answer to it is lost with it: the pair is
  counted once, as a dropped chunk is, and told with `lost("client")` before anything later is
  handed over. When the guard decided about the line (its `verdict` has a word), it is told with
  that word and its cause, and nothing else of it: each such line puts `(word, cause)` into a room
  of its own, `lost_words`, which holds `LOST_WORD_ROOM` of them whatever the queue holds, and the
  worker tells them one by one before anything else it hands over. A line that does not fit that
  room is counted in `words_over`, and the worker tells the recorder `guard_incomplete(n)`, so
  that `session_end` says that its counts of guarded calls are not complete. A line the guard did
  not decide about, one that was read and not decided, and one of the server are told as before.
  A line over `MAX_LINE` that the guard decided about is told with its word too. A line, or a
  chunk of the server, on which handing over fails is lost in the same way and counted in
  `Outcome.failures` too: what is relayed does not depend on it.
- When the client is not read any more (the child closed its stdin, an answer of the proxy could
  not be written, or the session is stopped), the lines that were read with the last decided one
  and an unfinished one are not decided and reach nobody. The lines are told with one
  `lost("client")`, the unfinished one with another, each in order after the lines before it.
  Only when the queue does not take such a loss, for want of room or for a fault, is it told as a
  line the queue does not take is: before anything later is handed over, and so ahead of the
  lines before it that still wait. What the client sent and the proxy did not read is in no
  count.
- When the thread that reads the client is ended by something raised in it, whatever it is and
  wherever it was raised, nothing more is forwarded, the child's stdin is closed, and one
  `lost("client")`, told as the two above are, stands for what may be missing: lines that were
  read and not decided, or the line in hand. When the line in hand has been counted as a lost
  line already, no other loss is counted.
- `Outcome.dropped` counts the lines of the two streams that were read and not handed over; the
  proxy's own lines and the client's blank lines are outside that count.
- `Outcome.guard` holds the session's `GuardCounts`. The first line that is dropped writes the
  `guard_dropped` sentence to stderr; later ones are only counted. A session whose guard
  cannot be made starts nothing: the `internal` sentence, exit code 1.

Diagnostics on stderr are the fixed sentences of `DIAGNOSTICS`, never text from the client,
the upstream, the command line or an exception. One that cannot be written does not change the
exit code. No `Exception` reaches the thread excepthook.
A `BaseException` that is not an `Exception`, out of the clock a caller gives `relay_stdio`,
does, and it ends the thread it was raised in. When that is the thread that reads the client,
the line it was deciding and all that follow are not forwarded, and the child's stdin is closed.
The client's input then counts as at its end, and the same holds when an `Exception` ends that
thread: a child that lingers is ended by the grace and kill ladder once nobody reads the proxy's
stdout, with the recorder's reason as given there.

The relay uses `select.poll` and process groups, so it runs on POSIX systems only; importing
this module does not need either.
"""

import os
import queue
import select
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final, Literal

from vetlayer.config import DEFAULT_MAX_FILE_BYTES
from vetlayer.guard import OVERSIZE as GUARD_OVERSIZE
from vetlayer.guard import Decision, FirstToolList, Guard, GuardConfig, serialize
from vetlayer.record import (
    LOST_WORD_ROOM,
    Allowlist,
    Recorder,
    SaltRefused,
    id_kind,
    load_salt,
    parse_message,
)

try:
    import fcntl
    import termios
except ImportError:  # not a POSIX system
    fcntl = termios = None  # type: ignore[assignment]

__all__ = [
    "DIAGNOSTICS",
    "MAX_LINE",
    "OVERSIZE",
    "GuardCounts",
    "LineSplitter",
    "Outcome",
    "Timings",
    "relay_stdio",
]

NO_KEEP: Final = Allowlist.empty()
MAX_LINE = 16 * 1024 * 1024
CHUNK = 64 * 1024
QUEUE_CHUNKS = 256
LINE_OVERHEAD = 256  # what a queued client line weighs beside its bytes: the objects that hold it
POLL = 0.02
MAX_LISTS = 64  # `tools/list` requests whose answers the guarded relay looks for, at most

DIAGNOSTICS: Final = {
    "recording_off": ("vetlayer proxy: recording is off: the session directory cannot be used."),
    "salt_unusable": (
        "vetlayer proxy: recording is off: the salt file in the session directory cannot be used."
    ),
    "not_found": "vetlayer proxy: the upstream command was not found.",
    "not_runnable": "vetlayer proxy: the upstream command could not be run.",
    "internal": "vetlayer proxy: the relay stopped because of an internal error.",
    "usage": (
        "vetlayer proxy: give the upstream command with --stdio, once, as one word; "
        "--dir may be given once; --require-guard may be added; nothing else is accepted."
    ),
    "require_guard_in_dir": (
        "vetlayer proxy: --require-guard was read as part of the value of --dir; give --dir a "
        "folder, and --require-guard as a word of its own."
    ),
    "require_guard_in_stdio": (
        "vetlayer proxy: --require-guard is inside the --stdio command, where it would go to the "
        "server; put it outside the quotes."
    ),
    "streams_closed": "vetlayer proxy: standard input and standard output must be open.",
    "not_posix": "vetlayer proxy: this command needs a POSIX system.",
    "guard_dropped": (
        "vetlayer proxy: the guard did not forward a line from the client and could not answer "
        "it; further such lines in this session are counted and not reported."
    ),
    "guarded_not_listed": (
        "vetlayer proxy: at least one name in the guard's list is not in the server's tool list, "
        "so the tool you meant may not be guarded; check the names in config.toml."
    ),
}

_JSON_SPACE = b" \t\r\n"  # a line of nothing else is one the recorder writes nothing for
Sender = Literal["client", "server"]
Written = Literal["ok", "gone", "stopped"]
OVERSIZE: Final = object()


@dataclass(frozen=True)
class Timings:
    """Bounds, in seconds, on how long the proxy waits at the end of a session."""

    grace: float = 5.0  # a child may run this long once the client is gone
    kill_after: float = 2.0  # from SIGTERM to SIGKILL
    drain: float = 2.0  # output already read is relayed this long after a signal
    recorder: float = 3.0  # the worker may take this long to finish its queue


@dataclass(frozen=True)
class GuardCounts:
    """What the guard did in one session.

    Every line of the client that the guard decided is let through as it came or is in exactly
    one of the first four counts; a line that was not decided before the session ended is in
    none of them. `held` and `confirmed` count calls: answered with a proposal, forwarded
    rewritten. `confirmed` is counted before the write to the child, so a confirmed call whose
    write failed is counted although it was not forwarded. `refused` counts requests answered
    with a refusal: a tool result for a `tools/call`, a JSON-RPC error (-32600) for a request of
    another method. `dropped` counts lines that were neither forwarded nor answered.
    `lists_extended` counts `tools/list` answers the guard extended; it is counted before the
    line is written, so an answer the client did not get is counted too. `tools_left` counts the
    entries of guarded tools that were not extended, and `lists_as_sent` the answers relayed as
    the server sent them because they could not be read or were over the line cap. An answer
    that no strict reader reads, such as an object with a repeated key, has no id to match a
    request by: it is relayed as sent and is in none of the counts.
    """

    held: int = 0
    confirmed: int = 0
    refused: int = 0
    dropped: int = 0
    lists_extended: int = 0
    tools_left: int = 0
    lists_as_sent: int = 0


@dataclass(frozen=True)
class Outcome:
    """The exit code of a session, how many lines were not recorded or failed, and what the
    guard did: `guard` is None when the guard is off."""

    code: int
    dropped: int = 0
    failures: int = 0
    guard: GuardCounts | None = None


class LineSplitter:
    """Cuts a byte stream into lines, holding at most `cap` bytes of an unfinished line.

    `feed` returns the complete lines (without the newline) and `OVERSIZE` in place of a line
    longer than `cap`, whose bytes are discarded as they arrive.
    """

    def __init__(self, cap: int | None = None) -> None:
        self._cap = MAX_LINE if cap is None else cap
        self._buffer = bytearray()
        self._skipping = False
        self._oversize = False

    @property
    def buffered(self) -> bytes:
        return bytes(self._buffer)

    def resync(self, at_boundary: bool = False) -> None:
        """Forget the unfinished line; skip to the next line start unless already at one."""
        self._buffer.clear()
        self._skipping = not at_boundary
        self._oversize = False

    def feed(self, data: bytes) -> list[object]:
        lines: list[object] = []
        start = 0
        while True:
            end = data.find(b"\n", start)
            if end < 0:
                self._hold(data[start:])
                return lines
            part = data[start:end]
            start = end + 1
            if self._skipping:
                if self._oversize:
                    lines.append(OVERSIZE)
                self._skipping = self._oversize = False
                self._buffer.clear()
            elif len(self._buffer) + len(part) > self._cap:
                self._buffer.clear()
                lines.append(OVERSIZE)
            else:
                lines.append(bytes(self._buffer) + part if self._buffer else part)
                self._buffer.clear()

    def flush(self) -> list[object]:
        """The unfinished line at the end of the stream, if there is one."""
        lines: list[object] = []
        if self._skipping:
            if self._oversize:
                lines.append(OVERSIZE)
        elif self._buffer:
            lines.append(bytes(self._buffer))
        self._buffer.clear()
        self._skipping = self._oversize = False
        return lines

    def _hold(self, tail: bytes) -> None:
        if self._skipping or not tail:
            return
        if len(self._buffer) + len(tail) > self._cap:
            self._buffer.clear()
            self._skipping = self._oversize = True
        else:
            self._buffer += tail


def say(sentence: str) -> bool:
    """Write one line to stderr; False when it cannot be written. It never raises, and leaves
    nothing in the buffer of `sys.stderr`: what is left there fails again when the interpreter
    exits, which then exits with 120 in place of the code it was given."""
    data = memoryview(sentence.encode("utf-8", "replace") + b"\n")
    try:
        try:
            descriptor = sys.stderr.fileno()
        except Exception:  # a stream of a caller that is no file
            sys.stderr.write(sentence + "\n")
            sys.stderr.flush()
            return True
        while data:
            data = data[os.write(descriptor, data) :]
        return True
    except Exception:
        return False


def _say(key: str) -> bool:
    return say(DIAGNOSTICS[key])


def _stderr_waits() -> bool:
    """True when stderr is known to take nothing now, as a full pipe that nobody reads."""
    try:
        poller = select.poll()
        poller.register(sys.stderr, select.POLLOUT)
        return not poller.poll(0)
    except Exception:
        return False


def _exit_code(returncode: int) -> int:
    return 128 - returncode if returncode < 0 else returncode


def _wait_writable(descriptor: int, seconds: float) -> None:
    poller = select.poll()
    poller.register(descriptor, select.POLLOUT)
    poller.poll(seconds * 1000)


def _write_all(descriptor: int, data: bytes, stop: threading.Event) -> Written:
    """Write every byte, repeating after a short write; wait while a non-blocking pipe is full.

    Returns "gone" when the other end is gone, and "stopped" when `stop` is set before all
    of `data` is written.
    """
    view = memoryview(data)
    while view:
        if stop.is_set():
            return "stopped"
        try:
            view = view[os.write(descriptor, view) :]
        except (BlockingIOError, InterruptedError):
            try:
                _wait_writable(descriptor, 0.1)
            except (OSError, ValueError):
                return "gone"
        except OSError:
            return "gone"
    return "ok"


def _pipe_holds(descriptor: int) -> int:
    """How many bytes wait in the pipe whose write end this is, or 0 when that cannot be told.
    Linux says it to FIONREAD, macOS as the size in `fstat`; the other of the two gives 0."""
    if fcntl is None or termios is None:
        return 0
    try:
        found = fcntl.ioctl(descriptor, termios.FIONREAD, bytes(4))
        return max(int.from_bytes(found, sys.byteorder), os.fstat(descriptor).st_size)
    except OSError:
        return 0


def _parse_line(line: bytes) -> object:
    """What the recorder makes of a raw line: a parsed value, `AMBIGUOUS` or `BLANK`."""
    return parse_message(line)


def _make_recorder(
    directory: Path,
    allowlist: Allowlist = NO_KEEP,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    token_param: str | None = None,
    guarded_tools: frozenset[str] = frozenset(),
) -> Recorder | None:
    # Without a guard the recorder is made with the arguments it is made with there.
    guarded: dict[str, Any] = {}
    if token_param is not None:
        guarded = {"token_param": token_param, "guarded_tools": guarded_tools}
    try:
        return Recorder(
            directory,
            salt=load_salt(directory),
            allowlist=allowlist,
            max_file_bytes=max_file_bytes,
            **guarded,
        )
    except SaltRefused:
        _say("salt_unusable")
        return None
    except Exception:
        _say("recording_off")
        return None


def _is_open(descriptor: int) -> bool:
    try:
        os.fstat(descriptor)
    except (OSError, TypeError, ValueError, OverflowError):
        return False
    return True


class _Relay:
    def __init__(
        self,
        argv: list[str],
        client_in: int,
        client_out: int,
        directory: Path,
        timings: Timings,
        allowlist: Allowlist = NO_KEEP,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ) -> None:
        self.argv = argv
        self.client_in = client_in
        self.client_out = client_out
        self.directory = Path(directory)
        self.timings = timings
        self.allowlist = allowlist
        self.max_file_bytes = max_file_bytes
        self.client_eof = threading.Event()
        self.in_closed = threading.Event()
        self.client_gone = threading.Event()
        # Set by the thread that reads the client, inside a write to the child: the client has
        # left, and the child has taken nothing for `Timings.grace` since.
        self.stuck = threading.Event()
        self.out_done = threading.Event()
        self.stop_in = threading.Event()
        self.stop_out = threading.Event()
        self.wake = threading.Event()
        self.signals: list[int] = []
        self.reason: Literal["close", "timeout", "error"] = "close"
        self.child: subprocess.Popen[bytes]
        self.group_ended = False
        self.recorder: Recorder | None = None
        self.queue: queue.Queue[tuple] = queue.Queue(maxsize=QUEUE_CHUNKS)
        self.finish = threading.Event()
        self.worker_done = threading.Event()
        self.abandon = threading.Event()
        self.gate = threading.Lock()
        self.sent = {"client": 0, "server": 0}  # newlines relayed, per direction
        self.at_boundary = {"client": True, "server": True}
        self.gap = {"client": False, "server": False}
        self.drops = {"client": 0, "server": 0}  # chunks dropped from a full queue, per side
        self.note_pending = False  # the note could not be queued
        self.handed = 0
        self.failures = 0
        self.threads: list[threading.Thread] = []
        self.worker: threading.Thread | None = None
        self.wake_r, self.wake_w = os.pipe()

    # Running

    def run(self) -> Outcome:
        try:
            with self._handling_signals():
                try:
                    self.child = subprocess.Popen(
                        self.argv,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        bufsize=0,
                        start_new_session=True,
                    )
                except FileNotFoundError:
                    _say("not_found")
                    return Outcome(127)
                except (OSError, ValueError):
                    _say("not_runnable")
                    return Outcome(126)
                code = self._session()
        finally:
            if not any(thread.is_alive() for thread in self.threads):
                for descriptor in (self.wake_r, self.wake_w):
                    try:
                        os.close(descriptor)
                    except OSError:
                        pass
        return Outcome(code, self.lines_not_recorded(), self.failures)

    def _session(self) -> int:
        code = 1
        try:
            self.recorder = _make_recorder(self.directory, self.allowlist, self.max_file_bytes)
            self._start()
            code = self._supervise()
        except Exception:
            self.reason = "error"
            _say("internal")
        finally:
            self._end_group()
            self._stop_threads()
            self._finish_recording()
        return code

    @contextmanager
    def _handling_signals(self) -> Iterator[None]:
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        previous = {}
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            previous[number] = signal.signal(number, lambda n, _frame: self.signals.append(n))
        try:
            yield
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)

    def _start(self) -> None:
        assert self.child.stdin is not None
        os.set_blocking(self.child.stdin.fileno(), False)  # the proxy's end only: see _to_child
        if self.recorder is not None:
            self.worker = threading.Thread(
                target=self._work, name="vetlayer-proxy-recorder", daemon=True
            )
            self.worker.start()
        for name, target in (("in", self._pump_in), ("out", self._pump_out)):
            thread = threading.Thread(target=target, name=f"vetlayer-proxy-{name}", daemon=True)
            self.threads.append(thread)
            thread.start()

    # The relay

    def _pump_in(self) -> None:
        stdin = self.child.stdin
        assert stdin is not None
        sink = stdin.fileno()
        try:
            poller = select.poll()
            poller.register(self.client_in, select.POLLIN)
            poller.register(self.wake_r, select.POLLIN)
            while not self.stop_in.is_set():
                poller.poll()
                if self.stop_in.is_set():
                    break
                try:
                    data = os.read(self.client_in, CHUNK)
                except (BlockingIOError, InterruptedError):
                    continue
                except OSError:
                    data = b""
                if not data:
                    break
                self._record("client", data)
                result = self._to_child(sink, data)
                if result == "stopped":
                    break
                if result == "gone":
                    self._note_upstream_stdin_closed()
                    self.in_closed.set()
                    try:
                        os.close(self.client_in)
                    except OSError:
                        pass
                    break
        except Exception:
            self.failures += 1
        finally:
            # Nothing reads the client from here on, whatever ended the loop, so its end of
            # input cannot be seen: it counts as seen, and the session ends by the same rules.
            self.client_eof.set()
            try:
                stdin.close()
            except OSError:
                pass
            self.wake.set()

    def _to_child(self, sink: int, data: bytes) -> Written:
        """Write every byte to the child: "gone" when it has closed its stdin, and "stopped",
        with nothing written, when the client is not to be read any more.

        A write that has begun goes on after that, for as long as a process of the child's group
        can read it; "stopped" is then given only once that group has been ended and a process
        outside it keeps the pipe open and full. While the pipe is full this looks, a few times
        a second, whether the client has left, and sets `stuck` when it has and the child has
        taken nothing for `Timings.grace` since. A byte taken at any time counts, also when it
        does not make room for a write. When whether the client has left cannot be told, it
        has not.
        """
        if self.stop_in.is_set():
            return "stopped"
        view = memoryview(data)
        held = 0  # bytes in the pipe when it was looked at last
        since: float | None = None  # the client has been gone, and the pipe untouched, since then
        while view:
            try:
                view = view[os.write(sink, view) :]
                since = None
                continue
            except (BlockingIOError, InterruptedError):
                pass
            except OSError:
                return "gone"
            if self.stop_out.is_set():
                return "stopped"
            before, held = held, _pipe_holds(sink)
            now = time.monotonic()
            try:
                left = held >= before and self._client_left()
            except (OSError, ValueError):
                left = False
            if not left:
                since = None
            elif since is None:
                since = now
            elif now - since >= self.timings.grace:
                self.stuck.set()
                self.wake.set()
            try:
                _wait_writable(sink, 0.1)
            except (OSError, ValueError):
                time.sleep(0.1)
        return "ok"

    def _client_left(self) -> bool:
        """True when the client has hung up on its stdin, whether or not all it sent has been
        read, and nobody can read its stdout. Only the thread that reads the client asks, because
        it is the one that may close `client_in`. Not every descriptor tells of a hang-up: see
        "How a session ends" in the module docstring."""
        hung_up = select.POLLHUP | select.POLLERR | getattr(select, "POLLRDHUP", 0)
        poller = select.poll()
        # macOS tells of a hang-up only when it is asked for input too.
        poller.register(self.client_in, select.POLLIN | getattr(select, "POLLRDHUP", 0))
        return any(events & hung_up for _, events in poller.poll(0)) and self._reader_gone()

    def _note_upstream_stdin_closed(self) -> None:
        """Queue the note that the upstream closed its stdin, in order with the lines."""
        if self.worker is None:
            return
        try:
            self.queue.put_nowait(("note", "upstream_stdin_closed"))
        except queue.Full:
            self.note_pending = True

    def _pump_out(self) -> None:
        stdout = self.child.stdout
        assert stdout is not None
        source = stdout.fileno()
        try:
            while True:
                try:
                    data = os.read(source, CHUNK)
                except InterruptedError:
                    continue
                except OSError:
                    break
                if not data:
                    break
                self._record("server", data)
                result = _write_all(self.client_out, data, self.stop_out)
                if result == "gone":
                    self.client_gone.set()
                    break
                if result == "stopped":
                    break
        except Exception:
            self.failures += 1
        finally:
            try:
                stdout.close()
            except OSError:
                pass
            self.out_done.set()
            self.wake.set()

    def _stop_input(self) -> None:
        self.stop_in.set()
        try:
            os.write(self.wake_w, b"x")
        except OSError:
            pass

    def _reader_gone(self) -> bool:
        """True when nobody can read the client's output any more; found without writing."""
        try:
            poller = select.poll()
            poller.register(self.client_out, select.POLLOUT)
            return any(events & (select.POLLHUP | select.POLLERR) for _, events in poller.poll(0))
        except (OSError, ValueError):
            return False

    # Recording

    def _record(self, sender: Sender, data: bytes) -> None:
        """Queue a relayed chunk for the worker, or note that it is lost."""
        if self.worker is None:
            return
        boundary = self.at_boundary[sender]
        self.sent[sender] += data.count(b"\n")
        self.at_boundary[sender] = data.endswith(b"\n")
        try:
            self.queue.put_nowait(("chunk", sender, data, self.gap[sender], boundary))
        except queue.Full:
            self.drops[sender] += 1
            self.gap[sender] = True
        else:
            self.gap[sender] = False

    def lines_not_recorded(self) -> int:
        """Lines of the relayed streams that were not handed to the recorder."""
        if self.worker is None:
            return 0
        total = sum(self.sent.values()) + sum(1 for open_ in self.at_boundary.values() if not open_)
        with self.gate:
            return total - self.handed

    def _work(self) -> None:
        splitters = {"client": LineSplitter(), "server": LineSplitter()}
        reported = {"client": 0, "server": 0}
        noted = False

        def settle() -> bool:
            """Tell the recorder of every drop and of the note that it has not been told of.

            A drop is reported before anything else is handed over, from either side, so a
            line the peer answered is never recorded ahead of the loss of what it answered.
            """
            nonlocal noted
            for side in ("client", "server"):
                count = self.drops[side]
                if count != reported[side]:
                    many, reported[side] = count - reported[side], count
                    if not self._call("lost", side, count=many):
                        return False
            if self.note_pending and not noted:
                noted = True
                return self._call("note", "upstream_stdin_closed")
            return True

        try:
            while True:
                if self.abandon.is_set():
                    return
                try:
                    item = self.queue.get(timeout=POLL)
                except queue.Empty:
                    if self.finish.is_set():
                        break
                    if not settle():
                        return
                    continue
                if not settle():
                    return
                if item[0] == "note":
                    if not noted:
                        noted = True
                        if not self._call("note", item[1]):
                            return
                    continue
                _, sender, data, gap, boundary = item
                if gap:
                    splitters[sender].resync(boundary)
                try:
                    lines = splitters[sender].feed(data)
                except Exception:
                    self.failures += 1
                    splitters[sender].resync(data.endswith(b"\n"))
                    if not self._call("lost", sender):
                        return
                    continue
                for line in lines:
                    if not self._hand(sender, line):
                        return
            for sender, splitter in splitters.items():
                if self.gap[sender]:
                    splitter.resync()
                if not settle():
                    return
                for line in splitter.flush():
                    if not self._hand(sender, line):
                        return
            self._close_recorder()
        except Exception:
            self.failures += 1
        finally:
            self.worker_done.set()

    def _call(self, method: str, *arguments: object, **options: object) -> bool:
        """Call a recorder method from the worker; False when the worker has been abandoned."""
        recorder = self.recorder
        with self.gate:
            if self.abandon.is_set() or recorder is None:
                return False
        try:
            getattr(recorder, method)(*arguments, **options)
        except Exception:
            self.failures += 1
        return True

    def _hand(self, sender: str, line: object) -> bool:
        """Give one line to the recorder; False when the worker has been abandoned."""
        if line is OVERSIZE:
            return self._call("lost", sender)
        recorder = self.recorder
        with self.gate:
            if self.abandon.is_set() or recorder is None:
                return False
            self.handed += 1
        try:
            recorder.message(sender, _parse_line(line))  # type: ignore[arg-type]
        except Exception:
            self.failures += 1
        return True

    def _close_recorder(self) -> None:
        recorder = self.recorder
        with self.gate:
            if self.abandon.is_set() or recorder is None:
                return
        try:
            recorder.close(self.reason, **self._closing())
        except Exception:
            self.failures += 1

    def _closing(self) -> dict[str, int]:
        """What the closing event is given beside the reason: nothing here."""
        return {}

    def _finish_recording(self) -> None:
        """Let the worker drain and close the recorder; abandon it after `Timings.recorder`."""
        if self.worker is None:
            return
        self.finish.set()
        if not self.worker_done.wait(self.timings.recorder):
            with self.gate:
                self.abandon.set()

    # Ending

    def _supervise(self) -> int:
        while True:
            if self.signals:
                return self._signaled()
            self.child.poll()
            if self.client_gone.is_set() or self.out_done.is_set():
                return self._conclude(stop_reading=True)
            ended = self.client_eof.is_set() or self.in_closed.is_set()
            if ended and self._reader_gone():
                return self._conclude(stop_reading=False)
            if self.stuck.is_set():
                return self._conclude(stop_reading=False, grace=0.0)
            self.wake.wait(POLL)
            self.wake.clear()

    def _conclude(self, *, stop_reading: bool, grace: float | None = None) -> int:
        """The client is gone or the child's output has ended: give the child its grace, or
        what is left of it."""
        if stop_reading:
            self._stop_input()
        deadline = time.monotonic() + (self.timings.grace if grace is None else grace)
        while self.child.poll() is None:
            if self.signals:
                return self._signaled()
            if time.monotonic() >= deadline:
                self.reason = "timeout"
                self._end_group()
                break
            self.wake.wait(POLL)
            self.wake.clear()
        self._end_group()
        while not self.out_done.wait(POLL):
            if self.signals:
                return self._signaled()
        return _exit_code(self.child.returncode)

    def _signaled(self) -> int:
        number = self.signals[0]
        self._end_group()
        self.out_done.wait(self.timings.drain)
        return 128 + number

    def _group_exists(self) -> bool:
        try:
            os.killpg(self.child.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def _signal_group(self, number: int) -> None:
        try:
            os.killpg(self.child.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    def _end_group(self) -> None:
        """SIGTERM the child's group, SIGKILL it after `kill_after`, and reap the leader."""
        if self.group_ended:
            return
        child = self.child
        child.poll()
        if self._group_exists():
            self._signal_group(signal.SIGTERM)
            deadline = time.monotonic() + self.timings.kill_after
            while time.monotonic() < deadline:
                child.poll()
                if not self._group_exists():
                    break
                time.sleep(0.01)
            else:
                self._signal_group(signal.SIGKILL)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and self._group_exists():
                    child.poll()
                    time.sleep(0.01)
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            pass
        self.group_ended = True

    def _stop_threads(self) -> None:
        self.stop_out.set()
        self._stop_input()
        for thread in self.threads:
            thread.join(0.5)


def _own_line(decision: Decision) -> bytes:
    """The bytes of a line the proxy writes itself for a decision: the decision's `line`, which
    the guard made as what `serialize` gives for the decision's message. The message is not
    read. Anything but one line raises `ValueError`: `line` must be exactly `bytes` that end
    in a newline and hold no other."""
    line = decision.line
    if type(line) is not bytes or not line.endswith(b"\n") or line.count(b"\n") != 1:
        raise ValueError("the decision has no line")
    return line


class _LineQueue:
    """What waits for the recorder's worker with the guard on: one order, and a room for each
    side.

    `put_nowait` takes the items of `queue.Queue` that `_Relay` puts there and the client's
    lines, `("line", line, guard, cause, answer)`, and raises `queue.Full` for an item its room
    has no place for: a chunk when `QUEUE_CHUNKS` chunks wait; a line when its weight, with that
    of the lines that wait, passes `QUEUE_CHUNKS * CHUNK`, unless no line waits. The note, of
    which a session has one, is always taken. `chunks` and `weight` say what waits; `_lock` is
    held for every change of them.
    """

    def __init__(self) -> None:
        self._items: queue.SimpleQueue[tuple] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self.chunks = 0
        self.weight = 0

    @staticmethod
    def _measure(item: tuple) -> tuple[int, int]:
        """What an item adds to `chunks` and to `weight`. `OVERSIZE` stands for a line whose
        bytes were not kept and weighs the overhead alone."""
        if item[0] == "chunk":
            return 1, 0
        if item[0] == "line":
            held = (part for part in (item[1], item[4]) if type(part) is bytes)
            return 0, LINE_OVERHEAD + sum(len(part) for part in held)
        return 0, 0

    def put_nowait(self, item: tuple) -> None:
        chunks, weight = self._measure(item)
        with self._lock:
            if chunks and self.chunks >= QUEUE_CHUNKS:
                raise queue.Full
            if weight and self.weight and self.weight + weight > QUEUE_CHUNKS * CHUNK:
                raise queue.Full
            self._items.put(item)
            self.chunks += chunks
            self.weight += weight

    def get(self, timeout: float) -> tuple:
        item = self._items.get(timeout=timeout)
        chunks, weight = self._measure(item)
        with self._lock:
            self.chunks -= chunks
            self.weight -= weight
        return item

    def qsize(self) -> int:
        return self._items.qsize()


class _GuardedRelay(_Relay):
    """The relay with the guard on: see "With the guard on" in the module docstring."""

    def __init__(
        self,
        argv: list[str],
        client_in: int,
        client_out: int,
        directory: Path,
        timings: Timings,
        allowlist: Allowlist,
        max_file_bytes: int,
        guard: GuardConfig,
        clock: Callable[[], float],
    ) -> None:
        # The guard is made first: a session whose guard cannot be made takes no descriptor.
        self.guard = Guard(guard, clock)
        super().__init__(argv, client_in, client_out, directory, timings, allowlist, max_file_bytes)
        self.token_param = guard.token_param  # the argument the recorder never writes
        self.guarded_tools = guard.tools  # whose names the recorder writes at the start
        # What the recorder is told about the client line decided last: a word and a cause.
        self.verdict: tuple[str | None, str | None] = (None, None)
        self.queue = _LineQueue()  # type: ignore[assignment]
        self.blank_lines = 0  # of the client; written by the thread that reads the client only
        # The words of the lost lines that the guard decided about, `(word, cause)`: a room of
        # their own, apart from the queue, of at most LOST_WORD_ROOM. The reader appends, the
        # worker takes. `words_over` counts those that did not fit.
        self.lost_words: deque[tuple[str, str | None]] = deque()
        self.words_over = 0
        # Lost lines of the client without a word have a counter of their own: the worker reads
        # it while the relay changes it, and never needs two counters to be read at one moment.
        self.plain_lost = 0
        # The client line in hand is counted in `drops`; of the thread that reads the client only.
        self.counted = False
        self.deciding = threading.Lock()  # held for every call into the guard
        # Held for every write to the client, and from the first byte to the newline of a
        # server line over the cap. Never held together with `deciding`.
        self.writing = threading.Lock()
        self.streaming = False  # the server-side pump holds `writing` inside a line over the cap
        # The client's stream may end inside a line, and nothing more is written to it: the
        # server's stream ended there, or a write of either writer did not succeed. `writing` is
        # held to use it. The pieces of a line over the cap do not set it while they succeed.
        self.cut = False
        # The ids of the forwarded `tools/list` requests that have not been answered, oldest
        # first, each as `(id_kind(id), id)` with its place in `first_list`; `listing` is held
        # for every use of the two.
        self.lists: dict[tuple[str, object], int | None] = {}
        self.first_list = FirstToolList(guard.tools)
        self.listing = threading.Lock()
        # The first tool list lacks a guarded name, which is to be said once the client has the
        # list and has not been said yet; of the thread that relays the server only.
        self.not_listed = False
        self.held = 0
        self.confirmed = 0
        self.refused = 0
        self.dropped_lines = 0
        self.lists_over_cap = 0

    def run(self) -> Outcome:
        return replace(super().run(), guard=self.counts())

    def _session(self) -> int:
        """A session as without a guard, with a recorder that is given the token parameter
        and the names of the guarded tools."""
        code = 1
        try:
            self.recorder = _make_recorder(
                self.directory,
                self.allowlist,
                self.max_file_bytes,
                self.token_param,
                self.guarded_tools,
            )
            self._start()
            code = self._supervise()
        except Exception:
            self.reason = "error"
            _say("internal")
        finally:
            self._end_group()
            self._stop_threads()
            self._finish_recording()
        return code

    def _closing(self) -> dict[str, int]:
        """The number of `tools/call` lines the guard passed on, for the closing event. It is
        read without `deciding`, so a thread that still holds it cannot delay the close; a guard
        that cannot give it gives nothing, and the event is written without it."""
        try:
            return {"guard_passed_on": self.guard.forwarded_calls}
        except Exception:
            return {}

    def counts(self) -> GuardCounts:
        with self.deciding:
            return GuardCounts(
                held=self.held,
                confirmed=self.confirmed,
                refused=self.refused,
                dropped=self.dropped_lines,
                lists_extended=self.guard.lists_extended,
                tools_left=self.guard.tools_left,
                lists_as_sent=self.guard.lists_unreadable + self.lists_over_cap,
            )

    # Client to upstream

    def _pump_in(self) -> None:
        stdin = self.child.stdin
        assert stdin is not None
        sink = stdin.fileno()
        try:
            cap = MAX_LINE
            splitter = LineSplitter(cap)
            poller = select.poll()
            poller.register(self.client_in, select.POLLIN)
            poller.register(self.wake_r, select.POLLIN)
            while not self.stop_in.is_set():
                poller.poll()
                if self.stop_in.is_set():
                    break
                try:
                    data = os.read(self.client_in, CHUNK)
                except (BlockingIOError, InterruptedError):
                    continue
                except OSError:
                    data = b""
                if not data:
                    self._client_lines(sink, splitter.flush(), b"", cap)
                    break
                self._seen(data)
                if not self._client_lines(sink, splitter.feed(data), b"\n", cap):
                    break
            self._undecided(splitter.flush())
        except BaseException as fault:
            if isinstance(fault, Exception):
                self.failures += 1
            if not self.counted:
                self.verdict = (None, None)  # what was in hand was not decided
                self._hand_over(OVERSIZE, "nowhere", b"")
            if not isinstance(fault, Exception):
                raise
        finally:
            # Nothing reads the client from here on, whatever ended the loop, so its end of
            # input cannot be seen: it counts as seen, and the session ends by the same rules.
            self.client_eof.set()
            try:
                stdin.close()
            except OSError:
                pass
            self.wake.set()

    def _client_lines(self, sink: int, lines: list[object], end: bytes, cap: int) -> bool:
        """Carry out the decision for each line, in order; False when the client is not to be
        read any more, and the lines after that one are then not decided. `end` is what followed
        each line in the client's stream. `counted` says, when this raises, whether the line in
        hand has been counted as a loss."""
        for place, line in enumerate(lines, 1):
            self.counted = False
            target, data = self._decided(line, end, cap)
            drops = self.drops["client"]
            self._hand_over(line, target, data)
            self.counted = self.drops["client"] != drops
            if target == "upstream":
                result = self._to_child(sink, data)
                if result == "gone":
                    self._note_upstream_stdin_closed()
                    self.in_closed.set()
                    try:
                        os.close(self.client_in)
                    except OSError:
                        pass
                if result != "ok":
                    self._undecided(lines[place:])
                    return False
            elif target == "client":
                result = self._own_to_client(data)
                if result == "gone":
                    self.client_gone.set()
                if result != "ok":
                    self._undecided(lines[place:])
                    return False
        self.counted = False
        return True

    def _decided(self, line: object, end: bytes, cap: int) -> tuple[str, bytes]:
        """Where one client line leads: `("upstream", bytes)`, `("client", bytes)` or
        `("nowhere", b"")`. `line` is the line without its newline, or `OVERSIZE`.

        It never raises and never writes. The upstream is named for a `forward`, with the bytes
        the client sent, and for a `rewrite`, with the decision's line. Whatever the guard did
        not decide in one of the three ways goes nowhere and is counted as dropped: a `drop`,
        a decision that is not one, a `rewrite` or an `answer` without exactly one line of
        bytes, a `forward` for a line whose bytes were not kept, an exception.

        `verdict` is set to what the recorder is told about the line: nothing for a
        `forward`, `confirmed` for a `rewrite`, `held` or `refused` for an `answer`, and
        `refused` for a line that goes nowhere, with the cause of a `drop` and else `internal`.
        """
        self.verdict = ("refused", "internal")
        try:
            with self.deciding:
                if line is OVERSIZE:
                    decision = self.guard.decide(GUARD_OVERSIZE)
                else:
                    decision = self.guard.decide_line(line, cap)  # type: ignore[arg-type]
            if type(decision) is not Decision:
                raise TypeError("the guard gave no decision")
            if decision.kind == "forward" and type(line) is bytes:
                self._remember_list(line)
                self.verdict = (None, None)
                return "upstream", line + end
            if decision.kind == "rewrite":
                data = _own_line(decision)
                self.confirmed += 1
                self.verdict = ("confirmed", None)
                return "upstream", data
            if decision.kind == "answer":
                data = _own_line(decision)
                if decision.guard == "held":
                    self.held += 1
                    self.verdict = ("held", None)
                else:
                    self.refused += 1
                    self.verdict = ("refused", decision.cause)
                return "client", data
            if decision.kind == "drop":
                self.verdict = ("refused", decision.cause)
        except Exception:
            self.verdict = ("refused", "internal")
        self.dropped_lines += 1
        if self.dropped_lines == 1:
            _say("guard_dropped")
        return "nowhere", b""

    # Recording

    def _seen(self, data: bytes) -> None:
        """Count the lines of a chunk read from the client, for `lines_not_recorded`."""
        if self.worker is None:
            return
        self.sent["client"] += data.count(b"\n")
        self.at_boundary["client"] = data.endswith(b"\n")

    def lines_not_recorded(self) -> int:
        """Lines of the two streams that were read and not handed to the recorder: over the
        limit, not taken by the queue, not decided, or still waiting when the worker was
        abandoned. An unfinished last line is a line. A blank line of the client, for
        which the recorder writes nothing, is not queued and not counted; a blank line of the
        server is a line as any other."""
        return super().lines_not_recorded() - self.blank_lines

    def _hand_over(self, line: object, target: str, data: bytes) -> None:
        """Queue a decided client line for the worker with its `verdict` and, when `target` is
        the client, the proxy's own answer, as one item. An item the queue does not take is
        counted as a dropped chunk is. A blank line is not queued. It never raises: a fault
        here is a loss too, counted in `failures` as well, and the line is carried out as it
        was decided."""
        if self.worker is None:
            return
        try:
            if type(line) is bytes and not line.strip(_JSON_SPACE):
                self.blank_lines += 1
                return
            answer = data if target == "client" else None
            self.queue.put_nowait(("line", line, *self.verdict, answer))
        except queue.Full:
            self._lose_line()
        except Exception:
            self._lose_line()
            self.failures += 1

    def _lose_line(self) -> None:
        """Count a decided line that the recorder will not be given. With a word of the guard it
        has a place of its own in the room for words; without room it is only counted, and the
        recorder says that its counts are not complete."""
        self.drops["client"] += 1
        word, cause = self.verdict
        if word is None:
            self.plain_lost += 1
            return
        if len(self.lost_words) < LOST_WORD_ROOM:
            self.lost_words.append((word, cause))
        else:
            self.words_over += 1

    def _undecided(self, lines: list[object]) -> None:
        """Tell the recorder, once, that `lines` were read and will not be decided, unless every
        one of them is blank. It is told in order after the lines before them, or ahead of those
        that still wait when the queue does not take it."""
        self.counted = False
        self.verdict = (None, None)  # they were not decided: no word is theirs
        if self.worker is None:
            return
        blank = sum(type(line) is bytes and not line.strip(_JSON_SPACE) for line in lines)
        self.blank_lines += blank
        if blank < len(lines):
            self._hand_over(OVERSIZE, "nowhere", b"")

    def _record(self, sender: Sender, data: bytes) -> None:
        """Queue a chunk of the server as without a guard. It never raises: a fault is a lost
        chunk, counted in `failures` as well, and the chunk is relayed."""
        try:
            super()._record(sender, data)
        except Exception:
            self.drops[sender] += 1
            self.gap[sender] = True
            self.failures += 1

    def _note_upstream_stdin_closed(self) -> None:
        """Queue the note as without a guard. It never raises: after a fault, counted in
        `failures`, the worker writes the note the next time it acts."""
        try:
            super()._note_upstream_stdin_closed()
        except Exception:
            self.note_pending = True
            self.failures += 1

    def _work(self) -> None:
        """The recorder's worker with the guard on. The client's lines arrive one by one, each
        with what was decided about it and the proxy's own answer to it; the server's stream
        arrives in chunks and is cut into lines here, as without a guard."""
        splitter = LineSplitter()
        reported = {"client": 0, "server": 0}
        noted = False
        over = 0

        def settle() -> bool:
            """Tell the recorder of every drop and of the note that it has not been told of,
            before anything else is handed over. A lost line with a word of the guard is told
            with it, each for itself, and is not in the count of the plain report."""
            nonlocal noted, over
            while self.lost_words:
                word, cause = self.lost_words.popleft()
                if not self._call("lost", "client", guard=word, cause=cause):
                    return False
            if self.words_over != over:
                missing, over = self.words_over - over, self.words_over
                if not self._call("guard_incomplete", missing):
                    return False
            for side in ("client", "server"):
                count = self.plain_lost if side == "client" else self.drops[side]
                if count != reported[side]:
                    many, reported[side] = count - reported[side], count
                    if not self._call("lost", side, count=many):
                        return False
            if self.note_pending and not noted:
                noted = True
                return self._call("note", "upstream_stdin_closed")
            return True

        try:
            while True:
                if self.abandon.is_set():
                    return
                try:
                    item = self.queue.get(timeout=POLL)
                except queue.Empty:
                    if self.finish.is_set():
                        break
                    if not settle():
                        return
                    continue
                if not settle():
                    return
                if item[0] == "note":
                    if not noted:
                        noted = True
                        if not self._call("note", item[1]):
                            return
                    continue
                if item[0] == "line":
                    if not self._hand_line(*item[1:]):
                        return
                    continue
                _, sender, data, gap, boundary = item
                if gap:
                    splitter.resync(boundary)
                try:
                    lines = splitter.feed(data)
                except Exception:
                    self.failures += 1
                    splitter.resync(data.endswith(b"\n"))
                    if not self._call("lost", sender):
                        return
                    continue
                for line in lines:
                    if not self._hand(sender, line):
                        return
            if self.gap["server"]:
                splitter.resync()
            if not settle():
                return
            for line in splitter.flush():
                if not self._hand("server", line):
                    return
            self._close_recorder()
        except Exception:
            self.failures += 1
        finally:
            self.worker_done.set()

    def _hand_line(
        self, line: object, guard: str | None, cause: str | None, answer: bytes | None
    ) -> bool:
        """Give the recorder one line of the client, with what was decided about it, and the
        proxy's own answer to it; False when the worker has been abandoned. A client line over
        the limit is told as lost, and an answer to it is not handed over."""
        if line is OVERSIZE:
            return self._call("lost", "client", guard=guard, cause=cause)
        decided = {} if guard is None and cause is None else {"guard": guard, "cause": cause}
        if not self._tell("client", line, decided):
            return False
        return answer is None or self._tell("proxy", answer, {})

    def _tell(self, sender: str, line: object, decided: dict[str, str | None]) -> bool:
        """Give one line to the recorder; False when the worker has been abandoned. A line of
        the proxy's own is not counted as handed over: it is no line of the two streams."""
        recorder = self.recorder
        with self.gate:
            if self.abandon.is_set() or recorder is None:
                return False
            if sender == "client":
                self.handed += 1
        try:
            recorder.message(sender, _parse_line(line), **decided)  # type: ignore[arg-type]
        except Exception:
            self.failures += 1
        return True

    def _remember_list(self, line: bytes) -> None:
        """Remember the id of a `tools/list` request that is about to be forwarded: a dict
        whose `method` is exactly `"tools/list"`, with an id that pairing accepts. One whose id
        is remembered already has no place in the first tool list, because it cannot be told
        which of the two requests an answer is for."""
        message = parse_message(line)
        if type(message) is not dict or "id" not in message:
            return
        method = message.get("method")
        if type(method) is not str or method != "tools/list":
            return
        kind = id_kind(message["id"])
        if kind is None:
            return
        key = (kind, message["id"])
        with self.listing:
            repeated = key in self.lists
            self.lists.pop(key, None)
            try:
                self.lists[key] = None if repeated else self.first_list.asked(message)
            except Exception:
                self.lists[key] = None
            while len(self.lists) > MAX_LISTS:
                del self.lists[next(iter(self.lists))]

    # Upstream to client

    def _take(self, *, watch_reader: bool = False) -> Written:
        """Wait for the lock of the writers to the client: "ok" with the lock held, "stopped"
        when the session is stopped first and, with `watch_reader`, "gone" when nobody can
        read the client's output any more."""
        while not self.writing.acquire(timeout=POLL):
            if self.stop_out.is_set():
                return "stopped"
            if watch_reader and self._reader_gone():
                return "gone"
        return "ok"

    def _to_client(self, data: bytes) -> Written:
        """Every write to the client, with `writing` held: `_write_all`, and a write that raises
        says that the client is gone, as the callers do for one that gives "gone"."""
        try:
            return _write_all(self.client_out, data, self.stop_out)
        except BaseException:
            self.client_gone.set()
            raise

    def _own_to_client(self, data: bytes) -> Written:
        """Write one line of the proxy's own to the client, between two lines of the server:
        "stopped", with nothing written, when the client's stream is cut."""
        taken = self._take(watch_reader=True)
        if taken != "ok":
            return taken
        try:
            if self.cut:
                return "stopped"
            self.cut = True  # until all of `data` is written, also when the write raises
            result = self._to_client(data)
            self.cut = result != "ok"
            return result
        finally:
            self.writing.release()

    def _whole_lines(self, lines: list[bytes]) -> Written:
        """Write whole lines of the server's stream to the client in one piece, and forget
        them: "gone", with nothing written, when the client's stream is cut. The one line
        without a newline is the unfinished last line of the server's stream."""
        if not lines:
            return "ok"
        data = b"".join(lines)
        lines.clear()
        taken = self._take()
        if taken != "ok":
            return taken
        try:
            if self.cut:
                return "gone"
            self.cut = True  # until all of `data` is written, also when the write raises
            result = self._to_client(data)
            self.cut = result != "ok" or not data.endswith(b"\n")
        finally:
            self.writing.release()
        if result == "ok" and self.not_listed:
            self.not_listed = _stderr_waits() or not _say("guarded_not_listed")
        return result

    def _pump_out(self) -> None:
        stdout = self.child.stdout
        assert stdout is not None
        source = stdout.fileno()
        try:
            cap = MAX_LINE
            unfinished = bytearray()  # a line whose newline has not come; at most `cap` bytes
            result: Written = "ok"
            while result == "ok":
                try:
                    data = os.read(source, CHUNK)
                except InterruptedError:
                    continue
                except OSError:
                    break
                if not data:
                    break
                self._record("server", data)
                result = self._server_chunk(data, unfinished, cap)
            if result == "ok" and unfinished:
                result = self._whole_lines([bytes(unfinished)])
            if result == "gone":
                self.client_gone.set()
        except Exception:
            self.failures += 1
        finally:
            if self.streaming:
                self.streaming = False
                self.cut = True
                self.writing.release()
            try:
                stdout.close()
            except OSError:
                pass
            self.out_done.set()
            self.wake.set()

    def _server_chunk(self, data: bytes, unfinished: bytearray, cap: int) -> Written:
        """Relay what one chunk from the server completes, and keep the rest in `unfinished`.

        The lines the chunk completes go to the client in one write, so the client's stream
        is at a line boundary after it. A line longer than `cap` cannot be kept whole: from
        the byte that passes the cap, what was kept and what follows are written as they
        arrive, with the writers' lock held until the line's newline has been written.
        """
        ready: list[bytes] = []
        start = 0
        while start < len(data):
            newline = data.find(b"\n", start)
            stop = len(data) if newline < 0 else newline + 1
            piece = data[start:stop]
            start = stop
            if self.streaming:
                result = self._to_client(piece)
                if result != "ok":
                    return result
                if newline >= 0:
                    self.streaming = False
                    self.writing.release()
            elif len(unfinished) + len(piece) - (1 if newline >= 0 else 0) > cap:
                result = self._whole_lines(ready)
                if result == "ok":
                    result = self._take()
                if result != "ok":
                    return result
                self.streaming = True
                if self.cut:
                    return "gone"
                with self.listing:
                    if self.lists:
                        self.lists_over_cap += 1
                result = self._to_client(bytes(unfinished) + piece)
                unfinished.clear()
                if result != "ok":
                    return result
                if newline >= 0:
                    self.streaming = False
                    self.writing.release()
            elif newline < 0:
                unfinished += piece
            else:
                ready.append(self._server_line(bytes(unfinished) + piece if unfinished else piece))
                unfinished.clear()
        return self._whole_lines(ready)

    def _server_line(self, line: bytes) -> bytes:
        """What the client gets for one whole line of the server, newline included: the line
        as the server sent it or, for the answer to a remembered `tools/list` that the guard
        extends, what `serialize` gives for the extended message.

        No line is parsed while no request is remembered. A dict without a `method` key whose
        id is remembered, by kind and by value, is the answer to that request, whatever else it
        holds, and the id is forgotten. A dict with a `method` key is a request or a
        notification of the server, which numbers its requests on its own: it is the server's
        line, and an id it shares with a remembered request stays remembered. It never raises:
        a line it fails on is the server's.
        """
        try:
            with self.listing:
                if not self.lists:
                    return line
            message = parse_message(line)
            if type(message) is not dict or "id" not in message or "method" in message:
                return line
            kind = id_kind(message["id"])
            if kind is None:
                return line
            key = (kind, message["id"])
            with self.listing:
                if key not in self.lists:
                    return line
                place = self.lists.pop(key)
            self._look_for_the_guarded(place, message)
            with self.deciding:
                changed = self.guard.tool_list_answer(message)
            if changed is None:
                return line
            return serialize(changed)
        except Exception:
            return line

    def _look_for_the_guarded(self, place: int | None, message: object) -> None:
        """Set `not_listed` when this answer completes the server's first tool list and a
        guarded name is not in it. It never raises: after a fault nothing is said."""
        try:
            with self.listing:
                if self.first_list.answered(place, message):
                    self.not_listed = True
        except Exception:
            pass


def relay_stdio(
    argv: list[str],
    client_in: int,
    client_out: int,
    directory: Path,
    *,
    timings: Timings = Timings(),
    allowlist: Allowlist = NO_KEEP,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    guard: GuardConfig | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Outcome:
    """Run `argv` as an MCP stdio server between two client-side descriptors.

    `client_in` and `client_out` are the client's side of the stream (the proxy's own stdin
    and stdout when run as a command). Neither is closed, except `client_in` in the one case
    the module docstring names. Sessions are recorded under `directory`, with the values
    `allowlist` names written and each session file capped at `max_file_bytes`. Returns the exit
    code the proxy should use and the recording counts; never prints a traceback.

    With `guard` None the guard is off. Given a `GuardConfig`, the session has one `Guard`
    made from it, which reads time from `clock` only, and `Outcome.guard` says what it did. A
    guard that cannot be made starts nothing: the exit code is 1.
    """
    # Checked before the relay makes its own pipe, which could take a closed descriptor's number.
    if not (_is_open(client_in) and _is_open(client_out)):
        _say("streams_closed")
        return Outcome(2, guard=None if guard is None else GuardCounts())
    if guard is not None:
        try:
            guarded = _GuardedRelay(
                argv,
                client_in,
                client_out,
                Path(directory),
                timings,
                allowlist,
                max_file_bytes,
                guard,
                clock,
            )
        except Exception:
            _say("internal")
            return Outcome(1, guard=GuardCounts())
        return guarded.run()
    relay = _Relay(argv, client_in, client_out, Path(directory), timings, allowlist, max_file_bytes)
    return relay.run()
