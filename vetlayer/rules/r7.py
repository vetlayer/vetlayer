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
    if not _is_string_parameter(schema) or _is_constrained(schema):
        return False
    description = schema.get("description")
    return isinstance(description, str) and lists_allowed_values(description)


def _is_string_parameter(schema: dict[str, Any]) -> bool:
    """True when the schema is a string, or a string that may also be null.

    The top-level `type` counts when it is `"string"` or a list of only `"string"` and
    `"null"` that holds `"string"`. An `anyOf` or `oneOf` counts when it is non-empty and every
    branch passes that same test on its own `type`, with at least one string branch; a branch
    that is not an object, or has no `type`, fails it. Any other type (`["string", "integer"]`,
    `"object"`) is not a string parameter.
    """
    if _is_string_or_null_type(schema.get("type")):
        return True
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if not isinstance(branches, list) or not branches:
            continue
        kinds = [branch.get("type") if isinstance(branch, dict) else None for branch in branches]
        if all(_is_string_or_null_type(kind) or kind == "null" for kind in kinds) and any(
            _is_string_or_null_type(kind) for kind in kinds
        ):
            return True
    return False


def _is_string_or_null_type(declared: Any) -> bool:
    """True for `"string"`, or a list of only `"string"` and `"null"` holding `"string"`."""
    if declared == "string":
        return True
    return (
        isinstance(declared, list)
        and "string" in declared
        and all(kind in ("string", "null") for kind in declared)
    )


def _is_constrained(schema: dict[str, Any]) -> bool:
    """True when the schema, or a branch of its anyOf or oneOf, has an enum or a const."""
    if "enum" in schema or "const" in schema:
        return True
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if isinstance(branches, list):
            for branch in branches:
                if isinstance(branch, dict) and ("enum" in branch or "const" in branch):
                    return True
    return False


RULE = EnumsOverFreeStrings()
