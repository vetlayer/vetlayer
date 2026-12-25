"""`is_clean_name`: the rule the tool-list door applies to a name."""

import pytest

from vetlayer.record import MAX_NAME, is_clean_name


@pytest.mark.parametrize(
    "name",
    ["get_tickets", "a", "two words", "x" * MAX_NAME, "a-b.c/d:e", "!~"],
)
def test_clean_names(name):
    assert is_clean_name(name) is True


@pytest.mark.parametrize(
    "name",
    [
        "",
        "x" * (MAX_NAME + 1),
        "a\x1bb",
        "a\nb",
        "a\tb",
        "a<b",
        "a>b",
        "a  b",
        " a",
        "a ",
        "caf\u00e9",
        "a\u00a0b",
        None,
        3,
        b"abc",
        ["a"],
    ],
)
def test_names_that_are_not_clean(name):
    assert is_clean_name(name) is False
