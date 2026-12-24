"""R3: budget the always-on surface."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.finding import Evidence
from vetlayer.rules.r3 import RULE
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"

ROWS = [
    pytest.param(0, [], id="none"),
    pytest.param(1, [], id="one"),
    pytest.param(15, [], id="fifteen-is-fine"),
    pytest.param(16, [("warning", "16 tools, over the budget of 15")], id="sixteen-warns"),
    pytest.param(25, [("warning", "25 tools, over the budget of 15")], id="twenty-five-warns"),
    pytest.param(26, [("critical", "26 tools, over the budget of 25")], id="twenty-six-critical"),
    pytest.param(300, [("critical", "300 tools, over the budget of 25")], id="three-hundred"),
]


@pytest.mark.parametrize(("count", "expected"), ROWS)
def test_tool_count_table(count, expected):
    findings = RULE.check(surface(*(tool(f"tool_{n}") for n in range(count))))
    assert len(findings) == len(expected)
    for found, (severity, fragment) in zip(findings, expected, strict=True):
        assert found.tool is None
        assert found.severity == severity
        assert fragment in found.message
        assert "playbooks" in found.message


def test_message_is_fixed_text_plus_counts():
    (found,) = RULE.check(surface(*(tool(f"t{n}") for n in range(16))))
    assert found.message == (
        "16 tools, over the budget of 15: agents choose worse and context fills as tools "
        "grow; keep the always-on set small, move the rest into playbooks or a sub-surface "
        "the agent enables on demand"
    )


def test_fixtures():
    bad = RULE.check(load_file(FIXTURES / "r3" / "bad.json"))
    assert [(f.tool, f.severity) for f in bad] == [(None, "warning")]
    assert RULE.check(load_file(FIXTURES / "r3" / "clean.json")) == []
    assert len(load_file(FIXTURES / "r3" / "clean.json").tools) == 15
    assert RULE.check(load_file(FIXTURES / "bikeshop.json")) == []
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []


def test_evidence_states_the_count_and_the_budget():
    (found,) = RULE.check(load_file(FIXTURES / "r3" / "bad.json"))
    assert found.evidence == [Evidence(field="surface", note="16 tools; the budget is 15")]
    (found,) = RULE.check(surface(*(tool(f"t{n}") for n in range(26))))
    assert found.severity == "critical"
    assert found.evidence == [Evidence(field="surface", note="26 tools; the budget is 25")]


def test_the_fix_is_the_exact_text_of_the_message_tail():
    [found] = RULE.check(load_file(FIXTURES / "r3" / "bad.json"))
    assert found.fix == (
        "keep the always-on set small, move the rest into playbooks or a sub-surface the agent "
        "enables on demand"
    )
