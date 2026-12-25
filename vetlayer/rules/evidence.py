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


def counted(count: int, noun: str) -> str:
    """`count` and `noun`, with an "s" on the noun unless the count is one."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def surface_evidence(note: str) -> Evidence:
    """An item about the tool list as a whole."""
    return Evidence(field="surface", note=note)


def text_evidence(
    field: Literal["name", "description"], note: str, tool: str | None = None
) -> Evidence:
    """An item on a tool's name or description as a whole, with no span.

    `tool` is the tool as served when it is not the finding's own tool.
    """
    return Evidence(tool=tool, field=field, note=note)


def parameter_evidence(
    name: str, note: str, start: int | None = None, end: int | None = None
) -> Evidence:
    """An item on the parameter `name` as served; `start` and `end` index its description."""
    return Evidence(field="parameter", parameter=name, start=start, end=end, note=note)


def required_evidence(count: int) -> Evidence:
    """An item on the number of required parameters of the finding's tool."""
    return Evidence(field="required", note=f"{counted(count, 'required parameter')}")


def recording_evidence(note: str) -> Evidence:
    """An item about the recorded sessions: counts and tool names, never recorded text."""
    return Evidence(field="recording", note=note)
