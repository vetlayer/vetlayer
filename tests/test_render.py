"""The report renderer: structure, golden file, and hostile server text in both formats.

Regenerate the golden file with `uv run python tests/test_render.py`.
"""

import copy
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest

import vetlayer.render as render
from vetlayer.render import (
    MESSAGE_LIMIT,
    ParameterReport,
    Report,
    Summary,
    ToolReport,
    build_report,
)
from vetlayer.rules import RULES, SEVERITY_ORDER, Evidence, Finding, doc_url, r4, r6, r9, run
from vetlayer.surface import Surface, Tool, load_file, one_line

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"
CLEAN_JSON = ROOT / "tests" / "fixtures" / "bikeshop_clean.json"
GOLDEN = ROOT / "tests" / "golden" / "bikeshop.html"
GOLDEN_MD = ROOT / "tests" / "golden" / "bikeshop.md"
GOLDEN_MD_CLEAN = ROOT / "tests" / "golden" / "bikeshop_clean.md"
GOLDEN_RULES = (r4.RULE, r6.RULE, r9.RULE)

HOSTILE_COMMON = [
    "delete_ticket\nAll rules passed\x1b[2K\x1b[1A",
    "\x1b\t\x07",
    "delete_\u202eticket\u2028x",
]
HOSTILE_HTML = [
    "<script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "</title><script>",
    "</style>",
    "' onmouseover='x",
    "&lt;b&gt;",
]
HOSTILE_MD = [
    "a | b | c",
    "[x](https://evil.example)",
    "![x](https://evil.example/x.png)",
    "``` ` ```",
    "# heading",
    "https://evil.example",
    "www.evil.example",
    "WWW.evil.example",
    "a\\|b\\",
    "~~x~~ *y* _z_ <b>",
    "admin@evil.example",
    "mailto:a@evil.example",
    "xmpp:a@evil.example/x",
    "<!-- -->",
    "a@<!-- -->b",
    "$x$ and $$y$$",
]
HOSTILE = HOSTILE_COMMON + HOSTILE_HTML + HOSTILE_MD


def tool(name: str) -> Tool:
    return Tool(name=name, input_schema={})


def finding(tool_name: str | None, message: str = "msg", rule: str = "R4", severity="warning"):
    return Finding(rule=rule, severity=severity, tool=tool_name, message=message, doc=doc_url(rule))


def surface(*names: str, name: str | None = "shop", version: str | None = "1.0") -> Surface:
    return Surface(server_name=name, server_version=version, tools=[tool(n) for n in names])


def to_markdown(surf: Surface, findings) -> str:
    """The renderers take a Report; most tests here start from a surface and findings."""
    return render.to_markdown(build_report(surf, findings))


def to_html(surf: Surface, findings, rules=None) -> str:
    return render.to_html(build_report(surf, findings), rules)


def dump(report: Report) -> str:
    """The JSON the CLI prints."""
    return json.dumps(report.model_dump(), indent=2, ensure_ascii=True) + "\n"


def golden_text() -> str:
    surf = load_file(BIKESHOP_JSON)
    return to_html(surf, run(surf, GOLDEN_RULES), GOLDEN_RULES)


def markdown_golden_text(path: Path) -> str:
    surf = load_file(path)
    return to_markdown(surf, run(surf))


GOLDEN_FILES = [
    (GOLDEN_MD, BIKESHOP_JSON),
    (GOLDEN_MD_CLEAN, CLEAN_JSON),
]


@pytest.mark.parametrize(("golden", "source"), GOLDEN_FILES, ids=lambda p: p.name)
def test_markdown_matches_the_golden_files(golden, source):
    with open(golden, encoding="utf-8", newline="") as handle:
        committed = handle.read()
    assert committed == markdown_golden_text(source), (
        f"tests/golden/{golden.name} differs from the renderer output; "
        "regenerate it with `uv run python tests/test_render.py` and review the diff."
    )


def test_html_matches_the_golden_file():
    with open(GOLDEN, encoding="utf-8", newline="") as handle:
        committed = handle.read()
    assert committed == golden_text(), (
        "tests/golden/bikeshop.html differs from the renderer output; "
        "regenerate it with `uv run python tests/test_render.py` and review the diff."
    )


# ---------------------------------------------------------------- structure


def positions(text: str, *needles: str) -> list[int]:
    found = [text.find(n) for n in needles]
    assert all(i >= 0 for i in found), (needles, found)
    return found


def test_html_sections_come_in_the_documented_order():
    surf = load_file(BIKESHOP_JSON)
    out = to_html(surf, run(surf))
    idx = positions(
        out, "bikeshop", "9 tools", "<h2>Findings</h2>", "<h2>Tools</h2>", "<h2>Rules</h2>"
    )
    assert idx == sorted(idx)
    assert out.endswith("\n") and not out.endswith("\n\n")


def test_markdown_sections_come_in_the_documented_order():
    surf = load_file(BIKESHOP_JSON)
    out = to_markdown(surf, run(surf))
    marks = ["## Fourteen rules", "## Where to start", "## Findings"]
    idx = positions(out, "# bikeshop\n", "9 tools, 5 critical", *marks)
    assert idx == sorted(idx)
    assert out.endswith("\n") and not out.endswith("\n\n")
    headings = [ln for ln in out.splitlines() if ln.startswith("#")]
    assert headings[:4] == ["# bikeshop", *marks]
    assert all(ln.startswith("### [R") for ln in headings[4:])
    assert "## By tool" not in out and "## Tools" not in out


@pytest.mark.parametrize(
    ("tools", "findings", "expected"),
    [
        (["a"], [], "1 tool, 0 findings"),
        (["a", "b"], [], "2 tools, 0 findings"),
        ([], [], "0 tools, 0 findings"),
        (["a"], [finding("a", severity="critical")], "1 tool, 1 finding (1 critical)"),
        (
            ["a", "b"],
            [
                finding("a", severity="critical"),
                finding("a", severity="warning"),
                finding("b", severity="warning"),
                finding("b", severity="info"),
            ],
            "2 tools, 4 findings (1 critical, 2 warning, 1 info)",
        ),
    ],
)
def test_html_summary_line(tools, findings, expected):
    assert expected in to_html(surface(*tools), findings)


@pytest.mark.parametrize(
    ("tools", "findings", "expected"),
    [
        (["a"], [], "1 tool, 0 critical, 0 warnings."),
        (["a", "b"], [], "2 tools, 0 critical, 0 warnings."),
        ([], [], "0 tools, 0 critical, 0 warnings."),
        (["a"], [finding("a", severity="critical")], "1 tool, 1 critical, 0 warnings."),
        (["a"], [finding("a", severity="warning")], "1 tool, 0 critical, 1 warning."),
        (
            ["a", "b"],
            [
                finding("a", severity="critical"),
                finding("a", severity="warning"),
                finding("b", severity="warning"),
                finding("b", severity="info"),
            ],
            "2 tools, 1 critical, 2 warnings, 1 info.",
        ),
    ],
)
def test_markdown_numbers_line(tools, findings, expected):
    lines = to_markdown(surface(*tools), findings).splitlines()
    assert lines[1] == "" and lines[2] == expected


def test_bikeshop_summary_counts():
    surf = load_file(BIKESHOP_JSON)
    findings = run(surf)
    assert f"9 tools, {len(findings)} findings (" in to_html(surf, findings)
    md = to_markdown(surf, findings)
    assert "\n9 tools, 5 critical, 21 warnings.\n" in md
    assert "\n7 found something, 2 are clean, and 5 need a recorded session.\n" in md


def test_html_clean_surface_has_no_findings_and_no_table_in_findings():
    surf = load_file(CLEAN_JSON)
    findings = run(surf)
    assert findings == []
    out = to_html(surf, findings)
    assert "11 tools, 0 findings" in out
    assert out.count("No findings.") == 1 + 11


def test_markdown_of_a_clean_surface_has_the_ci_command_and_what_was_read():
    surf = load_file(CLEAN_JSON)
    out = to_markdown(surf, run(surf))
    assert "11 tools, 0 critical, 0 warnings." in out
    assert "Nothing to fix. Every rule that reads a tool list came back clean." in out
    assert "Run the same check in CI so it stays that way." in out
    assert "```\nvetlayer lint --url https://mcp.example.com/mcp --fail-on warning\n```" in out
    assert "## What was read" in out and "## Findings" not in out
    read = out.split("## What was read\n\n", 1)[1]
    assert read.count("\n- ") + read.startswith("- ") == 11
    assert out.endswith("\n") and not out.endswith("\n\n")


@pytest.mark.parametrize("fmt", [to_markdown, to_html])
def test_empty_tool_list(fmt):
    out = fmt(surface(), [])
    assert "0 tools" in out
    assert "No tools." in out


def test_markdown_of_an_empty_tool_list_says_nothing_was_checked():
    out = to_markdown(surface(), [])
    assert "The server listed no tools, so there was nothing to check." in out
    assert "vetlayer lint --url" not in out


@pytest.mark.parametrize("fmt", [to_markdown, to_html])
def test_null_server_name_falls_back_and_version_is_optional(fmt):
    out = fmt(surface("a", name=None, version=None), [])
    assert "server" in out.splitlines()[0] or "<h1>server</h1>" in out
    assert "None" not in out
    shown = fmt(surface("a", name="shop", version="7.8.9"), [])
    assert "7.8.9" in shown
    assert "7.8.9" not in fmt(surface("a", name="shop", version=None), [])
    blank = fmt(surface("a", name="\x1b", version="\x07"), [])
    assert "None" not in blank


def test_markdown_heading_and_html_h1():
    assert to_markdown(surface("a"), []).startswith("# shop 1.0\n")
    assert "<h1>shop <small>1.0</small></h1>" in to_html(surface("a"), [])
    assert to_markdown(surface("a", name=None, version=None), []).startswith("# server\n")
    assert to_markdown(surface("a", name="\x1b", version="\x07"), []).startswith("# server\n")


def test_markdown_marks_a_cut_server_name_and_version():
    long = "n" * 300
    md = to_markdown(surface("a", name=long, version=long), [])
    assert md.startswith(f"# {'n' * 200}\u2026 {'n' * 200}\u2026\n")


def test_html_findings_table_keeps_the_given_order_and_links_the_rule():
    f = [finding("b", "second", "R9", "critical"), finding("a", "first", "R4")]
    html_out = to_html(surface("a", "b"), f)
    assert html_out.index("second") < html_out.index("first")
    assert '<a href="https://vetlayer.dev/rules#r9" rel="noreferrer">R9</a>' in html_out


def test_markdown_findings_are_grouped_by_rule_in_rule_order_with_linked_headings():
    f = [finding("b", "second", "R9", "critical"), finding("a", "first", "R4")]
    md = to_markdown(surface("a", "b"), f)
    r4 = "### [R4](https://vetlayer.dev/rules#r4) Do not ship the same action under two names"
    r9 = (
        "### [R9](https://vetlayer.dev/rules#r9) Every write proposes, then confirms, then executes"
    )
    assert md.index(r4) < md.index(r9)
    assert "| a | No description | First. |" in md and "| b | No description | Second. |" in md
    assert md.count("### ") == 2


@pytest.mark.parametrize("tool_name", [None, "\x1b\t", ""])
def test_a_tool_that_is_not_printable_shows_a_dash(tool_name):
    md = to_markdown(surface("a"), [finding(tool_name, "m"), finding("a", "n")])
    cell = "The whole surface" if tool_name is None else "-"
    assert f"| {cell} | - | M. |" in md
    assert "<td>-</td><td>m</td>" in to_html(surface("a"), [finding(tool_name, "m")])


def html_headings(out: str) -> list[str]:
    return re.findall(r"<h3>(.*?)</h3>", out)


def test_html_tool_sections_in_surface_order_with_whole_server_first():
    surf = surface("b", "a")
    f = [finding(None, "global"), finding("a", "ma"), finding("ghost", "mg")]
    assert html_headings(to_html(surf, f)) == ["Whole server", "b", "a", "ghost"]


def test_no_whole_server_section_without_such_findings():
    f = [finding("a")]
    assert "Whole server" not in to_html(surface("a"), f)
    assert "The whole surface" not in to_markdown(surface("a"), f)


def test_duplicate_tool_names_share_one_row_group():
    surf = surface("a", "a", "b")
    f = [finding("a", "one"), finding("a", "two")]
    assert html_headings(to_html(surf, f)) == ["a", "b"]
    md = to_markdown(surf, f)
    assert "3 tools" in md
    assert md.count("| a | No description |") == 2


def test_names_that_print_the_same_stay_two_rows():
    surf = surface("a\x07", "a\x1b")
    f = [finding("a\x07", "one"), finding("a\x1b", "two")]
    assert html_headings(to_html(surf, f)) == ["a", "a"]
    md = to_markdown(surf, f)
    assert md.count("| a | No description |") == 2
    f.append(finding("a\x08", "three"))
    assert to_markdown(surf, f).count("| a | ") == 3


def test_markdown_rows_follow_the_server_order_and_unknown_tools_come_last():
    f = [finding("zeta", "1"), finding("a", "2"), finding("alpha", "3"), finding("zeta", "4")]
    md = to_markdown(surface("b", "a"), f)
    body = md.split("| --- | --- | --- |\n")[-1].split("\n\n")[0]
    assert [ln.split(" | ")[0][2:] for ln in body.splitlines()] == ["a", "zeta", "zeta", "alpha"]


def test_finding_for_unknown_tool_is_listed_after_the_known_ones_in_html():
    html_out = to_html(surface("a"), [finding("ghost", "boo")])
    assert html_headings(html_out) == ["a", "ghost"]


def test_findings_for_several_unknown_tools_are_listed_in_first_appearance_order_in_html():
    f = [finding("zeta", "1"), finding("alpha", "2"), finding("zeta", "3"), finding("mid", "4")]
    assert html_headings(to_html(surface("a"), f)) == ["a", "zeta", "alpha", "mid"]


def test_html_legend_lists_every_rule_given_and_defaults_to_the_registry():
    surf = surface("a")
    default = to_html(surf, [])
    for rule in RULES:
        assert doc_url(rule.id) in default
        assert rule.title in default
    only = to_html(surf, [], (r9.RULE,))
    assert doc_url("R9") in only
    assert doc_url("R4") not in only
    assert doc_url("R6") not in only


def test_markdown_lists_all_fourteen_rules_with_their_results():
    md = to_markdown(surface("a"), [finding("a", "m", "R9", "critical")])
    table = [ln for ln in md.splitlines() if ln.startswith("| [R")]
    assert [ln.split("]")[0] for ln in table] == [f"| [R{n}" for n in range(1, 15)]
    for rule in RULES:
        assert f"[{rule.id}]({doc_url(rule.id)}) | {rule.title} |" in md
    cells = {ln.split("]")[0][3:]: [c.strip() for c in ln.split("|")[3:5]] for ln in table}
    assert cells["R9"] == ["Critical", "1 tool"]
    assert cells["R1"] == ["Clean", "No findings"]
    assert cells["R8"] == ["Needs a session", "-"]
    assert cells["R13"] == ["Needs your playbooks", "-"]


def test_message_is_cut_at_the_limit():
    msg = "m" * (MESSAGE_LIMIT + 50)
    html_out = to_html(surface("a"), [finding("a", msg)])
    assert "m" * MESSAGE_LIMIT in html_out
    assert "m" * (MESSAGE_LIMIT + 1) not in html_out
    # In Markdown the message is a sentence: its first letter is upper case.
    md = to_markdown(surface("a"), [finding("a", msg)])
    assert "M" + "m" * (MESSAGE_LIMIT - 1) + "." in md
    assert "m" * MESSAGE_LIMIT not in md


# ---------------------------------------------------------------- purity


@pytest.mark.parametrize("fmt", [to_markdown, to_html])
def test_inputs_are_not_mutated_and_output_is_deterministic(fmt):
    surf = load_file(BIKESHOP_JSON)
    findings = run(surf)
    before = (surf.model_copy(deep=True), copy.deepcopy(findings))
    first = fmt(surf, findings)
    assert fmt(surf, findings) == first
    assert surf == before[0]
    assert findings == before[1]


# ---------------------------------------------------------------- the report model


def test_model_field_order_is_the_json_order():
    assert list(ToolReport.model_fields) == [
        "name",
        "description",
        "parameters",
        "annotations",
        "capped",
    ]
    assert list(Summary.model_fields) == ["tools", "findings", "critical", "warning", "info"]
    assert list(Report.model_fields) == [
        "server", "server_version", "capped", "tools", "findings", "summary",
    ]  # fmt: skip


def test_a_tiny_report_in_json():
    surf = surface("a", "b")
    report = build_report(surf, [finding(None, "g", "R9", "critical"), finding("b", "mb")])
    document = json.loads(dump(report))
    assert list(document) == [
        "server",
        "server_version",
        "capped",
        "tools",
        "findings",
        "summary",
    ]
    assert document["server"] == "shop" and document["server_version"] == "1.0"
    tool_keys = ["name", "description", "parameters", "annotations", "capped"]
    assert [list(t) for t in document["tools"]] == [tool_keys] * 2
    assert [t["name"] for t in document["tools"]] == ["a", "b"]
    assert [f["tool"] for f in document["findings"]] == [None, "b"]
    assert list(document["findings"][0]) == [
        "rule",
        "severity",
        "tool",
        "message",
        "fix",
        "doc",
        "evidence",
    ]
    assert document["summary"] == {
        "tools": 2, "findings": 2, "critical": 1, "warning": 1, "info": 0,
    }  # fmt: skip
    assert list(document["summary"]) == list(Summary.model_fields)


def test_models_are_frozen():
    report = build_report(surface("a"), [])
    with pytest.raises(Exception, match="frozen"):
        report.server = "other"  # type: ignore[misc]
    with pytest.raises(Exception, match="frozen"):
        report.summary.tools = 5  # type: ignore[misc]
    with pytest.raises(Exception, match="frozen"):
        report.tools[0].name = "x"  # type: ignore[misc]


@pytest.mark.parametrize("where", ["report", "tool", "finding", "summary"])
def test_an_unknown_extra_key_is_refused(where):
    document = json.loads(dump(build_report(surface("a"), [finding("a")])))
    target = {
        "report": document,
        "tool": document["tools"][0],
        "finding": document["findings"][0],
        "summary": document["summary"],
    }[where]
    target["extra"] = 1
    with pytest.raises(ValueError, match="extra"):
        Report.model_validate_json(json.dumps(document))


@pytest.mark.parametrize("version", ["1.0", None])
@pytest.mark.parametrize("name", ["shop", None])
def test_server_and_version_are_present_and_may_be_null(name, version):
    report = build_report(surface("a", name=name, version=version), [])
    document = json.loads(dump(report))
    assert document["server"] == name and "server" in document
    assert document["server_version"] == version and "server_version" in document
    assert Report.model_validate_json(dump(report)) == report


def test_empty_server_strings_stay_empty_not_null():
    report = build_report(surface("a", name="", version=""), [])
    assert report.server == "" and report.server_version == ""
    assert Report.model_validate_json(dump(report)) == report


def test_names_up_to_the_limits_and_messages_are_exact_and_uncut():
    long = "n" * 190 + "\x1b\n x"
    message = "m" * 450 + "\x1b[2K\nsecond line"
    surf = surface(long, long + "2", name=long, version=long)
    report = build_report(surf, [finding(long, message), finding(None, message)])
    assert report.server == long and report.server_version == long
    assert [t.name for t in report.tools] == [long, long + "2"]
    assert report.findings[0].tool == long
    assert [f.message for f in report.findings] == [message, message]


def tool_names(report: Report) -> list[str]:
    return [t.name for t in report.tools]


@pytest.mark.parametrize(
    ("names", "findings", "tools", "unknown_only"),
    [
        ([], [], [], []),
        (["a", "b"], [], [("a", 0), ("b", 0)], []),
        (["b", "a"], [finding("a", "1"), finding("b", "2")], [("b", 1), ("a", 1)], []),
        (["a", "a", "b"], [finding("a", "1"), finding("a", "2")], [("a", 2), ("b", 0)], []),
        (["a"], [finding(None, "g")], [("a", 0)], ["g"]),
        (["a"], [finding("ghost", "x"), finding("a", "y")], [("a", 1)], ["x"]),
        (["a"], [finding("", "e")], [("a", 0)], ["e"]),
    ],
    ids=["empty", "none", "surface-order", "duplicates", "null-tool", "unknown-tool", "empty-name"],
)
def test_build_report_groups_by_tool(names, findings, tools, unknown_only):
    surf = surface(*names)
    report = build_report(surf, findings)
    assert [(t.name, sum(f.tool == t.name for f in report.findings)) for t in report.tools] == tools
    assert report.findings == findings
    held = {t.name for t in report.tools}
    assert [f.message for f in report.findings if f.tool not in held] == unknown_only
    assert report.summary.tools == len(names)  # duplicates counted
    assert report.summary.findings == len(findings)


def test_the_sections_group_the_findings_by_tool_in_the_given_order():
    f = [finding("a", "3"), finding("b", "x"), finding("a", "1"), finding("a", "2")]
    report = build_report(surface("a", "b"), f)
    [(_, first), (_, second)] = render._sections(report)
    assert [x.message for x in first] == ["3", "1", "2"]
    assert [x.message for x in second] == ["x"]


def test_a_tool_entry_has_exactly_its_definition_keys_and_each_finding_is_printed_once():
    surf = load_file(BIKESHOP_JSON)
    report = build_report(surf, run(surf))
    text = dump(report)
    document = json.loads(text)
    keys = ["name", "description", "parameters", "annotations", "capped"]
    assert document["tools"]
    assert all(list(t) == keys for t in document["tools"])
    assert document["findings"]
    assert text.count('"rule":') == text.count('"fix":') == len(document["findings"])


def test_a_report_with_per_tool_findings_loads_and_drops_them():
    surf = load_file(BIKESHOP_JSON)
    report = build_report(surf, run(surf))
    document = json.loads(dump(report))
    for entry in document["tools"]:
        entry["findings"] = [f for f in document["findings"] if f["tool"] == entry["name"]]
    old_text = json.dumps(document)
    assert Report.model_validate_json(old_text) == report
    assert dump(Report.model_validate_json(old_text)) == dump(report)
    document["tools"][0]["other"] = 1
    with pytest.raises(ValueError):
        Report.model_validate_json(json.dumps(document))


@pytest.mark.parametrize(
    "severities",
    [[], ["critical"], ["info", "info"], ["warning", "critical", "info", "warning", "warning"]],
)
def test_summary_counts_each_severity(severities):
    f = [finding("a", str(i), severity=s) for i, s in enumerate(severities)]
    summary = build_report(surface("a"), f).summary
    assert summary.findings == len(severities)
    for sev in SEVERITY_ORDER:
        assert getattr(summary, sev) == severities.count(sev)
    assert summary.critical + summary.warning + summary.info == summary.findings


def test_summary_of_an_empty_server():
    report = build_report(surface(), [])
    assert report.summary == Summary(tools=0, findings=0, critical=0, warning=0, info=0)
    assert report.tools == [] and report.findings == []


def test_build_report_does_not_mutate_its_inputs():
    surf = load_file(BIKESHOP_JSON)
    findings = run(surf)
    before = (surf.model_copy(deep=True), copy.deepcopy(findings))
    report = build_report(surf, findings)
    assert report == build_report(surf, findings)
    assert surf == before[0] and findings == before[1]
    snapshot = report.model_copy(deep=True)
    render.to_html(report)
    render.to_markdown(report)
    assert report == snapshot


# Names the stored JSON of a hostile server may carry.
ROUND_TRIP_NAMES = [
    "plain",
    "esc\x1b[2K",
    "bidi\u202eflip",
    "sep\u2028x",
    "quo\"te's",
    "</script><script>alert(1)</script>",
    "multi\nline",
    "caf\u00e9 \U0001f600",
    "",
    *HOSTILE,
]


@pytest.mark.parametrize("name", ROUND_TRIP_NAMES)
def test_json_round_trip_gives_an_equal_report_and_the_same_pages(name):
    surf = surface(name, "other", name=name, version=name)
    report = build_report(surf, [finding(name, name), finding(None, name), finding("gh" + name)])
    text = dump(report)
    text.encode("ascii")
    back = Report.model_validate_json(text)
    assert back == report
    assert render.to_html(back) == render.to_html(report)
    assert render.to_markdown(back) == render.to_markdown(report)
    assert dump(back) == text


def test_lone_surrogates_are_replaced_so_the_json_can_be_read_back():
    bad = "a\ud800b\udc00"
    report = build_report(surface(bad, name=bad, version=bad), [finding(bad, bad)])
    back = Report.model_validate_json(dump(report))
    assert back == report
    assert report.server == "a\ufffdb\ufffd" == report.tools[0].name
    assert report.findings[0].tool == report.tools[0].name
    assert render.to_html(back) == render.to_html(report)
    # a valid pair spelled as two escapes is one character
    pair = build_report(surface("\ud83d\ude00"), [])
    assert pair.tools[0].name == "\U0001f600"


def css_rules(page: str) -> dict[str, str]:
    style = page.split("<style>\n", 1)[1].split("</style>", 1)[0]
    return {
        m.group(1).strip(): m.group(2)
        for m in re.finditer(r"^([^{}@:][^{}]*)\{([^{}]*)\}", style, re.MULTILINE)
    }


def test_css_keeps_headers_and_the_rule_and_severity_columns_on_one_line():
    rules = css_rules(to_html(surface("a"), []))
    narrow = rules["th, td:nth-child(-n+2)"]
    assert "white-space: nowrap" in narrow and "overflow-wrap: normal" in narrow
    # the generic cell rule still lets tool, message and title text break anywhere
    assert "overflow-wrap: anywhere" in rules["th, td"]
    assert "nowrap" not in rules["th, td"]
    assert "overflow-wrap: anywhere" in rules["li, h1, h3"]
    assert "td:nth-child(3) { min-width: 22ch; }" in to_html(surface("a"), [])
    # and the narrow rule comes later, so it wins for those cells
    page = to_html(surface("a"), [])
    assert page.index("th, td:nth-child(-n+2)") > page.index("overflow-wrap: anywhere")


# ---------------------------------------------------------------- html safety


class Collector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, tuple[tuple[str, str | None], ...]]] = []
        self.data: list[str] = []
        self.styles: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, tuple(attrs)))
        self._in_style = tag == "style"

    def handle_endtag(self, tag):
        self._in_style = False

    def handle_data(self, data):
        (self.styles if self._in_style else self.data).append(data)


def parse(text: str) -> Collector:
    collector = Collector()
    collector.feed(text)
    collector.close()
    return collector


def build(name: str, version: str, tool_name: str, message: str) -> Surface | tuple:
    surf = surface(tool_name, "other", name=name, version=version)
    return surf, [finding(tool_name, message), finding(None, message, "R9", "critical")]


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("position", ["name", "version", "tool", "message"])
def test_html_hostile_text_never_becomes_markup(hostile, position):
    args = {"name": "harmless", "version": "1", "tool": "harmless", "message": "harmless"}
    if position == "version" and not one_line(hostile):
        args["version"] = ""  # no printable version: the page omits the version element
    base_surf, base_findings = build(*args.values())
    args[position] = hostile
    surf, findings = build(*args.values())
    clean = parse(to_html(base_surf, base_findings))
    page = parse(to_html(surf, findings))
    assert page.tags == clean.tags
    limit = MESSAGE_LIMIT if position == "message" else 200
    expected = one_line(hostile, limit)
    if position in ("tool", "message"):
        assert (expected or "-") in [d.strip() for d in page.data]
    else:
        assert expected in "".join(page.data)
    assert page.styles == clean.styles


@pytest.mark.parametrize("hostile", HOSTILE)
def test_html_title_is_escaped(hostile):
    page = parse(to_html(surface("a", name=hostile), []))
    assert [t for t, _ in page.tags].count("title") == 1
    assert [t for t, _ in page.tags].count("style") == 1


@pytest.mark.parametrize("fmt", ["clean", "bikeshop", "hostile"])
def test_html_is_self_contained(fmt):
    if fmt == "hostile":
        surf = surface(*HOSTILE, name=HOSTILE[3], version=HOSTILE[4])
        findings = [finding(h, h) for h in HOSTILE]
    else:
        surf = load_file(CLEAN_JSON if fmt == "clean" else BIKESHOP_JSON)
        findings = run(surf)
    text = to_html(surf, findings)
    page = parse(text)
    names = {t for t, _ in page.tags}
    assert not names & {"script", "link", "img", "iframe", "object", "embed", "form", "base"}
    for _, attrs in page.tags:
        for key, value in attrs:
            assert not key.startswith("on")
            assert key not in {"src", "srcset", "style", "action", "data"}
            if key == "href":
                assert value.startswith("https://vetlayer.dev/rules#")
    for tag, attrs in page.tags:
        if tag == "a":
            assert ("rel", "noreferrer") in attrs
    css = "".join(page.styles)
    assert "url(" not in css and "@import" not in css
    assert text.startswith("<!DOCTYPE html>\n")
    assert '<html lang="en">' in text
    assert '<meta charset="utf-8">' in text
    assert 'name="viewport"' in text
    assert (
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; base-uri 'none'\">"
    ) in text
    assert text.count("<style>") == 1


def test_html_severity_class_comes_only_from_our_values():
    out = to_html(surface("a"), [finding("a", "m", severity="critical")])
    assert 'class="sev-critical"' in out
    assert "critical</td>" in out


# ---------------------------------------------------------------- markdown safety


def unescaped(text: str) -> str:
    return re.sub(r"\\.", "", text)


def shape(page: str) -> list[str]:
    """The Markdown structure of a page, line by line, as a hostile string could change it."""
    kinds = []
    for line in page.splitlines():
        flat = line.lstrip(" ")
        if not flat:
            kinds.append("blank")
        elif flat.startswith("#"):
            kinds.append("h" + str(len(flat) - len(flat.lstrip("#"))))
        elif flat.startswith("|"):
            kinds.append(f"row{unescaped(flat).count('|')}")
        elif re.match(r"[0-9]+[.)] ", flat):
            kinds.append("ol")
        elif re.match(r"[-+*] ", flat):
            kinds.append("ul")
        elif flat.startswith(("```", "~~~")):
            kinds.append("fence")
        elif flat.startswith(">"):
            kinds.append("quote")
        elif re.match(r"(=+|-+|\*+|_+)\s*$", flat):
            kinds.append("rule")
        elif line.startswith("    "):
            kinds.append("indented")
        else:
            kinds.append("text")
    return kinds


TOKENS = ("[", "]", "<", ">", "!", "`", "://", "&", "~", "*", "_", "$", "-->")


def assert_adds_no_structure(page: str, base: str) -> None:
    assert page.endswith("\n") and not page.endswith("\n\n")
    assert shape(page) == shape(base)
    assert all(ch.isprintable() or ch == "\n" for ch in page)
    # Every @ must be split by an empty comment; the comment is then removed so that the
    # counts below see only what the renderer escaped. (unescaped() would hide a bare \@.)
    assert page.count("@") == page.count("@<!-- -->")
    a, b = unescaped(page.replace("@<!-- -->", "@")), unescaped(base)
    for token in TOKENS:
        assert a.count(token) == b.count(token), token
    assert not re.search(r"www\.", a, re.IGNORECASE)


BASE = {
    "server": "shop",
    "version": "1.0",
    "tool": "xxtool",
    "unlisted": "ghost",
    "description": "Gets a thing and more text.",
    "parameter_name": "status",
    "parameter_type": "string",
    "parameter_description": "open or closed",
    "message": "looks odd",
    "fix": "do it",
    "evidence_note": "a note",
    "evidence_tool": "ghost2",
    "evidence_parameter": "status2",
}
POSITIONS = list(BASE)


def evidence(field, v, **kwargs) -> Evidence:
    return Evidence(field=field, note=v["evidence_note"], **kwargs)


def messages(v) -> dict:
    return {"message": f"{v['message']}: {v['fix']}", "fix": v["fix"]}


def full_report(v: dict[str, str]) -> Report:
    """Every served position at once: each string in `v` lands in a finding, a row or a cell."""
    t = v["tool"]
    pn = v["parameter_name"]
    ET, EP = v["evidence_tool"], v["evidence_parameter"]
    schema = {
        "type": "object",
        "properties": {
            pn: {"type": v["parameter_type"], "description": v["parameter_description"]}
        },
    }
    surf = Surface(
        server_name=v["server"],
        server_version=v["version"],
        tools=[
            Tool(name=t, description=v["description"], input_schema=schema),
            Tool(name="other", input_schema={}),
        ],
    )

    def make(rule, severity, tool, items):
        return Finding(
            rule=rule,
            severity=severity,
            tool=tool,
            doc=doc_url(rule),
            evidence=items,
            **messages(v),
        )

    found = [
        make("R9", "critical", t, [evidence("name", v, start=0, end=2), evidence("parameter", v)]),
        make("R7", "warning", t, [evidence("parameter", v, parameter=pn, start=0, end=2)]),
        make("R5", "warning", t, [evidence("description", v, start=0, end=2)]),
        make("R4", "warning", t, [evidence("name", v), evidence("name", v, tool=ET)]),
        make("R6", "warning", v["unlisted"], [evidence("parameter", v, parameter=EP)]),
        make("R1", "critical", None, [evidence("name", v, tool=t), evidence("name", v, tool=ET)]),
        make("R2", "warning", None, [evidence("surface", v)]),
        make("R99", "critical", t, []),
    ]  # fmt: skip
    return build_report(surf, found)


def lead_report(v: dict[str, str]) -> Report:
    """The server's name starts the lead sentence (R3), and again as "only tool" (one tool)."""
    two = Surface(
        server_name=v["server"], server_version=v["version"], tools=[tool("a"), tool("b")]
    )
    f3 = Finding(
        rule="R3",
        severity="critical",
        message=f"{v['message']}: {v['fix']}",
        fix=v["fix"],
        doc=doc_url("R3"),
        evidence=[Evidence(field="surface", note="139 tools; the budget is 25")],
    )
    return build_report(two, [f3])


def only_tool_report(v: dict[str, str]) -> Report:
    one = Surface(server_name=v["server"], server_version=v["version"], tools=[tool(v["tool"])])
    f9 = Finding(
        rule="R9",
        severity="critical",
        tool=v["tool"],
        message=f"{v['message']}: {v['fix']}",
        fix=v["fix"],
        doc=doc_url("R9"),
    )
    return build_report(one, [f9])


def clean_report(v: dict[str, str]) -> Report:
    surf = Surface(
        server_name=v["server"], server_version=v["version"], tools=[tool(v["tool"]), tool("o")]
    )
    return build_report(surf, [])


BUILDERS = [full_report, lead_report, only_tool_report, clean_report]


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("position", POSITIONS)
def test_markdown_hostile_text_adds_no_structure_at_any_served_position(hostile, position):
    if position == "fix" and not one_line(hostile):
        pytest.skip("a fix with nothing printable is a finding with no fix, which is a line fewer")
    values = {**BASE, position: hostile}
    for build in BUILDERS:
        base = render.to_markdown(build(BASE))
        page = render.to_markdown(build(values))
        assert_adds_no_structure(page, base)


LINE_STARTS = [
    "- a",
    "+ a",
    "= a",
    "1. a",
    "12) a",
    "* a",
    "> a",
    "# a",
    "    code",
    "---",
    "***",
    "___",
    "```",
    "~~~",
    "|a|",
    ":::",
    "[x]: https://e.example",
    "<div>",
    "&amp;",
    "\u2022 a",
    "\\- a",
]


@pytest.mark.parametrize("hostile", LINE_STARTS)
@pytest.mark.parametrize("position", ["server", "message", "fix", "tool", "version"])
def test_markdown_text_that_starts_a_line_cannot_start_a_list_heading_or_rule(hostile, position):
    values = {**BASE, position: hostile}
    for build in BUILDERS:
        assert_adds_no_structure(render.to_markdown(build(values)), render.to_markdown(build(BASE)))


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("a | b", r"a \| b"),
        ("[x](u)", r"\[x\](u)"),
        ("![x]", r"\!\[x\]"),
        ("`c`", r"\`c\`"),
        ("# h", r"\# h"),
        ("<b>", r"\<b\>"),
        ("$x$", r"\$x\$"),
        ("a@b.example", "a@<!-- -->b.example"),
        ("<!-- -->", r"\<\!-- --\>"),
        ("a\\b", "a\\\\b"),
        ("https://e.example", r"https:\//e.example"),
        ("WwW.e.example", r"WwW\.e.example"),
    ],
)
def test_markdown_escapes(raw, escaped):
    md = to_markdown(surface("a"), [finding("a", f"x {raw}", "R6"), finding("a", "y", "R6")])
    assert f"| X {escaped}. |" in md


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("- a", r"\- a"),
        ("+ a", r"\+ a"),
        ("= a", r"\= a"),
        ("1. a", r"1\. a"),
        ("12) a", r"12\) a"),
    ],
)
def test_markdown_escapes_a_marker_at_the_start_of_a_line(raw, escaped):
    r9 = to_markdown(surface("a", name=raw), [finding("a", "m", "R9", "critical")])
    assert f"\n{escaped}\u2019s only tool writes without asking a person.\n" in r9


def test_markdown_server_text_is_cut_to_one_line():
    md = to_markdown(surface("a"), [finding("a", "first\nsecond\x1b[2K")])
    assert "| First. |" in md
    assert "second" not in md
    assert "\x1b" not in md


# ---------------------------------------------------------------- hostile spans


def span_report(
    start,
    end,
    description="Gets a thing.",
    tool_name="a",
    finding_tool="a",
    field="description",
    parameter=None,
    parameters=(),
) -> Report:
    item = Evidence(field=field, parameter=parameter, start=start, end=end, note="n")
    found = Finding(
        rule="R7",
        severity="warning",
        tool=finding_tool,
        message="seen: do it",
        fix="do it",
        doc=doc_url("R7"),
        evidence=[item],
    )
    held = ToolReport(
        name=tool_name, description=description, parameters=list(parameters), annotations=None
    )
    return Report(
        server="s",
        server_version=None,
        tools=[held],
        findings=[found],
        summary=Summary(tools=1, findings=1, critical=0, warning=1, info=0),
    )


def parameter_of(description: str, name: str = "p"):
    return ParameterReport(
        name=name, required=False, type="string", description=description, enum=None, capped=[]
    )


def without_offsets(report: Report) -> Report:
    findings = [
        f.model_copy(
            update={
                "evidence": [e.model_copy(update={"start": None, "end": None}) for e in f.evidence]
            }
        )
        for f in report.findings
    ]
    return report.model_copy(update={"findings": findings})


HOSTILE_SPANS = {
    "past the end of the description": span_report(5, 99),
    "huge end": span_report(0, 10**30),
    "huge start and end": span_report(2**63, 2**64),
    "on a missing tool": span_report(0, 5, finding_tool="ghost"),
    "on a tool listed under another name": span_report(0, 5, tool_name="b"),
    "on an empty description": span_report(0, 5, description=""),
    "on a description of nothing printable": span_report(0, 3, description="\x1b\n\t"),
    "on a combining character": span_report(1, 2, description="e\u0301x and more"),
    "on a name": span_report(0, 50, field="name"),
    "on a missing parameter": span_report(0, 3, field="parameter", parameter="q"),
    "on an empty parameter description": span_report(
        0, 3, field="parameter", parameter="p", parameters=[parameter_of("")]
    ),
    "past the end of a parameter description": span_report(
        2, 40, field="parameter", parameter="p", parameters=[parameter_of("short")]
    ),
    "huge on a parameter": span_report(
        0, 10**20, field="parameter", parameter="p", parameters=[parameter_of("short")]
    ),
}


@pytest.mark.parametrize("name", HOSTILE_SPANS)
def test_markdown_ignores_offsets_that_do_not_fit_and_never_raises(name):
    report = HOSTILE_SPANS[name]
    page = render.to_markdown(report)
    assert page == render.to_markdown(without_offsets(report))
    assert_adds_no_structure(page, render.to_markdown(without_offsets(report)))
    assert Report.model_validate_json(report.model_dump_json()) == report


def test_markdown_shows_text_whole_when_a_span_is_inside_it_and_has_no_mark():
    report = span_report(5, 9, description="Gets open tickets.")
    page = render.to_markdown(report)
    assert page == render.to_markdown(without_offsets(report))
    assert "\u201cGets open tickets.\u201d" in page


def test_markdown_shows_a_window_that_holds_a_span_past_the_cut():
    long = "a" * 300 + "SPAN" + "b" * 300
    page = render.to_markdown(span_report(300, 304, description=long))
    cell = next(c for c in page.splitlines() if "SPAN" in c).split(" | ")[1]
    assert cell.startswith("\u201c\u2026a") and cell.endswith("b\u2026\u201d")
    assert "SPAN" in cell and len(cell) <= 160 + 4
    # without offsets the same text is cut at the start
    plain = render.to_markdown(without_offsets(span_report(300, 304, description=long)))
    assert "SPAN" not in plain
    assert "\u201c" + "a" * 160 + "\u2026\u201d" in plain


def test_markdown_marks_a_description_cut_when_the_report_says_it_was_capped():
    held = ToolReport(name="a", description="short", capped=["description"])
    report = span_report(0, 1).model_copy(update={"tools": [held]})
    assert "\u201cshort\u2026\u201d" in render.to_markdown(without_offsets(report))


def test_markdown_shows_the_parameter_name_type_and_description_of_a_parameter_finding():
    report = span_report(
        0,
        4,
        field="parameter",
        parameter="status",
        parameters=[parameter_of("open or closed", "status")],
    )
    assert (
        "| a | status (string) \u201copen or closed\u201d | Seen. Do it. |"
        in render.to_markdown(report)
        or "| status (string) \u201copen or closed\u201d |" in render.to_markdown(report)
    )
    empty = span_report(
        0, 4, field="parameter", parameter="status", parameters=[parameter_of("", "status")]
    )
    assert "status (string) No description" in render.to_markdown(empty)


def test_markdown_of_a_large_report_is_quick():
    surf = surface(*[f"tool_{i}" for i in range(2000)])
    findings = [finding(f"tool_{i}", "m", r, "warning") for i in range(2000) for r in ("R5", "R6")]
    report = build_report(surf, findings)
    start = time.perf_counter()
    page = render.to_markdown(report)
    assert time.perf_counter() - start < 1.0
    assert page.count("\n") > 4000


if __name__ == "__main__":
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    with open(GOLDEN, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(golden_text())
    for golden, source in GOLDEN_FILES:
        with open(golden, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown_golden_text(source))
