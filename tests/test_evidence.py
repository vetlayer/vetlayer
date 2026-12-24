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
