"""A report of about 2000 tools fits the 256 KiB compressed that the site accepts."""

import zlib

import pytest
from synthetic import surface

import vetlayer.render as render
from vetlayer.render import build_report
from vetlayer.report_json import report_json
from vetlayer.rules import run

SITE_LIMIT = 262_144
ALERT_SIZE = 250_000  # 5% of growth in the report is noticed before the limit is crossed


def compressed_size(surf, findings) -> int:
    return len(zlib.compress(report_json(build_report(surf, findings)).encode(), 6))


def test_a_report_of_2000_tools_fits_the_site_limit_only_with_the_tool_charge(monkeypatch):
    surf = surface(11, 2000, 600, 1.0, 12)
    findings = run(surf)
    assert render.TOOL_CHARGE == 80
    report = build_report(surf, findings)
    size = len(zlib.compress(report_json(report).encode(), 6))
    assert size <= SITE_LIMIT
    assert size <= ALERT_SIZE
    for held in report.tools:
        assert held.description == ""
        assert all(p.description == "" for p in held.parameters)
    monkeypatch.setattr(render, "TOOL_CHARGE", 0)
    assert compressed_size(surf, findings) > SITE_LIMIT


def test_the_synthetic_surface_is_the_same_for_the_same_seed():
    first = surface(3, 20, 300, 1.0, 5)
    assert surface(3, 20, 300, 1.0, 5) == first
    assert surface(4, 20, 300, 1.0, 5) != first


@pytest.mark.parametrize("count", [1, 7])
def test_the_generator_makes_distinct_tool_names(count):
    names = [t.name for t in surface(5, count * 50, 200, 0.5, 3).tools]
    assert len(set(names)) == len(names)
