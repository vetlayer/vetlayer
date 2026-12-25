"""Types shared by every rule: severity, Finding and the Rule protocol."""

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vetlayer.surface import Surface

Severity = Literal["critical", "warning", "info"]
SEVERITY_ORDER: tuple[str, ...] = ("critical", "warning", "info")
DOC_BASE = "https://vetlayer.dev/rules"


def doc_url(rule_id: str) -> str:
    """Documentation link for a rule; the anchor is the lowercased id."""
    return f"{DOC_BASE}#{rule_id.lower()}"


EvidenceField = Literal[
    "name", "description", "required", "annotations", "parameter", "surface", "recording"
]


class Evidence(BaseModel):
    """Where in the served definition a finding rests. Field order is the order of the JSON output.

    `tool` names the tool the item points at when it is not the finding's own tool; null means
    the finding's tool, or the whole surface. `parameter` is a parameter name when `field` is
    "parameter"; null there means the tool's parameter list as a whole. `start` and `end` are
    offsets into the field's value (for "parameter", that parameter's description), counted in
    Unicode code points, `end` exclusive; both are null when the whole field is meant. A span is
    allowed only for "name", "description" and "parameter" with a parameter name. "surface"
    points at the tool list as a whole and "recording" at the recorded sessions, which a rule
    that reads them counts and never quotes. `note` states the evidence in a few words, not the
    fix.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: str | None = None
    field: EvidenceField
    parameter: str | None = None
    start: int | None = None
    end: int | None = None
    note: str

    @model_validator(mode="after")
    def _check(self) -> "Evidence":
        if self.parameter is not None and self.field != "parameter":
            raise ValueError("parameter may be set only when field is 'parameter'")
        if not self.note:
            raise ValueError("note must not be empty")
        if (self.start is None) != (self.end is None):
            raise ValueError("start and end must both be set or both be null")
        if self.start is not None and self.end is not None:
            if not 0 <= self.start < self.end:
                raise ValueError("a span needs 0 <= start < end")
            spanned = self.field in ("name", "description") or (
                self.field == "parameter" and self.parameter is not None
            )
            if not spanned:
                raise ValueError("this field cannot carry a span")
        return self


class Finding(BaseModel):
    """One problem a rule found. Field order is the order of the JSON output.

    `fix` is the advice the message ends with, kept as a field of its own. It may be empty, and a
    finding loaded without the key gets the empty string. When it is not empty the message ends
    with it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: str = Field(pattern=r"^R[0-9]+$")
    severity: Severity
    tool: str | None = None
    message: str
    fix: str = ""
    doc: str
    evidence: list[Evidence] = []

    @model_validator(mode="after")
    def _message_ends_with_fix(self) -> "Finding":
        if self.fix and not self.message.endswith(self.fix):
            raise ValueError("message must end with fix")
        return self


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
