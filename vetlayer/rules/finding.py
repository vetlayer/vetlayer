"""Types shared by every rule: severity, Finding and the Rule protocol."""

from typing import Literal, NamedTuple, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from vetlayer.surface import Surface

Severity = Literal["critical", "warning", "info"]
SEVERITY_ORDER: tuple[str, ...] = ("critical", "warning", "info")
DOC_BASE = "https://vetlayer.dev/rules"


def doc_url(rule_id: str) -> str:
    """Documentation link for a rule; the anchor is the lowercased id."""
    return f"{DOC_BASE}#{rule_id.lower()}"


class Finding(BaseModel):
    """One problem a rule found. Field order is the order of the JSON output."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: str = Field(pattern=r"^R[0-9]+$")
    severity: Severity
    tool: str | None = None
    message: str
    doc: str


class WriteFlag(NamedTuple):
    """A finding about a tool that looks like a write, with what made it look like one.

    `word` and `where` are what `write_indicator` returned for that tool, so a caller never has
    to parse them back out of the message.
    """

    finding: Finding
    word: str
    where: str


@runtime_checkable
class Rule(Protocol):
    """A check over a tool surface.

    `severity` is the most severe level the rule can report; each Finding carries the
    level that applies to it, which may be lower.
    """

    id: str
    title: str
    severity: Severity

    def check(self, surface: Surface) -> list[Finding]: ...
