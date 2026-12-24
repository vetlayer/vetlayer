"""A report of 2000 tools fits the 256 KiB compressed that the site accepts."""

import zlib

import pytest
from synthetic import surface

import vetlayer.render as render
from vetlayer.render import build_report
from vetlayer.report_json import report_json
from vetlayer.rules import run

SITE_LIMIT = 262_144


def test_a_report_of_2000_tools_fits_the_site_limit_and_holds_an_equal_share_of_text():
    surf = surface(11, 2000, 600, 1.0, 12)
    findings = run(surf)
    report = build_report(surf, findings)
    size = len(zlib.compress(report_json(report).encode(), 6))
    assert size <= SITE_LIMIT
    share = render.TEXT_BUDGET // 2000
    assert share == 80
    assert len(report.tools) == 2000
    for held in report.tools:
        assert render._definition_length(held) <= share


def test_the_synthetic_surface_is_the_same_for_the_same_seed():
    first = surface(3, 20, 300, 1.0, 5)
    assert surface(3, 20, 300, 1.0, 5) == first
    assert surface(4, 20, 300, 1.0, 5) != first


@pytest.mark.parametrize("count", [1, 7])
def test_the_generator_makes_distinct_tool_names(count):
    names = [t.name for t in surface(5, count * 50, 200, 0.5, 3).tools]
    assert len(set(names)) == len(names)
