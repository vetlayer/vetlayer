"""The lint report as GitHub-flavored Markdown.

`to_markdown` lays out what `vetlayer.summary` worked out. Every string that came from a server
or from stored report JSON (names, descriptions, parameter names and types, messages, fixes,
evidence-derived text) goes through `one_line` in the summary and through `_escape` here, so it
stays plain text: no link, heading, table cell, list item, autolink or HTML comes out of it.
Our own wording is written to need no escaping.

Pure function: no I/O, no clock. It reads the model only under TYPE_CHECKING.
"""

import re
from typing import TYPE_CHECKING

from vetlayer.rules import doc_url
from vetlayer.summary import (
    FIX_LABEL,
    NO_DESCRIPTION,
    NO_FINDINGS,
    R1_MATCHING,
    R1_OTHERS,
    ReportSummary,
    RuleSection,
    RunNotes,
    Served,
    Text,
    shown_name,
    summarize,
)

if TYPE_CHECKING:
    from vetlayer.render import Report

_MD_SPECIAL = re.compile(r"[\\`*_\[\]<>|#!&~$]")
_WWW = re.compile(r"www\.", re.IGNORECASE)
NO_NAME = r"\-"  # a bare "-" would start a nested list on GitHub
_LINE_START = re.compile(r"^(?:([-+=])|([0-9]+)([.)]))")


def _escape(text: str) -> str:
    """Cleaned server text escaped so that it stays plain text in Markdown."""
    escaped = _MD_SPECIAL.sub(lambda m: "\\" + m.group(0), text)
    escaped = escaped.replace("://", ":\\//")
    escaped = _WWW.sub(lambda m: m.group(0)[:3] + "\\.", escaped)
    # GFM finds email autolinks after escapes are resolved, so `\@` does nothing: split the
    # address with an empty comment instead.
    return escaped.replace("@", "@<!-- -->")


def _head(text: str) -> str:
    """Escaped text that may start a line: a leading list or heading marker is escaped too."""
    escaped = _escape(text)
    return _LINE_START.sub(
        lambda m: "\\" + m.group(1) if m.group(1) else f"{m.group(2)}\\{m.group(3)}", escaped, 1
    )


def _shown(text: Text) -> str:
    return _escape(text.plain)


def _served(cell: Served) -> str:
    """The "as served" cell."""
    if cell.kind == "none":
        return "-"
    if cell.kind == "description":
        return f"\u201c{_shown(cell.text)}\u201d" if cell.text is not None else NO_DESCRIPTION
    parts = [_escape(cell.parameter)]
    if cell.type:
        parts.append(f"({_escape(cell.type)})")
    if cell.text is not None:
        parts.append(f"\u201c{_shown(cell.text)}\u201d")
    elif not cell.unknown:
        parts.append(NO_DESCRIPTION)
    return " ".join(parts)


def _link(rule_id: str) -> str:
    return f"[{_escape(rule_id)}]({doc_url(rule_id)})"


def _name(value: str | None, capped: bool) -> str:
    """A server name or version for the heading; empty when nothing printable is left."""
    return _escape(shown_name(value, capped))


def _table(rule: RuleSection) -> list[str]:
    header = ["| Tool | As served | What the linter saw |", "| --- | --- | --- |"]
    rows = []
    for row in rule.rows:
        tool = _shown(row.tool) + (f" ({row.severity})" if rule.mixed else "")
        saw = _escape(row.seen)
        if rule.per_row_fix and row.fix:
            saw = f"{saw} {_escape(row.fix)}".strip()
        rows.append(f"| {tool} | {_served(row.served)} | {saw or '-'} |")
    return header + rows


def _section(rule: RuleSection) -> list[str]:
    blocks = [
        f"### {_link(rule.id)} {_escape(rule.title)}",
        f"{rule.result_word}, {rule.where[0].lower()}{rule.where[1:]}",
        _head(rule.sentence) if rule.served else rule.sentence,
    ]
    if rule.id == "R1":
        names = ((R1_MATCHING, rule.matching), (R1_OTHERS, rule.others))
        blocks += [
            f"{label}: " + ", ".join(_shown(t) for t in listed) for label, listed in names if listed
        ]
    if rule.rows:
        blocks.append("\n".join(_table(rule)))
    if rule.fix:
        blocks.append(f"{FIX_LABEL}: {_escape(rule.fix)}")
    return blocks


def _tiles(summary: ReportSummary) -> list[str]:
    rows = ["| Rule | Title | Result | Where |", "| --- | --- | --- | --- |"]
    for group in summary.groups:
        for tile in group.rules:
            where = tile.where or (NO_FINDINGS if tile.result == "clean" else "-")
            rows.append(
                f"| {_link(tile.id)} | {_escape(tile.title)} | {_escape(tile.result_word)} "
                f"| {_escape(where)} |"
            )
    return ["\n".join(rows)]


def _steps(summary: ReportSummary) -> list[str]:
    blocks = [summary.lead]
    if summary.steps:
        items = []
        for number, step in enumerate(summary.steps, 1):
            sentence = _head(step.sentence) if step.served else step.sentence
            items.append(
                f"{number}. **{_escape(step.heading)}** ({_escape(step.chip)})\n   {sentence}"
            )
        blocks.append("\n".join(items))
    if summary.ci_sentence and summary.ci_command:
        blocks += [summary.ci_sentence, f"```\n{summary.ci_command}\n```"]
    return blocks


def _read(summary: ReportSummary) -> list[str]:
    if not summary.read_names:
        return [summary.read_sentence]
    items = [f"- {_head(name) if name != '-' else NO_NAME}" for name in summary.read_names]
    return [summary.read_sentence, "\n".join(items)]


def to_markdown(report: "Report", notes: RunNotes | None = None) -> str:
    """The report as GitHub-flavored Markdown, ending in one newline.

    `notes` is what a run that read recordings adds: its rules that ran, and a section with its
    fixed sentences.
    """
    name = _name(report.server, "server" in report.capped)
    version = _name(report.server_version, "server_version" in report.capped)
    summary = summarize(report, server=_name_for_lead(report), notes=notes)
    title = f"# {name or 'server'} {version}".rstrip()
    blocks = [title, summary.numbers_line, summary.sentence]
    blocks += ["## Fourteen rules", *_tiles(summary)]
    blocks += ["## Where to start", *_steps(summary)]
    if summary.clean:
        blocks += ["## What was read", *_read(summary)]
    else:
        blocks.append("## Findings")
        for rule in summary.sections:
            blocks += _section(rule)
        if summary.clean_line:
            blocks.append(summary.clean_line)
    if notes is not None and notes.sentences:
        blocks += ["## Recordings", *notes.sentences]
    return "\n\n".join(blocks) + "\n"


def _name_for_lead(report: "Report") -> str | None:
    """The server's name as it goes into a sentence, or None when nothing is printable."""
    printable = shown_name(report.server, "server" in report.capped)
    return _head(printable) if printable else None
