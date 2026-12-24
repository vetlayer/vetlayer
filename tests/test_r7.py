"""R7: enums over free strings where the set is known."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.finding import Evidence
from vetlayer.rules.r7 import RULE
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LISTING = "Status: open, in_progress, done"
TAIL = " lists its allowed values in the description but has no enum: add an enum, " + (
    "so an agent cannot pass a value the server will reject"
)


def message(name):
    return f'parameter "{name}"' + TAIL


def param(type_="string", description=LISTING, **extra):
    schema = {"type": type_, **extra}
    if description is not ...:
        schema["description"] = description
    return schema


def one(name, schema, tool_name="t"):
    return [tool(tool_name, "", {name: schema})]


FLAGGED = [("t", "warning", message("status"))]

ROWS = [
    pytest.param(one("status", param()), FLAGGED, id="string-with-listing"),
    pytest.param(one("status", param(enum=["open"])), [], id="enum"),
    pytest.param(one("status", param(const="open")), [], id="const"),
    pytest.param(one("status", param(enum=[])), [], id="empty-enum-still-an-enum"),
    pytest.param(one("status", param(["string", "null"])), FLAGGED, id="nullable-string"),
    pytest.param(one("status", param(["null", "string"])), FLAGGED, id="nullable-string-first"),
    pytest.param(one("status", param(["integer", "null"])), [], id="nullable-integer"),
    pytest.param(
        one(
            "status",
            {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "default": None,
                "description": LISTING,
            },
        ),
        FLAGGED,
        id="sdk-optional-string",
    ),
    pytest.param(
        one("status", {"oneOf": [{"type": "null"}, {"type": "string"}], "description": LISTING}),
        FLAGGED,
        id="one-of-null-string",
    ),
    pytest.param(
        one(
            "status",
            {
                "anyOf": [{"type": "string", "enum": ["open"]}, {"type": "null"}],
                "description": LISTING,
            },
        ),
        [],
        id="any-of-enum-branch",
    ),
    pytest.param(
        one("status", param(anyOf=[{"enum": ["open", "closed"]}])), [], id="string-any-of-enums"
    ),
    pytest.param(
        one("status", param(oneOf=[{"const": "open"}, {"const": "closed"}])),
        [],
        id="string-one-of-consts",
    ),
    pytest.param(one("status", {"const": "open", "description": LISTING}), [], id="untyped-const"),
    pytest.param(
        one("status", {"anyOf": [{"type": "string"}, {"type": "integer"}], "description": LISTING}),
        [],
        id="any-of-string-integer",
    ),
    pytest.param(
        one("status", {"anyOf": [{"type": "null"}], "description": LISTING}), [], id="any-of-null"
    ),
    pytest.param(one("status", {"anyOf": "x", "description": LISTING}), [], id="any-of-a-string"),
    pytest.param(one("status", {"anyOf": ["x"], "description": LISTING}), [], id="any-of-non-dict"),
    pytest.param(one("status", {"anyOf": [], "description": LISTING}), [], id="any-of-empty"),
    pytest.param(
        one("status", {"anyOf": [{"type": "string"}, "x"], "description": LISTING}),
        [],
        id="any-of-mixed",
    ),
    pytest.param(one("status", param(["string", "integer"])), [], id="type-list-string-integer"),
    pytest.param(one("status", param(["string", "object"])), [], id="type-list-string-object"),
    pytest.param(
        one("status", {"anyOf": [{"type": ["string", "null"]}], "description": LISTING}),
        FLAGGED,
        id="any-of-branch-type-list-string-null",
    ),
    pytest.param(
        one("status", {"anyOf": [{"type": ["string", "integer"]}], "description": LISTING}),
        [],
        id="any-of-branch-type-list-string-integer",
    ),
    pytest.param(one("status", param(anyOf=3)), FLAGGED, id="string-any-of-a-number"),
    pytest.param(one("status", param(anyOf=[3])), FLAGGED, id="string-any-of-number-branch"),
    pytest.param(one("status", param("integer")), [], id="integer"),
    pytest.param(one("status", param("boolean")), [], id="boolean"),
    pytest.param(one("status", param("array")), [], id="array"),
    pytest.param(one("status", param("object")), [], id="object"),
    pytest.param(one("status", {"description": LISTING}), [], id="untyped"),
    pytest.param(one("status", param(description=...)), [], id="no-description"),
    pytest.param(one("status", param(description=None)), [], id="description-none"),
    pytest.param(one("status", param(description=7)), [], id="description-not-a-string"),
    pytest.param(one("status", param(description=["a, b"])), [], id="description-a-list"),
    pytest.param(one("status", param(description="Filter by status.")), [], id="no-listing"),
    pytest.param(
        one("kind", param(description="Kind, for example road, cargo.")), [], id="examples"
    ),
    pytest.param(
        [tool("t", "", {"a": param(), "b": param(), "c": param(enum=["x"])})],
        [("t", "warning", message("a")), ("t", "warning", message("b"))],
        id="two-in-schema-order",
    ),
    pytest.param(
        [tool("a", "", {"x": param()}), tool("b", "", {"y": param()}), tool("c", "", {"z": {}})],
        [("a", "warning", message("x")), ("b", "warning", message("y"))],
        id="surface-order",
    ),
    pytest.param(one("n" * 80, param()), [("t", "warning", message("n" * 60))], id="long-name-cut"),
    pytest.param(
        one("first\nsecond", param()), [("t", "warning", message("first"))], id="first-line-only"
    ),
    pytest.param(one("\x1b\x07", param()), [("t", "warning", message("?"))], id="unprintable-name"),
    pytest.param(
        one("status", {"type": "object", "properties": {"inner": param()}}),
        [],
        id="nested-not-inspected",
    ),
    pytest.param(
        one("status", {"type": "array", "items": param()}), [], id="array-items-not-inspected"
    ),
    pytest.param(
        [tool("t", "", {"a": "string", "b": None, "c": 3, "d": [param()]})],
        [],
        id="schemas-not-dicts",
    ),
    pytest.param([tool("t", "", {1: param(), None: param()})], [], id="non-string-keys"),
    pytest.param([tool("t", "", ["status"])], [], id="properties-a-list"),
    pytest.param([tool("t", "", "status")], [], id="properties-a-string"),
    pytest.param([tool("t", "")], [], id="no-properties"),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_enum_table(tools, expected):
    findings = RULE.check(surface(*tools))
    assert [(f.tool, f.severity, f.message) for f in findings] == expected


def test_fixtures():
    bad = RULE.check(load_file(FIXTURES / "r7" / "bad.json"))
    assert [(f.tool, f.severity, f.message) for f in bad] == [
        ("search_tickets", "warning", message("status")),
        ("search_tickets", "warning", message("sort")),
        ("find_customer", "warning", message("kind")),
        ("show_estimate", "warning", message("format")),
        ("create_ticket", "warning", message("priority")),
        ("cancel_ticket", "warning", message("reason")),
    ]
    assert RULE.check(load_file(FIXTURES / "r7" / "clean.json")) == []
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []
    shop = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert [(f.tool, f.message) for f in shop] == [
        ("get_tickets", message("status")),
        ("list_tickets", message("status")),
        ("put_ticket_by_id", message("status")),
    ]


def listed(name, start, end):
    return [
        Evidence(
            field="parameter",
            parameter=name,
            start=start,
            end=end,
            note="allowed values listed in the description",
        )
    ]


def sliced(surf, found):
    """The raw parameter description sliced at the span of each finding's evidence."""
    out = []
    for f in found:
        (item,) = f.evidence
        (t,) = [t for t in surf.tools if t.name == f.tool]
        text = t.input_schema["properties"][item.parameter]["description"]
        out.append(text[item.start : item.end])
    return out


def test_evidence_on_the_bike_shop():
    surf = load_file(FIXTURES / "bikeshop.json")
    found = RULE.check(surf)
    assert [(f.tool, f.evidence) for f in found] == [
        ("get_tickets", listed("status", 15, 38)),
        ("list_tickets", listed("status", 15, 38)),
        ("put_ticket_by_id", listed("status", 8, 31)),
    ]
    assert sliced(surf, found) == ["open, in_progress, done"] * 3


def test_evidence_on_the_bad_fixture_slices_the_listed_values():
    surf = load_file(FIXTURES / "r7" / "bad.json")
    found = RULE.check(surf)
    assert [(f.tool, f.evidence[0].parameter) for f in found] == [
        ("search_tickets", "status"),
        ("search_tickets", "sort"),
        ("find_customer", "kind"),
        ("show_estimate", "format"),
        ("create_ticket", "priority"),
        ("cancel_ticket", "reason"),
    ]
    assert sliced(surf, found) == [
        "open, in_progress, done",
        "asc, desc",
        "road, mountain or cargo",
        "json/csv",
        "low, normal, high",
        "lost, duplicate, other",
    ]


def test_evidence_carries_the_property_name_as_served():
    name = "s\u202et"
    (found,) = RULE.check(surface(*one(name, param())))
    assert found.evidence[0].parameter == name


def test_the_fix_is_the_exact_text_of_the_message_tail():
    found = RULE.check(load_file(FIXTURES / "r7" / "bad.json"))
    assert found
    assert {f.fix for f in found} == {
        "add an enum, so an agent cannot pass a value the server will reject"
    }
