"""The guard over HTTP: what stands around `vetlayer.guard` when many callers share one proxy.

The invariant. While the guard is on, a `tools/call` for a guarded tool reaches the server only when
this caller was given a proposal for that tool with those arguments, and the call carries its
confirmation, unused and not expired. When the layer cannot tell, it does not forward.

The relay asks `HttpGuard.decide` about every POST before anything goes to the server, and gets a
`Forward`, the exact bytes and headers to send, or a `Reply`, the answer to give. After a confirmed
call the client's own bytes are not used any more. A fault anywhere here is a `Reply` too. A request
of another method, which has no body, is not decided here: of this module it needs only
`names_a_message`. A POST with an empty body is, and is refused as no message.

**Reading.** The body is read once, by `parse_message`, and what is decided is what was read. So a
request is refused when a server could read another message in it: a `Content-Encoding`, a
`Content-Type` that is not plain JSON in UTF-8, a header that repeats a part of the body and says
something else, a header name that is one of those the layer looks at (`_COMPARED`, `Mcp-Param-`)
once `_` is read as `-`, a body that is no message
of JSON-RPC and no list of them, a key that changes the object it is in for some servers
(`vetlayer.guard.changes_objects`), a line of the body that could be a message of its own for a
server that ends a line at LF, at CR, at CR LF, at LF CR or at each of them, a query or a cookie
with a name of a message in it.

What is assumed: the server reads the body as one JSON message in UTF-8, or as a list of them, and
takes the method from `method` and the tool from `name` in `params`. A server that does otherwise
can run a call the guard did not see: one that looks for a message inside a value of another one,
such as an envelope `{"body": {...}}` or a text, that makes one name out of several
(`"params.name"`), that has further names for a guarded tool, or that reads headers of its own.

**The caller** is the one `Authorization` value, or else the one `Mcp-Session-Id`, as a keyed hash;
the key is made at start and neither leaves the memory. Each caller has a `Guard` of its own. It is
made when the first call is to be held, and only after the server has accepted the caller, which it
is asked with the headers of that call: the only request the layer makes by itself. For a guarded
call with neither value the server is asked too, because its 401 or 403 is what makes a client sign
in; whatever else it says, the call is refused and nothing is kept. With `allow_anonymous` all such
callers are one: each can confirm what another was asked, and one that has many calls held pushes
out the proposals of the others. A 404 goes to the client when the call is in a session, so that it
starts a new one.

A client whose token was refreshed is another caller, and what it was asked before is unknown then.
There is room for `GuardLimits.callers` callers with open proposals. On a server that accepts any
`Authorization`, one client can fill it with values it makes up; a new caller is then refused until
proposals expire, and the callers that are known go on.

A message that is no guarded call goes to the caller's `Guard` when there is one, because presenting
a token spends it. Else it goes to one that is made for this message alone and forgotten, so that
nobody waits for the message of another caller. Whatever either would hold or confirm is refused.

**Turns.** Decisions run in threads, away from the event loop, and one at a time for each caller. A
client that leaves while it waits for its turn gives it up; once the decision runs, the turn ends
with the decision. There are four threads for all callers (`GuardLimits.workers`), and they share
one interpreter. A message may have 200,000 values, and is refused before it is parsed when it has
more: time goes with their number, and a body of 4 MiB with nothing but small ones took two seconds.
Under that limit one takes up to about 0.2 seconds, and a guarded call that is held up to about 0.5.
So many slow bodies at once can still hold up the decisions of other callers. Requests without a
body do not wait.

**The two ways to ask.** With the token, the client gets the text of the stdio proxy. A client of
the new protocol that declares forms gets `input_required` with a form. Its `requestState` is a
secret of its own that is no token, and the guard's token stays here. The state is spent by the
first request of its caller that carries it, whatever that request is; only a clear yes puts the
guard's token into the call, and then `Guard.decide` decides as always. A state that is a
value of `params` or of the arguments, and an answer in `inputResponses`, never reach the server. A
client that writes its state anywhere else, such as inside `_meta`, sends it to the server itself,
and it is not spent; it opens nothing for anybody but that caller. What the server had asked for
itself, its own `requestState` and `inputResponses`, is shown and bound by the guard, kept here
while the call is held, and put back. All that is kept has one bound for all callers together, and a
call over it is refused. The room is given back when the form ends, which it does with its proposal;
for one that expired, when room is next asked for.

A refused request spends the tokens and states of its caller that it carries, but for a body that
nobody read, one with too many values or names, and a request that names two callers.

**The tool list.** The answer to a `tools/list` is read whole before the client gets it, an event
stream up to the event with that answer, and changed as `Guard.tool_list_answer` says; a client that
declares forms gets it as the server sent it, because the token parameter is of no use to it. An
answer that is compressed, too long or cannot be read is passed on as it came, and the guarded tools
are held all the same. Two things are learned from it, for every caller: a guarded tool that has a
parameter like the token's own is refused from then on, and which `Mcp-Param-` headers a guarded
tool has. A guarded call may have only headers the tool declares, with the value of the argument.
When its list was not seen here, it may have none: a client of the SDK then lists the tools again
and repeats the call. The layer adds such a header itself in one case: the guard has put the
idempotency argument into a confirmed call, and the tool's schema wants that argument in a header.

**What the recording is told.** A `Forward` or a `Reply` has a `Verdict`: the word, `held`,
`confirmed` or `refused`, and the cause of a refusal. The causes are those of the guard. The layer's
own sentences give `unreadable` for those about how a request is read, `not_a_message` for the
one about a body that is no message (a blank one too), `unsafe_key` for the one about keys that
change objects, `unknown_caller` for those about who is asking, `declined` for a form that was not
agreed to, and `unknown_token` or `expired` for a state. `misplaced`, `full` and `kept` have none,
and a fault gives `internal`. A request that the server refused when it was asked about it has no
word, only the status of the server.

With `require_recording`, what is held or confirmed here also has the refusal that takes its place
when it cannot be recorded first (`unrecorded`), with the cause `not_recorded`. The relay finds out
which of the two it is. The token or the state is used up by then. A proposal that nobody was shown
stays here until it expires, and nobody has its token.

The verdict also says whether the server has accepted this caller in this session. It has when the
server was asked with the headers of this very request and said 2xx, or when the caller is known
here and the request names no session, or the session is what the caller is known by. A known
caller that names another session is not accepted by that. So a request that is refused before
the server was asked, for a caller nobody knows, is not recorded. The verdict has no header, no
hash of a caller and no text of a proposal. The relay tells the recording before it answers.

Everything said here is one of `SENTENCES` or of the guard's own.
"""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any, Final
from urllib.parse import unquote_to_bytes

from mcp.shared.inbound import (
    MCP_METHOD_HEADER,
    MCP_NAME_HEADER,
    MCP_PARAM_HEADER_PREFIX,
    NAME_BEARING_METHODS,
    decode_header_value,
    find_invalid_x_mcp_header,
    mcp_param_headers,
    x_mcp_header_map,
)
from mcp.types import (
    CLIENT_CAPABILITIES_META_KEY,
    HEADER_MISMATCH,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    PROTOCOL_VERSION_META_KEY,
)

from vetlayer.guard import (
    _ABSENT,
    REFUSALS,
    Decision,
    FirstToolList,
    Guard,
    GuardConfig,
    _answered_id,
    _beside,
    _known,
    _new_token,
    _result,
    changes_objects,
    fold_shown,
    is_message,
    names_token_param,
    proposal,
    serialize,
)
from vetlayer.proxy.http_trail import EventParser, Form
from vetlayer.record import id_kind, parse_message

__all__ = [
    "SENTENCES",
    "Forward",
    "GuardLimits",
    "Headers",
    "HttpGuard",
    "Listed",
    "Listing",
    "Reply",
    "Verdict",
    "names_a_message",
]

Headers = list[tuple[bytes, bytes]]

_NOTHING = "Nothing was done. "
SENTENCES: Final = {
    "body": _NOTHING + "VetLayer reads only plain JSON here: a request needs one Content-Type, "
    "application/json, with no charset or charset=utf-8, and no Content-Encoding.",
    "names": _NOTHING + "The names in this message are too long: together they may have 65536 "
    "characters.",
    "message": _NOTHING + "The body has to be one JSON-RPC message, or a list of them that is not "
    "empty: a request or a notification, which has a method, or an answer, which has an id and "
    "either a result or an error.",
    "keys": REFUSALS["unsafe_key"],
    "lines": _NOTHING + "This message has line breaks, and a server that reads line by line could "
    "take one of its lines for a message. Send it on one line.",
    "query": _NOTHING + "A name in the query or the cookies of this request is one of a message "
    "(jsonrpc, method, params), or __proto__, or constructor with prototype. Some servers read a "
    "message there. Send the message in the body only.",
    "values": _NOTHING + "This message has too many values: a list or an object in it may hold "
    "many, but together they may be about 200000.",
    "headers": _NOTHING + "A header that repeats a part of the message does not fit it: "
    "Mcp-Method, Mcp-Name or one that starts with Mcp-Param- is there twice, says something else "
    "than the message, or is not known for this tool. Or a header name has an underscore in place "
    "of a hyphen. List the tools again, then send the request with headers that fit.",
    "two_callers": _NOTHING + "This request has more than one Authorization header or more than "
    "one session id, so VetLayer cannot tell who is asking. Tell the user.",
    "anonymous": _NOTHING + "This request has no Authorization header and no session id, so "
    "VetLayer cannot tell who is asking, and it holds a guarded call only for somebody it can "
    "tell apart. Tell the user.",
    "not_accepted": _NOTHING + "VetLayer asked the server whether it accepts this caller, and it "
    "did not say yes. Try again later. If that does not help, tell the user.",
    "full": _NOTHING + "VetLayer holds calls for as many callers as it can. Try again in a few "
    "minutes.",
    "kept": _NOTHING + "VetLayer keeps what the server had asked for while it holds a call, and it "
    "has no room for more of that now. Try again in a few minutes.",
    "declined": _NOTHING + "The user did not agree to this call, and it is not held any more. Do "
    "not call the tool again unless the user asks for it.",
    "state": _NOTHING + "VetLayer has no open question for this requestState: it was answered "
    "already, is too old, was given to another caller, or is from before a restart. Call the tool "
    "again without requestState and inputResponses, and the user is asked again.",
    "not_recorded": _NOTHING + "VetLayer passes a guarded call on only when it can record it "
    "first, and this one could not be recorded, or too many calls were waiting for that. The call "
    "was not sent to the server. Try again later with a new call, without a confirmation token or "
    "an answer to a form: the user has to confirm it then. A call that is too large to be recorded "
    "whole is refused each time.",
    "misplaced": _NOTHING + "This request carries a requestState of VetLayer, or an answer to a "
    "question of VetLayer, where it does not belong. Send it again without them.",
}

STATE = "vetlayer-confirm:"  # what every state of the layer starts with
ANSWER = "vetlayer-confirm"  # the name of its question, and so of the answer
BOX = "confirm"
QUESTION_ID = "vetlayer"
_OF_THE_SERVER = ("requestState", "inputResponses")  # what a call can carry of the server's own
_FORM_HEAD = "VetLayer is holding this call until you confirm it.\n\nProposal:\n"
_FORM: Final = {
    "type": "object",
    "properties": {BOX: {"type": "boolean", "title": "Run this call", "default": False}},
    "required": [BOX],
}

_JSON_TYPE = re.compile(
    rb'application/json[ \t]*(?:;[ \t]*charset=(?:utf-8|"utf-8")[ \t]*)?', re.IGNORECASE
)
_AUTHORIZATION, _SESSION = b"authorization", b"mcp-session-id"
_METHOD, _NAME = MCP_METHOD_HEADER.encode(), MCP_NAME_HEADER.encode()
_PARAM = MCP_PARAM_HEADER_PREFIX.lower().encode()
_COMPARED = (_METHOD, _NAME, _SESSION, b"content-type", b"content-encoding")


@dataclass(frozen=True)
class GuardLimits:
    """Bounds of what stands around the guard: counts, characters, seconds."""

    callers: int = 10_000
    names: int = 65_536  # of one message, in characters: the guard compares them one by one
    values: int = 200_000  # of one message: many small ones cost far more time than a long text
    ask: float = 5.0  # for the server to say whether it accepts a caller
    sweep: float = 1.0  # between two looks for callers that can go
    list: int = 16 * 1024 * 1024  # bytes of an answer with a tool list
    kept: int = 64 * 1024 * 1024  # bytes of what servers had asked for, for all callers together
    workers: int = 4  # threads that decide; they share the interpreter with the relay


@dataclass(frozen=True)
class _Who:
    """A caller as the keyed hash of what tells it apart; `unclear` is the sentence for a guarded
    call when nothing does."""

    key: bytes = field(repr=False)
    unclear: str | None = None


@dataclass(frozen=True)
class Listing:
    """A `tools/list` that goes to the server: whose it is, the kind and value of its id, its place
    for `FirstToolList`, and whether the client has no use for the token parameter."""

    who: _Who
    number: tuple[str, object] = field(repr=False)
    place: int | None
    as_sent: bool


@dataclass(frozen=True)
class Listed:
    """The answer to a `tools/list`, read as far as was needed: what the server sent, and what the
    client gets for it."""

    sent: bytes = field(repr=False)
    given: bytes = field(repr=False)
    ended: bool  # there is no more
    broken: bool = False  # it broke off


@dataclass(frozen=True)
class Verdict:
    """What the guard decided about a request, as the recording is told. It holds no header and no
    hash of a caller.

    `word` is `held`, `confirmed` or `refused`, and `cause` goes with `refused`: one of the guard's
    own, or `declined`, `unknown_caller` or `not_recorded` for the layer's sentences, or None for
    those that have none.
    `accepted` says that the server has accepted this caller in this session: it was asked with the
    headers of this very request and said 2xx, or the caller is known here and the request names
    no session, or the session is what the caller is known by. A known caller that names another
    session is not accepted by that. `status` is the server's 401, 403 or 404 to the guard's
    question, when that is what the client gets: the server refused the request, and with a
    `status` there is no `word`."""

    word: str | None = None
    cause: str | None = None
    accepted: bool = False
    status: int | None = None


@dataclass(frozen=True)
class Forward:
    """What goes to the server in place of the request. With `listing`, the answer comes back to
    `HttpGuard.read_list`. A `verdict` is there for a confirmed call: the recording has the call
    as the client sent it. `call` says that the guard counted it as a tool call that it passed on
    and decided nothing else about. `unrecorded` is the answer for the case that the call cannot be
    recorded first: with `require_recording` every confirmed call has one."""

    body: bytes = field(repr=False)
    headers: Headers = field(repr=False)
    listing: Listing | None = None
    verdict: Verdict | None = None
    call: bool = False
    unrecorded: "Reply | None" = None


@dataclass(frozen=True)
class Reply:
    """What the client gets; the server gets nothing. Without a `verdict` nothing is recorded of
    the request. `unrecorded` is what the client gets in its place when the request cannot be
    recorded first: with `require_recording` every held call has one."""

    status: int
    headers: Headers = field(repr=False)
    body: bytes = field(repr=False)
    verdict: Verdict | None = None
    unrecorded: "Reply | None" = None


# Sends a request to the server the way the relay does: the headers and the body, and back the
# server's status and what the client is given for a 401, 403 or 404.
Ask = Callable[[Headers, bytes], Awaitable[tuple[int, Reply]]]


class _Failed(Exception):
    """A decision ended with a fault, or with something that must not be carried out."""


def _values(headers: Headers, name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def _json_reply(status: int, body: bytes) -> Reply:
    headers = [(b"content-type", b"application/json"), (b"content-length", b"%d" % len(body))]
    return Reply(status, headers, body)


def _told(reply: Reply, word: str, cause: str | None = None) -> Reply:
    """The reply, with what the recording is told of it."""
    return replace(reply, verdict=Verdict(word, cause))


def _id_of(message: object) -> object:
    """The id that a refusal of the message has, or `_ABSENT` where the guard would write none:
    with no id that can be written back, or no `method` that is a str, so that it is no request."""
    number = _answered_id(message)
    if number is _ABSENT or type(message.get("method")) is not str:  # type: ignore[attr-defined]
        return _ABSENT
    return number


def _error(message: object, code: int, sentence: str, status: int = 400) -> Reply:
    """A JSON-RPC error, with the id of `_id_of`, or null."""
    number = _id_of(message)
    number = None if number is _ABSENT else number
    error = {"code": code, "message": sentence}
    return _json_reply(status, serialize({"jsonrpc": "2.0", "id": number, "error": error}))


def _refusal(message: object, sentence: str) -> Reply:
    """A refusal in the form the guard gives its own: a tool result for a call, an error for
    another request, each with the id of the message, and a 400 for what cannot be answered."""
    number = _id_of(message)
    if number is _ABSENT:
        return _error(None, INVALID_REQUEST, sentence)
    if message["method"] == "tools/call":  # type: ignore[index]
        return _json_reply(200, serialize(_result(number, sentence)))
    return _error(message, INVALID_REQUEST, sentence, 200)


# Reading a request


def _reads_as_json(headers: Headers) -> bool:
    """The server can read nothing else in the body than JSON in UTF-8."""
    types = _values(headers, b"content-type")
    return (
        len(types) == 1
        and _JSON_TYPE.fullmatch(types[0]) is not None
        and not _values(headers, b"content-encoding")
        and not _values(headers, b"content_type")
        and not _values(headers, b"content_encoding")
    )


def _elements(message: object) -> list[dict[str, Any]]:
    """The message, or those of a batch at any depth."""
    found, stack = [], [message]
    while stack:
        item = stack.pop()
        if type(item) is list:
            stack.extend(item)
        elif type(item) is dict:
            found.append(item)
    return found


# A text of JSON, or one that never ends. It matches at every quote it is tried at, and gives
# nothing back, so a body is read once.
_TEXT = re.compile(rb'"[^"\\]*+(?:\\.[^"\\]*+)*+(?:"|\\?\Z)', re.DOTALL)


def _has_more_values_than(most: int, body: bytes) -> bool:
    """Whether a body has more values than that, told without parsing it: each begins a list or an
    object, or follows a comma, outside a text."""

    def count(data: bytes) -> int:
        return data.count(b",") + data.count(b"[") + data.count(b"{")

    return count(body) > most and count(_TEXT.sub(b"", body)) > most


def _names(message: object) -> int:
    """How many characters the names of a message have that the guard compares. Those of `params`
    and `arguments` are counted by where they stand, since the guard looks under every key that
    could be one of the two."""
    total = 0
    for item in _elements(message):
        level: list[Any] = [item]
        for _ in range(3):  # the message, `params`, `arguments`
            total += sum(len(name) for mapping in level for name in mapping)
            level = [
                value for mapping in level for value in mapping.values() if type(value) is dict
            ]
    return total


def _routing_fits(headers: Headers, message: object) -> bool:
    """`Mcp-Method` and `Mcp-Name` say what the body says, or are not there, and no name is one of
    those the layer looks at once a server has read `_` as `-`."""
    for name, _ in headers:
        read = name.lower().replace(b"_", b"-")
        if read != name.lower() and (
            read in _COMPARED or (read.startswith(_PARAM) and not name.lower().startswith(_PARAM))
        ):
            return False
    methods, names = _values(headers, _METHOD), _values(headers, _NAME)
    if not methods and not names:
        return True
    if len(methods) > 1 or len(names) > 1 or type(message) is not dict:
        return False
    method = message.get("method")
    if methods and methods[0].decode("latin-1") != method:
        return False
    key = NAME_BEARING_METHODS.get(method) if type(method) is str else None
    if names and key is not None:
        params = message.get("params")
        value = params.get(key) if type(params) is dict else None
        return type(value) is str and decode_header_value(names[0].decode("latin-1")) == value
    return True


def _reads_as(name: str, folds: frozenset[str]) -> bool:
    """`name` is one of the names with these folds or looks like it. This is `looks_like` of the
    guard but for a long name, which is folded too: here it is not taken for a look-alike."""
    return fold_shown(name) in folds or not _known(name)


_METHOD_FOLDED = frozenset({fold_shown("method")})
_PARTS_OF_A_MESSAGE = frozenset(map(fold_shown, ("jsonrpc", "method", "params")))
_WHITE = " \t\r\n"  # what JSON takes for white space

# What a server may end a line at. One that knows only one of them reads the others as white space
# inside a line, so a body has other lines for each kind of server. One that knows LF and CR both
# has no line of its own here: what it reads begins after one of the two and has neither in it, so
# the first value of a line that begins there for one of the first two is the same.
_LINE_ENDS = ("\n", "\r", "\r\n", "\n\r")


def _has_a_message_on_a_line(body: bytes, most: int) -> bool:
    """A server behind a bridge that writes the body to a process reads line by line. Whether it
    could take one line for a message, whatever it ends a line at: the first value on the line is
    an object or a list, or a text that holds one, and there is a key like `method` in it. What
    follows on the line does not count, since many parsers stop after the first value.

    A key outside printable ASCII is in no message, so beside a key like another part of a message
    it counts too; alone it is a name like any other. Comparing takes time, so more than `most`
    characters outside ASCII in different names count as such a key."""
    text = body.decode().strip(_WHITE)
    names: set[str] = set()
    beside: set[str] = set()  # those in an object with a key that is in no message

    objects: list[list[str]] = []  # the keys of each object on the line in hand
    decoder = json.JSONDecoder(
        object_pairs_hook=lambda items: objects.append([name for name, _ in items])
    )
    seen: set[str] = set()
    for ends in _LINE_ENDS:
        lines = text.split(ends)
        # With one line, it is the whole body, which the guard reads itself.
        stack: list[Any] = lines if len(lines) > 1 else []
        while stack:
            item = stack.pop()
            if type(item) is list:
                stack.extend(item)
                continue
            line = item.strip(_WHITE) if type(item) is str else ""
            if line[:1] not in ("{", "[", '"') or line in seen:
                continue
            seen.add(line)
            objects.clear()
            try:
                stack.append(decoder.raw_decode(line)[0])
            except ValueError:
                continue  # it goes on in the next line
            except RecursionError:
                return True
            for keys in objects:
                names.update(keys)
                if not all(name.isascii() and name.isprintable() for name in keys):
                    beside.update(keys)
    return sum(len(name) for name in names if not name.isascii()) > most or any(
        _reads_as(name, _PARTS_OF_A_MESSAGE if name in beside else _METHOD_FOLDED) for name in names
    )


def names_a_message(query: bytes, headers: Headers) -> bool:
    """A name in the query or in the cookies is a part of a message, or one through which a
    JavaScript server writes to its objects. Nobody reads them for the guard, and a server that
    merges them with the body would run another message. The parsers split a name at brackets,
    some at dots, and most drop a bracket in front, so its first part that is not empty counts.
    White space around a part is dropped: each cookie but the first has some in front."""
    given = re.split(rb"[&;]", query)
    for cookies in _values(headers, b"cookie"):
        given += cookies.split(b";")
    for pair in given:
        name = unquote_to_bytes(pair.partition(b"=")[0].replace(b"+", b" "))
        split = map(str.strip, re.split(r"[\[\].]+", name.decode(errors="replace")))
        parts = [part for part in split if part]
        if (
            (parts and _reads_as(parts[0], _PARTS_OF_A_MESSAGE))
            or "__proto__" in parts
            or {"constructor", "prototype"} <= set(parts)
        ):
            return True
    return False


def _are_messages(message: object) -> bool:
    """A message, or a batch of them. What is neither goes to no server: one that looks for a
    message where this layer does not could find a call in it."""
    if type(message) is list:
        return bool(message) and all(map(is_message, message))
    return is_message(message)


def _guarded_tool(config: GuardConfig, message: object) -> str | None:
    """The guarded tool a message calls by its exact name. A name that is only close to one is
    for the guard to refuse."""
    if type(message) is not dict or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    name = params.get("name") if type(params) is dict else None
    return name if type(name) is str and name in config.tools else None


def _new_style(params: dict[str, Any]) -> dict[str, Any] | None:
    """The `_meta` of a request that names the protocol version it speaks."""
    meta = params.get("_meta")
    named = type(meta) is dict and type(meta.get(PROTOCOL_VERSION_META_KEY)) is str
    return meta if named else None


def _takes_forms(params: object) -> bool:
    """The client that sent these `params` says it can show a form."""
    meta = _new_style(params) if type(params) is dict else None
    capabilities = None if meta is None else meta.get(CLIENT_CAPABILITIES_META_KEY)
    declared = capabilities.get("elicitation") if type(capabilities) is dict else None
    return type(declared) is dict and (not declared or type(declared.get("form")) is dict)


def _question(message: dict[str, Any]) -> tuple[str, bytes]:
    """The harmless request that the server is asked in place of a call: its method and body."""
    meta = _new_style(message["params"])
    question: dict[str, Any] = {"jsonrpc": "2.0", "id": QUESTION_ID, "method": "ping"}
    if meta is not None:
        question |= {"method": "server/discover", "params": {"_meta": meta}}
    return question["method"], serialize(question)


# What belongs to the layer in a request


def _states(message: object) -> list[str]:
    """Every state of the layer that is a value of `params` or of `arguments`."""
    found = []
    for item in _elements(message):
        params = item.get("params")
        if type(params) is dict:
            arguments = params.get("arguments")
            given = list(arguments.values()) if type(arguments) is dict else []
            found += [
                value
                for value in (*params.values(), *given)
                if type(value) is str and value.startswith(STATE)
            ]
    return found


def _answers(message: object) -> bool:
    """The message carries an answer to a question of the layer."""
    for item in _elements(message):
        params = item.get("params")
        answers = params.get("inputResponses") if type(params) is dict else None
        if type(answers) is dict and ANSWER in answers:
            return True
    return False


def _says_yes(answers: object) -> bool:
    """The one answer is that the person accepted, with the box checked and nothing else."""
    if type(answers) is not dict or list(answers) != [ANSWER] or type(answers[ANSWER]) is not dict:
        return False
    content = answers[ANSWER].get("content")
    return (
        answers[ANSWER].get("action") == "accept"
        and type(content) is dict
        and list(content) == [BOX]
        and content[BOX] is True
    )


# The answer to a `tools/list`

_LINE = re.compile(rb"[^\r\n]*(?:\r\n|\r|\n)")
_MARK = b"\xef\xbb\xbf"  # a byte order mark, which can stand before the first line of a stream


def _with_event(stream: bytes, number: int, data: bytes) -> bytes:
    """An event stream with the data of its `number`th event, as `EventParser` counts them,
    replaced. `data` is one line, and all other lines stay as they are. Of the lines after the first
    that the old data was on, an empty comment is left: without it a CR before and an LF after
    would be one line end, and the event would not end where it did."""
    parser, count = EventParser(len(stream)), 0
    event: list[tuple[int, int]] = []  # where the lines of the event in hand begin and end
    for line in _LINE.finditer(stream):
        event.append(line.span())
        found = parser.feed(line[0])
        count += len(found)
        if found and count > number:
            break
        if not line[0].rstrip(b"\r\n"):
            event.clear()
    else:
        raise _Failed
    made, written = [stream[: event[0][0]]], False
    for begin, end in event:
        line = stream[begin:end]
        mark = _MARK if begin == 0 and line.startswith(_MARK) else b""
        text = line.removeprefix(mark).rstrip(b"\r\n")
        if text.partition(b":")[0] != b"data":
            made.append(line)
        elif not written:
            made.append(mark + b"data: " + data + line[len(mark) + len(text) :])
            written = True
        else:
            made.append(b":" + line[len(text) :])
    return b"".join([*made, stream[event[-1][1] :]])


# The callers


@dataclass(frozen=True)
class _Form:
    """An open question: the guard's token for it, when it is too old, and whether the call had
    something of the server's own, which is then in `_Kept`."""

    token: str = field(repr=False)
    until: float
    keeps: bool


def _digest(state: str) -> bytes:
    return hashlib.sha256(state.encode("utf-8", "surrogatepass")).digest()


class _Kept:
    """What servers had asked for themselves in the calls that are held with a form, for all
    callers together, by the hash of the form's state. It is kept as JSON, because the objects
    made of it can take many times the bytes that are counted. Every thread uses it."""

    def __init__(self, most: int, lasts: float, clock: Callable[[], float]) -> None:
        self.total = 0  # bytes
        self._most, self._lasts, self._clock = most, lasts, clock
        self._lock = threading.Lock()
        # When each is too old, how much it counts, and the JSON; all last equally long, so the
        # oldest is the first.
        self._held: OrderedDict[bytes, tuple[float, int, bytes]] = OrderedDict()

    def put(self, key: bytes, own: dict[str, Any], size: int) -> bool:
        """Keep `own`, which came in a body of `size` bytes, and return whether there was room."""
        data = serialize(own)
        size = max(size, len(data))
        with self._lock:
            now = self._clock()
            while self._held and next(iter(self._held.values()))[0] <= now:
                self.total -= self._held.popitem(last=False)[1][1]
            if self.total + size > self._most:
                return False
            self._held[key] = (now + self._lasts, size, data)
            self.total += size
            return True

    def take(self, key: bytes) -> bytes | None:
        """Give the room back, and return the JSON if it was still there."""
        with self._lock:
            found = self._held.pop(key, None)
            if found is None:
                return None
            self.total -= found[1]
            return found[2]


class _Caller:
    """One caller the server accepts: its `Guard` and its open questions, by the hash of their
    state. Used only by the decision whose turn it is."""

    def __init__(
        self,
        config: GuardConfig,
        clock: Callable[[], float],
        new_secret: Callable[[], str],
        kept: _Kept,
    ) -> None:
        self.guard = Guard(config, clock, self._issue)
        self.forms: dict[bytes, _Form] = {}
        self.kept = kept
        self.issued = ""  # the token of the last proposal
        self._new_secret = new_secret

    def _issue(self) -> str:
        self.issued = self._new_secret()
        return self.issued

    def spend(self, message: object) -> None:
        """Spend every token and state a refused message carries."""
        for item in message if type(message) is list else [message]:
            self.guard._spend_presented(item)
        for state in _states(message):
            form, _ = self.end(_digest(state))
            if form is not None:
                self.guard.decline(form.token)

    def end(self, key: bytes) -> tuple[_Form | None, bytes | None]:
        """End the form whose state has this hash, and return it with what was kept for it. This
        is the only way a form goes, so that its room is always given back."""
        form = self.forms.pop(key, None)
        return form, self.kept.take(key) if form is not None and form.keeps else None

    def end_old(self, now: float) -> None:
        """End the forms that are too old, and those whose proposal the guard has dropped."""
        open_now = {entry.token for entry in self.guard._outstanding.values()}
        for key, form in list(self.forms.items()):
            if now >= form.until or form.token.encode() not in open_now:
                self.end(key)

    def end_all(self) -> None:
        for key in list(self.forms):
            self.end(key)


@dataclass(eq=False)
class _Turn:
    """Whose decision runs, and how many wait for it or run."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0


@dataclass(frozen=True)
class _Unasked:
    """A guarded call of a caller that the server was not asked about yet. With `nobody` there is
    none to hold it for, and only a refusal of the server is of use."""

    message: dict[str, Any] = field(repr=False)
    tool: str
    method: str
    question: bytes = field(repr=False)
    size: int  # of the body it came in
    nobody: bool = False


class HttpGuard:
    """The guard of one run of the proxy. `decide` is for the event loop and raises nothing but a
    cancellation; `close` ends its threads. `say` prints the sentence with the key it is given and
    returns whether it could."""

    def __init__(
        self,
        config: GuardConfig,
        *,
        say: Callable[[str], object],
        allow_anonymous: bool = False,
        require_recording: bool = False,
        limits: GuardLimits = GuardLimits(),
        clock: Callable[[], float] = time.monotonic,
        new_secret: Callable[[], str] = _new_token,
    ) -> None:
        Guard(config, clock)  # a config no guard can be made with stops the start
        self.config = config
        self.limits = limits
        self.require_recording = require_recording
        self._say = say
        self._allow_anonymous = allow_anonymous
        self._clock = clock
        self._new_secret = new_secret
        self._key = secrets.token_bytes(32)
        self._kept = _Kept(limits.kept, config.expires_s, clock)
        # The next three belong to the event loop.
        self._callers: dict[bytes, _Caller] = {}
        self._turns: dict[bytes, _Turn] = {}
        self._swept: float | None = None
        # What the tool lists said, changed by one thread at a time.
        self._learning = threading.Lock()
        self._first_list = FirstToolList(config.tools)
        self._not_listed = False  # to be said
        self._taken: set[str] = set()  # guarded tools with a parameter like the token's
        self._param_headers: dict[str, dict[tuple[str, ...], str]] = {}
        self._workers = ThreadPoolExecutor(limits.workers, thread_name_prefix="vetlayer-guard")

    def close(self) -> None:
        self._workers.shutdown(wait=False, cancel_futures=True)

    async def decide(
        self, headers: Headers, body: bytes, ask: Ask, *, query: bytes
    ) -> Forward | Reply:
        """What to do with a POST: `headers` as the web server gives them, the whole body, and
        the query, which goes on as it is. `ask` sends a request to the server."""
        try:
            return await self._decide(headers, body, ask, query)
        except Exception:
            return self._fault(headers)

    def _fault(self, headers: Headers) -> Reply:
        """The answer to a request that the layer could not decide."""
        reply = _told(
            _error(None, INTERNAL_ERROR, REFUSALS["internal"], 500), "refused", "internal"
        )
        try:
            accepted = self._accepted(headers, self._who(headers))
        except Exception:
            accepted = False
        return replace(reply, verdict=replace(reply.verdict, accepted=accepted))

    async def _decide(
        self, headers: Headers, body: bytes, ask: Ask, query: bytes
    ) -> Forward | Reply:
        who = self._who(headers)
        if not _reads_as_json(headers):
            reply = _error(None, INVALID_REQUEST, SENTENCES["body"])
            return self._vouched(_told(reply, "refused", "unreadable"), headers, who)
        found = await self._in_turn(who, partial(self._read, headers, body, query, who))
        if type(found) is not _Unasked:
            return self._vouched(found, headers, who)
        if found.nobody:
            refused = _told(
                _refusal(found.message, SENTENCES["anonymous"]), "refused", "unknown_caller"
            )
            answer = await self._ask_the_server(headers, found, ask, refused)
            # Asked, and the server accepted nobody: that is still an answer of the server.
            return self._vouched(answer or refused, headers, who, asked=answer is None)
        refused = _told(_refusal(found.message, SENTENCES["full"]), "refused")
        if not (who.key in self._callers or self._has_room()):
            return self._vouched(refused, headers, who)
        unaccepted = _told(
            _refusal(found.message, SENTENCES["not_accepted"]), "refused", "unknown_caller"
        )
        answer = await self._ask_the_server(headers, found, ask, unaccepted)
        if answer is not None:
            return self._vouched(answer, headers, who)
        call = partial(self._call, headers, found.message, found.tool, found.size)
        decided = await self._in_turn(who, call, admit=True, full=refused)
        return self._vouched(decided, headers, who, asked=True)

    def _accepted(self, headers: Headers, who: _Who) -> bool:
        """Whether the server has accepted this caller in this session, as far as this layer
        knows: it is known here, and the request names no session or no `Authorization`, so that
        the session is what it is known by. A known caller that names another session is no
        caller of that."""
        named = [value for value in _values(headers, _SESSION) if value]
        signed = [value for value in _values(headers, _AUTHORIZATION) if value]
        return who.key in self._callers and (not named or not signed)

    def _vouched(
        self, found: Forward | Reply, headers: Headers, who: _Who, *, asked: bool = False
    ) -> Forward | Reply:
        """The decision, with what the recording is told of the caller: the server accepted it
        when this very request was asked about (`asked`), or the caller is known as `_accepted`
        says. The server's own refusal has nothing to say of it."""
        told = found.verdict
        if told is None or told.status is not None:
            return found
        return replace(found, verdict=replace(told, accepted=asked or self._accepted(headers, who)))

    async def read_list(self, listing: Listing, form: Form, parts: AsyncIterator[bytes]) -> Listed:
        """Read the answer to a `tools/list` that was forwarded, as far as is needed to give the
        client its own. What is left of `parts` then goes on as it comes."""
        sent = bytearray()
        parser = EventParser(self.limits.list) if form == "events" else None
        number = 0
        try:
            async for part in parts:
                sent += part
                if len(sent) > self.limits.list:
                    return Listed(bytes(sent), bytes(sent), ended=False)
                for data in parser.feed(part) if parser is not None else ():
                    given = await self._given(listing, data, sent, number)
                    if given is not None:
                        return Listed(bytes(sent), given, ended=False)
                    number += 1
        except Exception:
            return Listed(bytes(sent), bytes(sent), ended=True, broken=True)
        whole = bytes(sent)
        given = await self._given(listing, whole) if parser is None else None
        return Listed(whole, whole if given is None else given, ended=True)

    async def _given(
        self, listing: Listing, data: object, stream: bytearray | None = None, number: int = 0
    ) -> bytes | None:
        """What `_list_answer` gives, and None after a fault: the client then gets the server's."""
        try:
            work = partial(self._list_answer, listing, data, stream, number)
            return await self._in_turn(listing.who, work)
        except _Failed:
            return None

    def tell(self) -> None:
        """Say that a guarded name is not in the server's first whole list, once that is known and
        until it could be said. For after the client was sent a list."""
        if self._not_listed and self._say("guarded_not_listed"):
            self._not_listed = False

    # Whose request it is

    def _who(self, headers: Headers) -> _Who:
        tokens, sessions = _values(headers, _AUTHORIZATION), _values(headers, _SESSION)
        if len(tokens) > 1 or len(sessions) > 1:
            return _Who(self._hash(b"several", b"\n".join(tokens + sessions)), "two_callers")
        if tokens and tokens[0]:
            return _Who(self._hash(b"authorization", tokens[0]))
        if sessions and sessions[0]:
            return _Who(self._hash(b"session", sessions[0]))
        return _Who(self._hash(b"nobody", b""), None if self._allow_anonymous else "anonymous")

    def _hash(self, label: bytes, value: bytes) -> bytes:
        return hmac.digest(self._key, label + b"\0" + value, "sha256")

    async def _ask_the_server(
        self, headers: Headers, found: _Unasked, ask: Ask, refused: Reply
    ) -> Reply | None:
        """None when the server accepts the caller, else what the client gets: the server's own
        answer when that says what to do about it, or `refused`."""
        sent = [
            (name, found.method.encode() if name.lower() == _METHOD else value)
            for name, value in headers
            if name.lower() != _NAME and not name.lower().startswith(_PARAM)
        ]
        try:
            async with asyncio.timeout(self.limits.ask):
                status, answer = await ask(sent, found.question)
        except Exception:
            return refused
        if 200 <= status <= 299:
            return None
        # In a session, a 404 says that it has ended, and the client starts a new one.
        if status in (401, 403) or (status == 404 and any(_values(headers, _SESSION))):
            return replace(answer, verdict=Verdict(status=status))
        return refused

    def _has_room(self) -> bool:
        """There is room for one more caller, after those that can go have gone when there was
        none. A caller with an open proposal cannot, and neither can one whose turn it is."""
        if len(self._callers) < self.limits.callers:
            return True
        now = self._clock()
        if self._swept is not None and 0 <= now - self._swept < self.limits.sweep:
            return False
        self._swept = now
        for key, caller in list(self._callers.items()):
            if key not in self._turns and not caller.guard.drop_expired():
                caller.end_all()
                del self._callers[key]
        return len(self._callers) < self.limits.callers

    async def _in_turn(
        self,
        who: _Who,
        work: Callable[[_Caller | None], Any],
        *,
        admit: bool = False,
        full: Reply | None = None,
    ) -> Any:
        """What `work` returns, run in a thread when it is the caller's turn. It is given the
        caller, or None when there is none yet; `admit` makes one, or gives `full` back."""
        turn = self._turns.setdefault(who.key, _Turn())
        turn.users += 1
        running = None

        def leave(done: object = None) -> None:
            turn.users -= 1
            if not turn.users:
                del self._turns[who.key]

        def end(done: object) -> None:
            turn.lock.release()
            leave()

        try:
            await turn.lock.acquire()
            try:
                caller = self._callers.get(who.key)
                if caller is None and admit:
                    if not self._has_room():
                        return full
                    caller = _Caller(self.config, self._clock, self._new_secret, self._kept)
                    self._callers[who.key] = caller
                loop = asyncio.get_running_loop()
                running = loop.run_in_executor(self._workers, _quietly, work, caller)
            finally:
                if running is None:
                    turn.lock.release()
        finally:
            if running is None:
                leave()
        # The turn ends with the work. A client that leaves cancels only the wait for it.
        running.add_done_callback(end)
        result = await asyncio.shield(running)
        if result is _FAULT:
            raise _Failed
        return result

    # What follows runs in a thread

    def _new_guard(self) -> Guard:
        """A guard for one message, to be forgotten after it."""
        guard = Guard(self.config, self._clock)
        self._mark(guard)
        return guard

    def _mark(self, guard: Guard) -> None:
        """Tell a guard of the tools whose own parameter is like the token's."""
        for tool in tuple(self._taken):
            guard.mark_token_param_taken(tool)

    def _read(
        self, headers: Headers, body: bytes, query: bytes, who: _Who, caller: _Caller | None
    ) -> Forward | Reply | _Unasked:
        if _has_more_values_than(self.limits.values, body):
            reply = _error(None, INVALID_REQUEST, SENTENCES["values"])
            return _told(reply, "refused", "unreadable")
        message = parse_message(body, line=False)
        if _names(message) > self.limits.names:
            reply = _error(None, INVALID_REQUEST, SENTENCES["names"])
            return _told(reply, "refused", "unreadable")
        if changes_objects(message):
            return self._unclear(message, caller, "keys", "unsafe_key")
        # A body that is no message is for the guard to refuse.
        if type(message) in (dict, list) and _has_a_message_on_a_line(body, self.limits.names):
            return self._unclear(message, caller, "lines")
        if names_a_message(query, headers):
            return self._unclear(message, caller, "query")
        if not _routing_fits(headers, message):
            return self._mismatch(message, caller)
        tool = _guarded_tool(self.config, message)
        if tool is None:
            return self._other(headers, body, message, who, caller)
        if who.unclear == "anonymous":
            return _Unasked(message, tool, *_question(message), len(body), nobody=True)
        if who.unclear is not None:
            return _told(_refusal(message, SENTENCES[who.unclear]), "refused", "unknown_caller")
        if not self._params_fit(headers, message, tool):
            return self._mismatch(message, caller)
        if caller is not None:
            return self._call(headers, message, tool, len(body), caller)
        if _states(message) or _answers(message):
            return self._misplaced_or_unknown(message, None)
        # Only a call that would be held is worth a question. This guard is forgotten, and so is
        # the proposal it makes.
        decision = self._new_guard().decide(message)
        if decision.guard != "held":
            return self._refused(decision)
        return _Unasked(message, tool, *_question(message), len(body))

    def _unclear(
        self, message: object, caller: _Caller | None, sentence: str, cause: str = "unreadable"
    ) -> Reply:
        """For a request in which some server could read another message."""
        if caller is not None:
            caller.spend(message)
        reply = _error(message, INVALID_REQUEST, SENTENCES[sentence])
        return _told(reply, "refused", cause)

    def _mismatch(self, message: object, caller: _Caller | None) -> Reply:
        if caller is not None:
            caller.spend(message)
        reply = _error(message, HEADER_MISMATCH, SENTENCES["headers"])
        return _told(reply, "refused", "unreadable")

    def _misplaced_or_unknown(self, message: dict[str, Any], caller: _Caller | None) -> Reply:
        """For a call that carries something of the layer's that opens nothing. A state that
        belongs to no open question is one the layer does not know."""
        if caller is not None:
            caller.spend(message)
        state = message["params"].get("requestState")
        mine = type(state) is str and _states(message) == [state]
        reply = _refusal(message, SENTENCES["state" if mine else "misplaced"])
        return _told(reply, "refused", "unknown_token" if mine else None)

    def _params_fit(self, headers: Headers, message: dict[str, Any], tool: str) -> bool:
        """Each `Mcp-Param-` header is one the tool's schema declares, is there once, and has the
        value the SDK gives it for the argument. Without a schema none fits."""
        given = [
            (name.lower(), value) for name, value in headers if name.lower().startswith(_PARAM)
        ]
        if not given:
            return True
        declared = self._param_headers.get(tool)
        arguments = message["params"].get("arguments", {})
        if declared is None or type(arguments) is not dict:
            return False
        fitting = {
            name.lower().encode(): value.encode()
            for name, value in mcp_param_headers(declared, arguments).items()
        }
        return len({name for name, _ in given}) == len(given) and all(
            fitting.get(name) == value for name, value in given
        )

    def _other(
        self,
        headers: Headers,
        body: bytes,
        message: object,
        who: _Who,
        caller: _Caller | None,
    ) -> Forward | Reply:
        """A message that is no guarded call. It is never held or confirmed here: if it is, the
        look at the message above was wrong, and it is refused."""
        if _states(message) or _answers(message):
            if caller is not None:
                caller.spend(message)
            return _told(_refusal(message, SENTENCES["misplaced"]), "refused")
        guard = self._new_guard() if caller is None else caller.guard
        before = guard.forwarded_calls
        decision = guard.decide(message)
        if decision.cause == "not_a_message" or (
            decision.kind == "forward" and not _are_messages(message)
        ):
            reply = _error(message, INVALID_REQUEST, SENTENCES["message"])
            return _told(reply, "refused", "not_a_message")
        if decision.kind == "forward":
            call = guard.forwarded_calls > before
            return Forward(body, headers, self._listing(message, who), call=call)
        if decision.guard != "refused":
            raise _Failed
        return self._refused(decision)

    @staticmethod
    def _refused(decision: Decision) -> Reply:
        """The guard's own answer, or for a drop, which has none, the sentence of its cause."""
        if decision.kind == "drop":
            reply = _error(None, INVALID_REQUEST, REFUSALS[decision.cause])  # type: ignore[index]
            return _told(reply, "refused", decision.cause)
        if decision.kind != "answer" or type(decision.line) is not bytes:
            raise _Failed
        reply = _json_reply(200, decision.line)
        if decision.guard == "held":
            return _told(reply, "held")
        return _told(reply, "refused", decision.cause)

    def _call(
        self, headers: Headers, message: dict[str, Any], tool: str, size: int, caller: _Caller
    ) -> Forward | Reply:
        """A guarded call of a caller the server accepts, which came in a body of `size` bytes. The
        only place where a call is held or confirmed: with `require_recording`, each of these has
        the answer for the case that it cannot be recorded."""
        decided = self._hold_or_confirm(headers, message, tool, size, caller)
        if self.require_recording and decided.verdict.word != "refused":
            refused = _told(_refusal(message, SENTENCES["not_recorded"]), "refused", "not_recorded")
            return replace(decided, unrecorded=refused)
        return decided

    def _hold_or_confirm(
        self, headers: Headers, message: dict[str, Any], tool: str, size: int, caller: _Caller
    ) -> Forward | Reply:
        self._mark(caller.guard)
        states = _states(message)
        params = message["params"]
        if states and states == [params.get("requestState")]:
            return self._answered(headers, message, tool, caller, states[0])
        if states or _answers(message):
            return self._misplaced_or_unknown(message, caller)
        decision = caller.guard.decide(message)
        if decision.guard == "held":
            # The guard drops its oldest proposal for a new one when there are too many.
            caller.end_old(self._clock())
            if _takes_forms(params):
                return self._ask_with_a_form(message, tool, size, caller)
        return self._carried_out(headers, params.get("arguments", {}), tool, decision)

    def _carried_out(
        self, headers: Headers, arguments: object, tool: str, decision: Decision
    ) -> Forward | Reply:
        """What the guard decided about a guarded call with these arguments: only its confirmation
        goes to the server, as the bytes the guard made."""
        if decision.kind != "rewrite":
            return self._refused(decision)
        if decision.guard != "confirmed" or type(decision.line) is not bytes:
            raise _Failed
        added = self._added(arguments, tool, decision)
        return Forward(decision.line, headers + added, verdict=Verdict("confirmed"))

    def _added(self, arguments: object, tool: str, decision: Decision) -> Headers:
        """The header of the idempotency argument, when the guard has added that and the schema
        puts it in one."""
        name = self.config.idempotency.get(tool)
        header = self._param_headers.get(tool, {}).get((name,)) if name is not None else None
        if header is None or type(arguments) is not dict or name in arguments:
            return []
        made = decision.message["params"]["arguments"]  # type: ignore[index]
        return [
            (header_name.lower().encode(), value.encode())
            for header_name, value in mcp_param_headers({(name,): header}, made).items()
        ]

    def _ask_with_a_form(
        self, message: dict[str, Any], tool: str, size: int, caller: _Caller
    ) -> Reply:
        """Ask the person about the call the guard has just held, in place of giving the client
        the token."""
        token, params = caller.issued, message["params"]
        try:
            shown = proposal(self.config, tool, params.get("arguments", {}), beside=_beside(params))
            text = _FORM_HEAD + "\n".join("  " + line for line in shown.split("\n"))
            state = STATE + self._new_secret()
            asked = {"mode": "form", "message": text, "requestedSchema": _FORM}
            result = {
                "resultType": "input_required",
                "requestState": state,
                "inputRequests": {ANSWER: {"method": "elicitation/create", "params": asked}},
            }
            line = serialize({"jsonrpc": "2.0", "id": message["id"], "result": result})
            answer = _told(_json_reply(200, line), "held")
            own = {name: params[name] for name in _OF_THE_SERVER if name in params}
            key, until = _digest(state), self._clock() + self.config.expires_s
            if own and not caller.kept.put(key, own, size):
                caller.guard.decline(token)
                return _told(_refusal(message, SENTENCES["kept"]), "refused")
        except Exception:
            caller.guard.decline(token)
            raise
        caller.forms[key] = _Form(token, until, bool(own))
        return answer

    def _answered(
        self, headers: Headers, message: dict[str, Any], tool: str, caller: _Caller, state: str
    ) -> Forward | Reply:
        """A guarded call with a state of the layer. The state is spent by now, whatever comes;
        after a clear yes the call goes to the guard as the client first sent it, with the
        guard's token."""
        form, kept = caller.end(_digest(state))
        if form is None:
            return self._misplaced_or_unknown(message, caller)
        params, token_param = message["params"], self.config.token_param
        arguments = params.get("arguments", {})
        try:
            yes = (
                type(arguments) is dict
                and token_param not in arguments
                and _says_yes(params.get("inputResponses"))
            )
            own = {} if kept is None else parse_message(kept)
        except Exception:
            caller.guard.decline(form.token)
            raise
        if not yes:
            caller.guard.decline(form.token)
            caller.spend(message)
            return _told(_refusal(message, SENTENCES["declined"]), "refused", "declined")
        if form.keeps and kept is None:  # it was too old for `_Kept`, and so is the proposal
            caller.guard.decline(form.token)
            return _told(_refusal(message, SENTENCES["state"]), "refused", "expired")
        call = {name: value for name, value in params.items() if name not in _OF_THE_SERVER}
        call |= own  # type: ignore[arg-type]
        call["arguments"] = {**arguments, token_param: form.token}
        decision = caller.guard.decide({**message, "params": call})
        if decision.cause in ("expired", "used", "unknown_token"):
            return _told(_refusal(message, SENTENCES["state"]), "refused", decision.cause)
        return self._carried_out(headers, arguments, tool, decision)

    # The tool list, also in a thread

    def _listing(self, message: object, who: _Who) -> Listing | None:
        if type(message) is not dict or message.get("method") != "tools/list":
            return None
        kind = id_kind(message.get("id"))
        if kind is None:
            return None
        with self._learning:
            place = self._first_list.asked(message)
        return Listing(who, (kind, message["id"]), place, _takes_forms(message.get("params")))

    def _list_answer(
        self,
        listing: Listing,
        data: object,
        stream: bytearray | None,
        number: int,
        caller: _Caller | None,
    ) -> bytes | None:
        """What the client gets when `data` is the answer to this `tools/list`, else None: the
        message, or the `stream` up to now, whose event `number` it is."""
        message = parse_message(data, line=False)  # type: ignore[arg-type]
        if type(message) is not dict or "method" in message or "id" not in message:
            return None
        if (id_kind(message["id"]), message["id"]) != listing.number:
            return None
        self._learn(listing, message)
        changed = None
        if not listing.as_sent:
            changed = Guard(self.config, self._clock).tool_list_answer(message)
        if stream is None:
            return data if changed is None else serialize(changed)  # type: ignore[return-value]
        whole = bytes(stream)
        if changed is None:
            return whole
        return _with_event(whole, number, serialize(changed).rstrip(b"\n"))

    def _learn(self, listing: Listing, message: dict[str, Any]) -> None:
        with self._learning:
            if self._first_list.answered(listing.place, message):
                self._not_listed = True
            result = message.get("result")
            tools = result.get("tools") if type(result) is dict else None
            for entry in tools if type(tools) is list else []:
                name = entry.get("name") if type(entry) is dict else None
                if type(name) is not str or name not in self.config.tools:
                    continue
                schema = entry.get("inputSchema")
                properties = schema.get("properties") if type(schema) is dict else None
                if type(properties) is dict and any(
                    names_token_param(self.config, key) for key in properties
                ):
                    self._taken.add(name)
                usable = find_invalid_x_mcp_header(schema) is None
                self._param_headers[name] = x_mcp_header_map(schema) if usable else {}


_FAULT: Final = object()


def _quietly(work: Callable[[_Caller | None], Any], caller: _Caller | None) -> Any:
    """What `work` returns, or `_FAULT`: an exception nobody waits for any more would be logged."""
    try:
        return work(caller)
    except Exception:
        return _FAULT
