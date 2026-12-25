"""The Evidence model: what each item may hold, and how Finding carries a list of them."""

import pytest
from pydantic import ValidationError

from vetlayer.rules import Evidence, Finding, doc_url


def item(**kwargs):
    values = {"field": "description", "note": "says so"}
    values.update(kwargs)
    return Evidence(**values)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"start": 0, "end": 1},
        {"start": 3, "end": 9},
        {"field": "name", "start": 0, "end": 4},
        {"field": "parameter", "parameter": "id", "start": 1, "end": 2},
        {"field": "parameter", "parameter": "id"},
        {"field": "parameter"},
        {"field": "required"},
        {"field": "annotations"},
        {"field": "surface"},
        {"tool": "other", "field": "name"},
        {"field": "description", "start": None, "end": None},
        {"field": "recording"},
    ],
)
def test_accepted_combinations(kwargs):
    assert item(**kwargs).note == "says so"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start": 1},
        {"end": 1},
        {"start": 2, "end": 2},
        {"start": 3, "end": 2},
        {"start": -1, "end": 2},
        {"start": 0, "end": 0},
        {"field": "required", "parameter": "id"},
        {"field": "description", "parameter": "id"},
        {"field": "name", "parameter": "id"},
        {"field": "required", "start": 0, "end": 1},
        {"field": "annotations", "start": 0, "end": 1},
        {"field": "surface", "start": 0, "end": 1},
        {"field": "recording", "start": 0, "end": 1},
        {"field": "recording", "parameter": "id"},
        {"field": "parameter", "start": 0, "end": 1},
        {"note": ""},
        {"field": "other"},
        {"extra": 1},
    ],
)
def test_refusals(kwargs):
    with pytest.raises(ValidationError):
        item(**kwargs)


def test_note_is_required():
    with pytest.raises(ValidationError):
        Evidence(field="name")


def test_field_order_is_the_json_order():
    assert list(Evidence.model_fields) == [
        "tool",
        "field",
        "parameter",
        "start",
        "end",
        "note",
    ]


def test_evidence_is_frozen():
    with pytest.raises(ValidationError):
        item().note = "x"


def test_finding_ends_with_evidence_and_defaults_to_empty():
    found = Finding(rule="R4", severity="info", message="m", doc=doc_url("R4"))
    keys = ["rule", "severity", "tool", "message", "fix", "doc", "evidence"]
    assert list(Finding.model_fields) == keys
    assert list(found.model_dump()) == keys
    assert found.evidence == []


def test_finding_carries_evidence():
    found = Finding(
        rule="R4", severity="info", message="m", doc=doc_url("R4"), evidence=[item(start=0, end=2)]
    )
    assert found.model_dump()["evidence"] == [
        {
            "tool": None,
            "field": "description",
            "parameter": None,
            "start": 0,
            "end": 2,
            "note": "says so",
        }
    ]


# ------------------------------------------------------------------ resolution in build_report

from tests.builders import surface, tool  # noqa: E402
from vetlayer.render import DESCRIPTION_LIMIT, build_report  # noqa: E402

PAIR = "\ud83d\ude00".encode("utf-16", "surrogatepass").decode("utf-16")


def finding_with(*items, tool_name="t"):
    return Finding(
        rule="R4",
        severity="info",
        tool=tool_name,
        message="m",
        doc=doc_url("R4"),
        evidence=list(items),
    )


def resolved(surf, *items, tool_name="t"):
    report = build_report(surf, [finding_with(*items, tool_name=tool_name)])
    return report, report.findings[0].evidence


def span(held):
    return [(e.start, e.end) for e in held]


def test_a_span_inside_the_held_text_is_kept():
    surf = surface(tool(description="hello world", properties={"p": {"description": "abcdef"}}))
    _, held = resolved(
        surf,
        item(start=6, end=11),
        item(field="name", start=0, end=1),
        item(field="parameter", parameter="p", start=2, end=4),
    )
    assert span(held) == [(6, 11), (0, 1), (2, 4)]


def test_a_span_before_a_cut_is_kept_and_one_reaching_past_it_is_nulled():
    surf = surface(tool(description="d" * (DESCRIPTION_LIMIT + 10)))
    _, held = resolved(
        surf,
        item(start=0, end=DESCRIPTION_LIMIT),
        item(start=DESCRIPTION_LIMIT - 5, end=DESCRIPTION_LIMIT + 1),
        item(start=DESCRIPTION_LIMIT + 2, end=DESCRIPTION_LIMIT + 5),
    )
    assert span(held) == [(0, DESCRIPTION_LIMIT), (None, None), (None, None)]


def test_a_lone_surrogate_before_the_span_nulls_it_and_one_after_does_not():
    surf = surface(tool(description="ab\ud800cdef\ud800"))
    _, held = resolved(surf, item(start=3, end=5), item(start=0, end=2))
    assert span(held) == [(None, None), (0, 2)]


def test_a_lone_surrogate_inside_the_span_nulls_it():
    surf = surface(tool(description="ab\ud800cd"))
    _, held = resolved(surf, item(start=1, end=4))
    assert span(held) == [(None, None)]


def test_a_valid_surrogate_pair_before_the_span_nulls_it():
    surf = surface(tool(description="\ud83d\ude00xyz"))
    assert PAIR in build_report(surf, []).tools[0].description
    _, held = resolved(surf, item(start=2, end=4), item(start=0, end=1))
    assert span(held) == [(None, None), (None, None)]


def test_a_tool_the_surface_does_not_list_nulls_the_span():
    surf = surface(tool(description="hello"))
    _, held = resolved(surf, item(start=0, end=2), tool_name="gone")
    assert span(held) == [(None, None)]
    _, held = resolved(surf, item(start=0, end=2, tool="gone"))
    assert span(held) == [(None, None)]


def test_a_finding_with_no_tool_and_an_item_with_no_tool_nulls_the_span():
    surf = surface(tool(description="hello"))
    _, held = resolved(surf, item(start=0, end=2), tool_name=None)
    assert span(held) == [(None, None)]


def test_a_parameter_that_is_not_held_nulls_the_span():
    surf = surface(tool(description="x", properties={"p": {"description": "abcdef"}}))
    _, held = resolved(
        surf,
        item(field="parameter", parameter="missing", start=0, end=2),
        item(field="parameter", parameter="p", start=0, end=2),
    )
    assert span(held) == [(None, None), (0, 2)]


def test_a_parameter_dropped_by_the_count_cap_nulls_the_span():
    last = "last"
    props = {f"p{i}": {} for i in range(50)} | {last: {"description": "abcdef"}}
    surf = surface(tool(description="x", properties=props))
    _, held = resolved(surf, item(field="parameter", parameter=last, start=0, end=2))
    assert span(held) == [(None, None)]


def test_a_parameter_description_cut_nulls_a_span_past_the_cut():
    surf = surface(tool(properties={"p": {"description": "d" * 600}}))
    _, held = resolved(
        surf,
        item(field="parameter", parameter="p", start=490, end=500),
        item(field="parameter", parameter="p", start=490, end=501),
    )
    assert span(held) == [(490, 500), (None, None)]


def test_a_span_past_the_end_of_the_string_is_nulled():
    surf = surface(tool(description="hello"))
    _, held = resolved(surf, item(start=3, end=6), item(start=7, end=9), item(start=0, end=5))
    assert span(held) == [(None, None), (None, None), (0, 5)]


def test_a_name_span_on_another_tool_uses_that_tools_name():
    surf = surface(tool(name="t", description="x"), tool(name="delete_it"))
    _, held = resolved(surf, item(tool="delete_it", field="name", start=0, end=6))
    assert span(held) == [(0, 6)]
    assert held[0].tool == "delete_it"
    _, held = resolved(surf, item(tool="delete_it", field="name", start=0, end=20))
    assert span(held) == [(None, None)]


def test_a_span_on_tools_sharing_a_name_with_different_text_is_nulled():
    # R9's span (0, 7) on the second tool would index "Lists o" in the first tool's text.
    surf = surface(
        tool(name="x", description="Lists orders and more"),
        tool(name="x", description="Deletes every order"),
    )
    _, held = resolved(surf, item(start=0, end=7), tool_name="x")
    assert span(held) == [(None, None)]
    assert build_report(surf, []).tools[0].description == "Lists orders and more"


def test_a_span_on_tools_sharing_a_name_with_the_same_text_is_kept():
    surf = surface(
        tool(name="x", description="Deletes every order"),
        tool(name="x", description="Deletes every order", properties={"q": {}}),
    )
    _, held = resolved(surf, item(start=0, end=7), tool_name="x")
    assert span(held) == [(0, 7)]


def test_a_span_on_a_later_duplicate_is_nulled_when_the_text_differs_past_the_span():
    surf = surface(
        tool(name="x", description="Deletes every order"),
        tool(name="x", description="Deletes nothing at all"),
    )
    _, held = resolved(surf, item(start=0, end=7), item(start=0, end=12), tool_name="x")
    assert span(held) == [(None, None), (None, None)]


def test_a_name_span_on_names_that_clean_to_the_same_text_is_nulled():
    surf = surface(tool(name="a\ud800"), tool(name="a\udc00"))
    _, held = resolved(surf, item(field="name", start=0, end=1), tool_name="a\udc00")
    assert span(held) == [(None, None)]
    surf = surface(tool(name="a\ud800"), tool(name="a\ud800"))
    _, held = resolved(surf, item(field="name", start=0, end=1), tool_name="a\ud800")
    assert span(held) == [(0, 1)]


def test_a_description_span_on_names_that_clean_to_the_same_text_is_nulled_when_texts_differ():
    surf = surface(
        tool(name="a\ud800", description="alpha beta"),
        tool(name="a\udc00", description="alpha gamma"),
    )
    _, held = resolved(surf, item(start=0, end=5), tool_name="a\udc00")
    assert span(held) == [(None, None)]


def props(*pairs):
    """A properties mapping from key and schema pairs, written so keys may look alike."""
    return dict(pairs)


def test_a_parameter_span_on_properties_that_clean_to_the_same_name_is_nulled():
    surf = surface(
        tool(
            properties=props(
                ("p\ud800", {"description": "alpha beta"}),
                ("p\udc00", {"description": "alpha gamma"}),
            )
        )
    )
    _, held = resolved(surf, item(field="parameter", parameter="p\udc00", start=0, end=5))
    assert span(held) == [(None, None)]
    same = surface(
        tool(
            properties=props(
                ("p\ud800", {"description": "alpha beta"}),
                ("p\udc00", {"description": "alpha beta"}),
            )
        )
    )
    _, held = resolved(same, item(field="parameter", parameter="p\udc00", start=0, end=5))
    assert span(held) == [(0, 5)]


def test_a_missing_parameter_description_counts_as_empty_in_a_collision():
    surf = surface(tool(properties=props(("p\ud800", {}), ("p\udc00", {"description": "alpha"}))))
    _, held = resolved(surf, item(field="parameter", parameter="p\udc00", start=0, end=2))
    assert span(held) == [(None, None)]
    surf = surface(tool(properties=props(("p\ud800", "nope"), ("p\udc00", {"description": 3}))))
    _, held = resolved(surf, item(field="parameter", parameter="p\udc00", start=0, end=2))
    assert span(held) == [(None, None)]


def test_a_parameter_span_across_tools_sharing_a_name_needs_equal_descriptions():
    one = tool(name="x", properties={"p": {"description": "alpha beta"}})
    other = tool(name="x", properties={"p": {"description": "alpha gamma"}})
    _, held = resolved(
        surface(one, other), item(field="parameter", parameter="p", start=0, end=5), tool_name="x"
    )
    assert span(held) == [(None, None)]
    _, held = resolved(
        surface(one, one), item(field="parameter", parameter="p", start=0, end=5), tool_name="x"
    )
    assert span(held) == [(0, 5)]


def test_an_evidence_parameter_equals_the_held_parameter_name():
    name = "n" * 200
    surf = surface(tool(properties={name: {"description": "abcdef"}, "q\ud800": {}}))
    report, held = resolved(
        surf,
        item(field="parameter", parameter=name, start=0, end=2),
        item(field="parameter", parameter="q\ud800"),
    )
    assert [p.name for p in report.tools[0].parameters] == [name, "q\ufffd"]
    assert [e.parameter for e in held] == [name, "q\ufffd"]
    assert span(held) == [(0, 2), (None, None)]


def test_an_evidence_parameter_longer_than_the_limit_is_the_held_cut_name():
    name = "n" * 300
    surf = surface(tool(properties={name: {"description": "abcdef"}}))
    report, held = resolved(surf, item(field="parameter", parameter=name, start=0, end=2))
    assert [p.name for p in report.tools[0].parameters] == [name[:200]]
    assert held[0].parameter == name[:200]
    assert span(held) == [(0, 2)]


def test_parameters_whose_names_share_their_first_200_characters_need_equal_descriptions():
    one, other = "n" * 200 + "1", "n" * 200 + "2"
    differing = surface(
        tool(properties={one: {"description": "abcdef"}, other: {"description": "abcxyz"}})
    )
    _, held = resolved(differing, item(field="parameter", parameter=one, start=0, end=2))
    assert held[0].parameter == "n" * 200
    assert span(held) == [(None, None)]
    same = surface(
        tool(properties={one: {"description": "abcdef"}, other: {"description": "abcdef"}})
    )
    _, held = resolved(same, item(field="parameter", parameter=one, start=0, end=2))
    assert span(held) == [(0, 2)]


def test_items_without_a_span_are_kept_as_they_are():
    items = [
        item(field="required", note="n1"),
        item(field="annotations", tool="gone", note="n2"),
        item(field="surface", note="n3"),
        item(field="parameter", parameter="nope", note="n4"),
    ]
    _, held = resolved(surface(tool()), *items)
    assert held == items


def test_note_tool_and_parameter_are_cleaned():
    surf = surface(tool(name="t\ud800", description="x"))
    _, held = resolved(
        surf,
        item(tool="t\ud800", field="parameter", parameter="p\ud800", note="n\ud800"),
        tool_name="t\ud800",
    )
    assert (held[0].tool, held[0].parameter, held[0].note) == ("t\ufffd", "p\ufffd", "n\ufffd")


def test_a_name_with_a_lone_surrogate_before_the_span_nulls_it():
    surf = surface(tool(name="a\ud800bcd"))
    _, held = resolved(surf, item(field="name", start=3, end=4), tool_name="a\ud800bcd")
    assert span(held) == [(None, None)]
    _, held = resolved(surf, item(field="name", start=0, end=1), tool_name="a\ud800bcd")
    assert span(held) == [(0, 1)]


def test_a_finding_is_held_once_with_its_resolved_evidence():
    surf = surface(tool(description="hello"))
    report, held = resolved(surf, item(start=0, end=3), item(start=0, end=99))
    assert not hasattr(report.tools[0], "findings")
    assert report.findings[0].evidence == held


def test_the_text_cut_by_the_budget_nulls_a_span_past_it(monkeypatch):
    import vetlayer.render as render

    monkeypatch.setattr(render, "TEXT_BUDGET", 100)
    surf = surface(tool(name="t", description="d" * 80), tool(name="u", description="e" * 40))
    _, held = resolved(surf, item(start=0, end=50), item(start=0, end=51))
    assert span(held) == [(0, 50), (None, None)]


def test_evidence_round_trips_through_the_json():
    from vetlayer.render import Report
    from vetlayer.report_json import report_json

    surf = surface(tool(description="hello"))
    report, _ = resolved(surf, item(start=0, end=3), item(field="surface", note="n"))
    assert Report.model_validate_json(report_json(report)) == report


def test_every_rule_finding_on_the_bike_shop_resolves_against_the_held_report():
    from pathlib import Path

    from vetlayer.rules import run
    from vetlayer.surface import load_file

    shop = load_file(Path(__file__).resolve().parent / "fixtures" / "bikeshop.json")
    report = build_report(shop, run(shop))
    held = {t.name: t for t in report.tools}
    raw = {t.name: t for t in shop.tools}
    assert {f.rule for f in report.findings} >= {"R1", "R4", "R5", "R6", "R7", "R9", "R11"}
    for found in report.findings:
        assert found.evidence
        for e in found.evidence:
            target = e.tool if e.tool is not None else found.tool
            if e.tool is not None:
                assert e.tool in held
            if e.field == "parameter" and e.parameter is not None:
                assert e.parameter in [p.name for p in held[target].parameters]
            if found.rule == "R7":
                param = next(p for p in held[target].parameters if p.name == e.parameter)
                text = raw[target].input_schema["properties"][e.parameter]["description"]
                assert param.description[e.start : e.end] == text[e.start : e.end]
                assert param.description[e.start : e.end] == "open, in_progress, done"


def test_evidence_tool_and_parameter_are_the_cleaned_names_the_report_holds():
    from vetlayer.rules import r6, r7

    name = "t\ud800"
    prop = "p\ud800"
    surf = surface(
        tool(
            name=name,
            properties={
                prop: {"type": "string", "description": "Mode: fast, slow"},
                "o": {"type": "object"},
            },
        ),
        tool(name="get_a"),
    )
    found = [*r7.RULE.check(surf), *r6.RULE.check(surf)]
    report = build_report(surf, found)
    cleaned = report.tools[0]
    assert cleaned.name == "t\ufffd" and cleaned.parameters[0].name == "p\ufffd"
    assert [(f.tool, f.evidence[0].parameter) for f in report.findings] == [
        ("t\ufffd", "p\ufffd"),
        ("t\ufffd", "o"),
    ]
    first = report.findings[0].evidence[0]
    assert cleaned.parameters[0].description[first.start : first.end] == "fast, slow"
