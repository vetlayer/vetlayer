"""R1: tools are tasks, not endpoints."""

from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import mirrors_endpoint
from vetlayer.surface import Surface


class ToolsAreTasksNotEndpoints:
    """Flag a surface where more than half the tools are named like REST endpoints."""

    id = "R1"
    title = "Tools are tasks, not endpoints"
    severity: Severity = "critical"

    def check(self, surface: Surface) -> list[Finding]:
        total = len(surface.tools)
        matches = sum(1 for t in surface.tools if mirrors_endpoint(t.name))
        if matches * 2 <= total:
            return []
        return [
            Finding(
                rule=self.id,
                severity=self.severity,
                message=(
                    f"{matches} of {total} tools are named like REST endpoints (verb_noun or "
                    "verb_noun_by_id): design tools around the tasks an agent carries out, "
                    "not one per endpoint"
                ),
                doc=doc_url(self.id),
            )
        ]


RULE = ToolsAreTasksNotEndpoints()
