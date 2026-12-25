"""Rule, severity, tool, message and doc of every finding on the bad fixtures stay as recorded.

`fixtures/message_baseline.json` holds the pinned (rule, severity, tool, message, doc) of every
finding on the fixtures; evidence sits beside the message and must never change it.
"""

import json
from pathlib import Path

import pytest
from recorded_fixtures import surface_fixtures

from vetlayer.rules import run
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BASELINE = json.loads((FIXTURES / "message_baseline.json").read_text())


def test_the_baseline_covers_the_bike_shop_and_every_bad_fixture():
    expected = {"bikeshop.json"} | {
        str(p.relative_to(FIXTURES)) for p in surface_fixtures("bad.json")
    }
    assert set(BASELINE) == expected


@pytest.mark.parametrize("name", sorted(BASELINE))
def test_findings_keep_their_rule_severity_tool_message_and_doc(name):
    found = run(load_file(FIXTURES / name))
    assert [[f.rule, f.severity, f.tool, f.message, f.doc] for f in found] == BASELINE[name]
