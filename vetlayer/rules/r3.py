"""R3: budget the always-on surface."""

from vetlayer.rules.evidence import surface_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.surface import Surface

WARNING_OVER = 15
CRITICAL_OVER = 25
FIX = (
    "keep the always-on set small, move the rest into playbooks or a sub-surface the agent "
    "enables on demand"
)


class BudgetTheSurface:
    """Flag a surface with more than 15 tools (warning) or more than 25 (critical)."""

    id = "R3"
    title = "Budget the always-on surface"
    severity: Severity = "critical"

    def check(self, surface: Surface) -> list[Finding]:
        count = len(surface.tools)
        if count > CRITICAL_OVER:
            return [self._finding("critical", count, CRITICAL_OVER)]
        if count > WARNING_OVER:
            return [self._finding("warning", count, WARNING_OVER)]
        return []

    def _finding(self, severity: Severity, count: int, limit: int) -> Finding:
        return Finding(
            rule=self.id,
            severity=severity,
            message=(
                f"{count} tools, over the budget of {limit}: agents choose worse and context "
                f"fills as tools grow; {FIX}"
            ),
            fix=FIX,
            doc=doc_url(self.id),
            evidence=[surface_evidence(f"{count} tools; the budget is {limit}")],
        )


RULE = BudgetTheSurface()
