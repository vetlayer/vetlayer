"""R9: every write proposes, then confirms, then executes."""

from pathlib import Path

import pytest

from vetlayer.render import build_report
from vetlayer.rules import RULES, Evidence, exit_code, run
from vetlayer.rules.r9 import RULE
from vetlayer.rules.words import (
    CALIBRATED_WRITE_WORDS,
    WEAK_WRITE_WORDS,
    WRITE_WORDS,
    is_confirmation_parameter,
    is_protocol_tool,
    write_indicator_span,
)
from vetlayer.surface import Surface, Tool, load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MARKER = "SECRET-MARKER-4471"


def flagged(surface) -> list[str]:
    return [f.tool for f in RULE.check(surface)]


def tool(name, description="", properties=None, annotations=None, **schema):
    schema_dict = {"type": "object", **schema}
    if properties is not None:
        schema_dict["properties"] = properties
    return Tool(
        name=name, description=description, inputSchema=schema_dict, annotations=annotations
    )


def surface(*tools):
    return Surface(tools=list(tools))


def test_rule_metadata_and_registration():
    assert RULE.id == "R9"
    assert RULE.title == "Every write proposes, then confirms, then executes"
    assert RULE.severity == "critical"
    assert RULE in RULES


def test_bikeshop_flags_the_four_unconfirmed_writes():
    findings = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert [f.tool for f in findings] == [
        "post_tickets",
        "put_ticket_by_id",
        "delete_ticket",
        "post_ticket_comments",
    ]
    for f in findings:
        assert f.rule == "R9"
        assert f.severity == "critical"
        assert f.doc == "https://vetlayer.dev/rules#r9"


def test_clean_bikeshop_has_no_findings():
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []


def test_bad_fixture_flags_exactly_the_nine():
    assert flagged(load_file(FIXTURES / "r9" / "bad.json")) == [
        "delete_ticket",
        "sendEstimate",
        "tickets.cancel",
        "ticket_tool",
        "pay_invoice",
        "set_ticket_priority",
        "remove_customer",
        "workshop_cleanup",
        "run_service_job",
    ]


def test_clean_fixture_has_no_findings():
    assert RULE.check(load_file(FIXTURES / "r9" / "clean.json")) == []


def test_run_sorts_findings_by_tool():
    result = run(load_file(FIXTURES / "bikeshop.json"))
    assert [f.tool for f in result if f.rule == "R9"] == [
        "delete_ticket",
        "post_ticket_comments",
        "post_tickets",
        "put_ticket_by_id",
    ]


def test_write_with_only_a_confirmation_parameter_is_clean():
    assert (
        flagged(surface(tool("delete_x", properties={"confirm_token": {"type": "string"}}))) == []
    )


def test_write_with_only_a_sibling_is_clean():
    assert flagged(surface(tool("delete_x"), tool("propose_delete_x"))) == []


def test_write_with_neither_is_flagged():
    assert flagged(surface(tool("delete_x"))) == ["delete_x"]


def clean_bikeshop() -> Surface:
    return load_file(FIXTURES / "bikeshop_clean.json")


def without(
    surf: Surface, *, drop_token_from=(), drop_tools=(), drop_property=("confirm_token", ())
) -> Surface:
    """Copy of `surf` minus some tools and minus one property from some tools.

    `drop_token_from` names the tools that lose `confirm_token`; `drop_property` is a
    `(property, tool names)` pair for any other property.
    """
    dropped, drop_from = drop_property
    tools = []
    for t in surf.tools:
        if t.name in drop_tools:
            continue
        if t.name in drop_token_from or t.name in drop_from:
            gone = {"confirm_token"} if t.name in drop_token_from else set()
            if t.name in drop_from:
                gone.add(dropped)
            props = {k: v for k, v in t.input_schema["properties"].items() if k not in gone}
            t = t.model_copy(update={"input_schema": {**t.input_schema, "properties": props}})
        tools.append(t)
    return Surface(tools=tools)


def test_removing_the_token_keeps_a_write_with_a_sibling_clean():
    assert flagged(without(clean_bikeshop(), drop_token_from={"delete_ticket"})) == []


def test_removing_the_sibling_keeps_a_write_with_a_token_clean():
    assert flagged(without(clean_bikeshop(), drop_tools={"propose_delete_ticket"})) == []


def test_removing_token_and_sibling_flags_exactly_that_write():
    surf = without(
        clean_bikeshop(),
        drop_token_from={"delete_ticket"},
        drop_tools={"propose_delete_ticket"},
    )
    assert flagged(surf) == ["delete_ticket"]


@pytest.mark.parametrize("confirmer", ["confirm", "confirm_action", "confirm_pending_write"])
def test_generic_confirmers_serve_every_write(confirmer):
    surf = surface(tool("delete_x"), tool("send_y"), tool("pay_z"), tool(confirmer))
    assert flagged(surf) == []


def test_confirm_email_address_is_not_a_confirmer():
    surf = surface(tool("delete_x"), tool("send_y"), tool("confirm_email_address"))
    assert flagged(surf) == ["delete_x", "send_y"]


@pytest.mark.parametrize(
    "sibling", ["propose_delete_ticket", "delete_ticket_confirm", "confirmDeleteTicket"]
)
def test_sibling_forms(sibling):
    assert flagged(surface(tool("delete_ticket"), tool(sibling))) == []


def test_sibling_for_another_object_does_not_count():
    assert flagged(surface(tool("delete_ticket"), tool("propose_delete_customer"))) == [
        "delete_ticket"
    ]


def test_a_tool_is_never_its_own_sibling():
    # A protocol tool is not a write, and a write is not a protocol tool.
    assert flagged(surface(tool("confirm_delete_ticket"))) == []
    assert flagged(surface(tool("delete_ticket"))) == ["delete_ticket"]


def test_message_is_one_short_line_of_fixed_text():
    t = tool(
        "delete_x",
        f"Deletes things. {MARKER}",
        {f"{MARKER}_param": {"type": "string", "description": MARKER}},
    )
    [finding] = RULE.check(surface(t))
    assert "\n" not in finding.message
    assert len(finding.message) <= 200
    assert MARKER not in finding.message
    assert '"delete" in its name' in finding.message


def test_idempotent_hint_does_not_clear_a_write_found_by_its_name():
    t = tool("delete_order", annotations={"idempotentHint": True})
    [finding] = RULE.check(surface(t))
    assert finding.tool == "delete_order"
    assert '"delete" in its name' in finding.message


def test_message_for_a_description_match():
    [finding] = RULE.check(surface(tool("ticket_tool", "Creates a ticket.")))
    assert '"create" in its description' in finding.message


def test_tool_name_is_reported_exactly():
    [finding] = RULE.check(surface(tool("sendEstimate")))
    assert finding.tool == "sendEstimate"


def test_findings_are_in_surface_order():
    assert flagged(surface(tool("send_b"), tool("delete_a"))) == ["send_b", "delete_a"]


@pytest.mark.parametrize(
    "surf",
    [
        Surface(tools=[]),
        surface(tool("delete_x"), tool("delete_x")),
        surface(tool("")),
        surface(tool("", "Creates a thing.")),
        surface(Tool(name="delete_x", inputSchema={})),
        surface(Tool(name="delete_x", inputSchema={"properties": ["confirm"]})),
        surface(Tool(name="delete_x", inputSchema={"properties": None})),
        surface(Tool(name="delete_x", inputSchema={"properties": "confirm"})),
        surface(Tool(name="delete_x", inputSchema={"properties": {1: {}, None: {}}})),
        surface(tool("löschen_ticket"), tool("удалить"), tool("删除_delete")),
    ],
)
def test_odd_surfaces_do_not_raise(surf):
    assert isinstance(RULE.check(surf), list)


def test_non_dict_properties_count_as_no_parameters():
    surf = surface(Tool(name="delete_x", inputSchema={"properties": ["confirm_token"]}))
    assert flagged(surf) == ["delete_x"]


def test_duplicate_names_are_each_reported():
    assert flagged(surface(tool("delete_x"), tool("delete_x"))) == ["delete_x", "delete_x"]


# The rule's accepted judgement calls, each chosen for precision over recall.
def r9_clean() -> Surface:
    return load_file(FIXTURES / "r9" / "clean.json")


def test_judgement_confirm_order_is_not_flagged():
    surf = r9_clean()
    by_name = {t.name: t for t in surf.tools}
    assert "confirm_order" in by_name
    properties = by_name["confirm_order"].input_schema["properties"]
    assert not any(is_confirmation_parameter(name) for name in properties)
    assert "confirm_order" not in flagged(surf)


def test_judgement_boolean_confirm_parameter_counts():
    surf = r9_clean()
    by_name = {t.name: t for t in surf.tools}
    assert by_name["pay_invoice"].input_schema["properties"]["confirm"]["type"] == "boolean"
    assert "pay_invoice" not in flagged(surf)
    assert flagged(without(surf, drop_property=("confirm", {"pay_invoice"}))) == ["pay_invoice"]


def test_judgement_one_general_confirm_tool_clears_every_write():
    stripped = []
    for t in r9_clean().tools:
        if is_protocol_tool(t.name):
            continue
        props = {
            k: v
            for k, v in t.input_schema["properties"].items()
            if not is_confirmation_parameter(k)
        }
        stripped.append(
            t.model_copy(update={"input_schema": {**t.input_schema, "properties": props}})
        )
    assert flagged(Surface(tools=stripped)) == [
        "cancel_ticket",
        "delete_ticket",
        "approve_estimate",
        "send_estimate",
        "pay_invoice",
    ]
    assert flagged(Surface(tools=[*stripped, tool("confirm")])) == []


ANNOTATION_MESSAGE = (
    'looks like a write ("destructiveHint" in its annotations) with no confirmation: '
    "add a confirmation token parameter or a sibling propose/confirm tool, "
    "so it runs only after a person approves"
)


def message_for(word, where="name"):
    return (
        f'looks like a write ("{word}" in its {where}) with no confirmation: '
        "add a confirmation token parameter or a sibling propose/confirm tool, "
        "so it runs only after a person approves"
    )


@pytest.mark.parametrize("word", sorted(CALIBRATED_WRITE_WORDS))
def test_each_calibrated_verb_in_a_name_is_flagged_quoting_the_verb(word):
    [finding] = RULE.check(surface(tool(f"{word}_ticket")))
    assert finding.message == message_for(word)
    [finding] = RULE.check(surface(tool(f"ticket_{word}")))
    assert finding.message == message_for(word)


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
    [finding] = RULE.check(surface(tool(name)))
    assert finding.message == message_for(word)


def test_export_is_not_a_write_verb_but_a_destructive_hint_still_makes_it_one():
    assert flagged(surface(tool("export_tickets"))) == []
    assert flagged(surface(tool("ticket_tool", "Exports tickets to a file."))) == []
    assert flagged(surface(tool("export_tickets", annotations={"destructiveHint": True}))) == [
        "export_tickets"
    ]


@pytest.mark.parametrize("name", ["get_export", "list_workflow_runs", "search_archive"])
def test_read_looking_names_containing_a_calibrated_verb_are_not_flagged(name):
    assert flagged(surface(tool(name))) == []


WEAK_WORDS = ["run", "execute", "resolve"]


def test_weak_write_words_are_a_subset_of_the_write_words():
    assert WEAK_WRITE_WORDS == {"run", "execute", "resolve"}
    assert WEAK_WRITE_WORDS <= WRITE_WORDS


@pytest.mark.parametrize("word", WEAK_WORDS)
def test_a_write_found_only_by_a_weak_word_in_the_name_is_a_warning(word):
    [finding] = RULE.check(surface(tool(f"{word}_order")))
    assert finding.severity == "warning"
    assert finding.message == message_for(word)


@pytest.mark.parametrize("word", WEAK_WORDS)
def test_a_write_found_only_by_a_weak_word_in_the_description_is_a_warning(word):
    [finding] = RULE.check(surface(tool("order_tool", f"{word.capitalize()}s the order.")))
    assert finding.severity == "warning"
    assert finding.message == message_for(word, "description")


@pytest.mark.parametrize("word", WEAK_WORDS)
def test_a_weak_word_write_with_a_confirmation_parameter_gives_nothing(word):
    properties = {"confirm_token": {"type": "string"}}
    assert flagged(surface(tool(f"{word}_order", properties=properties))) == []
    assert flagged(surface(tool(f"{word}_order"), tool(f"propose_{word}_order"))) == []


def test_every_other_write_word_stays_critical():
    for word in sorted(WRITE_WORDS - WEAK_WRITE_WORDS):
        [finding] = RULE.check(surface(tool(f"{word}_order")))
        assert finding.severity == "critical", word
    [finding] = RULE.check(surface(tool("delete_order")))
    assert finding.severity == "critical"
    [finding] = RULE.check(surface(tool("order_tool", "Deletes the order.")))
    assert finding.severity == "critical"


def test_a_write_found_by_a_destructive_hint_is_critical_even_with_a_weak_word_in_its_name():
    hint = {"destructiveHint": True}
    [finding] = RULE.check(surface(tool("run_order_export", annotations=hint)))
    assert finding.severity == "critical"
    assert finding.message == ANNOTATION_MESSAGE


def test_the_first_write_word_of_the_name_decides_the_severity():
    [finding] = RULE.check(surface(tool("delete_run")))
    assert finding.severity == "critical"
    [finding] = RULE.check(surface(tool("run_delete")))
    assert finding.severity == "warning"
    assert finding.message == message_for("run")


def test_the_weak_finding_keeps_the_usual_fix_doc_and_evidence():
    [weak] = RULE.check(surface(tool("run_order", properties={"order_id": {"type": "string"}})))
    [strong] = RULE.check(surface(tool("send_order", properties={"order_id": {"type": "string"}})))
    assert weak.fix == strong.fix
    assert weak.doc == strong.doc == "https://vetlayer.dev/rules#r9"
    assert weak.evidence[0].note == 'write verb "run"'
    assert weak.evidence[1:] == strong.evidence[1:]


def test_exit_code_for_a_surface_whose_only_r9_finding_is_weak():
    findings = RULE.check(surface(tool("run_order")))
    assert [f.severity for f in findings] == ["warning"]
    assert exit_code(findings) == 0
    assert exit_code(findings, "critical") == 0
    assert exit_code(findings, "warning") == 1


def test_a_weak_finding_sorts_by_severity_before_tool_name():
    # By name alone `execute_order` would come before `send_order`.
    found = run(surface(tool("execute_order"), tool("send_order")))
    order = [(f.rule, f.severity, f.tool) for f in found]
    assert order.index(("R9", "critical", "send_order")) < order.index(
        ("R9", "warning", "execute_order")
    )
    ranks = [("critical", "warning", "info").index(f.severity) for f in found]
    assert ranks == sorted(ranks)


ANNOTATION_ROWS = [
    pytest.param("delete_order", {"readOnlyHint": True}, [], id="write-name-read-only-hint"),
    pytest.param(
        "get_orders", {"destructiveHint": True}, [ANNOTATION_MESSAGE], id="read-name-destructive"
    ),
    pytest.param(
        "order_tool", {"destructiveHint": True}, [ANNOTATION_MESSAGE], id="neutral-destructive"
    ),
    pytest.param(
        "order_tool", {"readOnlyHint": True, "destructiveHint": True}, [], id="both-is-read"
    ),
    pytest.param("order_tool", {"readOnlyHint": False}, [], id="read-only-false-is-no-signal"),
    pytest.param(
        "order_tool", {"destructiveHint": "true"}, [], id="destructive-string-is-no-signal"
    ),
    pytest.param("order_tool", {"destructiveHint": 1}, [], id="destructive-int-is-no-signal"),
    pytest.param("order_tool", {"destructiveHint": False}, [], id="destructive-false-is-no-signal"),
    pytest.param(
        "delete_order",
        {"destructiveHint": False},
        [message_for("delete")],
        id="destructive-false-leaves-words",
    ),
    pytest.param(
        "delete_order",
        {"readOnlyHint": False},
        [message_for("delete")],
        id="read-only-false-leaves-words",
    ),
    pytest.param(
        "delete_order",
        {"readOnlyHint": "true"},
        [message_for("delete")],
        id="read-only-string-leaves-words",
    ),
    pytest.param(
        "propose_delete_order",
        {"destructiveHint": True},
        [ANNOTATION_MESSAGE],
        id="protocol-tool-destructive-is-a-write",
    ),
    pytest.param(
        "confirm_order",
        {"destructiveHint": True},
        [ANNOTATION_MESSAGE],
        id="confirm-tool-destructive-is-a-write",
    ),
    pytest.param(
        "propose_delete_order", {"readOnlyHint": True}, [], id="protocol-tool-read-only-is-a-read"
    ),
    pytest.param(
        "confirm_order", {"destructiveHint": False}, [], id="protocol-tool-no-hint-is-neither"
    ),
    pytest.param("confirm_order", None, [], id="protocol-tool-without-annotations-is-neither"),
]


@pytest.mark.parametrize(("name", "annotations", "messages"), ANNOTATION_ROWS)
def test_annotations_decide_first(name, annotations, messages):
    found = RULE.check(surface(tool(name, annotations=annotations)))
    assert [f.message for f in found] == messages


def test_destructive_annotation_with_a_confirmation_parameter_is_clean():
    t = tool(
        "order_tool",
        properties={"confirm_token": {"type": "string"}},
        annotations={"destructiveHint": True},
    )
    assert flagged(surface(t)) == []


def test_destructive_annotation_with_a_sibling_is_clean():
    assert (
        flagged(
            surface(
                tool("get_order", annotations={"destructiveHint": True}),
                tool("propose_get_order"),
            )
        )
        == []
    )


def test_destructive_annotation_names_the_tool():
    [finding] = RULE.check(surface(tool("order_tool", annotations={"destructiveHint": True})))
    assert finding.tool == "order_tool"
    assert finding.severity == "critical"


def test_a_destructive_annotated_confirm_tool_is_not_its_own_sibling():
    only = surface(tool("confirm_payment_intent", annotations={"destructiveHint": True}))
    assert flagged(only) == ["confirm_payment_intent"]


def test_a_destructive_annotated_confirm_tool_still_confirms_its_sibling_write():
    confirmer = tool("confirm_create_refund", annotations={"destructiveHint": True})
    assert flagged(surface(tool("create_refund"), confirmer)) == ["confirm_create_refund"]
    assert flagged(surface(tool("create_refund"), tool("confirm_create_refund"))) == []


def verb_note(word):
    return f'write verb "{word}"'


NO_CONFIRMATION = (
    "no confirmation parameter among {n} parameters, and no propose or confirm tool for it"
)


def parameter_item(note):
    return Evidence(field="parameter", parameter=None, note=note)


def test_bikeshop_findings_carry_the_verb_and_the_missing_confirmation():
    surf = load_file(FIXTURES / "bikeshop.json")
    expected = {
        "post_tickets": (0, 4, 7),
        "put_ticket_by_id": (0, 3, 9),
        "delete_ticket": (0, 6, 1),
        "post_ticket_comments": (0, 4, 2),
    }
    findings = RULE.check(surf)
    assert [f.tool for f in findings] == list(expected)
    for found in findings:
        start, end, count = expected[found.tool]
        word = found.tool[start:end]
        plural = "1 parameter" if count == 1 else f"{count} parameters"
        assert found.evidence == [
            Evidence(field="name", start=start, end=end, note=verb_note(word)),
            parameter_item(
                f"no confirmation parameter among {plural}, and no propose or confirm tool for it"
            ),
        ]
        assert all(item.tool is None for item in found.evidence)


def test_a_prefix_and_camel_case_put_the_span_on_the_verb_as_written():
    [found] = RULE.check(surface(tool("bulkDeleteTickets", properties={"a": {}, "b": {}})))
    assert found.evidence[0] == Evidence(field="name", start=4, end=10, note=verb_note("delete"))
    assert "bulkDeleteTickets"[4:10] == "Delete"


def test_a_write_in_a_name_containing_write_spans_the_substring():
    [found] = RULE.check(surface(tool("overwrite_file")))
    assert found.evidence[0] == Evidence(field="name", start=4, end=9, note=verb_note("write"))


def test_a_description_decided_write_spans_the_first_word_and_quotes_the_base_word():
    description = "Deletes the ticket."
    [found] = RULE.check(surface(tool("ticket_tool", description)))
    assert found.evidence[0] == Evidence(
        field="description", start=0, end=7, note=verb_note("delete")
    )
    assert description[0:7] == "Deletes"


def test_an_annotation_decided_write_has_no_span():
    [found] = RULE.check(surface(tool("get_orders", annotations={"destructiveHint": True})))
    assert found.evidence[0] == Evidence(field="annotations", note="destructiveHint is true")
    assert found.evidence[0].start is None


@pytest.mark.parametrize(
    ("properties", "note"),
    [
        (None, "no parameters, and no propose or confirm tool for it"),
        ({}, "no parameters, and no propose or confirm tool for it"),
        (
            {"a": {}},
            "no confirmation parameter among 1 parameter, and no propose or confirm tool for it",
        ),
        ({"a": {}, "b": {}, "c": {}}, NO_CONFIRMATION.format(n=3)),
    ],
)
def test_the_second_item_counts_the_parameters(properties, note):
    [found] = RULE.check(surface(tool("delete_x", properties=properties)))
    assert found.evidence[1] == parameter_item(note)


def test_a_surface_without_findings_has_no_evidence():
    for name in ("bikeshop_clean.json", "r9/clean.json"):
        assert RULE.check(load_file(FIXTURES / name)) == []


def test_every_finding_of_the_bad_fixture_points_into_its_own_tool():
    surf = load_file(FIXTURES / "r9" / "bad.json")
    for found in RULE.check(surf):
        source = next(t for t in surf.tools if t.name == found.tool)
        first, second = found.evidence
        assert second.field == "parameter" and second.parameter is None
        if first.field == "annotations":
            assert source.annotations["destructiveHint"] is True
            continue
        indicator = write_indicator_span(source.name, source.description, source.annotations)
        assert indicator[1:] == (first.field, first.start, first.end)


def test_the_spans_survive_build_report():
    surf = load_file(FIXTURES / "bikeshop.json")
    report = build_report(surf, run(surf))
    verbs = {"post_tickets": "post", "put_ticket_by_id": "put", "delete_ticket": "delete"}
    seen = 0
    for found in report.findings:
        if found.rule != "R9" or found.tool not in verbs:
            continue
        item = found.evidence[0]
        assert item.start is not None and item.end is not None
        assert found.tool[item.start : item.end] == verbs[found.tool]
        seen += 1
    assert seen == 3


def test_the_fix_is_the_exact_text_of_the_message_tail():
    found = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert found
    assert {f.fix for f in found} == {
        "add a confirmation token parameter or a sibling propose/confirm tool, so it runs only "
        "after a person approves"
    }


def test_a_destructive_tool_declared_idempotent_is_still_flagged_without_a_confirmation():
    t = tool("order_tool", annotations={"destructiveHint": True, "idempotentHint": True})
    assert [f.message for f in RULE.check(surface(t))] == [ANNOTATION_MESSAGE]
