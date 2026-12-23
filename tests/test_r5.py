"""R5: a description says when to use the tool and when not to."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.r5 import RULE
from vetlayer.rules.words import WHEN_WORDS
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SUFFIX = (
    ": say what the tool does, when to use it, what to use instead in near cases, "
    "and add one example call"
)
EMPTY = "description is empty" + SUFFIX


def words(count, first=None):
    """A description of `count` words, none of them a when word, opened by `first` if given."""
    filler = [f"part{n}" for n in range(count)]
    return " ".join(([first] if first else []) + filler[: count - (1 if first else 0)])


def thin(*reasons):
    return f"description is thin ({'; '.join(reasons)})" + SUFFIX


def short(count):
    return f"only {count} of the 20 words wanted"


NO_WHEN = "nothing saying when to use it"
# 19 whitespace-separated words, 37 tokens: short by words, long by tokens.
HYPHENATED_19 = "use " + " ".join(f"left{n}-right{n}" for n in range(18))
# 20 whitespace-separated words, 15 tokens: long by words, short by tokens.
DASHES_20 = "use " + " ".join(f"part{n}" for n in range(14)) + " - - - - -"

ROWS = [
    pytest.param([("t", "")], [("t", "critical", EMPTY)], id="empty"),
    pytest.param([("t", " \n\t ")], [("t", "critical", EMPTY)], id="whitespace"),
    pytest.param([("t", "... !!! -- ?")], [("t", "critical", EMPTY)], id="punctuation"),
    pytest.param([("t", "Registers")], [("t", "warning", thin(short(1), NO_WHEN))], id="one-word"),
    pytest.param([("t", words(19, "use"))], [("t", "warning", thin(short(19)))], id="19-with-when"),
    pytest.param([("t", words(20, "use"))], [], id="20-with-when"),
    pytest.param(
        [("t", HYPHENATED_19)], [("t", "warning", thin(short(19)))], id="19-words-37-tokens"
    ),
    pytest.param([("t", DASHES_20)], [], id="20-words-15-tokens"),
    pytest.param([("t", words(20))], [("t", "warning", thin(NO_WHEN))], id="20-without-when"),
    pytest.param(
        [("t", words(19))], [("t", "warning", thin(short(19), NO_WHEN))], id="19-without-when"
    ),
    *(
        pytest.param([("t", words(20, word))], [], id=f"when-word-{word}")
        for word in sorted(WHEN_WORDS)
    ),
    pytest.param([("t", words(20, "Use"))], [], id="capitalized-use"),
    pytest.param([("t", words(20, "WHEN"))], [], id="upper-case-when"),
    pytest.param([("t", words(20, "use,"))], [], id="punctuated-when-word"),
    pytest.param(
        [("t", "useful forward whenever " + words(17))],
        [("t", "warning", thin(NO_WHEN))],
        id="longer-words-do-not-count",
    ),
    pytest.param(
        [("propose_thing", "Proposes.")],
        [("propose_thing", "warning", thin(short(1), NO_WHEN))],
        id="protocol-tool",
    ),
    pytest.param(
        [("confirm_thing", "")], [("confirm_thing", "critical", EMPTY)], id="protocol-tool-empty"
    ),
    pytest.param(
        [("b", ""), ("a", "Does it."), ("c", words(20, "when")), ("d", words(20))],
        [
            ("b", "critical", EMPTY),
            ("a", "warning", thin(short(2), NO_WHEN)),
            ("d", "warning", thin(NO_WHEN)),
        ],
        id="surface-order-one-per-tool",
    ),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_description_table(tools, expected):
    findings = RULE.check(surface(*(tool(name, text) for name, text in tools)))
    assert [(f.tool, f.severity, f.message) for f in findings] == expected


def test_fixtures():
    bad = RULE.check(load_file(FIXTURES / "r5" / "bad.json"))
    assert [(f.tool, f.severity) for f in bad] == [
        ("register_bike", "critical"),
        ("get_ticket", "warning"),
        ("get_ticket_history", "warning"),
        ("list_bikes", "warning"),
    ]
    assert "(only 19 of the 20 words wanted)" in bad[1].message
    assert "(nothing saying when to use it)" in bad[2].message
    assert "(only 4 of the 20 words wanted; nothing saying when to use it)" in bad[3].message
    assert RULE.check(load_file(FIXTURES / "r5" / "clean.json")) == []
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []
    shop = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert len(shop) == 9
    assert {f.severity for f in shop} == {"warning"}
    assert all("nothing saying when" in f.message for f in shop)
