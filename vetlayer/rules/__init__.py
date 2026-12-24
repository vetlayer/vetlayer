"""Lint rules: the registry, ordering of findings and a runner."""

from collections.abc import Sequence
from typing import NamedTuple

from vetlayer.rules import r1, r2, r3, r4, r5, r6, r7, r9, r11
from vetlayer.rules.finding import (
    DOC_BASE,
    SEVERITY_ORDER,
    Evidence,
    Finding,
    Rule,
    Severity,
    doc_url,
)
from vetlayer.surface import Surface

__all__ = [
    "DOC_BASE",
    "NOT_RUN",
    "NotRun",
    "RULES",
    "RULE_TOTAL",
    "SEVERITY_ORDER",
    "Evidence",
    "Finding",
    "Rule",
    "Severity",
    "doc_url",
    "exit_code",
    "finding_sort_key",
    "rule_number",
    "run",
    "sort_findings",
]

# Rules in ascending id order. Rules that need more than a tool list are listed in NOT_RUN.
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


class NotRun(NamedTuple):
    """A rule that needs more than a tool list: its id, title and what it needs."""

    id: str
    title: str
    needs: str


# Rules that `run` does not apply, in ascending id order.
NOT_RUN: tuple[NotRun, ...] = (
    NotRun(
        "R8",
        "Errors are instructions",
        "recorded sessions, to read the error results tools return",
    ),
    NotRun(
        "R10",
        "The agent can never do more than the person behind it",
        "the server's auth configuration and recorded sessions",
    ),
    NotRun("R12", "Cap tool calls per session", "recorded sessions, to count the calls in each"),
    NotRun(
        "R13",
        "A playbook ships only if the plain-text version works",
        "a playbook and recorded sessions to run it against",
    ),
    NotRun("R14", "Bound every result", "recorded sessions, to measure result sizes"),
)

RULE_TOTAL = len(RULES) + len(NOT_RUN)  # every rule of the published set


def rule_number(rule_id: str) -> int:
    """The digits of a rule id as a number, so R9 orders before R10."""
    return int(rule_id.lstrip("Rr"))


def finding_sort_key(found: Finding) -> tuple[int, bool, str, int, str]:
    """The key of `sort_findings`: severity, tool (unnamed first), rule number, message."""
    return (
        SEVERITY_ORDER.index(found.severity),
        found.tool is not None,
        found.tool or "",
        rule_number(found.rule),
        found.message,
    )


def sort_findings(findings: Sequence[Finding]) -> list[Finding]:
    """Order by severity, then tool (unnamed first), rule number, then message."""
    return sorted(findings, key=finding_sort_key)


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
