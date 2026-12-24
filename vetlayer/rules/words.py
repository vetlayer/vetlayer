"""Word lists and identifier handling shared by the rules.

Every list lives here so a change to one is a single, visible edit.
"""

import re
from typing import Literal

# The plain write verbs: each names a change to a record in every sense it is used in.
CORE_WRITE_WORDS = frozenset(
    {
        "create",
        "update",
        "delete",
        "send",
        "post",
        "approve",
        "pay",
        "put",
        "patch",
        "remove",
        "add",
        "set",
        "cancel",
    }
)
# Calibrated on the example servers under docs/examples/ and on a sample of the public MCP
# registry: the write verbs their tools use, and common write verbs they do not use. A verb that
# often names something that is not a write (`export`) is left out.
CALIBRATED_WRITE_WORDS = frozenset(
    {
        "merge",
        "push",
        "run",
        "execute",
        "restore",
        "archive",
        "sync",
        "import",
        "publish",
        "deploy",
        "trigger",
        "assign",
        "move",
        "transition",
        "close",
        "reopen",
        "resolve",
        "submit",
        "upload",
        "invite",
        "revoke",
        "write",
    }
)
# The verbs that mark a tool as a write.
WRITE_WORDS = CORE_WRITE_WORDS | CALIBRATED_WRITE_WORDS
# Write verbs that as often name a computation or a lookup (`run_query`, `resolve_did`), so R9
# reports a write found only by one of them as a warning.
WEAK_WRITE_WORDS = frozenset({"run", "execute", "resolve"})
READ_WORDS = frozenset(
    {
        "get",
        "list",
        "search",
        "find",
        "read",
        "fetch",
        "query",
        "show",
        "describe",
        "count",
        "view",
        "lookup",
        "retrieve",
        "check",
    }
)
# Verbs that name an action without marking the tool a read or a write.
NEUTRAL_VERBS = frozenset({"export"})
# Every verb `verb_and_object` reads as the action of a tool name.
ACTION_VERBS = READ_WORDS | WRITE_WORDS | NEUTRAL_VERBS
# A tool with one of these in its name is one half of a propose/confirm protocol.
PROTOCOL_WORDS = frozenset({"confirm", "propose"})
CONFIRM_PARAM_WORDS = frozenset({"confirm", "confirmation", "confirmed"})
# Words that may precede "token" in the name of a confirmation token parameter.
TOKEN_QUALIFIER_WORDS = frozenset({"proposal", "approval"})
# Objects a general-purpose confirm tool may name: such a tool serves every write.
GENERIC_CONFIRM_OBJECTS = frozenset(
    {
        "action",
        "actions",
        "write",
        "writes",
        "change",
        "changes",
        "operation",
        "operations",
        "pending",
        "request",
        "proposal",
    }
)

# A parameter with a name token starting with this carries an idempotency key.
IDEMPOTENCY_PREFIX = "idempoten"
# A parameter with one of these as a whole name token carries an idempotency key.
DEDUPE_WORDS = frozenset({"dedupe", "dedup", "deduplication"})
# Idempotency keys named by no single token: a name whose tokens, joined with nothing, equal
# one of these words, however the name is split or cased (`request_id`, `RequestId`, `requestid`).
IDEMPOTENCY_JOINED = frozenset({"requestid", "clienttoken", "clientrequesttoken", "dedupekey"})

# A description holding one of these says when the tool applies.
WHEN_WORDS = frozenset({"use", "when", "for", "instead", "before", "after", "only"})

# Verbs of ACTION_VERBS that name the same action. A verb in no group is its own group.
VERB_GROUPS: tuple[frozenset[str], ...] = (
    frozenset(
        {
            "get",
            "list",
            "fetch",
            "retrieve",
            "read",
            "show",
            "view",
            "search",
            "find",
            "query",
            "lookup",
        }
    ),
    frozenset({"create", "add", "post"}),
    frozenset({"update", "put", "patch", "set"}),
    frozenset({"delete", "remove"}),
    frozenset({"run", "execute", "trigger"}),
    frozenset({"close", "resolve"}),
)
# Verbs an HTTP API names its endpoints with.
HTTP_VERBS = frozenset({"get", "post", "put", "patch", "delete", "list"})
# Descriptions whose token sets overlap at least this much (Jaccard) are near-duplicates.
DESCRIPTION_DUPLICATE_THRESHOLD = 0.9

_CHUNK = re.compile(r"[^\W_]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def token_spans(text: str) -> list[tuple[str, int, int]]:
    """The tokens of `tokens(text)`, each with the span of the characters it was made from.

    `start` and `end` count code points of `text`, `end` exclusive, and `text[start:end].lower()`
    is the token. A letter whose lowercase is longer than itself (`\u0130`) still takes one
    position, so the span is always in the text as written.
    """
    result: list[tuple[str, int, int]] = []
    for chunk in _CHUNK.finditer(text):
        begin = chunk.start()
        cuts = [0, *(m.start() for m in _CAMEL_BOUNDARY.finditer(chunk.group())), len(chunk[0])]
        for left, right in zip(cuts, cuts[1:], strict=False):
            if left < right:
                result.append(
                    (text[begin + left : begin + right].lower(), begin + left, begin + right)
                )
    return result


def tokens(text: str) -> list[str]:
    """Lowercase word tokens of an identifier or sentence.

    Splits on runs of non-alphanumeric characters and on camelCase boundaries.
    """
    return [token for token, _, _ in token_spans(text)]


def mirrors_endpoint(name: str) -> bool:
    """True when a tool name reads as one REST endpoint: `verb_noun` or `verb_noun_by_id`.

    The verb is a member of HTTP_VERBS and the noun is a single token, so `get_tickets`,
    `listTickets` and `delete-ticket-by-id` mirror an endpoint and `post_ticket_comments`
    does not.
    """
    parts = tokens(name)
    if len(parts) == 4 and parts[2:] == ["by", "id"]:
        parts = parts[:2]
    return len(parts) == 2 and parts[0] in HTTP_VERBS


def is_protocol_tool(name: str) -> bool:
    """True when the tool name holds a protocol word (propose or confirm)."""
    return any(token in PROTOCOL_WORDS for token in tokens(name))


def _first_word_base(description: str, words: frozenset[str]) -> str | None:
    """The member of `words` that the description's first word is a form of, else None.

    The first word is tried as written, without a final `s`, without a final `es`, and with
    a final `ies` turned into `y`, so `Lists`, `Patches` and `Queries` give `list`, `patch`
    and `query`. Only the first word counts: a later word may name another tool.
    """
    first = tokens(description)[:1]
    if not first:
        return None
    word = first[0]
    candidates = [word, word.removesuffix("s"), word.removesuffix("es")]
    if word.endswith("ies"):
        candidates.append(word.removesuffix("ies") + "y")
    return next((candidate for candidate in candidates if candidate in words), None)


_READ_HINT = "readOnlyHint"
_WRITE_HINT = "destructiveHint"
_IDEMPOTENT_HINT = "idempotentHint"
# A name token containing this, such as `overwrite` or `filewriter`, is a write word.
_WRITE_SUBSTRING = "write"


def _hint_is_true(annotations: object, key: str) -> bool:
    """True only when `annotations` is a dict whose `key` is exactly the boolean True."""
    return isinstance(annotations, dict) and annotations.get(key) is True


def declares_idempotent(annotations: object) -> bool:
    """True when the annotations carry `idempotentHint` exactly as the boolean True.

    The server declares that repeating the call has no further effect. Any other value (False,
    a string, a number, a missing key) and annotations that are not a dict are no signal.
    """
    return _hint_is_true(annotations, _IDEMPOTENT_HINT)


def _find_lowered(
    text: str, needle: str, start: int = 0, end: int | None = None
) -> tuple[int, int]:
    """The span in `text[start:end]` as written of the first `needle` found once it is lowercased.

    Each character is lowercased on its own, so a span is counted in the text as written and
    covers every character that contributes to the match. The whole range when `needle` is not
    found there.
    """
    stop = len(text) if end is None else end
    lowered = ""
    origin: list[int] = []
    for index in range(start, stop):
        piece = text[index].lower()
        lowered += piece
        origin.extend([index] * len(piece))
    found = lowered.find(needle)
    if found < 0:
        return start, stop
    return origin[found], origin[found + len(needle) - 1] + 1


def _classify(
    name: str, description: str, annotations: object
) -> tuple[Literal["read", "write"], str, str, int | None, int | None] | None:
    """Decide whether a tool is a read or a write: `(kind, word, where, start, end)`, or None.

    The evidence is taken in this order, and the first that decides wins:

    1. `readOnlyHint` exactly True in the annotations is a read, and otherwise
       `destructiveHint` exactly True is a write, so both True is a read. Any other value
       (False, a string, a number, a missing key, annotations that are not a dict) is no signal;
    2. a protocol tool (see `is_protocol_tool`) with no deciding hint is neither;
    3. the first token of the name that is in READ_WORDS, in WRITE_WORDS, or contains the
       substring `write` decides, so `get_sync` is a read, `sync_get` is a write and
       `overwrite_list` is a write with the word `write`;
    4. a name containing `write`, in any case, that no token shows (`wRite` splits into `w` and
       `rite`) is a write with the word `write`;
    5. the first word of the description, if it is a form of a READ_WORDS or WRITE_WORDS member.

    `where` is "annotations", "name" or "description"; `word` is the annotation key for
    "annotations" and a list member otherwise. `start` and `end` are the span of what decided,
    in the field as written: None for "annotations"; for "name" the deciding token, or the
    substring `write` when that is what decided; for "description" the first word.
    """
    if _hint_is_true(annotations, _READ_HINT):
        return "read", _READ_HINT, "annotations", None, None
    if _hint_is_true(annotations, _WRITE_HINT):
        return "write", _WRITE_HINT, "annotations", None, None
    if is_protocol_tool(name):
        return None
    for token, start, end in token_spans(name):
        if token in READ_WORDS:
            return "read", token, "name", start, end
        if token in WRITE_WORDS:
            return "write", token, "name", start, end
        if _WRITE_SUBSTRING in token:
            return (
                "write",
                _WRITE_SUBSTRING,
                "name",
                *_find_lowered(name, _WRITE_SUBSTRING, start, end),
            )
    if _WRITE_SUBSTRING in name.lower():
        return "write", _WRITE_SUBSTRING, "name", *_find_lowered(name, _WRITE_SUBSTRING)
    first = token_spans(description)[:1]
    base = _first_word_base(description, WRITE_WORDS)
    if base:
        return "write", base, "description", first[0][1], first[0][2]
    base = _first_word_base(description, READ_WORDS)
    return ("read", base, "description", first[0][1], first[0][2]) if base else None


def tool_class(
    name: str, description: str, annotations: object = None
) -> Literal["read", "write"] | None:
    """`"read"`, `"write"` or None: the kind of tool that `_classify` decides, without the evidence.

    It is the one decision behind `read_indicator` and `write_indicator`, so the three never
    disagree.
    """
    result = _classify(name, description, annotations)
    return result[0] if result else None


def write_indicator(
    name: str, description: str, annotations: object = None
) -> tuple[str, str] | None:
    """Return `(word, where)` when a tool looks like a write, else None.

    `where` is "annotations", "name" or "description". For "annotations" the word is
    `destructiveHint`; otherwise it is a member of WRITE_WORDS. The evidence order is the one
    documented on `_classify`: annotations first, then protocol tools are neither, then the
    first read or write word of the name (a token containing `write` is a write word), then
    the substring `write` in the name, then the first word of the description. A tool is never
    both a write and a read.
    """
    result = _classify(name, description, annotations)
    return (result[1], result[2]) if result and result[0] == "write" else None


def write_indicator_span(
    name: str, description: str, annotations: object = None
) -> tuple[str, str, int | None, int | None] | None:
    """Return `(word, where, start, end)` when a tool looks like a write, else None.

    The word and `where` are those of `write_indicator`, from the same decision. The span is
    that of the characters in the name or description as written that decided, `end` exclusive;
    it is `(None, None)` for "annotations".
    """
    result = _classify(name, description, annotations)
    if result and result[0] == "write":
        return result[1], result[2], result[3], result[4]
    return None


def read_indicator(
    name: str, description: str, annotations: object = None
) -> tuple[str, str] | None:
    """Return `(word, where)` when a tool looks like a read, else None.

    The mirror of `write_indicator`, derived from the same decision: `where` is "annotations",
    "name" or "description"; for "annotations" the word is `readOnlyHint`, otherwise it is a
    member of READ_WORDS. A protocol tool is a read only through `readOnlyHint`, and a tool is
    never both a read and a write.
    """
    result = _classify(name, description, annotations)
    return (result[1], result[2]) if result and result[0] == "read" else None


def is_confirmation_parameter(param_name: str) -> bool:
    """True for names such as `confirm_token`, `confirmed` or `approvalToken`."""
    parts = tokens(param_name)
    if any(part in CONFIRM_PARAM_WORDS for part in parts):
        return True
    return (
        bool(parts)
        and parts[-1] == "token"
        and all(part in TOKEN_QUALIFIER_WORDS for part in parts[:-1])
    )


def is_idempotency_parameter(param_name: str) -> bool:
    """True for names such as `idempotency_key`, `dedupe_key`, `requestId` or `clientToken`.

    The name qualifies when any one of its tokens starts with `idempoten` or is a whole word of
    DEDUPE_WORDS, wherever that token sits in the name (`parent_idempotency_key` and
    `skip_dedupe` count), or when all its tokens joined with nothing equal a word of
    IDEMPOTENCY_JOINED. A token that merely contains the prefix (`nonidempotent_mode`) or
    extends a dedupe word (`deduplicate_results`) does not count, and neither do extra tokens
    around a joined word: `parent_request_id` and `request_identifier` are not keys.
    """
    parts = tokens(param_name)
    return (
        any(part.startswith(IDEMPOTENCY_PREFIX) or part in DEDUPE_WORDS for part in parts)
        or "".join(parts) in IDEMPOTENCY_JOINED
    )


def verb_group(verb: str) -> frozenset[str]:
    """The group of verbs naming the same action as `verb`, or a singleton."""
    for group in VERB_GROUPS:
        if verb in group:
            return group
    return frozenset({verb})


def verb_and_object(name: str) -> tuple[str, tuple[str, ...]] | None:
    """Split a tool name into its verb and its sorted object tokens.

    The first token in ACTION_VERBS (every read word, every write word and the neutral verbs)
    is the verb and every other token is the object, so `close_ticket` has the verb `close`,
    `export_tickets` the verb `export` and `sync_search_console` the verb `sync`. Tokens are
    not stemmed: `ticket` and `tickets` differ on purpose, since a one-record and a many-record
    tool are a legitimate pair. None without a verb.
    """
    parts = tokens(name)
    for index, token in enumerate(parts):
        if token in ACTION_VERBS:
            return token, tuple(sorted(parts[:index] + parts[index + 1 :]))
    return None


def description_similarity(a: str, b: str) -> float:
    """Jaccard similarity of the token sets of two descriptions; 0.0 when either is empty."""
    left, right = set(tokens(a)), set(tokens(b))
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


_VALUE_CORE = r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}"
_VALUE = rf"(?:'{_VALUE_CORE}'|\"{_VALUE_CORE}\"|`{_VALUE_CORE}`|{_VALUE_CORE})"
_SLASH_CORE = r"[A-Za-z0-9][A-Za-z0-9_-]{1,23}"
_SLASH_VALUE = rf"(?:'{_SLASH_CORE}'|\"{_SLASH_CORE}\"|`{_SLASH_CORE}`|{_SLASH_CORE})"
_ONE_OF = re.compile(r"\bone\s+of\b", re.IGNORECASE)
_AFTER_ONE_OF = re.compile(r"[\s:]*")
# Where the sentence that follows "one of" ends.
_SENTENCE_END = re.compile(r"\.(?=\s|\Z)|;|\n")
# Values separated by commas, with at least one comma; the last separator may be "or", never
# "and". The list ends before `.`, `)`, `]`, `;` or `(`, or ends the description.
_COMMA_LIST_BODY = (
    rf"\s*(?P<values>{_VALUE}(?P<commas>(?:\s*,\s*{_VALUE})+)(?P<alternative>,?\s+or\s+{_VALUE})?)"
)
_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"(?:\s*[)\];(]|\s*\.(?=\s|\Z)|\s*\Z)")
# A comma list that is the whole description, bar a final period.
_WHOLE_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"\s*\.?\s*\Z")
_OPENER_MIN_VALUES = 3
_EXAMPLE_MARKERS = ("example", "e.g", "such as")
_EXAMPLE_WINDOW = 20
# Slash-separated values, at least two.
_SLASH_RUN = rf"\s*(?P<run>{_SLASH_VALUE}(?:/{_SLASH_VALUE})+)"
# A slash run in a values position ends before a separator or closing bracket, or ends the text.
_SLASH_AFTER_OPENER = re.compile(_SLASH_RUN + r"(?=[\s,;)\]]|\.(?=\s|\Z)|\Z)")
# A slash run that is the whole description, bar a final period.
_WHOLE_SLASH_LIST = re.compile(_SLASH_RUN + r"\s*\.?\s*\Z")
MEDIA_TYPE_FAMILIES = frozenset(
    {"application", "text", "image", "audio", "video", "multipart", "font", "model", "message"}
)
_FORMAT_LETTERS = re.compile(r"([dmyhs])\1*", re.IGNORECASE)
# Slash runs that join two words instead of listing choices.
_NOT_A_CHOICE = frozenset({"and/or", "either/or", "input/output", "read/write"})


def lists_allowed_values(description: str) -> bool:
    """True when a parameter description spells out the values the parameter accepts.

    Three forms count:

    - the words "one of", in any case;
    - a comma list: values separated by at least one comma, whose last separator may be "or"
      (`open, closed or done`) but never "and", which joins parts of one value. After `:`,
      `(` or `[` two values are enough and the list ends the description or sits before `.`,
      `)`, `]`, `;` or `(`. At the start of the description it needs three or more values
      and must be the whole description, bar a final period;
    - a slash list such as `asc/desc`, whose values have at least two characters. It counts
      only in a values position: directly after `:`, `(`, `[` or `,` (whitespace may come
      between), or as the whole description, bar a final period. In a values position a
      slash run counts (`Contact: name/email`); in prose it does not (`Search by name/email`,
      `Repository in owner/repo form`). Runs that are dates, numbers, media types, `and/or`,
      `either/or`, `input/output` or `read/write` do not count either.

    A comma list or slash list within 20 characters after "example", "e.g" or "such as" gives
    examples and does not count. This is true exactly when `allowed_values_span` finds a span.
    """
    return allowed_values_span(description) is not None


def allowed_values_span(description: str) -> tuple[int, int] | None:
    """The `(start, end)` of the listed values in `description`, or None when none are listed.

    The offsets count code points of the description as written, `end` exclusive. The forms of
    `lists_allowed_values` are tried in this order, and the first that counts decides:

    1. a comma list: from the first character of its first value to the last character of its
       last value, with no opener, no leading whitespace and no closing punctuation. The
       whole-description form comes first, then each opener in order;
    2. a slash list: the run itself;
    3. "one of": from the first character after the words that is not whitespace or `:`, up to
       the end of that sentence (a `.` followed by whitespace or the end, a `;`, a newline, or
       the end of the description), without trailing whitespace. When nothing is left, the
       span of the words "one of" themselves.
    """
    return (
        _comma_list_span(description) or _slash_list_span(description) or _one_of_span(description)
    )


def _after_example_marker(description: str, opener: int) -> bool:
    before = description[max(0, opener - _EXAMPLE_WINDOW) : opener].lower()
    return any(marker in before for marker in _EXAMPLE_MARKERS)


def _comma_list_span(description: str) -> tuple[int, int] | None:
    whole = _WHOLE_COMMA_LIST.match(description)
    if whole and _value_count(whole) >= _OPENER_MIN_VALUES:
        return whole.span("values")
    for start in [i + 1 for i, ch in enumerate(description) if ch in ":(["]:
        found = _COMMA_LIST.match(description, start)
        if found and not _after_example_marker(description, start - 1):
            return found.span("values")
    return None


def _value_count(found: re.Match[str]) -> int:
    return 1 + found.group("commas").count(",") + (1 if found.group("alternative") else 0)


def _slash_list_span(description: str) -> tuple[int, int] | None:
    whole = _WHOLE_SLASH_LIST.match(description)
    if whole and _is_choice(whole.group("run")):
        return whole.span("run")
    for start in [i + 1 for i, ch in enumerate(description) if ch in ":([,"]:
        found = _SLASH_AFTER_OPENER.match(description, start)
        if not found or not _is_choice(found.group("run")):
            continue
        if not _after_example_marker(description, start - 1):
            return found.span("run")
    return None


def _one_of_span(description: str) -> tuple[int, int] | None:
    words = _ONE_OF.search(description)
    if words is None:
        return None
    start = _AFTER_ONE_OF.match(description, words.end()).end()
    stop = _SENTENCE_END.search(description, start)
    end = stop.start() if stop else len(description)
    end = start + len(description[start:end].rstrip())
    return (start, end) if end > start else words.span()


def _is_choice(run: str) -> bool:
    parts = [part.strip("'\"`") for part in run.split("/")]
    if all(part.isdigit() for part in parts):
        return False
    if all(_FORMAT_LETTERS.fullmatch(part) for part in parts):
        return False
    return not ("/".join(parts).lower() in _NOT_A_CHOICE or parts[0].lower() in MEDIA_TYPE_FAMILIES)
