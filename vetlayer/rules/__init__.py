"""Lint rules: the registry, ordering of findings and a runner."""

from collections.abc import Sequence

from vetlayer.rules import r1, r2, r3, r4, r5, r6, r7, r9, r11
from vetlayer.rules.finding import (
    DOC_BASE,
    SEVERITY_ORDER,
    Finding,
    Rule,
    Severity,
    doc_url,
)
from vetlayer.surface import Surface

__all__ = [
    "DOC_BASE",
    "RULES",
    "SEVERITY_ORDER",
    "Finding",
    "Rule",
    "Severity",
    "doc_url",
    "exit_code",
    "rule_number",
    "run",
    "sort_findings",
]

# Rules in ascending id order. Rules that need a recording are not registered here.
RULES: tuple[Rule, ...] = (
    r1.RULE,
    r2.RULE,
    r3.RULE,
    r4.RULE,
    r5.RULE,
    r6.RULE,
    r7.RULE,
    r9.RULE,
    r11.RULE,
)


def rule_number(rule_id: str) -> int:
    """The digits of a rule id as a number, so R9 orders before R10."""
    return int(rule_id.lstrip("Rr"))


def sort_findings(findings: Sequence[Finding]) -> list[Finding]:
    """Order by severity, then tool (unnamed first), rule number, then message."""
    return sorted(
        findings,
        key=lambda f: (
            SEVERITY_ORDER.index(f.severity),
            f.tool is not None,
            f.tool or "",
            rule_number(f.rule),
            f.message,
        ),
    )


def run(surface: Surface, rules: Sequence[Rule] | None = None) -> list[Finding]:
    """Run every rule (default: the registry) and return the sorted findings."""
    found: list[Finding] = []
    for rule in RULES if rules is None else rules:
        found.extend(rule.check(surface))
    return sort_findings(found)


def exit_code(findings: Sequence[Finding], fail_on: str = "critical") -> int:
    """Process exit code for a lint run: 1 when a finding is at or above `fail_on`, else 0.

    Raises ValueError for a threshold that is not a severity.
    """
    if fail_on not in SEVERITY_ORDER:
        raise ValueError(f"unknown severity: {fail_on!r}")
    limit = SEVERITY_ORDER.index(fail_on)
    return 1 if any(SEVERITY_ORDER.index(f.severity) <= limit for f in findings) else 0
