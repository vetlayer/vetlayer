"""R6: six required parameters at most, and no free-form object parameters."""

from typing import Any

from vetlayer.rules.evidence import parameter_evidence, required_evidence
from vetlayer.rules.finding import Evidence, Finding, Severity, doc_url
from vetlayer.surface import Surface, Tool, one_line

MAX_REQUIRED = 6
# Keys that give an object parameter a shape of its own.
_SHAPING_KEYS = ("patternProperties", "$ref", "oneOf", "anyOf", "allOf")
FIX_REQUIRED = "make some optional with defaults, or split the tool by task"
FIX_FREE_FORM = "replace it with a few typed parameters"


class SixRequiredParametersAtMost:
    """Flag a tool with more than six required parameters or a free-form object parameter."""

    id = "R6"
    title = "Six required parameters at most"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        findings: list[Finding] = []
        for tool in surface.tools:
            required = _required_count(tool)
            if required > MAX_REQUIRED:
                findings.append(
                    self._finding(
                        tool,
                        f"has {required} required parameters; past six, agents guess: "
                        f"{FIX_REQUIRED}",
                        FIX_REQUIRED,
                        required_evidence(required),
                    )
                )
            for name in _free_form_object_parameters(tool):
                label = one_line(name, 60) or "?"
                findings.append(
                    self._finding(
                        tool,
                        f'parameter "{label}" is a free-form object with no schema: '
                        f"{FIX_FREE_FORM}",
                        FIX_FREE_FORM,
                        parameter_evidence(name, "object type with no properties and no schema"),
                    )
                )
        return findings

    def _finding(self, tool: Tool, message: str, fix: str, evidence: Evidence) -> Finding:
        return Finding(
            rule=self.id,
            severity=self.severity,
            tool=tool.name,
            message=message,
            fix=fix,
            doc=doc_url(self.id),
            evidence=[evidence],
        )


def _required_count(tool: Tool) -> int:
    required: Any = tool.input_schema.get("required")
    if not isinstance(required, list):
        return 0
    return len({entry for entry in required if isinstance(entry, str)})


def _free_form_object_parameters(tool: Tool) -> list[str]:
    properties: Any = tool.input_schema.get("properties")
    if not isinstance(properties, dict):
        return []
    return [
        name
        for name, schema in properties.items()
        if isinstance(name, str) and isinstance(schema, dict) and _is_free_form_object(schema)
    ]


def _is_free_form_object(schema: dict[str, Any]) -> bool:
    declared = schema.get("type")
    if declared != "object" and not (isinstance(declared, list) and "object" in declared):
        return False
    if schema.get("properties"):
        return False
    if schema.get("additionalProperties", True) not in (True, {}):
        return False
    return not any(schema.get(key) for key in _SHAPING_KEYS)


RULE = SixRequiredParametersAtMost()
