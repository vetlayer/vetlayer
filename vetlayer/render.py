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
import re
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict

from vetlayer.rules import RULES, SEVERITY_ORDER, Finding, Rule, doc_url
from vetlayer.surface import Surface, one_line

MESSAGE_LIMIT = 400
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


class ToolReport(_Model):
    """One tool name the server listed and the findings that name it."""

    name: str
    findings: list[Finding]


class Summary(_Model):
    """Counts for the whole report; `tools` counts what the server listed, duplicates too."""

    tools: int
    findings: int
    critical: int
    warning: int
    info: int


class Report(_Model):
    """The full report. Field order is the order of the JSON output.

    `tools` has one entry per distinct tool name, in surface order. `findings` is the whole
    sorted list, including those with no tool and those naming a tool the server did not list;
    those two kinds appear only there.
    """

    server: str | None
    server_version: str | None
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


def _clean(found: Finding) -> Finding:
    update = {"tool": _opt(found.tool), "message": _text(found.message)}
    if update == {"tool": found.tool, "message": found.message}:
        return found
    return found.model_copy(update=update)


def build_report(surface: Surface, findings: Sequence[Finding]) -> Report:
    """Group `findings` (already sorted) by tool and count them; inputs are not changed."""
    cleaned = [_clean(f) for f in findings]
    by_tool: dict[str, list[Finding]] = {}
    for f in cleaned:
        if f.tool is not None:
            by_tool.setdefault(f.tool, []).append(f)
    tools: dict[str, ToolReport] = {}
    for t in surface.tools:
        name = _text(t.name)
        if name not in tools:
            tools[name] = ToolReport(name=name, findings=by_tool.get(name, []))
    counts = {sev: sum(1 for f in cleaned if f.severity == sev) for sev in SEVERITY_ORDER}
    return Report(
        server=_opt(surface.server_name),
        server_version=_opt(surface.server_version),
        tools=list(tools.values()),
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

    Grouping is by exact raw name; the first element is the raw name (None: whole server).
    """
    out: list[tuple[str | None, list[Finding]]] = []
    whole = [f for f in report.findings if f.tool is None]
    if whole:
        out.append((None, whole))
    known = {t.name for t in report.tools}
    out.extend((t.name, t.findings) for t in report.tools)
    unknown: dict[str, list[Finding]] = {}
    for f in report.findings:
        if f.tool is not None and f.tool not in known:
            unknown.setdefault(f.tool, []).append(f)
    out.extend(unknown.items())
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
