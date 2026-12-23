"""R5: a description says when to use the tool and when not to."""

from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import WHEN_WORDS, tokens
from vetlayer.surface import Surface, Tool

MIN_WORDS = 20
_ADVICE = (
    "say what the tool does, when to use it, what to use instead in near cases, "
    "and add one example call"
)


class DescriptionSaysWhen:
    """Flag a description that is empty (critical), short or silent on when to use the tool."""

    id = "R5"
    title = "A description says when to use the tool and when not to"
    severity: Severity = "critical"

    def check(self, surface: Surface) -> list[Finding]:
        findings: list[Finding] = []
        for tool in surface.tools:
            found = self._finding(tool)
            if found is not None:
                findings.append(found)
        return findings

    def _finding(self, tool: Tool) -> Finding | None:
        description_tokens = tokens(tool.description)
        if not description_tokens:
            return self._build(tool, "critical", f"description is empty: {_ADVICE}")
        reasons: list[str] = []
        count = len(tool.description.split())
        if count < MIN_WORDS:
            reasons.append(f"only {count} of the {MIN_WORDS} words wanted")
        if not any(token in WHEN_WORDS for token in description_tokens):
            reasons.append("nothing saying when to use it")
        if not reasons:
            return None
        return self._build(
            tool, "warning", f"description is thin ({'; '.join(reasons)}): {_ADVICE}"
        )

    def _build(self, tool: Tool, severity: Severity, message: str) -> Finding:
        return Finding(
            rule=self.id,
            severity=severity,
            tool=tool.name,
            message=message,
            doc=doc_url(self.id),
        )


RULE = DescriptionSaysWhen()
