"""The rule framework: Finding, Rule, ordering and the registry."""

import random
import re

import pytest
from pydantic import ValidationError

from vetlayer.rules import (
    DOC_BASE,
    RULES,
    SEVERITY_ORDER,
    Finding,
    Rule,
    doc_url,
    exit_code,
    rule_number,
    run,
    sort_findings,
)
from vetlayer.surface import Surface


def finding(rule="R9", severity="critical", tool="t", message="m"):
    return Finding(rule=rule, severity=severity, tool=tool, message=message, doc=doc_url(rule))


def test_finding_valid():
    f = finding()
    assert f.doc == "https://vetlayer.dev/rules#r9"
    assert f.tool == "t"


def test_finding_tool_may_be_none():
    assert finding(tool=None).tool is None
    assert Finding(rule="R1", severity="info", message="m", doc="d").tool is None


def test_finding_rejects_unknown_severity():
    with pytest.raises(ValidationError):
        finding(severity="fatal")


@pytest.mark.parametrize("rule_id", ["X1", "R", "R9a", "", "R9\n", "R\u0669"])
def test_finding_rejects_malformed_rule_id(rule_id):
    with pytest.raises(ValidationError):
        finding(rule=rule_id)


def test_finding_rejects_extra_field():
    with pytest.raises(ValidationError):
        Finding(rule="R9", severity="info", message="m", doc="d", extra=1)


def test_finding_is_frozen():
    with pytest.raises(ValidationError):
        finding().message = "other"


def test_finding_dump_key_order():
    assert list(finding().model_dump()) == [
        "rule",
        "severity",
        "tool",
        "message",
        "fix",
        "doc",
        "evidence",
    ]


def test_doc_url():
    assert DOC_BASE == "https://vetlayer.dev/rules"
    assert doc_url("R9") == "https://vetlayer.dev/rules#r9"
    assert doc_url("R10") == "https://vetlayer.dev/rules#r10"


def test_severity_order():
    assert SEVERITY_ORDER == ("critical", "warning", "info")


def test_rule_number():
    assert rule_number("R4") == 4
    assert rule_number("R10") == 10


def test_sort_findings_is_deterministic_for_any_input_order():
    expected = [
        finding("R9", "critical", None, "a"),
        finding("R9", "critical", "alpha", "a"),
        finding("R4", "critical", "beta", "z"),
        finding("R9", "critical", "beta", "a"),
        finding("R9", "critical", "beta", "b"),
        finding("R10", "critical", "beta", "a"),
        finding("R6", "warning", None, "a"),
        finding("R6", "warning", "alpha", "a"),
        finding("R4", "info", "alpha", "a"),
    ]
    rng = random.Random(7)
    for _ in range(20):
        shuffled = expected[:]
        rng.shuffle(shuffled)
        assert sort_findings(shuffled) == expected


class FakeRule:
    def __init__(self, id, severity, findings):
        self.id = id
        self.title = f"fake {id}"
        self.severity = severity
        self._findings = findings
        self.calls = []

    def check(self, surface):
        self.calls.append(surface)
        return list(self._findings)


def test_run_calls_each_rule_and_sorts():
    surface = Surface(tools=[])
    low = FakeRule("R6", "warning", [finding("R6", "warning", "x")])
    high = FakeRule("R9", "critical", [finding("R9", "critical", "y")])
    assert isinstance(high, Rule)
    result = run(surface, [low, high])
    assert [f.rule for f in result] == ["R9", "R6"]
    assert low.calls == [surface]
    assert high.calls == [surface]


def test_run_defaults_to_the_registry():
    assert run(Surface(tools=[])) == run(Surface(tools=[]), RULES)


def test_registry_is_well_formed():
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))
    assert all(re.fullmatch(r"R\d+", i) for i in ids)
    assert [rule_number(i) for i in ids] == sorted(rule_number(i) for i in ids)
    for rule in RULES:
        assert isinstance(rule, Rule)
        assert rule.severity in SEVERITY_ORDER


def test_registry_holds_exactly_these_rules_in_order():
    assert [rule.id for rule in RULES] == [
        "R1",
        "R2",
        "R3",
        "R4",
        "R5",
        "R6",
        "R7",
        "R9",
        "R11",
    ]


EXIT_CODE_ROWS = [
    pytest.param([], "critical", 0, id="none-critical"),
    pytest.param([], "warning", 0, id="none-warning"),
    pytest.param(["info"], "critical", 0, id="info-critical"),
    pytest.param(["info"], "warning", 0, id="info-warning"),
    pytest.param(["warning"], None, 0, id="warning-omitted"),
    pytest.param(["warning"], "critical", 0, id="warning-critical"),
    pytest.param(["warning"], "warning", 1, id="warning-warning"),
    pytest.param(["critical"], None, 1, id="critical-omitted"),
    pytest.param(["critical"], "critical", 1, id="critical-critical"),
    pytest.param(["critical"], "warning", 1, id="critical-warning"),
    pytest.param(["warning", "critical", "info"], "critical", 1, id="mixed-critical"),
    pytest.param(["warning", "critical", "info"], "warning", 1, id="mixed-warning"),
    pytest.param(["info"], "info", 1, id="info-info"),
]


@pytest.mark.parametrize(("severities", "fail_on", "expected"), EXIT_CODE_ROWS)
def test_exit_code(severities, fail_on, expected):
    found = [finding(severity=severity) for severity in severities]
    args = () if fail_on is None else (fail_on,)
    assert exit_code(found, *args) == expected


def test_exit_code_rejects_an_unknown_threshold():
    with pytest.raises(ValueError):
        exit_code([finding()], "error")
