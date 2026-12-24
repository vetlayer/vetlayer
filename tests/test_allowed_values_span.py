"""`allowed_values_span`: where a description lists its allowed values, and agreement with
`lists_allowed_values`, which is true exactly when there is a span."""

import random
import re

import pytest

from tests.test_words import LISTING_FALSE, LISTING_TRUE
from vetlayer.rules.words import allowed_values_span, lists_allowed_values

SLICES = [
    # a comma list, whole or after an opener: first value to last value
    ("Status filter: open, in_progress, done", "open, in_progress, done"),
    ("open, closed, pending", "open, closed, pending"),
    ("open, closed, pending.", "open, closed, pending"),
    ("  open, closed, pending  ", "open, closed, pending"),
    ("The status (open, closed)", "open, closed"),
    ("Mode [fast, slow]", "fast, slow"),
    ("Format: json, csv, or xml.", "json, csv, or xml"),
    ("Mode: fast, slow or auto", "fast, slow or auto"),
    ("Priority: 'low', 'normal', 'high'", "'low', 'normal', 'high'"),
    ('Priority: "low", "normal"', '"low", "normal"'),
    ("Priority: `low`, `high`", "`low`, `high`"),
    ("Kinds: road, mountain; default road", "road, mountain"),
    ("State: open, in_progress, done (default open)", "open, in_progress, done"),
    ("Sort direction: asc, desc.", "asc, desc"),
    ("Must be one of: open, closed, done", "open, closed, done"),
    # an example-marked list is skipped for the next one
    ("Examples: road, mountain. Mode: fast, slow", "fast, slow"),
    # a comma list wins over a slash list and over "one of", wherever each sits
    ("Sort: asc/desc. Format: json, csv", "json, csv"),
    ("Pick one of the usual. Mode: fast, slow", "fast, slow"),
    # a slash list
    ("Sort order (asc/desc).", "asc/desc"),
    ("yes/no", "yes/no"),
    ("  asc/desc  ", "asc/desc"),
    ("open/closed/all.", "open/closed/all"),
    ("Order: 'asc'/'desc'", "'asc'/'desc'"),
    ("Sort by name, asc/desc", "asc/desc"),
    ("Order: asc/desc, default asc", "asc/desc"),
    ("Contact: name/email", "name/email"),
    ("Rating: low/medium/high.\nDefault medium.", "low/medium/high"),
    # a slash list wins over "one of"
    ("Pick one of the usual: asc/desc", "asc/desc"),
    # "one of": to the end of the sentence
    ("Must be one of open, closed or done. Defaults to open.", "open, closed or done"),
    ("Must be one of the supported formats", "the supported formats"),
    ("Sort ONE OF the listed orders", "the listed orders"),
    ("One  of   the values   ;rest", "the values"),
    ("One of the values\nSecond line", "the values"),
    ("one of\nthe values", "the values"),
    ("Mode one of a, b.c; d", "a, b.c"),
    ("Mode one of x. y", "x"),
    ("Mode one of x y   .", "x y"),
    ("Mode, one of :: x", "x"),
    # nothing after "one of" to the end of the sentence: the words themselves
    ("Pick one of", "one of"),
    ("Pick one of:", "one of"),
    ("Pick one of; see the docs", "one of"),
    ("Pick one of. See the docs", "one of"),
    ("Pick one of\nthe docs", "the docs"),
    ("Pick One Of  ", "One Of"),
    # only the first "one of" counts
    ("one of a. one of b", "a"),
    # an example-marked list does not count, so "one of" does
    ("Kinds, e.g.: road, mountain. Pick one of the usual", "the usual"),
]


@pytest.mark.parametrize(("description", "expected"), SLICES)
def test_the_span_slices_the_listed_values(description, expected):
    found = allowed_values_span(description)
    assert found is not None
    assert description[found[0] : found[1]] == expected


def test_offsets_count_code_points_of_the_description_as_written():
    description = "Caf\u00e9 \U0001f600 mode: fast, slow"
    start, end = allowed_values_span(description)
    assert description[start:end] == "fast, slow"
    assert (start, end) == (description.index("fast"), len(description))


@pytest.mark.parametrize("description", LISTING_FALSE)
def test_no_span_where_no_values_are_listed(description):
    assert allowed_values_span(description) is None


@pytest.mark.parametrize("description", LISTING_TRUE)
def test_a_span_where_values_are_listed(description):
    assert allowed_values_span(description) is not None


@pytest.mark.parametrize("description", [d for d, _ in SLICES] + LISTING_TRUE)
def test_a_span_lies_inside_the_description(description):
    start, end = allowed_values_span(description)
    assert 0 <= start < end <= len(description)
    assert description[start:end].strip() == description[start:end]


# ----------------------------------------------------- agreement with a boolean reference

_VALUE_CORE = r"[A-Za-z0-9][A-Za-z0-9_-]{0,23}"
_VALUE = rf"(?:'{_VALUE_CORE}'|\"{_VALUE_CORE}\"|`{_VALUE_CORE}`|{_VALUE_CORE})"
_SLASH_CORE = r"[A-Za-z0-9][A-Za-z0-9_-]{1,23}"
_SLASH_VALUE = rf"(?:'{_SLASH_CORE}'|\"{_SLASH_CORE}\"|`{_SLASH_CORE}`|{_SLASH_CORE})"
_ONE_OF = re.compile(r"\bone\s+of\b", re.IGNORECASE)
_COMMA_LIST_BODY = (
    rf"\s*{_VALUE}(?P<commas>(?:\s*,\s*{_VALUE})+)(?P<alternative>,?\s+or\s+{_VALUE})?"
)
_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"(?:\s*[)\];(]|\s*\.(?=\s|\Z)|\s*\Z)")
_WHOLE_COMMA_LIST = re.compile(_COMMA_LIST_BODY + r"\s*\.?\s*\Z")
_SLASH_RUN = rf"\s*(?P<run>{_SLASH_VALUE}(?:/{_SLASH_VALUE})+)"
_SLASH_AFTER_OPENER = re.compile(_SLASH_RUN + r"(?=[\s,;)\]]|\.(?=\s|\Z)|\Z)")
_WHOLE_SLASH_LIST = re.compile(_SLASH_RUN + r"\s*\.?\s*\Z")
_MEDIA = {"application", "text", "image", "audio", "video", "multipart", "font", "model", "message"}
_FORMAT_LETTERS = re.compile(r"([dmyhs])\1*", re.IGNORECASE)
_NOT_A_CHOICE = {"and/or", "either/or", "input/output", "read/write"}


def reference_lists_allowed_values(description):
    """An independent boolean implementation that the span function must agree with."""

    def after_example(opener):
        before = description[max(0, opener - 20) : opener].lower()
        return any(m in before for m in ("example", "e.g", "such as"))

    def count(found):
        return 1 + found.group("commas").count(",") + (1 if found.group("alternative") else 0)

    def is_choice(run):
        parts = [part.strip("'\"`") for part in run.split("/")]
        if all(part.isdigit() for part in parts):
            return False
        if all(_FORMAT_LETTERS.fullmatch(part) for part in parts):
            return False
        return not ("/".join(parts).lower() in _NOT_A_CHOICE or parts[0].lower() in _MEDIA)

    def has_comma():
        whole = _WHOLE_COMMA_LIST.match(description)
        if whole and count(whole) >= 3:
            return True
        for start in [i + 1 for i, ch in enumerate(description) if ch in ":(["]:
            if _COMMA_LIST.match(description, start) and not after_example(start - 1):
                return True
        return False

    def has_slash():
        whole = _WHOLE_SLASH_LIST.match(description)
        if whole and is_choice(whole.group("run")):
            return True
        for start in [i + 1 for i, ch in enumerate(description) if ch in ":([,"]:
            found = _SLASH_AFTER_OPENER.match(description, start)
            if found and is_choice(found.group("run")) and not after_example(start - 1):
                return True
        return False

    return bool(_ONE_OF.search(description) or has_comma() or has_slash())


@pytest.mark.parametrize("description", LISTING_TRUE + LISTING_FALSE + [d for d, _ in SLICES])
def test_the_boolean_agrees_on_the_known_forms(description):
    assert lists_allowed_values(description) is reference_lists_allowed_values(description)
    assert lists_allowed_values(description) is (allowed_values_span(description) is not None)


PIECES = [
    "one of", "One Of", "oneof", "one  of", ":", "(", ")", "[", "]", ".", ",", ";", "/", "'", '"',
    "`", " ", "  ", "\n", "open", "closed", "'a'", '"b"', "`c`", "or", "and", ", or", "e.g.",
    "example", "such as", "for example", "asc", "desc", "1", "2024", "dd", "mm", "text", "plain",
    "and/or", "read/write", "a-b", "x_y", "name", "email", "\u00e9", "\U0001f600",
    "averyveryverylongvaluewithmorethantwentyfourcharacters",
]  # fmt: skip


def generated(count, seed):
    rng = random.Random(seed)
    for _ in range(count):
        size = rng.randint(0, 14)
        sep = rng.choice(["", " ", " ", "  "])
        yield sep.join(rng.choice(PIECES) for _ in range(size))


def test_the_boolean_agrees_with_the_reference_implementation_on_generated_descriptions():
    listed = 0
    for description in generated(40000, seed=7):
        expected = reference_lists_allowed_values(description)
        span = allowed_values_span(description)
        assert lists_allowed_values(description) is expected, description
        assert (span is not None) is expected, description
        if span is not None:
            listed += 1
            start, end = span
            assert 0 <= start < end <= len(description), description
    assert 2000 < listed < 38000
