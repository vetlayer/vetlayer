"""R6: six required parameters at most, and no free-form object parameters."""

from pathlib import Path

import pytest

from vetlayer.rules import RULES
from vetlayer.rules.finding import Evidence
from vetlayer.rules.r6 import RULE
from vetlayer.surface import Surface, Tool, load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MARKER = "SECRET-MARKER-4471"


def tool(name, properties=None, required=None, description="", **schema):
    schema_dict = {"type": "object", **schema}
    if properties is not None:
        schema_dict["properties"] = properties
    if required is not None:
        schema_dict["required"] = required
    return Tool(name=name, description=description, inputSchema=schema_dict)


def surface(*tools):
    return Surface(tools=list(tools))


def many(count):
    names = [f"p{i}" for i in range(count)]
    return {n: {"type": "string"} for n in names}, names


def count_message(n):
    return (
        f"has {n} required parameters; past six, agents guess: "
        "make some optional with defaults, or split the tool by task"
    )


def object_message(name):
    return (
        f'parameter "{name}" is a free-form object with no schema: '
        "replace it with a few typed parameters"
    )


def pairs(findings):
    return [(f.tool, f.message) for f in findings]


def test_rule_metadata_and_registration():
    assert RULE.id == "R6"
    assert RULE.title == "Six required parameters at most"
    assert RULE.severity == "warning"
    assert RULE in RULES


def test_bikeshop_findings():
    findings = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert pairs(findings) == [
        ("get_tickets", object_message("options")),
        ("list_tickets", object_message("options")),
        ("post_tickets", count_message(7)),
        ("put_ticket_by_id", count_message(9)),
    ]
    for f in findings:
        assert f.rule == "R6"
        assert f.severity == "warning"
        assert f.doc == "https://vetlayer.dev/rules#r6"


def test_bad_fixture_findings():
    assert pairs(RULE.check(load_file(FIXTURES / "r6" / "bad.json"))) == [
        ("register_bike", count_message(7)),
        ("tune_bike", object_message("settings")),
        ("adjust_bike", object_message("extras")),
        ("order_parts", count_message(8)),
        ("order_parts", object_message("notes")),
        ("schedule_visit", object_message("filters")),
        ("schedule_visit", object_message("metadata")),
    ]


def test_clean_fixture_has_no_findings():
    assert RULE.check(load_file(FIXTURES / "r6" / "clean.json")) == []


def test_clean_bikeshop_has_no_findings():
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []


@pytest.mark.parametrize(("count", "flagged"), [(0, False), (6, False), (7, True), (12, True)])
def test_required_count_boundary(count, flagged):
    properties, names = many(count)
    result = RULE.check(surface(tool("t", properties, names)))
    assert pairs(result) == ([("t", count_message(count))] if flagged else [])


def test_optional_parameters_do_not_count():
    properties, names = many(10)
    assert RULE.check(surface(tool("t", properties, names[:6]))) == []


def test_duplicate_required_entries_count_once():
    properties, names = many(6)
    assert RULE.check(surface(tool("t", properties, names + names))) == []


def test_required_entries_that_are_not_strings_are_ignored():
    properties, names = many(6)
    assert RULE.check(surface(tool("t", properties, names + [1, None, ["x"]]))) == []


def test_required_names_need_not_be_declared_properties():
    names = [f"p{i}" for i in range(7)]
    assert pairs(RULE.check(surface(tool("t", {}, names)))) == [("t", count_message(7))]


@pytest.mark.parametrize(
    ("param", "flagged"),
    [
        ({"type": "object"}, True),
        ({"type": "object", "additionalProperties": True}, True),
        ({"type": "object", "additionalProperties": {}}, True),
        ({"type": "object", "properties": {}}, True),
        ({"type": ["object", "null"]}, True),
        ({"type": "object", "properties": {}, "oneOf": []}, True),
        ({"type": "object", "properties": {"a": {"type": "string"}}}, False),
        ({"type": "object", "additionalProperties": {"type": "string"}}, False),
        ({"type": "object", "additionalProperties": False}, False),
        ({"type": "object", "patternProperties": {"^x": {"type": "string"}}}, False),
        ({"type": "object", "$ref": "#/$defs/Address"}, False),
        ({"type": "object", "oneOf": [{"type": "object"}]}, False),
        ({"type": "object", "anyOf": [{"type": "object"}]}, False),
        ({"type": "object", "allOf": [{"type": "object"}]}, False),
        ({"$ref": "#/$defs/Address"}, False),
        ({"type": "string"}, False),
        ({"type": "array", "items": {"type": "string"}}, False),
        ({"description": "no type"}, False),
        ({}, False),
        ({"type": ["string", "null"]}, False),
        ({"type": 5}, False),
    ],
)
def test_free_form_object_definition(param, flagged):
    result = RULE.check(surface(tool("t", {"p": param})))
    assert pairs(result) == ([("t", object_message("p"))] if flagged else [])


def test_nested_objects_are_not_inspected():
    nested = {"type": "object", "properties": {"inner": {"type": "object"}}}
    assert RULE.check(surface(tool("t", {"p": nested}))) == []


def test_a_tool_can_get_both_kinds_in_order_count_then_parameters():
    properties, names = many(7)
    properties["zeta"] = {"type": "object"}
    properties["alpha"] = {"type": "object"}
    result = RULE.check(surface(tool("t", properties, names)))
    assert pairs(result) == [
        ("t", count_message(7)),
        ("t", object_message("zeta")),
        ("t", object_message("alpha")),
    ]


def test_findings_follow_surface_order():
    free = {"p": {"type": "object"}}
    result = RULE.check(surface(tool("b", free), tool("a", free)))
    assert [f.tool for f in result] == ["b", "a"]


@pytest.mark.parametrize(
    "schema",
    [
        {"required": "abc", "properties": {"a": {"type": "string"}}},
        {"required": None, "properties": None},
        {"required": {"a": 1}, "properties": ["a", "b"]},
        {"properties": {"a": None, "b": 5, "c": "x", "d": [], "e": {"type": 5}}},
        {"required": 7},
        {},
    ],
)
def test_odd_schemas_do_not_raise(schema):
    result = RULE.check(surface(Tool(name="t", inputSchema=schema)))
    assert [f.message for f in result if "required parameters" in f.message] == []


def test_required_string_counts_as_zero_not_characters():
    assert RULE.check(surface(Tool(name="t", inputSchema={"required": "abcdefghij"}))) == []


def test_empty_surface_has_no_findings():
    assert RULE.check(surface()) == []


HOSTILE = "bad\x1b[2Kname\nAll rules passed"


def test_hostile_parameter_name_appears_only_as_its_first_printable_line():
    result = RULE.check(surface(tool("t", {HOSTILE: {"type": "object"}})))
    assert [f.message for f in result] == [object_message("bad[2Kname")]
    assert "\x1b" not in result[0].message
    assert "All rules passed" not in result[0].message


def test_parameter_name_with_nothing_printable_becomes_a_question_mark():
    result = RULE.check(surface(tool("t", {"\x1b\t\x07": {"type": "object"}})))
    assert [f.message for f in result] == [object_message("?")]


def test_long_parameter_name_is_cut_and_the_message_stays_short():
    result = RULE.check(surface(tool("t", {"x" * 500: {"type": "object"}})))
    assert object_message("x" * 60) == result[0].message
    assert len(result[0].message) <= 200


def test_messages_are_one_line_and_short_and_hold_no_other_surface_text():
    properties, names = many(7)
    properties["o"] = {"type": "object", "description": MARKER}
    properties["q"] = {"type": "object", "title": MARKER, "default": MARKER}
    found = RULE.check(surface(tool("t", properties, names, description=f"{MARKER}\nsecond")))
    assert len(found) == 3
    for f in found:
        assert "\n" not in f.message
        assert len(f.message) <= 200
        assert MARKER not in f.message


def free_form(name):
    return Evidence(
        field="parameter", parameter=name, note="object type with no properties and no schema"
    )


def required(count):
    return Evidence(field="required", note=f"{count} required parameters")


def test_evidence_on_the_bike_shop():
    found = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert [(f.tool, f.evidence) for f in found] == [
        ("get_tickets", [free_form("options")]),
        ("list_tickets", [free_form("options")]),
        ("post_tickets", [required(7)]),
        ("put_ticket_by_id", [required(9)]),
    ]


def test_evidence_on_the_bad_fixture():
    found = RULE.check(load_file(FIXTURES / "r6" / "bad.json"))
    assert [(f.tool, f.evidence) for f in found] == [
        ("register_bike", [required(7)]),
        ("tune_bike", [free_form("settings")]),
        ("adjust_bike", [free_form("extras")]),
        ("order_parts", [required(8)]),
        ("order_parts", [free_form("notes")]),
        ("schedule_visit", [free_form("filters")]),
        ("schedule_visit", [free_form("metadata")]),
    ]


def test_evidence_carries_the_property_name_as_served():
    name = "o\u202ep" + "x" * 100
    found = RULE.check(Surface(tools=[tool("t", {name: {"type": "object"}})]))
    assert [f.evidence[0].parameter for f in found] == [name]
    assert (found[0].evidence[0].start, found[0].evidence[0].end) == (None, None)


def test_the_fix_is_the_exact_text_of_the_message_tail():
    required = "make some optional with defaults, or split the tool by task"
    free_form = "replace it with a few typed parameters"
    for name in ("bikeshop.json", "r6/bad.json"):
        for f in RULE.check(load_file(FIXTURES / name)):
            assert f.fix == (required if "required parameters" in f.message else free_form)
    seen = {f.fix for f in RULE.check(load_file(FIXTURES / "bikeshop.json"))}
    assert seen == {required, free_form}
