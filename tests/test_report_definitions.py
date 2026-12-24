"""The report holds each tool's served definition, with per-field caps and a text budget."""

import json
import math
from pathlib import Path

import pytest

import vetlayer.render as render
from tests.builders import surface, tool
from vetlayer.render import (
    DESCRIPTION_LIMIT,
    ENUM_LIMIT,
    ENUM_VALUE_LIMIT,
    PARAMETER_DESCRIPTION_LIMIT,
    PARAMETER_LIMIT,
    PARAMETER_NAME_LIMIT,
    TYPE_LIMIT,
    Report,
    build_report,
)
from vetlayer.report_json import report_json
from vetlayer.rules import run
from vetlayer.surface import load_file

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"
CLEAN_JSON = ROOT / "tests" / "fixtures" / "bikeshop_clean.json"


@pytest.fixture(autouse=True)
def _no_tool_charge(monkeypatch):
    """Tests here count text alone against the budget; the tests of the real charge take this
    patch away."""
    monkeypatch.setattr(render, "TOOL_CHARGE", 0, raising=False)


def report_of(*tools) -> Report:
    return build_report(surface(*tools), [])


def only_tool(*args, **kwargs):
    return report_of(tool(*args, **kwargs)).tools[0]


def only_param(schema):
    held = only_tool(properties={"p": schema}).parameters
    assert len(held) == 1
    return held[0]


def held_text(report: Report) -> int:
    """The definition text of a report, counted the way the budget counts it."""
    total = 0
    for t in report.tools:
        total += len(t.description)
        for p in t.parameters:
            total += len(p.name) + len(p.type or "") + len(p.description)
            for v in p.enum or []:
                total += len(v) if isinstance(v, str) else len(json.dumps(v))
    return total


# ------------------------------------------------------------------ shape


def test_the_bikeshop_get_tickets_entry():
    surf = load_file(BIKESHOP_JSON)
    document = json.loads(report_json(build_report(surf, run(surf))))
    entry = document["tools"][0]
    assert list(entry) == [
        "name",
        "description",
        "parameters",
        "annotations",
        "capped",
        "findings",
    ]
    findings = entry.pop("findings")
    assert entry == {
        "name": "get_tickets",
        "description": "Get tickets.",
        "parameters": [
            {
                "name": "status",
                "required": False,
                "type": "string",
                "description": "Status filter: open, in_progress, done",
                "enum": None,
                "capped": [],
            },
            {
                "name": "options",
                "required": False,
                "type": "object",
                "description": "Options.",
                "enum": None,
                "capped": [],
            },
        ],
        "annotations": None,
        "capped": [],
    }
    assert findings == [f for f in document["findings"] if f["tool"] == "get_tickets"]


def test_a_report_stored_with_only_name_and_findings_still_loads():
    old = {
        "server": None,
        "server_version": None,
        "tools": [{"name": "a", "findings": []}],
        "findings": [],
        "summary": {"tools": 1, "findings": 0, "critical": 0, "warning": 0, "info": 0},
    }
    held = Report.model_validate(old).tools[0]
    assert (held.description, held.parameters, held.annotations, held.capped) == ("", [], None, [])


def test_every_committed_example_report_loads_as_it_is_on_disk():
    paths = sorted((ROOT / "docs" / "examples").glob("*/report.json"))
    assert paths
    for path in paths:
        assert Report.model_validate_json(path.read_text(encoding="utf-8")).tools


@pytest.mark.parametrize("path", [BIKESHOP_JSON, CLEAN_JSON])
def test_the_json_round_trips(path):
    surf = load_file(path)
    report = build_report(surf, run(surf))
    assert Report.model_validate_json(report_json(report)) == report


def test_raw_input_schema_is_never_copied():
    schema_text = "SCHEMA-ONLY-WORDS"
    held = only_tool(
        properties={"a": {"type": "string", "default": schema_text, "examples": [schema_text]}}
    )
    assert schema_text not in report_json(
        report_of(tool(properties={"a": {"default": schema_text}}))
    )
    assert "inputSchema" not in held.model_dump()


# ------------------------------------------------------------------ parameters


def test_parameters_keep_the_server_order_and_required_flags():
    held = only_tool(
        properties={"z": {"type": "string"}, "a": {"type": "integer"}, "m": {}},
        required=["a", 7, "gone", ["x"], {"y": 1}],
    ).parameters
    assert [(p.name, p.required) for p in held] == [("z", False), ("a", True), ("m", False)]


@pytest.mark.parametrize("required", ["a", {"a": 1}, None, 3])
def test_required_that_is_not_a_list_marks_nothing(required):
    held = only_tool(properties={"a": {}}, required=required).parameters
    assert [p.required for p in held] == [False]


@pytest.mark.parametrize("properties", [None, [], ["a"], "a", 3])
def test_properties_that_is_not_a_dict_holds_no_parameters(properties):
    t = only_tool()
    assert t.parameters == []
    assert only_tool(properties=properties).parameters == []


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "string"}, "string"),
        ({"type": ["string", "null"]}, "string | null"),
        ({"type": ["string", 3]}, None),
        ({"type": 3}, None),
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "string | null"),
        ({"oneOf": [{"type": "integer"}, {"type": "number"}]}, "integer | number"),
        ({"anyOf": [{"type": "string"}, {"$ref": "#/x"}]}, None),
        ({"anyOf": [{"type": "string"}, "x"]}, None),
        ({"oneOf": [{"type": "string"}, {"type": ["a"]}]}, None),
        ({"anyOf": "string"}, None),
        ({}, None),
        ({"type": "string", "anyOf": [{"type": "null"}]}, "string"),
    ],
)
def test_parameter_type(schema, expected):
    assert only_param(schema).type == expected


@pytest.mark.parametrize("schema", [True, "string", 3, None, ["x"]])
def test_a_property_schema_that_is_not_a_dict_is_still_a_parameter(schema):
    p = only_param(schema)
    assert (p.name, p.type, p.description, p.enum, p.capped) == ("p", None, "", None, [])


def test_parameter_description_must_be_a_string():
    assert only_param({"description": "d"}).description == "d"
    assert only_param({"description": 3}).description == ""


# ------------------------------------------------------------------ annotations


@pytest.mark.parametrize(
    ("annotations", "expected"),
    [
        ({"readOnlyHint": True}, (True, None, None)),
        ({"readOnlyHint": False}, (False, None, None)),
        ({"readOnlyHint": "yes"}, (None, None, None)),
        ({"destructiveHint": True, "idempotentHint": False}, (None, True, False)),
        ({"readOnlyHint": 1, "destructiveHint": None, "idempotentHint": True}, (None, None, True)),
        (
            {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
            (True, False, True),
        ),
    ],
)
def test_annotations_with_a_hint(annotations, expected):
    held = only_tool(annotations=annotations).annotations
    assert held is not None
    assert (held.read_only_hint, held.destructive_hint, held.idempotent_hint) == expected


@pytest.mark.parametrize("annotations", [None, {}, {"title": "x"}, {"openWorldHint": True}])
def test_annotations_without_any_of_the_three_hints_are_null(annotations):
    assert only_tool(annotations=annotations).annotations is None


def test_annotations_json_keys():
    held = only_tool(annotations={"readOnlyHint": True})
    assert held.model_dump()["annotations"] == {
        "read_only_hint": True,
        "destructive_hint": None,
        "idempotent_hint": None,
    }


# ------------------------------------------------------------------ enum


def test_enum_keeps_the_types_of_its_values():
    mixed = [True, 1, 1.5, "a", None, 1.0, False, 0]
    p = only_param({"enum": mixed})
    assert p.enum == mixed
    assert [type(v) for v in p.enum] == [type(v) for v in mixed]
    assert p.capped == []
    back = Report.model_validate_json(
        report_json(report_of(tool(properties={"p": {"enum": mixed}})))
    )
    held = back.tools[0].parameters[0].enum
    assert held == mixed and [type(v) for v in held] == [type(v) for v in mixed]


def test_enum_leaves_out_what_the_report_cannot_hold_and_says_so():
    big = 10**5000
    values = [{"a": 1}, [1], float("nan"), float("inf"), -float("inf"), big, 2**63, "ok", 2**63 - 1]
    p = only_param({"enum": values})
    assert p.enum == ["ok", 2**63 - 1]
    assert p.capped == ["enum"]


def test_enum_limits_on_integers_are_symmetric():
    p = only_param({"enum": [-(2**63), -(2**63) + 1, 2**63 - 1, 2**63]})
    assert p.enum == [-(2**63) + 1, 2**63 - 1]


def test_enum_that_is_not_a_list_is_null():
    assert only_param({"enum": "ab"}).enum is None
    assert only_param({"enum": {"a": 1}}).enum is None
    assert only_param({}).enum is None
    assert only_param({"enum": []}).enum == []


def test_report_json_with_unholdable_enum_values_is_strict_json():
    values = [float("nan"), float("inf"), 10**5000, 1.5, "x"]
    text = report_json(report_of(tool(properties={"p": {"enum": values}})))

    def refuse(constant):
        raise AssertionError(constant)

    parsed = json.loads(text, parse_constant=refuse)
    assert parsed["tools"][0]["parameters"][0]["enum"] == [1.5, "x"]
    assert math.isfinite(parsed["tools"][0]["parameters"][0]["enum"][0])


# ------------------------------------------------------------------ per-field caps


def test_description_cap():
    at = only_tool(description="d" * DESCRIPTION_LIMIT)
    assert len(at.description) == DESCRIPTION_LIMIT and at.capped == []
    over = only_tool(description="d" * (DESCRIPTION_LIMIT + 1))
    assert over.description == "d" * DESCRIPTION_LIMIT and over.capped == ["description"]


def test_a_cut_is_a_plain_prefix():
    text = "".join(chr(0x41 + i % 26) for i in range(DESCRIPTION_LIMIT + 50))
    assert only_tool(description=text).description == text[:DESCRIPTION_LIMIT]


def test_parameter_description_cap():
    at = only_param({"description": "d" * PARAMETER_DESCRIPTION_LIMIT})
    assert len(at.description) == PARAMETER_DESCRIPTION_LIMIT and at.capped == []
    over = only_param({"description": "d" * (PARAMETER_DESCRIPTION_LIMIT + 1)})
    assert over.description == "d" * PARAMETER_DESCRIPTION_LIMIT
    assert over.capped == ["description"]


def test_type_cap():
    at = only_param({"type": "t" * TYPE_LIMIT})
    assert at.type == "t" * TYPE_LIMIT and at.capped == []
    over = only_param({"type": "t" * (TYPE_LIMIT + 1)})
    assert over.type == "t" * TYPE_LIMIT and over.capped == ["type"]


def test_the_joined_type_is_what_is_cut():
    over = only_param({"type": ["a" * 50, "b" * 50]})
    assert over.type == ("a" * 50 + " | " + "b" * 50)[:TYPE_LIMIT]
    assert over.capped == ["type"]


def test_parameter_count_cap():
    props = {f"p{i}": {} for i in range(PARAMETER_LIMIT)}
    at = only_tool(properties=props)
    assert len(at.parameters) == PARAMETER_LIMIT and at.capped == []
    over = only_tool(properties={**props, "extra": {}})
    assert [p.name for p in over.parameters] == list(props) and over.capped == ["parameters"]


def test_parameter_name_cap_drops_the_parameter_and_keeps_names_exact():
    long = "n" * (PARAMETER_NAME_LIMIT + 1)
    exact = "n" * PARAMETER_NAME_LIMIT
    held = only_tool(properties={long: {}, exact: {}, "short": {}})
    assert [p.name for p in held.parameters] == [exact, "short"]
    assert held.capped == ["parameters"]
    assert only_tool(properties={exact: {}}).capped == []


def test_non_string_property_keys_are_not_parameters():
    # JSON keys are always strings; a schema built in memory may not be.
    t = tool(properties={1: {}, "a": {}})
    assert [p.name for p in report_of(t).tools[0].parameters] == ["a"]


def test_enum_count_cap():
    at = only_param({"enum": list(range(ENUM_LIMIT))})
    assert at.enum == list(range(ENUM_LIMIT)) and at.capped == []
    over = only_param({"enum": list(range(ENUM_LIMIT + 1))})
    assert over.enum == list(range(ENUM_LIMIT)) and over.capped == ["enum"]


def test_enum_value_length_cap():
    at = only_param({"enum": ["v" * ENUM_VALUE_LIMIT, "short"]})
    assert at.enum == ["v" * ENUM_VALUE_LIMIT, "short"] and at.capped == []
    over = only_param({"enum": ["v" * (ENUM_VALUE_LIMIT + 1), "short"]})
    assert over.enum == ["short"] and over.capped == ["enum"]


def test_capped_markers_come_in_the_fixed_order_without_duplicates():
    p = only_param(
        {
            "type": "t" * (TYPE_LIMIT + 5),
            "description": "d" * (PARAMETER_DESCRIPTION_LIMIT + 5),
            "enum": [float("nan"), "x" * 500, *range(ENUM_LIMIT + 3)],
        }
    )
    assert p.capped == ["type", "description", "enum"]
    t = only_tool(
        description="d" * (DESCRIPTION_LIMIT + 1),
        properties={f"p{i}": {} for i in range(PARAMETER_LIMIT + 1)},
    )
    assert t.capped == ["description", "parameters"]


def test_tool_names_are_never_cut():
    name = "n" * 5000
    assert report_of(tool(name=name)).tools[0].name == name


# ------------------------------------------------------------------ pure helpers


def test_cut_helper():
    assert render._cut("abcdef", 3) == ("abc", True)
    assert render._cut("abc", 3) == ("abc", False)
    assert render._cut("", 0) == ("", False)
    assert render._cut("a", 0) == ("", True)


def test_enum_helper():
    assert render._enum_values([1, "a"]) == ([1, "a"], False)
    assert render._enum_values("x") == (None, False)
    assert render._enum_values([float("nan"), 1]) == ([1], True)


def test_type_helper():
    assert render._type_of({"type": ["a", "b"]}) == "a | b"
    assert render._type_of("nope") is None


# ------------------------------------------------------------------ the text budget


def test_a_surface_of_exactly_the_budget_is_not_cut_by_it(monkeypatch):
    # Unequal tools: an equal share of 100 would be 50 each, so applying the budget at exactly
    # the limit would cut the larger one.
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(tool(name="a", description="a" * 60), tool(name="b", description="b" * 40))
    assert [len(t.description) for t in report.tools] == [60, 40]
    assert all(t.capped == [] for t in report.tools)
    assert held_text(report) == 100


def test_one_character_over_a_small_budget_cuts_the_larger_tool(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(tool(name="a", description="a" * 61), tool(name="b", description="b" * 40))
    assert [len(t.description) for t in report.tools] == [50, 40]
    assert [t.capped for t in report.tools] == [["description"], []]


def test_the_default_charge_is_eighty_characters_a_tool(monkeypatch):
    monkeypatch.undo()
    assert render.TOOL_CHARGE == 80


def test_a_surface_of_exactly_the_budget_with_the_charge_is_not_cut(monkeypatch):
    # Two tools at 10 each leave 80 for text; unequal tools would lose text to a share of 40.
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    monkeypatch.setattr(render, "TOOL_CHARGE", 10)
    report = report_of(tool(name="a", description="a" * 50), tool(name="b", description="b" * 30))
    assert [len(t.description) for t in report.tools] == [50, 30]
    assert all(t.capped == [] for t in report.tools)


def test_one_character_over_the_budget_with_the_charge_cuts_to_the_allowance(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    monkeypatch.setattr(render, "TOOL_CHARGE", 10)
    report = report_of(tool(name="a", description="a" * 51), tool(name="b", description="b" * 30))
    # allowance: 100 // 2 - 10
    assert [len(t.description) for t in report.tools] == [40, 30]
    assert [t.capped for t in report.tools] == [["description"], []]


@pytest.mark.parametrize("charge", [50, 60])
def test_an_allowance_at_or_below_zero_holds_no_text_and_marks_the_fields(monkeypatch, charge):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    monkeypatch.setattr(render, "TOOL_CHARGE", charge)
    report = report_of(
        tool(name="a", description="a", properties={"x": {"type": "string"}}),
        tool(name="b", description="b"),
    )
    a, b = report.tools
    assert a.description == "" and a.parameters == [] and a.capped == ["description", "parameters"]
    assert b.description == "" and b.capped == ["description"]
    assert held_text(report) == 0


def test_a_charge_that_alone_passes_the_budget_leaves_empty_tools_unmarked(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    monkeypatch.setattr(render, "TOOL_CHARGE", 60)
    report = report_of(tool(name="a"), tool(name="b"))
    assert all(t.description == "" and t.capped == [] for t in report.tools)


def test_the_charge_counts_distinct_tools_once(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    monkeypatch.setattr(render, "TOOL_CHARGE", 10)
    report = report_of(
        tool(name="a", description="a" * 80), tool(name="a", description="x"), tool(name="b")
    )
    # two distinct tools: 80 text and 20 charge are exactly the budget
    assert len(report.tools) == 2 and report.tools[0].capped == []


def test_a_surface_of_139_tools_with_780_characters_each_is_held_whole(monkeypatch):
    monkeypatch.undo()
    assert render.TOOL_CHARGE == 80
    tools = [tool(name=f"t{i}", description="d" * 780) for i in range(139)]
    report = report_of(*tools)
    assert held_text(report) == 139 * 780
    assert all(t.capped == [] for t in report.tools)


CHARGE = 80
BUDGET = 160_000


def descriptions_of_total(count: int, total: int) -> list:
    """`count` tools whose descriptions hold `total` characters, as evenly as they divide."""
    share, extra = divmod(total, count)
    return [tool(name=f"t{i}", description="d" * (share + (i < extra))) for i in range(count)]


@pytest.fixture
def real_charge(monkeypatch):
    """The real constants: the module's zero charge is undone and the values are pinned."""
    monkeypatch.undo()
    assert render.TOOL_CHARGE == 80
    assert render.TEXT_BUDGET == 160_000


@pytest.mark.parametrize("count", [80, 139])
def test_text_and_charges_equal_to_the_budget_are_held_whole(real_charge, count):
    tools = descriptions_of_total(count, BUDGET - count * CHARGE)
    report = report_of(*tools)
    assert held_text(report) + count * CHARGE == BUDGET
    assert all(t.capped == [] for t in report.tools)


@pytest.mark.parametrize("count", [80, 139])
def test_one_character_more_than_the_budget_cuts_the_surface(real_charge, count):
    tools = descriptions_of_total(count, BUDGET - count * CHARGE + 1)
    report = report_of(*tools)
    allowance = BUDGET // count - CHARGE
    assert max(len(t.description) for t in report.tools) == allowance
    cut = [t for t in report.tools if t.capped]
    assert cut and all(len(t.description) == allowance for t in cut)
    assert held_text(report) + count * CHARGE <= BUDGET
    assert all(t.capped == ["description"] for t in cut)


def test_one_more_tool_over_the_budget_gives_every_tool_the_same_allowance(real_charge):
    tools = descriptions_of_total(80, BUDGET - 80 * CHARGE)
    report = report_of(*tools, tool(name="last", description="x"))
    allowance = BUDGET // 81 - CHARGE
    assert [len(t.description) for t in report.tools[:80]] == [allowance] * 80
    assert all(t.capped == ["description"] for t in report.tools[:80])
    assert report.tools[80].description == "x" and report.tools[80].capped == []
    assert held_text(report) + 81 * CHARGE <= BUDGET


def test_the_allowance_is_per_tool_and_unused_parts_are_not_shared(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(tool(name="a", description="a" * 60), tool(name="b", description="b" * 41))
    assert [len(t.description) for t in report.tools] == [50, 41]
    assert [t.capped for t in report.tools] == [["description"], []]
    report = report_of(tool(name="a", description="a" * 80), tool(name="b", description="b" * 21))
    assert [len(t.description) for t in report.tools] == [50, 21]


def test_a_description_over_the_allowance_leaves_nothing_for_the_parameters(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(name="a", description="a" * 70, properties={"x": {"type": "string"}, "y": {}}),
        tool(name="b", description="b" * 40),
    )
    a = report.tools[0]
    assert a.description == "a" * 50 and a.capped == ["description", "parameters"]
    assert a.parameters == []


def test_a_parameter_that_does_not_fit_ends_the_list(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(
            name="a",
            description="d" * 30,
            properties={
                "alpha": {"type": "string", "description": "x" * 20},
                "b": {},
                "c": {},
            },
        ),
        tool(name="b", description="y" * 50),
    )
    a = report.tools[0]
    assert a.description == "d" * 30 and "description" not in a.capped
    assert [p.name for p in a.parameters] == ["alpha"]
    assert a.parameters[0].description == "x" * 9
    assert a.parameters[0].capped == ["description"]
    assert a.capped == ["parameters"]
    assert held_text(report) == 30 + 5 + 6 + 9 + 50


def test_a_parameter_whose_name_and_type_do_not_fit_is_not_held(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(
            name="a",
            description="d" * 45,
            properties={"abc": {"type": "string"}, "d": {}},
        ),
        tool(name="b", description="y" * 50),
    )
    assert report.tools[0].parameters == []
    assert report.tools[0].capped == ["parameters"]


def test_a_parameter_whose_name_and_type_exactly_fill_what_is_left_is_kept(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(
            name="a",
            description="d" * 40,
            properties={"abcd": {"type": "string", "description": "zz"}},
        ),
        tool(name="b", description="y" * 60),
    )
    a = report.tools[0]
    # allowance 50: 40 for the description leaves 10, and "abcd" plus "string" is 10
    assert [p.name for p in a.parameters] == ["abcd"]
    assert a.parameters[0].description == "" and a.parameters[0].capped == ["description"]
    assert a.capped == []


def test_a_parameter_whose_name_and_type_pass_what_is_left_by_one_is_not_held(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(
            name="a",
            description="d" * 40,
            properties={"abcde": {"type": "string", "description": "zz"}},
        ),
        tool(name="b", description="y" * 60),
    )
    assert report.tools[0].parameters == []
    assert report.tools[0].capped == ["parameters"]


def test_enum_values_that_do_not_fit_stop_the_list(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    values = ["a" * 10] * 5
    report = report_of(
        tool(name="a", properties={"p": {"type": "string", "enum": values}}),
        tool(name="b", description="y" * 50),
    )
    p = report.tools[0].parameters[0]
    assert p.enum == ["a" * 10] * 4 and p.capped == ["enum"]
    assert held_text(report) == 1 + 6 + 40 + 50


def test_a_later_enum_value_is_not_held_after_one_that_did_not_fit(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    values = ["a" * 10, "b" * 40, "c"]
    report = report_of(
        tool(name="a", properties={"p": {"enum": values}}),
        tool(name="b", description="y" * 60),
    )
    p = report.tools[0].parameters[0]
    assert p.enum == ["a" * 10] and p.capped == ["enum"]


def test_non_string_enum_values_count_by_their_json_length(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 20)
    report = report_of(
        tool(name="a", properties={"p": {"enum": [True, 12345, None, 1.5]}}),
        tool(name="b", description="y" * 10),
    )
    # allowance 10: "p" 1, then true 4, 12345 5 = 10; null does not fit
    p = report.tools[0].parameters[0]
    assert p.enum == [True, 12345] and p.capped == ["enum"]


def test_the_budget_never_lets_the_held_text_pass_it(monkeypatch):
    for budget in (1, 7, 40, 100, 333):
        monkeypatch.setattr(render, "TEXT_BUDGET", budget)
        tools = [
            tool(
                name=f"t{i}",
                description="d" * (i * 13),
                properties={
                    f"p{j}": {"type": "string", "description": "x" * j, "enum": ["ab"] * j}
                    for j in range(i)
                },
            )
            for i in range(6)
        ]
        assert held_text(report_of(*tools)) <= budget


def test_building_twice_gives_equal_reports(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    surf = surface(
        tool(name="a", description="a" * 90, properties={"x": {"enum": ["q"] * 30}}),
        tool(name="b", description="b" * 90),
    )
    assert build_report(surf, []) == build_report(surf, [])


def test_duplicate_tool_names_count_once_for_the_allowance(monkeypatch):
    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    report = report_of(
        tool(name="a", description="a" * 120),
        tool(name="a", description="other"),
        tool(name="b", description="b" * 10),
    )
    assert len(report.tools) == 2
    assert len(report.tools[0].description) == 50
    assert report.summary.tools == 3


# ------------------------------------------------------------------ hostile text


def test_lone_surrogates_become_replacement_characters_in_every_new_string():
    bad = "x\ud800y"
    fixed = "x\ufffdy"
    report = report_of(
        tool(
            name=bad,
            description=bad,
            properties={bad: {"type": [bad, "z"], "description": bad, "enum": [bad, 1]}},
        )
    )
    t = report.tools[0]
    p = t.parameters[0]
    assert (t.name, t.description, p.name, p.description) == (fixed, fixed, fixed, fixed)
    assert p.type == f"{fixed} | z"
    assert p.enum == [fixed, 1]
    assert "\ud800" not in report_json(report)
    assert Report.model_validate_json(report_json(report)) == report


def test_a_valid_pair_stays_one_character():
    pair = "\ud83d\ude00".encode("utf-16", "surrogatepass").decode("utf-16")
    assert only_tool(description="a" + pair).description == "a" + pair


def test_control_characters_are_exact_in_the_model_and_escaped_in_the_json():
    hostile = "a\x1b[2K\u202e\u2028\x07\n\t"
    report = report_of(
        tool(description=hostile, properties={hostile: {"description": hostile, "enum": [hostile]}})
    )
    t = report.tools[0]
    p = t.parameters[0]
    assert t.description == hostile
    assert (p.name, p.description, p.enum) == (hostile, hostile, [hostile])
    text = report_json(report)
    assert text.isascii() and "\x1b" not in text and "\u202e" not in text
    assert json.loads(text)["tools"][0]["description"] == hostile
    assert Report.model_validate_json(text) == report
