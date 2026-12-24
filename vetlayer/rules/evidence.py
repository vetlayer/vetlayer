"""Shared builders for the evidence items rules attach."""

from typing import Any, Literal

from vetlayer.rules.finding import Evidence


def write_evidence(word: str, where: str, start: int | None, end: int | None) -> Evidence:
    """The evidence item for a write indicator, as `write_indicator_span` returned it.

    The note quotes `word`, a list member or an annotation key, and never served text.
    """
    if where == "annotations":
        return Evidence(field="annotations", note="destructiveHint is true")
    field: Literal["name", "description"] = "name" if where == "name" else "description"
    return Evidence(field=field, start=start, end=end, note=f'write verb "{word}"')


def parameter_count(input_schema: dict[str, Any]) -> int:
    """The number of top-level properties of an input schema; 0 when they are not a mapping."""
    properties = input_schema.get("properties")
    return len(properties) if isinstance(properties, dict) else 0
