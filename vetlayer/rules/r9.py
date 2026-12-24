"""R9: every write proposes, then confirms, then executes."""

from collections import Counter
from typing import Any

from vetlayer.rules.evidence import parameter_count, write_evidence
from vetlayer.rules.finding import Evidence, Finding, Severity, doc_url
from vetlayer.rules.words import (
    GENERIC_CONFIRM_OBJECTS,
    PROTOCOL_WORDS,
    WEAK_WRITE_WORDS,
    is_confirmation_parameter,
    is_protocol_tool,
    tokens,
    write_indicator_span,
)
from vetlayer.surface import Surface, Tool

FIX = (
    "add a confirmation token parameter or a sibling propose/confirm tool, so it runs only "
    "after a person approves"
)


class WritesNeedConfirmation:
    """Flag a tool that looks like a write but has no confirmation of any kind.

    The rule's `severity` is the most severe level it reports. A write found only by one of
    WEAK_WRITE_WORDS in its name or description is reported as a warning.
    """

    id = "R9"
    title = "Every write proposes, then confirms, then executes"
    severity: Severity = "critical"

    def check(self, surface: Surface) -> list[Finding]:
        findings: list[Finding] = []
        for index, tool in enumerate(surface.tools):
            indicator = write_indicator_span(tool.name, tool.description, tool.annotations)
            if indicator is None:
                continue
            if _has_confirmation_parameter(tool) or _has_sibling_confirm(surface, index):
                continue
            word, where, start, end = indicator
            count = parameter_count(tool.input_schema)
            findings.append(
                Finding(
                    rule=self.id,
                    severity=_severity(word, where),
                    tool=tool.name,
                    message=(
                        f'looks like a write ("{word}" in its {where}) with no confirmation: {FIX}'
                    ),
                    fix=FIX,
                    doc=doc_url(self.id),
                    evidence=[
                        write_evidence(word, where, start, end),
                        Evidence(field="parameter", note=_no_confirmation_note(count)),
                    ],
                )
            )
        return findings


def _severity(word: str, where: str) -> Severity:
    """A warning for a write found only by a weak word in its name or description, else critical."""
    if where in ("name", "description") and word in WEAK_WRITE_WORDS:
        return "warning"
    return "critical"


def _no_confirmation_note(count: int) -> str:
    if count == 0:
        return "no parameters, and no propose or confirm tool for it"
    noun = "1 parameter" if count == 1 else f"{count} parameters"
    return f"no confirmation parameter among {noun}, and no propose or confirm tool for it"


def _has_confirmation_parameter(tool: Tool) -> bool:
    properties: Any = tool.input_schema.get("properties")
    if not isinstance(properties, dict):
        return False
    return any(isinstance(key, str) and is_confirmation_parameter(key) for key in properties)


def _has_sibling_confirm(surface: Surface, index: int) -> bool:
    write_tokens = Counter(tokens(surface.tools[index].name))
    for other_index, other in enumerate(surface.tools):
        if other_index == index or not is_protocol_tool(other.name):
            continue
        remaining = [t for t in tokens(other.name) if t not in PROTOCOL_WORDS]
        if Counter(remaining) == write_tokens or all(
            t in GENERIC_CONFIRM_OBJECTS for t in remaining
        ):
            return True
    return False


RULE = WritesNeedConfirmation()
