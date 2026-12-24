"""R5: a description says when to use the tool and when not to.

One finding per tool at most, at one of three levels:

- critical: the description has no word at all.
- warning: fewer than `MIN_WORDS` whitespace-separated words (thin).
- info: `MIN_WORDS` words or more, but none of `WHEN_WORDS`.

A description of `MIN_WORDS` words or more with a when word is not flagged.
"""

from vetlayer.rules.evidence import counted, text_evidence
from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import WHEN_WORDS, tokens
from vetlayer.surface import Surface, Tool

MIN_WORDS = 20
# The words of `WHEN_WORDS` in the order the info message lists them.
WHEN_WORDS_SHOWN = ("use", "when", "for", "instead", "before", "after", "only")
FIX = (
    "say what the tool does, when to use it, what to use instead in near cases, "
    "and add one example call"
)
FIX_NO_WHEN = "say when to reach for the tool and what to use instead in near cases"
_NO_WHEN_MESSAGE = (
    f'description has no "when to use" language ({", ".join(WHEN_WORDS_SHOWN)}): {FIX_NO_WHEN}'
)


class DescriptionSaysWhen:
    """Flag a description that is empty (critical), short (warning) or long but silent on
    when to use the tool (info)."""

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
            return self._build(tool, "critical", f"description is empty: {FIX}", FIX, "no words")
        reasons: list[str] = []
        count = len(tool.description.split())
        if count < MIN_WORDS:
            reasons.append(f"only {count} of the {MIN_WORDS} words wanted")
        silent = not any(token in WHEN_WORDS for token in description_tokens)
        if silent:
            reasons.append("nothing saying when to use it")
        note = counted(count, "word") + (", no when-to-use word" if silent else "")
        if count < MIN_WORDS:
            thin = f"description is thin ({'; '.join(reasons)}): {FIX}"
            return self._build(tool, "warning", thin, FIX, note)
        if reasons:
            return self._build(tool, "info", _NO_WHEN_MESSAGE, FIX_NO_WHEN, note)
        return None

    def _build(self, tool: Tool, severity: Severity, message: str, fix: str, note: str) -> Finding:
        return Finding(
            rule=self.id,
            severity=severity,
            tool=tool.name,
            message=message,
            fix=fix,
            doc=doc_url(self.id),
            evidence=[text_evidence("description", note)],
        )


RULE = DescriptionSaysWhen()
