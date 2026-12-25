"""The lint report as HTML.

`report_sections` is everything inside `<main>`, for a page that wraps it (the site); `to_html` is
the self-contained page around it. Both lay out what `vetlayer.summary` worked out and work
nothing out again.

Every string that came from a server or from stored report JSON goes through `_esc`, the one
escaping helper, and is made one line first: in `vetlayer.summary` for the text it cleans, and
here (`one_line`) for the names it takes straight from the report. Our own wording needs no
escaping, but goes through `_esc` as well, so there is one path. No served text reaches an
attribute: the attributes are class names, links built from rule ids (`R` and digits), and the
caller's own `actions` and `rules_url`, which are checked.

The page has no script, no style attribute, no event attribute, no image and no form. The
switch between the two lists is two radio inputs and CSS. Status signs are one hidden sprite and
a `<use>` at each place, so a large report stays small.

Pure function: no I/O, no clock. It reads the model only under TYPE_CHECKING.
"""

import html
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from vetlayer.report_css import REPORT_CSS
from vetlayer.rules import DOC_BASE, SEVERITY_ORDER
from vetlayer.summary import (
    CATALOGUE_IDS,
    FIX_LABEL,
    NO_DESCRIPTION,
    R1_MATCHING,
    R1_OTHERS,
    READ_NO_LIST,
    RECORDINGS,
    RESULT_WORDS,
    ReportSummary,
    Row,
    RuleResult,
    RuleSection,
    Served,
    Text,
    ToolSection,
    shown_name,
    summarize,
)
from vetlayer.surface import one_line

if TYPE_CHECKING:
    from vetlayer.render import Report

ROWS_SHOWN = 8  # rows of a table before "Show the other N"
NAMES_SHOWN = 40  # names of a list before "Show the other N names"

# A link is printable ASCII only, without " < > ` and \ (a quote would end the attribute, the
# others are never wanted in a link). A site path starts with one "/". An https link starts its
# host with a letter, a digit or "[" (an IPv6 literal), and has no "@" before the first "/", "?"
# or "#" (that would put a user in front of the host the reader sees).
_LINK_CHARS = r"\x21\x23-\x3b\x3d\x3f-\x5b\x5d-\x5f\x61-\x7e"
_AUTHORITY_CHARS = r"\x21\x24-\x2e\x30-\x3b\x3d\x41-\x5b\x5d-\x5f\x61-\x7e"
_SAFE_LINK = re.compile(
    rf"(?:/(?!/)|https://(?=[A-Za-z0-9\[])[{_AUTHORITY_CHARS}]*(?=[/?#]|$))[{_LINK_CHARS}]*"
)
_RULE_ID = re.compile(r"R[0-9]+")

# Sprite shapes: the status signs of design/tokens.md.
_BARS_OPEN = (
    '<rect x="2.2" y="2.9" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" '
    'stroke-width="1.4"{dash}/>'
    '<rect x="2.2" y="9.7" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" '
    'stroke-width="1.4"{dash}/>'
)
_BAR_TOP_OPEN = (
    '<rect x="2.2" y="2.9" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" '
    'stroke-width="1.4"/>'
)
_BAR_TOP_FILLED = '<rect x="1.5" y="2.2" width="13" height="4.8" rx="1.2" fill="currentColor"/>'
_BAR_BOTTOM_FILLED = '<rect x="1.5" y="9" width="13" height="4.8" rx="1.2" fill="currentColor"/>'
_SYMBOLS = {
    "clean": _BARS_OPEN.format(dash=""),
    "warning": _BAR_TOP_OPEN + _BAR_BOTTOM_FILLED,
    "critical": _BAR_TOP_FILLED + _BAR_BOTTOM_FILLED,
    "needs": _BARS_OPEN.format(dash=' stroke-dasharray="2.1 1.9"'),
    "info": (
        '<circle cx="8" cy="8" r="5.6" fill="none" stroke="currentColor" stroke-width="1.6"/>'
        '<circle cx="8" cy="8" r="1.7" fill="currentColor"/>'
    ),
}
SPRITE = (
    '<svg class="sprite" aria-hidden="true" focusable="false" width="0" height="0">'
    + "".join(
        f'<symbol id="vl-{name}" viewBox="0 0 16 16">{shapes}</symbol>'
        for name, shapes in _SYMBOLS.items()
    )
    + "</svg>"
)

# Result (and severity) to class names. Info has no tint: a plain tile.
_CHIP = {"critical": "c-crit", "warning": "c-warn", "info": "c-info"}
_SIGN_CLASS = {
    "critical": "s-crit",
    "warning": "s-warn",
    "info": "s-info",
    "clean": "s-ok",
    "needs": "s-need",
}
_TILE_CLASS = {
    "critical": "tile t-crit s-crit",
    "warning": "tile t-warn s-warn",
    "info": "tile s-info",
    "clean": "tile t-ok s-ok",
    "needs": "tile t-need s-need",
}
_COUNT_WORDS = {"critical": ("critical", "critical"), "warning": ("warning", "warnings")}


def _esc(text: str) -> str:
    """Text for an HTML text node: the one escaping helper."""
    return html.escape(text, quote=True)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _show_other(count: int, word: str) -> str:
    """The line that opens the rest of a list: "Show the other tool", "Show the other 4 tools"."""
    return f"Show the other {word}" if count == 1 else f"Show the other {count} {word}s"


# ---------------------------------------------------------------- checked links


META_LIMIT = 400
LABEL_LIMIT = 200
COMMAND_LIMIT = 400


def _check_text(value: object, what: str) -> str:
    """The caller's `meta`: it must be text, and is made one line (first line, printable
    characters, cut at `META_LIMIT`)."""
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text")
    return one_line(value, META_LIMIT)


def _check_label(value: object) -> str:
    """An action label: text with something printable in it; one line, cut at `LABEL_LIMIT`."""
    shown = _check_text_limit(value, "a label", LABEL_LIMIT)
    if not shown:
        raise ValueError("a label must have something printable in it")
    return shown


def _check_text_limit(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text")
    return one_line(value, limit)


def _check_command(value: object) -> str:
    """The caller's `ci_command`. A command is never changed, since it is there to be copied: it
    must be text of one line (a final line break is allowed) of printable characters only, at
    most `COMMAND_LIMIT` of them, and not blank. Anything else is refused."""
    if not isinstance(value, str):
        raise ValueError("ci_command must be text")
    if len(value.splitlines()) > 1:
        raise ValueError("ci_command must be one line")
    shown = value.rstrip("\r\n")
    if not shown.isprintable():
        raise ValueError("ci_command must hold printable characters only, and no tab")
    if not shown.strip():
        raise ValueError("ci_command must have something printable in it")
    if len(shown) > COMMAND_LIMIT:
        raise ValueError(f"ci_command must be at most {COMMAND_LIMIT} characters")
    return shown


def _check_link(value: object, what: str) -> str:
    if not isinstance(value, str) or _SAFE_LINK.fullmatch(value) is None:
        raise ValueError(f"{what} must be a site path starting with one / or an https:// URL")
    return value


def _check_actions(actions: object) -> list[tuple[str, str]]:
    checked = []
    for item in actions:  # type: ignore[attr-defined]
        if not (
            isinstance(item, tuple | list)
            and len(item) == 2
            and isinstance(item[0], str)
            and isinstance(item[1], str)
        ):
            raise ValueError("each action is a pair of a label and an href, both text")
        checked.append((_check_label(item[0]), _check_link(item[1], "the href of an action")))
    return checked


def _check_rules_url(value: object) -> str:
    base = _check_link(value, "rules_url")
    if "#" in base:
        raise ValueError("rules_url must not hold a fragment: rule links add their own")
    return base


def _rule_href(rules_url: str, rule_id: str) -> str | None:
    """The link of a rule, or None when the id is not `R` and digits."""
    if _RULE_ID.fullmatch(rule_id) is None:
        return None
    return f"{rules_url}#{rule_id.lower()}"


def _link(href: str | None, text: str, cls: str = "") -> str:
    inner = _esc(text)
    if href is None:
        return inner
    attr = f' class="{cls}"' if cls else ""
    return f'<a{attr} href="{_esc(href)}" rel="noreferrer">{inner}</a>'


# ---------------------------------------------------------------- small pieces


def _sign(kind: str) -> str:
    name = kind if kind in _SYMBOLS else "info"
    return f'<svg class="g" aria-hidden="true"><use href="#vl-{name}"/></svg>'


def _chip(kind: str, label: str, hidden: str = "") -> str:
    """A chip: the sign, then (for a screen reader) the severity, then the words."""
    cls = _CHIP.get(kind, "c-info")
    reader = f'<span class="vh">{_esc(hidden)}</span>' if hidden else ""
    return f'<span class="chip {cls}">{_sign(kind)}{reader}{_esc(label)}</span>'


def _text(text: Text) -> str:
    """Cleaned text in its three pieces, the span marked, each piece escaped on its own."""
    out = _esc(text.before)
    if text.span:
        out += f"<mark>{_esc(text.span)}</mark>"
    return out + _esc(text.after)


def _quoted(text: Text | None) -> str:
    if text is None:
        return f'<span class="soft">{NO_DESCRIPTION}</span>'
    return f"\u201c{_text(text)}\u201d"


def _served(cell: Served) -> str:
    """The "as served" cell."""
    if cell.kind == "none":
        return "-"
    if cell.kind == "description":
        return _quoted(cell.text)
    parts = [f"<code>{_esc(cell.parameter)}</code>"]
    if cell.type:
        parts.append(f"({_esc(cell.type)})")
    if cell.text is not None:
        parts.append(_quoted(cell.text))
    elif not cell.unknown:
        parts.append(_quoted(None))
    return " ".join(parts)


def _name_of(raw: str | None, capped: bool) -> str:
    """A name taken straight from the report: one line, cut, with a cut mark when it was cut."""
    return shown_name(raw, capped)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


# ---------------------------------------------------------------- head, panel, steps


def _head(name: str, meta: str, actions: list[tuple[str, str]]) -> str:
    acts = ""
    if actions:
        links = "".join(_link(href, label, "btn ghost") for label, href in actions)
        acts = f'<div class="acts">{links}</div>'
    return (
        '<header class="rhead"><div class="wrap"><div class="narrow">'
        f'<p class="k">Lint report</p><h1 class="h1 sm">{_esc(name)}</h1>'
        f'<p class="meta">{_esc(meta)}</p></div>{acts}</div></header>'
    )


def _tile(tile: RuleResult, rules_url: str) -> str:
    label = f"{tile.id}, {tile.title}: {tile.result_word}"
    if tile.where:
        label += f", {_lower_first(tile.where)}"
    href = _rule_href(rules_url, tile.id) or "#"
    return (
        f'<a class="{_TILE_CLASS[tile.result]}" href="{_esc(href)}" rel="noreferrer" '
        f'aria-label="{_esc(label)}"><span>{_esc(tile.id)}</span>{_sign(tile.result)}</a>'
    )


def _panel(summary: ReportSummary, rules_url: str) -> str:
    numbers = summary.numbers
    cells = [("Critical", numbers.critical), ("Warnings", numbers.warnings)]
    if summary.tool_list:
        cells.insert(0, ("Tools", numbers.tools))
    if numbers.info:
        cells.append(("Info", numbers.info))
    digest = "".join(f"<div><dt>{label}</dt><dd>{count}</dd></div>" for label, count in cells)
    digest += f'<div class="wide"><dt>Fourteen rules</dt><dd>{_esc(summary.sentence)}</dd></div>'
    cls = "digest five" if numbers.info else "digest"
    groups = "".join(
        f'<div><h3>{_esc(group.title)}</h3><div class="tiles">'
        + "".join(_tile(tile, rules_url) for tile in group.rules)
        + "</div></div>"
        for group in summary.groups
    )
    return (
        '<section><div class="wrap"><div class="panel">'
        '<h2 class="vh">The fourteen rules</h2>'
        f'<dl class="{cls}">{digest}</dl><div class="strip">{groups}</div></div></div></section>'
    )


def _start(summary: ReportSummary, ci_command: str | None) -> str:
    out = ['<section class="block"><div class="wrap"><h2 class="k">Where to start</h2>']
    # a lead with nothing to fix is a longer sentence than a count, and gets a wider line
    lead = "lead long" if summary.clean else "lead"
    out.append(f'<p class="{lead}">{_esc(summary.lead)}</p>')
    if summary.steps:
        out.append('<ol class="steps">')
        for step in summary.steps:
            hidden = f"{RESULT_WORDS[step.severity]}, "
            out.append(
                f'<li><h3 class="h3">{_esc(step.heading)}</h3>'
                f"{_chip(step.severity, step.chip, hidden)}"
                f"<p>{_esc(step.sentence)}</p></li>"
            )
        out.append("</ol>")
    if summary.ci_sentence and summary.ci_command:
        command = summary.ci_command if ci_command is None else ci_command
        out.append(f'<p class="sub">{_esc(summary.ci_sentence)}</p>')
        prompt = '<span class="p">$ </span>'
        out.append(f'<div class="cmd"><pre>{prompt}<code>{_esc(command)}</code></pre></div>')
    out.append("</div></section>")
    return "".join(out)


# ---------------------------------------------------------------- By rule


def _names(items: list[tuple[str, bool]]) -> str:
    """A list of names as code, the first forty open and the rest in a closed `details`."""

    def block(chunk: list[tuple[str, bool]]) -> str:
        codes = "".join(
            f'<code class="off">{html_}</code>' if off else f"<code>{html_}</code>"
            for html_, off in chunk
        )
        return f'<div class="names">{codes}</div>'

    out = block(items[:NAMES_SHOWN])
    rest = items[NAMES_SHOWN:]
    if rest:
        out += (
            f'<details class="more-rows"><summary>{_show_other(len(rest), "name")}</summary>'
            f"{block(rest)}</details>"
        )
    return out


def _name_list(label: str, names: Sequence[str], off: bool) -> str:
    """One list of names for R1, with a label only a screen reader gets (`aria-label`).

    The list and its items take no box of their own (`display: contents`), so both lists flow as
    one run of chips."""
    if not names:
        return ""
    cls = ' class="off"' if off else ""
    items = "".join(f'<li role="listitem"><code{cls}>{name}</code></li>' for name in names)
    return f'<ul class="nl" role="list" aria-label="{_esc(label)}">{items}</ul>'


def _r1_names(matching: Sequence[str], others: Sequence[str]) -> str:
    """The names R1 matched, then the ones it did not (dashed), as one open run of chips.

    More than `NAMES_SHOWN` matching names put the rest of them in a closed `details`. The
    names that do not match are never put there: the note under the list points at them.
    """
    shown, rest = matching[:NAMES_SHOWN], matching[NAMES_SHOWN:]
    flow = _name_list(R1_MATCHING, shown, False) + _name_list(R1_OTHERS, others, True)
    out = f'<div class="names">{flow}</div>'
    if rest:
        out += (
            f'<details class="more-rows"><summary>{_show_other(len(rest), "name")}</summary>'
            f'<div class="names">{_name_list(R1_MATCHING, rest, False)}</div></details>'
        )
    return out


def _table(rows: Sequence[Row], rule: RuleSection) -> str:
    head = (
        '<table class="ev"><thead><tr><th>Tool</th><th>As served</th>'
        "<th>What the linter saw</th></tr></thead><tbody>"
    )
    body = []
    for row in rows:
        tag, cls = ("span", "tn") if row.whole else ("code", "tn")
        tool = f'<{tag} class="{cls}">{_text(row.tool)}</{tag}>'
        if rule.mixed:
            tool += " " + _chip(row.severity, RESULT_WORDS.get(row.severity, row.severity))
        saw = _esc(row.seen)
        if rule.per_row_fix and row.fix:
            saw = f"{saw} {_esc(row.fix)}".strip()
        body.append(f"<tr><td>{tool}</td><td>{_served(row.served)}</td><td>{saw or '-'}</td></tr>")
    return head + "\n".join(body) + "</tbody></table>"


def _rows(rule: RuleSection) -> str:
    shown, rest = rule.rows[:ROWS_SHOWN], rule.rows[ROWS_SHOWN:]
    out = _table(shown, rule)
    if rest:
        # A rule that can have several rows for one tool counts findings, not tools.
        # A row for the whole surface, or two rows for one tool name, is not "a tool" either.
        several = (
            rule.id in _SEVERAL_ROWS_A_TOOL
            or rule.id not in CATALOGUE_IDS
            or any(row.whole for row in rest)
            or len({row.tool.plain for row in rest}) < len(rest)
        )
        out += (
            '<details class="more-rows"><summary>'
            f"{_show_other(len(rest), 'finding' if several else 'tool')}</summary>"
            f"{_table(rest, rule)}</details>"
        )
    return out


_SEVERAL_ROWS_A_TOOL = frozenset({"R4", "R6", "R7"})


def _rule_body(rule: RuleSection, rules_url: str) -> str:
    out = [f"<p>{_esc(rule.sentence)}</p>"]
    if rule.id == "R1" and (rule.matching or rule.others):
        out.append(_r1_names([_text(t) for t in rule.matching], [_text(t) for t in rule.others]))
        if rule.others:
            which = (
                "The dashed name is the one that does not match."
                if len(rule.others) == 1
                else "The dashed names are the ones that do not match."
            )
            out.append(f'<p class="note">{which}</p>')
    if rule.rows:
        out.append(_rows(rule))
    if rule.fix and not rule.per_row_fix:
        out.append(f'<p class="fix"><b>{FIX_LABEL}</b>{_esc(rule.fix)}</p>')
    href = _rule_href(rules_url, rule.id)
    if href is not None:
        out.append(f'<p class="rlink">{_link(href, f"Read rule {rule.id}")}</p>')
    return '<div class="rec-body">' + "".join(out) + "</div>"


def _rule_row(rule: RuleSection, rules_url: str) -> str:
    return (
        '<details class="rec-row"><summary>'
        f'<span class="rid">{_esc(rule.id)}</span><span class="rt">{_esc(rule.title)}</span>'
        f"{_chip(rule.result, rule.result_word)}"
        f'<span class="scope">{_esc(rule.where)}</span><span class="chev" aria-hidden="true">'
        f"</span></summary>{_rule_body(rule, rules_url)}</details>"
    )


def _by_rule(summary: ReportSummary, rules_url: str) -> str:
    rows = "\n".join(_rule_row(rule, rules_url) for rule in summary.sections)
    note = f'<p class="note">{_esc(summary.clean_line)}</p>' if summary.clean_line else ""
    return (
        '<div class="view view-rule"><p class="sub">The rules that found something, in order. '
        "Open a rule to see what it found and where.</p>"
        '<div class="rec"><div class="rec-head" aria-hidden="true"><span>Rule</span><span></span>'
        f"<span>Result</span><span>Where</span><span></span></div>\n{rows}</div>{note}</div>"
    )


# ---------------------------------------------------------------- By tool


def _counts(section: ToolSection) -> tuple[str, str]:
    """The worst severity of a tool's findings and the counts said once."""
    count = {sev: 0 for sev in SEVERITY_ORDER}
    for found in section.findings:
        if found.severity in count:
            count[found.severity] += 1
    worst = next((sev for sev in SEVERITY_ORDER if count[sev]), "info")
    parts = []
    for sev in SEVERITY_ORDER:
        if count[sev]:
            one, many = _COUNT_WORDS.get(sev, ("info", "info"))
            parts.append(f"{count[sev]} {one if count[sev] == 1 else many}")
    return worst, ", ".join(parts)


def _tool(section: ToolSection, tools: int, rules_url: str) -> str:
    worst, counts = _counts(section)
    if section.recordings:
        name = f'<span class="tn">{RECORDINGS}</span>'
        served = '<span class="served">recorded sessions</span>'
    elif section.tool is None:
        name = '<span class="tn">The whole surface</span>'
        served = f'<span class="served">{_plural(tools, "tool")}</span>'
    else:
        name = f'<code class="tn">{_text(section.tool)}</code>'
        if not section.held:
            served = '<span class="served">-</span>'
        elif section.description is None:
            served = f'<span class="served soft">{NO_DESCRIPTION}</span>'
        else:
            served = f'<span class="served">{_quoted(section.description)}</span>'
    items = []
    for found in section.findings:
        title = f"{found.rule_id} {found.title}"
        seen = f"<p>{_esc(found.seen)}</p>" if found.seen else ""
        fix = f'<p class="fix"><b>{FIX_LABEL}</b>{_esc(found.fix)}</p>' if found.fix else ""
        items.append(
            f"<li>{_chip(found.severity, RESULT_WORDS.get(found.severity, found.severity))}"
            f"{_link(_rule_href(rules_url, found.rule_id), title, 'ft')}{seen}{fix}</li>"
        )
    return (
        f'<details class="tool"><summary>{name}{served}'
        f'<span class="tl {_SIGN_CLASS[worst]}">{_sign(worst)}{_esc(counts)}</span>'
        '<span class="chev" aria-hidden="true"></span></summary>'
        f'<div class="tool-body"><ul class="finds">{"".join(items)}</ul></div></details>'
    )


def _by_tool(summary: ReportSummary, rules_url: str) -> str:
    tools = "\n".join(_tool(s, summary.numbers.tools, rules_url) for s in summary.tool_sections)
    note = (
        f'<p class="note">{_esc(summary.no_findings_line)}</p>' if summary.no_findings_line else ""
    )
    intro = "Open a tool to see its findings."
    if summary.tool_list:
        intro = f"In the order the server lists them, each with the description it serves. {intro}"
    return (
        f'<div class="view view-tool"><p class="sub">{intro}</p>'
        f'<div class="tools">\n{tools}</div>{note}</div>'
    )


def _findings(summary: ReportSummary, rules_url: str) -> str:
    return (
        '<section class="block views"><div class="wrap"><div class="views-head">'
        '<h2 class="h2">Findings</h2>'
        '<div class="seg" role="radiogroup" aria-label="Group the findings">'
        '<label><input type="radio" name="view" class="v-r" checked><span>By rule</span></label>'
        '<label><input type="radio" name="view" class="v-t"><span>By tool</span></label>'
        "</div></div>"
        f"\n{_by_rule(summary, rules_url)}\n{_by_tool(summary, rules_url)}</div></section>"
    )


def _read(summary: ReportSummary) -> str:
    """What was read: the sentence and the names worked out in `summarize`."""
    sentence, names = summary.read_sentence, ""
    if summary.read_names:
        names = _names([(_esc(name), False) for name in summary.read_names])
    return (
        '<section class="block"><div class="wrap"><h2 class="h2">What was read</h2>'
        f'<p class="sub">{sentence}</p>{names}</div></section>'
    )


# ---------------------------------------------------------------- the two entry points


def report_sections(
    report: "Report",
    *,
    meta: str | None = None,
    actions: Sequence[tuple[str, str]] = (),
    rules_url: str = DOC_BASE,
    ci_command: str | None = None,
) -> str:
    """Everything inside `<main>` of the report page, for a page that wraps it.

    `meta` is one plain sentence under the title that replaces the default ("9 tools read." and
    " Server version 1.0." when there is one). `actions` are (label, href) pairs shown as links
    after the title; an href must be a site path starting with a single "/" or an https:// URL.
    `rules_url` is the base of every rule link (`{rules_url}#r9`), checked the same way and
    without a fragment. `ci_command` replaces the command shown on a clean report. A refused
    argument raises ValueError. Labels, `meta` and `ci_command` are escaped, and cleaned first:
    the first line only, printable characters only. `meta` is cut at 400 characters and a label
    at 200; a label with nothing printable in it is refused. A `ci_command` is never
    changed: it is refused when it has more than one line, more than 400 characters, a character
    that is not printable (a tab included), or nothing but spaces.
    """
    links = _check_actions(actions)
    if meta is not None:
        meta = _check_text(meta, "meta")
    if ci_command is not None:
        ci_command = _check_command(ci_command)
    base = _check_rules_url(rules_url)
    name = _name_of(report.server, "server" in report.capped)
    summary = summarize(report, server=name or None)
    if meta is None:
        version = _name_of(report.server_version, "server_version" in report.capped)
        meta = f"{_plural(summary.numbers.tools, 'tool')} read."
        if version:
            meta += f" Server version {version}."
        if not summary.tool_list:
            meta = READ_NO_LIST
    parts = [
        SPRITE,
        _head(name or "server", meta, links),
        _panel(summary, base),
        _start(summary, ci_command),
        _read(summary) if summary.clean else _findings(summary, base),
    ]
    if summary.recording_notes:
        parts.append(_recordings(summary.recording_notes))
    return "\n".join(parts) + "\n"


def _recordings(notes: Sequence[str]) -> str:
    """The section with the fixed sentences of a run that read recordings."""
    paragraphs = "".join(f'<p class="sub">{_esc(sentence)}</p>' for sentence in notes)
    return (
        '<section class="block"><div class="wrap"><h2 class="h2">Recordings</h2>'
        f"{paragraphs}</div></section>"
    )


def to_html(report: "Report") -> str:
    """The report as one self-contained HTML page, ending in one newline."""
    name = _name_of(report.server, "server" in report.capped) or "server"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'\">\n"
        f"<title>VetLayer report: {_esc(name)}</title>\n"
        f"<style>\n{REPORT_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        f"<main>\n{report_sections(report)}</main>\n"
        "</body>\n"
        "</html>\n"
    )
