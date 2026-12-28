"""The repository is written in American spelling, the names in the code included.

A short list of British spellings appears in no tracked file and in no path. The one exception is
the method name `notifications/cancelled`, which the MCP protocol spells that way.
"""

import re

import pytest
from test_name_spelling import ROOT, git_files_or_skip

# Each word is cut by a bar, so that this file does not hold it.
BRITISH = [
    word.replace("|", "")
    for word in (
        "serial|is",
        "behavio|ur",
        "catalog|ue",
        "ty|re",
        "normal|is",
        "cancel|led",
        "label|led",
        "after|wards",
        "judge|ment",
        "licen|ce",
        "hono|ur",
        "signal|led",
        "authori|s",
        "neighbo|ur",
        "saniti|s",
        "neutrali|s",
    )
]
# The three ways a word is written, inside a longer name too. A match that ignored case would also
# find the fourth word across the two halves of `EmptyResult`.
FORBIDDEN = re.compile(
    "|".join(form for word in BRITISH for form in (word, word.capitalize(), word.upper())).encode()
)
METHOD = b"notifications/cancelled"
METHOD_NAME = re.compile(rb"(?<![A-Za-z0-9_])" + METHOD + rb"(?![A-Za-z0-9_])")


def british(name: str, text: bytes) -> list[str]:
    """`name:line: word` for each listed spelling in the text, `name: word` for one in the path."""
    found = [f"{name}: {match[0].decode()}" for match in FORBIDDEN.finditer(name.encode())]
    for number, line in enumerate(text.split(b"\n"), 1):
        for match in FORBIDDEN.finditer(METHOD_NAME.sub(b"", line)):
            found.append(f"{name}:{number}: {match[0].decode()}")
    return found


@pytest.mark.parametrize("word", BRITISH)
def test_the_check_finds_a_word_in_prose_in_a_name_and_in_a_path(word):
    upper, title = word.upper(), word.capitalize()
    text = f"clean\nx {word}.\n{title} x\nMY_{upper}_IDS\ntest_a_{word}_b\nflat{title}Row\n"
    assert british("a.py", text.encode()) == [
        f"a.py:2: {word}",
        f"a.py:3: {title}",
        f"a.py:4: {upper}",
        f"a.py:5: {word}",
        f"a.py:6: {title}",
    ]
    assert british(f"docs/a_{word}.md", b"clean") == [f"docs/a_{word}.md: {word}"]


def test_the_method_name_is_the_only_exception():
    word = METHOD.partition(b"/")[2]
    assert british("a.py", b'{"method": "' + METHOD + b'"}') == []
    for text in (
        word,
        b"requests/" + word,
        b"notifications/" + word.upper(),
        METHOD + b"_late",
        b"my_" + METHOD,
        METHOD + b" " + word,
    ):
        assert len(british("a.py", text)) == 1, text


def test_american_spelling_and_a_name_that_only_looks_british_pass():
    text = b"serialize behavior CATALOG_IDS tire normalized canceled UNLABELED EmptyResult"
    assert british("a.py", text) == []


def test_no_tracked_file_or_path_holds_a_listed_british_spelling():
    files = git_files_or_skip()
    assert files, "git lists no tracked files"
    found = [line for name in files for line in british(name, (ROOT / name).read_bytes())]
    assert not found, "American spelling, in names too; these lines hold a British one:\n" + (
        "\n".join(found)
    )
