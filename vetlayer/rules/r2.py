"""R2: a direct tool only where a record moves."""

from vetlayer.rules.evidence import counted, surface_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import read_indicator, write_indicator
from vetlayer.surface import Surface

RATIO = 3


class DirectToolOnlyWhereARecordMoves:
    """Flag a surface with at least three read tools for every write tool."""

    id = "R2"
    title = "A direct tool only where a record moves"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        reads = sum(
            1 for t in surface.tools if read_indicator(t.name, t.description, t.annotations)
        )
        writes = sum(
            1 for t in surface.tools if write_indicator(t.name, t.description, t.annotations)
        )
        if writes < 1 or reads < RATIO * writes:
            return []
        noun = "write tool" if writes == 1 else "write tools"
        return [
            Finding(
                rule=self.id,
                severity=self.severity,
                message=(
                    f"{reads} read tools for {writes} {noun}, three to one or more: fold the "
                    "reads into a few broad search tools with filters, and keep one tool per "
                    "write"
                ),
                doc=doc_url(self.id),
                evidence=[
                    surface_evidence(
                        f"{counted(reads, 'read tool')} and {counted(writes, 'write tool')}"
                    )
                ],
            )
        ]


RULE = DirectToolOnlyWhereARecordMoves()
