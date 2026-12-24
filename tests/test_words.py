"""Word lists and name logic shared by the rules."""

import pytest

from vetlayer.rules.words import (
    ACTION_VERBS,
    CALIBRATED_WRITE_WORDS,
    CONFIRM_PARAM_WORDS,
    CORE_WRITE_WORDS,
    DEDUPE_WORDS,
    DESCRIPTION_DUPLICATE_THRESHOLD,
    GENERIC_CONFIRM_OBJECTS,
    HTTP_VERBS,
    IDEMPOTENCY_JOINED,
    IDEMPOTENCY_PREFIX,
    NEUTRAL_VERBS,
    PROTOCOL_WORDS,
    READ_WORDS,
    TOKEN_QUALIFIER_WORDS,
    VERB_GROUPS,
    WRITE_WORDS,
    declares_idempotent,
    description_similarity,
    is_confirmation_parameter,
    is_idempotency_parameter,
    is_protocol_tool,
    lists_allowed_values,
    mirrors_endpoint,
    read_indicator,
    token_spans,
    tokens,
    verb_and_object,
    verb_group,
    write_indicator,
    write_indicator_span,
)

ALL_LISTS = [
    WRITE_WORDS,
    READ_WORDS,
    PROTOCOL_WORDS,
    CONFIRM_PARAM_WORDS,
    TOKEN_QUALIFIER_WORDS,
    GENERIC_CONFIRM_OBJECTS,
    DEDUPE_WORDS,
    IDEMPOTENCY_JOINED,
]


@pytest.mark.parametrize("words_", ALL_LISTS)
def test_lists_are_frozensets_of_lowercase_words(words_):
    assert isinstance(words_, frozenset)
    assert words_
    assert all(w == w.lower() and w.isalpha() for w in words_)


def test_write_words_are_the_core_and_calibrated_verbs():
    assert CORE_WRITE_WORDS == {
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
    assert CALIBRATED_WRITE_WORDS == set(
        "merge push run execute restore archive sync import publish deploy trigger "
        "assign move transition close reopen resolve submit upload invite revoke write".split()
    )
    assert len(CALIBRATED_WRITE_WORDS) == 22
    assert not CORE_WRITE_WORDS & CALIBRATED_WRITE_WORDS
    assert WRITE_WORDS == CORE_WRITE_WORDS | CALIBRATED_WRITE_WORDS


def test_export_is_neither_a_read_nor_a_write():
    assert write_indicator("export_tickets", "") is None
    assert read_indicator("export_tickets", "") is None
    assert write_indicator("ticket_tool", "Exports a list of tickets.") is None
    assert read_indicator("ticket_tool", "Exports a list of tickets.") is None
    assert write_indicator("export_tickets", "", {"destructiveHint": True}) == (
        "destructiveHint",
        "annotations",
    )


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
        ("ticket_tool", "Pa the invoice.", None),
        ("ticket_tool", "Addss the note.", None),
        ("ticket_tool", "Then creates a ticket.", None),
        ("ticket_tool", "Pays the invoice.", ("pay", "description")),
        ("ticket_tool", "Approves a repair.", ("approve", "description")),
        ("ticket_tool", "Adds a note.", ("add", "description")),
        ("ticket_tool", "Searches parts by name.", None),
        ("ticket_tool", "Looks up a part.", None),
        ("", "", None),
        ("", "Removes a ticket.", ("remove", "description")),
        # A read word in the name wins over a write-looking description.
        ("list_tickets", "Creates a list.", None),
        # A name with a write word is decided by the name even if the description is a read.
        ("update_ticket", "Get a ticket.", ("update", "name")),
        # Calibrated verbs decide like core verbs; the first read or write token wins.
        ("get_export", "", None),
        ("export_get", "", None),
        ("export_sync", "", ("sync", "name")),
        ("sync_get", "", ("sync", "name")),
        ("ledger_api_write", "", ("write", "name")),
        ("read_write_log", "", None),
        ("list_workflow_runs", "", None),
        ("search_archive", "", None),
        ("merge_pull_request", "", ("merge", "name")),
        ("runReport", "", ("run", "name")),
        # A token containing `write` is a write word at its position.
        ("overwrite_file", "", ("write", "name")),
        ("overwrite_list", "", ("write", "name")),
        ("list_overwrites", "", None),
        ("get_write_access", "", None),
        ("typewriter_status", "", ("write", "name")),
        ("OverWrite", "", ("write", "name")),
        # A name that hides `write` across a camelCase boundary is still a write.
        ("WRite", "", ("write", "name")),
        ("rewRite", "", ("write", "name")),
        ("get_wRite", "", None),
        ("rewriteDocument", "", ("write", "name")),
        ("filewriter_append", "", ("write", "name")),
        ("overwrite_file", "Lists files.", ("write", "name")),
        ("OVERWRITE", "", ("write", "name")),
        ("get_overwrite", "", None),
        ("ticket_tool", "Overwrites a file.", None),
    ],
)
def test_write_indicator(name, description, expected):
    assert write_indicator(name, description) == expected


def test_idempotent_hint_leaves_a_write_found_by_its_name_a_write():
    assert write_indicator("delete_order", "", {"idempotentHint": True}) == ("delete", "name")


def test_idempotent_hint_leaves_a_write_found_by_its_description_a_write():
    assert write_indicator("order_tool", "Deletes an order.", {"idempotentHint": True}) == (
        "delete",
        "description",
    )


def test_write_indicator_word_is_always_from_the_list():
    for name, description in [
        ("x", "Creates"),
        ("delete_x", ""),
        ("q", "Cancels a thing"),
        ("overwrite_x", ""),
    ]:
        result = write_indicator(name, description)
        assert result is not None
        assert result[0] in WRITE_WORDS
        assert result[1] in {"name", "description"}
    assert write_indicator("x", "", {"destructiveHint": True}) == ("destructiveHint", "annotations")


@pytest.mark.parametrize(
    ("description", "word"),
    [
        ("Pushes a branch.", "push"),
        ("Publishes a page.", "publish"),
        ("Syncs the stock.", "sync"),
        ("Archives a ticket.", "archive"),
        ("Merges two tickets.", "merge"),
        ("Resolves a ticket.", "resolve"),
        ("Closes a ticket.", "close"),
        ("Moves a ticket.", "move"),
        ("Executes a plan.", "execute"),
        ("Restores a ticket.", "restore"),
        ("Revokes a key.", "revoke"),
        ("Invites a customer.", "invite"),
        ("Triggers a build.", "trigger"),
        ("Deploys a build.", "deploy"),
        ("Assigns a mechanic.", "assign"),
        ("Submits a form.", "submit"),
        ("Uploads a photo.", "upload"),
        ("Imports a list.", "import"),
        ("Runs a report.", "run"),
        ("Reopens a ticket.", "reopen"),
        ("Transitions a ticket.", "transition"),
        ("Writes a note.", "write"),
    ],
)
def test_write_indicator_description_inflections_of_calibrated_verbs(description, word):
    assert write_indicator("ticket_tool", description) == (word, "description")
    assert read_indicator("ticket_tool", description) is None


@pytest.mark.parametrize("word", sorted(CALIBRATED_WRITE_WORDS))
def test_every_calibrated_verb_is_a_write_in_a_name_and_a_description(word):
    assert write_indicator(f"{word}_ticket", "") == (word, "name")
    assert write_indicator(f"ticket_{word}", "") == (word, "name")
    assert write_indicator("ticket_tool", f"{word.capitalize()} a ticket.") == (word, "description")
    assert read_indicator(f"{word}_ticket", "") is None


def tool_annotations(**hints):
    return hints


READ_LOOKING = "get_orders"
WRITE_LOOKING = "delete_order"
NEUTRAL = "order_tool"
PROTOCOL = "propose_delete_order"
NAMES = [READ_LOOKING, WRITE_LOOKING, NEUTRAL, PROTOCOL, "overwrite_order", ""]
JUNK = ["true", "True", 1, 0, "false", None, [], [True], {}, {"x": True}, 1.0]
ANNOTATIONS = [
    None,
    {},
    {"title": "x"},
    {"readOnlyHint": True},
    {"readOnlyHint": False},
    {"destructiveHint": True},
    {"destructiveHint": False},
    {"readOnlyHint": True, "destructiveHint": True},
    {"readOnlyHint": False, "destructiveHint": True},
    {"readOnlyHint": True, "destructiveHint": False},
    {"readOnlyHint": False, "destructiveHint": False},
    *({"readOnlyHint": junk} for junk in JUNK),
    *({"destructiveHint": junk} for junk in JUNK),
    *({"readOnlyHint": junk, "destructiveHint": junk} for junk in JUNK),
    "readOnlyHint",
    ["readOnlyHint"],
    True,
    7,
]


@pytest.mark.parametrize(
    ("name", "annotations", "expected_write", "expected_read"),
    [
        # readOnlyHint true is a read, whatever the name says.
        (WRITE_LOOKING, {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        (NEUTRAL, {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        (READ_LOOKING, {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        ("overwrite_order", {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        # Both true: read.
        (
            NEUTRAL,
            {"readOnlyHint": True, "destructiveHint": True},
            None,
            ("readOnlyHint", "annotations"),
        ),
        # destructiveHint true is a write, whatever the name says.
        (READ_LOOKING, {"destructiveHint": True}, ("destructiveHint", "annotations"), None),
        (NEUTRAL, {"destructiveHint": True}, ("destructiveHint", "annotations"), None),
        (WRITE_LOOKING, {"destructiveHint": True}, ("destructiveHint", "annotations"), None),
        (
            READ_LOOKING,
            {"readOnlyHint": False, "destructiveHint": True},
            ("destructiveHint", "annotations"),
            None,
        ),
        # Annotations win over the protocol words in a name.
        (PROTOCOL, {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        (PROTOCOL, {"destructiveHint": True}, ("destructiveHint", "annotations"), None),
        (
            PROTOCOL,
            {"readOnlyHint": True, "destructiveHint": True},
            None,
            ("readOnlyHint", "annotations"),
        ),
        ("confirm_get_order", {"readOnlyHint": True}, None, ("readOnlyHint", "annotations")),
        # A protocol tool with no deciding hint is neither.
        (PROTOCOL, None, None, None),
        (PROTOCOL, {}, None, None),
        (PROTOCOL, {"readOnlyHint": False, "destructiveHint": False}, None, None),
        (PROTOCOL, {"destructiveHint": "true"}, None, None),
        # No signal: words decide.
        (WRITE_LOOKING, {"readOnlyHint": False}, ("delete", "name"), None),
        (READ_LOOKING, {"destructiveHint": False}, None, ("get", "name")),
        (WRITE_LOOKING, {"destructiveHint": False}, ("delete", "name"), None),
        (READ_LOOKING, {"readOnlyHint": False}, None, ("get", "name")),
        (NEUTRAL, {"readOnlyHint": False}, None, None),
        (NEUTRAL, {"destructiveHint": False}, None, None),
        (NEUTRAL, {"destructiveHint": "true"}, None, None),
        (NEUTRAL, {"readOnlyHint": "true"}, None, None),
        (NEUTRAL, {"destructiveHint": 1}, None, None),
        (NEUTRAL, {"readOnlyHint": 1}, None, None),
        (WRITE_LOOKING, {"readOnlyHint": "true"}, ("delete", "name"), None),
        (WRITE_LOOKING, {"readOnlyHint": 1}, ("delete", "name"), None),
        (READ_LOOKING, {"destructiveHint": [True]}, None, ("get", "name")),
        (WRITE_LOOKING, None, ("delete", "name"), None),
        (WRITE_LOOKING, {}, ("delete", "name"), None),
        (WRITE_LOOKING, "readOnlyHint", ("delete", "name"), None),
        (WRITE_LOOKING, ["readOnlyHint"], ("delete", "name"), None),
        (WRITE_LOOKING, True, ("delete", "name"), None),
    ],
)
def test_annotations_come_first(name, annotations, expected_write, expected_read):
    assert write_indicator(name, "", annotations) == expected_write
    assert read_indicator(name, "", annotations) == expected_read


def test_annotations_beat_the_description_too():
    assert write_indicator("ticket_tool", "Deletes a ticket.", {"readOnlyHint": True}) is None
    assert read_indicator("ticket_tool", "Lists tickets.", {"destructiveHint": True}) is None
    assert read_indicator("ticket_tool", "Deletes.", {"readOnlyHint": True}) == (
        "readOnlyHint",
        "annotations",
    )


@pytest.mark.parametrize("annotations", ANNOTATIONS, ids=repr)
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("description", ["", "Gets a ticket.", "Deletes a ticket."])
def test_annotation_grid_never_both_and_words_are_known(name, description, annotations):
    write = write_indicator(name, description, annotations)
    read = read_indicator(name, description, annotations)
    assert write is None or read is None
    if write is not None:
        assert write[0] in WRITE_WORDS | {"destructiveHint"}
        assert write[1] in {"name", "description", "annotations"}
        assert (write[1] == "annotations") == (write[0] == "destructiveHint")
    if read is not None:
        assert read[0] in READ_WORDS | {"readOnlyHint"}
        assert read[1] in {"name", "description", "annotations"}
        assert (read[1] == "annotations") == (read[0] == "readOnlyHint")
    if is_protocol_tool(name):
        # Only the annotations decide for a protocol tool.
        assert all(result is None or result[1] == "annotations" for result in (write, read))


@pytest.mark.parametrize(
    ("name", "description", "expected"),
    [
        ("propose_get_ticket", "Get a ticket.", None),
        ("confirm_show_order", "Show the order.", None),
        ("get_ticket", "", ("get", "name")),
        ("searchTickets", "", ("search", "name")),
        ("tickets.list", "", ("list", "name")),
        ("get_post", "Gets a post.", ("get", "name")),
        ("post_get_history", "Posts history.", None),
        ("delete_ticket", "Read the ticket.", None),
        ("ticket_tool", "Lists open tickets.", ("list", "description")),
        ("ticket_tool", "Searches parts by name.", ("search", "description")),
        ("ticket_tool", "Fetches a ticket.", ("fetch", "description")),
        ("ticket_tool", "Describes the repair.", ("describe", "description")),
        ("ticket_tool", "Show a ticket.", ("show", "description")),
        ("ticket_tool", "Then lists tickets.", None),
        ("ticket_tool", "Quer tickets.", None),
        ("ticket_tool", "Getss a ticket.", None),
        ("ticket_tool", "Queries tickets.", ("query", "description")),
        ("ticket_tool", "Finds a ticket.", ("find", "description")),
        ("ticket_tool", "Retrieves a ticket.", ("retrieve", "description")),
        ("ticket_tool", "Looks at a ticket.", None),
        ("ticket_tool", "Pays the invoice.", None),
        ("ticket_tool", "Approves a repair.", None),
        ("ticket_tool", "Patches a ticket.", None),
        ("ticket_tool", "Sets the priority.", None),
        ("ticket_tool", "Posts a comment.", None),
        ("ticket_tool", "Creates a ticket; read it later.", None),
        ("ticket_tool", "The ticket tool reads tickets.", None),
        ("ticket_tool", "", None),
        ("", "", None),
        ("ticket_status", "Open tickets.", None),
        ("get_export", "", ("get", "name")),
        ("get_sync", "", ("get", "name")),
        ("export_get", "", ("get", "name")),
        ("export_tickets", "", None),
        ("export_tickets", "Exports tickets.", None),
        ("read_write_log", "", ("read", "name")),
        ("overwrite_file", "Lists files.", None),
        ("ticket_tool", "Writes a note.", None),
    ],
)
def test_read_indicator(name, description, expected):
    assert read_indicator(name, description) == expected


def test_read_indicator_word_is_always_from_the_list():
    for name, description in [("x", "Lists"), ("get_x", ""), ("q", "Searches a thing")]:
        result = read_indicator(name, description)
        assert result is not None
        assert result[0] in READ_WORDS
        assert result[1] in {"name", "description"}


@pytest.mark.parametrize("name", ["get_ticket", "delete_ticket", "ticket_tool", "", "propose_get"])
@pytest.mark.parametrize(
    "description",
    ["", "Gets a ticket.", "Deletes a ticket.", "Use this when asked.", "Lists, then creates."],
)
def test_a_tool_is_never_both_a_read_and_a_write(name, description):
    assert read_indicator(name, description) is None or write_indicator(name, description) is None


@pytest.mark.parametrize(
    ("name", "description"),
    [("propose_delete_ticket", "Delete."), ("confirm_get_order", "Gets."), ("t", "")],
)
def test_protocol_tools_and_verbless_tools_are_neither(name, description):
    assert read_indicator(name, description) is None
    assert write_indicator(name, description) is None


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


def test_verb_groups_are_disjoint_and_within_the_verb_lists():
    seen: set[str] = set()
    for group in VERB_GROUPS:
        assert isinstance(group, frozenset)
        assert len(group) >= 2
        assert group <= ACTION_VERBS
        assert not group & seen
        seen |= group


def test_verb_groups_are_the_documented_six():
    assert set(VERB_GROUPS) == {
        frozenset(
            {"get", "list", "fetch", "retrieve", "read", "show", "view", "search", "find"}
            | {"query", "lookup"}
        ),
        frozenset({"create", "add", "post"}),
        frozenset({"update", "put", "patch", "set"}),
        frozenset({"delete", "remove"}),
        frozenset({"run", "execute", "trigger"}),
        frozenset({"close", "resolve"}),
    }


def test_action_verbs_are_the_reads_the_writes_and_the_neutral_verbs():
    assert NEUTRAL_VERBS == {"export"}
    assert ACTION_VERBS == READ_WORDS | WRITE_WORDS | NEUTRAL_VERBS
    assert not NEUTRAL_VERBS & (READ_WORDS | WRITE_WORDS)


def test_every_other_calibrated_verb_is_its_own_group():
    grouped = set().union(*VERB_GROUPS)
    for verb in sorted(ACTION_VERBS - grouped):
        assert verb_group(verb) == frozenset({verb})
    assert verb_group("trigger") == verb_group("run") == frozenset({"run", "execute", "trigger"})
    assert verb_group("resolve") == frozenset({"close", "resolve"})
    assert "reopen" not in verb_group("close")
    assert "export" not in verb_group("import")


def test_verb_group_returns_the_group_or_a_singleton():
    assert "list" in verb_group("get")
    assert verb_group("add") == frozenset({"create", "add", "post"})
    assert verb_group("count") == frozenset({"count"})
    assert verb_group("send") == frozenset({"send"})
    assert verb_group("zzz") == frozenset({"zzz"})


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("get_tickets", ("get", ("tickets",))),
        ("get_ticket_by_id", ("get", ("by", "id", "ticket"))),
        ("tickets.delete", ("delete", ("tickets",))),
        ("getTicketById", ("get", ("by", "id", "ticket"))),
        ("ticket_list_all", ("list", ("all", "ticket"))),
        ("get_list", ("get", ("list",))),
        ("delete", ("delete", ())),
        ("get_export", ("get", ("export",))),
        ("close_ticket", ("close", ("ticket",))),
        ("export_tickets", ("export", ("tickets",))),
        ("sync_search_console", ("sync", ("console", "search"))),
        ("ticket_run", ("run", ("ticket",))),
        ("reopen_ticket", ("reopen", ("ticket",))),
        ("archive_ticket", ("archive", ("ticket",))),
        ("export_get", ("export", ("get",))),
        ("ticket_overwrite", None),
        ("ticket_overview", None),
        ("", None),
        ("___", None),
    ],
)
def test_verb_and_object(name, expected):
    assert verb_and_object(name) == expected


def test_verb_and_object_does_not_stem():
    assert verb_and_object("get_ticket") != verb_and_object("list_tickets")
    assert verb_and_object("get_ticket")[1] == ("ticket",)


def test_description_threshold():
    assert DESCRIPTION_DUPLICATE_THRESHOLD == 0.9


def test_description_similarity():
    assert description_similarity("Get the tickets.", "get the TICKETS") == 1.0
    assert description_similarity("alpha beta", "gamma delta") == 0.0
    assert description_similarity("", "alpha") == 0.0
    assert description_similarity("alpha", "") == 0.0
    assert description_similarity("", "") == 0.0
    assert description_similarity("!!!", "alpha") == 0.0
    assert description_similarity("a b c d", "a b c e") == pytest.approx(3 / 5)
    assert description_similarity("a b c d", "a b") == pytest.approx(0.5)
    assert description_similarity("a a a b", "a b") == 1.0


def test_description_similarity_is_symmetric():
    a, b = "list open tickets by status", "list tickets for a customer"
    assert description_similarity(a, b) == description_similarity(b, a)


LISTING_TRUE = [
    "Status filter: open, in_progress, done",
    "open, closed, pending",
    "open, closed, pending.",
    "The status (open, closed)",
    "Sort direction: asc, desc.",
    "Format: json, csv or xml",
    "Format: json, csv, or xml.",
    "Priority: 'low', 'normal', 'high'",
    'Priority: "low", "normal"',
    "Priority: `low`, `high`",
    "Must be one of the supported formats",
    "ONE OF: asc, desc",
    "One of: asc, desc",
    "Sort order, asc/desc",
    "Scope (open/closed/all).",
    "State: open, in_progress, done (default open)",
    "Mode [fast, slow]",
    "Kinds: road, mountain; default road",
    "Pick: a-b, c_d, 7",
    "Order: asc/desc, default asc",
    "Order: asc/desc; default asc",
    "State [open/closed]",
    "Rating: low/medium/high.\nDefault medium.",
    "Label: red, green",
    "yes/no",
    "Mode: fast, slow or auto",
    "Order:asc/desc",
    "Mode: fast/slow",
    "open/closed/all.",
    "Sort ONE OF the listed orders",
    "Order: 'asc'/'desc'",
    'Order: "asc"/"desc"',
    "Order: `asc`/`desc`",
    "Order: [asc/desc]",
    "Order (asc/desc)",
    "  asc/desc  ",
    "Sort by name, asc/desc",
    # The marker starts more than 20 characters before the opener, outside the window.
    "Mode, example of the usage and go: asc/desc",
    "Mode, example of the usage and go: asc, desc",
    # The marker starts 21 characters before the opener, one outside the window.
    "Mode, example of the usages: asc/desc",
    "Mode, example of the usages: asc, desc",
    "Contact: name/email",
]
LISTING_FALSE = [
    "",
    "Ticket number as printed on the repair tag, for example T-1042.",
    "Customer number, for example C-17.",
    "Kind of bike, for example road, mountain or cargo.",
    "Comment text, one or two sentences.",
    "What the customer reports, in a sentence.",
    "Cursor from the previous page; leave out for the first page.",
    "Phone number or part of the customer's name.",
    "Short description of the repair, for example Flat front tyre.",
    "Examples: road, mountain",
    "Bike kinds such as: road, mountain",
    "Bike kinds, e.g.: road, mountain",
    "Date as mm/dd/yyyy",
    "Date as dd/mm/yy or hh/mm/ss",
    "Content type, text/plain by default",
    "Content type: application/json",
    "Path under /var/log/shop",
    "Callback address, https://shop.example/hooks/ticket",
    "Ratio 1/2",
    "Name and/or phone",
    "Either/or",
    "Workflow state of the ticket.",
    "Phone number, including the area code",
    "Tags for the ticket",
    "Only one value",
    "Mode: fast",
    "Mode: fast, a-very-long-value-with-more-than-24-characters",
    "Mode: fast, slow at times",
    "Versions 1.2, 1.3",
    "Mode: fast. slow, medium",
    "Versions: see the examples. Mode: fast, slow",
    "See open/closed.txt for details",
    "one off",
    "Mode: 'fast\", slow",
    "  open, closed",
    "Mode: fast and slow",
    "Mode: fast or slow.",
    "Phone or email",
    "Phone or email.",
    "Name and surname",
    "Contact: phone or email",
    "Format: json or csv",
    "asc or desc",
    "City, state",
    "Latitude, longitude",
    "Width, height",
    "Street, city and state.",
    "Supported: road, mountain and cargo",
    "IDs, comma-separated",
    "start,end",
    "N/A",
    "km/h",
    "A/B test name",
    "input/output mode",
    "read/write access level",
    "Search by name/email",
    "Customer first/last name",
    "Repository in owner/repo form",
    "Time zone, e.g. Europe/Berlin",
    "IANA time zone such as America/New_York",
    "Branch name such as feature/brakes",
    "Relative path, for example docs/readme",
    "Return the item's created/updated timestamp",
    "Either open/closed",
    "Pages 10/20",
    "Pages: 10/20",
    "Pages: '10'/'20'",
    "Content type: image/png",
    "Mode: fast, slow.txt",
    "Mode: asc/a-very-long-value-with-more-than-24-characters",
    "Mode: asc/desc-and-then-some-more-text-here-and-more",
    "Pickup/delivery method",
    "name/email of the customer",
    "Date: mm/dd/yyyy",
    "Mode: asc/desc.txt",
    # The marker starts exactly 20 characters before the opener, inside the window.
    "Mode, example of the usage: asc/desc",
    "Mode, example of the usage: asc, desc",
]


@pytest.mark.parametrize(
    ("description", "expected"),
    [(d, True) for d in LISTING_TRUE] + [(d, False) for d in LISTING_FALSE],
)
def test_lists_allowed_values(description, expected):
    assert lists_allowed_values(description) is expected


def test_idempotency_vocabulary():
    assert IDEMPOTENCY_PREFIX == "idempoten"
    assert DEDUPE_WORDS == {"dedupe", "dedup", "deduplication"}
    assert IDEMPOTENCY_JOINED == {"requestid", "clienttoken", "clientrequesttoken", "dedupekey"}


@pytest.mark.parametrize(
    ("param", "expected"),
    [
        ("idempotency_key", True),
        ("idempotencyKey", True),
        ("Idempotency-Key", True),
        ("idempotency_token", True),
        ("request_id", True),
        ("requestId", True),
        ("client_token", True),
        ("clientToken", True),
        ("dedupe_key", True),
        ("dedup_id", True),
        ("idempotent", True),
        ("deduplication_id", True),
        ("idempotence_key", True),
        ("idempotencykey", True),
        ("IdempotencyToken", True),
        ("client_request_token", True),
        ("ClientRequestToken", True),
        ("requestid", True),
        ("clienttoken", True),
        ("dedupekey", True),
        ("parent_idempotency_key", True),
        ("skip_dedupe", True),
        ("nonidempotent_mode", False),
        ("deduplicate_results", False),
        ("id", False),
        ("requestidentity", False),
        ("X-Request-Id", False),
        ("client_id", False),
        ("request", False),
        ("token", False),
        ("confirm_token", False),
        ("page_token", False),
        ("access_token", False),
        ("ticket_id", False),
        ("parent_request_id", False),
        ("request_identifier", False),
        ("client_token_id", False),
        ("key", False),
        ("", False),
    ],
)
def test_is_idempotency_parameter(param, expected):
    assert is_idempotency_parameter(param) is expected


def test_http_verbs_are_exactly_these_six():
    assert HTTP_VERBS == {"get", "post", "put", "patch", "delete", "list"}


@pytest.mark.parametrize(
    "name",
    [
        "get_tickets",
        "getTickets",
        "list-tickets",
        "put_ticket_by_id",
        "deleteTicketById",
        "post_ticket",
        "patch_customer",
        "DELETE_PART",
        "get_part_by_id",
        "list.parts",
        "get_by",
        "get_2",
    ],
)
def test_mirrors_endpoint_true(name):
    assert mirrors_endpoint(name) is True


@pytest.mark.parametrize(
    "name",
    [
        "post_ticket_comments",
        "search_tickets",
        "get",
        "get_ticket_by_name",
        "ticket_get",
        "get_ticket_by_id_v2",
        "get_ticket_by",
        "get_by_id",
        "find_ticket",
        "cancel_ticket",
        "propose_get_ticket",
        "get_ticket_by_id_and_status",
        "list_open_tickets",
        "getTicketCommentsById",
        "",
        "tickets",
        "get_ticket_2",
    ],
)
def test_mirrors_endpoint_false(name):
    assert mirrors_endpoint(name) is False


# --- spans -----------------------------------------------------------------------------------

SPAN_STRINGS = [
    "",
    "delete_ticket",
    "bulkDeleteTickets",
    "get-ticket-by-id",
    "tickets.cancel",
    "HTMLParser",
    "getHTTPResponse2Go",
    "v2Delete9",
    "__a__b__",
    "caf\u00e9_Rue",
    "\u0130stanbul_Delete",
    "\u03a3\u03a3 \u03c3",
    "\u00df\u1e9e",
    "a\u0301b",
    "delete_ticket\x1b[2K",
    "a\u202eb\u2028c",
    "q\"uo'te",
    "</script><b>",
    "\U0001f600 add \U0001f600",
    "wRite",
    "OVERWRITE_list",
    "Deletes the ticket.",
]


@pytest.mark.parametrize("text", SPAN_STRINGS)
def test_token_spans_cover_the_characters_each_token_was_made_from(text):
    spans = token_spans(text)
    assert [token for token, _, _ in spans] == tokens(text)
    previous_end = 0
    for token, start, end in spans:
        assert previous_end <= start < end <= len(text)
        assert text[start:end].lower() == token
        previous_end = end


def test_token_spans_of_camel_case_and_separators():
    assert token_spans("bulkDeleteTickets") == [
        ("bulk", 0, 4),
        ("delete", 4, 10),
        ("tickets", 10, 17),
    ]
    assert token_spans("--a_B9--") == [("a", 2, 3), ("b9", 4, 6)]
    assert token_spans("") == []


def test_token_spans_of_a_letter_whose_lowercase_is_longer_are_the_letters_as_written():
    # "\u0130".lower() is two code points, so a span is counted in the text as written.
    assert token_spans("\u0130x") == [("i\u0307x", 0, 2)]


@pytest.mark.parametrize(
    ("name", "description", "annotations", "expected"),
    [
        ("ticket_delete", "", None, ("delete", "name", 7, 13)),
        ("delete_ticket", "", None, ("delete", "name", 0, 6)),
        ("bulkDeleteTickets", "", None, ("delete", "name", 4, 10)),
        ("delete-ticket", "", None, ("delete", "name", 0, 6)),
        ("get_export", "", None, None),
        ("overwrite_list", "", None, ("write", "name", 4, 9)),
        ("wRite", "", None, ("write", "name", 0, 5)),
        ("reWRITEr", "", None, ("write", "name", 2, 7)),
        ("XMLWrite", "", None, ("write", "name", 3, 8)),
        ("WRITE", "", None, ("write", "name", 0, 5)),
        ("a_FileWriter", "", None, ("write", "name", 6, 11)),
        ("ticket_tool", "Deletes the ticket.", None, ("delete", "description", 0, 7)),
        ("ticket_tool", "  Patches the ticket.", None, ("patch", "description", 2, 9)),
        ("ticket_tool", "Restore it", None, ("restore", "description", 0, 7)),
        ("x", "", {"destructiveHint": True}, ("destructiveHint", "annotations", None, None)),
        ("get_x", "", {"destructiveHint": True}, ("destructiveHint", "annotations", None, None)),
        ("delete_x", "", {"readOnlyHint": True}, None),
        ("propose_delete", "", None, None),
        ("ticket_tool", "Lists the tickets.", None, None),
    ],
)
def test_write_indicator_span(name, description, annotations, expected):
    assert write_indicator_span(name, description, annotations) == expected
    plain = write_indicator(name, description, annotations)
    assert (plain is None) == (expected is None)
    if expected:
        assert plain == expected[:2]


def _served_pieces():
    import json
    from pathlib import Path

    fixtures = Path(__file__).resolve().parent / "fixtures"
    for path in [
        fixtures / "bikeshop.json",
        fixtures / "r9" / "bad.json",
        fixtures / "r9" / "clean.json",
        fixtures / "r11" / "bad.json",
        fixtures / "r11" / "clean.json",
    ]:
        for served in json.loads(path.read_text(encoding="utf-8"))["tools"]:
            yield (
                served["name"],
                served.get("description") or "",
                served.get("annotations"),
            )
    for text in SPAN_STRINGS:
        yield text, "", None
        yield "ticket_tool", text, None
        yield text, text, None


@pytest.mark.parametrize(("name", "description", "annotations"), list(_served_pieces()))
def test_write_indicator_span_agrees_with_write_indicator(name, description, annotations):
    plain = write_indicator(name, description, annotations)
    spanned = write_indicator_span(name, description, annotations)
    assert (plain is None) == (spanned is None)
    if plain is None:
        return
    word, where, start, end = spanned
    assert (word, where) == plain
    if where == "annotations":
        assert start is None and end is None
        return
    text = name if where == "name" else description
    assert 0 <= start < end <= len(text)


@pytest.mark.parametrize(
    ("annotations", "expected"),
    [
        ({"idempotentHint": True}, True),
        ({"idempotentHint": False}, False),
        ({"idempotentHint": "true"}, False),
        ({"idempotentHint": 1}, False),
        ({"readOnlyHint": True}, False),
        ({}, False),
        (None, False),
        (["idempotentHint"], False),
        ("idempotentHint", False),
    ],
)
def test_declares_idempotent_only_for_the_boolean_true(annotations, expected):
    assert declares_idempotent(annotations) is expected
