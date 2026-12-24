"""R4: do not ship the same action under two names."""

from dataclasses import dataclass
from typing import Literal

from vetlayer.rules.evidence import text_evidence
from vetlayer.rules.finding import Evidence, Finding, Severity, doc_url
from vetlayer.rules.words import (
    DESCRIPTION_DUPLICATE_THRESHOLD,
    is_protocol_tool,
    tokens,
    verb_and_object,
    verb_group,
)
from vetlayer.surface import Surface, Tool, one_line

_SAME_NAME = "same verb and object in the name"
_SAME_DESCRIPTION = "near-identical descriptions"


@dataclass(frozen=True)
class _Profile:
    """What a tool's name and description say, computed once per tool."""

    tool: Tool
    name_tokens: tuple[str, ...]
    verb_and_object: tuple[str, tuple[str, ...]] | None
    description_tokens: frozenset[str]


class SameActionTwoNames:
    """Flag two tools that share a verb and object in the name, or have near-identical text."""

    id = "R4"
    title = "Do not ship the same action under two names"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        profiles = [
            _Profile(
                tool=tool,
                name_tokens=tuple(tokens(tool.name)),
                verb_and_object=verb_and_object(tool.name),
                description_tokens=frozenset(tokens(tool.description)),
            )
            for tool in surface.tools
            if not is_protocol_tool(tool.name)
        ]
        findings: list[Finding] = []
        for index, first in enumerate(profiles):
            for second in profiles[index + 1 :]:
                reasons = _reasons(first, second)
                if reasons:
                    findings.append(self._finding(first.tool, second.tool, reasons))
        return findings

    def _finding(self, first: Tool, second: Tool, reasons: list[str]) -> Finding:
        other = one_line(second.name, 60) or "?"
        return Finding(
            rule=self.id,
            severity=self.severity,
            tool=first.name,
            message=(
                f'same action as "{other}" ({"; ".join(reasons)}): '
                "keep one tool and remove or rename the other"
            ),
            doc=doc_url(self.id),
            evidence=_evidence(second.name, reasons),
        )


def _evidence(other: str, reasons: list[str]) -> list[Evidence]:
    """For each reason, an item on the finding's own tool and one on `other`, as served."""
    items: list[Evidence] = []
    for reason in reasons:
        field: Literal["name", "description"] = "name" if reason == _SAME_NAME else "description"
        note = _SAME_NAME if reason == _SAME_NAME else "near-identical description"
        items.append(text_evidence(field, note))
        items.append(text_evidence(field, note, other))
    return items


def _reasons(first: _Profile, second: _Profile) -> list[str]:
    reasons: list[str] = []
    if _same_name_signal(first, second):
        reasons.append(_SAME_NAME)
    if _same_description_signal(first, second):
        reasons.append(_SAME_DESCRIPTION)
    return reasons


def _same_name_signal(first: _Profile, second: _Profile) -> bool:
    if first.name_tokens and first.name_tokens == second.name_tokens:
        return True
    if first.verb_and_object is None or second.verb_and_object is None:
        return False
    (verb_a, object_a), (verb_b, object_b) = first.verb_and_object, second.verb_and_object
    return bool(object_a) and object_a == object_b and verb_b in verb_group(verb_a)


def _same_description_signal(first: _Profile, second: _Profile) -> bool:
    if first.verb_and_object is not None and second.verb_and_object is not None:
        verb_a, verb_b = first.verb_and_object[0], second.verb_and_object[0]
        if verb_b not in verb_group(verb_a):
            return False
    left, right = first.description_tokens, second.description_tokens
    if not left or not right:
        return False
    return len(left & right) / len(left | right) >= DESCRIPTION_DUPLICATE_THRESHOLD


RULE = SameActionTwoNames()
