"""Word lists and identifier handling shared by the rules.

Every list lives here so a change to one is a single, visible edit.
"""

import re

WRITE_WORDS = frozenset(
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

# A parameter with one of these in its name carries an idempotency key.
IDEMPOTENCY_WORDS = frozenset({"idempotency", "idempotent", "dedupe", "dedup", "deduplication"})
# Whole parameter names (as tokens) that are idempotency keys though no word above is in them.
IDEMPOTENCY_SEQUENCES: tuple[tuple[str, ...], ...] = (("request", "id"), ("client", "token"))

# A description holding one of these says when the tool applies.
WHEN_WORDS = frozenset({"use", "when", "for", "instead", "before", "after", "only"})

# Verbs that name the same action. A verb in no group is its own group.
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
)
# Verbs an HTTP API names its endpoints with.
HTTP_VERBS = frozenset({"get", "post", "put", "patch", "delete", "list"})
# Descriptions whose token sets overlap at least this much (Jaccard) are near-duplicates.
DESCRIPTION_DUPLICATE_THRESHOLD = 0.9

_CHUNK = re.compile(r"[^\W_]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def tokens(text: str) -> list[str]:
    """Lowercase word tokens of an identifier or sentence.

    Splits on runs of non-alphanumeric characters and on camelCase boundaries.
    """
    result: list[str] = []
    for chunk in _CHUNK.findall(text):
        result.extend(part.lower() for part in _CAMEL_BOUNDARY.split(chunk) if part)
    return result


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


def write_indicator(name: str, description: str) -> tuple[str, str] | None:
    """Return `(word, where)` when a tool looks like a write, else None.

    `word` is always a member of WRITE_WORDS; `where` is "name" or "description".
    The first read or write word of the name decides. The description is consulted only
    when the name holds neither, and only its first word counts: a read tool's description
    often names the write tool to use instead.
    """
    if is_protocol_tool(name):
        return None
    for token in tokens(name):
        if token in READ_WORDS:
            return None
        if token in WRITE_WORDS:
            return token, "name"
    first = tokens(description)[:1]
    if first:
        word = first[0]
        for candidate in (word, word.removesuffix("s"), word.removesuffix("es")):
            if candidate in WRITE_WORDS:
                return candidate, "description"
    return None


def read_indicator(name: str, description: str) -> tuple[str, str] | None:
    """Return `(word, where)` when a tool looks like a read, else None.

    The mirror of `write_indicator`: `word` is always a member of READ_WORDS and `where` is
    "name" or "description". A protocol tool is never a read. The first read or write word
    of the name decides; the description's first word is consulted only when the name holds
    neither. A tool is never both a read and a write.
    """
    if is_protocol_tool(name):
        return None
    for token in tokens(name):
        if token in WRITE_WORDS:
            return None
        if token in READ_WORDS:
            return token, "name"
    first = tokens(description)[:1]
    if first:
        word = first[0]
        for candidate in (word, word.removesuffix("s"), word.removesuffix("es")):
            if candidate in READ_WORDS:
                return candidate, "description"
    return None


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
    """True for names such as `idempotency_key`, `dedupe_key`, `requestId` or `clientToken`."""
    parts = tokens(param_name)
    return any(part in IDEMPOTENCY_WORDS for part in parts) or tuple(parts) in IDEMPOTENCY_SEQUENCES


def verb_group(verb: str) -> frozenset[str]:
    """The group of verbs naming the same action as `verb`, or a singleton."""
    for group in VERB_GROUPS:
        if verb in group:
            return group
    return frozenset({verb})


def verb_and_object(name: str) -> tuple[str, tuple[str, ...]] | None:
    """Split a tool name into its verb and its sorted object tokens.

    The first token in READ_WORDS or WRITE_WORDS is the verb and every other token is
    the object. Tokens are not stemmed: `ticket` and `tickets` differ on purpose, since
    a one-record and a many-record tool are a legitimate pair. None without a verb.
    """
    parts = tokens(name)
    for index, token in enumerate(parts):
        if token in READ_WORDS or token in WRITE_WORDS:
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
# Values separated by commas, with at least one comma; the last separator may be "or", never
# "and". The list ends before `.`, `)`, `]`, `;` or `(`, or ends the description.
_COMMA_LIST_BODY = (
    rf"\s*{_VALUE}(?P<commas>(?:\s*,\s*{_VALUE})+)(?P<alternative>,?\s+or\s+{_VALUE})?"
)
_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"(?:\s*[)\];(]|\s*\.(?=\s|\Z)|\s*\Z)")
# A comma list that is the whole description, bar a final period.
_WHOLE_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"\s*\.?\s*\Z")
_OPENER_MIN_VALUES = 3
_EXAMPLE_MARKERS = ("example", "e.g", "such as")
_EXAMPLE_WINDOW = 20
_SLASH_LIST = re.compile(
    rf"(?:(?<=\s)|(?<=[(\[:])|(?<![\s\S])){_SLASH_VALUE}(?:/{_SLASH_VALUE})+(?=[\s,;)\]]|\.(?=\s|\Z)|\Z)"
)
MEDIA_TYPE_FAMILIES = frozenset(
    {"application", "text", "image", "audio", "video", "multipart", "font", "model", "message"}
)
_FORMAT_LETTERS = re.compile(r"([dmyhs])\1*", re.IGNORECASE)
# Slash runs that join two words instead of listing choices.
_NOT_A_CHOICE = frozenset({"and/or", "either/or", "input/output", "read/write"})


def lists_allowed_values(description: str) -> bool:
    """True when a parameter description spells out the values the parameter accepts.

    Three forms count:

    - the words "one of";
    - a comma list: values separated by at least one comma, whose last separator may be "or"
      (`open, closed or done`) but never "and", which joins parts of one value. After `:`,
      `(` or `[` two values are enough and the list ends the description or sits before `.`,
      `)`, `]`, `;` or `(`. At the start of the description it needs three or more values
      and must be the whole description, bar a final period. A list within 20 characters
      after "example", "e.g" or "such as" gives examples and does not count;
    - a slash list such as `asc/desc`, whose values have at least two characters. Runs that
      are dates, numbers, media types, `and/or`, `either/or`, `input/output` or `read/write`
      do not count.
    """
    return bool(
        _ONE_OF.search(description) or _has_comma_list(description) or _has_slash_list(description)
    )


def _has_comma_list(description: str) -> bool:
    whole = _WHOLE_COMMA_LIST.match(description)
    if whole and _value_count(whole) >= _OPENER_MIN_VALUES:
        return True
    for start in [i + 1 for i, ch in enumerate(description) if ch in ":(["]:
        if not _COMMA_LIST.match(description, start):
            continue
        before = description[max(0, start - 1 - _EXAMPLE_WINDOW) : start - 1].lower()
        if not any(marker in before for marker in _EXAMPLE_MARKERS):
            return True
    return False


def _value_count(found: re.Match[str]) -> int:
    return 1 + found.group("commas").count(",") + (1 if found.group("alternative") else 0)


def _has_slash_list(description: str) -> bool:
    for found in _SLASH_LIST.finditer(description):
        parts = found.group(0).strip("'\"`").split("/")
        parts = [part.strip("'\"`") for part in parts]
        if all(part.isdigit() for part in parts):
            continue
        if all(_FORMAT_LETTERS.fullmatch(part) for part in parts):
            continue
        if "/".join(parts).lower() in _NOT_A_CHOICE or parts[0].lower() in MEDIA_TYPE_FAMILIES:
            continue
        return True
    return False
