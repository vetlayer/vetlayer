"""Word lists and name logic shared by the rules."""

import pytest

from vetlayer.rules.words import (
    CONFIRM_PARAM_WORDS,
    GENERIC_CONFIRM_OBJECTS,
    PROTOCOL_WORDS,
    READ_WORDS,
    TOKEN_QUALIFIER_WORDS,
    WRITE_WORDS,
    is_confirmation_parameter,
    is_protocol_tool,
    tokens,
    write_indicator,
)

ALL_LISTS = [
    WRITE_WORDS,
    READ_WORDS,
    PROTOCOL_WORDS,
    CONFIRM_PARAM_WORDS,
    TOKEN_QUALIFIER_WORDS,
    GENERIC_CONFIRM_OBJECTS,
]


@pytest.mark.parametrize("words_", ALL_LISTS)
def test_lists_are_frozensets_of_lowercase_words(words_):
    assert isinstance(words_, frozenset)
    assert words_
    assert all(w == w.lower() and w.isalpha() for w in words_)


def test_write_words_are_exactly_the_documented_thirteen():
    assert WRITE_WORDS == {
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


def test_read_write_and_protocol_words_are_disjoint():
    assert not READ_WORDS & WRITE_WORDS
    assert not READ_WORDS & PROTOCOL_WORDS
    assert not WRITE_WORDS & PROTOCOL_WORDS


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("post_tickets", ["post", "tickets"]),
        ("getTicketById", ["get", "ticket", "by", "id"]),
        ("sendHTTPRequest", ["send", "http", "request"]),
        ("tickets.delete", ["tickets", "delete"]),
        ("send-email2", ["send", "email2"]),
        ("", []),
        ("Create ticket.", ["create", "ticket"]),
        ("  __--  ", []),
        ("ConfirmDeleteTicket", ["confirm", "delete", "ticket"]),
        ("delete_ticket_confirm", ["delete", "ticket", "confirm"]),
        ("Ünïcode_Näme", ["ünïcode", "näme"]),
    ],
)
def test_tokens(text, expected):
    assert tokens(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "\x00\x01\x1b[31m",
        "\u202e\u200b",
        "🚲" * 50,
        "a" * 100_000,
        "aB" * 50_000,
        "\n\r\t",
        "\ud800",
    ],
)
def test_tokens_never_raises(text):
    assert isinstance(tokens(text), list)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("propose_delete_ticket", True),
        ("confirm_delete_ticket", True),
        ("delete_ticket_confirm", True),
        ("confirmDeleteTicket", True),
        ("confirm", True),
        ("delete_ticket", False),
        ("confirmation_status", False),
        ("get_proposals", False),
        ("", False),
    ],
)
def test_is_protocol_tool(name, expected):
    assert is_protocol_tool(name) is expected


@pytest.mark.parametrize(
    ("name", "description", "expected"),
    [
        # Step 1: protocol tools are never unconfirmed writes.
        ("propose_delete_ticket", "Delete a ticket.", None),
        ("confirm_order", "Pay for the order.", None),
        # Step 2: the first read or write word in the name decides.
        ("get_post", "Creates a post.", None),
        ("get_update_history", "Updates history.", None),
        ("get_or_create_customer", "Gets or creates a customer.", None),
        ("search_tickets", "Search.", None),
        ("tickets.delete", "", ("delete", "name")),
        ("post_tickets", "", ("post", "name")),
        ("sendEstimate", "", ("send", "name")),
        ("delete_ticket", "Read the ticket.", ("delete", "name")),
        ("tickets_set_priority", "", ("set", "name")),
        # Step 3: description only when the name has no read or write word.
        ("ticket_tool", "Creates or updates a repair ticket.", ("create", "description")),
        ("ticket_tool", "Patches a ticket.", ("patch", "description")),
        ("ticket_tool", "Sets the priority.", ("set", "description")),
        ("ticket_tool", "Posts a comment.", ("post", "description")),
        ("ticket_tool", "Deletes a ticket.", ("delete", "description")),
        ("ticket_tool", "Create a ticket.", ("create", "description")),
        ("ticket_tool", "Summarizes a ticket; set expectations with the customer", None),
        ("ticket_tool", "", None),
        ("ticket_tool", "Summary of a ticket. Then update it.", None),
        ("", "", None),
        ("", "Removes a ticket.", ("remove", "description")),
        # A read word in the name wins over a write-looking description.
        ("list_tickets", "Creates a list.", None),
        # A name with a write word is decided by the name even if the description is a read.
        ("update_ticket", "Get a ticket.", ("update", "name")),
    ],
)
def test_write_indicator(name, description, expected):
    assert write_indicator(name, description) == expected


def test_write_indicator_word_is_always_from_the_list():
    for name, description in [("x", "Creates"), ("delete_x", ""), ("q", "Cancels a thing")]:
        result = write_indicator(name, description)
        assert result is not None
        assert result[0] in WRITE_WORDS
        assert result[1] in {"name", "description"}


@pytest.mark.parametrize(
    "param",
    [
        "confirm",
        "confirm_token",
        "confirmationCode",
        "confirmed",
        "token",
        "proposal_token",
        "approvalToken",
        "approval_token",
        "Confirm",
    ],
)
def test_confirmation_parameters(param):
    assert is_confirmation_parameter(param) is True


@pytest.mark.parametrize(
    "param",
    [
        "page_token",
        "access_token",
        "api_token",
        "next_page_token",
        "idempotency_token",
        "tokens",
        "token_count",
        "ticket_id",
        "",
        "proposal",
        "proposal_id",
        "approval_token_count",
    ],
)
def test_non_confirmation_parameters(param):
    assert is_confirmation_parameter(param) is False
