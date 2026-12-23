"""R11: a write takes an idempotency key, so a retried call does not repeat it."""

from typing import Any

from vetlayer.rules.finding import Finding, Severity, WriteFlag, doc_url
from vetlayer.rules.words import is_idempotency_parameter, write_indicator
from vetlayer.surface import Surface, Tool


class WritesAreIdempotent:
    """Flag a tool that looks like a write but has no idempotency key parameter."""

    id = "R11"
    title = "Writes are idempotent"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        return [flag.finding for flag in self.flags(surface)]

    def flags(self, surface: Surface) -> list[WriteFlag]:
        """The findings of `check`, in the same order, each with its write indicator."""
        flags: list[WriteFlag] = []
        for tool in surface.tools:
            indicator = write_indicator(tool.name, tool.description, tool.annotations)
            if indicator is None or _has_idempotency_parameter(tool):
                continue
            word, where = indicator
            finding = Finding(
                rule=self.id,
                severity=self.severity,
                tool=tool.name,
                message=(
                    f'looks like a write ("{word}" in its {where}) with no idempotency key: '
                    "add an idempotency key parameter, so a retried call does not repeat "
                    "the write"
                ),
                doc=doc_url(self.id),
            )
            flags.append(WriteFlag(finding, word, where))
        return flags


def _has_idempotency_parameter(tool: Tool) -> bool:
    properties: Any = tool.input_schema.get("properties")
    if not isinstance(properties, dict):
        return False
    return any(isinstance(key, str) and is_idempotency_parameter(key) for key in properties)


RULE = WritesAreIdempotent()
