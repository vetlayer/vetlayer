"""R11: writes are idempotent."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.render import build_report
from vetlayer.rules import Evidence, run
from vetlayer.rules.r11 import RULE
from vetlayer.rules.words import CALIBRATED_WRITE_WORDS
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TAIL = (
    " with no idempotency key: add an idempotency key parameter, "
    "so a retried call does not repeat the write"
)
ACCEPTED = [
    "idempotency_key",
    "idempotencyKey",
    "Idempotency-Key",
    "idempotency_token",
    "request_id",
    "requestId",
    "client_token",
    "clientToken",
    "dedupe_key",
    "dedup_id",
    "idempotence_key",
    "ClientRequestToken",
    "requestid",
]


def message(word, where="name"):
    return f'looks like a write ("{word}" in its {where})' + TAIL


def text():
    return {"type": "string"}


ROWS = [
    pytest.param(
        [tool("delete_ticket", "", {"ticket_id": text()})],
        [("delete_ticket", "warning", message("delete"))],
        id="write-without-key",
    ),
    *(
        pytest.param(
            [tool("delete_ticket", "", {"ticket_id": text(), key: text()})],
            [],
            id=f"accepted-{key}",
        )
        for key in ACCEPTED
    ),
    pytest.param([tool("get_ticket", "", {"ticket_id": text()})], [], id="read"),
    pytest.param([tool("propose_delete_ticket", "", {})], [], id="propose-tool"),
    pytest.param([tool("confirm_delete_ticket", "", {})], [], id="confirm-tool"),
    pytest.param([tool("ticket_status", "", {})], [], id="neither-read-nor-write"),
    pytest.param(
        [tool("ticket_note", "Adds a note to a ticket.", {"note": text()})],
        [("ticket_note", "warning", message("add", "description"))],
        id="write-by-description-only",
    ),
    pytest.param(
        [tool("ticket_note", "Adds a note.", {"idempotency_key": text()})],
        [],
        id="write-by-description-with-key",
    ),
    pytest.param(
        [tool("updateTicket", "", {"confirm_token": text()})],
        [("updateTicket", "warning", message("update"))],
        id="confirmation-is-not-a-key",
    ),
    pytest.param(
        [tool("delete_ticket", "", {"page_token": text(), "access_token": text()})],
        [("delete_ticket", "warning", message("delete"))],
        id="other-tokens-are-not-a-key",
    ),
    pytest.param(
        [tool("delete_ticket", "", {"confirm_token": text(), "request_id": text()})],
        [],
        id="confirmation-and-key",
    ),
    pytest.param(
        [
            tool(
                "delete_ticket",
                "",
                {
                    "options": {
                        "type": "object",
                        "properties": {"idempotency_key": text(), "request_id": text()},
                    }
                },
            )
        ],
        [("delete_ticket", "warning", message("delete"))],
        id="nested-key-is-not-a-top-level-key",
    ),
    pytest.param(
        [tool("delete_ticket", "", ["request_id"])],
        [("delete_ticket", "warning", message("delete"))],
        id="properties-a-list",
    ),
    pytest.param(
        [tool("delete_ticket", "", {1: text(), None: text()})],
        [("delete_ticket", "warning", message("delete"))],
        id="non-string-keys",
    ),
    pytest.param(
        [tool("delete_ticket", "")], [("delete_ticket", "warning", message("delete"))], id="none"
    ),
    pytest.param(
        [
            tool("send_estimate", "", {"estimate_id": text()}),
            tool("get_estimate", "", {}),
            tool("cancel_ticket", "", {"requestId": text()}),
            tool("pay_invoice", "", {}),
        ],
        [
            ("send_estimate", "warning", message("send")),
            ("pay_invoice", "warning", message("pay")),
        ],
        id="surface-order-one-per-tool",
    ),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_idempotency_table(tools, expected):
    findings = RULE.check(surface(*tools))
    assert [(f.tool, f.severity, f.message) for f in findings] == expected


def test_fixtures():
    bad = RULE.check(load_file(FIXTURES / "r11" / "bad.json"))
    assert [(f.tool, f.severity, f.message) for f in bad] == [
        ("create_ticket", "warning", message("create")),
        ("updateTicketStatus", "warning", message("update")),
        ("ticket_note", "warning", message("add", "description")),
        ("send_estimate", "warning", message("send")),
        ("workshop_cleanup", "warning", ANNOTATION_MESSAGE),
        ("archive_ticket", "warning", message("archive")),
    ]
    for name in ("r11/clean.json", "bikeshop_clean.json"):
        assert RULE.check(load_file(FIXTURES / name)) == []
    shop = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert [(f.tool, f.message) for f in shop] == [
        ("post_tickets", message("post")),
        ("put_ticket_by_id", message("put")),
        ("delete_ticket", message("delete")),
        ("post_ticket_comments", message("post")),
    ]


ANNOTATION_MESSAGE = (
    'looks like a write ("destructiveHint" in its annotations) with no idempotency key: '
    "add an idempotency key parameter, so a retried call does not repeat the write"
)


def found(*tools):
    return [(f.tool, f.message) for f in RULE.check(surface(*tools))]


@pytest.mark.parametrize("word", sorted(CALIBRATED_WRITE_WORDS))
def test_each_calibrated_verb_in_a_name_is_flagged_quoting_the_verb(word):
    assert found(tool(f"{word}_ticket")) == [(f"{word}_ticket", message(word))]
    assert found(tool(f"ticket_{word}", "", {"request_id": text()})) == []


@pytest.mark.parametrize(
    ("name", "word"),
    [
        ("overwrite_file", "write"),
        ("rewriteDocument", "write"),
        ("filewriter_append", "write"),
        ("overwrite_list", "write"),
        ("typewriter_status", "write"),
    ],
)
def test_a_name_containing_write_is_flagged_as_write(name, word):
    assert found(tool(name)) == [(name, message(word))]


def test_export_is_not_a_write_verb_but_a_destructive_hint_still_makes_it_one():
    assert found(tool("export_tickets")) == []
    assert found(tool("ticket_tool", "Exports tickets to a file.")) == []
    assert found(tool("export_tickets", annotations={"destructiveHint": True})) == [
        ("export_tickets", ANNOTATION_MESSAGE)
    ]


@pytest.mark.parametrize("name", ["get_export", "list_workflow_runs", "search_archive"])
def test_read_looking_names_containing_a_calibrated_verb_are_not_flagged(name):
    assert found(tool(name)) == []


ANNOTATION_ROWS = [
    pytest.param("delete_order", {"readOnlyHint": True}, [], id="write-name-read-only-hint"),
    pytest.param(
        "get_orders",
        {"destructiveHint": True},
        [("get_orders", ANNOTATION_MESSAGE)],
        id="read-name-destructive",
    ),
    pytest.param(
        "order_tool",
        {"destructiveHint": True},
        [("order_tool", ANNOTATION_MESSAGE)],
        id="neutral-destructive",
    ),
    pytest.param(
        "order_tool", {"readOnlyHint": True, "destructiveHint": True}, [], id="both-is-read"
    ),
    pytest.param("order_tool", {"readOnlyHint": False}, [], id="read-only-false-no-signal"),
    pytest.param("order_tool", {"destructiveHint": "true"}, [], id="string-no-signal"),
    pytest.param(
        "delete_order",
        {"readOnlyHint": 1},
        [("delete_order", message("delete"))],
        id="read-only-int-leaves-words",
    ),
    pytest.param(
        "confirm_payment_intent",
        {"destructiveHint": True},
        [("confirm_payment_intent", ANNOTATION_MESSAGE)],
        id="protocol-destructive-is-a-write",
    ),
    pytest.param(
        "propose_delete_order", {"readOnlyHint": True}, [], id="protocol-read-only-is-a-read"
    ),
    pytest.param("propose_delete_order", None, [], id="protocol-no-hint-is-neither"),
]


@pytest.mark.parametrize(("name", "annotations", "expected"), ANNOTATION_ROWS)
def test_annotations_decide_first(name, annotations, expected):
    assert found(tool(name, annotations=annotations)) == expected


IDEMPOTENT_ROWS = [
    pytest.param("delete_order", {"idempotentHint": True}, [], id="idempotent-hint-clears-a-write"),
    pytest.param(
        "order_tool",
        {"destructiveHint": True, "idempotentHint": True},
        [],
        id="destructive-and-idempotent-is-quiet",
    ),
    pytest.param(
        "delete_order",
        {"idempotentHint": False},
        [("delete_order", message("delete"))],
        id="idempotent-false-no-signal",
    ),
    pytest.param(
        "delete_order",
        {"idempotentHint": "true"},
        [("delete_order", message("delete"))],
        id="idempotent-string-no-signal",
    ),
    pytest.param(
        "delete_order",
        {"idempotentHint": 1},
        [("delete_order", message("delete"))],
        id="idempotent-int-no-signal",
    ),
    pytest.param(
        "delete_order",
        {"openWorldHint": True},
        [("delete_order", message("delete"))],
        id="idempotent-key-missing-among-other-hints",
    ),
    pytest.param(
        "delete_order", None, [("delete_order", message("delete"))], id="idempotent-no-annotations"
    ),
    pytest.param("get_order", {"idempotentHint": True}, [], id="idempotent-read-is-unchanged"),
    pytest.param(
        "propose_delete_order",
        {"idempotentHint": True},
        [],
        id="idempotent-protocol-tool-is-neither",
    ),
]


@pytest.mark.parametrize(("name", "annotations", "expected"), IDEMPOTENT_ROWS)
def test_idempotent_hint_is_read_only_as_the_boolean_true(name, annotations, expected):
    assert found(tool(name, annotations=annotations)) == expected


def test_a_false_hint_does_not_override_a_key_parameter():
    t = tool("delete_order", "", {"request_id": text()}, annotations={"idempotentHint": False})
    assert found(t) == []


def test_idempotency_parameter_clears_a_destructive_annotated_tool():
    t = tool("order_tool", "", {"idempotency_key": text()}, annotations={"destructiveHint": True})
    assert found(t) == []


def verb_note(word):
    return f'write verb "{word}"'


def key_item(note):
    return Evidence(field="parameter", parameter=None, note=note)


def test_bikeshop_findings_carry_the_verb_and_the_missing_key():
    surf = load_file(FIXTURES / "bikeshop.json")
    expected = {
        "post_tickets": (0, 4, "7 parameters"),
        "put_ticket_by_id": (0, 3, "9 parameters"),
        "delete_ticket": (0, 6, "1 parameter"),
        "post_ticket_comments": (0, 4, "2 parameters"),
    }
    findings = RULE.check(surf)
    assert [f.tool for f in findings] == list(expected)
    for found in findings:
        start, end, count = expected[found.tool]
        assert found.evidence == [
            Evidence(field="name", start=start, end=end, note=verb_note(found.tool[start:end])),
            key_item(f"no idempotency key among {count}"),
        ]
        assert all(item.tool is None for item in found.evidence)


def test_a_description_decided_write_spans_the_first_word():
    [found] = RULE.check(surface(tool("ticket_tool", "Patches the ticket.")))
    assert found.evidence[0] == Evidence(
        field="description", start=0, end=7, note=verb_note("patch")
    )


def test_an_annotation_decided_write_has_no_span():
    [found] = RULE.check(surface(tool("order_tool", annotations={"destructiveHint": True})))
    assert found.evidence[0] == Evidence(field="annotations", note="destructiveHint is true")


def test_a_camel_case_name_spans_the_verb_as_written():
    [found] = RULE.check(surface(tool("bulkDeleteTickets")))
    assert found.evidence[0] == Evidence(field="name", start=4, end=10, note=verb_note("delete"))


@pytest.mark.parametrize(
    ("properties", "note"),
    [
        (None, "no parameters"),
        ({}, "no parameters"),
        ({"a": {}}, "no idempotency key among 1 parameter"),
        ({"a": {}, "b": {}, "c": {}}, "no idempotency key among 3 parameters"),
    ],
)
def test_the_second_item_counts_the_parameters(properties, note):
    [found] = RULE.check(surface(tool("delete_x", properties=properties)))
    assert found.evidence[1] == key_item(note)


def test_the_spans_survive_build_report():
    surf = load_file(FIXTURES / "bikeshop.json")
    report = build_report(surf, run(surf))
    verbs = {"post_tickets": "post", "put_ticket_by_id": "put", "delete_ticket": "delete"}
    seen = 0
    for found in report.findings:
        if found.rule != "R11" or found.tool not in verbs:
            continue
        item = found.evidence[0]
        assert found.tool[item.start : item.end] == verbs[found.tool]
        seen += 1
    assert seen == 3


def test_the_fix_is_the_exact_text_of_the_message_tail():
    found = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert found
    assert {f.fix for f in found} == {
        "add an idempotency key parameter, so a retried call does not repeat the write"
    }
