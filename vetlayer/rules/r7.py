"""R7: a parameter whose description lists its allowed values has an enum."""

from typing import Any

from vetlayer.rules.finding import Finding, Severity, doc_url
from vetlayer.rules.words import lists_allowed_values
from vetlayer.surface import Surface, Tool, one_line


class EnumsOverFreeStrings:
    """Flag a string parameter that lists its allowed values in prose but has no enum."""

    id = "R7"
    title = "Enums over free strings where the set is known"
    severity: Severity = "warning"

    def check(self, surface: Surface) -> list[Finding]:
        return [
            Finding(
                rule=self.id,
                severity=self.severity,
                tool=tool.name,
                message=(
                    f'parameter "{one_line(name, 60) or "?"}" lists its allowed values in the '
                    "description but has no enum: add an enum, so an agent cannot pass a value "
                    "the server will reject"
                ),
                doc=doc_url(self.id),
            )
            for tool in surface.tools
            for name in _listing_string_parameters(tool)
        ]


def _listing_string_parameters(tool: Tool) -> list[str]:
    properties: Any = tool.input_schema.get("properties")
    if not isinstance(properties, dict):
        return []
    return [
        name
        for name, schema in properties.items()
        if isinstance(name, str) and isinstance(schema, dict) and _is_free_listing_string(schema)
    ]


def _is_free_listing_string(schema: dict[str, Any]) -> bool:
    declared = schema.get("type")
    if declared != "string" and not (isinstance(declared, list) and "string" in declared):
        return False
    if "enum" in schema or "const" in schema:
        return False
    description = schema.get("description")
    return isinstance(description, str) and lists_allowed_values(description)


RULE = EnumsOverFreeStrings()
