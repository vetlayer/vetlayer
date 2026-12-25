"""`tool_class` is the public face of the read/write decision the recorder writes per tool."""

import pytest

from vetlayer.rules.words import read_indicator, tool_class, write_indicator

CASES = [
    ("search_tickets", "", None, "read"),
    ("delete_ticket", "", None, "write"),
    ("ticket_things", "", None, None),
    ("ticket_things", "Deletes the ticket.", None, "write"),
    ("ticket_things", "Get a ticket.", None, "read"),
    ("delete_ticket", "", {"readOnlyHint": True}, "read"),
    ("search_tickets", "", {"destructiveHint": True}, "write"),
    ("confirm_delete", "", None, None),
]


@pytest.mark.parametrize(("name", "description", "annotations", "expected"), CASES)
def test_tool_class(name, description, annotations, expected):
    assert tool_class(name, description, annotations) == expected


@pytest.mark.parametrize(("name", "description", "annotations", "expected"), CASES)
def test_tool_class_agrees_with_the_indicators(name, description, annotations, expected):
    wrote = write_indicator(name, description, annotations) is not None
    read = read_indicator(name, description, annotations) is not None
    assert (expected == "write") == wrote
    assert (expected == "read") == read
