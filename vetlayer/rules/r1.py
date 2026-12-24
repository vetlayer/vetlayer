"""R1: tools are tasks, not endpoints."""

from vetlayer.rules.evidence import text_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import mirrors_endpoint
from vetlayer.surface import Surface

# A surface smaller than this is too small for the share of endpoint-like names to mean anything.
MIN_TOOLS = 4
FIX = "design tools around the tasks an agent carries out, not one per endpoint"


class ToolsAreTasksNotEndpoints:
    """Flag a surface where more than half the tools are named like REST endpoints.

    A surface of fewer than MIN_TOOLS (four) tools is never flagged.
    """

    id = "R1"
    title = "Tools are tasks, not endpoints"
    severity: Severity = "critical"

    def check(self, surface: Surface) -> list[Finding]:
        total = len(surface.tools)
        if total < MIN_TOOLS:
            return []
        matching = [t for t in surface.tools if mirrors_endpoint(t.name)]
        matches = len(matching)
        if matches * 2 <= total:
            return []
        return [
            Finding(
                rule=self.id,
                severity=self.severity,
                message=(
                    f"{matches} of {total} tools are named like REST endpoints (verb_noun or "
                    f"verb_noun_by_id): {FIX}"
                ),
                fix=FIX,
                doc=doc_url(self.id),
                evidence=[
                    text_evidence("name", "named like a REST endpoint", t.name) for t in matching
                ],
            )
        ]


RULE = ToolsAreTasksNotEndpoints()
