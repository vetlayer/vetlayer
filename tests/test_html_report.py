"""The HTML report: markup, safety, the stylesheet and the golden pages.

Regenerate the golden pages with `uv run python tests/test_html_report.py`.
"""

import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest
from synthetic import surface as synthetic_surface
from test_render import (
    BASE,
    BUILDERS,
    HOSTILE,
    HOSTILE_SPANS,
    POSITIONS,
    finding,
    full_report,
    parameter_of,
    span_report,
    two_r6,
    without_offsets,
)
from test_render import surface as plain_surface

import vetlayer.render as render
from vetlayer.html_report import report_sections, to_html
from vetlayer.render import Report, build_report
from vetlayer.report_css import REPORT_CSS
from vetlayer.rules import DOC_BASE, Evidence, Finding, doc_url, run
from vetlayer.summary import ELLIPSIS, summarize
from vetlayer.surface import Surface, Tool, load_file, one_line

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"
CLEAN_JSON = ROOT / "tests" / "fixtures" / "bikeshop_clean.json"
LINEAR_JSON = ROOT / "docs" / "examples" / "mcp.linear.app" / "report.json"
GOLDEN_DIR = ROOT / "tests" / "golden"


def bikeshop_report() -> Report:
    surf = load_file(BIKESHOP_JSON)
    return build_report(surf, run(surf))


def clean_report() -> Report:
    surf = load_file(CLEAN_JSON)
    return build_report(surf, run(surf))


def linear_report() -> Report:
    return Report.model_validate_json(LINEAR_JSON.read_text(encoding="utf-8"))


GOLDENS = {
    "bikeshop.html": bikeshop_report,
    "bikeshop_clean.html": clean_report,
    "linear.html": linear_report,
}


@pytest.mark.parametrize("name", GOLDENS)
def test_html_matches_the_golden_file(name):
    with open(GOLDEN_DIR / name, encoding="utf-8", newline="") as handle:
        committed = handle.read()
    assert committed == to_html(GOLDENS[name]()), (
        f"tests/golden/{name} differs from the renderer output; "
        "regenerate it with `uv run python tests/test_html_report.py` and review the diff."
    )


# ---------------------------------------------------------------- a small parser


VOID = {"meta", "input", "link", "br", "hr", "img", "base"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: "Node | None" = None):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[Node | str] = []

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def find(self, tag: str | None = None, cls: str | None = None) -> "list[Node]":
        return [
            n
            for n in self.walk()
            if (tag is None or n.tag == tag) and (cls is None or cls in n.classes)
        ]

    def text(self) -> str:
        return "".join(c if isinstance(c, str) else c.text() for c in self.children if c != "\x00")


class Tree(HTMLParser):
    """Builds a tree and fails on any tag that is closed out of order or never closed."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.stack = [self.root]
        self.flat: list[tuple[str, tuple[tuple[str, str | None], ...]]] = []
        self.doctype = None

    def handle_decl(self, decl):
        self.doctype = decl

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        assert len(node.attrs) == len(attrs), f"duplicate attribute on <{tag}>"
        self.stack[-1].children.append(node)
        self.flat.append((tag, tuple(attrs)))
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        self.flat.append((tag, tuple(attrs)))

    def handle_endtag(self, tag):
        assert tag not in VOID, f"</{tag}>"
        assert self.stack[-1].tag == tag, f"</{tag}> closes <{self.stack[-1].tag}>"
        self.stack.pop()

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def close(self):
        super().close()
        assert self.stack == [self.root], f"unclosed: {[n.tag for n in self.stack[1:]]}"


def parse(text: str) -> Tree:
    tree = Tree()
    tree.feed(text)
    tree.close()
    return tree


def sections(report: Report, **options) -> Node:
    """`report_sections` parsed inside a wrapper, which is what the site does with it."""
    return parse(f"<main>{report_sections(report, **options)}</main>").root.children[0]


def page_of(report: Report) -> Node:
    return parse(to_html(report)).root


def mini(*names, findings=(), server="shop", version="1.0"):
    return build_report(plain_surface(*names, name=server, version=version), list(findings))


def view(root: Node, which: str) -> Node:
    return root.find("div", f"view-{which}")[0]


# ---------------------------------------------------------------- the page


def test_the_page_has_the_shell_and_the_one_style_and_nothing_else():
    text = to_html(bikeshop_report())
    assert text.startswith("<!DOCTYPE html>\n") and text.endswith("</html>\n")
    assert not text.endswith("\n\n")
    tree = parse(text)
    head = tree.root.find("head")[0]
    assert [n.tag for n in head.children if isinstance(n, Node)] == [
        "meta",
        "meta",
        "meta",
        "title",
        "style",
    ]
    assert tree.root.find("html")[0].attrs == {"lang": "en"}
    assert '<meta charset="utf-8">' in text
    assert 'name="viewport"' in text and "width=device-width" in text
    assert (
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'\">"
    ) in text
    assert [n.tag for n in tree.root.find("body")[0].children if isinstance(n, Node)] == ["main"]
    assert text.count("<style>") == 1 and REPORT_CSS in text
    assert tree.root.find("title")[0].text() == "VetLayer report: bikeshop"


@pytest.mark.parametrize(
    ("name", "title"),
    [
        (None, "VetLayer report: server"),
        ("", "VetLayer report: server"),
        ("\x1b\x07", "VetLayer report: server"),
        ("a\nb", "VetLayer report: a"),
        ("n" * 300, "VetLayer report: " + "n" * 200 + ELLIPSIS),
    ],
)
def test_the_title_and_the_heading_carry_the_server_name(name, title):
    root = page_of(mini("a", server=name))
    assert root.find("title")[0].text() == title
    assert root.find("h1")[0].text() == title.removeprefix("VetLayer report: ")


def test_the_version_is_in_the_meta_line_and_is_optional():
    with_version = sections(mini("a", "b", version="1.2.3"))
    meta = with_version.find("p", "meta")[0].text()
    assert meta == "2 tools read. Server version 1.2.3."
    assert with_version.find("h1")[0].text() == "shop"
    bare = sections(mini("a", version=None)).find("p", "meta")[0].text()
    assert bare == "1 tool read."
    blank = sections(mini("a", version="\x07")).find("p", "meta")[0].text()
    assert blank == "1 tool read."
    cut = sections(mini("a", version="v" * 300)).find("p", "meta")[0].text()
    assert cut == f"1 tool read. Server version {'v' * 200}{ELLIPSIS}."


def test_heading_order_goes_down_one_level_at_a_time_and_has_one_h1():
    for report in (bikeshop_report(), clean_report(), linear_report(), mini()):
        levels = [int(n.tag[1]) for n in page_of(report).walk() if re.fullmatch(r"h[1-6]", n.tag)]
        assert levels[0] == 1 and levels.count(1) == 1
        assert all(b <= a + 1 for a, b in zip(levels, levels[1:], strict=False)), levels


def test_the_sections_come_in_the_documented_order():
    root = sections(bikeshop_report())
    heads = [n.text() for n in root.walk() if n.tag in ("h1", "h2") and "vh" not in n.classes]
    assert heads == ["bikeshop", "Where to start", "Findings"]
    text = report_sections(bikeshop_report())
    marks = [
        'class="rhead"',
        'class="panel"',
        "Where to start",
        "Findings",
        "view-rule",
        "view-tool",
    ]
    order = [text.index(m) for m in marks]
    assert order == sorted(order)
    clean = [n.text() for n in sections(clean_report()).find("h2") if "vh" not in n.classes]
    assert clean == ["Where to start", "What was read"]


# ---------------------------------------------------------------- the head and the panel


def test_the_head_has_the_label_the_title_the_meta_line_and_the_actions():
    root = sections(
        bikeshop_report(),
        meta="9 tools read on 23 December 2026.",
        actions=[("Download JSON", "/lint/x.json"), ("Copy <it>", "https://example.com/a?b=1&c=2")],
    )
    head = root.find("header", "rhead")[0]
    assert head.find("p", "k")[0].text() == "Lint report"
    assert head.find("h1")[0].text() == "bikeshop"
    assert head.find("p", "meta")[0].text() == "9 tools read on 23 December 2026."
    links = head.find("div", "acts")[0].find("a")
    assert [(a.text(), a.attrs["href"]) for a in links] == [
        ("Download JSON", "/lint/x.json"),
        ("Copy <it>", "https://example.com/a?b=1&c=2"),
    ]
    assert all(a.classes == ["btn", "ghost"] for a in links)
    assert not sections(bikeshop_report()).find("div", "acts")


def test_the_meta_line_and_the_action_labels_are_escaped():
    text = report_sections(
        mini("a"), meta="<b>x</b> & y", actions=[('"><script>', "/ok")], rules_url="/rules"
    )
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt; &amp; y" in text
    assert "<script>" not in text and "&quot;&gt;&lt;script&gt;" in text


def test_the_numbers_are_a_list_and_info_comes_only_when_it_is_not_zero():
    digest = sections(bikeshop_report()).find("dl", "digest")[0]
    pairs = [
        (dt.text(), dd.text()) for dt, dd in zip(digest.find("dt"), digest.find("dd"), strict=True)
    ]
    assert pairs == [
        ("Tools", "9"),
        ("Critical", "5"),
        ("Warnings", "21"),
        ("Fourteen rules", "7 found something, 2 are clean, and 5 need a recorded session."),
    ]
    assert digest.classes == ["digest"]
    linear = sections(linear_report()).find("dl", "digest")[0]
    assert linear.classes == ["digest", "five"]
    assert [dt.text() for dt in linear.find("dt")] == [
        "Tools",
        "Critical",
        "Warnings",
        "Info",
        "Fourteen rules",
    ]
    assert linear.find("dd")[3].text() == "26"


def test_the_fourteen_tiles_are_in_four_groups_and_say_their_result_in_words():
    strip = sections(bikeshop_report()).find("div", "strip")[0]
    groups = [(h.text(), len(h.parent.find("a", "tile"))) for h in strip.find("h3")]
    assert groups == [
        ("The surface", 4),
        ("Each tool", 4),
        ("Writes and safety", 4),
        ("Workflows and results", 2),
    ]
    tiles = {a.find("span")[0].text(): a for a in strip.find("a", "tile")}
    assert list(tiles) == [f"R{n}" for n in range(1, 15)]
    assert tiles["R9"].attrs["aria-label"] == (
        "R9, Every write proposes, then confirms, then executes: Critical, 4 tools"
    )
    assert tiles["R1"].attrs["aria-label"].endswith(": Critical, the whole surface")
    assert tiles["R2"].attrs["aria-label"].endswith(": Clean")
    assert tiles["R8"].attrs["aria-label"] == "R8, Errors are instructions: Needs a session"
    assert tiles["R13"].attrs["aria-label"].endswith(": Needs your playbooks")
    assert tiles["R9"].attrs["href"] == f"{DOC_BASE}#r9"
    kinds = {
        "R9": ("t-crit", "s-crit", "#vl-critical"),
        "R4": ("t-warn", "s-warn", "#vl-warning"),
        "R2": ("t-ok", "s-ok", "#vl-clean"),
        "R8": ("t-need", "s-need", "#vl-needs"),
    }
    for rule_id, (tint, sign, symbol) in kinds.items():
        tile = tiles[rule_id]
        assert tile.classes == ["tile", tint, sign]
        [svg] = tile.find("svg")
        assert svg.classes == ["g"] and svg.attrs["aria-hidden"] == "true"
        assert svg.find("use")[0].attrs == {"href": symbol}


def test_an_info_only_rule_is_a_plain_tile_with_the_info_sign():
    report = mini("a", findings=[finding("a", "x", "R5", "info")])
    tile = next(a for a in sections(report).find("a", "tile") if a.text() == "R5")
    assert tile.classes == ["tile", "s-info"]
    assert tile.find("use")[0].attrs["href"] == "#vl-info"
    assert tile.attrs["aria-label"].endswith(": Info, 1 tool")


def test_the_sprite_has_five_symbols_and_every_use_points_at_one():
    for report in (bikeshop_report(), clean_report(), linear_report()):
        root = page_of(report)
        [sprite] = [n for n in root.find("svg") if "sprite" in n.classes]
        ids = [s.attrs["id"] for s in sprite.find("symbol")]
        assert ids == ["vl-clean", "vl-warning", "vl-critical", "vl-needs", "vl-info"]
        assert sprite.attrs["aria-hidden"] == "true"
        uses = [u.attrs["href"] for u in root.find("use")]
        assert uses and set(uses) <= {f"#{i}" for i in ids}
        for svg in root.find("svg"):
            if "sprite" not in svg.classes:
                assert svg.classes == ["g"] and svg.attrs["aria-hidden"] == "true"
                assert len(svg.find("use")) == 1 and not svg.text().strip()


# ---------------------------------------------------------------- where to start


def test_where_to_start_has_the_lead_and_up_to_three_steps_with_a_chip_each():
    block = sections(bikeshop_report()).find("section", "block")[0]
    assert block.find("h2")[0].text() == "Where to start"
    assert block.find("p", "lead")[0].text() == (
        "Four of bikeshop\u2019s nine tools look like writes with no confirmation step."
    )
    steps = block.find("ol", "steps")[0].find("li")
    assert [li.find("h3")[0].text() for li in steps] == [
        "Add a confirmation step to 4 tools that look like writes",
        "Name tools for tasks, not endpoints",
        "Write fuller descriptions for 9 tools",
    ]
    chip = steps[0].find("span", "chip")[0]
    assert chip.classes == ["chip", "c-crit"]
    assert chip.text() == "Critical, R9, 4 tools"
    assert chip.find("use")[0].attrs["href"] == "#vl-critical"
    assert steps[1].find("span", "chip")[0].text() == "Critical, R1, whole surface"
    assert steps[2].find("span", "chip")[0].classes == ["chip", "c-warn"]
    assert steps[0].find("p")[0].text() == (
        "None has a confirmation parameter, and no propose or confirm tool sits beside it."
    )


def test_a_clean_report_says_so_and_gives_the_command_and_the_names_read():
    root = sections(clean_report())
    block = root.find("section", "block")[0]
    assert block.find("p", "lead")[0].text() == (
        "Nothing to fix. Every rule that reads a tool list came back clean."
    )
    assert block.find("p", "sub")[0].text() == "Run the same check in CI so it stays that way."
    assert block.find("div", "cmd")[0].find("code")[0].text() == (
        "vetlayer lint --url https://mcp.example.com/mcp --fail-on warning"
    )
    assert not root.find("ol", "steps")
    read = root.find("section", "block")[1]
    assert read.find("h2")[0].text() == "What was read"
    assert [c.text() for c in read.find("div", "names")[0].find("code")] == [
        t.name for t in clean_report().tools
    ]
    assert not root.find("div", "seg") and not root.find("div", "views")


def test_the_ci_command_can_be_replaced_and_is_only_shown_on_a_clean_page():
    clean = report_sections(clean_report(), ci_command="uvx vetlayer <x> & y")
    assert "<x>" not in clean and "uvx vetlayer &lt;x&gt; &amp; y" in clean
    assert "--fail-on warning" not in clean
    assert "uvx" not in report_sections(bikeshop_report(), ci_command="uvx vetlayer")
    empty = mini(findings=[])
    assert "vetlayer lint --url" not in report_sections(empty, ci_command="uvx vetlayer")
    assert "The server listed no tools" in report_sections(empty)
    assert sections(empty).find("p", "sub")[-1].text() == "No tools."


def test_only_info_findings_give_no_step_and_no_command():
    report = mini("a", findings=[finding("a", "x", "R5", "info")])
    root = sections(report)
    assert root.find("p", "lead")[0].text() == (
        "Nothing to fix first. What was found is for information only."
    )
    assert not root.find("ol", "steps") and not root.find("div", "cmd")
    assert root.find("section", "views")  # but the finding is listed


# ---------------------------------------------------------------- the findings


def test_the_switch_is_two_radio_inputs_outside_any_form_and_the_lists_follow():
    root = sections(bikeshop_report())
    [seg] = root.find("div", "seg")
    assert seg.attrs["role"] == "radiogroup" and "aria-label" in seg.attrs
    radios = seg.find("input")
    assert [(r.attrs["type"], r.attrs["name"], r.classes) for r in radios] == [
        ("radio", "view", ["v-r"]),
        ("radio", "view", ["v-t"]),
    ]
    assert "checked" in radios[0].attrs and "checked" not in radios[1].attrs
    assert [lab.text() for lab in seg.find("label")] == ["By rule", "By tool"]
    assert not root.find("form")
    views = root.find("section", "views")[0]
    assert [v.classes for v in views.find("div", "view")] == [
        ["view", "view-rule"],
        ["view", "view-tool"],
    ]
    assert radios[0].parent.parent is seg


def test_by_rule_rows_are_closed_details_with_id_title_chip_where_and_chevron():
    rows = view(sections(bikeshop_report()), "rule").find("details", "rec-row")
    assert [r.find("span", "rid")[0].text() for r in rows] == [
        "R1",
        "R4",
        "R5",
        "R6",
        "R7",
        "R9",
        "R11",
    ]
    assert all("open" not in r.attrs for r in rows)
    first = rows[0].find("summary")[0]
    parts = [c for c in first.children if isinstance(c, Node)]
    assert [p.classes[0] for p in parts] == ["rid", "rt", "chip", "scope", "chev"]
    assert parts[1].text() == "Tools are tasks, not endpoints"
    assert parts[2].classes == ["chip", "c-crit"] and parts[2].text() == "Critical"
    assert parts[3].text() == "The whole surface"
    r5 = rows[2].find("summary")[0]
    assert r5.find("span", "scope")[0].text() == "9 tools"
    assert r5.find("span", "chip")[0].classes == ["chip", "c-warn"]


def test_r1_lists_the_names_with_the_ones_that_do_not_match_dashed_and_says_so():
    body = view(sections(bikeshop_report()), "rule").find("details", "rec-row")[0].find("div")[0]
    names = body.find("div", "names")[0]
    codes = names.find("code")
    assert len(codes) == 9
    off = [c.text() for c in codes if "off" in c.classes]
    assert off == ["post_ticket_comments"]
    assert [c.text() for c in codes if "off" not in c.classes][0] == "get_tickets"
    assert "The dashed name is the one that does not match." in body.text()
    assert body.find("p", "fix")[0].text() == (
        "FixDesign tools around the tasks an agent carries out, not one per endpoint."
    )
    link = body.find("a")[-1]
    assert (link.text(), link.attrs["href"]) == ("Read rule R1", f"{DOC_BASE}#r1")


def test_r1_with_several_names_off_uses_the_plural_sentence():
    names = [f"get_thing_{i}" for i in range(2)] + ["alpha", "beta", "gamma"]
    found = [
        Finding(
            rule="R1",
            severity="critical",
            message="x: y",
            fix="y",
            doc=doc_url("R1"),
            evidence=[Evidence(field="name", tool=n, note="rest") for n in names[:2]],
        )
    ]
    root = sections(mini(*names, findings=found))
    assert "The dashed names are the ones that do not match." in root.text()


def test_a_table_row_has_the_tool_as_served_and_what_was_seen():
    rules = view(sections(bikeshop_report()), "rule").find("details", "rec-row")
    r6 = rules[3]
    table = r6.find("table", "ev")[0]
    assert [th.text() for th in table.find("th")] == ["Tool", "As served", "What the linter saw"]
    rows = table.find("tbody")[0].find("tr")
    assert len(rows) == 4
    cells = rows[0].find("td")
    assert cells[0].find("code", "tn")[0].text() == "get_tickets"
    assert cells[1].text() == "options (object) \u201cOptions.\u201d"
    assert cells[2].text().startswith('Parameter "options" is a free-form object')
    # R6 fixes differ, so each row carries its own and there is no shared fix line
    assert "Replace it with a few typed parameters" in cells[2].text()
    assert not r6.find("p", "fix")
    r5 = rules[2]
    assert r5.find("p", "fix")  # one fix for all
    assert r5.find("tbody")[0].find("tr")[0].find("td")[2].text().count("Say what the tool") == 0


def test_a_parameter_finding_shows_the_parameter_its_type_and_its_description():
    report = span_report(
        0,
        4,
        field="parameter",
        parameter="status",
        parameters=[parameter_of("open or closed", "status")],
    )
    cell = sections(report).find("tbody")[0].find("td")[1]
    assert [c.text() for c in cell.find("code")] == ["status"]
    assert cell.text() == "status (string) \u201copen or closed\u201d"
    assert [m.text() for m in cell.find("mark")] == ["open"]
    empty = span_report(
        0, 4, field="parameter", parameter="status", parameters=[parameter_of("", "status")]
    )
    cell = sections(empty).find("tbody")[0].find("td")[1]
    assert cell.text() == "status (string) No description"
    assert cell.find("span", "soft")[0].text() == "No description"


def test_a_missing_tool_or_description_is_said_in_soft_words_or_a_dash():
    f = [finding("ghost", "m", "R5"), finding("a", "n", "R5"), finding("b", "o", "R5")]
    report = build_report(
        Surface(
            server_name="s",
            server_version=None,
            tools=[
                Tool(name="a", input_schema={}),
                Tool(name="b", description="d", input_schema={}),
            ],
        ),
        f,
    )
    rows = sections(report).find("tbody")[0].find("tr")
    served = {r.find("td")[0].text(): r.find("td")[1] for r in rows}
    assert served["a"].text() == "No description"
    assert served["a"].find("span", "soft")
    assert served["b"].text() == "\u201cd\u201d"
    assert served["ghost"].text() == "-"


def test_marks_come_from_the_spans_of_step_one_and_hold_text_only():
    report = bikeshop_report()
    root = sections(report)
    marks = view(root, "rule").find("mark")
    assert marks and all(len(m.children) == 1 and isinstance(m.children[0], str) for m in marks)
    long = "a" * 300 + "SPAN" + "b" * 300
    page = sections(span_report(300, 304, description=long))
    [cell] = [td for td in page.find("td") if "SPAN" in td.text()]
    assert [m.text() for m in cell.find("mark")] == ["SPAN"]
    assert cell.text().startswith("\u201c\u2026a") and cell.text().endswith("b\u2026\u201d")
    name = span_report(0, 3, field="name", tool_name="delete_ticket", finding_tool="delete_ticket")
    [tn] = view(sections(name), "rule").find("code", "tn")
    assert [m.text() for m in tn.find("mark")] == ["del"]
    assert tn.text() == "delete_ticket"


def test_the_rule_rows_say_findings_where_a_tool_can_have_several_rows():
    count = 12

    def rows(rule: str) -> Node:
        found = [finding(f"t{i}", f"m{i}", rule) for i in range(count)]
        return sections(mini(*[f"t{i}" for i in range(count)], findings=found))

    for rule, word in [("R5", "tools"), ("R9", "tools"), ("R4", "findings"), ("R6", "findings")]:
        root = rows(rule)
        [row] = view(root, "rule").find("details", "rec-row")
        [first] = [
            t
            for t in row.find("table")
            if "more-rows" not in {c for p in _up(t) for c in p.classes}
        ]
        assert len(first.find("tbody")[0].find("tr")) == 8
        [more] = row.find("details", "more-rows")
        assert "open" not in more.attrs
        assert more.find("summary")[0].text() == f"Show the other 4 {word}"
        assert len(more.find("table")[0].find("tbody")[0].find("tr")) == 4


def _up(node: Node):
    while node.parent is not None:
        node = node.parent
        yield node


def test_eight_rows_show_and_nine_put_one_in_the_rest():
    def count(n: int) -> Node:
        found = [finding(f"t{i}", f"m{i}", "R9", "critical") for i in range(n)]
        return sections(mini(*[f"t{i}" for i in range(n)], findings=found))

    assert not count(8).find("details", "more-rows")
    nine = count(9)
    assert nine.find("details", "more-rows")[0].find("summary")[0].text() == "Show the other tool"
    rows = nine.find("table")
    assert [len(t.find("tbody")[0].find("tr")) for t in rows] == [8, 1]


def test_a_rule_with_mixed_severities_says_each_rows_severity():
    found = [finding("a", "x", "R5", "critical"), finding("b", "y", "R5", "warning")]
    row = view(sections(mini("a", "b", findings=found)), "rule").find("details", "rec-row")[0]
    cells = row.find("tbody")[0].find("tr")
    chips = [tr.find("td")[0].find("span", "chip")[0] for tr in cells]
    assert [(c.classes[1], c.text()) for c in chips] == [
        ("c-crit", "Critical"),
        ("c-warn", "Warning"),
    ]
    plain = view(sections(mini("a", "b", findings=found[:1] * 2)), "rule")
    assert not plain.find("tbody")[0].find("span", "chip")


def test_names_lists_longer_than_forty_close_after_forty():
    names = [f"get_t{i}" for i in range(50)]
    found = [
        Finding(
            rule="R1",
            severity="critical",
            message="x: y",
            fix="y",
            doc=doc_url("R1"),
            evidence=[Evidence(field="name", tool=n, note="rest") for n in names[:45]],
        )
    ]
    body = view(sections(mini(*names, findings=found)), "rule").find("div", "rec-body")[0]
    # the open part holds forty names that match and every name that does not: the note below
    # it points at the dashed ones, so they are never put in the closed part
    [first, rest] = body.find("div", "names")
    assert len(first.find("code")) == 45
    assert [c.text() for c in first.find("code") if "off" in c.classes] == names[45:]
    [more] = body.find("details", "more-rows")
    assert more.find("summary")[0].text() == "Show the other 5 names"
    assert [c.text() for c in rest.find("code")] == names[40:45] and rest.parent is more
    assert not [c for c in rest.find("code") if "off" in c.classes]
    short = sections(mini(*names[:40], findings=found[:0]))
    assert not short.find("details", "more-rows")
    many_clean = sections(mini(*names))
    [read_names] = many_clean.find("div", "names")[:1]
    assert len(read_names.find("code")) == 40
    assert many_clean.find("details", "more-rows")[0].find("summary")[0].text() == (
        "Show the other 10 names"
    )


def test_the_rules_that_found_nothing_are_named_under_the_list():
    note = view(sections(bikeshop_report()), "rule").find("p", "note")[-1]
    assert note.text() == "R2 and R3 ran and found nothing."
    all_found = view(sections(linear_report()), "rule").find("p", "note")
    assert all_found[-1].text() == "R1, R2 and R7 ran and found nothing."


def test_by_tool_lists_the_whole_surface_then_the_tools_closed_with_their_findings():
    root = view(sections(bikeshop_report()), "tool")
    tools = root.find("details", "tool")
    assert all("open" not in t.attrs for t in tools)
    names = [
        t.find("summary")[0].find("span", "tn") or t.find("summary")[0].find("code", "tn")
        for t in tools
    ]
    assert [n[0].text() for n in names][:3] == ["The whole surface", "get_tickets", "list_tickets"]
    first = tools[0].find("summary")[0]
    assert first.find("span", "served")[0].text() == "9 tools"
    both = tools[1].find("summary")[0]
    parts = [c for c in both.children if isinstance(c, Node)]
    assert [p.classes[0] for p in parts] == ["tn", "served", "tl", "chev"]
    assert parts[1].text() == "\u201cGet tickets.\u201d"
    assert parts[2].text() == "4 warnings" and "s-warn" in parts[2].classes
    assert parts[2].find("use")[0].attrs["href"] == "#vl-warning"
    finds = tools[1].find("ul", "finds")[0].find("li")
    assert len(finds) == 4
    one = finds[0]
    assert one.find("span", "chip")[0].classes == ["chip", "c-warn"]
    link = one.find("a", "ft")[0]
    assert link.text() == "R4 Do not ship the same action under two names"
    assert link.attrs["href"] == f"{DOC_BASE}#r4"
    assert [p.classes for p in one.find("p")] == [[], ["fix"]]


def test_a_tool_with_both_severities_shows_the_critical_sign_and_both_counts():
    found = [
        finding("a", "x", "R9", "critical"),
        finding("a", "y", "R5", "warning"),
        finding("a", "z", "R6", "warning"),
        finding("a", "w", "R7", "info"),
    ]
    tool = view(sections(mini("a", "b", findings=found)), "tool").find("details", "tool")[0]
    label = tool.find("span", "tl")[0]
    assert label.text() == "1 critical, 2 warnings, 1 info"
    assert "s-crit" in label.classes and label.find("use")[0].attrs["href"] == "#vl-critical"
    assert [li.find("span", "chip")[0].text() for li in tool.find("li")] == [
        "Critical",
        "Warning",
        "Warning",
        "Info",
    ]
    only_info = view(sections(mini("a", findings=found[3:])), "tool").find("span", "tl")[0]
    assert only_info.text() == "1 info" and "s-info" in only_info.classes


def test_a_tool_description_is_cut_at_ninety_characters_and_no_description_is_soft():
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[
            Tool(name="a", description="d" * 120, input_schema={}),
            Tool(name="b", input_schema={}),
        ],
    )
    report = build_report(surf, [finding("a", "m", "R5"), finding("b", "m", "R5")])
    a, b = view(sections(report), "tool").find("details", "tool")
    assert a.find("span", "served")[0].text() == f"\u201c{'d' * 90}\u2026\u201d"
    served = b.find("span", "served")[0]
    assert served.text() == "No description" and "soft" in served.classes
    ghost = build_report(surf, [finding("ghost", "m", "R5")])
    [g] = view(sections(ghost), "tool").find("details", "tool")
    assert g.find("span", "served")[0].text() == "-"


def test_the_whole_surface_entry_comes_only_with_findings_that_name_no_tool():
    with_whole = view(sections(mini("a", findings=[finding(None, "g", "R3")])), "tool")
    assert with_whole.find("span", "tn")[0].text() == "The whole surface"
    without = view(sections(mini("a", findings=[finding("a", "m", "R5")])), "tool")
    assert not without.find("span", "tn")


def test_duplicate_tool_names_share_one_entry_and_the_count_is_every_tool():
    report = mini("a", "a", "b", findings=[finding("a", "one", "R5"), finding("a", "two", "R6")])
    tools = view(sections(report), "tool").find("details", "tool")
    assert [t.find("code", "tn")[0].text() for t in tools] == ["a"]
    assert sections(report).find("dd")[0].text() == "3"


def test_unlisted_tools_come_last_in_the_order_they_first_appear():
    f = [finding("zeta", "1"), finding("alpha", "2"), finding("zeta", "3"), finding("mid", "4")]
    tools = view(sections(mini("a", findings=f)), "tool").find("details", "tool")
    assert [t.find("code", "tn")[0].text() for t in tools] == ["zeta", "alpha", "mid"]
    rows = view(sections(mini("a", findings=f)), "rule").find("tbody")[0].find("tr")
    assert [r.find("td")[0].text() for r in rows] == ["zeta", "zeta", "alpha", "mid"]


def test_the_line_for_tools_without_findings_closes_the_by_tool_list():
    report = mini("a", "b", "c", findings=[finding("a", "m", "R5")])
    notes = view(sections(report), "tool").find("p", "note")
    assert [n.text() for n in notes] == ["2 tools have no findings."]
    full = mini("a", findings=[finding("a", "m", "R5")])
    assert not view(sections(full), "tool").find("p", "note")


def test_by_tool_puts_unlisted_tools_last_and_names_that_print_alike_stay_two():
    f = [finding("zeta", "1"), finding("a\x07", "2"), finding("a\x1b", "3"), finding("alpha", "4")]
    report = mini("b", "a\x07", "a\x1b", findings=f)
    tools = view(sections(report), "tool").find("details", "tool")
    assert [t.find("code", "tn")[0].text() for t in tools] == ["a", "a", "zeta", "alpha"]


def test_both_lists_hold_every_finding_exactly_once():
    for report in (bikeshop_report(), linear_report(), clean_report()):
        root = sections(report)
        total = len(report.findings)
        by_tool = view(root, "tool").find("li") if total else []
        assert len(by_tool) == total
        if total:
            rows = 0
            for row in view(root, "rule").find("details", "rec-row"):
                found = len(row.find("tr")) - len(row.find("thead"))
                rows += found or 1
            assert rows == total


# ---------------------------------------------------------------- options and refusals


@pytest.mark.parametrize(
    "href",
    [
        "/lint/abc.json",
        "/",
        "/a?b=1&c=2#d",
        "https://vetlayer.dev/rules",
        "https://example.com/x",
    ],
)
def test_action_links_may_be_a_site_path_or_an_https_url(href):
    root = sections(mini("a"), actions=[("Go", href)])
    assert root.find("div", "acts")[0].find("a")[0].attrs["href"] == href


@pytest.mark.parametrize(
    "href",
    [
        "",
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,x",
        "//evil.example/x",
        "/\\evil.example",
        "\\\\evil.example",
        "http://example.com/",
        "https://",
        "ftp://example.com",
        "lint/abc",
        "#x",
        " /lint",
        "/lint ",
        "/a b",
        "/a\nb",
        "/a\tb",
        "/a\x00b",
        "/caf\u00e9",
        "https://exa mple.com",
        "https:/evil.example",
        "mailto:a@b.example",
        "HTTPS://example.com",
    ],
)
def test_an_action_link_that_is_not_a_site_path_or_https_is_refused(href):
    with pytest.raises(ValueError, match="href"):
        report_sections(mini("a"), actions=[("Go", href)])


@pytest.mark.parametrize("href", ["", "javascript:x", "//e.example", "http://e.example", "/a#b"])
def test_a_rules_url_is_checked_the_same_way_and_takes_no_fragment(href):
    with pytest.raises(ValueError, match="rules_url"):
        report_sections(bikeshop_report(), rules_url=href)


def test_rules_url_is_the_base_of_every_rule_link():
    text = report_sections(bikeshop_report(), rules_url="/rules")
    root = parse(f"<main>{text}</main>").root
    hrefs = {a.attrs["href"] for a in root.find("a") if "href" in a.attrs}
    assert hrefs and all(re.fullmatch(r"/rules#r[0-9]+", h) for h in hrefs)
    assert "https://vetlayer.dev" not in text
    assert {a.attrs["href"] for a in parse(report_sections(clean_report())).root.find("a")} == {
        f"{DOC_BASE}#r{n}" for n in range(1, 15)
    }


def test_the_action_arguments_must_be_pairs_of_text():
    with pytest.raises(ValueError):
        report_sections(mini("a"), actions=[("only a label",)])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        report_sections(mini("a"), actions=[("Go", 5)])  # type: ignore[list-item]


def test_report_sections_has_no_page_around_it():
    text = report_sections(bikeshop_report())
    for word in (r"<html", r"<head[ >]", r"<body", r"<main", r"<style", r"<title", r"<!DOCTYPE"):
        assert not re.search(word, text), word
    assert text.endswith("\n") and not text.endswith("\n\n")


# ---------------------------------------------------------------- safety


def attribute_shape(report: Report):
    return [(tag, tuple(attrs)) for tag, attrs in parse(to_html(report)).flat]


def expected_line(text: str, limit: int = 200) -> str:
    return one_line(text, limit)


def flat(text: str) -> str:
    """What a description becomes: white space runs are one space, unprintable characters go."""
    out: list[str] = []
    for ch in text:
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
        elif ch.isprintable():
            out.append(ch)
    return "".join(out).strip(" ")


def sentence(text: str) -> str:
    body = text.strip().rstrip(".").rstrip()
    return body[0].upper() + body[1:] + "." if body else ""


SHOWN = {
    "server": lambda h: expected_line(h) or "server",
    "version": expected_line,
    "tool": lambda h: expected_line(h) or "-",
    "unlisted": lambda h: expected_line(h) or "-",
    "description": flat,
    "parameter_name": lambda h: expected_line(h) or "-",
    "parameter_type": expected_line,
    "parameter_description": flat,
    "message": lambda h: sentence(expected_line(h, 400)),
    "fix": lambda h: sentence(expected_line(h, 400)),
    "evidence_tool": lambda h: expected_line(h) or "-",
}


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("position", POSITIONS)
def test_hostile_text_adds_no_tag_and_no_attribute_at_any_served_position(hostile, position):
    needs_text = {
        "fix": expected_line,
        "message": expected_line,
        "tool": expected_line,
        "description": flat,
        "parameter_description": flat,
    }
    gone = position in needs_text and not needs_text[position](hostile)
    gone = gone or (position == "version" and not expected_line(hostile))
    values = {**BASE, position: hostile}
    for build in BUILDERS:
        base = parse(to_html(build(BASE)))
        page = parse(to_html(build(values)))
        if gone:
            # the text is empty once cleaned: an element may go (a fix, a version) or become the
            # soft "No description", but the page gains no other tag or attribute
            soft = {("span", (("class", "soft"),)), ("span", (("class", "served soft"),))}
            assert set(page.flat) <= set(base.flat) | soft, build.__name__
        else:
            assert page.flat == base.flat, build.__name__
        assert "script" not in {tag for tag, _ in page.flat}
    shown = SHOWN.get(position)
    if shown is not None:
        text = "".join(c for c in parse(to_html(full_report(values))).root.find("main")[0].text())
        if position in ("server", "version"):
            text = parse(to_html(full_report(values))).root.text()
        assert shown(hostile) in text, (position, hostile)


@pytest.mark.parametrize("hostile", HOSTILE)
def test_hostile_text_is_never_in_the_style_or_the_head_beyond_the_title(hostile):
    page = parse(to_html(full_report({**BASE, "server": hostile, "tool": hostile})))
    [style] = page.root.find("style")
    assert style.text() == REPORT_CSS.rstrip("\n") or style.text().strip() == REPORT_CSS.strip()
    assert [t for t, _ in page.flat].count("title") == 1
    assert [t for t, _ in page.flat].count("style") == 1


FITTING = "on a combining character"  # its offsets lie inside the text, so it is marked


@pytest.mark.parametrize("name", [n for n in HOSTILE_SPANS if n != FITTING])
def test_offsets_that_do_not_fit_never_raise_and_mark_nothing(name):
    report = HOSTILE_SPANS[name]
    page = to_html(report)
    assert page == to_html(without_offsets(report))
    assert "<mark>" not in page
    parse(page)
    assert Report.model_validate_json(report.model_dump_json()) == report


def test_offsets_that_fit_but_hold_only_a_combining_mark_are_marked_as_text():
    page = to_html(HOSTILE_SPANS[FITTING])
    assert "<mark>\u0301</mark>" in page
    parse(page)


@pytest.mark.parametrize("fmt", ["clean", "bikeshop", "linear", "hostile"])
def test_the_page_is_self_contained(fmt):
    if fmt == "hostile":
        surf = plain_surface(*HOSTILE, name=HOSTILE[3], version=HOSTILE[4])
        report = build_report(surf, [finding(h, h, "R6") for h in HOSTILE])
    else:
        report = {"clean": clean_report, "bikeshop": bikeshop_report, "linear": linear_report}[
            fmt
        ]()
    text = to_html(report)
    root = parse(text).root
    banned = {"script", "link", "img", "iframe", "object", "embed", "form", "base", "button"}
    assert not {n.tag for n in root.walk()} & banned
    allowed = ({f"{DOC_BASE}#r{n}" for n in range(1, 200)} | set()).union(
        {f"{DOC_BASE}#r{n}" for n in (99,)}
    )
    for node in root.walk():
        for key, value in node.attrs.items():
            assert not key.startswith("on"), key
            assert key not in {"style", "src", "srcset", "action", "data", "formaction", "ping"}
            if key == "href":
                assert value in allowed or re.fullmatch(r"#vl-[a-z]+", value), value
            if key == "xlink:href":
                raise AssertionError("use href, not xlink:href")
    anchors = root.find("a")
    assert anchors and all(a.attrs.get("rel") == "noreferrer" for a in anchors)
    css = root.find("style")[0].text()
    assert "url(" not in css and "@import" not in css
    assert "url(" not in text.replace(css, "") and "@import" not in text.replace(css, "")
    assert not re.search(r"\bstyle=", text)
    assert text.count("<style>") == 1


def test_hrefs_are_the_rule_links_the_signs_and_the_actions_only():
    report = bikeshop_report()
    root = sections(report, actions=[("Go", "/lint/x")], rules_url="/rules")
    hrefs = {n.attrs["href"] for n in root.walk() if "href" in n.attrs}
    assert "/lint/x" in hrefs
    rest = hrefs - {"/lint/x"}
    assert all(re.fullmatch(r"/rules#r[0-9]+|#vl-[a-z]+", h) for h in rest)


def test_ids_are_not_repeated_and_the_only_ones_are_the_symbols():
    for report in (bikeshop_report(), linear_report(), clean_report()):
        ids = [n.attrs["id"] for n in page_of(report).walk() if "id" in n.attrs]
        assert len(ids) == len(set(ids)) == 5


def test_every_details_element_starts_closed():
    for report in (bikeshop_report(), linear_report()):
        details = page_of(report).find("details")
        assert details and all("open" not in d.attrs for d in details)


def test_a_rule_id_that_is_not_in_the_catalogue_follows_the_fourteen_as_text():
    report = mini("a", findings=[finding("a", "odd: fix it", "R99", "critical")])
    root = sections(report)
    row = view(root, "rule").find("details", "rec-row")[-1]
    assert row.find("span", "rid")[0].text() == "R99"
    assert row.find("a")[-1].attrs["href"] == f"{DOC_BASE}#r99"
    assert not [a for a in root.find("a", "tile") if a.text() == "R99"]


# ---------------------------------------------------------------- the stylesheet


TOKENS = {
    "ground": "#D3E6D9",
    "ground2": "#C7DDCF",
    "sheet": "#F3F8F3",
    "sheet2": "#E4EFE7",
    "field": "#FAFCFA",
    "ink": "#10231C",
    "soft": "#394E45",
    "faint": "#55695F",
    "line": "#A9C7B5",
    "line2": "#86AD98",
    "accent": "#0A5A42",
    "on-accent": "#FFFFFF",
    "link": "#0A5A42",
    "crit": "#8A2A23",
    "crit-tint": "#F1D8D0",
    "warn": "#644A00",
    "warn-tint": "#F0E3B0",
    "ok": "#0A5A42",
    "ok-tint": "#CDE4D5",
    "need": "#4A6157",
    "code-bg": "#0B2A21",
    "code-ink": "#DCEBE1",
    "code-dim": "#8FB3A1",
    "mast-bg": "#0B382B",
    "mast-ink": "#E4F1E8",
}


def parse_css(css: str, context: str = "") -> list[tuple[str, str, str]]:
    """(context, selector, body) for each rule; at-rules with blocks are entered."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    out = []
    pos = 0
    while True:
        start = css.find("{", pos)
        if start < 0:
            return out
        prelude = css[pos:start].strip()
        depth, end = 1, start + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            end += 1
        body = css[start + 1 : end - 1]
        if prelude.startswith("@") and "{" in body:
            out += parse_css(body, prelude)
        else:
            out.append((context, prelude, body))
        pos = end


def declarations(body: str) -> dict[str, str]:
    result = {}
    for part in body.split(";"):
        if ":" in part:
            key, _, value = part.partition(":")
            result[key.strip()] = value.strip()
    return result


RULES_CSS = parse_css(REPORT_CSS)


def css_classes() -> set[str]:
    found: set[str] = set()
    for _, selector, _ in RULES_CSS:
        if not selector.startswith("@"):
            found |= set(re.findall(r"\.([A-Za-z_][\w-]*)", selector))
    return found


def luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_stylesheet_has_the_light_tokens_and_no_font_file_or_url():
    root = next(d for c, s, d in RULES_CSS if s == ":root" and not c)
    values = declarations(root)
    for name, value in TOKENS.items():
        assert values[f"--{name}"].upper() == value, name
    assert values["color-scheme"] == "light"
    for name in ("--sans", "--mono"):
        assert "Atkinson" not in values[name]
    assert values["--sans"].startswith("system-ui, -apple-system")
    assert values["--mono"].startswith("ui-monospace")
    for banned in ("@font-face", "url(", "@import", "prefers-color-scheme", "@charset"):
        assert banned not in REPORT_CSS
    assert not any(name.startswith("--mk-") for name in values)


def test_the_stylesheet_has_one_breakpoint_at_640px_and_no_other_query_but_has():
    media = [c for c, _, _ in RULES_CSS if c.startswith("@media")]
    assert set(media) == {"@media (max-width: 640px)", "@media print"}
    contexts = {c for c, _, _ in RULES_CSS}
    assert contexts == {
        "",
        "@media (max-width: 640px)",
        "@media print",
        "@supports selector(:has(*))",
    }


def test_focus_is_the_outline_of_the_tokens():
    focus = next(d for c, s, d in RULES_CSS if s == ":focus-visible")
    assert declarations(focus)["outline"] == "3px solid var(--accent)"
    assert declarations(focus)["outline-offset"] == "2px"


def test_mark_has_no_color_of_its_own_and_is_bold_and_underlined():
    [(_, _, body)] = [r for r in RULES_CSS if r[1] == "mark"]
    d = declarations(body)
    assert d["font-weight"] == "700"
    assert "underline" in d.get("text-decoration", "") + d.get("text-decoration-line", "")
    assert d["color"] == "inherit" and d["background"] == "none"
    assert "#" not in body and "var(--crit" not in body and "var(--warn" not in body


def test_without_has_both_lists_show_and_there_is_no_switch():
    inside = [s for c, s, d in RULES_CSS if c.startswith("@supports")]
    outside = {s: d for c, s, d in RULES_CSS if not c}
    assert declarations(outside[".seg"])["display"] == "none"
    assert ".view" not in outside or "display" not in declarations(outside[".view"])
    assert any(".view {" in f"{s} {{" for s in inside)
    assert any(":has(.v-r:checked)" in s and ":has(.v-t:checked)" in s for s in inside)


def test_font_sizes_are_the_type_table_sizes():
    table = {14, 14.5, 15, 15.5, 17, 20, 26, 31, 32, 34, 38, 46}
    seen = set()
    for _, selector, body in RULES_CSS:
        for key, value in declarations(body).items():
            if key == "font-size":
                if value.endswith("em"):
                    assert value == ".88em", (selector, value)
                else:
                    seen.add(float(value.removesuffix("px")))
            if key == "font":
                if value == "inherit":
                    continue
                match = re.search(r"([0-9.]+)px(?:/[0-9.]+)?", value)
                assert match, (selector, value)
                seen.add(float(match.group(1)))
    assert seen <= table, seen - table
    assert {46, 31, 38, 34, 26, 32, 17, 20} <= seen


def test_every_class_in_the_markup_has_a_rule_and_every_rule_is_used():
    report_ext = build_report(
        Surface(
            server_name="s",
            server_version="1",
            tools=[Tool(name=f"get_t{i}", description="d", input_schema={}) for i in range(50)],
        ),
        [finding(f"get_t{i}", "x: y", "R5", "critical" if i else "info") for i in range(50)]
        + [
            Finding(
                rule="R1",
                severity="critical",
                message="x: y",
                fix="y",
                doc=doc_url("R1"),
                evidence=[Evidence(field="name", tool=f"get_t{i}", note="r") for i in range(45)],
            ),
            finding("get_t0", "x: y", "R4", "warning"),
            finding("get_t1", "x: y", "R4", "info"),
        ],
    )
    used: set[str] = set()
    undescribed = mini("a", findings=[finding("a", "x: y", "R5")])
    pages = [bikeshop_report(), clean_report(), linear_report(), report_ext, undescribed, mini()]
    for report in pages:
        for node in page_of(report).walk():
            used |= set(node.classes)
    with_actions = sections(mini("a"), actions=[("Go", "/x")])
    for node in with_actions.walk():
        used |= set(node.classes)
    defined = css_classes()
    assert used <= defined, used - defined
    assert defined <= used, defined - used


def declared_pairs() -> list[tuple[str, str]]:
    """(text, background) token pairs the report draws, by where they sit."""
    return [
        ("ink", "ground"),
        ("soft", "ground"),
        ("faint", "ground"),
        ("link", "ground"),
        ("ink", "sheet"),
        ("soft", "sheet"),
        ("faint", "sheet"),
        ("link", "sheet"),
        ("ink", "sheet2"),
        ("soft", "sheet2"),
        ("faint", "sheet2"),
        ("link", "sheet2"),
        ("crit", "sheet"),
        ("warn", "sheet"),
        ("need", "sheet"),
        ("ok", "sheet"),
        ("crit", "crit-tint"),
        ("warn", "warn-tint"),
        ("ok", "ok-tint"),
        ("ink", "crit-tint"),
        ("ink", "warn-tint"),
        ("ink", "ok-tint"),
        ("need", "sheet2"),
        ("soft", "ground2"),
        ("on-accent", "accent"),
        ("code-ink", "code-bg"),
        ("code-dim", "code-bg"),
    ]


@pytest.mark.parametrize(("text", "ground"), declared_pairs())
def test_every_color_pair_the_report_draws_is_four_and_a_half_to_one_or_better(text, ground):
    root = declarations(next(d for c, s, d in RULES_CSS if s == ":root" and not c))
    ratio = contrast(root[f"--{text}"], root[f"--{ground}"])
    assert ratio >= 4.5, f"{text} on {ground}: {ratio:.2f}"


def test_every_text_color_the_stylesheet_uses_is_in_a_checked_pair():
    checked = {t for t, _ in declared_pairs()}
    used = set()
    for _, _selector, body in RULES_CSS:
        match = re.fullmatch(r"var\(--([a-z0-9-]+)\)", declarations(body).get("color", ""))
        if match:
            used.add(match.group(1))
    assert used <= checked, used - checked


def test_the_text_and_background_pairs_in_the_rules_are_among_the_checked_ones():
    pairs = set(declared_pairs())
    for _, selector, body in RULES_CSS:
        d = declarations(body)
        fg = re.fullmatch(r"var\(--([a-z0-9-]+)\)", d.get("color", ""))
        bg = re.fullmatch(r"var\(--([a-z0-9-]+)\)", d.get("background", ""))
        if fg and bg:
            assert (fg.group(1), bg.group(1)) in pairs, selector


SEVERITY_CLASSES = {"c-crit", "c-warn", "t-crit", "t-warn", "s-crit", "s-warn"}


def test_severity_colors_are_used_only_by_chips_tiles_and_signs():
    for _, selector, body in RULES_CSS:
        if re.search(r"var\(--(crit|warn)", body):
            classes = set(re.findall(r"\.([A-Za-z_][\w-]*)", selector))
            assert classes and classes <= SEVERITY_CLASSES | {"tile"}, selector


def test_severity_classes_sit_only_on_chips_tiles_and_the_counts_of_a_tool():
    for report in (bikeshop_report(), linear_report()):
        for node in page_of(report).walk():
            hit = SEVERITY_CLASSES & set(node.classes)
            if hit:
                assert node.tag in ("span", "a"), node.tag
                assert "chip" in node.classes or "tile" in node.classes or "tl" in node.classes


# ---------------------------------------------------------------- purity and size


def test_the_page_is_the_same_each_time_and_changes_nothing():
    report = bikeshop_report()
    snapshot = report.model_copy(deep=True)
    first = to_html(report)
    assert to_html(report) == first and report == snapshot
    assert render.to_html is to_html
    assert render.report_sections is report_sections


def test_a_report_of_2000_tools_renders_in_two_seconds_and_its_size_is_recorded(record_property):
    surf = synthetic_surface(11, 2000, 600, 1.0, 12)
    report = build_report(surf, run(surf))
    start = time.perf_counter()
    page = to_html(report)
    elapsed = time.perf_counter() - start
    size = len(page.encode())
    record_property("html_bytes", size)
    assert size > 100_000, f"2000 tools: {size} bytes of HTML, rendered in {elapsed:.2f} s"
    assert elapsed < 2.0, f"2000 tools: {size} bytes of HTML, rendered in {elapsed:.2f} s"
    parse(page)
    assert summarize(report).numbers.tools == 2000


def test_the_page_of_the_linear_report_is_recorded(record_property):
    size = len(to_html(linear_report()).encode())
    record_property("html_bytes", size)
    assert size < 1_000_000, f"linear.html is {size} bytes"


@pytest.mark.parametrize("hostile", HOSTILE)
def test_the_fix_printed_on_each_row_adds_no_tag_and_no_attribute(hostile):
    base = parse(to_html(two_r6("cut one", "cut two")))
    for report in (
        two_r6(hostile + " one", hostile + " two"),
        two_r6(hostile + " x", "plain"),
    ):
        page = parse(to_html(report))
        assert page.flat == base.flat
    if expected_line(hostile):
        text = parse(to_html(two_r6(hostile + " one", "plain"))).root.text()
        assert sentence(expected_line(hostile + " one", 400)) in text


def test_each_row_of_a_rule_with_different_fixes_says_its_own():
    rows = sections(two_r6("cut one", "cut two")).find("tbody")[0].find("tr")
    saw = [r.find("td")[2].text() for r in rows]
    assert saw == ["Seen a. Cut one.", "Seen b. Cut two."]


def test_the_line_that_opens_the_rest_is_singular_for_one_and_plural_for_more():
    def rest_line(rule: str, extra: int) -> str:
        n = 8 + extra
        found = [finding(f"t{i}", f"m{i}", rule) for i in range(n)]
        root = sections(mini(*[f"t{i}" for i in range(n)], findings=found))
        return root.find("details", "more-rows")[0].find("summary")[0].text()

    assert rest_line("R9", 1) == "Show the other tool"
    assert rest_line("R9", 2) == "Show the other 2 tools"
    assert rest_line("R4", 1) == "Show the other finding"
    assert rest_line("R4", 2) == "Show the other 2 findings"
    names = [f"get_t{i}" for i in range(41)]
    many = sections(mini(*names)).find("details", "more-rows")[0]
    assert many.find("summary")[0].text() == "Show the other name"
    names = [f"get_t{i}" for i in range(42)]
    many = sections(mini(*names)).find("details", "more-rows")[0]
    assert many.find("summary")[0].text() == "Show the other 2 names"


CHOSEN_NOT_FOCUSED = ".seg input:checked:not(:focus-visible) + span"


def rule_css(selector: str, context: str = "") -> dict[str, str]:
    [body] = [d for c, s, d in RULES_CSS if s == selector and c == context]
    return declarations(body)


def test_our_own_group_headings_are_never_cut_and_the_tiles_stay_on_one_line():
    heading = rule_css(".strip h3")
    assert "text-overflow" not in heading
    assert heading.get("white-space", "normal") == "normal"
    cell = rule_css(".strip > div")
    assert cell["display"] == "grid" and cell["grid-template-rows"] == "subgrid"
    assert cell["grid-row"] == "span 2"
    # the last column is given the width "Workflows and results" needs at 1280
    last = rule_css(".strip")["grid-template-columns"]
    assert last.startswith("4fr 4fr 4fr minmax(")
    narrow = "@media (max-width: 640px)"
    assert rule_css(".strip > div", narrow)["display"] == "block"


def test_the_wide_digest_cell_keeps_room_between_the_breakpoint_and_the_full_width():
    # at 700px with an info count the four number cells took 600px and left 60px for the
    # sentence, which then broke into single letters
    for selector in (".digest", ".digest.five"):
        assert rule_css(selector)["grid-template-columns"].endswith("minmax(220px, 1fr)")


def test_the_labels_of_the_numbers_stay_whole_on_a_phone_with_an_info_count():
    # at 390px the four cells left 61px for "Warnings", which broke before its last letter
    narrow = "@media (max-width: 640px)"
    assert rule_css(".digest dt")["white-space"] == "nowrap"
    columns = rule_css(".digest.five", narrow)["grid-template-columns"]
    assert columns == "repeat(4, minmax(min-content, 1fr))"
    assert rule_css(".digest.five > div + div", narrow)["padding"] == "14px 10px"
    # the first number and the sentence keep the edge the tiles under them have
    assert rule_css(".digest > div", narrow)["padding"] == "14px"
    assert rule_css(".digest.five > div.wide", narrow)["padding"] == "14px"


# ---------------------------------------------------------------- fixes 2: links and options

REFUSED_FIRST = [
    "https://\x00evil",
    "https://\x1b/x",
    "https://\u202eevil/",
    "https://\ud800x",
    "https://@/",
    "https://:/",
    "https://user:pw@h/",
    "https://-evil.example/",
    "https://.evil.example/",
    "https://\u00e9vil.example/",
]
REFUSED_CHARS = [
    '"',
    "<",
    ">",
    "`",
    "\\",
    "\x00",
    "\x1f",
    "\x7f",
    "\u00e9",
    "\u202e",
    "\ud800",
    " ",
]


@pytest.mark.parametrize("href", REFUSED_FIRST)
def test_an_https_link_with_an_odd_start_or_an_at_sign_in_its_authority_is_refused(href):
    with pytest.raises(ValueError, match="href"):
        report_sections(mini("a"), actions=[("Go", href)])
    with pytest.raises(ValueError, match="rules_url"):
        report_sections(mini("a"), rules_url=href)


@pytest.mark.parametrize("char", REFUSED_CHARS)
@pytest.mark.parametrize(
    "where", ["https://example.com/x{}y", "/a/{}b", "/a?q={}", "https://e{}.com/"]
)
def test_a_link_with_one_of_these_characters_anywhere_later_is_refused(char, where):
    href = where.format(char)
    with pytest.raises(ValueError, match="href"):
        report_sections(mini("a"), actions=[("Go", href)])
    with pytest.raises(ValueError, match="rules_url"):
        report_sections(mini("a"), rules_url=href)


@pytest.mark.parametrize(
    "href",
    [
        "https://[::1]/x",
        "https://example.com:8443/x?a=1&b=2",
        "https://b",
        "/x/y_z-1.json",
    ],
)
def test_links_that_are_plain_are_still_accepted(href):
    assert report_sections(mini("a"), actions=[("Go", href)])


def test_an_ampersand_in_a_link_is_escaped_wherever_the_link_is_written():
    base = "https://example.com/rules?a=1&b=2"
    text = report_sections(bikeshop_report(), actions=[("Go", "/lint?x=1&y=2")], rules_url=base)
    assert "&y=2" not in text and "x=1&amp;y=2" in text
    assert "?a=1&b=2" not in text and "?a=1&amp;b=2#r9" in text
    root = parse(f"<main>{text}</main>").root
    tiles = root.find("a", "tile")
    assert tiles and all(t.attrs["href"].startswith(base + "#r") for t in tiles)
    rule_links = [a for a in root.find("a") if a.attrs.get("href", "").startswith(base)]
    assert len(rule_links) > len(tiles)
    assert [a for a in root.find("a", "btn")][0].attrs["href"] == "/lint?x=1&y=2"


def test_the_meta_line_labels_and_command_are_cleaned_as_well_as_escaped():
    text = report_sections(
        mini("a"),
        meta="a\u202eb\x00c\nsecond line \ud800",
        actions=[("x\u202ey\nz", "/ok")],
    )
    assert 'class="meta">ab' in text and "second line" not in text
    assert ">xy</a>" in text and "\u202e" not in text and "\x00" not in text
    assert "ab" in report_sections(mini("a"), actions=[("a\x00b", "/ok")])


def test_a_command_is_never_cut_or_made_into_one_line_for_the_caller():
    from vetlayer.html_report import COMMAND_LIMIT

    for bad in (
        "uvx vetlayer\nrm -rf /",
        "a\r\nb",
        "x" * (COMMAND_LIMIT + 1),
        "",
        "\x1b\u202e",
        "  ",
        "vetlayer lint\t--json",  # dropping the tab would join two words
        "vetlayer lint\u00a0--json",
        "uvx vetlayer\x1b[2K",
        "vetlayer \u202e--x",
    ):
        with pytest.raises(ValueError, match="ci_command"):
            report_sections(clean_report(), ci_command=bad)
    exact = "x" * COMMAND_LIMIT
    assert exact in report_sections(clean_report(), ci_command=exact)
    assert "uvx vetlayer" in report_sections(clean_report(), ci_command="uvx vetlayer\n")


def test_the_meta_line_and_a_label_are_cut_at_their_limits():
    text = report_sections(mini("a"), meta="m" * 401, actions=[("l" * 201, "/ok")])
    assert "m" * 400 in text and "m" * 401 not in text
    assert "l" * 200 in text and "l" * 201 not in text


def test_an_action_label_with_nothing_printable_is_refused():
    for label in ("", "\x1b\u202e", " \n "):
        with pytest.raises(ValueError, match="label"):
            report_sections(mini("a"), actions=[(label, "/ok")])


@pytest.mark.parametrize("option", ["meta", "ci_command"])
@pytest.mark.parametrize("value", [5, b"x", ["x"], object()])
def test_a_meta_or_command_that_is_not_text_is_refused(option, value):
    with pytest.raises(ValueError, match=option):
        report_sections(clean_report(), **{option: value})


def r1_report(matching: int, others: int):
    names = [f"get_t{i}" for i in range(matching)] + [f"x{i}" for i in range(others)]
    found = [
        Finding(
            rule="R1",
            severity="critical",
            message="x: y",
            fix="y",
            doc=doc_url("R1"),
            evidence=[Evidence(field="name", tool=n, note="rest") for n in names[:matching]],
        )
    ]
    return mini(*names, findings=found)


def test_r1_has_two_lists_each_with_its_own_label_for_a_screen_reader():
    body = view(sections(r1_report(5, 3)), "rule").find("div", "rec-body")[0]
    [names] = body.find("div", "names")
    lists = names.find("ul", "nl")
    assert len(lists) == 2
    labels = [ul.attrs["aria-label"] for ul in lists]
    assert not names.find("li", "vh")  # the label is the list's own, not an item
    assert labels == ["Named like an endpoint", "Not named like an endpoint"]
    assert [len(ul.find("code")) for ul in lists] == [5, 3]
    assert not any("off" in c.classes for c in lists[0].find("code"))
    assert all("off" in c.classes for c in lists[1].find("code"))
    assert all(ul.attrs.get("role") == "list" for ul in lists)


def test_r1_with_no_names_that_miss_has_one_list_and_no_note():
    body = view(sections(r1_report(5, 0)), "rule").find("div", "rec-body")[0]
    assert len(body.find("ul", "nl")) == 1
    assert "dashed" not in body.text()


def test_r1_never_closes_the_names_that_do_not_match():
    body = view(sections(r1_report(2, 300)), "rule").find("div", "rec-body")[0]
    assert not body.find("details", "more-rows")
    assert len(body.find("code", "off")) == 300
    many = view(sections(r1_report(60, 300)), "rule").find("div", "rec-body")[0]
    [more] = many.find("details", "more-rows")
    assert more.find("summary")[0].text() == "Show the other 20 names"
    assert len(more.find("code")) == 20 and not more.find("code", "off")
    assert len(many.find("code", "off")) == 300


def test_the_items_of_an_r1_list_take_no_box_of_their_own():
    assert rule_css(".nl, .nl li")["display"] == "contents"
    assert not [s for _, s, _ in RULES_CSS if ".nl li.vh" in s]


def test_print_gives_the_chosen_side_of_the_switch_an_ink_border_and_ink_text():
    text = rule_css(".seg input:checked + span", "@media print")  # focused or not
    assert text == {"color": "var(--ink)", "background": "none"}
    chosen = rule_css(CHOSEN_NOT_FOCUSED, "@media print")
    assert chosen["outline"] == "1.5px solid var(--ink)"
    # the print rules hold nothing else: closed rows stay closed on paper (see the comment)
    assert {s for c, s, _ in RULES_CSS if c == "@media print"} == {
        CHOSEN_NOT_FOCUSED,
        ".seg input:checked + span",
    }
    assert "stays closed" in REPORT_CSS


def test_only_the_chosen_side_is_marked_in_forced_colors_and_the_focus_ring_is_untouched():
    plain = rule_css(".seg span")
    assert "border" not in plain and plain["padding"] == "9px 16px"  # nothing on the other side
    marked = rule_css(CHOSEN_NOT_FOCUSED)
    assert marked["outline"] == "2px solid transparent" and marked["outline-offset"] == "-2px"
    focus = rule_css(".seg input:focus-visible + span")
    assert focus["outline"] == "3px solid var(--accent)" and focus["outline-offset"] == "2px"


def test_the_clean_lead_has_room_for_its_sentence_and_the_others_do_not():
    assert rule_css(".lead")["max-width"] == "22ch"
    assert rule_css(".lead.long")["max-width"] == "30ch"
    clean = sections(clean_report()).find("p", "lead")[0]
    assert clean.classes == ["lead", "long"]
    assert sections(bikeshop_report()).find("p", "lead")[0].classes == ["lead"]
    empty = sections(mini()).find("p", "lead")[0]
    assert empty.classes == ["lead", "long"]


# ---------------------------------------------------------------- fixes 2: counting words


def rest_summary(report) -> str:
    return sections(report).find("details", "more-rows")[0].find("summary")[0].text()


def test_the_rest_of_a_list_says_findings_when_its_tools_are_not_all_different():
    n = 10
    names = [f"t{i}" for i in range(n)]
    # the last two rows of R9 are for tools of one name: the rest holds one tool name twice
    same = [finding(f"t{i}", "m", "R9", "critical") for i in range(8)]
    same += [finding("t8", "m", "R9", "critical"), finding("t8", "n", "R9", "critical")]
    assert rest_summary(mini(*names, findings=same)) == "Show the other 2 findings"
    different = [finding(f"t{i}", "m", "R9", "critical") for i in range(10)]
    assert rest_summary(mini(*names, findings=different)) == "Show the other 2 tools"
    # a tool name that is in the first eight and again in the rest does not matter
    mixed = [finding(f"t{i % 8}", "m", "R9", "critical") for i in range(9)]
    assert rest_summary(mini(*names, findings=mixed)) == "Show the other tool"


def test_the_rest_of_a_list_says_findings_when_a_row_is_the_whole_surface():
    names = [f"t{i}" for i in range(4)]
    found = [finding(None, f"m{i}", "R5") for i in range(10)]
    assert rest_summary(mini(*names, findings=found)) == "Show the other 2 findings"
    found = [finding(f"t{i % 4}", "m", "R5") for i in range(8)] + [finding(None, "w", "R5", "info")]
    assert rest_summary(mini(*names, findings=found)) == "Show the other finding"


def test_r7_counts_findings_in_the_rest_even_when_its_tools_differ():
    names = [f"t{i}" for i in range(10)]
    found = [finding(f"t{i}", "m", "R7") for i in range(10)]
    assert rest_summary(mini(*names, findings=found)) == "Show the other 2 findings"


def test_a_rule_the_catalogue_does_not_hold_counts_findings_in_the_rest():
    names = [f"t{i}" for i in range(10)]
    found = [finding(f"t{i}", "m", "R99") for i in range(10)]
    assert rest_summary(mini(*names, findings=found)) == "Show the other 2 findings"


def test_a_single_whole_surface_finding_keeps_its_row_unless_the_rule_is_r1_r2_or_r3():
    for rule in ("R5", "R9", "R99"):
        root = view(sections(mini("a", findings=[finding(None, "odd thing seen", rule)])), "rule")
        [row] = root.find("tbody")[0].find("tr")
        assert row.find("td")[0].text() == "The whole surface"
        assert "Odd thing seen." in row.find("td")[2].text()
    for rule in ("R3", "R2"):
        root = view(sections(mini("a", findings=[finding(None, "odd thing seen", rule)])), "rule")
        assert not root.find("table")


def test_the_tool_names_sentence_says_different_when_names_repeat():
    def sentence(*names: str) -> str:
        return sections(mini(*names)).find("p", "sub")[1].text()

    assert sentence("a", "b", "c") == "The 3 tool names, in the order the server lists them."
    assert sentence("a") == "The tool name, as the server lists it."
    assert sentence("a", "b", "a") == (
        "The 2 tool names that look different here, in the order the server lists them."
    )
    assert sentence("a", "a") == "The 2 tool names look the same here."
    page = sections(mini("a", "b", "a"))
    assert [c.text() for c in page.find("div", "names")[0].find("code")] == ["a", "b"]


def test_the_sprite_has_no_size_of_its_own_so_a_page_without_our_css_leaves_no_gap():
    from vetlayer.html_report import SPRITE

    assert 'width="0" height="0"' in SPRITE
    page = report_sections(clean_report())
    assert re.search(
        r'<svg class="sprite" aria-hidden="true" focusable="false" width="0" height="0"', page
    )


# ---------------------------------------------------------------- fixes 2: only the goldens caught


def test_a_parameter_the_report_does_not_hold_does_not_say_no_description():
    held = span_report(0, 3, field="parameter", parameter="ghost", parameters=[parameter_of("x")])
    cell = sections(held).find("tbody")[0].find("td")[1]
    assert cell.text() == "ghost"
    assert [c.text() for c in cell.find("code")] == ["ghost"]
    assert "No description" not in sections(held).text()
    assert "No description" not in render.to_markdown(held)


def test_a_capped_description_shows_the_cut_mark_in_the_by_tool_list_too():
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[Tool(name="a", description="short one", input_schema={})],
    )
    report = build_report(surf, [finding("a", "m", "R5")])
    tool = report.tools[0].model_copy(update={"capped": ["description"]})
    report = report.model_copy(update={"tools": [tool]})
    [a] = view(sections(report), "tool").find("details", "tool")
    assert a.find("span", "served")[0].text() == "\u201cshort one\u2026\u201d"


def test_the_radios_stay_in_the_page_for_the_keyboard_and_a_screen_reader():
    radio = rule_css(".seg input")
    for key in ("display", "visibility"):
        assert key not in radio, key
    assert radio["position"] == "absolute" and radio["opacity"] == "0"


def test_the_hidden_label_class_is_not_hidden_from_a_screen_reader():
    vh = rule_css(".vh")
    assert vh["position"] == "absolute" and vh["clip"] == "rect(0 0 0 0)"
    for key in ("display", "visibility"):
        assert key not in vh, key
    for report in (bikeshop_report(), clean_report(), linear_report()):
        for node in page_of(report).walk():
            if "vh" in node.classes:
                chain = [node, *_up(node)]
                assert not any(n.attrs.get("aria-hidden") == "true" for n in chain)


def test_the_focus_outline_is_there_for_the_switch_and_for_show_the_other():
    base = rule_css(":focus-visible")
    assert base["outline"] == "3px solid var(--accent)"
    switch = rule_css(".seg input:focus-visible + span")
    assert switch["outline"] == "3px solid var(--accent)"
    for _, selector, body in RULES_CSS:
        if selector.startswith("@"):
            continue
        outline = declarations(body).get("outline", "")
        assert outline not in ("none", "0"), selector
        assert "outline-style" not in declarations(body) or "none" not in body, selector
    more = [s for _, s, _ in RULES_CSS if ".more-rows" in s]
    assert more and not [s for s in more if "focus" in s]  # it takes the global ring


def test_the_chevrons_are_hidden_from_a_screen_reader():
    for report in (bikeshop_report(), linear_report()):
        chevrons = [n for n in page_of(report).walk() if "chev" in n.classes]
        assert len(chevrons) > 5
        assert all(n.attrs.get("aria-hidden") == "true" for n in chevrons)


if __name__ == "__main__":
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for golden, make in GOLDENS.items():
        with open(GOLDEN_DIR / golden, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(to_html(make()))
        print(golden)
