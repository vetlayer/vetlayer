"""Properties every registered rule holds, checked once over the registry."""

import re
from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules import RULES, SEVERITY_ORDER, doc_url
from vetlayer.surface import Surface, Tool, load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MARKER = "SECRET-MARKER-4471"


def rank(severity):
    return SEVERITY_ORDER.index(severity)


def odd_tool(name="t", schema=None, description=""):
    return Tool(name=name, description=description, inputSchema=schema or {})


ODD_SURFACES = {
    "empty": surface(),
    "empty-names": surface(tool(""), tool(""), tool("", "Use this when asked."), tool("")),
    "empty-schema": surface(odd_tool("a"), odd_tool("b")),
    "properties-list": surface(odd_tool("a", {"properties": ["x", "y"], "required": ["x"]})),
    "properties-none": surface(odd_tool("a", {"properties": None, "required": None})),
    "properties-string": surface(odd_tool("a", {"properties": "x", "required": "x"})),
    "properties-not-dicts": surface(
        odd_tool("a", {"properties": {"x": "string", "y": None, "z": 3, "w": ["object"]}})
    ),
    "non-string-keys": surface(
        odd_tool("a", {"properties": {1: {"type": "string"}, None: {}, ("k",): {}}})
    ),
    "required-not-a-list": surface(
        odd_tool("a", {"properties": {"x": {"type": "string"}}, "required": {"x": True}}),
        odd_tool("b", {"required": 7}),
        odd_tool("c", {"required": [1, None, ["x"], "y"]}),
    ),
    "non-latin": surface(
        tool("créer_billet", "Ouvre un billet."),
        tool("删除工单", "删除一个工单。"),
        tool("удалить_заявку", "Удаляет заявку.", {"номер": {"type": "string"}}),
        tool("\u202edelete\u2028_ticket", "\x1b[2K"),
    ),
    "junk-annotation-hints": surface(
        tool("a", annotations={"readOnlyHint": "true", "destructiveHint": 1}),
        tool("delete_b", annotations={"readOnlyHint": [True], "destructiveHint": {"x": 1}}),
        tool("get_c", annotations={"readOnlyHint": None, "destructiveHint": "yes"}),
        tool("d", annotations={}),
        tool("e", annotations={"readOnlyHint": 1.0, "destructiveHint": float("nan")}),
        tool("propose_f", annotations={"readOnlyHint": True, "destructiveHint": True}),
        tool("g", annotations={"destructiveHint": True}),
        tool("h", annotations={"readOnlyHint": True}),
    ),
    "large": surface(
        *(
            tool(f"tool_{n}", f"Does thing number {n}.", {"a": {"type": "string"}})
            for n in range(300)
        )
    ),
}


def hostile_surface() -> Surface:
    """Every free-text field a rule could read carries the marker; no name does."""
    text = f"{MARKER} when to use, for example {MARKER}"
    properties = {
        "status": {"type": "string", "description": text, "enum": [MARKER, "b"]},
        "free": {"type": "object", "description": text},
        "token": {"type": "string", "description": MARKER, "default": MARKER},
        "mode": {"type": "string", "description": f"one of {MARKER}, {MARKER}"},
        "nested": {
            "type": "object",
            "description": text,
            "properties": {"inner": {"type": "string", "description": text, "default": MARKER}},
        },
    }
    names = ["get_things", "list_things", "delete_thing", "create_thing", "propose_thing"]
    names += [f"tool_{n}" for n in range(30)]
    tools = [
        tool(n, text, properties, ["status", "free", "token"]).model_copy(
            update={
                "title": MARKER,
                "annotations": {"title": MARKER},
                "output_schema": {
                    "type": "object",
                    "description": MARKER,
                    "properties": {"out": {"type": "string", "description": MARKER}},
                },
            }
        )
        for n in names
    ]
    return Surface(server_name=MARKER, server_version=MARKER, tools=tools)


def bad_fixture(rule_id):
    return lambda: load_file(FIXTURES / rule_id.lower() / "bad.json")


# A surface on which the rule reports its most severe level. Rules that report a single level
# use their bad fixture; R3 and R5 need a surface built to reach their top level.
TOP_SEVERITY_SURFACES = {
    "R1": bad_fixture("R1"),
    "R2": bad_fixture("R2"),
    "R3": lambda: surface(*(tool(f"tool_{n}") for n in range(26))),
    "R4": bad_fixture("R4"),
    "R5": lambda: surface(tool("get_thing", "")),
    "R6": bad_fixture("R6"),
    "R7": bad_fixture("R7"),
    "R9": bad_fixture("R9"),
    "R11": bad_fixture("R11"),
}


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_severity_attribute_is_the_most_severe_finding(rule):
    assert rule.id in TOP_SEVERITY_SURFACES, f"{rule.id} has no entry in TOP_SEVERITY_SURFACES"
    findings = rule.check(TOP_SEVERITY_SURFACES[rule.id]())
    assert findings
    assert min(rank(found.severity) for found in findings) == rank(rule.severity)


def test_top_severity_table_names_only_registered_rules():
    assert set(TOP_SEVERITY_SURFACES) == {rule.id for rule in RULES}


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_metadata(rule):
    assert re.fullmatch(r"R\d+", rule.id)
    assert rule.title.strip()
    assert rule.severity in SEVERITY_ORDER
    assert [r for r in RULES if r.id == rule.id] == [rule]
    assert sum(1 for r in RULES if r is rule) == 1


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_findings_on_the_bad_fixture_are_well_formed(rule):
    findings = rule.check(load_file(FIXTURES / rule.id.lower() / "bad.json"))
    assert findings
    for found in findings:
        assert found.rule == rule.id
        assert found.doc == doc_url(rule.id)
        assert rank(found.severity) >= rank(rule.severity)
        assert "\n" not in found.message
        assert 0 < len(found.message) <= 200


@pytest.mark.parametrize("name", ODD_SURFACES)
@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_odd_surfaces_never_raise(rule, name):
    for found in rule.check(ODD_SURFACES[name]):
        assert found.rule == rule.id


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_no_server_text_in_messages(rule):
    for found in rule.check(hostile_surface()):
        assert MARKER not in found.message
