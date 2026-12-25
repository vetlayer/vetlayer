"""The guard: what one client line may do while guarded tools are configured.

The invariant. While the guard is on, a `tools/call` for a guarded tool reaches the upstream
only when this session was given a proposal for that tool with those arguments and the call
carries that proposal's token, unused and not expired. When the guard cannot tell, it does not
forward.

The guard is given one client line at a time, as `parse_message` read it, and answers with a
`Decision`: forward the line as the bytes the client sent, forward a rewritten call instead,
answer the client, or drop the line. It has no I/O, no logging, no clock of its own, no
threads and no environment, and it knows nothing about a transport. One `Guard` belongs to one
session and to one caller: it is not thread-safe.

The guard fails closed. A line it cannot decide is not forwarded, and an exception anywhere in
it is a refusal (`internal`), never a forward. No part of an exception is written anywhere.

The decision
============

The decision is a relay behind a list of checks, the methods named `_check_*`. Each check
refuses one thing and passes whatever it is not about, so no check does the work of another,
and a call is forwarded only when every check on its way passed. No flag, option or setting
turns a check off. The rows, in order:

0. Everything runs inside one `try`. An exception gives the `internal` refusal.
1. A line no strict reader read (`AMBIGUOUS`, `OVERSIZE`, or a value of a type JSON does not
   have) is dropped, cause `unreadable`. No id is read out of such a line. `BLANK` is forwarded.
2. A bare JSON scalar is forwarded.
3. A batch (a `list`) is dropped, cause `unreadable`, when any element, at any depth of nested
   lists, is a dict with a look-alike of a top-level key or a `method` that is or looks like
   `tools/call`, or is a value no parser produces (a type JSON does not have, a list met
   twice). Any other batch is forwarded. A batch is never answered and never rewritten.
4. A dict with a top-level key that looks like `jsonrpc`, `id`, `method` or `params` without
   being it is refused, cause `lookalike`.
5. A `method` that looks like `tools/call` without being it is refused, cause `lookalike`. A
   message with any other `method`, or with none, is forwarded: the guard reads `tools/call`
   and nothing else, so responses, notifications and every other request pass.
6. A `tools/call` is refused, cause `unreadable`, unless `params` is exactly a dict, `name`
   exactly a str and `arguments` exactly a dict or absent; and refused, cause `lookalike`, when
   `params` has a key that looks like `name` or `arguments` without being it. Absent arguments
   are `{}`.
7. A `name` that looks like a guarded name without being it is refused, cause `lookalike`. So
   an unguarded tool whose name folds to a guarded name cannot be called while the guard is on.
8. A call of a tool that is not guarded is refused, cause `cap`, when the session has forwarded
   `max_calls` calls; otherwise it is counted and forwarded as the bytes the client sent. It
   needs no readable id.
9. A call that names a guarded tool exactly:

   a. When the value of the token parameter is exactly a str and is the token of an outstanding
      proposal, that proposal is spent now, before anything else is decided: a token is spent by
      any call that presents it, accepted or refused. A token is read only from the token
      parameter of `arguments`.
   b. An argument that looks like the token parameter without being it: `lookalike`.
   c. No readable id: the line is dropped, cause `unreadable`.
   d. The cap is reached: `cap`.
   e. The tool was marked with `mark_token_param_taken`: `token_param_taken`.
   f. No token parameter among the arguments: the call is held. The guard makes a token, keeps
      it with the tool, the digest of the arguments and the time, and answers the client with
      the proposal and the token. At most 32 proposals are outstanding; the oldest goes, and its
      token is then unknown, not used. A held call does not count toward the cap.
   g. The value is not the token of an outstanding proposal: `used` when it is a str whose
      SHA-256 is in the memory of spent tokens, else `unknown_token`.
   h. The proposal was made for another tool: `other_tool`.
   i. The proposal was made for other arguments: `other_arguments`.
   j. The proposal is `expires_s` old or older on the clock: `expired`.
   k. Otherwise the call is confirmed: it is counted and forwarded, rewritten.

"Looks like" is the recorder's one definition, `vetlayer.record.fold`: case, white space,
punctuation other than the underscore, Unicode compatibility forms and invisible characters
all fold away. Every value read from a message is judged by its exact type, never as an
instance of a subclass.

A refusal is answered when the message has a readable id (`vetlayer.record.id_kind`) and a
`method` that is a str; otherwise the line is dropped and counted in `Guard.dropped`. The
answer to a refusal and to a held call is a JSON-RPC response with the request's id and a tool
result: one text block and `isError` true, because nothing was done, and because a client that
checks a successful result against the tool's output schema skips that check for an error
result. The text of a refusal is one fixed entry of `REFUSALS`; it says what to do next and
never repeats anything the client sent.

Tokens
======

A token comes from `secrets.token_urlsafe(32)` unless the caller passes its own factory. It
lives in memory only, in the held answer and in the guard, and is never in a repr, an exception
or a refusal. A presented value is compared with every outstanding token with
`hmac.compare_digest`. The memory of spent tokens holds their SHA-256 digests, never the
tokens, at most 256, oldest out; a token that left it, was pushed out while outstanding, or
was never issued is `unknown_token`.

The binding
===========

A token is bound to the tool name and to the SHA-256 of the canonical JSON of the arguments
without the token parameter: `json.dumps(arguments, sort_keys=True, separators=(",", ":"),
ensure_ascii=True, allow_nan=False)`. `parse_message` has already refused repeated keys,
numbers JSON cannot say and lone surrogates, so the value is what a strict reader sees. The
order of keys is not part of the arguments. `1` and `1.0` are different arguments, and so are
`true` and `1`. Nothing else of the call is bound: not its id, not `_meta`, not any other key
of `params` or of the message.

The forwarded line
==================

A confirmed call is forwarded as the client's own parsed message with two changes inside
`params.arguments`: the token parameter is removed; and when the config names an idempotency
parameter for the tool and the arguments have no key of that name, that key is added last with
the first 32 hex characters of the SHA-256 of the token (UTF-8). A value the client sent for it
is left alone; it is an argument like any other and so part of the digest. Every other key of
the message and of `params` is kept, in the client's order, and `arguments` is present even
when it is then empty. The client's message is not changed; the rewritten one is made of new
dicts.

The bytes are `serialise(message)`: `json.dumps(message, ensure_ascii=True, separators=(",",
":"), allow_nan=False).encode("ascii") + b"\\n"`. One line of printable ASCII, keys in the order
held, no white space between tokens, every other character as a `\\uXXXX` escape. What the
upstream receives is made from the same parsed values the digest covers, so a number is written
as Python writes the parsed value (`1.10` arrives as `1.1`), and the line can be longer than
the one the client sent.

The held answer and the proposal
================================

The text of a held answer says, in this order: that nothing was done; the proposal; the token;
how many seconds it lasts; and what to do next (show the proposal to the user, then call the
same tool again with the same arguments and the token in the token parameter, which is named).
Every line of the proposal is indented, so no client text starts a line at the margin, where
the guard's own lines are.

See `proposal` for what a person is shown: client text is cut and cleaned first, what is left
out is stated, and no text is ever evaluated.

What the guard does not do
==========================

- It cannot make an agent ask its user. A client can confirm by itself; what the guard gives is
  two calls, a proposal to show, and a token that ties them.
- It guards names. A tool that is not on the list passes, whatever it does.
- It reads only `tools/call`. Every other method is relayed.
- It reads a line as `parse_message` does and takes a look-alike to be what `fold` says. An
  upstream that splits lines at other characters than CR and LF, or that matches names more
  loosely than `fold`, reads lines the guard did not.
- It does not check a config that came from a file; `GuardConfig` refuses only what would make
  the guard unsound.
"""

import hashlib
import hmac
import json
import math
import re
import secrets
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from vetlayer.record import AMBIGUOUS, BLANK, fold, id_kind, lookalike, parse_message

__all__ = [
    "CAUSES",
    "KINDS",
    "OVERSIZE",
    "REFUSALS",
    "Decision",
    "Guard",
    "GuardConfig",
    "is_template",
    "names_token_param",
    "proposal",
    "serialise",
]

KINDS = ("forward", "rewrite", "answer", "drop")
CAUSES = (
    "expired",
    "used",
    "unknown_token",
    "other_tool",
    "other_arguments",
    "lookalike",
    "unreadable",
    "cap",
    "token_param_taken",
    "internal",
)
REFUSALS: Mapping[str, str] = MappingProxyType(
    {
        "expired": (
            "Nothing was done. The confirmation token is too old and is now spent. "
            "Call the tool again without a token to get a new proposal."
        ),
        "used": (
            "Nothing was done. The confirmation token was already spent: a token works once, "
            "whether its call was run or refused. "
            "Call the tool again without a token to get a new proposal."
        ),
        "unknown_token": (
            "Nothing was done. VetLayer has no proposal for this confirmation token. "
            "Call the tool again without a token to get a proposal and its token."
        ),
        "other_tool": (
            "Nothing was done. The confirmation token was given for another tool and is now "
            "spent. Call this tool again without a token to get a proposal for it."
        ),
        "other_arguments": (
            "Nothing was done. The arguments are not the ones the confirmation token was given "
            "for, and the token is now spent. Call the tool again without a token to get a "
            "proposal for these arguments, then confirm with exactly the same arguments."
        ),
        "lookalike": (
            "Nothing was done. A key, the method or the tool name in this request looks like "
            "another one without being it. "
            "Send the request again with every key and name spelled exactly."
        ),
        "unreadable": (
            "Nothing was done. VetLayer could not read this request as one tool call. "
            "Send it again with params as an object, name as a string and arguments as an object."
        ),
        "cap": (
            "Nothing was done. This session has reached its limit of tool calls, so no more tool "
            "calls will run in it. Tell the user that the limit was reached."
        ),
        "token_param_taken": (
            "Nothing was done. This tool has a parameter of its own with the name VetLayer uses "
            "for the confirmation token, so its calls cannot be confirmed. Tell the user to "
            "choose another name for the token parameter in the guard settings."
        ),
        "internal": (
            "Nothing was done. VetLayer could not check this request because of a fault of its "
            "own. Tell the user, and do not count on a second try to work."
        ),
    }
)

MIN_EXPIRES_S = 30
MAX_EXPIRES_S = 3600
MAX_OUTSTANDING = 32
MAX_SPENT = 256
MAX_VALUE_CHARS = 200
MAX_PROPOSAL_CHARS = 4000
MAX_TEMPLATE_CHARS = 3000

_CALL = "tools/call"
_CALL_FOLDED = fold(_CALL)
_MESSAGE_KEYS = ("jsonrpc", "id", "method", "params")
_PARAMS_KEYS = ("name", "arguments")
_JSON_TYPES = (dict, list, str, int, float, bool, type(None))
_JSON_SCALARS = (str, int, float, bool, type(None))
_WORD = re.compile(r"[A-Za-z0-9_]{1,64}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,256}")


class _Marker:
    """The type of `OVERSIZE` and of the value that stands for a key that is not there."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name


OVERSIZE = _Marker("OVERSIZE")
_ABSENT = _Marker("ABSENT")


def _member(mapping: object, key: str) -> Any:
    """`mapping[key]` when `mapping` is exactly a dict that has the key, else `_ABSENT`."""
    if type(mapping) is dict and key in mapping:
        return mapping[key]
    return _ABSENT


def _readable_id(message: object) -> bool:
    """True when `message` is exactly a dict with an id that pairing accepts."""
    return id_kind(_member(message, "id")) is not None


def _scan(template: str) -> tuple[tuple[bool, str], ...]:
    """The parts of a template, in order: `(False, text)` and `(True, placeholder name)`.

    A placeholder is `{`, 1 to 64 of `[A-Za-z0-9_]`, `}`. Nothing else is syntax. A `{` that
    does not start a placeholder, or a `}` that does not end one, raises `ValueError`.
    """
    parts: list[tuple[bool, str]] = []
    text: list[str] = []
    index = 0
    while index < len(template):
        char = template[index]
        if char == "{":
            end = template.find("}", index)
            name = template[index + 1 : end] if end != -1 else ""
            if _WORD.fullmatch(name) is None:
                raise ValueError(_BAD_TEMPLATE)
            if text:
                parts.append((False, "".join(text)))
                text = []
            parts.append((True, name))
            index = end + 1
        elif char == "}":
            raise ValueError(_BAD_TEMPLATE)
        else:
            text.append(char)
            index += 1
    if text:
        parts.append((False, "".join(text)))
    return tuple(parts)


_BAD_TEMPLATE = "guard: a template may hold text and {name} placeholders and no other brace"


def _text_mapping(value: object, refusal: str) -> Mapping[str, str]:
    """A read-only copy of `value`, which must map exact strings to exact strings."""
    try:
        copied = dict(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        raise ValueError(refusal) from None
    if any(type(key) is not str or type(item) is not str for key, item in copied.items()):
        raise ValueError(refusal)
    return MappingProxyType(copied)


@dataclass(frozen=True)
class GuardConfig:
    """What a session's guard is set up with.

    `tools` are the guarded tool names, exact. `expires_s` is how long a token lasts, 30 to
    3600. `max_calls` is the most `tools/call` lines the session forwards, or None for no cap.
    `token_param` is the argument a confirming call carries its token in. `proposals` maps a
    tool to its template and `idempotency` maps a tool to the parameter that is filled when a
    confirmed call has none.

    The constructor checks nothing a file would need checked; it refuses, with a `ValueError`
    whose message is fixed, what would make the guard unsound: a value of the wrong type, a
    template with a brace outside a `{name}` placeholder, a `token_param` that is not 1 to 64
    of `[A-Za-z0-9_]`, an idempotency parameter that is the token parameter or looks like it,
    an `expires_s` outside 30..3600 and a `max_calls` below 1. The two mappings are copied and
    cannot be changed afterwards.
    """

    tools: frozenset[str]
    expires_s: int = 300
    max_calls: int | None = None
    token_param: str = "confirm_token"
    proposals: Mapping[str, str] = field(default_factory=dict)
    idempotency: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if type(self.tools) is not frozenset or any(type(name) is not str for name in self.tools):
            raise ValueError("guard: tools must be a frozenset of strings")
        if type(self.expires_s) is not int or not MIN_EXPIRES_S <= self.expires_s <= MAX_EXPIRES_S:
            raise ValueError("guard: expires_s must be an integer from 30 to 3600")
        if self.max_calls is not None and (type(self.max_calls) is not int or self.max_calls < 1):
            raise ValueError("guard: max_calls must be None or an integer from 1")
        if type(self.token_param) is not str or _WORD.fullmatch(self.token_param) is None:
            raise ValueError("guard: token_param must be 1 to 64 letters, digits or underscores")
        proposals = _text_mapping(
            self.proposals, "guard: proposals must map tool names to templates, all strings"
        )
        for template in proposals.values():
            _scan(template)
        idempotency = _text_mapping(
            self.idempotency,
            "guard: idempotency must map tool names to parameter names, all strings",
        )
        token_folded = fold(self.token_param)
        if any(fold(name) == token_folded for name in idempotency.values()):
            raise ValueError(
                "guard: an idempotency parameter must not be the token parameter or look like it"
            )
        object.__setattr__(self, "proposals", proposals)
        object.__setattr__(self, "idempotency", idempotency)


_BOX = "\ufffd"
_REPLACED_NOTE = "Characters that cannot be shown were replaced with " + _BOX + "."
_NOT_GIVEN = "[not given]"


def _clean(text: str, keep: str = "") -> str:
    """`text` with every character a person cannot be shown safely replaced by U+FFFD: those
    whose Unicode category starts with `C` (controls, format characters such as directional
    overrides and zero-width characters, surrogates, private use, unassigned) and the line and
    paragraph separators. Characters in `keep` are left alone."""
    out: list[str] = []
    for char in text:
        category = unicodedata.category(char)
        unshowable = category[0] == "C" or category in ("Zl", "Zp")
        out.append(_BOX if unshowable and char not in keep else char)
    return "".join(out)


def _cut(text: str) -> tuple[str, str]:
    """The first MAX_VALUE_CHARS characters of `text`, and the fixed words that say how many
    were left out (empty when none were)."""
    if len(text) <= MAX_VALUE_CHARS:
        return text, ""
    return text[:MAX_VALUE_CHARS], _cut_note(len(text) - MAX_VALUE_CHARS)


def _cut_note(left_out: int) -> str:
    return " [cut; characters left out: " + str(left_out) + "]"


def _piece(text: str) -> tuple[str, bool]:
    """`text` as a proposal shows it, cut and then cleaned, and whether cleaning changed it."""
    head, note = _cut(text)
    cleaned = _clean(head)
    return cleaned + note, cleaned != head


def _json(value: object) -> str:
    """A value as compact JSON, keys sorted, characters outside ASCII as they are."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def proposal(config: GuardConfig, tool: str, arguments: dict[str, Any]) -> str:
    """What a person is shown for a held call of `tool` with `arguments`.

    Client text is shown to a person here, so it is cut and cleaned first. A value is rendered
    as compact JSON with sorted keys, cut at 200 characters with the number left out stated,
    and cleaned: every character whose Unicode category starts with `C`, and every line or
    paragraph separator, becomes U+FFFD. JSON has already escaped the ASCII controls, so a
    newline inside a value is the two characters of its escape. An argument name and the tool
    name are cut and cleaned the same way, without the JSON.

    Without a template for the tool: a first line with the tool name, then one line per
    top-level argument, `name: value`, in the client's order, or a line that says there are no
    arguments.

    With a template: the text of the template, each `{name}` replaced by the rendered value of
    the top-level argument `name`, or by fixed words when the call has none. The template's own
    text is cleaned too, line feeds aside, and the rendering is cut at 3,000 characters. Then
    one line names every top-level argument that is not shown above it. A rendered value is
    never read again as a template, and no text is ever given to `str.format`, to `%` or to
    any other evaluation.

    The whole proposal is at most 4,000 characters. A proposal that left anything out says so:
    a cut value or name says how many characters, the lines say how many arguments are not
    shown or not named, and a last line says that characters were replaced.
    """
    if type(arguments) is not dict or any(type(name) is not str for name in arguments):
        raise TypeError("arguments are a dict with string keys")
    template = config.proposals.get(tool)
    if template is None:
        return _listed(tool, arguments)
    return _templated(_scan(template), arguments)


def _tail(not_shown: int, replaced: bool) -> list[str]:
    """The closing lines of a proposal without a template."""
    lines = []
    if not_shown:
        lines.append("Arguments not shown: " + str(not_shown) + ".")
    if replaced:
        lines.append(_REPLACED_NOTE)
    return lines


def _listed(tool: str, arguments: dict[str, Any]) -> str:
    head, replaced = _piece(tool)
    lines = ["Tool: " + head]
    if not arguments:
        return "\n".join([*lines, "No arguments.", *_tail(0, replaced)])
    length = len(lines[0])
    for index, (name, value) in enumerate(arguments.items()):
        shown_name, in_name = _piece(name)
        shown_value, in_value = _piece(_json(value))
        line = shown_name + ": " + shown_value
        with_line = replaced or in_name or in_value
        closing = _tail(len(arguments) - index - 1, with_line)
        if length + 1 + len(line) + sum(1 + len(item) for item in closing) > MAX_PROPOSAL_CHARS:
            break
        lines.append(line)
        length += 1 + len(line)
        replaced = with_line
    return "\n".join([*lines, *_tail(len(arguments) - (len(lines) - 1), replaced)])


def _templated(parts: tuple[tuple[bool, str], ...], arguments: dict[str, Any]) -> str:
    # `shown` and `given` are the same text after and before cleaning, of equal length, so
    # comparing their kept parts says whether a replaced character is among what is shown.
    shown: list[str] = []
    given: list[str] = []
    length = 0
    ends: list[tuple[str, int]] = []
    for is_placeholder, text in parts:
        if not is_placeholder:
            shown.append(_clean(text, keep="\n"))
            given.append(text)
        elif text in arguments:
            head, note = _cut(_json(arguments[text]))
            shown.append(_clean(head) + note)
            given.append(head + note)
        else:
            shown.append(_NOT_GIVEN)
            given.append(_NOT_GIVEN)
        length += len(shown[-1])
        if is_placeholder and text in arguments:
            ends.append((text, length))
    kept = min(length, MAX_TEMPLATE_CHARS)
    body = "".join(shown)[:kept]
    replaced = body != "".join(given)[:kept]
    if length > kept:
        body += _cut_note(length - kept)
    whole = {name for name, end in ends if end <= kept}
    rest = [name for name in arguments if name not in whole]
    if not rest:
        return "\n".join([body, *([_REPLACED_NOTE] if replaced else [])])
    named: list[str] = []
    line = ""
    for index, name in enumerate(rest):
        piece, in_name = _piece(name)
        candidate = _not_shown_line([*named, piece], len(rest) - index - 1)
        note = 1 + len(_REPLACED_NOTE) if replaced or in_name else 0
        if len(body) + 1 + len(candidate) + note > MAX_PROPOSAL_CHARS:
            break
        named.append(piece)
        line = candidate
        replaced = replaced or in_name
    if len(named) < len(rest):
        line = _not_shown_line(named, len(rest) - len(named))
    return "\n".join([body, line, *([_REPLACED_NOTE] if replaced else [])])


def _not_shown_line(named: list[str], not_named: int) -> str:
    line = "Arguments not shown above: " + ", ".join(named) + "."
    if not_named:
        line += " More not named: " + str(not_named) + "."
    return line


@dataclass(frozen=True)
class Decision:
    """What to do with one client line.

    `kind` is one of `KINDS`: `forward` (send the upstream the bytes the client sent),
    `rewrite` (send it `message` instead), `answer` (write `message`, a JSON-RPC response, to
    the client and forward nothing) or `drop` (forward nothing, answer nothing).

    `guard` is None, `"held"`, `"confirmed"` or `"refused"`; `cause` is None or one of
    `CAUSES`; `tool` is the configured name of the guarded tool the call named exactly, else
    None, so it is never a string the client chose that is not a configured name.

    The repr leaves `message` out: the message of a held call carries its token.
    """

    kind: str
    message: dict[str, Any] | None = field(default=None, repr=False)
    guard: str | None = None
    cause: str | None = None
    tool: str | None = None


_FORWARD = Decision("forward")


def _result(request_id: object, text: str) -> dict[str, Any]:
    """A JSON-RPC response that carries a tool result with one text block and `isError` true.

    `isError` is true because nothing was done, and because a client that checks a successful
    result against the tool's output schema skips that check for an error result.
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {"content": [{"type": "text", "text": text}], "isError": True},
    }


def _held_text(shown: str, token: str, expires_s: int, token_param: str) -> str:
    """The text of a held answer: that nothing was done, the proposal, the token, the seconds
    it lasts and what to do next. Every line of the proposal is indented, so no client text
    starts a line at the margin, where the guard's own lines are."""
    return "\n".join(
        [
            "Nothing was done. VetLayer is holding this call until it is confirmed.",
            "",
            "Proposal:",
            *["  " + line for line in shown.split("\n")],
            "",
            "Confirmation token: " + token,
            "The token works once and lasts " + str(expires_s) + " seconds.",
            "",
            "Next: show the proposal to the user. If the user agrees, call the same tool again "
            'with the same arguments and add the token as the argument "' + token_param + '".',
        ]
    )


def _digest(arguments: dict[str, Any], token_param: str) -> bytes:
    """SHA-256 over the canonical JSON of the arguments without the token parameter: sorted
    keys, no spaces, ASCII, no value JSON cannot say. `1` and `1.0` are different arguments,
    and so are `true` and `1`."""
    bound = {key: value for key, value in arguments.items() if key != token_param}
    canonical = json.dumps(
        bound, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("ascii")).digest()


def serialise(message: dict[str, Any]) -> bytes:
    """The exact bytes of a rewritten call: one line of ASCII that ends in a line feed.

    It is `json.dumps(message, ensure_ascii=True, separators=(",", ":"), allow_nan=False)`
    encoded as ASCII, then `b"\\n"`: keys in the order the dict holds them, no white space,
    every character outside ASCII as a `\\uXXXX` escape. A number JSON cannot say raises
    `ValueError`.
    """
    text = json.dumps(message, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return text.encode("ascii") + b"\n"


def names_token_param(config: GuardConfig, property_name: object) -> bool:
    """True when a tool's own property is the token parameter or looks like it, so the tool
    cannot be guarded with that parameter. A name that is not exactly a str counts as one."""
    if type(property_name) is not str:
        return True
    return fold(property_name) == fold(config.token_param)


def is_template(text: object) -> bool:
    """True when `text` is exactly a str that `GuardConfig` takes as a template: text and
    `{name}` placeholders, a name being 1 to 64 of `[A-Za-z0-9_]`, and no other brace."""
    if type(text) is not str:
        return False
    try:
        _scan(text)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class _Entry:
    """One outstanding proposal: its token, what the token is bound to, and when it was made."""

    serial: int
    token: bytes = field(repr=False)
    tool: str
    digest: bytes
    issued: float


def _new_token() -> str:
    return secrets.token_urlsafe(32)


TOKEN_PARAM_SENTENCE = (
    "The confirmation token from the proposal for this call. Leave it out on the first call."
)
GUARDED_TOOL_SENTENCE = (
    "VetLayer guards this tool: a call without a confirmation token does nothing and returns a "
    "proposal to show the user and a token; calling again with the same arguments and that "
    "token runs it."
)
# Top-level keys of a tool's input schema beside which an added property can be invalid or
# mean nothing.
_UNSAFE_SCHEMA_KEYS = (
    "oneOf",
    "anyOf",
    "allOf",
    "not",
    "$ref",
    "if",
    "then",
    "else",
    "patternProperties",
    "propertyNames",
    "maxProperties",
    "unevaluatedProperties",
    "dependentSchemas",
)


class Guard:
    """One session's guard. `decide` is given every client line, in order, by one caller.

    `clock` returns seconds from a monotonic clock; the guard reads time no other way.
    `new_token` makes one token per held call.
    """

    def __init__(
        self,
        config: GuardConfig,
        clock: Callable[[], float],
        new_token: Callable[[], str] = _new_token,
    ) -> None:
        if type(config) is not GuardConfig:
            raise ValueError("guard: a Guard needs a GuardConfig")
        self._config = config
        self._clock = clock
        self._new_token = new_token
        self._guarded_folded = frozenset(fold(name) for name in config.tools)
        self._outstanding: dict[int, _Entry] = {}
        self._spent: dict[bytes, None] = {}
        self._taken: set[str] = set()
        self._serial = 0
        self._forwarded_calls = 0
        self._dropped = 0
        self._lists_extended = 0
        self._tools_left = 0
        self._lists_unreadable = 0

    def __repr__(self) -> str:
        return (
            f"Guard(outstanding={len(self._outstanding)}, spent={len(self._spent)}, "
            f"forwarded_calls={self._forwarded_calls}, dropped={self._dropped})"
        )

    @property
    def dropped(self) -> int:
        """How many lines were dropped: not forwarded and not answered."""
        return self._dropped

    @property
    def forwarded_calls(self) -> int:
        """How many `tools/call` lines were forwarded."""
        return self._forwarded_calls

    def mark_token_param_taken(self, tool: str) -> None:
        """Record that a guarded tool has a parameter of its own that is the token parameter
        or looks like it (`names_token_param`): every later call of the tool is refused,
        cause `token_param_taken`. A name that is not exactly a guarded one changes nothing."""
        if type(tool) is str and tool in self._config.tools:
            self._taken.add(tool)

    @property
    def lists_extended(self) -> int:
        """How many `tools/list` answers `tool_list_answer` gave a changed message for."""
        return self._lists_extended

    @property
    def tools_left(self) -> int:
        """How many entries of guarded tools `tool_list_answer` left as the server sent them."""
        return self._tools_left

    @property
    def lists_unreadable(self) -> int:
        """How many answers `tool_list_answer` could not read."""
        return self._lists_unreadable

    def tool_list_answer(self, message: object) -> dict[Any, Any] | None:
        """What the client is to get in place of the server's answer to a `tools/list`, or None
        when the answer is to be relayed as the server sent it. It never raises.

        The answer is read only when `message` is exactly a dict whose `result` is exactly a
        dict whose `tools` is exactly a list. Any other answer, and one this method fails on,
        cannot be read: it gives None and is counted in `lists_unreadable`.

        An element of `tools` is looked at when it is exactly a dict whose `name` is exactly a
        str and a guarded name; a name that only looks like a guarded one is not. For such an
        entry:

        - When `inputSchema` is exactly a dict whose `properties` is exactly a dict with a key
          that is the token parameter or looks like it (`names_token_param`), the tool is
          marked (`mark_token_param_taken`), and the entry is left as it is and counted in
          `tools_left`.
        - Otherwise the entry is left as it is and counted in `tools_left` unless `inputSchema`
          is exactly a dict, its `type` is exactly `"object"`, its `properties` is exactly a
          dict, it has none of the keys `oneOf`, `anyOf`, `allOf`, `not`, `$ref`, `if`, `then`,
          `else`, `patternProperties`, `propertyNames`, `maxProperties`,
          `unevaluatedProperties` and `dependentSchemas`, and `description` is absent or
          exactly a str. A tool whose entry is left is held all the same.
        - Otherwise the entry is extended: `properties` gets the token parameter, last, with
          the value `{"type": "string", "description": TOKEN_PARAM_SENTENCE}`, and
          `description` becomes the server's text, one space and `GUARDED_TOOL_SENTENCE`, or
          that sentence alone when the server gave no text. `required` is not touched.

        When no entry was extended the result is None. Otherwise it is the server's message
        with the extended entries in place of the server's, counted in `lists_extended`:
        every other key and value is the server's, in the server's order, and the message
        given is not changed, because what differs is made of new dicts and a new list. The
        result is one `serialise` can write.
        """
        try:
            result = _member(message, "result")
            tools = _member(result, "tools")
            if type(tools) is not list:
                self._lists_unreadable += 1
                return None
            left = 0
            extended = 0
            entries: list[object] = []
            for entry in tools:
                given, kept = self._tool_entry(entry)
                entries.append(given)
                left += kept
                if given is not entry:
                    extended += 1
            answer = None
            if extended:
                changed = {
                    key: (entries if key == "tools" else value) for key, value in result.items()
                }
                answer = {
                    key: (changed if key == "result" else value) for key, value in message.items()
                }
                serialise(answer)
        except Exception:
            self._lists_unreadable += 1
            return None
        self._tools_left += left
        if answer is not None:
            self._lists_extended += 1
        return answer

    def _tool_entry(self, entry: object) -> tuple[object, int]:
        """One element of `tools` as the client is to get it, and how many entries of guarded
        tools were left as they are in it: the element itself and 0 when it is not the entry of
        a guarded tool, the element itself and 1 when it is one that is left, a new dict and 0
        when it is one that is extended."""
        name = _member(entry, "name")
        if type(name) is not str or name not in self._config.tools:
            return entry, 0
        schema = _member(entry, "inputSchema")
        properties = _member(schema, "properties")
        if type(properties) is dict:
            for key in properties:
                if names_token_param(self._config, key):
                    self.mark_token_param_taken(name)
                    return entry, 1
        kind = _member(schema, "type")
        description = _member(entry, "description")
        if not (
            type(properties) is dict
            and type(kind) is str
            and kind == "object"
            and not any(key in schema for key in _UNSAFE_SCHEMA_KEYS)
            and (description is _ABSENT or type(description) is str)
        ):
            return entry, 1
        token_property = {"type": "string", "description": TOKEN_PARAM_SENTENCE}
        new_properties = {**properties, self._config.token_param: token_property}
        new_schema = {
            key: (new_properties if key == "properties" else value) for key, value in schema.items()
        }
        extended = {
            key: (new_schema if key == "inputSchema" else value) for key, value in entry.items()
        }
        if description is _ABSENT or description == "":
            extended["description"] = GUARDED_TOOL_SENTENCE
        else:
            extended["description"] = description + " " + GUARDED_TOOL_SENTENCE
        return extended, 0

    def decide_line(self, line: bytes, max_line: int) -> Decision:
        """The decision for one line of bytes: `OVERSIZE` when it is longer than `max_line`
        bytes, else what `parse_message` reads from it. It never raises."""
        try:
            if type(line) is not bytes:
                raise TypeError("a line is bytes")
            message = OVERSIZE if len(line) > max_line else parse_message(line)
        except Exception:
            return self._check_exception_refuses(None)
        return self.decide(message)

    def decide(self, message: object) -> Decision:
        """The decision for one client line, given as `parse_message` returned it (a parsed
        value, `AMBIGUOUS` or `BLANK`) or as `OVERSIZE`. It never raises."""
        try:
            return self._decide(message)
        except Exception:
            return self._check_exception_refuses(message)

    def _decide(self, message: object) -> Decision:
        if not self._check_ambiguous_line(message):
            return self._drop("unreadable")
        if type(message) is list:
            if not self._check_batch(message):
                return self._drop("unreadable")
            return _FORWARD
        if type(message) is not dict:
            return _FORWARD
        if not self._check_lookalike_message_key(message):
            return self._refuse("lookalike", message)
        method = _member(message, "method")
        if not self._check_lookalike_method(method):
            return self._refuse("lookalike", message)
        if not (type(method) is str and method == _CALL):
            return _FORWARD
        params = _member(message, "params")
        if not self._check_params_exact(params):
            return self._refuse("unreadable", message)
        if not self._check_lookalike_params_key(params):
            return self._refuse("lookalike", message)
        if not self._check_name_exact(params):
            return self._refuse("unreadable", message)
        if not self._check_arguments_exact(params):
            return self._refuse("unreadable", message)
        name = _member(params, "name")
        if not self._check_lookalike_name(name):
            return self._refuse("lookalike", message)
        if type(name) is str and name in self._config.tools:
            return self._guarded(message, params, name)
        if not self._check_cap():
            return self._refuse("cap", message)
        self._forwarded_calls += 1
        return _FORWARD

    def _guarded(self, message: dict[Any, Any], params: Any, tool: str) -> Decision:
        """Row 9: a call that names a guarded tool exactly."""
        token_param = self._config.token_param
        arguments = _member(params, "arguments")
        if type(arguments) is not dict:
            arguments = {}
        value = _member(arguments, token_param)
        entry = self._find(value)
        if not self._check_single_use(entry):
            return self._refuse("used", message, tool)
        if not self._check_lookalike_token_key(arguments):
            return self._refuse("lookalike", message, tool)
        if not self._check_readable_id(message):
            return self._refuse("unreadable", message, tool)
        if not self._check_cap():
            return self._refuse("cap", message, tool)
        if not self._check_token_param_free(tool):
            return self._refuse("token_param_taken", message, tool)
        if not self._check_token_present(value):
            return self._hold(message, tool, arguments)
        if not self._check_token_known(value, entry):
            return self._refuse(self._unknown_or_used(value), message, tool)
        if not self._check_tool_bound(entry, tool):
            return self._refuse("other_tool", message, tool)
        if not self._check_arguments_bound(entry, arguments):
            return self._refuse("other_arguments", message, tool)
        if not self._check_expiry(entry):
            return self._refuse("expired", message, tool)
        rewritten = self._rewritten(message, params, arguments, value, tool)
        serialise(rewritten)
        self._forwarded_calls += 1
        return Decision("rewrite", rewritten, "confirmed", None, tool)

    def _rewritten(
        self,
        message: dict[Any, Any],
        params: dict[Any, Any],
        arguments: dict[str, Any],
        token: str,
        tool: str,
    ) -> dict[Any, Any]:
        """The confirmed call as the upstream gets it: the client's message, in new dicts,
        with the token parameter taken out of the arguments and, when the tool has an
        idempotency parameter the call does not carry, that parameter added last with the
        first 32 hex characters of the SHA-256 of the token."""
        forwarded = {
            key: value for key, value in arguments.items() if key != self._config.token_param
        }
        fill = self._config.idempotency.get(tool)
        if fill is not None and fill not in forwarded:
            forwarded[fill] = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
        new_params = {
            key: (forwarded if key == "arguments" else value) for key, value in params.items()
        }
        return {key: (new_params if key == "params" else value) for key, value in message.items()}

    def _hold(self, message: dict[Any, Any], tool: str, arguments: dict[str, Any]) -> Decision:
        """Make a proposal for the call and answer the client with it and its token."""
        digest = _digest(arguments, self._config.token_param)
        issued = self._now()
        token = self._issue()
        shown = proposal(self._config, tool, arguments)
        text = _held_text(shown, token, self._config.expires_s, self._config.token_param)
        answer = _result(_member(message, "id"), text)
        self._serial += 1
        self._outstanding[self._serial] = _Entry(
            self._serial, token.encode("ascii"), tool, digest, issued
        )
        while len(self._outstanding) > MAX_OUTSTANDING:
            del self._outstanding[next(iter(self._outstanding))]
        return Decision("answer", answer, "held", None, tool)

    def _now(self) -> float:
        """The clock, which must give a finite number."""
        now = self._clock()
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError("the clock gave no finite number")
        return now

    def _issue(self) -> str:
        """A new token: 1 to 256 of `[A-Za-z0-9_-]`, not outstanding and not known as spent."""
        token = self._new_token()
        if type(token) is not str or _TOKEN.fullmatch(token) is None:
            raise ValueError("the token factory gave no usable token")
        spent = hashlib.sha256(token.encode("ascii")).digest() in self._spent
        if spent or self._find(token) is not None:
            raise ValueError("the token factory repeated a token")
        return token

    def _find(self, value: object) -> _Entry | None:
        """The outstanding proposal whose token `value` is, else None. Only an exact str can
        be a token; it is compared with every outstanding token, each in constant time."""
        if type(value) is not str:
            return None
        presented = value.encode("utf-8", "surrogatepass")
        found = None
        for entry in self._outstanding.values():
            if hmac.compare_digest(entry.token, presented):
                found = entry
        return found

    def _unknown_or_used(self, value: object) -> str:
        """The cause for a presented value that names no outstanding proposal."""
        if type(value) is str:
            presented = value.encode("utf-8", "surrogatepass")
            if hashlib.sha256(presented).digest() in self._spent:
                return "used"
        return "unknown_token"

    # The checks. Each returns True for a line it lets pass, but for the first, which returns
    # the refusal a failure of the guard itself gets.

    def _check_exception_refuses(self, message: object) -> Decision:
        """The decision when the guard itself failed: the `internal` refusal, never a forward.

        Reading the id of a hostile message can fail too; the line is then dropped.
        """
        try:
            return self._refuse("internal", message)
        except Exception:
            self._dropped += 1
            return Decision("drop", None, "refused", "internal")

    def _check_ambiguous_line(self, message: object) -> bool:
        """The line is one a strict reader read: `BLANK`, or a value of a type JSON has.

        `AMBIGUOUS` and `OVERSIZE` are not, and neither is a subclass of a JSON type, which no
        parser produces.
        """
        if message is AMBIGUOUS or message is OVERSIZE:
            return False
        return message is BLANK or type(message) in _JSON_TYPES

    def _check_batch(self, batch: list[Any]) -> bool:
        """No element of the batch, at any depth of nested lists, is or may be a call: none is
        a dict with a look-alike of a top-level key or with a `method` that is or looks like
        `tools/call`, and none is a value of a type JSON does not have. A list that is met
        twice, as one that holds itself is, is not what a parser produces either."""
        stack = [batch]
        seen = {id(batch)}
        while stack:
            for item in stack.pop():
                if type(item) is list:
                    if id(item) in seen:
                        return False
                    seen.add(id(item))
                    stack.append(item)
                elif type(item) is dict:
                    if lookalike(item, _MESSAGE_KEYS):
                        return False
                    method = _member(item, "method")
                    if type(method) is str and fold(method) == _CALL_FOLDED:
                        return False
                    if method is not _ABSENT and type(method) not in _JSON_TYPES:
                        return False
                elif type(item) not in _JSON_SCALARS:
                    return False
        return True

    def _check_lookalike_message_key(self, message: dict[Any, Any]) -> bool:
        """No top-level key looks like `jsonrpc`, `id`, `method` or `params` without being it."""
        return not lookalike(message, _MESSAGE_KEYS)

    def _check_lookalike_method(self, method: object) -> bool:
        """The method does not look like `tools/call` without being it. A method of a type
        JSON does not have is taken for a look-alike."""
        if method is _ABSENT:
            return True
        if type(method) is str:
            return method == _CALL or fold(method) != _CALL_FOLDED
        return type(method) in _JSON_TYPES

    def _check_params_exact(self, params: object) -> bool:
        """`params` is there and is exactly a dict."""
        return type(params) is dict

    def _check_lookalike_params_key(self, params: object) -> bool:
        """No key of `params` looks like `name` or `arguments` without being it."""
        return type(params) is not dict or not lookalike(params, _PARAMS_KEYS)

    def _check_name_exact(self, params: object) -> bool:
        """`params` has a `name` that is exactly a str."""
        return type(params) is not dict or type(_member(params, "name")) is str

    def _check_arguments_exact(self, params: object) -> bool:
        """`arguments` is absent from `params` or is exactly a dict."""
        arguments = _member(params, "arguments")
        return arguments is _ABSENT or type(arguments) is dict

    def _check_lookalike_name(self, name: object) -> bool:
        """The name does not look like a guarded name without being it."""
        if type(name) is not str or name in self._config.tools:
            return True
        return fold(name) not in self._guarded_folded

    def _check_cap(self) -> bool:
        """The session has forwarded fewer `tools/call` lines than its cap, or has no cap."""
        cap = self._config.max_calls
        return cap is None or self._forwarded_calls < cap

    def _check_single_use(self, entry: _Entry | None) -> bool:
        """A proposal whose token was presented is spent now, before anything else about the
        call is decided: it leaves the outstanding ones, and the SHA-256 of its token joins
        the memory of spent tokens (at most MAX_SPENT, oldest out). True when the proposal was
        outstanding until now, or when no proposal was named."""
        if entry is None:
            return True
        removed = self._outstanding.pop(entry.serial, None)
        self._spent[hashlib.sha256(entry.token).digest()] = None
        while len(self._spent) > MAX_SPENT:
            del self._spent[next(iter(self._spent))]
        return removed is entry

    def _check_lookalike_token_key(self, arguments: dict[Any, Any]) -> bool:
        """No argument of a guarded call looks like the token parameter without being it."""
        return not lookalike(arguments, (self._config.token_param,))

    def _check_readable_id(self, message: object) -> bool:
        """A guarded call has an id that can be read, so it can be answered and paired."""
        return _readable_id(message)

    def _check_token_param_free(self, tool: str) -> bool:
        """The tool was not marked as having the token parameter among its own."""
        return tool not in self._taken

    def _check_token_present(self, value: object) -> bool:
        """The call carries the token parameter, whatever its value."""
        return value is not _ABSENT

    def _check_token_known(self, value: object, entry: _Entry | None) -> bool:
        """A presented value is the token of a proposal that was outstanding."""
        return value is _ABSENT or entry is not None

    def _check_tool_bound(self, entry: _Entry | None, tool: str) -> bool:
        """The proposal the token names was made for this tool."""
        return entry is None or entry.tool == tool

    def _check_arguments_bound(self, entry: _Entry | None, arguments: dict[str, Any]) -> bool:
        """The proposal the token names was made for these arguments, the token aside."""
        if entry is None:
            return True
        return hmac.compare_digest(entry.digest, _digest(arguments, self._config.token_param))

    def _check_expiry(self, entry: _Entry | None) -> bool:
        """The proposal the token names is younger than `expires_s` on the clock. A clock that
        ran backwards confirms nothing."""
        if entry is None:
            return True
        return 0 <= self._now() - entry.issued < self._config.expires_s

    # Refusing

    def _refuse(self, cause: str, message: object, tool: str | None = None) -> Decision:
        """The refusal for `cause`: answered when the message has a readable id and a `method`
        that is a str, else dropped."""
        if _readable_id(message) and type(_member(message, "method")) is str:
            answer = _result(_member(message, "id"), REFUSALS[cause])
            return Decision("answer", answer, "refused", cause, tool)
        return self._drop(cause, tool)

    def _drop(self, cause: str, tool: str | None = None) -> Decision:
        self._dropped += 1
        return Decision("drop", None, "refused", cause, tool)
