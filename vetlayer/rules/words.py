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
