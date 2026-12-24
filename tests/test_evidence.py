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
    assert list(Finding.model_fields) == ["rule", "severity", "tool", "message", "doc", "evidence"]
    assert list(found.model_dump()) == ["rule", "severity", "tool", "message", "doc", "evidence"]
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


def test_a_parameter_dropped_by_a_cap_nulls_the_span():
    long = "n" * 201
    surf = surface(tool(description="x", properties={long: {"description": "abcdef"}}))
    _, held = resolved(surf, item(field="parameter", parameter=long, start=0, end=2))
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


def test_the_first_tool_with_a_name_decides_the_value():
    surf = surface(tool(name="t", description="short"), tool(name="t", description="a longer one"))
    _, held = resolved(surf, item(start=0, end=10))
    assert span(held) == [(None, None)]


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


def test_the_two_copies_of_a_finding_are_equal():
    surf = surface(tool(description="hello"))
    report, held = resolved(surf, item(start=0, end=3), item(start=0, end=99))
    assert report.tools[0].findings == report.findings
    assert report.tools[0].findings[0].evidence == held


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
