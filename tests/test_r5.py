"""R5: a description says when to use the tool and when not to."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.finding import Evidence
from vetlayer.rules.r5 import RULE, WHEN_WORDS_SHOWN
from vetlayer.rules.words import WHEN_WORDS
from vetlayer.surface import Surface, Tool, load_file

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
INFO = (
    'description has no "when to use" language (use, when, for, instead, before, after, only): '
    "say when to reach for the tool and what to use instead in near cases"
)
# 19 whitespace-separated words, 37 tokens: short by words, long by tokens.
HYPHENATED_19 = "use " + " ".join(f"left{n}-right{n}" for n in range(18))
# 20 whitespace-separated words, 15 tokens: long by words, short by tokens.
DASHES_20 = "use " + " ".join(f"part{n}" for n in range(14)) + " - - - - -"

ROWS = [
    pytest.param([("t", "")], [("t", "critical", EMPTY)], id="empty"),
    pytest.param([("t", " \n\t ")], [("t", "critical", EMPTY)], id="whitespace"),
    pytest.param([("t", "... !!! -- ?")], [("t", "critical", EMPTY)], id="punctuation"),
    pytest.param(
        [("t", " ".join(["--"] * 25))], [("t", "critical", EMPTY)], id="punctuation-25-words"
    ),
    pytest.param([("t", "Registers")], [("t", "warning", thin(short(1), NO_WHEN))], id="one-word"),
    pytest.param([("t", words(19, "use"))], [("t", "warning", thin(short(19)))], id="19-with-when"),
    pytest.param([("t", words(20, "use"))], [], id="20-with-when"),
    pytest.param(
        [("t", HYPHENATED_19)], [("t", "warning", thin(short(19)))], id="19-words-37-tokens"
    ),
    pytest.param([("t", DASHES_20)], [], id="20-words-15-tokens"),
    pytest.param([("t", words(20))], [("t", "info", INFO)], id="20-without-when"),
    pytest.param([("t", words(21))], [("t", "info", INFO)], id="21-without-when"),
    pytest.param([("t", words(200))], [("t", "info", INFO)], id="200-without-when"),
    *(
        pytest.param(
            [("t", f"{word} " + words(19))], [("t", "info", INFO)], id=f"longer-word-{word}"
        )
        for word in ("useful", "whenever", "forward")
    ),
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
        [("t", "info", INFO)],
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
            ("d", "info", INFO),
        ],
        id="surface-order-one-per-tool",
    ),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_description_table(tools, expected):
    findings = RULE.check(surface(*(tool(name, text) for name, text in tools)))
    assert [(f.tool, f.severity, f.message) for f in findings] == expected


def test_message_word_list_is_the_checked_list():
    assert set(WHEN_WORDS_SHOWN) == WHEN_WORDS
    assert len(WHEN_WORDS_SHOWN) == len(WHEN_WORDS)
    assert f"({', '.join(WHEN_WORDS_SHOWN)})" in INFO


def test_one_tool_of_each_kind_gives_the_three_severities_in_surface_order():
    findings = RULE.check(
        surface(
            tool("a_critical", ""),
            tool("b_warning", "Does it."),
            tool("c_good", words(20, "use")),
            tool("d_info", words(25)),
        )
    )
    assert [(f.tool, f.severity) for f in findings] == [
        ("a_critical", "critical"),
        ("b_warning", "warning"),
        ("d_info", "info"),
    ]


def test_fixtures():
    bad = RULE.check(load_file(FIXTURES / "r5" / "bad.json"))
    assert [(f.tool, f.severity) for f in bad] == [
        ("register_bike", "critical"),
        ("get_ticket", "warning"),
        ("get_ticket_history", "info"),
        ("list_bikes", "warning"),
    ]
    assert {f.severity for f in bad} == {"critical", "warning", "info"}
    assert "(only 19 of the 20 words wanted)" in bad[1].message
    assert bad[2].message == INFO
    assert "(only 4 of the 20 words wanted; nothing saying when to use it)" in bad[3].message
    assert RULE.check(load_file(FIXTURES / "r5" / "clean.json")) == []
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []
    shop = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert len(shop) == 9
    assert {f.severity for f in shop} == {"warning"}
    assert all("nothing saying when" in f.message for f in shop)


def words_note(*notes):
    return [Evidence(field="description", note=note) for note in notes]


def test_evidence_on_the_bike_shop_is_one_description_item_per_finding():
    found = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert len(found) == 9
    assert all(f.evidence == words_note("2 words, no when-to-use word") for f in found)


def test_evidence_on_the_bad_fixture_follows_the_severity():
    found = RULE.check(load_file(FIXTURES / "r5" / "bad.json"))
    assert [(f.tool, f.severity, f.evidence) for f in found] == [
        ("register_bike", "critical", words_note("no words")),
        ("get_ticket", "warning", words_note("19 words")),
        ("get_ticket_history", "info", words_note("21 words, no when-to-use word")),
        ("list_bikes", "warning", words_note("4 words, no when-to-use word")),
    ]


def test_evidence_uses_the_singular_for_one_word():
    (with_when,) = RULE.check(surface(tool("t", "Use.")))
    assert with_when.evidence == words_note("1 word")
    (without,) = RULE.check(surface(tool("t", "Registers")))
    assert without.evidence == words_note("1 word, no when-to-use word")


def test_the_fix_is_the_exact_text_of_the_message_tail():
    advice = (
        "say what the tool does, when to use it, what to use instead in near cases, "
        "and add one example call"
    )
    found = RULE.check(load_file(FIXTURES / "r5" / "bad.json"))
    assert {f.severity for f in found} >= {"critical", "warning"}
    for f in found:
        if f.severity != "info":
            assert f.fix == advice
    long_silent = Surface(
        tools=[Tool(name="x", description=" ".join(["word"] * 30), inputSchema={"type": "object"})]
    )
    [info] = RULE.check(long_silent)
    assert info.severity == "info"
    assert info.fix == "say when to reach for the tool and what to use instead in near cases"
