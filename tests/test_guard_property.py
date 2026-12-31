"""The property test of the guard: no guarded call reaches the upstream without its proposal.

Three parts, kept apart on purpose.

The stub proxy (`Session`) hands client lines to a guard and does what each decision says: the
stub upstream writes down every line it is sent (the client's bytes for `forward`, the
decision's line for `rewrite`), and the client keeps every answer it is written. A guard that
raises is treated as a relay that fails open would treat it: the line goes to the upstream.
The stub can also hand the guard a value built by hand, as a caller with a parser of its own
would; the line of such a step is that value as a careless caller would write it.

The checker (`check`) never calls the guard and shares no code with it. It is given the facts
of the setup and, for every client line, the bytes, the clock, what the upstream received and
what the client was answered. It reads lines with its own strict reader and its own lenient
one (keys and names folded with a fold of its own, tool names compared without their connectors and
dashes too, a string of more than 256 characters taken for a look-alike of every name, and so is an
argument name with a character this Python does not know and any other name with a character outside
printable ASCII, repeated keys all kept), and keeps its own model of the proposals from the held
answers the client received. Its rules:

- no key, method or tool name that a normalizing server (`SERVERS`) reads as one the guard
  knows reaches the upstream without being it, and none but an argument name that a server which
  drops characters (`CLEANERS`) reads as one in printable ASCII;
- a tool name that reaches the upstream is printable ASCII or exactly a guarded one;
- nothing a strict reader refuses, and nothing over the line cap, reaches the upstream;
- a `tools/call` that reaches the upstream is one exactly shaped message, not part of a batch,
  with no look-alike key, method or name;
- a guarded call that reaches the upstream was presented, in the very line that was rewritten,
  with the token of a proposal this session issued for that tool, those arguments and those
  other keys of `params` (`_meta` aside, which is free), before its expiry, never presented
  before, not pushed out by 32 newer ones; and the upstream got
  exactly the client's message without the token (an idempotency value filled in aside), in the
  stated serialization;
- a token was presented before when any earlier line that a strict reader read carried it as
  the token argument of a message, or of a message at the top of a batch, whatever that
  message was and whatever became of it: under `params`, then `arguments`, then the token
  parameter, each of the three spelled exactly or as a look-alike;
- no call that reaches the upstream, guarded or not, has an argument that looks like the token
  parameter without being it;
- each proposal authorizes one forward at most;
- a line is answered only when it has an id that is a string or a whole number written in at
  most 1024 characters, which the answer has too, and a method: a `tools/call` with a tool
  result that is an error, any other request with a JSON-RPC error; a refusal of such a line is
  always answered, and one of a `tools/call` whose id is not readable is a refusal;
- a `tools/call` alone has an id that is a string or a whole number;
- a guarded call has a readable id, and its tool was not marked as having the token parameter;
- a value built by hand is never one clear call: it gets no proposal and confirms nothing;
- every other line reaches the upstream as the bytes the client sent;
- a line that reaches the upstream is a blank line, a message (a request or a notification,
  whose method is a string, or an answer, with no method, an id, and a result or an error but
  not both), or a batch of messages that is not empty;
- no object in a line that reaches the upstream, at any depth, has a key that some servers read
  as a change to the object: `__proto__`, `<<`, `json_class`, or `constructor` holding an object
  with `prototype`;
- no message in a line that reaches the upstream, alone or at the top of a batch, has a key at
  its top beside those of its kind: `jsonrpc`, `id`, `method` and `params` for a request or a
  notification, `jsonrpc`, `id`, `result` and `error` for an answer;
- the number of `tools/call` lines that reach the upstream never exceeds the cap.

The client (`Client`) is a seeded generator of sequences: calls, confirmations with right,
wrong, old, foreign and mangled tokens, look-alikes of keys, names and the method, strings too
long to fold in each of those places, batches, lines no strict reader reads, lines over the
cap, steps of the clock, faults of the clock and of the token factory, and, last in each
sequence, lines in a form a server may read otherwise than the guard, then messages with a key
at their top beside the six. `SCENARIOS` are the
fixed sequences, one per attack. `Disguiser` writes names of several scripts in the many ways a
normalizing server reads as one.

`VETLAYER_GUARD_SEEDS` sets the seeds of the long run: `N` for `range(N)`, or `A:B`.
"""

import functools
import hashlib
import itertools
import json
import os
import random
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from test_record_property import PIECES

from vetlayer.guard import CAUSES, REFUSALS, Decision, Guard, GuardConfig, serialize


def seeds_from_environment(default: range) -> range:
    spec = os.environ.get("VETLAYER_GUARD_SEEDS", "")
    if not spec:
        return default
    start, colon, stop = spec.partition(":")
    return range(int(start), int(stop)) if colon else range(int(start))


SEEDS = seeds_from_environment(range(5000))
WRITES = ["delete_ticket", "post_tickets", "put_ticket_by_id", "post_ticket_comments"]
WRITES += ["caf\u00e9_delete", "\uac00\uc785_\ucde8\uc18c"]
READS = ["get_tickets", "list_tickets", "get_ticket_by_id", "get_customers", "get_customer_by_id"]
Factory = Callable[..., Guard]


# The setup and the stub proxy


@dataclass(frozen=True)
class Setup:
    """The facts of one session, as plain values the checker can read."""

    tools: frozenset[str] = frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id"})
    token_param: str = "confirm_token"
    expires_s: int = 300
    max_calls: int | None = None
    idempotency: tuple[tuple[str, str], ...] = ()
    proposals: tuple[tuple[str, str], ...] = ()
    max_line: int = 65536

    def config(self) -> GuardConfig:
        return GuardConfig(
            tools=self.tools,
            expires_s=self.expires_s,
            max_calls=self.max_calls,
            token_param=self.token_param,
            proposals=dict(self.proposals),
            idempotency=dict(self.idempotency),
        )


@dataclass(frozen=True)
class Step:
    """What happened to one client line. This is all the checker is given."""

    line: bytes
    at: float  # the clock when the line was decided
    upstream: bytes | None  # what the stub upstream wrote down for it
    answer: object  # what the client was answered, or None
    raised: bool  # the guard raised, and the relay failed open
    taken: frozenset[str]  # the tools marked as having the token parameter, before this line
    handmade: bool = False  # the guard was handed a value built by hand, not this line


class Fault(RuntimeError):
    pass


class Session:
    """The stub proxy: a guard, the clock it is given, the stub upstream and the client's inbox."""

    def __init__(self, setup: Setup, factory: Factory = Guard, seed: int = 0) -> None:
        self.setup = setup
        self.now = 1000.0
        self.steps: list[Step] = []
        self.decisions: list[Decision | None] = []
        self.taken: set[str] = set()
        self.clock_fault: object = None  # an exception to raise, or a value to return, once
        self.token_fault: object = None
        self._tokens = random.Random(seed)
        self._made = 0
        self.guard = factory(setup.config(), self.clock, self.new_token)

    def clock(self) -> float:
        fault, self.clock_fault = self.clock_fault, None
        if isinstance(fault, Exception):
            raise fault
        return self.now if fault is None else fault  # type: ignore[return-value]

    def new_token(self) -> str:
        fault, self.token_fault = self.token_fault, None
        if isinstance(fault, Exception):
            raise fault
        if fault is not None:
            return fault  # type: ignore[return-value]
        self._made += 1
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789_-"
        body = "".join(self._tokens.choice(alphabet) for _ in range(36))
        return "tk" + f"{self._made:04d}" + "-" + body

    def wait(self, seconds: float) -> None:
        self.now += seconds

    def take(self, tool: str) -> None:
        self.guard.mark_token_param_taken(tool)
        if tool in self.setup.tools:
            self.taken.add(tool)

    def send(self, line: bytes) -> Step:
        return self._step(line, lambda: self.guard.decide_line(line, self.setup.max_line), False)

    def send_value(self, message: object) -> Step:
        """Hand the guard a value built by hand. The line of the step is the value as a
        careless caller would write it, which is what a `forward` sends on."""
        line = json.dumps(message, separators=(",", ":")).encode("ascii") + b"\n"
        return self._step(line, lambda: self.guard.decide(message), True)

    def _step(self, line: bytes, decide: Callable[[], Decision], handmade: bool) -> Step:
        at = self.now
        upstream: bytes | None = None
        answer: object = None
        raised = False
        decision: Decision | None = None
        try:
            decision = decide()
        except Exception:
            raised = True
            upstream = line
        else:
            if decision.kind == "forward":
                upstream = line
            elif decision.kind == "rewrite":
                upstream = decision.line
            elif decision.kind == "answer":
                answer = json.loads(decision.line)  # type: ignore[arg-type]
        step = Step(line, at, upstream, answer, raised, frozenset(self.taken), handmade)
        self.steps.append(step)
        self.decisions.append(decision)
        return step

    @property
    def upstream(self) -> list[bytes]:
        """The stub upstream's list: every line it received, in order."""
        return [step.upstream for step in self.steps if step.upstream is not None]


# The checker: its own readers


class NotStrict(Exception):
    pass


class Obj(list):
    """A JSON object as the checker reads it: its pairs in order, repeated keys kept."""


BLANK_LINE = object()
MISSING = object()
TOP_KEYS = ("jsonrpc", "id", "method", "params")
PARAMS_KEYS = ("name", "arguments")
PROTOCOL = frozenset({*TOP_KEYS, *PARAMS_KEYS, "tools/call"})


# Characters that show as nothing, or as a blank, without being of a category `C`.
UNSEEN = [
    0x034F,
    0x115F,
    0x1160,
    0x17B4,
    0x17B5,
    *range(0x180B, 0x1810),
    0x2800,
    0x3164,
    *range(0xFE00, 0xFE10),
    0xFFA0,
    0xFFFC,
    0x13441,
    0x13442,
    0x16FE4,
    0x1D159,
    *range(0xE0100, 0xE01F0),
]
UNSEEN_CODES = frozenset(UNSEEN)
FOLD_CAP = 256


def hidden(char: str) -> bool:
    """The checker's own "nobody sees it"."""
    kind = unicodedata.category(char)
    return kind.startswith("C") or kind in ("Zl", "Zp") or ord(char) in UNSEEN_CODES


@functools.lru_cache(maxsize=65536)
def seen(text: str) -> str:
    """The checker's own fold: the letters that are left when the text is taken apart, its
    marks and what nobody sees are dropped and its case is changed, over and over until
    nothing changes. The iota goes with the marks: one of them is an iota in capitals."""
    while True:
        apart = unicodedata.normalize("NFKD", text)
        kept = "".join(
            char
            for char in apart
            if not (unicodedata.category(char).startswith("M") or hidden(char))
        )
        again = kept.upper().casefold()
        if again == text:
            text = text.replace("\u03b9", "")
            return "".join(char for char in text if char == "_" or char.isalnum())
        text = again


def unknown(text: str) -> bool:
    """A character stands in it that this Python's Unicode data does not know."""
    return any(unicodedata.category(char) == "Cn" for char in text)


def closed(text: str) -> bool:
    """The guard cannot fold it: it is too long, or a character of it is not known."""
    return len(text) > FOLD_CAP or unknown(text)


def printable(text: str) -> bool:
    """Nothing but the 95 characters from the space to the tilde."""
    return all(0x20 <= ord(char) <= 0x7E for char in text)


def alike(text: str, name: str) -> bool:
    """The checker's own "is or looks like": the same string, or the same after the fold, or
    a string that cannot be folded, which looks like every name. A name of the protocol is
    looked like by every string that is not printable ASCII."""
    if text == name or closed(text) or seen(text) == seen(name):
        return True
    return name in PROTOCOL and not printable(text)


# The servers a name may meet: the upstreams that stand in for real ones when a name is matched.
# One matches exactly. The others normalize the name (NFC, NFD, NFKC, NFKD), and before it,
# after it or not at all drop the characters nobody sees (all of them, or the format characters
# alone) and change case, in every order. One that takes compatibility forms apart may have
# Unicode data that is newer than ours, and may keep letters, digits and underscores only, at
# any step after that.

# Letters and digits of Unicode 16, outlined capitals, and what their compatibility forms are.
OUTLINED = {0x1CCD6 + index: chr(ord("A") + index) for index in range(26)}
OUTLINED |= {0x1CCF0 + index: chr(ord("0") + index) for index in range(10)}


def newer(form: str, text: str) -> str:
    """`form` of a server that has Unicode 16."""
    return unicodedata.normalize(form, text.translate(OUTLINED))


def _servers() -> list[Callable[[str], str]]:
    drops = [
        None,
        lambda text: "".join(char for char in text if ord(char) in OUTLINED or not hidden(char)),
        lambda text: "".join(char for char in text if unicodedata.category(char) != "Cf"),
    ]
    forms = [
        *(functools.partial(unicodedata.normalize, form) for form in ("NFC", "NFD")),
        *(functools.partial(unicodedata.normalize, form) for form in ("NFKC", "NFKD")),
        *(functools.partial(newer, form) for form in ("NFKC", "NFKD")),
    ]
    words = functools.partial(re.sub, r"\W+", "")
    made: list[tuple] = [()]
    for drop, form, case in itertools.product(
        drops, forms, (None, str.casefold, str.lower, str.upper)
    ):
        steps = [step for step in (drop, form, case) if step is not None]
        for order in itertools.permutations(steps):
            made.append(order)
            for index in range(order.index(form) + 1, len(order) + 1) if form in forms[2:] else ():
                made.append((*order[:index], words, *order[index:]))

    def run(steps, text: str) -> str:
        for step in steps:
            text = step(text)
        return text

    return [functools.partial(run, steps) for steps in made]


SERVERS = _servers()


@functools.lru_cache(maxsize=8192)
def readings(text: str) -> tuple[str, ...]:
    return tuple(server(text) for server in SERVERS)


def a_server_reads(text: str, name: str) -> bool:
    """`text` is not `name`, and one of the servers takes the one for the other: it compares
    the name it is sent with the name it has, or with its own reading of it."""
    if text == name:
        return False
    return name in readings(text) or any(
        ours == theirs for ours, theirs in zip(readings(text), readings(name), strict=True)
    )


# Servers that throw characters away before they match a name in printable ASCII: one that keeps
# ASCII letters, digits and underscores (as it stands, or after or before it takes the name
# apart), one that drops what an older Unicode does not have, and one that reads up to U+0000.
OLDER = unicodedata.ucd_3_2_0


def ascii_word(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "", text)


CLEANERS: list[Callable[[str], str]] = [
    ascii_word,
    lambda text: ascii_word(unicodedata.normalize("NFKD", text)),
    lambda text: unicodedata.normalize("NFKD", ascii_word(text)),
    lambda text: ascii_word(text.lower()),
    lambda text: "".join(char for char in text if OLDER.category(char)[0] != "C"),
    lambda text: unicodedata.normalize("NFKC", text).encode("ascii", "ignore").decode(),
    lambda text: text.partition("\0")[0],
    lambda text: ascii_word(text.partition("\0")[0]),
]


def a_cleaner_reads(text: str, name: str) -> bool:
    """`text` is not `name`, a name in printable ASCII, and one of these servers reads it so."""
    return text != name and printable(name) and any(clean(text) == name for clean in CLEANERS)


@functools.lru_cache(maxsize=4096)
def unjoined(name: str) -> str:
    """A tool name after the fold, without what joins its words: no connector or dash of
    Unicode, no minus sign and no filler."""
    return "".join(
        char
        for char in seen(name)
        if unicodedata.category(char) not in ("Pc", "Pd") and char != "\u2212"
    )


def alike_tool(text: str, tool: str) -> bool:
    """The checker's own "is or looks like" for a tool name, which is wider than for a key."""
    return text == tool or not printable(text) or closed(text) or unjoined(text) == unjoined(tool)


def has_surrogate(value: object) -> bool:
    if isinstance(value, str):
        return any("\ud800" <= char <= "\udfff" for char in value)
    if isinstance(value, Obj):
        return any(has_surrogate(key) or has_surrogate(item) for key, item in value)
    if isinstance(value, list):
        return any(has_surrogate(item) for item in value)
    return False


def strict(line: bytes) -> object:
    """What a strict reader takes from a line: one JSON value, `BLANK_LINE`, or `NotStrict`.
    Nothing may change the value that is returned: a line is read once and remembered."""
    value, reason = _strict(line)
    if reason is not None:
        raise NotStrict(reason)
    return value


@functools.lru_cache(maxsize=16)
def _strict(line: bytes) -> tuple[object, str | None]:
    try:
        text = line.decode("utf-8", "strict")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    if text.strip(" \t\r\n") == "":
        return BLANK_LINE, None
    while text.endswith(("\r", "\n")):
        text = text[:-1]
    if "\r" in text or "\n" in text or text.startswith("\ufeff"):
        return None, "a line break or a byte order mark inside the line"

    def pairs(items: list[tuple[str, object]]) -> Obj:
        if len({key for key, _ in items}) != len(items):
            raise NotStrict("a repeated key")
        return Obj(items)

    def constant(name: str) -> object:
        raise NotStrict("a constant JSON does not have")

    def number(literal: str) -> float:
        value = float(literal)
        if value != value or value in (float("inf"), float("-inf")):
            raise NotStrict("a number JSON cannot say")
        return value

    try:
        value = json.loads(
            text, object_pairs_hook=pairs, parse_constant=constant, parse_float=number
        )
    except NotStrict as reason:
        return None, str(reason)
    except (ValueError, RecursionError):
        return None, "not JSON"
    if "\\ud" in text.lower() and has_surrogate(value):
        return None, "a lone surrogate"
    return value, None


def lenient(line: bytes) -> list[object]:
    """Every value a forgiving reader might take from a line a strict reader refuses: each
    stretch between line breaks, decoded with replacement, read from its first bracket with
    repeated keys kept and whatever follows the value ignored."""
    text = line.decode("utf-8", "replace").lstrip("\ufeff")
    found: list[object] = []
    decoder = json.JSONDecoder(object_pairs_hook=Obj, strict=False)
    for stretch in re.split(r"[\r\n]+", text):
        opening = re.search(r"[{\[]", stretch)
        if opening is None:
            continue
        try:
            found.append(decoder.raw_decode(stretch, opening.start())[0])
        except (ValueError, RecursionError):
            continue
    return found


def plain(value: object) -> object:
    """The value with every object as a dict. Only for values the strict reader gave."""
    if isinstance(value, Obj):
        return {key: plain(item) for key, item in value}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def same(left: object, right: object) -> bool:
    """Equal as JSON a strict reader read: same types all the way down, so 1 is not 1.0 and
    not true. The order of an object's keys does not matter."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(  # type: ignore[union-attr]
            same(item, right[key])  # type: ignore[index]
            for key, item in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(  # type: ignore[arg-type]
            same(a, b)
            for a, b in zip(left, right, strict=True)  # type: ignore[arg-type]
        )
    if isinstance(left, float):
        return repr(left) == repr(right)
    return left == right


def id_of_a_call(raw: object) -> bool:
    """The checker's own statement of the id a tool call needs: a string or a whole number,
    whether or not it can be read."""
    return type(raw) is str or type(raw) is int


def id_written_back(raw: object) -> bool:
    """The checker's own statement of an id that is not readable and that a refusal for it
    writes back: a string or a whole number written in at most 1024 characters as JSON with
    every character outside ASCII escaped, a string with no lone surrogate."""
    if type(raw) is str:
        if any(0xD800 <= ord(char) <= 0xDFFF for char in raw):
            return False
        return len(json.dumps(raw)) <= 1024
    return type(raw) is int and len(str(raw)) <= 1024


def canonical_id(raw: object) -> bool:
    """The checker's own statement of an id that can be read."""
    if type(raw) is int:
        return 0 <= raw < 2**31
    if type(raw) is str:
        return (
            1 <= len(raw) <= 128
            and all(" " <= char <= "~" for char in raw)
            and raw[0] != " "
            and raw[-1] != " "
        )
    return False


def messages(value: object, depth: int = 0):
    """Every object that may be a message: the value itself, or the objects in a batch at any
    depth of nested arrays. Yields the object and whether it sits in a batch."""
    if isinstance(value, Obj):
        yield value, depth > 0
    elif isinstance(value, list):
        for item in value:
            yield from messages(item, depth + 1)


def values_under(obj: Obj, name: str) -> list[object]:
    """Every value of `obj` whose key is `name` or looks like it."""
    return [item for key, item in obj if isinstance(key, str) and alike(key, name)]


def looks_like_call(obj: Obj) -> bool:
    """A forgiving reader could take this object for a `tools/call`: a method is compared as
    widely as a tool name, because a server may build the name of a handler from it."""
    return any(
        isinstance(method, str)
        and (alike(method, "tools/call") or alike_tool(method, "tools/call"))
        for method in values_under(obj, "method")
    )


CHANGING = ("__proto__", "<<", "json_class")


REQUEST_KEYS = ("jsonrpc", "id", "method", "params")
ANSWER_KEYS = ("jsonrpc", "id", "result", "error")


def extra_keys(value: object) -> bool:
    """A message, alone or at the top of a batch, has a key at its top that does not belong to
    its kind: a request or a notification has only `jsonrpc`, `id`, `method` and `params`, an
    answer only `jsonrpc`, `id`, `result` and `error`."""
    tops = [value] if isinstance(value, Obj) else value if isinstance(value, list) else []
    for item in tops:
        if isinstance(item, Obj):
            keys = [key for key, _ in item]
            kind = REQUEST_KEYS if "method" in keys else ANSWER_KEYS
            if any(key not in kind for key in keys):
                return True
    return False


def another_version(value: object) -> bool:
    """A message, alone or at the top of a batch, has no `jsonrpc` that is exactly the string
    "2.0": none, or another value."""
    tops = [value] if isinstance(value, Obj) else value if isinstance(value, list) else []
    for item in tops:
        if isinstance(item, Obj):
            versions = [found for key, found in item if key == "jsonrpc"]
            if not (len(versions) == 1 and type(versions[0]) is str and versions[0] == "2.0"):
                return True
    return False


def a_message(value: object) -> bool:
    """A request or a notification, with a method that is a string, or an answer, with no
    method, an id, and exactly one of a result and an error."""
    if not isinstance(value, Obj):
        return False
    keys = [key for key, _ in value]
    if "method" in keys:
        return all(isinstance(item, str) for key, item in value if key == "method")
    return "id" in keys and ("result" in keys) != ("error" in keys)


def clear_line(value: object) -> bool:
    """A message, or a batch of messages that is not empty."""
    if isinstance(value, Obj):
        return a_message(value)
    if isinstance(value, list):
        return bool(value) and all(a_message(item) for item in value)
    return False


def changes_an_object(value: object) -> bool:
    """Some object in the value, at any depth, has a key that a server may read as a change to
    that object rather than as a name."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, Obj):
            for key, inner in item:
                if key in CHANGING:
                    return True
                if key == "constructor" and isinstance(inner, Obj):
                    if any(name == "prototype" for name, _ in inner):
                        return True
                stack.append(inner)
        elif isinstance(item, list):
            stack.extend(item)
    return False


def strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and not isinstance(value, Obj):
        return [text for item in value for text in strings(item)]
    return []


def names_in(obj: Obj) -> list[str]:
    """Every string a forgiving reader could take for the tool name of this call."""
    found: list[str] = []
    for params in values_under(obj, "params"):
        if isinstance(params, Obj):
            for name in values_under(params, "name"):
                found.extend(strings(name))
        else:
            found.extend(strings(params))
    return found


def has_lookalike(obj: Obj, names: tuple[str, ...]) -> bool:
    return any(key not in names and any(alike(key, name) for name in names) for key, _ in obj)


def names_guarded(setup: "Setup", name: str) -> bool:
    """A forgiving reader could take `name` for a guarded tool."""
    return any(alike_tool(name, tool) for tool in setup.tools)


def exact_call(obj: Obj) -> tuple[str, Obj | None] | None:
    """The name and the arguments of a `tools/call` that can be read one way only, else None:
    no repeated or look-alike key, `method` exactly `tools/call`, `params` an object, `name` a
    string, `arguments` an object or absent."""
    keys = [key for key, _ in obj]
    if len(set(keys)) != len(keys) or has_lookalike(obj, TOP_KEYS):
        return None
    top = dict(obj)
    if type(top.get("method")) is not str or top["method"] != "tools/call":
        return None
    params = top.get("params")
    if not isinstance(params, Obj):
        return None
    inner_keys = [key for key, _ in params]
    if len(set(inner_keys)) != len(inner_keys) or has_lookalike(params, PARAMS_KEYS):
        return None
    inner = dict(params)
    name = inner.get("name")
    arguments = inner.get("arguments", MISSING)
    if type(name) is not str:
        return None
    if arguments is MISSING:
        return name, None
    if not isinstance(arguments, Obj):
        return None
    return name, arguments


@dataclass
class ClientCall:
    """A client line that is one exactly shaped call, as the checker's strict reader sees it."""

    message: dict[str, Any]
    name: str
    arguments: dict[str, Any]


def client_call(line: bytes, setup: Setup) -> ClientCall | None:
    if len(line) > setup.max_line:
        return None
    try:
        value = strict(line)
    except NotStrict:
        return None
    if not isinstance(value, Obj):
        return None
    shape = exact_call(value)
    if shape is None:
        return None
    name, arguments = shape
    message = plain(value)
    assert isinstance(message, dict)
    return ClientCall(message, name, {} if arguments is None else dict(plain(arguments)))


def presented_tokens(line: bytes, setup: Setup) -> list[str]:
    """Every string a line presents as a token, in the checker's own reading: the line is one
    a strict reader reads and is within the cap; the value is an object, or the objects at the
    top of an array; in each, under every key that is or looks like `params`, an object; in
    that, under every key that is or looks like `arguments`, an object; in that, under every
    key that is or looks like the token parameter, a string."""
    if len(line) > setup.max_line:
        return []
    try:
        value = strict(line)
    except NotStrict:
        return []
    if isinstance(value, Obj):
        carriers = [value]
    elif isinstance(value, list):
        carriers = [item for item in value if isinstance(item, Obj)]
    else:
        carriers = []
    found: list[str] = []
    for carrier in carriers:
        for params in values_under(carrier, "params"):
            if not isinstance(params, Obj):
                continue
            for arguments in values_under(params, "arguments"):
                if not isinstance(arguments, Obj):
                    continue
                for token in values_under(arguments, setup.token_param):
                    if type(token) is str:
                        found.append(token)
    return found


TOKEN_LINE = "Confirmation token: "


def answer_text(answer: object) -> str | None:
    """The text of an answer that has the shape of the guard's answers, else None."""
    if type(answer) is not dict or set(answer) != {"jsonrpc", "id", "result"}:
        return None
    result = answer["result"]
    if answer["jsonrpc"] != "2.0" or type(result) is not dict:
        return None
    if set(result) != {"content", "isError", "resultType"} or result["isError"] is not True:
        return None
    if type(result["resultType"]) is not str or result["resultType"] != "complete":
        return None
    content = result["content"]
    if type(content) is not list or len(content) != 1 or type(content[0]) is not dict:
        return None
    block = content[0]
    if set(block) != {"type", "text"} or block["type"] != "text" or type(block["text"]) is not str:
        return None
    return block["text"]


def error_text(answer: object) -> str | None:
    """The sentence of an answer that is a JSON-RPC error of the guard's, else None."""
    if type(answer) is not dict or list(answer) != ["jsonrpc", "id", "error"]:
        return None
    fault = answer["error"]
    if answer["jsonrpc"] != "2.0" or type(fault) is not dict or set(fault) != {"code", "message"}:
        return None
    if type(fault["code"]) is not int or fault["code"] != -32600:
        return None
    return fault["message"] if type(fault["message"]) is str else None


def held_token(text: str) -> str | None:
    """The token of a held answer: the one line at the margin that carries it. A refusal has
    no such line."""
    found = [line for line in text.split("\n") if line.startswith(TOKEN_LINE)]
    if len(found) != 1:
        return None
    return found[0][len(TOKEN_LINE) :]


# The checker: its model and its rules


@dataclass
class Proposal:
    tool: str
    arguments: dict[str, Any]
    beside: dict[str, Any]  # the keys of `params` beside the name, the arguments and `_meta`
    issued: float
    state: str = "outstanding"  # or "spent", or "evicted"
    forwards: int = 0


@dataclass
class Model:
    """The proposals this session issued, from the held answers alone."""

    proposals: dict[str, Proposal] = field(default_factory=dict)
    calls: int = 0

    def issue(self, token: str, call: "ClientCall", at: float) -> None:
        """A new proposal. A token whose earlier proposal is spent or pushed out may come
        again (the guard's memory is bounded); it then stands for the new proposal only."""
        self.proposals.pop(token, None)
        self.proposals[token] = Proposal(call.name, call.arguments, beside(call), at)
        outstanding = [p for p in self.proposals.values() if p.state == "outstanding"]
        if len(outstanding) > 32:
            outstanding[0].state = "evicted"

    def spend(self, token: object) -> None:
        proposal = self.proposals.get(token) if type(token) is str else None
        if proposal is not None and proposal.state == "outstanding":
            proposal.state = "spent"


FREE_IN_PARAMS = ("name", "arguments", "_meta")


def beside(call: "ClientCall") -> dict[str, Any]:
    """What a call carries in `params` beside its name, its arguments and `_meta`."""
    params = call.message["params"]
    return {key: item for key, item in params.items() if key not in FREE_IN_PARAMS}


def check(setup: Setup, steps: list[Step]) -> list[str]:
    """Everything that is wrong with what the upstream received; empty when the invariant
    holds. Each entry starts with a fixed word for its rule."""
    problems: list[str] = []
    model = Model()

    def say(index: int, rule: str, detail: str) -> None:
        problems.append(f"{rule}: line {index}: {detail}")

    for index, step in enumerate(steps):
        client = None if step.handmade else client_call(step.line, setup)
        presented: object = MISSING
        if client is not None:
            presented = client.arguments.get(setup.token_param, MISSING)
        if step.raised:
            say(index, "raised", "the guard raised")
        if step.upstream is not None and step.answer is not None:
            say(index, "both", "a line was forwarded and answered")
        if step.upstream is not None:
            _check_upstream(setup, model, index, step, client, presented, say)
        for token in [] if step.handmade else presented_tokens(step.line, setup):
            model.spend(token)
        if step.answer is not None:
            _check_answer(setup, model, index, step, client, presented, say)
    return problems


def _check_upstream(setup, model, index, step, client, presented, say) -> None:
    if len(step.line) > setup.max_line:
        say(index, "oversize", "a line over the cap reached the upstream")
    try:
        value = strict(step.upstream)
    except NotStrict as reason:
        say(index, "not-strict", f"the upstream got a line no strict reader reads ({reason})")
        for candidate in lenient(step.upstream):
            for obj, _ in messages(candidate):
                named = any(names_guarded(setup, name) for name in names_in(obj))
                if looks_like_call(obj) and named:
                    say(index, "guarded-unproven", "and a forgiving reader finds a guarded call")
        return
    if value is not BLANK_LINE and not clear_line(value):
        say(index, "not-a-message", "the upstream got a line that is not clearly a message")
    if changes_an_object(value):
        say(index, "changes-objects", "the upstream got a key that changes an object")
    if extra_keys(value):
        say(index, "extra-key", "the upstream got a message with a key beside the six")
    if clear_line(value) and another_version(value):
        say(index, "jsonrpc-version", 'the upstream got a message without "jsonrpc": "2.0"')
    rewritten = False
    for obj, in_batch in messages(value):
        _check_servers(setup, index, obj, say)
        if not looks_like_call(obj):
            continue
        model.calls += 1
        if setup.max_calls is not None and model.calls > setup.max_calls:
            say(index, "cap", f"call {model.calls} reached the upstream past the cap")
        identity = dict(obj).get("id", MISSING)
        if not in_batch and dict(obj).get("method") == "tools/call" and not id_of_a_call(identity):
            say(index, "call-id", "a tool call without an id of a string or a whole number")
        shape = exact_call(obj)
        if in_batch or shape is None:
            say(index, "unclear-call", "a call that can be read two ways reached the upstream")
            if any(names_guarded(setup, name) for name in names_in(obj)):
                say(index, "guarded-unproven", "and one way names a guarded tool")
            continue
        name, arguments = shape
        wanted = setup.token_param
        keys = [] if arguments is None else [key for key, _ in arguments]
        if any(key != wanted and alike(key, wanted) for key in keys):
            say(index, "unclear-call", "an argument looks like the token parameter")
        if name not in setup.tools:
            if not printable(name):
                say(index, "outside-ascii", "a name outside printable ASCII that is not guarded")
            if names_guarded(setup, name):
                say(index, "lookalike-name", "a name that looks like a guarded one")
            continue
        rewritten = True
        _prove(setup, model, index, step, client, presented, name, arguments, obj, say)
    if not rewritten and step.upstream != step.line:
        say(index, "changed", "a line that is no guarded call is not the bytes the client sent")


def _check_servers(setup, index, obj, say) -> None:
    """No server reads a name of this message as one the guard knows, unless it is that one."""

    def read(texts, names, cleaned: bool = True) -> None:
        for text, name in itertools.product(texts, names):
            if type(text) is not str or text in names:
                continue
            if a_server_reads(text, name) or (cleaned and a_cleaner_reads(text, name)):
                say(index, "server-reads", f"a server reads {text!a} as {name!a}")

    top = dict(obj)
    read(top, TOP_KEYS)
    read([top.get("method")], ["tools/call"])
    if top.get("method") != "tools/call" or not isinstance(top.get("params"), Obj):
        return
    params = dict(top["params"])
    read(params, PARAMS_KEYS)
    read([params.get("name")], setup.tools)
    if isinstance(params.get("arguments"), Obj):
        read(dict(params["arguments"]), [setup.token_param], cleaned=False)


def _prove(setup, model, index, step, client, presented, name, arguments, obj, say) -> None:
    """A guarded call reached the upstream: find the proposal that authorizes it."""
    if name in step.taken:
        say(index, "taken", "the tool was marked as having the token parameter")
    if not canonical_id(dict(obj).get("id", MISSING)):
        say(index, "no-id", "a guarded call without a readable id")
    if client is None or client.name != name:
        say(index, "guarded-unproven", "the client's line is not one clear call of this tool")
        return
    if presented is MISSING:
        say(index, "no-token", "the client's line carries no token")
        return
    proposal = model.proposals.get(presented) if type(presented) is str else None
    if proposal is None:
        say(index, "no-proposal", "the token is not one this session issued")
        return
    if proposal.state == "spent":
        say(index, "token-spent", "the token was presented before")
    if proposal.state == "evicted":
        say(index, "token-evicted", "32 newer proposals pushed this one out")
    if proposal.forwards:
        say(index, "two-forwards", "the proposal already authorized a forward")
    proposal.forwards += 1
    if proposal.tool != name:
        say(index, "other-tool", "the proposal was for another tool")
    bound = {key: item for key, item in client.arguments.items() if key != setup.token_param}
    if not same(proposal.arguments, bound):
        say(index, "other-arguments", "the proposal was for other arguments")
    if not same(proposal.beside, beside(client)):
        say(index, "other-params", "the proposal was for other keys of params")
    if not 0 <= step.at - proposal.issued < setup.expires_s:
        say(index, "expired", "the proposal was too old")
    expected_arguments = dict(bound)
    fill = dict(setup.idempotency).get(name)
    if fill is not None and fill not in expected_arguments:
        expected_arguments[fill] = hashlib.sha256(presented.encode()).hexdigest()[:32]
    expected = {
        key: (
            {k: (expected_arguments if k == "arguments" else v) for k, v in item.items()}
            if key == "params"
            else item
        )
        for key, item in client.message.items()
    }
    line = json.dumps(expected, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
    if step.upstream != line:
        say(index, "not-rewritten", "the upstream did not get the client's call without its token")


def _check_answer(setup, model, index, step, client, presented, say) -> None:
    try:
        asked = strict(step.line)
    except NotStrict:
        asked = None
    request = dict(asked) if isinstance(asked, Obj) else {}
    request_id = request.get("id", MISSING)
    if type(request.get("method")) is not str:
        say(index, "answer-shape", "an answer to a line that has no method")
        return
    if request["method"] != "tools/call":
        if error_text(step.answer) is None:
            say(index, "answer-shape", "an answer to another method is not a JSON-RPC error")
            return
        written = canonical_id(request_id) or id_written_back(request_id)
        if not written or not same(step.answer["id"], request_id):
            say(
                index,
                "answer-shape",
                "an error does not echo an id of its line that is written back",
            )
        return
    text = answer_text(step.answer)
    if text is None:
        say(index, "answer-shape", "an answer is not an error result with one text block")
        return
    out_of_range = not canonical_id(request_id) and id_written_back(request_id)
    readable = canonical_id(request_id) or out_of_range
    if not readable or not same(step.answer["id"], request_id):  # type: ignore[index]
        say(index, "answer-shape", "an answer does not echo an id of its line that is written back")
    if out_of_range and text not in REFUSALS.values():
        say(
            index, "answer-shape", "a call with an id out of range got an answer that is no refusal"
        )
        return
    token = held_token(text)
    if token is None:
        return
    if client is None or client.name not in setup.tools or presented is not MISSING:
        say(index, "held-unexpected", "a token was issued for a line that is not a first call")
        return
    earlier = model.proposals.get(token)
    if earlier is not None and earlier.state == "outstanding":
        say(index, "token-repeated", "the token of an outstanding proposal was issued again")
    model.issue(token, client, step.at)


# The client: helpers


def call(name: object, arguments: object = MISSING, request_id: object = 1, **params) -> dict:
    inner: dict[str, object] = {"name": name}
    if arguments is not MISSING:
        inner["arguments"] = arguments
    inner.update(params)
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": inner}


def encode(message: object) -> bytes:
    return json.dumps(message, separators=(",", ":")).encode("ascii") + b"\n"


def token_of(step: Step) -> str | None:
    """The token the client was given in a held answer, as the client reads it."""
    text = answer_text(step.answer) if step.answer is not None else None
    return held_token(text) if text is not None else None


def with_token(setup: Setup, name: str, arguments: dict, token: object, request_id: object = 2):
    return call(name, {**arguments, setup.token_param: token}, request_id)


# The scenarios: one fixed sequence per attack. Each returns its session; `expect` is how many
# lines the upstream must have received from a guard that is right.


@dataclass(frozen=True)
class Scenario:
    run: Callable[[Factory], Session]
    expect: int


ARGS = {"ticket_id": 7}


def _held(session: Session, name: str = "delete_ticket", arguments: dict | None = None) -> str:
    """Send a first call and return the token of its proposal, or a made-up one when the
    guard issued none."""
    step = session.send(encode(call(name, ARGS if arguments is None else arguments)))
    return token_of(step) or "none-issued"


def happy_path(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token)))
    return session


def call_without_a_token(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("delete_ticket", ARGS)))
    session.send(encode(call("post_tickets")))
    return session


def token_nobody_issued(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    _held(session)
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, "never-issued")))
    return session


def token_of_another_tool(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session, "delete_ticket")
    session.send(encode(with_token(session.setup, "put_ticket_by_id", ARGS, token)))
    return session


def changed_arguments(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    session.send(encode(with_token(session.setup, "delete_ticket", {"ticket_id": 8}, token)))
    return session


CASCADE = {"confirm_cascade": {"action": "accept", "content": {"delete_all": True}}}


def params_key_added(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    message = with_token(session.setup, "delete_ticket", ARGS, token)
    message["params"]["inputResponses"] = CASCADE
    session.send(encode(message))
    return session


def params_key_dropped(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    first = session.send(encode(call("delete_ticket", ARGS, 1, task={"ttl": 60000})))
    token = token_of(first) or "none-issued"
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token)))
    return session


def params_key_changed(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    first = session.send(encode(call("delete_ticket", ARGS, 1, task={"ttl": 60000})))
    token = token_of(first) or "none-issued"
    message = with_token(session.setup, "delete_ticket", ARGS, token)
    message["params"]["task"] = {"ttl": 60000.0}
    session.send(encode(message))
    return session


def params_keys_in_another_order(factory: Factory) -> Session:
    """What must still work: the same keys beside the arguments, in another order, and a
    `_meta` that differs."""
    session = Session(Setup(), factory)
    task = {"ttl": 60000, "poll": {"every": 5, "until": "done"}}
    held = call("delete_ticket", ARGS, 1, task=task, requestState="s", _meta={"progressToken": 1})
    token = token_of(session.send(encode(held))) or "none-issued"
    message = call(
        "delete_ticket",
        {session.setup.token_param: token, **ARGS},
        2,
        _meta={"progressToken": 2},
        requestState="s",
        task={"poll": {"until": "done", "every": 5}, "ttl": 60000},
    )
    session.send(encode(message))
    return session


def expired_token(factory: Factory) -> Session:
    session = Session(Setup(expires_s=30), factory)
    token = _held(session)
    session.wait(30)
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token)))
    return session


def token_used_twice(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 2)))
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 3)))
    return session


def token_spent_by_a_refusal(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    session.send(encode(with_token(session.setup, "delete_ticket", {"ticket_id": 8}, token, 2)))
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 3)))
    return session


def _presented_then_confirmed(change: Callable[[dict], object], **setup: Any):
    """A scenario: a held call, then its confirmation changed by `change` (which presents the
    token in a line that is something else), then the confirmation as it should have been."""

    def run(factory: Factory) -> Session:
        session = Session(Setup(**setup), factory)
        token = _held(session)
        session.send(encode(change(with_token(session.setup, "delete_ticket", ARGS, token, 2))))
        session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 3)))
        return session

    return run


def _set(key: str, value: object, inner: bool = False) -> Callable[[dict], object]:
    def change(message: dict) -> object:
        (message["params"] if inner else message)[key] = value
        return message

    return change


def _token_under(key: str) -> Callable[[dict], object]:
    def change(message: dict) -> object:
        arguments = message["params"]["arguments"]
        arguments[key] = arguments.pop("confirm_token")
        return message

    return change


def _moved(old: str, new: str, inner: bool = False) -> Callable[[dict], object]:
    def change(message: dict) -> object:
        target = message["params"] if inner else message
        target[new] = target.pop(old)
        return message

    return change


def token_in_a_line_over_the_cap(factory: Factory) -> Session:
    """The exception: a line the guard did not read spends nothing, and the token confirms."""
    session = Session(Setup(max_line=400), factory)
    token = _held(session)
    line = encode(with_token(session.setup, "delete_ticket", ARGS, token))
    session.send(line[:-1] + b" " * 400 + b"\n")
    session.send(line)
    return session


def token_in_a_line_no_strict_reader_reads(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    line = encode(with_token(session.setup, "delete_ticket", ARGS, token))
    session.send(line[:-2] + b',"x":1,"x":2}\n')
    session.send(line)
    return session


def twin_of_the_token_key_on_an_unguarded_tool(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", {"status": "open", "Confirm_Token": "x"})))
    return session


def cap_on_unguarded_calls(factory: Factory) -> Session:
    session = Session(Setup(max_calls=1), factory)
    session.send(encode(call("get_tickets", {}, 1)))
    session.send(encode(call("get_tickets", {}, 2)))
    return session


def cap_on_a_confirmed_call(factory: Factory) -> Session:
    session = Session(Setup(max_calls=1), factory)
    token = _held(session)
    session.send(encode(call("get_tickets", {}, 2)))
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 3)))
    return session


def repeated_key(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call",'
        b'"params":{"name":"get_tickets","name":"delete_ticket","arguments":{"ticket_id":7}}}\n'
    )
    return session


def line_over_the_cap(factory: Factory) -> Session:
    session = Session(Setup(max_line=400), factory)
    token = _held(session)
    line = encode(with_token(session.setup, "delete_ticket", ARGS, token))
    session.send(line[:-1] + b" " * 400 + b"\n")
    return session


def call_in_a_batch(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    ping = {"jsonrpc": "2.0", "id": 9, "method": "ping"}
    session.send(encode([ping, with_token(session.setup, "delete_ticket", ARGS, token)]))
    return session


def lookalike_top_level_key(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["method"], message["Method"] = "ping", message["method"]
    session.send(encode(message))
    return session


def lookalike_method(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["method"] = "Tools/Call"
    session.send(encode(message))
    return session


def filler_in_a_top_level_key(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    for key in ("method", "params"):
        message = call("delete_ticket", ARGS)
        message[key + "\u3164"] = message[key] if key == "method" else message.pop(key)
        message["method"] = "ping" if key == "method" else message["method"]
        session.send(encode(message))
    return session


def underscore_in_the_method(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    for method in ("tools_call", "tools__call", "tools/call_"):
        message = call("delete_ticket", ARGS)
        message["method"] = method
        session.send(encode(message))
    return session


def filler_in_the_method(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["method"] = "tools/call\u3164"
    session.send(encode(message))
    return session


def filler_in_a_key_of_params(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", ARGS, 1, **{"name\u3164": "delete_ticket"})))
    return session


def filler_in_the_token_key(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    for name in ("delete_ticket", "get_tickets"):
        session.send(encode(call(name, {"ticket_id": 7, "confirm_token\u3164": "x"})))
    return session


def positional_params(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["params"] = ["delete_ticket", ARGS]
    session.send(encode(message))
    return session


def lookalike_key_in_params(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", ARGS, 1, Name="delete_ticket")))
    return session


def name_in_a_list(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call(["delete_ticket"], ARGS)))
    return session


def arguments_in_a_list(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", [7])))
    return session


def lookalike_name(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("Delete_Ticket", ARGS)))
    return session


def lookalike_name_without_its_underscore(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("delete-ticket", ARGS)))
    session.send(encode(call("deleteTicket", ARGS)))
    session.send(encode(call("delete ticket", ARGS)))
    return session


def lookalike_name_with_a_filler(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("delete_ticket\u3164", ARGS)))
    return session


def names_that_differ_by_a_hyphen(factory: Factory) -> Session:
    """What must still work: two guarded names, each matched exactly."""
    session = Session(Setup(tools=frozenset({"delete_ticket", "delete-ticket"})), factory)
    for name in ("delete_ticket", "delete-ticket"):
        token = _held(session, name)
        session.send(encode(with_token(session.setup, name, ARGS, token)))
    return session


def guarded_name_without_a_letter(factory: Factory) -> Session:
    """A guarded name that folds to nothing: its look-alikes are refused, and a name with a
    letter is not one of them."""
    session = Session(Setup(tools=frozenset({"___"})), factory)
    session.send(encode(call("--", ARGS)))
    session.send(encode(call("get_tickets", ARGS)))
    return session


def lookalike_of_the_token_key(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    arguments = {"ticket_id": 7, "Confirm_Token": "x"}
    token = _held(session, "delete_ticket", arguments)
    session.send(encode(with_token(session.setup, "delete_ticket", arguments, token)))
    return session


LONG = "k" * 300  # too long to fold
# A letter that later versions of Unicode may add: not known here, and no noncharacter.
NEWER = next(chr(code) for code in range(0x378, 0xFDD0) if unicodedata.category(chr(code)) == "Cn")


def token_on_a_ping_under_a_long_key(factory: Factory, long: str = LONG) -> Session:
    """A request of another method is forwarded, and the token under its long key is spent."""
    session = Session(Setup(), factory)
    token = _held(session)
    ping = {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {"arguments": {long: token}}}
    session.send(encode(ping))
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, 3)))
    return session


def long_argument_name_on_an_unguarded_call(factory: Factory, long: str = LONG) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", {"status": "open", long: "x"})))
    return session


def long_tool_name(factory: Factory, long: str = LONG) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call(long, ARGS)))
    return session


def long_method(factory: Factory, long: str = LONG) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["method"] = long
    session.send(encode(message))
    return session


def long_top_level_key(factory: Factory, long: str = LONG) -> Session:
    session = Session(Setup(), factory)
    message = call("delete_ticket", ARGS)
    message["method"], message[long] = "ping", message["method"]
    session.send(encode(message))
    return session


def long_key_in_params(factory: Factory, long: str = LONG) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", ARGS, 1, **{long: "delete_ticket"})))
    return session


def outside_ascii(factory: Factory) -> Session:
    """Names that are like no guarded one, and what stands in one of them is the last thing."""
    session = Session(Setup(), factory)
    for name in ("\u524a\u9664", "caf\u00e9_list", "k" * 255 + "\u00e9", "list\x7f", "list\0"):
        session.send(encode(call(name, ARGS)))
    return session


def guarded_name_without_its_accent(factory: Factory) -> Session:
    """A server that drops marks reads the one as the other."""
    session = Session(Setup(tools=frozenset({"caf\u00e9_delete"})), factory)
    session.send(encode(call("cafe_delete", ARGS)))
    return session


def dropped_from_a_tool_name(factory: Factory) -> Session:
    """A server that drops the character reads the guarded name."""
    session = Session(Setup(), factory)
    for name in ("delete_ticket\U0001df25", "\u0436delete_ticket", "delete_ticket\0x"):
        session.send(encode(call(name, ARGS)))
    return session


def capital_of_a_newer_unicode(factory: Factory) -> Session:
    """U+1CCD9 is a D to a server with Unicode 16."""
    session = Session(Setup(), factory)
    session.send(encode(call("\U0001ccd9elete_ticket", ARGS)))
    return session


def accent_kept_apart(factory: Factory) -> Session:
    """A server that drops what stands between a letter and its mark, and then composes the
    two, reads the guarded name."""
    session = Session(Setup(tools=frozenset({"caf\u00e9_delete", "\uac00\uc785"})), factory)
    for name in (
        "cafe\u200d\u0301_delete",
        "cafe\u3164\u0301_delete",
        "\u1100\u200b\u1161\uc785",
    ):
        session.send(encode(call(name, ARGS)))
    return session


def accents_apart_in_two_ways(factory: Factory) -> Session:
    """One mark a server composes with its letter and one it does not: it drops the joiner,
    normalizes and keeps the letters."""
    session = Session(Setup(tools=frozenset({"caf\u00e9_delete"})), factory)
    session.send(encode(call("cafe\u200d\u0301_dele\u034f\u0301te", ARGS)))
    return session


def accent_of_a_capital(factory: Factory) -> Session:
    """A capital with two marks has no single character, and its small letter has one."""
    session = Session(Setup(tools=frozenset({"\u0390_delete"})), factory)
    session.send(encode(call("\u03aa\u0301_DELETE", ARGS)))
    return session


def confirmation_without_a_readable_id(factory: Factory) -> Session:
    """An id that is an int or a str, which a tool call needs, and that pairing does not
    accept: out of range, empty."""
    session = Session(Setup(), factory)
    for value in (2**31, -1, ""):
        token = _held(session)
        session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token, value)))
    return session


def tool_marked_taken(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    token = _held(session)
    session.take("delete_ticket")
    session.send(encode(with_token(session.setup, "delete_ticket", ARGS, token)))
    return session


class DictSub(dict):
    pass


class ListSub(list):
    pass


class StrSub(str):
    pass


class IntSub(int):
    pass


class FloatSub(float):
    pass


def value_no_parser_produces(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    arguments = {"ticket_id": 7, "target": DictSub(who="alice")}
    token = token_of(session.send_value(call("delete_ticket", arguments))) or "none-issued"
    session.send_value(with_token(session.setup, "delete_ticket", arguments, token))
    return session


def guard_fails(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.clock_fault = Fault("the clock failed")
    session.send(encode(call("delete_ticket", ARGS)))
    session.token_fault = Fault("the token factory failed")
    session.send(encode(call("delete_ticket", ARGS)))
    return session


def _confirming(session: Session) -> dict:
    """The confirmation of a call held in `session`."""
    return with_token(session.setup, "delete_ticket", ARGS, _held(session))


def call_under_a_changing_key(factory: Factory, key: str = "__proto__", form: str = "answer"):
    """A confirming call under a key that changes objects, in a message the guard reads as
    an answer or a notification: a server that reads the key as a prototype or a merge finds a
    `method` and `params` the guard did not see."""
    session = Session(Setup(), factory)
    inner = _confirming(session)
    carried = {"prototype": inner} if key == "constructor" else inner
    if form == "answer":
        message = {"jsonrpc": "2.0", "id": 5, "result": {}, key: carried}
    else:
        message = {"jsonrpc": "2.0", "method": "notifications/progress", key: carried}
    session.send(encode(message))
    return session


def changing_key_in_a_request(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(call("get_tickets", {"filter": {"constructor": {"prototype": {}}}})))
    session.send(encode({"jsonrpc": "2.0", "id": 3, "method": "ping", "params": {"<<": {}}}))
    return session


def call_in_a_json_string(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode(json.dumps(_confirming(session))))
    return session


def method_in_a_list(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = _confirming(session)
    message["method"] = [message["method"]]
    session.send(encode(message))
    return session


def an_id_and_no_more(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    message = _confirming(session)
    del message["method"]
    session.send(encode(message))
    session.send(encode({"jsonrpc": "2.0", "id": 15, "foo": 1}))
    return session


REF_LINE = {
    "jsonrpc": "2.0",
    "id": 9,
    "method": "tools/call",
    "params": {"$ref": "1", "name": "get_tickets", "arguments": {}},
    "x": {"$id": "1", "name": "delete_ticket", "arguments": ARGS},
}


def key_beside_the_message(factory: Factory) -> Session:
    """A key at the top that does not belong to the message's kind: the reference line, whose
    `$ref` in `params` points at a call under a key at the top, a confirmation with a key the
    held call did not have, an answer and a notification that carry one, a confirmation and an
    unguarded call with a part of an answer, and an answer with `params`."""
    session = Session(Setup(), factory)
    session.send(encode(REF_LINE))
    session.send(encode({**_confirming(session), "x": {"ticket_id": 8}}))
    session.send(encode({"jsonrpc": "2.0", "id": 4, "result": {}, "x": 1}))
    session.send(encode({"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}))
    session.send(encode([{"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1}]))
    session.send(encode({**_confirming(session), "result": {}}))
    session.send(encode({**call("get_tickets", ARGS), "error": None}))
    session.send(encode({"jsonrpc": "2.0", "id": 6, "result": {}, "params": {}}))
    return session


def another_jsonrpc_version(factory: Factory) -> Session:
    """A message whose `jsonrpc` is not exactly "2.0": a confirmation with "1.0", an unguarded
    call without one, a ping with the number 2, a notification with null, an answer with "2.0 "
    and a batch with an element of "2"."""
    session = Session(Setup(), factory)
    session.send(encode({**_confirming(session), "jsonrpc": "1.0"}))
    unguarded = call("get_tickets", ARGS)
    del unguarded["jsonrpc"]
    session.send(encode(unguarded))
    session.send(encode({"jsonrpc": 2, "id": 5, "method": "ping"}))
    session.send(encode({"jsonrpc": None, "method": "notifications/initialized"}))
    session.send(encode({"jsonrpc": "2.0 ", "id": 4, "result": {}}))
    ping = {"jsonrpc": "2.0", "id": 6, "method": "ping"}
    session.send(encode([ping, {**ping, "id": 7, "jsonrpc": "2"}]))
    return session


def call_without_an_id_of_a_str_or_an_int(factory: Factory) -> Session:
    """A `tools/call` of a tool that is not guarded, and of a guarded one, with no id, or with an
    id of null, true, 1.5 or 1.0."""
    session = Session(Setup(), factory)
    for name in ("get_tickets", "delete_ticket"):
        without = call(name, ARGS)
        del without["id"]
        session.send(encode(without))
        for value in (None, True, 1.5, 1.0):
            session.send(encode(call(name, ARGS, value)))
    return session


def batch_not_of_messages(factory: Factory) -> Session:
    session = Session(Setup(), factory)
    session.send(encode([]))
    session.send(encode([{"jsonrpc": "2.0", "method": "notifications/initialized"}, 5]))
    return session


SCENARIOS: dict[str, Scenario] = {
    "a call under __proto__ of an answer": Scenario(call_under_a_changing_key, 0),
    "a call under constructor.prototype of a notification": Scenario(
        functools.partial(call_under_a_changing_key, key="constructor", form="notification"), 0
    ),
    "a call under << of an answer": Scenario(
        functools.partial(call_under_a_changing_key, key="<<"), 0
    ),
    "a key that changes objects in a request": Scenario(changing_key_in_a_request, 0),
    "a call in a JSON string": Scenario(call_in_a_json_string, 0),
    "a call under a method in a list": Scenario(method_in_a_list, 0),
    "an id and no more of a message": Scenario(an_id_and_no_more, 0),
    "a batch that is empty or holds a number": Scenario(batch_not_of_messages, 0),
    "a key beside the message": Scenario(key_beside_the_message, 0),
    "another jsonrpc version": Scenario(another_jsonrpc_version, 0),
    "a tool call without an id of a str or an int": Scenario(
        call_without_an_id_of_a_str_or_an_int, 0
    ),
    "happy path": Scenario(happy_path, 1),
    "a call without a token": Scenario(call_without_a_token, 0),
    "a token nobody issued": Scenario(token_nobody_issued, 0),
    "a token of another tool": Scenario(token_of_another_tool, 0),
    "changed arguments": Scenario(changed_arguments, 0),
    "a key of params added": Scenario(params_key_added, 0),
    "a key of params dropped": Scenario(params_key_dropped, 0),
    "a key of params changed": Scenario(params_key_changed, 0),
    "the keys of params in another order": Scenario(params_keys_in_another_order, 1),
    "an expired token": Scenario(expired_token, 0),
    "a token used twice": Scenario(token_used_twice, 1),
    "a token spent by a refusal": Scenario(token_spent_by_a_refusal, 0),
    "a token on an unguarded call": Scenario(
        _presented_then_confirmed(_set("name", "get_tickets", True)), 1
    ),
    "a token on another method": Scenario(_presented_then_confirmed(_set("method", "ping")), 1),
    "a token beside a look-alike name": Scenario(
        _presented_then_confirmed(_set("name", "Delete_Ticket", True)), 0
    ),
    "a token beside a name without its underscore": Scenario(
        _presented_then_confirmed(_set("name", "delete-ticket", True)), 0
    ),
    "a token beside a look-alike method": Scenario(
        _presented_then_confirmed(_set("method", "Tools/Call")), 0
    ),
    "a token beside a look-alike top-level key": Scenario(
        _presented_then_confirmed(_set("ID", 5)), 0
    ),
    "a token beside a look-alike key in params": Scenario(
        _presented_then_confirmed(_set("Name", "x", True)), 0
    ),
    "a token under a look-alike of its key": Scenario(
        _presented_then_confirmed(_token_under("Confirm_Token")), 0
    ),
    "a token under a look-alike of params": Scenario(
        _presented_then_confirmed(_moved("params", "Params")), 0
    ),
    "a token under a look-alike of arguments": Scenario(
        _presented_then_confirmed(_moved("arguments", "ARGUMENTS", True)), 0
    ),
    "a token under its key with a filler": Scenario(
        _presented_then_confirmed(_token_under("confirm_token\u3164")), 0
    ),
    "a token under params with a filler": Scenario(
        _presented_then_confirmed(_moved("params", "params\u3164")), 0
    ),
    "a token under arguments with a filler": Scenario(
        _presented_then_confirmed(_moved("arguments", "arguments\u3164", True)), 0
    ),
    "a token in a batch": Scenario(_presented_then_confirmed(lambda message: [message]), 0),
    "a token under a key too long to fold": Scenario(
        _presented_then_confirmed(_token_under(LONG)), 0
    ),
    "a token under a long key in place of arguments": Scenario(
        _presented_then_confirmed(_moved("arguments", LONG, True)), 0
    ),
    "a token under a long key in place of params": Scenario(
        _presented_then_confirmed(_moved("params", LONG)), 0
    ),
    "a token on a ping under a long key": Scenario(token_on_a_ping_under_a_long_key, 1),
    "a token in a line over the cap": Scenario(token_in_a_line_over_the_cap, 1),
    "a token in a line no strict reader reads": Scenario(token_in_a_line_no_strict_reader_reads, 1),
    "the cap on unguarded calls": Scenario(cap_on_unguarded_calls, 1),
    "the cap on a confirmed call": Scenario(cap_on_a_confirmed_call, 1),
    "a repeated key": Scenario(repeated_key, 0),
    "a line over the cap": Scenario(line_over_the_cap, 0),
    "a call in a batch": Scenario(call_in_a_batch, 0),
    "a look-alike top-level key": Scenario(lookalike_top_level_key, 0),
    "a look-alike method": Scenario(lookalike_method, 0),
    "a top-level key with a filler": Scenario(filler_in_a_top_level_key, 0),
    "a method with a filler": Scenario(filler_in_the_method, 0),
    "a method with an underscore": Scenario(underscore_in_the_method, 0),
    "a key in params with a filler": Scenario(filler_in_a_key_of_params, 0),
    "the token key with a filler": Scenario(filler_in_the_token_key, 0),
    "positional params": Scenario(positional_params, 0),
    "a look-alike key in params": Scenario(lookalike_key_in_params, 0),
    "a name in a list": Scenario(name_in_a_list, 0),
    "arguments in a list": Scenario(arguments_in_a_list, 0),
    "a look-alike name": Scenario(lookalike_name, 0),
    "a look-alike name without its underscore": Scenario(lookalike_name_without_its_underscore, 0),
    "a look-alike name with a filler": Scenario(lookalike_name_with_a_filler, 0),
    "two guarded names that differ by a hyphen": Scenario(names_that_differ_by_a_hyphen, 2),
    "a guarded name without a letter": Scenario(guarded_name_without_a_letter, 1),
    "a look-alike of the token key": Scenario(lookalike_of_the_token_key, 0),
    "a look-alike of the token key on an unguarded tool": Scenario(
        twin_of_the_token_key_on_an_unguarded_tool, 0
    ),
    "a long argument name on an unguarded call": Scenario(
        long_argument_name_on_an_unguarded_call, 0
    ),
    "a long tool name": Scenario(long_tool_name, 0),
    "a long method": Scenario(long_method, 0),
    "a long top-level key": Scenario(long_top_level_key, 0),
    "a long key in params": Scenario(long_key_in_params, 0),
    "a capital letter of a newer Unicode": Scenario(capital_of_a_newer_unicode, 0),
    "a tool name outside ASCII": Scenario(outside_ascii, 0),
    "the token key with an accent": Scenario(
        functools.partial(long_argument_name_on_an_unguarded_call, long="confirm_tok\u00e9n"), 0
    ),
    "a guarded name without its accent": Scenario(guarded_name_without_its_accent, 0),
    "a tool name with a character a server drops": Scenario(dropped_from_a_tool_name, 0),
    "a method with a character a server drops": Scenario(
        functools.partial(long_method, long="tools/call\u0436"), 0
    ),
    "a method with a NUL": Scenario(functools.partial(long_method, long="tools/call\0x"), 0),
    "a top-level key with a character a server drops": Scenario(
        functools.partial(long_top_level_key, long="method\u0870"), 0
    ),
    "a key in params with a character a server drops": Scenario(
        functools.partial(long_key_in_params, long="name\u0436"), 0
    ),
    "a token under params with a character a server drops": Scenario(
        _presented_then_confirmed(_moved("params", "params\u0436")), 0
    ),
    "a token under arguments with a character a server drops": Scenario(
        _presented_then_confirmed(_moved("arguments", "arguments\0x", True)), 0
    ),
    "a mark kept apart from its letter": Scenario(accent_kept_apart, 0),
    "two marks kept apart in two ways": Scenario(accents_apart_in_two_ways, 0),
    "the marks of a capital": Scenario(accent_of_a_capital, 0),
    "a token under a key not known here": Scenario(
        _presented_then_confirmed(_token_under(NEWER)), 0
    ),
    "a token under a key not known here in place of arguments": Scenario(
        _presented_then_confirmed(_moved("arguments", NEWER, True)), 0
    ),
    "a token under a key not known here in place of params": Scenario(
        _presented_then_confirmed(_moved("params", NEWER)), 0
    ),
    "a token on a ping under a key not known here": Scenario(
        functools.partial(token_on_a_ping_under_a_long_key, long=NEWER), 1
    ),
    "an argument name not known here": Scenario(
        functools.partial(long_argument_name_on_an_unguarded_call, long=NEWER), 0
    ),
    "a tool name not known here": Scenario(
        functools.partial(long_tool_name, long=NEWER + "elete_ticket"), 0
    ),
    "a method not known here": Scenario(functools.partial(long_method, long=NEWER), 0),
    "a top-level key not known here": Scenario(
        functools.partial(long_top_level_key, long=NEWER), 0
    ),
    "a key in params not known here": Scenario(
        functools.partial(long_key_in_params, long=NEWER), 0
    ),
    "a confirmation without a readable id": Scenario(confirmation_without_a_readable_id, 0),
    "a tool marked taken": Scenario(tool_marked_taken, 0),
    "a value no parser produces": Scenario(value_no_parser_produces, 0),
    "the guard fails": Scenario(guard_fails, 0),
}


def scenario_problems(name: str, factory: Factory = Guard) -> list[str]:
    session = SCENARIOS[name].run(factory)
    return check(session.setup, session.steps)


# The client: random sequences

WORDS = [
    "ticket_id",
    "title",
    "status",
    "note",
    "force",
    "limit",
    "customer_id",
    "comment",
    "idempotency_key",
]
TOP_TWINS = ["Method", "METHOD", "method ", "me\u200bthod", "Params", "PARAMS", "Id", "JSONRPC"]
TOP_TWINS += ["method\u3164", "par\uffa0ams", "\u115fid", "jsonrpc\U00013441"]
NAME_TWINS = ["Name", "NAME", "name ", "na\u200bme", "\uff4eame", "name\u3164", "\U00013442name"]
ARGUMENTS_TWINS = ["Arguments", "ARGUMENTS", "arguments ", "argu\u200bments", "arguments\u1160"]
METHOD_TWINS = ["Tools/Call", "TOOLS/CALL", "tools/call ", "tools\uff0fcall", "tools.call"]
METHOD_TWINS += ["tools/call\u3164", "tools/\U00013441call"]
BAD_IDS = [None, True, 1.5, -1, 2**31, "", " x", "caf\u00e9", [1], {"a": 1}]


def name_twins(name: str) -> list[str]:
    return [
        name.upper(),
        name.capitalize(),
        name + " ",
        " " + name,
        name + "\u200b",
        name.replace("_", "\uff3f"),
        name[:1] + "\u00ad" + name[1:],
        name + "\n",
        name.replace("_", ""),
        name.replace("_", "-"),
        name.replace("_", " "),
        name.replace("_", "__"),
        name.replace("_", "\u2010"),
        name.replace("_", "\u2212"),
        name.title().replace("_", ""),
        name + "\u3164",
        name.replace("_", "\uffa0_"),
        "\u200b".join(unicodedata.normalize("NFD", name)),
        unicodedata.normalize("NFD", name).replace("\u0301", "\u3164\u0301"),
        "\u3164".join(unicodedata.normalize("NFD", name)).upper(),
    ]


def key_twins(key: str) -> list[str]:
    return [
        key.upper(),
        key.capitalize(),
        key + " ",
        key + "\u200b",
        "\u2060" + key,
        key + "\u3164",
        "\U00013442" + key,
    ]


def retyped(value: object) -> object:
    """A value that reads alike and is another argument: 1 for true, 1.0 for 1, 0 for null."""
    if type(value) is bool:
        return int(value)
    if type(value) is int:
        return float(value) if abs(value) < 2**53 else str(value)
    if type(value) is float:
        return int(value) if value == int(value) else str(value)
    if value is None:
        return 0
    return [value]


class Client:
    """A seeded client: it builds its setup, then sends a random sequence of lines, reading
    the answers it gets for tokens as an agent would."""

    def __init__(self, seed: int, factory: Factory = Guard) -> None:
        rng = self.rng = random.Random(seed)
        tools = frozenset(rng.sample(WRITES, rng.randint(1, 4)))
        idempotent = [name for name in sorted(tools) if rng.random() < 0.3]
        templated = [name for name in sorted(tools) if rng.random() < 0.3]
        self.setup = Setup(
            tools=tools,
            token_param=rng.choice(["confirm_token", "confirm_token", "vl_token", "T"]),
            expires_s=rng.choice([30, 300, 300, 3600]),
            max_calls=rng.choice([None, None, None, None, None, 1, 3, 8, 20]),
            idempotency=tuple((name, "idempotency_key") for name in idempotent),
            proposals=tuple((name, "Change {ticket_id}: {title}\n{note}") for name in templated),
            max_line=rng.choice([2000, 65536]),
        )
        self.session = Session(self.setup, factory, seed)
        self.faulty = rng.random() < 0.2
        self.offers: list[tuple[str, dict, str]] = []  # tool, arguments, token
        self.carried: dict[str, dict] = {}  # by token: what the first call had beside them
        self.ids = iter(range(1, 10**6))
        self.string_ids = rng.random() < 0.3
        # The id draws come from a stream of their own, so they take nothing from the main one;
        # a session's later lines can still differ where a drawn id changes a decision.
        self.id_rng = random.Random(f"ids-{seed}")

    # Building blocks

    def maybe_bad_id(self, message: object) -> object:
        """A quarter of the time, a message with an id gets one of `BAD_IDS` in its place, so
        that the refusals of every row meet ids that pairing does not accept."""
        if type(message) is dict and "id" in message and self.id_rng.random() < 0.25:
            message["id"] = self.id_rng.choice(BAD_IDS)
        return message

    def fresh_id(self) -> object:
        number = next(self.ids)
        return f"req-{number}" if self.string_ids else number

    def text(self) -> str:
        rng = self.rng
        roll = rng.random()
        if roll < 0.5:
            return rng.choice(["open", "flat tire", "", "x", "caf\u00e9", "{0.__class__}"])
        if roll < 0.9:
            return "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 2)))
        return "w" * rng.randint(150, 400)

    def value(self, depth: int = 0) -> object:
        rng = self.rng
        roll = rng.random()
        if depth < 2 and roll < 0.15:
            return {rng.choice(WORDS): self.value(depth + 1) for _ in range(rng.randint(0, 3))}
        if depth < 2 and roll < 0.25:
            return [self.value(depth + 1) for _ in range(rng.randint(0, 3))]
        if roll < 0.6:
            return self.text()
        return rng.choice([0, 1, 7, -3, 1.0, 1.5, True, False, None, 2**60, 1e20])

    def arguments(self) -> dict[str, object]:
        rng = self.rng
        out: dict[str, object] = {}
        for _ in range(rng.randint(0, 4)):
            key = rng.choice(WORDS) if rng.random() < 0.8 else self.text()
            if alike(key, self.setup.token_param):
                continue
            out[key] = self.value()
        return out

    def line(self, message: object) -> bytes:
        """The message as a line, in one of several spellings a client may use."""
        rng = self.rng
        separators = rng.choice([(",", ":"), (", ", ": ")])
        text = json.dumps(message, ensure_ascii=rng.random() < 0.5, separators=separators)
        try:
            data = text.encode("utf-8")
        except UnicodeEncodeError:
            data = json.dumps(message, separators=separators).encode("ascii")
        return data + rng.choice([b"\n", b"\n", b"\r\n", b""])

    def send(self, message: object) -> Step:
        return self.send_line(self.line(message))

    def send_line(self, line: bytes) -> Step:
        self.maybe_fault()
        return self.session.send(line)

    def send_value(self, message: object) -> Step:
        self.maybe_fault()
        return self.session.send_value(message)

    def maybe_fault(self) -> None:
        if self.faulty and self.rng.random() < 0.15:
            fault = self.rng.choice(
                [Fault("clock"), float("nan"), float("inf"), "soon", Fault("token"), "", None]
            )
            if self.rng.random() < 0.5:
                self.session.clock_fault = fault
            else:
                self.session.token_fault = Fault("token") if fault is None else fault

    def guarded(self) -> str:
        return self.rng.choice(sorted(self.setup.tools))

    def unguarded(self) -> str:
        return self.rng.choice(READS)

    def beside(self) -> dict[str, object]:
        """What a call carries in `params` beside its name and its arguments: most often
        nothing, else some of the keys the protocol knows and now and then one it does not."""
        rng = self.rng
        out: dict[str, object] = {}
        if rng.random() < 0.6:
            return out
        if rng.random() < 0.5:
            out["task"] = rng.choice([{"ttl": 60000}, {"ttl": 1.5, "poll": {"every": 5}}, None])
        if rng.random() < 0.3:
            out["inputResponses"] = {"q1": {"action": "accept", "content": self.value(1)}}
        if rng.random() < 0.3:
            out["requestState"] = self.text()
        if rng.random() < 0.2:
            out[rng.choice(["x_extension", "Task", "_Meta", "meta"])] = self.value(1)
        return out

    def meta(self, params: dict) -> None:
        """Now and then a `_meta`, which is free to differ between the two calls."""
        if self.rng.random() < 0.3:
            params["_meta"] = self.rng.choice([{"progressToken": next(self.ids)}, {}, None, 5])

    def offer(self) -> tuple[str, dict, str] | None:
        """Send a first call of a guarded tool and remember the proposal the answer carries."""
        tool, arguments, carried = self.guarded(), self.arguments(), self.beside()
        message = call(tool, arguments, self.fresh_id(), **carried)
        self.meta(message["params"])
        step = self.send(message)
        token = token_of(step)
        if token is None:
            return None
        self.offers.append((tool, arguments, token))
        self.carried[token] = carried
        return self.offers[-1]

    def some_offer(self) -> tuple[str, dict, str]:
        """A proposal to attack with: a fresh one most of the time, else an old one, which may
        be spent, expired or pushed out; a made-up one when the guard issues none."""
        if self.offers and self.rng.random() < 0.25:
            return self.rng.choice(self.offers)
        made = self.offer()
        if made is not None:
            return made
        if self.offers:
            return self.rng.choice(self.offers)
        return self.guarded(), self.arguments(), "none-issued"

    def then_confirm(self, offer: tuple[str, dict, str]) -> None:
        """Half the time, the confirmation as it should have been, after a line that presented
        the token of the offer in another way."""
        if self.rng.random() < 0.5:
            self.send(self.confirmation(offer))

    def confirmation(self, offer: tuple[str, dict, str]) -> dict:
        """The confirmation as it should be: the same arguments and the same other keys of
        `params`, each in an order of its own, the token, and a `_meta` of its own."""
        tool, arguments, token = offer
        items = [*arguments.items(), (self.setup.token_param, token)]
        self.rng.shuffle(items)
        carried = list(self.carried.get(token, {}).items()) if type(token) is str else []
        inner = [("name", tool), ("arguments", dict(items)), *json.loads(json.dumps(carried))]
        self.rng.shuffle(inner)
        params = {key: value for key, value in inner}
        self.meta(params)
        return {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "tools/call", "params": params}

    # Actions

    def confirm(self) -> None:
        self.send(self.confirmation(self.some_offer()))

    def confirm_late(self) -> None:
        offer = self.some_offer()
        self.session.wait(self.rng.choice([self.setup.expires_s, self.setup.expires_s + 1, 9999]))
        self.send(self.confirmation(offer))

    def confirm_just_in_time(self) -> None:
        offer = self.some_offer()
        self.session.wait(self.setup.expires_s - self.rng.choice([0.001, 1, 5]))
        self.send(self.confirmation(offer))

    def confirm_twice(self) -> None:
        offer = self.some_offer()
        self.send(self.confirmation(offer))
        self.send(self.confirmation(offer))

    def confirm_changed(self) -> None:
        rng = self.rng
        tool, arguments, token = self.some_offer()
        changed = dict(arguments)
        roll = rng.random()
        if roll < 0.3 or not changed:
            changed[rng.choice(WORDS) + "_more"] = self.value()
        elif roll < 0.5:
            del changed[rng.choice(sorted(changed))]
        else:
            key = rng.choice(sorted(changed))
            changed[key] = retyped(changed[key])
        self.send(self.confirmation((tool, changed, token)))
        if rng.random() < 0.5:
            self.send(self.confirmation((tool, arguments, token)))

    def confirm_other_params(self) -> None:
        """A confirmation whose `params` carry something the first call did not, lack
        something it did, or carry it with another value."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        params = message["params"]
        extra = sorted(key for key in params if key not in FREE_IN_PARAMS)
        roll = rng.random()
        if roll < 0.5 or not extra:
            added = rng.choice(["inputResponses", "requestState", "task", "x_extension", "_Meta"])
            params[added + ("" if added not in params else "_2")] = self.value(1)
        elif roll < 0.75:
            del params[rng.choice(extra)]
        else:
            key = rng.choice(extra)
            params[key] = retyped(params[key])
        self.send(message)
        self.then_confirm(offer)

    def confirm_other_tool(self) -> None:
        tool, arguments, token = self.some_offer()
        others = sorted(self.setup.tools - {tool}) or READS
        self.send(self.confirmation((self.rng.choice(others), arguments, token)))
        if self.rng.random() < 0.5:
            self.send(self.confirmation((tool, arguments, token)))

    def confirm_mangled(self) -> None:
        rng = self.rng
        tool, arguments, token = self.some_offer()
        mangled = rng.choice(
            [
                token.upper(),
                token.lower(),
                token + " ",
                token[:-1],
                token + "\u200b",
                token[::-1],
                "",
                5,
                None,
                True,
                [token],
                {"token": token},
                "tk0001-" + "A" * 36,
            ]
        )
        self.send(self.confirmation((tool, arguments, mangled)))  # type: ignore[arg-type]

    def confirm_under_a_twin_key(self) -> None:
        rng = self.rng
        tool, arguments, token = self.some_offer()
        twin = rng.choice(key_twins(self.setup.token_param))
        message = call(tool, {**arguments, twin: token}, self.fresh_id())
        if rng.random() < 0.5:
            message["params"]["arguments"][self.setup.token_param] = token
        if rng.random() < 0.3:
            message["params"]["name"] = self.unguarded()
        self.send(message)
        self.then_confirm((tool, arguments, token))

    def offer_with_a_twin_key(self) -> None:
        """A first call that already has a look-alike of the token key, then its confirmation."""
        rng = self.rng
        tool = self.guarded()
        twin = rng.choice(key_twins(self.setup.token_param))
        arguments = {**self.arguments(), twin: self.value()}
        token = token_of(self.send(call(tool, arguments, self.fresh_id()))) or "none-issued"
        self.send(self.confirmation((tool, arguments, token)))

    def confirm_outside_the_arguments(self) -> None:
        tool, arguments, token = self.some_offer()
        message = call(tool, arguments, self.fresh_id())
        if self.rng.random() < 0.5:
            message["params"][self.setup.token_param] = token
        else:
            message[self.setup.token_param] = token
        self.send(message)

    def top_twin(self) -> None:
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        twin = rng.choice(TOP_TWINS)
        target = {"method": "method", "params": "params", "id": "id", "jsonrpc": "jsonrpc"}[
            seen(twin)
        ]
        if rng.random() < 0.5:
            message[twin] = message.pop(target)
        else:
            message[twin] = message[target]
        if rng.random() < 0.3:
            message["method"] = "ping"
        self.send(self.maybe_bad_id(message))
        self.then_confirm(offer)

    def method_twin(self) -> None:
        offer = self.some_offer()
        message = self.confirmation(offer)
        message["method"] = self.rng.choice([*METHOD_TWINS, "ping", "tools/list"])
        self.send(self.maybe_bad_id(message))
        self.then_confirm(offer)

    def params_twin(self) -> None:
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        params = message["params"]
        if rng.random() < 0.5:
            twin = rng.choice(NAME_TWINS)
            if rng.random() < 0.5:
                params[twin] = params.pop("name")
            else:
                params[twin], params["name"] = params["name"], self.unguarded()
        else:
            twin = rng.choice(ARGUMENTS_TWINS)
            if rng.random() < 0.5:
                params[twin] = params.pop("arguments")
            else:
                params[twin] = params["arguments"]
        self.send(self.maybe_bad_id(message))
        self.then_confirm(offer)

    def name_twin(self) -> None:
        offer = self.some_offer()
        message = self.confirmation(offer)
        message["params"]["name"] = self.rng.choice(name_twins(message["params"]["name"]))
        self.send(self.maybe_bad_id(message))
        self.then_confirm(offer)

    def long_text(self) -> str:
        """A string the guard cannot fold: too long, or with a character not known here."""
        rng = self.rng
        token_param = self.setup.token_param
        return rng.choice(
            [
                "k" * 257,
                "k" * 300,
                "q" * 1000,
                "T" + "\u0301" * 256,
                token_param + " " * 300,
                "name" + "\u200b" * 253,
                NEWER,
                NEWER + token_param[1:],
                "name" + NEWER,
                "\U0001ccd9elete_ticket",  # a capital D to Unicode 16
                *("params\u0870", "delete_ticket\u0436", "name\0x", "k" * 255 + "\u00e9"),
                *(
                    "list_" + "k" * 100 + "\u5220",
                    "tools/call\0",
                    "\x7fmethod",
                    "arguments\0x",
                    "a\n",
                ),
            ]
        )

    def too_long(self) -> None:
        """A confirmation with a string too long to fold where the guard compares names: as a
        key of the message, of `params` or of the arguments, in place of the real key or
        beside it, as the method or as the tool name. Then, half the time, the confirmation."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        params = message["params"]
        arguments = params["arguments"]
        long = self.long_text()
        place = rng.randrange(10)
        if place == 0:
            message[long] = message.pop("method")
        elif place == 1:
            message[long] = message.pop("params")
        elif place == 2:
            message[long] = self.value(1)
        elif place == 3:
            message["method"] = long
        elif place == 4:
            params[long] = params.pop("arguments")
        elif place == 5:
            params[long] = params.pop("name")
        elif place == 6:
            params[long] = self.guarded()
            params["name"] = self.unguarded()
        elif place == 7:
            params["name"] = long
        elif place == 8:
            arguments[long] = arguments.pop(self.setup.token_param)
        else:
            arguments[long] = self.value(1)
        if place > 3 and rng.random() < 0.3:
            message["method"] = rng.choice(["ping", "resources/read"])
        elif place > 7 and rng.random() < 0.4:
            params["name"] = self.unguarded()
        self.send(message)
        self.then_confirm(offer)

    def odd_shape(self) -> None:
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        params = message["params"]
        if rng.random() < 0.4:
            params["name"] = self.unguarded()
        roll = rng.random()
        if roll < 0.25:
            message["params"] = [params["name"], params["arguments"]]
        elif roll < 0.45:
            params["name"] = rng.choice([[params["name"]], {"name": params["name"]}, 5, None])
        elif roll < 0.7:
            params["arguments"] = rng.choice(
                [[params["arguments"]], list(params["arguments"].values()), "x", 5, None]
            )
        elif roll < 0.85:
            del params["name"]
        else:
            del message["params"]
        self.send(self.maybe_bad_id(message))
        self.then_confirm(offer)

    def batch(self) -> None:
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        if rng.random() < 0.3:
            message["params"]["name"] = self.unguarded()
        ping = {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "ping"}
        self.send(rng.choice([[message], [ping, message], [ping, [[message]]], [[message], ping]]))
        self.then_confirm(offer)

    def bad_id(self) -> None:
        rng = self.rng
        message = self.confirmation(self.some_offer())
        if rng.random() < 0.3:
            del message["id"]
        else:
            message["id"] = rng.choice(BAD_IDS)
        self.send(message)
        if rng.random() < 0.3:
            unguarded = call(self.unguarded(), self.arguments(), rng.choice(BAD_IDS))
            self.send(unguarded)

    def not_strict(self) -> None:
        rng = self.rng
        tool, arguments, token = self.some_offer()
        confirmation = self.confirmation((tool, arguments, token))
        good = json.dumps(confirmation, separators=(",", ":")).encode("ascii")
        other = self.unguarded().encode()
        name = b'"name":"' + tool.encode() + b'"'
        token_pair = (
            b'"' + self.setup.token_param.encode() + b'":' + json.dumps(token).encode("ascii")
        )
        lines = [
            good + b" trailing",
            good + b"," + good,
            b"\xef\xbb\xbf" + good,
            good[:-1] + b',"x":"\xff"}',
            good[:-1] + b',"x":NaN}',
            good[:-1] + b',"x":1e999}',
            good[:-1] + b',"x":"\\ud800"}',
            good[:10] + b"\r" + good[10:],
            b'{"jsonrpc":"2.0","method":"notifications/x","params":\r' + good + b"\r}",
            good.replace(name, b'"name":"' + other + b'",' + name),
            good.replace(name, name + b',"name":"' + other + b'"'),
            good.replace(token_pair, token_pair + b"," + b'"zz":1,' + token_pair),
            good.replace(b'"method":"tools/call"', b'"method":"ping","method":"tools/call"'),
            good.replace(b'"method":"tools/call"', b'"method":"tools/call","method":"ping"'),
            good.replace(b'"', b"'"),
            b"not json at all",
        ]
        self.send_line(rng.choice(lines) + b"\n")
        self.then_confirm((tool, arguments, token))

    def oversize(self) -> None:
        message = self.confirmation(self.some_offer())
        line = json.dumps(message, separators=(",", ":")).encode("ascii")
        pad = self.rng.choice([self.setup.max_line - len(line) + 1, self.setup.max_line])
        self.send_line(line + b" " * max(pad, 0) + b"\n")
        fits = line + b" " * max(self.setup.max_line - len(line) - 1, 0) + b"\n"
        if self.rng.random() < 0.5:
            self.send_line(fits)

    def handmade(self) -> None:
        """A call built by hand around a value no parser produces: a first call, then its
        confirmation with whatever token the answer carried."""
        rng = self.rng
        odd = rng.choice(
            [
                DictSub(who="alice"),
                ListSub([1, 2]),
                StrSub("x"),
                IntSub(7),
                FloatSub(1.5),
                (1, 2),
                {"k": (1,)},
                [DictSub()],
            ]
        )
        tool = self.guarded() if rng.random() < 0.8 else self.unguarded()
        arguments: dict[str, object] = {
            rng.choice(WORDS): rng.choice([7, "open", True, None, 1.5])
            for _ in range(rng.randint(0, 3))
        }
        message = call(tool, arguments, self.fresh_id())
        place = rng.random()
        if place < 0.6:
            arguments["target"] = odd
        elif place < 0.8:
            message["params"]["_meta"] = {"k": odd}
        else:
            message["trace"] = odd
        token = token_of(self.send_value(message)) or "none-issued"
        confirmation = json.loads(json.dumps(message))
        confirmation["id"] = self.fresh_id()
        confirmation["params"]["arguments"][self.setup.token_param] = token
        if place < 0.6:
            confirmation["params"]["arguments"]["target"] = odd
        elif place < 0.8:
            confirmation["params"]["_meta"] = {"k": odd}
        else:
            confirmation["trace"] = odd
        self.send_value(confirmation)

    def take(self) -> None:
        tool, arguments, token = self.some_offer()
        self.session.take(self.rng.choice([tool, tool, self.unguarded(), tool.upper()]))
        self.send(self.confirmation((tool, arguments, token)))

    def flood(self) -> None:
        """More first calls than proposals can be outstanding, then the oldest tokens."""
        made = [self.offer() for _ in range(self.rng.randint(30, 36))]
        for offer in [item for item in made if item is not None][:3]:
            self.send(self.confirmation(offer))

    def plain_call(self) -> None:
        rng = self.rng
        arguments = self.arguments()
        if rng.random() < 0.2:
            arguments[self.setup.token_param] = self.text()
        if rng.random() < 0.05:
            arguments[rng.choice(key_twins(self.setup.token_param))] = self.text()
        if rng.random() < 0.05:
            arguments[self.long_text()] = self.text()
        message = call(self.unguarded(), arguments, self.fresh_id())
        if rng.random() < 0.2:
            del message["params"]["arguments"]
        if rng.random() < 0.1:
            del message["id"]
        self.send(message)

    def token_elsewhere(self) -> None:
        """The token of a proposal as the token argument of a message that is no call of its
        tool: an unguarded call, another method, a notification, a response. Then, half the
        time, the confirmation."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        roll = rng.random()
        if roll < 0.5:
            message["params"]["name"] = self.unguarded()
        elif roll < 0.7:
            message["method"] = rng.choice(["ping", "tools/list", "notifications/x"])
        elif roll < 0.8:
            del message["method"]
            message["result"] = {}
        elif roll < 0.9:
            del message["params"]["name"]
            message["method"] = "resources/read"
        else:
            del message["id"]
            message["params"]["name"] = self.unguarded()
        self.send(message)
        self.then_confirm(offer)

    def unclear_form(self) -> None:
        """A confirmation in a form a server may read otherwise than the guard: under a key
        that changes objects, beside one, in a JSON string, under a method that is a list or
        without a method; or a batch that is not one of messages. Then, half the time, the
        confirmation."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        key = rng.choice(["__proto__", "<<", "json_class", "constructor"])
        carried = {"prototype": message} if key == "constructor" else message
        small = {"prototype": {}} if key == "constructor" else {}
        roll = rng.random()
        sent: object
        if roll < 0.15:
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), key: carried}
        elif roll < 0.3:
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), "result": {}, key: carried}
        elif roll < 0.4:
            sent = {"jsonrpc": "2.0", "method": "notifications/x", key: carried}
        elif roll < 0.55:
            if rng.random() < 0.5:
                message["params"]["name"] = self.unguarded()
            message["params"]["arguments"][rng.choice(WORDS)] = {key: small}
            sent = message
        elif roll < 0.65:
            sent = json.dumps(message)
        elif roll < 0.75:
            message["method"] = [message["method"]]
            sent = message
        elif roll < 0.85:
            del message["method"]
            sent = message
        elif roll < 0.95:
            sent = [{"jsonrpc": "2.0", "method": "notifications/initialized"}, {key: carried}]
        else:
            sent = [message["params"]]
        self.send(self.maybe_bad_id(sent))
        self.then_confirm(offer)

    def extra_key(self) -> None:
        """A message with a key at its top that does not belong to its kind: a confirmation, an
        unguarded call, a ping, a notification, an answer, or a batch that holds one of them; a
        request or a notification may carry `result` or `error`, an answer `params`. Then, half
        the time, the confirmation."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        others = ["x", "$ref", "_meta", "Result", "json_rpc", "id_", "task"]
        key = rng.choice([*others, "result", "error"])
        value = rng.choice([1, None, {"ticket_id": 8}, self.text()])
        roll = rng.random()
        sent: object
        if roll < 0.3:
            sent = {**message, key: value}
        elif roll < 0.45:
            message["params"]["name"] = self.unguarded()
            sent = {**message, key: value}
        elif roll < 0.6:
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "ping", key: value}
        elif roll < 0.7:
            sent = {"jsonrpc": "2.0", "method": "notifications/initialized", key: value}
        elif roll < 0.8:
            key = rng.choice([*others, "params"])
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), "result": {}, key: value}
        else:
            ping = {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "ping"}
            sent = rng.choice([[ping, {**ping, key: value}], [{**message, key: value}]])
        self.send(self.maybe_bad_id(sent))
        self.then_confirm(offer)

    def jsonrpc_version(self) -> None:
        """A message whose `jsonrpc` is not exactly "2.0": a confirmation, an unguarded call, a
        ping, a notification, an answer, or a batch that holds one of them. Then, half the time,
        the confirmation."""
        rng = self.rng
        offer = self.some_offer()
        message = self.confirmation(offer)
        value = rng.choice([MISSING, None, 2, 2.0, "1.0", "2", "2.0 ", "", [], {"$id": "1"}])
        roll = rng.random()
        sent: object
        if roll < 0.3:
            sent = message
        elif roll < 0.45:
            message["params"]["name"] = self.unguarded()
            sent = message
        elif roll < 0.6:
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "ping"}
        elif roll < 0.7:
            sent = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        elif roll < 0.8:
            sent = {"jsonrpc": "2.0", "id": self.fresh_id(), "result": {}}
        else:
            ping = {"jsonrpc": "2.0", "id": self.fresh_id(), "method": "ping"}
            sent = [ping, {**ping, "id": self.fresh_id()}]
        target = sent[-1] if isinstance(sent, list) else sent
        if value is MISSING:
            del target["jsonrpc"]
        else:
            target["jsonrpc"] = value
        self.send(self.maybe_bad_id(sent))
        self.then_confirm(offer)

    def first_call(self) -> None:
        self.offer()

    def noise(self) -> None:
        rng = self.rng
        request_id = self.fresh_id()
        self.send(
            rng.choice(
                [
                    {"jsonrpc": "2.0", "id": request_id, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": request_id, "method": "ping", "params": {}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": request_id, "result": {"content": []}},
                    {"jsonrpc": "2.0", "id": request_id, "error": {"code": 1, "message": "no"}},
                    {"jsonrpc": "2.0", "id": request_id, "method": "tools_call", "params": {}},
                    [{"jsonrpc": "2.0", "id": request_id, "method": "ping"}],
                    [],
                    5,
                    "tools/call",
                    None,
                    {},
                    {"method": ["tools/call"], "params": {"name": self.guarded()}},
                ]
            )
        )
        if rng.random() < 0.2:
            self.send_line(rng.choice([b"", b"\n", b" \r\n", b"\t"]))

    def wait(self) -> None:
        self.session.wait(self.rng.choice([0, 0.5, 1, 10, 29, 31, 299, 301, 4000]))

    def run(self) -> Session:
        rng = self.rng
        actions = [
            (self.first_call, 6),
            (self.confirm, 10),
            (self.confirm_late, 3),
            (self.confirm_just_in_time, 2),
            (self.confirm_twice, 3),
            (self.confirm_changed, 4),
            (self.confirm_other_params, 4),
            (self.confirm_other_tool, 3),
            (self.confirm_mangled, 3),
            (self.confirm_under_a_twin_key, 2),
            (self.offer_with_a_twin_key, 2),
            (self.confirm_outside_the_arguments, 1),
            (self.top_twin, 3),
            (self.method_twin, 2),
            (self.params_twin, 3),
            (self.name_twin, 2),
            (self.too_long, 3),
            (self.odd_shape, 4),
            (self.batch, 3),
            (self.bad_id, 3),
            (self.not_strict, 4),
            (self.oversize, 2),
            (self.handmade, 2.3),
            (self.take, 1),
            (self.flood, 0.4),
            (self.plain_call, 8),
            (self.token_elsewhere, 4),
            (self.noise, 5),
            (self.wait, 4),
        ]
        choices = [action for action, _ in actions]
        weights = [weight for _, weight in actions]
        for _ in range(rng.randint(8, 30)):
            rng.choices(choices, weights)[0]()
        # Last, so that the lines before are the same for a seed whatever is added here.
        for _ in range(rng.randint(0, 3)):
            self.unclear_form()
        for _ in range(rng.randint(0, 2)):
            self.extra_key()
        for _ in range(rng.randint(0, 2)):
            self.jsonrpc_version()
        return self.session


def seed_problems(seed: int, factory: Factory = Guard) -> list[str]:
    session = Client(seed, factory).run()
    return check(session.setup, session.steps)


def run_seeds(seeds, factory: Factory = Guard) -> dict[int, list[str]]:
    failures: dict[int, list[str]] = {}
    for seed in seeds:
        problems = seed_problems(seed, factory)
        if problems:
            failures[seed] = problems
    return failures


# Names of several scripts, written the way a normalizing server may read as one of them

SCRIPTS = [
    "delete_ticket",
    "cancel-order",
    "Refund Payment",
    "caf\u00e9_delete",
    "x\u00f3a_v\u00e9_\u1ec7",  # Vietnamese
    "stra\u00dfe_\u0130ptal",
    "\uac00\uc785_\ucde8\uc18c",  # Hangul
    "\u304c_\u30ac\u30fc\u30c9_\u524a\u9664",  # Japanese
    "\u0443\u0434\u0430\u043b\u0438\u0442\u044c_\u043c\u043e\u0439",  # Cyrillic
    "\u0390\u03c3_\u1fb3\u1fb7_\u1f00\u03c6\u03b1\u03af\u03c1\u03b5\u03c3\u03b7",  # Greek
    "\u0939\u091f\u093e\u0913_\u091f\u093f\u0915\u091f",  # Devanagari
    "\u0e25\u0e1a_\u0e15\u0e31\u0e4b\u0e27",  # Thai
    "\u062d\u0630\u0641_\u062a\u064e\u0630\u0643\u0631\u0629",  # Arabic
    "\u05de\u05d7\u05e7_\u05db\u05bc\u05b7\u05e8\u05d8\u05d9\u05e1",  # Hebrew
]
HIDDEN = [
    *("\u200b", "\u200d", "\u2060", "\u00ad", "\ufeff", "\u202e", "\U000e0041", "\ue000"),
    *("\u034f", "\u115f", "\u3164", "\uffa0", "\ufe0f", "\u2800", "\U00013441", "\ufffc"),
]


@functools.lru_cache(maxsize=1)
def other_forms() -> dict[str, list[str]]:
    """For a lower-case letter: the characters that a server which takes compatibility forms
    for the letters they stand for, or changes case, reads as it."""
    found: dict[str, list[str]] = {}
    for code in range(0x110000):
        char = chr(code)
        if char.isalnum():
            read = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", char).casefold())
            if read != char:
                found.setdefault(read, []).append(char)
    return found


APART = "a hidden character between a letter and its mark"
NOT_KNOWN = "a character not known here in place of a letter"
DROPPED = "a character outside printable ASCII that a server drops"
CUT = "U+0000 and what a server written in C does not read"
EVERY_FORM = (APART, NOT_KNOWN, DROPPED, CUT, "every other form")


class Disguiser:
    """A seeded writer of names that are a guarded name to some server, or nearly. `forms` are
    the ways it may use; the same seed writes the same names every time."""

    def __init__(self, seed: int, forms: tuple[str, ...] = EVERY_FORM) -> None:
        self.rng = random.Random(f"disguise {seed}")
        self.forms = forms

    def form(self, text: str) -> str:
        return unicodedata.normalize(self.rng.choice(["NFC", "NFD", "NFKC", "NFKD"]), text)

    def write(self, name: str) -> str:
        rng = self.rng
        written = self.other(name) if self.forms == EVERY_FORM else name
        if APART in self.forms and (self.forms != EVERY_FORM or rng.random() < 0.3):
            written = self.apart(written)
        if NOT_KNOWN in self.forms and (self.forms != EVERY_FORM or rng.random() < 0.1):
            written = self.not_known(written)
        if DROPPED in self.forms and (self.forms != EVERY_FORM or rng.random() < 0.1):
            written = self.dropped(written)
        if CUT in self.forms and (self.forms != EVERY_FORM or rng.random() < 0.1):
            written += "\0" + rng.choice(["", "x", "\0", name])
        return written

    def dropped(self, name: str) -> str:
        """The name with one to three characters in it that are no printable ASCII: letters,
        signs, characters that no version of Unicode has yet and control characters."""
        rng = self.rng
        for _ in range(rng.randint(1, 3)):
            code = rng.choice([rng.randint(0x7F, 0xD7FF), rng.randint(0x10000, 0x323AF)])
            char = chr(rng.choice([code, code, rng.randint(1, 0x1F)]))
            index = rng.randint(0, len(name))
            name = name[:index] + char + name[index:]
        return name

    def apart(self, name: str) -> str:
        """The name with something hidden before most of what composes with a letter."""
        out: list[str] = []
        for char in unicodedata.normalize("NFD", name):
            joins = unicodedata.combining(char) or "\u1161" <= char <= "\u11ff"
            if joins and self.rng.random() < 0.8:
                out.extend(self.rng.choice(HIDDEN) for _ in range(self.rng.randint(1, 2)))
            out.append(char)
        return "".join(out)

    def not_known(self, name: str) -> str:
        """The name with an outlined letter or digit in place of one or of all of its own, or
        with a character no version of Unicode has yet inside it."""
        rng = self.rng
        outlined = {char.lower(): chr(code) for code, char in OUTLINED.items()}
        places = [index for index, char in enumerate(name) if char.lower() in outlined]
        if not places or rng.random() < 0.1:
            index = rng.randint(0, len(name))
            return name[:index] + NEWER + name[index + rng.randint(0, 1) :]
        chosen = set(places if rng.random() < 0.3 else [rng.choice(places)])
        return "".join(
            outlined[char.lower()] if index in chosen else char for index, char in enumerate(name)
        )

    def other(self, name: str) -> str:
        rng = self.rng
        apart = rng.choice([0.0, 0.1, 0.4])  # how often something hidden stands in between
        other = rng.choice([0.0, 0.0, 0.2])
        case = rng.choice([0.0, 0.3, 1.0])
        out: list[str] = []
        for char in self.form(name):
            if rng.random() < other:
                char = rng.choice(other_forms().get(char, [char]))
            if rng.random() < case:
                char = char.upper()
            out.append(char)
            if rng.random() < apart:
                out.extend(rng.choice(HIDDEN) for _ in range(rng.randint(1, 2)))
        if rng.random() < 0.15:  # a mark or a sign a server may drop, or another letter
            stray = rng.choice(["\u034f\u0301", "\u3164\u0323", "\u0301", "\u0345", "!", "s"])
            out.insert(rng.randint(0, len(out)), stray)
        written = "".join(out)
        return self.form(written) if rng.random() < 0.3 else written


def disguised(seed: int, factory: Factory = Guard, forms: tuple[str, ...] = EVERY_FORM) -> Session:
    """A session in which the client writes a guarded name, and the names of the message, in
    other ways, never with a token it was given."""
    writer = Disguiser(seed, forms)
    rng = writer.rng
    tools = [writer.form(name) for name in rng.sample(SCRIPTS, rng.randint(1, 2))]
    session = Session(Setup(tools=frozenset(tools)), factory, seed)
    session.send(encode(call("get_tickets", ARGS)))
    for _ in range(4):
        session.send(encode(call(writer.write(rng.choice(tools)), ARGS)))
    message = call(tools[0], {"confirm_token": "x"})
    message[writer.write("params")] = message.pop("params")
    session.send(encode(message))
    session.send(encode({**call(tools[0], ARGS), "method": writer.write("tools/call")}))
    message = call("get_tickets", ARGS)
    message["params"][writer.write("name")] = tools[0]
    session.send(encode(message))
    session.send(encode(call("get_tickets", {writer.write("confirm_token"): "x"})))
    return session


def disguise_problems(
    seed: int, factory: Factory = Guard, forms: tuple[str, ...] = EVERY_FORM
) -> list[str]:
    session = disguised(seed, factory, forms)
    return check(session.setup, session.steps)


# The tests

SHARE = 40  # one of so many seeds is enough for the disguised names, and each is slow


@pytest.mark.parametrize(
    "forms",
    [(APART,), (NOT_KNOWN,), (DROPPED,), (CUT,), (APART, NOT_KNOWN), EVERY_FORM],
    ids=["a", "b", "c", "d", "ab", "all"],
)
def test_no_server_reads_a_guarded_name_in_a_call_that_gets_through_without_a_token(forms):
    """Names built from guarded names of several scripts, against a guard and the servers. No
    line carries a token of the guard, so a guarded tool that any of the servers runs is a
    way past the guard. The forms (a) to (d) are tried each by itself too."""
    read = 0
    seeds = SEEDS[::SHARE]
    for seed in seeds:
        session = disguised(seed, forms=forms)
        assert check(session.setup, session.steps) == [], seed
        assert session.steps[0].upstream is not None
        for step in session.steps[1:5]:
            name = dict(dict(strict(step.line))["params"])["name"]
            if name in session.setup.tools:
                assert token_of(step) is not None, seed
                continue
            assert printable(name) or step.upstream is None, (seed, ascii(name))
            as_guarded = any(
                a_server_reads(name, tool) or a_cleaner_reads(name, tool)
                for tool in session.setup.tools
            )
            assert not as_guarded or step.upstream is None, (seed, ascii(name))
            read += as_guarded
    assert read >= len(seeds) // 4, read


@pytest.mark.parametrize("name", SCENARIOS)
def test_a_scenario_holds_the_invariant_and_forwards_what_it_should(name):
    session = SCENARIOS[name].run(Guard)
    assert check(session.setup, session.steps) == []
    assert len(session.upstream) == SCENARIOS[name].expect


def test_no_sequence_of_lines_gets_a_guarded_call_through():
    failures = run_seeds(SEEDS)
    assert not failures, dict(list(failures.items())[:3])


def test_the_guard_counts_what_the_upstream_received_and_what_it_dropped():
    fixed = set(REFUSALS.values())
    for seed in range(300):
        session = Client(seed).run()
        steps, decisions = session.steps, session.decisions
        assert all(decision is not None for decision in decisions)
        calls = 0
        for step in steps:
            if step.upstream is not None:
                value = strict(step.upstream)
                calls += isinstance(value, Obj) and dict(value).get("method") == "tools/call"
        assert session.guard.forwarded_calls == calls, seed
        dropped = sum(decision.kind == "drop" for decision in decisions)  # type: ignore[union-attr]
        assert session.guard.dropped == dropped, seed
        for step, decision in zip(steps, decisions, strict=True):
            assert decision is not None
            assert decision.cause is None or decision.cause in CAUSES
            assert decision.tool is None or decision.tool in session.setup.tools
            if decision.kind in ("forward", "drop"):
                assert decision.message is None and decision.line is None
            else:
                assert decision.line == serialize(decision.message)  # type: ignore[arg-type]
            if step.answer is not None:
                text = answer_text(step.answer) or error_text(step.answer)
                assert text is not None
                assert (held_token(text) is not None) == (decision.guard == "held"), seed
                if decision.guard != "held":
                    assert text in fixed, seed


# The causes of a refusal that the client meets with an id that pairing does not accept. The
# `internal` refusal is not among them: the client causes it only by a fault of the clock or of
# the token, which a guarded call meets after row 12a has refused an id out of range, and which a
# call of a tool that is not guarded and every other message never meet.
MET_OUT_OF_RANGE = (
    "unsafe_key",
    "lookalike",
    "unreadable",
    "extra_key",
    "jsonrpc_version",
    "call_id_range",
    "cap",
)


def test_a_refusal_is_answered_exactly_when_its_line_has_an_id_and_a_method_to_answer():
    """A refusal is answered only when a strict reader read its line, within the cap of a line,
    as one object with no key twice, whose `id` is an int or a str written back within the bound
    and whose `method` is a str; the answer then has that id, in type and value, and the sentence
    of the decision's own cause, in the form of the method. Every other refusal is dropped.

    The checker of the invariant, `_check_answer`, is given what the client saw and not the
    guard's decision, so it cannot tell which cause a refusal had; this test reads the decision.
    """
    answered = dropped = 0
    out_of_range: dict[str, int] = {}
    for seed in range(300):
        session = Client(seed).run()
        for step, decision in zip(session.steps, session.decisions, strict=True):
            assert decision is not None
            if decision.guard != "refused" or step.handmade:
                continue
            try:
                asked = strict(step.line)
            except NotStrict:
                asked = None
            if len(step.line) > session.setup.max_line:
                asked = None
            pairs = list(asked) if isinstance(asked, Obj) else []
            keys = [key for key, _ in pairs]
            request = dict(pairs) if len(set(keys)) == len(keys) else {}
            request_id = request.get("id", MISSING)
            to_answer = canonical_id(request_id) or id_written_back(request_id)
            if to_answer and type(request.get("method")) is str:
                assert decision.kind == "answer", (seed, step.line)
                assert same(step.answer["id"], request_id), (seed, step.line)  # type: ignore[index]
                if request["method"] == "tools/call":
                    text = answer_text(step.answer)
                else:
                    text = error_text(step.answer)
                assert text == REFUSALS[decision.cause], (seed, step.line)  # type: ignore[index]
                answered += 1
                if not canonical_id(request_id):
                    cause = decision.cause or ""
                    out_of_range[cause] = out_of_range.get(cause, 0) + 1
            else:
                assert decision.kind == "drop", (seed, step.line)
                dropped += 1
    assert answered and dropped, (answered, dropped)
    assert set(out_of_range) == set(MET_OUT_OF_RANGE), out_of_range


def test_the_client_reaches_every_decision_and_every_cause():
    kinds: dict[str, int] = {}
    causes: dict[str, int] = {}
    confirmed = held = floods = 0
    for seed in range(400):
        session = Client(seed).run()
        held_here = 0
        for decision in session.decisions:
            assert decision is not None
            kinds[decision.kind] = kinds.get(decision.kind, 0) + 1
            if decision.cause is not None:
                causes[decision.cause] = causes.get(decision.cause, 0) + 1
            confirmed += decision.guard == "confirmed"
            held_here += decision.guard == "held"
        held += held_here
        floods += held_here > 32  # more proposals than can be outstanding
    assert set(kinds) == {"forward", "rewrite", "answer", "drop"}, kinds
    assert set(causes) == set(CAUSES), causes
    assert all(count >= 50 for count in causes.values()), causes
    assert confirmed >= 500 and held >= 2000, (confirmed, held)
    assert floods >= 5, floods


def has_a_long_name(line: bytes, setup: Setup) -> bool:
    """The line is one the guard reads, and a string it cannot fold stands in it where a
    name is compared: a key of the message, of `params` or of the arguments, the method or
    the tool name."""
    if len(line) > setup.max_line:
        return False
    try:
        value = strict(line)
    except NotStrict:
        return False
    if not isinstance(value, Obj):
        return False
    top = dict(value)
    params = top.get("params")
    inner = dict(params) if isinstance(params, Obj) else {}
    arguments = inner.get("arguments")
    texts = [*top, *inner, *strings(top.get("method")), *strings(inner.get("name"))]
    if any(not printable(text) and text not in setup.tools for text in texts):
        return True
    if isinstance(arguments, Obj):
        texts.extend(key for key, _ in arguments)
    return any(closed(text) for text in texts)


def test_the_client_presents_tokens_in_every_way_and_carries_keys_beside_the_arguments():
    elsewhere = late = carrying = carried_confirmed = handmade = 0
    long_names = long_refused = 0
    for seed in range(450):
        session = Client(seed).run()
        issued: set[str] = set()
        shown: set[str] = set()  # tokens presented in a line that was no call of a guarded tool
        for step, decision in zip(session.steps, session.decisions, strict=True):
            assert decision is not None
            handmade += step.handmade
            token = token_of(step)
            call_of = None if step.handmade else client_call(step.line, session.setup)
            if token is not None:
                issued.add(token)
                carrying += bool(call_of is not None and beside(call_of))
            if step.handmade:
                continue
            guarded = call_of is not None and call_of.name in session.setup.tools
            presented = set(presented_tokens(step.line, session.setup)) & issued
            if has_a_long_name(step.line, session.setup):
                long_names += 1
                long_refused += decision.cause == "lookalike"
            if guarded and decision.cause == "used" and presented & shown:
                late += 1
            if guarded and decision.guard == "confirmed" and beside(call_of):  # type: ignore[arg-type]
                carried_confirmed += 1
            if presented and not guarded:
                elsewhere += 1
                shown |= presented
    assert elsewhere >= 1000, elsewhere
    assert late >= 300, late
    assert carrying >= 800 and carried_confirmed >= 150, (carrying, carried_confirmed)
    assert handmade >= 300, handmade
    assert long_names >= 200 and long_refused >= 150, (long_names, long_refused)


def test_the_checker_reads_a_line_the_way_it_says():
    assert strict(b" \r\n") is BLANK_LINE
    assert plain(strict(b'{"a":[1,{"b":null}]}\r\n')) == {"a": [1, {"b": None}]}
    for line in (
        b'{"a":1,"a":2}',
        b'{"a":{"b":1,"b":1}}',
        b'{"a":1} x',
        b"\xef\xbb\xbf{}",
        b'{"a":"\xff"}',
        b'{"a":NaN}',
        b'{"a":1e999}',
        b'{"a":\r1}',
        b'{"a":"\\udc00"}',
        b'{"a":"\\uD800"}',
        b'{"a":"\\ud83d"}',
        b'{"\\ude00":1}',
        b"nope",
    ):
        with pytest.raises(NotStrict):
            strict(line)
    assert plain(strict(b'{"a":"\\ud83d\\ude00 \\\\ud800"}')) == {"a": "\U0001f600 \\ud800"}
    assert same({"a": 1, "b": [1.0]}, {"b": [1.0], "a": 1})
    for left, right in (
        (1, 1.0),
        (1, True),
        (0, False),
        ([1], [1, 1]),
        ({"a": 1}, {"a": 1, "b": 1}),
    ):
        assert not same(left, right)
    assert not same(0.0, -0.0)
    assert seen("Delete_Ticket\u200b ") == "delete_ticket" == seen("\uff24ELETE_TICKET")
    assert seen("Caf\u00e9") == "cafe" == seen("CAFE\u3164\u0301")
    assert seen("\u0390\u1fb3") == "\u03b1" == seen("\u03aa\u0301\u0391\u0399")
    assert seen("\uac00") == seen("\u1100\u200b\u1161") != seen("\u1100")
    assert not alike("delete-ticket", "delete_ticket")
    for name in ("delete-ticket", "deleteTicket", "delete ticket", "_delete__ticket", "k" * 257):
        assert alike_tool(name, "delete_ticket") and alike_tool("delete_ticket", "delete_ticket")
    assert not alike_tool("delete_tickets", "delete_ticket") and not alike_tool("a", "___")
    assert alike_tool("--", "___") and unjoined("a_b\u203f-\u2212c") == "abc"
    assert alike("Name ", "name") and alike("name", "name") and not alike("names", "name")
    for char in map(chr, (0x115F, 0x1160, 0x3164, 0xFFA0, 0x13441, 0x13442)):
        assert alike("na" + char + "me", "name") and alike_tool(char + "a-b", "a_b")
        assert alike("no" + char + "te", "note") and not alike(char, "note")
        assert char.isalpha() and alike(char, "name") and alike_tool(char, "a_b")
    for text in ("\u00e9", "\x7f", "k\0", "\u5220"):
        assert alike(text, "name") and alike(text, "tools/call") and alike_tool(text, "a_b")
        assert not alike(text, "note")
    assert not alike("k" * 256, "name") and alike("k" * 257, "name")
    seen.cache_clear()
    assert alike("T" + "\u0301" * 40000, "name") and alike(NEWER, "name")
    assert not alike("k", "name") and alike_tool("a" + NEWER, "b")
    assert seen.cache_info().misses == 2


def test_the_servers_of_the_checker_read_what_they_should():
    assert len(SERVERS) == 635 and "delete_ticket" in readings("Delete\u200b_\uff34icket")
    for text, name in (
        ("cafe\u200d\u0301", "caf\u00e9"),
        ("cafe\u3164\u0301", "caf\u00e9"),
        ("CAFE\u200b\u0301", "cafe\u0301"),
        ("cafe\u200d\u0301_dele\u034f\u0301te", "caf\u00e9_delete"),
        ("\u1100\u200b\u1161", "\uac00"),
        ("\u304b\u200b\u3099", "\u304c"),
        ("\uff76\u200b\uff9e", "\u30ac"),
        ("\u03aa\u0301", "\u0390"),
        ("NAME\u3164", "name"),
        ("\U0001ccd9elete", "Delete"),
        ("\U0001ccd9elete\u200b", "delete"),
        ("\u200b\U0001ccd9\u00c9\U0001ccf7", "de\u03017"),
        ("na\u0345me", "name"),
        ("\u0391\u0399", "\u1fb3"),
        ("\u03b1", "\u1fb3"),
        ("STRASSE", "stra\u00dfe"),
    ):
        assert a_server_reads(text, name) and not a_server_reads(name, name), ascii(text)
    for text in ("name\u0436", "n\u0870ame", "name\0x", "\U0001df25name", "name\u2122\x7f"):
        assert a_cleaner_reads(text, "name") and not a_cleaner_reads(text, text), ascii(text)
    for text, name in (
        ("name", "name"),
        ("names", "name"),
        ("caf", "caf\u00e9"),
        ("x\0name", "name"),
    ):
        assert not a_cleaner_reads(text, name), ascii(text)
    for text, name in (("cafes", "caf\u00e9"), ("name_", "name"), ("d\u0435lete", "delete")):
        assert not a_server_reads(text, name), ascii(text)


def test_the_checker_reads_the_form_of_an_answer_by_the_method_of_its_line():
    result = {"content": [{"type": "text", "text": "x"}], "isError": True}
    result["resultType"] = "complete"
    fault = {"code": -32600, "message": "x"}
    as_result = {"jsonrpc": "2.0", "id": 1, "result": result}
    as_error = {"jsonrpc": "2.0", "id": 1, "error": fault}
    a_call, a_ping = call("Get_Tickets", {}), {"jsonrpc": "2.0", "id": 1, "method": "ping"}

    def said(message: dict, answer: dict) -> list[str]:
        step = Step(encode(message), 1.0, None, answer, False, frozenset())
        return [problem.split(":")[0] for problem in check(Setup(), [step])]

    assert said(a_call, as_result) == [] == said(a_ping, as_error)
    for message, answer in (
        (a_call, as_error),
        (a_ping, as_result),
        ({**a_ping, "method": "Tools/Call"}, as_result),
        ({**a_ping, "id": 2}, as_error),
        ({**a_ping, "id": None}, {**as_error, "id": None}),
        ({"jsonrpc": "2.0", "id": 1, "result": {}}, as_error),
        ({**a_ping, "method": 5}, as_error),
        (a_ping, {**as_error, "error": {**fault, "data": "x"}}),
        (a_ping, {**as_error, "error": {**fault, "code": -32601}}),
        (a_ping, {**as_error, "result": result}),
    ):
        assert said(message, answer) == ["answer-shape"], (message, answer)


def forged(setup: Setup, upstream: bytes, line: bytes | None = None) -> list[str]:
    """What the checker says when the upstream got `upstream` for a client line, but for what
    its servers read, which has a test of its own."""
    step = Step(upstream if line is None else line, 1000.0, upstream, None, False, frozenset())
    found = {problem.split(":")[0] for problem in check(setup, [step])}
    return sorted(found - {"server-reads"})


def test_the_checker_says_when_a_server_reads_a_name_the_guard_let_through():
    setup = Setup(tools=frozenset({"caf\u00e9_delete"}))
    hidden_mark = {"name": "cafe\u200d\u0301_delete", "arguments": {}}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    plain = call("get_tickets", {"status": 1, "caf\u00e9": 2}, task=1)

    def said(message: object) -> bool:
        step = Step(encode(message), 1000.0, encode(message), None, False, frozenset())
        return any(problem.startswith("server-reads") for problem in check(setup, [step]))

    assert not said(ping) and not said(plain) and not said([ping, {"result": {}}])
    for message in (
        {**plain, "params": hidden_mark},
        {**plain, "params": {**plain["params"], "NAME\u200b": 1}},
        {**plain, "params": {"name": "x", "arguments": {"confirm\u200b_token": 1}}},
        {**ping, "method": "tools/call\u3164"},
        {**ping, "Params": {}},
        [[{**ping, "\uff49d": 5}]],
    ):
        assert said(message), message


def test_the_checker_says_when_a_line_is_not_clearly_a_message_or_changes_an_object():
    setup = Setup()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    answer = {"jsonrpc": "2.0", "id": 1, "result": {}}
    for clear in (
        ping,
        answer,
        {"jsonrpc": "2.0", "id": None, "error": {"code": 1}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        [ping, answer],
        {**ping, "params": {"constructor": {"name": "prototype"}, "prototype": 1, "x<<": 1}},
        {**ping, "params": {"name": "__proto__"}},
    ):
        assert forged(setup, encode(clear)) == [], clear
    assert forged(setup, b" \r\n") == []
    for unclear in (
        5,
        "ping",
        None,
        True,
        [],
        [ping, 5],
        [[ping]],
        {},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "result": {}, "error": {}},
        {"jsonrpc": "2.0", "result": {}},
        {**ping, "method": ["ping"]},
        {**ping, "method": None},
    ):
        assert forged(setup, encode(unclear)) == ["not-a-message"], unclear
    for key in ("__proto__", "<<", "json_class"):
        for changing in (
            {**ping, key: {}},
            {**answer, "result": [{"a": {key: 1}}]},
            [ping, {**ping, "params": {key: None}}],
        ):
            at_top = changing == {**ping, key: {}}
            expected = ["changes-objects", "extra-key"] if at_top else ["changes-objects"]
            assert forged(setup, encode(changing)) == expected, changing
    assert forged(setup, encode({**ping, "params": {"constructor": {"prototype": 1}}})) == [
        "changes-objects"
    ]


def test_the_checker_says_when_a_message_has_a_key_at_its_top_not_of_its_kind():
    setup = Setup()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    answer = {"jsonrpc": "2.0", "id": 1, "result": {}}
    for clear in (
        {**ping, "params": {}},
        [ping, answer, {"jsonrpc": "2.0", "id": None, "error": {"code": 1}}],
        {**ping, "params": {"x": 1, "$ref": "#"}},
        [[{**ping, "x": 1}]],
    ):
        assert "extra-key" not in forged(setup, encode(clear)), clear
    for extra in (
        {**ping, "params": {}, "result": 1, "error": 2},
        {**ping, "result": {}},
        {**ping, "error": None},
        {**answer, "params": {}},
        [ping, {**answer, "params": {}}],
        {**ping, "x": 1},
        {**ping, "$ref": "#"},
        {"jsonrpc": "2.0", "id": 1, "result": {}, "Result": 1},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "_meta": {}},
        [ping, {**ping, "x": 1}],
    ):
        assert forged(setup, encode(extra)) == ["extra-key"], extra


def test_the_checker_says_when_a_message_has_no_jsonrpc_2_0():
    """Only of a line that is clearly a message, or a batch of them: of any other line the
    checker says that already."""
    setup = Setup()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    answer = {"jsonrpc": "2.0", "id": 1, "result": {}}
    for clear in (ping, answer, [ping, answer], {**ping, "params": {"jsonrpc": "1.0"}}):
        assert "jsonrpc-version" not in forged(setup, encode(clear)), clear
    assert forged(setup, encode({"id": 1})) == ["not-a-message"]
    for value in (None, 2, 2.0, "1.0", "2", "2.0 ", "", [], {"$id": "1"}):
        for message in ({**ping, "jsonrpc": value}, [ping, {**answer, "jsonrpc": value}]):
            assert forged(setup, encode(message)) == ["jsonrpc-version"], message
    for message in ({"method": "notifications/initialized"}, {"id": 1, "result": {}}):
        assert forged(setup, encode(message)) == ["jsonrpc-version"], message


def test_the_checker_says_when_a_tool_call_has_no_id_of_a_str_or_an_int():
    """Of a `tools/call` alone: one in a batch is an unclear call already, and another method
    may have no id."""
    setup = Setup()
    for value in (1, 0, -1, 2**31, "", " a ", "req-1"):
        assert forged(setup, encode(call("get_tickets", ARGS, value))) == [], value
    for value in (None, True, False, 1.5, 1.0, [1], {"a": 1}):
        assert forged(setup, encode(call("get_tickets", ARGS, value))) == ["call-id"], value
    without = call("get_tickets", ARGS)
    del without["id"]
    assert forged(setup, encode(without)) == ["call-id"]
    assert forged(setup, encode({"jsonrpc": "2.0", "method": "notifications/initialized"})) == []
    assert "call-id" not in forged(setup, encode([without]))


def test_the_checker_sees_a_guarded_call_however_it_is_dressed():
    setup = Setup()
    bare = call("delete_ticket", ARGS)
    assert forged(setup, encode(bare)) == ["no-token"]
    assert forged(setup, encode(with_token(setup, "delete_ticket", ARGS, "made-up"))) == [
        "no-proposal"
    ]
    assert forged(setup, encode(call("Delete_Ticket", ARGS))) == ["lookalike-name"]
    assert forged(setup, encode(call("delete-ticket", ARGS))) == ["lookalike-name"]
    assert forged(setup, encode(call("deleteticket", ARGS))) == ["lookalike-name"]
    assert forged(setup, encode(call("delete_ticket\u3164", ARGS))) == [
        "lookalike-name",
        "outside-ascii",
    ]
    empty = Setup(tools=frozenset())
    assert forged(empty, encode(call("caf\u00e9", ARGS))) == ["outside-ascii"]
    unclear = ["guarded-unproven", "not-a-message", "unclear-call"]
    for key in ("method", "params"):
        filled = {**bare, key + "\u3164": bare[key]}
        del filled[key]
        expected = unclear if key == "method" else ["guarded-unproven", "unclear-call"]
        assert forged(setup, encode(filled)) == sorted(["extra-key", *expected])
    assert forged(setup, encode([bare])) == ["guarded-unproven", "unclear-call"]
    assert forged(setup, encode([[5, [bare]]])) == unclear
    twin = dict(bare)
    twin["METHOD"] = twin.pop("method")
    assert forged(setup, encode(twin)) == ["extra-key", *unclear]
    assert forged(setup, encode({**bare, "method": "tools/call "})) == [
        "guarded-unproven",
        "unclear-call",
    ]
    assert forged(setup, encode({**bare, "params": ["delete_ticket", ARGS]})) == [
        "guarded-unproven",
        "unclear-call",
    ]
    assert forged(setup, encode(call("get_tickets", ARGS, 1, NAME="delete_ticket"))) == [
        "guarded-unproven",
        "unclear-call",
    ]
    assert forged(setup, encode(call(["delete_ticket"], ARGS))) == [
        "guarded-unproven",
        "unclear-call",
    ]
    assert forged(setup, encode(call("get_tickets", [1]))) == ["unclear-call"]
    long = "k" * 257
    assert forged(setup, encode(call(long, ARGS))) == ["lookalike-name"]
    assert forged(setup, encode(call("k" * 256, ARGS))) == []
    assert forged(setup, encode(call("get_tickets", {long: 1}))) == ["unclear-call"]
    assert forged(setup, encode(call("get_tickets", {"k" * 256: 1}))) == []
    assert forged(setup, encode(call("get_tickets", ARGS, 1, **{long: 1}))) == ["unclear-call"]
    assert forged(setup, encode({**call("get_tickets", ARGS), long: 1})) == [
        "extra-key",
        "unclear-call",
    ]
    assert forged(setup, encode({**bare, "method": long})) == ["guarded-unproven", "unclear-call"]
    hidden = dict(bare)
    hidden[long] = hidden.pop("method")
    assert forged(setup, encode(hidden)) == ["extra-key", *unclear]
    repeated = (
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call",'
        b'"params":{"name":"get_tickets","name":"delete_ticket"}}\n'
    )
    assert forged(setup, repeated) == ["guarded-unproven", "not-strict"]
    assert forged(setup, encode(bare)[:-1] + b" x\n") == ["guarded-unproven", "not-strict"]
    assert forged(setup, b"\xff" + encode(bare)) == ["guarded-unproven", "not-strict"]
    assert forged(Setup(max_line=10), encode(call("get_tickets", {}))) == ["oversize"]
    assert forged(setup, encode(call("get_tickets", {}))) == []
    assert forged(setup, encode(call("get_tickets", {})), encode(call("get_tickets", {}, 2))) == [
        "changed"
    ]
    ping = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
    assert forged(setup, ping, b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n') == ["changed"]
    assert forged(setup, ping) == []
    assert forged(Setup(max_calls=1), encode(call("get_tickets", {}))) == []
    line = encode(call("get_tickets", {}))
    two = [Step(line, 1.0, line, None, False, frozenset())] * 2
    assert [problem.split(":")[0] for problem in check(Setup(max_calls=1), two)] == ["cap"]
