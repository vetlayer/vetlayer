"""The rule that decides whether a server's reply repeats a secret that was sent to it.

Used by `vetlayer scan` for the key of a `header_env` entry and by `vetlayer lint --url` for
every `--header` value. Pure functions; nothing here reads or writes anything.
"""

import json
import re

RUN = 12

_SCHEME_NAME = re.compile(r"[A-Za-z][A-Za-z-]*")


def _runs(secret: str) -> set[str]:
    """The secret whole when it has at most `RUN` characters, else each `RUN` consecutive ones."""
    if len(secret) <= RUN:
        return {secret}
    return {secret[start : start + RUN] for start in range(len(secret) - RUN + 1)}


def repeats(secret: str, *texts: str) -> bool:
    """Whether any of `texts` repeats `secret`.

    A secret of at most `RUN` (12) characters is repeated when it occurs whole in a text. A
    longer secret is repeated when any 12 consecutive characters of it occur in a text. The
    secret is looked for in two forms: as it is, and as JSON writes it inside a string
    (`json.dumps(secret)[1:-1]`, which differs when it holds `"`, `\\` or a control or
    non-ASCII character); the runs of the second form are taken from the escaped text. The match
    is exact and case-sensitive. An empty secret is never repeated.

    A copy that is encoded or otherwise altered (base64, URL-encoded, reversed, re-cased, split
    by other text) is not caught. A very short secret matches almost any text, which refuses
    rather than writes.
    """
    if not secret:
        return False
    pieces = _runs(secret) | _runs(json.dumps(secret)[1:-1])
    return any(piece in text for piece in pieces for text in texts)


def header_secrets(value: str) -> list[str]:
    """The secrets in one header value, without duplicates, in a stable order.

    The whole value is one. When the value has whitespace, each whitespace-separated word is
    another, except a first word that is an authentication scheme name (letters and hyphens
    only, such as `Bearer`, `Basic` or `Sentry-Bearer`). So a short token after a scheme is
    caught on its own. An empty value has no secrets.
    """
    words = value.split()
    secrets = [value] if value else []
    if len(words) > 1 or (words and words[0] != value):
        start = 1 if _SCHEME_NAME.fullmatch(words[0]) else 0
        secrets += words[start:]
    return list(dict.fromkeys(secrets))
