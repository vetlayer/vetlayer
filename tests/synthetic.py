"""A seeded generator of large tool surfaces made of invented pseudo-words.

The words are built from syllables, so no dictionary file and no real name is involved; the same
seed always gives the same surface.
"""

import math
import random

from vetlayer.surface import Surface

ONSETS = [
    "b", "c", "d", "f", "g", "h", "l", "m", "n", "p", "r", "s", "t", "v", "w",
    "br", "cl", "dr", "st", "tr", "pl", "sh", "ch", "th",
]  # fmt: skip
VOWELS = ["a", "e", "i", "o", "u", "ai", "ea", "ou", "io"]
CODAS = ["", "", "n", "r", "s", "t", "l", "nd", "st", "ng"]
VERBS = [
    "get", "list", "search", "find", "fetch", "read", "create", "update", "delete", "send",
    "archive", "add", "remove", "set", "export", "sync",
]  # fmt: skip
READ_VERBS = ("get", "list", "search", "find", "fetch", "read")
COMMON = [
    "the", "a", "of", "to", "and", "for", "in", "with", "by", "this", "that", "is", "when",
    "use", "returns", "given", "from", "each", "only", "or",
]  # fmt: skip
PARAMETER_TYPES = ["string", "string", "integer", "boolean", "array", "object"]


def vocabulary(rng: random.Random, size: int) -> list[str]:
    """`size` distinct pseudo-words, sorted."""
    words: set[str] = set()
    while len(words) < size:
        syllables = rng.randint(1, 3)
        words.add(
            "".join(
                rng.choice(ONSETS) + rng.choice(VOWELS) + rng.choice(CODAS)
                for _ in range(syllables)
            )
        )
    return sorted(words)


def prose(rng: random.Random, vocab: list[str], chars: int) -> str:
    """A sentence of at least `chars` characters; word use follows a heavy-tailed rank law."""
    out: list[str] = []
    length = 0
    while length < chars:
        if rng.random() < 0.45:
            word = rng.choice(COMMON)
        else:
            word = vocab[min(int(rng.paretovariate(1.1)), len(vocab)) - 1]
        out.append(word)
        length += len(word) + 1
    text = " ".join(out)
    return text[:1].upper() + text[1:] + "."


def surface(seed: int, n_tools: int, median_chars: int, sigma: float, max_params: int) -> Surface:
    """`n_tools` tools whose definition text is log-normal around `median_chars` a tool."""
    rng = random.Random(seed)
    vocab = vocabulary(rng, 4000)
    nouns = vocabulary(rng, 1500)
    tools: list[dict] = []
    seen: set[str] = set()
    while len(tools) < n_tools:
        name = f"{rng.choice(VERBS)}_{rng.choice(nouns)}_{rng.choice(nouns)}"
        if name in seen:
            continue
        seen.add(name)
        total = int(rng.lognormvariate(math.log(median_chars), sigma))
        n_params = rng.randint(0, max_params)
        share = total // (n_params + 2)
        props: dict[str, dict] = {}
        for _ in range(n_params):
            schema: dict = {
                "type": rng.choice(PARAMETER_TYPES),
                "description": prose(rng, vocab, share),
            }
            if rng.random() < 0.15:
                schema["enum"] = [rng.choice(nouns) for _ in range(rng.randint(2, 8))]
            props[rng.choice(nouns)] = schema
        tool: dict = {
            "name": name,
            "description": prose(rng, vocab, share * 2),
            "inputSchema": {
                "type": "object",
                "properties": props,
                "required": list(props)[: rng.randint(0, 3)],
            },
        }
        if rng.random() < 0.2:
            tool["annotations"] = {"readOnlyHint": name.startswith(READ_VERBS)}
        tools.append(tool)
    return Surface.model_validate(
        {"server_name": "synthetic", "server_version": "1.0", "tools": tools}
    )
