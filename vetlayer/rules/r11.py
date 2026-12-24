"""R11: a write takes an idempotency key or is declared idempotent, so a retry repeats nothing.

A tool that looks like a write is flagged unless it has an idempotency key parameter or its
annotations carry `idempotentHint` exactly True.
"""

from typing import Any

from vetlayer.rules.evidence import parameter_count, write_evidence
from vetlayer.rules.finding import Evidence, Finding, Severity, doc_url
from vetlayer.rules.words import (
    declares_idempotent,
    is_idempotency_parameter,
    write_indicator_span,
)
from vetlayer.surface import Surface, Tool

FIX = "add an idempotency key parameter, so a retried call does not repeat the write"


class WritesAreIdempotent:
    """Flag a tool that looks like a write, has no idempotency key parameter and is not
    declared idempotent by `idempotentHint`."""

    id = "R11"
    title = "Writes are idempotent"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        findings: list[Finding] = []
        for tool in surface.tools:
            indicator = write_indicator_span(tool.name, tool.description, tool.annotations)
            if (
                indicator is None
                or declares_idempotent(tool.annotations)
                or _has_idempotency_parameter(tool)
            ):
                continue
            word, where, start, end = indicator
            count = parameter_count(tool.input_schema)
            findings.append(
                Finding(
                    rule=self.id,
                    severity=self.severity,
                    tool=tool.name,
                    message=(
                        f'looks like a write ("{word}" in its {where}) with no idempotency key: '
                        f"{FIX}"
                    ),
                    fix=FIX,
                    doc=doc_url(self.id),
                    evidence=[
                        write_evidence(word, where, start, end),
                        Evidence(field="parameter", note=_no_key_note(count)),
                    ],
                )
            )
        return findings


def _no_key_note(count: int) -> str:
    if count == 0:
        return "no parameters"
    return f"no idempotency key among {'1 parameter' if count == 1 else f'{count} parameters'}"


def _has_idempotency_parameter(tool: Tool) -> bool:
    properties: Any = tool.input_schema.get("properties")
    if not isinstance(properties, dict):
        return False
    return any(isinstance(key, str) and is_idempotency_parameter(key) for key in properties)


RULE = WritesAreIdempotent()
