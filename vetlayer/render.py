"""The lint report: one model, built once, and rendered as JSON, Markdown or HTML.

`build_report` makes the `Report`; its JSON is what `lint --format json` prints, and the
Markdown and HTML renderers take only that model, so a stored JSON report renders the same as
a fresh one. Names in the model are always the exact raw strings (the one exception: lone
surrogates, which JSON readers reject, become U+FFFD); `one_line` and escaping live in the
renderers, because the model may come back from the stored JSON of a hostile server.

Pure functions: no I/O, no clock. Server-supplied text (server name and version, tool names,
finding messages) goes through `one_line` and then through the format's escaping, always
together, in `_md` and `_html`. Nothing here may put server text anywhere else.
"""

import html
import json
import math
import re
from collections.abc import Callable, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from vetlayer.rules import RULES, SEVERITY_ORDER, Evidence, Finding, Rule, doc_url
from vetlayer.surface import Surface, Tool, one_line

MESSAGE_LIMIT = 400
# Caps on the served definition text a report holds; lengths count characters of the cleaned text.
DESCRIPTION_LIMIT = 2000  # a tool description
PARAMETER_LIMIT = 50  # parameters held per tool
PARAMETER_NAME_LIMIT = 200  # a longer parameter name is cut
TOOL_NAME_LIMIT = 200  # a longer tool name is cut
SERVER_LIMIT = 200  # a longer server name or version is cut
PARAMETER_DESCRIPTION_LIMIT = 500  # a parameter description
TYPE_LIMIT = 80  # a parameter type
ENUM_LIMIT = 20  # enum values held per parameter
ENUM_VALUE_LIMIT = 80  # a longer string enum value is left out
# The text budget. Each distinct tool is charged TOOL_CHARGE characters against TEXT_BUDGET before
# any of its text. The budget applies when the text plus the charges pass TEXT_BUDGET, and then
# each tool may hold TEXT_BUDGET // tools - TOOL_CHARGE characters (none when that is not
# positive). From 2000 tools on the report holds no definition text. A surface of 139 tools
# holding 110,000 characters is not cut. A report of 2000 tools with about 2.5 findings a tool
# fits the 262,144 compressed bytes the site keeps (measured by tests/test_report_size.py).
TEXT_BUDGET = 160_000  # all definition text of one report, with the charges
TOOL_CHARGE = 80  # characters charged for each distinct tool
_INT_LIMIT = 2**63
_WHOLE_SERVER = "Whole server"
_MD_SPECIAL = re.compile(r"[\\`*_\[\]<>|#!&~$]")
_WWW = re.compile(r"www\.", re.IGNORECASE)
_SURROGATE = re.compile("[\ud800-\udfff]")

_CSS = """\
:root { color-scheme: light dark; --fg: #1b1f24; --bg: #ffffff; --line: #d0d7de; --muted: #57606a;
  --critical: #b42318; --warning: #9a6700; --info: #0b6bcb; }
@media (prefers-color-scheme: dark) {
  :root { --fg: #e6edf3; --bg: #0d1117; --line: #30363d; --muted: #9198a1;
    --critical: #ff7b72; --warning: #e3b341; --info: #79c0ff; }
}
body { font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--fg);
  background: var(--bg); max-width: 60rem; margin: 2rem auto; padding: 0 1rem; }
h1 small { color: var(--muted); font-weight: normal; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid var(--line); padding: 0.3rem 0.6rem; text-align: left;
  vertical-align: top; overflow-wrap: anywhere; }
th, td:nth-child(-n+2) { white-space: nowrap; overflow-wrap: normal; }
@media (min-width: 40rem) { td:nth-child(3) { min-width: 22ch; } }
li, h1, h3 { overflow-wrap: anywhere; }
.sev-critical { color: var(--critical); font-weight: bold; }
.sev-warning { color: var(--warning); font-weight: bold; }
.sev-info { color: var(--info); font-weight: bold; }
a { color: inherit; }
"""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


EnumValue = str | int | float | bool | None


class Annotations(_Model):
    """The three annotation hints the rules read; null is absent or not a boolean."""

    read_only_hint: bool | None
    destructive_hint: bool | None
    idempotent_hint: bool | None


class ParameterReport(_Model):
    """One top-level parameter of a tool as the server described it.

    `capped` names the fields that were cut or had values left out, in the order of the Literal.
    """

    name: str
    required: bool
    type: str | None
    description: str
    enum: list[EnumValue] | None
    capped: list[Literal["name", "type", "description", "enum"]]


class ToolReport(_Model):
    """One tool name the server listed and its served definition.

    The definition fields default to empty so a report stored without them still loads. The
    findings that name a tool are held once, in `Report.findings`; a stored report whose tool
    entries carry a `findings` list loads, and the list is dropped.
    """

    name: str
    description: str = ""
    parameters: list[ParameterReport] = []
    annotations: Annotations | None = None
    capped: list[Literal["name", "description", "parameters"]] = []

    @model_validator(mode="before")
    @classmethod
    def _drop_stored_findings(cls, data: Any) -> Any:
        if isinstance(data, dict) and "findings" in data:
            return {key: value for key, value in data.items() if key != "findings"}
        return data


class Summary(_Model):
    """Counts for the whole report; `tools` counts what the server listed, duplicates too."""

    tools: int
    findings: int
    critical: int
    warning: int
    info: int


class Report(_Model):
    """The full report. Field order is the order of the JSON output.

    `server` and `server_version` are cut to `SERVER_LIMIT` characters; `capped` names which
    were cut. `tools` has one entry per distinct held tool name, in surface order. `findings`
    holds every finding once, sorted, each naming its tool (or none for the whole server); it
    includes findings that name a tool the server did not list.
    """

    server: str | None
    server_version: str | None
    capped: list[Literal["server", "server_version"]] = []
    tools: list[ToolReport]
    findings: list[Finding]
    summary: Summary


def _text(value: str) -> str:
    """The same text, with each lone surrogate made U+FFFD (a valid pair becomes one character)."""
    if _SURROGATE.search(value) is None:
        return value
    return value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _opt(value: str | None) -> str | None:
    return None if value is None else _text(value)


def _held_name(value: str, limit: int) -> str:
    """The cleaned `value` cut to at most `limit` characters."""
    return _text(value)[:limit]


def _held_tool(value: str | None) -> str | None:
    return None if value is None else _held_name(value, TOOL_NAME_LIMIT)


def _held_parameter(value: str | None) -> str | None:
    return None if value is None else _held_name(value, PARAMETER_NAME_LIMIT)


def _raw_text(schema: Any) -> str:
    """The raw `description` of a property schema; "" when absent or not a string."""
    text = schema.get("description") if isinstance(schema, dict) else None
    return text if isinstance(text, str) else ""


def _held_value(
    item: Evidence,
    tool_name: str | None,
    held: dict[str, ToolReport],
    raw: dict[str, list[Tool]],
) -> tuple[str, str] | None:
    """The report's value and the surface's raw value that an evidence span indexes, or None.

    `raw` lists every tool the surface served under each held name. The span is meaningful
    only when it is unambiguous: every tool with that held name, and for a parameter every
    property whose held name is the parameter's, must serve the same raw text.
    """
    target = item.tool if item.tool is not None else tool_name
    if target is None or target not in held or target not in raw:
        return None
    report_tool, tools = held[target], raw[target]
    if item.field == "name":
        values = {t.name for t in tools}
        held_value = report_tool.name
    elif item.field == "description":
        values = {t.description for t in tools}
        held_value = report_tool.description
    elif item.field == "parameter" and item.parameter is not None:
        kept = next((p for p in report_tool.parameters if p.name == item.parameter), None)
        if kept is None:
            return None
        values = set()
        for t in tools:
            properties = t.input_schema.get("properties")
            if isinstance(properties, dict):
                values.update(
                    _raw_text(schema)
                    for key, schema in properties.items()
                    if isinstance(key, str) and _held_parameter(key) == item.parameter
                )
        held_value = kept.description
    else:
        return None
    if len(values) != 1:
        return None
    return held_value, next(iter(values))


def _resolve(
    item: Evidence,
    tool_name: str | None,
    held: dict[str, ToolReport],
    raw: dict[str, list[Tool]],
) -> Evidence:
    """`item` with its text cleaned and its span kept only if it still indexes the held text.

    A span is offsets into the raw string a rule saw. It survives when that string is the only
    one the report's value could stand for (see `_held_value`) and the report's value starts
    with the same `end` characters; otherwise both offsets become null.
    """
    update: dict[str, Any] = {"note": _text(item.note), "tool": _held_tool(item.tool)}
    update["parameter"] = _held_parameter(item.parameter)
    if item.end is not None:
        found = _held_value(item.model_copy(update=update), _held_tool(tool_name), held, raw)
        end = item.end
        if found is None or end > len(found[0]) or found[0][:end] != found[1][:end]:
            update.update(start=None, end=None)
    return item.model_copy(update=update)


def _clean(found: Finding, held: dict[str, ToolReport], raw: dict[str, list[Tool]]) -> Finding:
    update = {
        "tool": _held_tool(found.tool),
        "message": _text(found.message),
        "fix": _text(found.fix),
        "evidence": [_resolve(e, found.tool, held, raw) for e in found.evidence],
    }
    if update == {
        "tool": found.tool,
        "message": found.message,
        "fix": found.fix,
        "evidence": found.evidence,
    }:
        return found
    return found.model_copy(update=update)


def _cut(text: str, limit: int) -> tuple[str, bool]:
    """`text` cut to a prefix of at most `limit` characters, and whether it was cut."""
    return (text[:limit], True) if len(text) > limit else (text, False)


def _type_of(schema: Any) -> str | None:
    """The `type` of a property schema as text: a string, or a list or union of types joined."""
    if not isinstance(schema, dict):
        return None
    kind = schema.get("type")
    if isinstance(kind, str):
        return kind
    if isinstance(kind, list) and all(isinstance(k, str) for k in kind):
        return " | ".join(kind)
    if kind is None:
        for key in ("anyOf", "oneOf"):
            members = schema.get(key)
            if isinstance(members, list) and all(
                isinstance(m, dict) and isinstance(m.get("type"), str) for m in members
            ):
                return " | ".join(m["type"] for m in members)
    return None


def _enum_values(raw: Any) -> tuple[list[EnumValue] | None, bool]:
    """The values of an `enum` list the report can hold, and whether any were left out.

    Only the first `ENUM_LIMIT` values are considered. Strings are cleaned and must not exceed
    `ENUM_VALUE_LIMIT`; objects, arrays, non-finite floats and integers of 63 bits or more are
    left out. Not a list: no values and nothing left out.
    """
    if not isinstance(raw, list):
        return None, False
    held: list[EnumValue] = []
    for value in raw[:ENUM_LIMIT]:
        if isinstance(value, str):
            value = _text(value)
            if len(value) > ENUM_VALUE_LIMIT:
                continue
        elif isinstance(value, int) and not isinstance(value, bool):
            if abs(value) >= _INT_LIMIT:
                continue
        elif isinstance(value, float):
            if not math.isfinite(value):
                continue
        elif value is not None and not isinstance(value, bool):
            continue
        held.append(value)
    return held, len(held) < len(raw)


def _parameter(key: str, schema: Any, required: bool) -> ParameterReport:
    name, name_capped = _cut(_text(key), PARAMETER_NAME_LIMIT)
    kind = _type_of(schema)
    description = schema.get("description") if isinstance(schema, dict) else None
    enum, enum_capped = _enum_values(schema.get("enum") if isinstance(schema, dict) else None)
    kind, type_capped = _cut(_text(kind), TYPE_LIMIT) if kind is not None else (None, False)
    text, description_capped = _cut(
        _text(description) if isinstance(description, str) else "", PARAMETER_DESCRIPTION_LIMIT
    )
    return ParameterReport(
        name=name,
        required=required,
        type=kind,
        description=text,
        enum=enum,
        capped=_marks(
            ("name", name_capped),
            ("type", type_capped),
            ("description", description_capped),
            ("enum", enum_capped),
        ),
    )


def _marks(*pairs: tuple[Any, bool]) -> list[Any]:
    """The names of the pairs whose flag is set, in the order given."""
    return [name for name, flag in pairs if flag]


def _annotations(raw: dict[str, Any] | None) -> Annotations | None:
    hints = ("readOnlyHint", "destructiveHint", "idempotentHint")
    if not isinstance(raw, dict) or not any(h in raw for h in hints):
        return None
    values = [raw[h] if isinstance(raw.get(h), bool) else None for h in hints]
    return Annotations(
        read_only_hint=values[0], destructive_hint=values[1], idempotent_hint=values[2]
    )


def _define(tool: Tool) -> ToolReport:
    """The held definition of a tool after the per-field caps."""
    description, description_capped = _cut(_text(tool.description), DESCRIPTION_LIMIT)
    properties = tool.input_schema.get("properties")
    listed = tool.input_schema.get("required")
    required = {r for r in listed if isinstance(r, str)} if isinstance(listed, list) else set()
    parameters: list[ParameterReport] = []
    parameters_capped = False
    if isinstance(properties, dict):
        names = [key for key in properties if isinstance(key, str)]
        parameters_capped = len(names) > PARAMETER_LIMIT
        for key in names[:PARAMETER_LIMIT]:
            parameters.append(_parameter(key, properties[key], key in required))
    name, name_capped = _cut(_text(tool.name), TOOL_NAME_LIMIT)
    return ToolReport(
        name=name,
        description=description,
        parameters=parameters,
        annotations=_annotations(tool.annotations),
        capped=_marks(
            ("name", name_capped),
            ("description", description_capped),
            ("parameters", parameters_capped),
        ),
    )


def _define_group(tools: list[Tool]) -> ToolReport:
    """The definition of the first of `tools`, marked `name` if any of them had its name cut."""
    first = _define(tools[0])
    if "name" in first.capped or not any(len(_text(t.name)) > TOOL_NAME_LIMIT for t in tools):
        return first
    return first.model_copy(update={"capped": ["name", *first.capped]})


def _enum_length(value: EnumValue) -> int:
    return len(value) if isinstance(value, str) else len(json.dumps(value))


def _definition_length(tool: ToolReport) -> int:
    """The definition text of a tool, as the text budget counts it."""
    return len(tool.description) + sum(
        len(p.name)
        + len(p.type or "")
        + len(p.description)
        + sum(_enum_length(v) for v in p.enum or [])
        for p in tool.parameters
    )


def _within(tool: ToolReport, allowance: int) -> ToolReport:
    """`tool` cut to hold at most `allowance` characters of definition text.

    Fields are kept in order while they fit: the description, then each parameter's name and
    type, its description, and its enum values. The first parameter whose name and type do not
    fit ends the list; the first enum value that does not fit ends that list.
    """
    left = allowance
    description, description_capped = _cut(tool.description, left)
    left -= len(description)
    parameters: list[ParameterReport] = []
    parameters_capped = False
    for p in tool.parameters:
        head = len(p.name) + len(p.type or "")
        if head > left:
            parameters_capped = True
            break
        left -= head
        text, text_capped = _cut(p.description, left)
        left -= len(text)
        enum = p.enum
        enum_capped = False
        if enum is not None:
            kept: list[EnumValue] = []
            for value in enum:
                if _enum_length(value) > left:
                    enum_capped = True
                    break
                left -= _enum_length(value)
                kept.append(value)
            enum = kept
        capped = _marks(
            ("name", "name" in p.capped),
            ("type", "type" in p.capped),
            ("description", "description" in p.capped or text_capped),
            ("enum", "enum" in p.capped or enum_capped),
        )
        parameters.append(
            p.model_copy(update={"description": text, "enum": enum, "capped": capped})
        )
    capped = _marks(
        ("name", "name" in tool.capped),
        ("description", "description" in tool.capped or description_capped),
        ("parameters", "parameters" in tool.capped or parameters_capped),
    )
    return tool.model_copy(
        update={"description": description, "parameters": parameters, "capped": capped}
    )


def _budgeted(tools: list[ToolReport]) -> list[ToolReport]:
    """`tools` as they are when their text and charges fit `TEXT_BUDGET`, else each cut to an
    equal share of it after the charge."""
    if sum(_definition_length(t) for t in tools) + TOOL_CHARGE * len(tools) <= TEXT_BUDGET:
        return tools
    allowance = max(0, TEXT_BUDGET // len(tools) - TOOL_CHARGE)
    return [_within(t, allowance) for t in tools]


def _server_text(value: str | None) -> tuple[str | None, bool]:
    return (None, False) if value is None else _cut(_text(value), SERVER_LIMIT)


def build_report(surface: Surface, findings: Sequence[Finding]) -> Report:
    """The report of `surface` and `findings` (already sorted); inputs are not changed."""
    raw: dict[str, list[Tool]] = {}
    for t in surface.tools:
        raw.setdefault(_held_name(t.name, TOOL_NAME_LIMIT), []).append(t)
    defined = {name: _define_group(tools) for name, tools in raw.items()}
    held = {t.name: t for t in _budgeted(list(defined.values()))}
    cleaned = [_clean(f, held, raw) for f in findings]
    counts = {sev: sum(1 for f in cleaned if f.severity == sev) for sev in SEVERITY_ORDER}
    server, server_capped = _server_text(surface.server_name)
    version, version_capped = _server_text(surface.server_version)
    return Report(
        server=server,
        server_version=version,
        capped=_marks(("server", server_capped), ("server_version", version_capped)),
        tools=list(held.values()),
        findings=cleaned,
        summary=Summary(tools=len(surface.tools), findings=len(cleaned), **counts),
    )


def _md(text: str | None, limit: int = 200) -> str:
    """Server text for Markdown: one line, then escaped so it stays plain text."""
    escaped = _MD_SPECIAL.sub(lambda m: "\\" + m.group(0), one_line(text or "", limit))
    escaped = escaped.replace("://", ":\\//")
    escaped = _WWW.sub(lambda m: m.group(0)[:3] + "\\.", escaped)
    # GFM finds email autolinks after escapes are resolved, so `\@` does nothing: split the
    # address with an empty comment instead.
    return escaped.replace("@", "@<!-- -->")


def _html(text: str | None, limit: int = 200) -> str:
    """Server text for HTML: one line, then escaped so it stays plain text."""
    return html.escape(one_line(text or "", limit), quote=True)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _summary(report: Report) -> str:
    summary = report.summary
    line = f"{_plural(summary.tools, 'tool')}, {_plural(summary.findings, 'finding')}"
    if summary.findings:
        parts = [f"{n} {sev}" for sev in SEVERITY_ORDER if (n := getattr(summary, sev))]
        line += f" ({', '.join(parts)})"
    return line


def _sections(report: Report) -> list[tuple[str | None, list[Finding]]]:
    """Per-tool groups: whole-server first, then surface order, then unknown tools.

    Grouping is by exact raw name, each group in the order of `report.findings`; the first
    element is the raw name (None: whole server).
    """
    out: list[tuple[str | None, list[Finding]]] = []
    whole: list[Finding] = []
    named: dict[str, list[Finding]] = {}
    for f in report.findings:
        if f.tool is None:
            whole.append(f)
        else:
            named.setdefault(f.tool, []).append(f)
    if whole:
        out.append((None, whole))
    out.extend((t.name, named.pop(t.name, [])) for t in report.tools)
    out.extend(named.items())
    return out


def _fmt_version(report: Report, fmt: Callable[[str | None], str]) -> tuple[str, str]:
    name = fmt(report.server) or "server"
    return name, fmt(report.server_version)


def to_markdown(report: Report, rules: Sequence[Rule] | None = None) -> str:
    """The report as GitHub-flavored Markdown, ending in one newline."""
    rules = RULES if rules is None else rules
    name, version = _fmt_version(report, _md)
    out = [f"# {name} {version}".rstrip(), "", _summary(report), "", "## Findings", ""]
    if report.findings:
        out += ["| Rule | Severity | Tool | Message |", "| --- | --- | --- | --- |"]
        for f in report.findings:
            out.append(
                f"| [{_md(f.rule)}]({f.doc}) | {_md(f.severity)} | {_md(f.tool) or '-'} "
                f"| {_md(f.message, MESSAGE_LIMIT)} |"
            )
    else:
        out.append("No findings.")
    out += ["", "## Tools", ""]
    sections = _sections(report)
    if not sections:
        out += ["No tools.", ""]
    for raw, group in sections:
        out += [f"### {_WHOLE_SERVER if raw is None else _md(raw) or '-'}", ""]
        if group:
            out += [
                f"- {_md(f.rule)} ({_md(f.severity)}): {_md(f.message, MESSAGE_LIMIT)}"
                for f in group
            ]
        else:
            out.append("No findings.")
        out.append("")
    out += ["## Rules", "", "| Rule | Severity | Title |", "| --- | --- | --- |"]
    for rule in rules:
        out.append(
            f"| [{_md(rule.id)}]({doc_url(rule.id)}) | {_md(rule.severity)} | {_md(rule.title)} |"
        )
    return "\n".join(out) + "\n"


def _cls(severity: str) -> str:
    """A class attribute from our own severity value, never from server text."""
    return f' class="sev-{severity}"' if severity in SEVERITY_ORDER else ""


def _sev_cell(severity: str) -> str:
    return f"<td{_cls(severity)}>{_html(severity)}</td>"


def _link(rule_id: str, url: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}" rel="noreferrer">{_html(rule_id)}</a>'


def to_html(report: Report, rules: Sequence[Rule] | None = None) -> str:
    """The report as one self-contained HTML page, ending in one newline."""
    rules = RULES if rules is None else rules
    name, version = _fmt_version(report, _html)
    heading = f"{name} <small>{version}</small>" if version else name
    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'\">",
        f"<title>Vetlayer report: {name}</title>",
        f"<style>\n{_CSS}</style>",
        "</head>",
        "<body>",
        f"<h1>{heading}</h1>",
        f"<p>{_summary(report)}</p>",
        "<h2>Findings</h2>",
    ]
    if report.findings:
        out += [
            "<table>",
            "<thead><tr><th>Rule</th><th>Severity</th><th>Tool</th><th>Message</th></tr></thead>",
            "<tbody>",
        ]
        for f in report.findings:
            out.append(
                f"<tr><td>{_link(f.rule, f.doc)}</td>{_sev_cell(f.severity)}"
                f"<td>{_html(f.tool) or '-'}</td><td>{_html(f.message, MESSAGE_LIMIT)}</td></tr>"
            )
        out += ["</tbody>", "</table>"]
    else:
        out.append("<p>No findings.</p>")
    out.append("<h2>Tools</h2>")
    sections = _sections(report)
    if not sections:
        out.append("<p>No tools.</p>")
    for raw, group in sections:
        out += ["<section>", f"<h3>{_WHOLE_SERVER if raw is None else _html(raw) or '-'}</h3>"]
        if group:
            out.append("<ul>")
            for f in group:
                out.append(
                    f"<li>{_html(f.rule)} (<span{_cls(f.severity)}>{_html(f.severity)}</span>): "
                    f"{_html(f.message, MESSAGE_LIMIT)}</li>"
                )
            out.append("</ul>")
        else:
            out.append("<p>No findings.</p>")
        out.append("</section>")
    out += [
        "<h2>Rules</h2>",
        "<table>",
        "<thead><tr><th>Rule</th><th>Severity</th><th>Title</th></tr></thead>",
        "<tbody>",
    ]
    for rule in rules:
        out.append(
            f"<tr><td>{_link(rule.id, doc_url(rule.id))}</td>{_sev_cell(rule.severity)}"
            f"<td>{_html(rule.title)}</td></tr>"
        )
    out += ["</tbody>", "</table>", "</body>", "</html>"]
    return "\n".join(out) + "\n"
