"""Every finding carries its fix as a field of its own, and the message ends with it."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from vetlayer.render import build_report
from vetlayer.report_json import report_json
from vetlayer.rules import Finding, run
from vetlayer.rules.finding import doc_url
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SURFACES = [
    "bikeshop.json",
    *sorted(str(p.relative_to(FIXTURES)) for p in FIXTURES.glob("*/bad.json")),
]


@pytest.mark.parametrize("name", SURFACES)
def test_every_finding_has_a_fix_its_message_ends_with(name):
    found = run(load_file(FIXTURES / name))
    assert found
    for f in found:
        assert f.fix
        assert f.message.endswith(f.fix)
        assert f.message[-len(f.fix) - 2 : -len(f.fix)] in (": ", "; ")


def test_finding_places_fix_after_message():
    assert list(Finding.model_fields) == [
        "rule",
        "severity",
        "tool",
        "message",
        "fix",
        "doc",
        "evidence",
    ]


def test_a_fix_the_message_does_not_end_with_is_refused():
    with pytest.raises(ValidationError, match="message must end with"):
        Finding(rule="R4", severity="info", message="a: b", fix="c", doc=doc_url("R4"))


def test_a_finding_without_a_fix_loads_with_an_empty_fix():
    old = {"rule": "R4", "severity": "info", "tool": None, "message": "m", "doc": doc_url("R4")}
    found = Finding.model_validate_json(json.dumps(old))
    assert found.fix == ""


def test_a_report_without_fix_keys_loads_with_empty_fixes():
    surface = load_file(FIXTURES / "bikeshop.json")
    document = json.loads(report_json(build_report(surface, run(surface))))
    for f in document["findings"]:
        del f["fix"]
    for tool in document["tools"]:
        for f in tool["findings"]:
            del f["fix"]
    from vetlayer.render import Report

    loaded = Report.model_validate_json(json.dumps(document))
    assert all(f.fix == "" for f in loaded.findings)


def test_the_report_carries_the_fix_cleaned_like_the_message():
    surface = load_file(FIXTURES / "bikeshop.json")
    report = build_report(surface, run(surface))
    assert report.findings
    for f in report.findings:
        assert f.fix
        assert f.message.endswith(f.fix)
        assert list(f.model_dump())[3:5] == ["message", "fix"]

    def key(f):
        return (f.rule, f.tool, f.message, f.fix)

    expected = sorted(key(f) for f in run(surface))
    assert sorted(key(f) for f in report.findings) == expected
    in_tools = [f for t in report.tools for f in t.findings]
    assert in_tools
    assert all(f.fix and f.message.endswith(f.fix) for f in in_tools)
    assert sorted(key(f) for f in in_tools if f.tool is not None) == sorted(
        key(f) for f in run(surface) if f.tool is not None
    )
