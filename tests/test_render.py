"""The report model and the Markdown renderer: structure, golden files, hostile server text.

Regenerate the Markdown golden files with `uv run python tests/test_render.py`; the HTML pages are
in tests/test_html_report.py.
"""

import copy
import json
import re
import time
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
from vetlayer.report_json import report_json
from vetlayer.rules import RULES, SEVERITY_ORDER, Evidence, Finding, doc_url, run
from vetlayer.surface import Surface, Tool, load_file, one_line

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"
CLEAN_JSON = ROOT / "tests" / "fixtures" / "bikeshop_clean.json"
GOLDEN_MD = ROOT / "tests" / "golden" / "bikeshop.md"
GOLDEN_MD_CLEAN = ROOT / "tests" / "golden" / "bikeshop_clean.md"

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


def to_html(surf: Surface, findings) -> str:
    return render.to_html(build_report(surf, findings))


def dump(report: Report) -> str:
    """The JSON the CLI prints."""
    return report_json(report)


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


# ---------------------------------------------------------------- structure


def positions(text: str, *needles: str) -> list[int]:
    found = [text.find(n) for n in needles]
    assert all(i >= 0 for i in found), (needles, found)
    return found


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
    md = to_markdown(surf, findings)
    assert "\n9 tools, 5 critical, 21 warnings.\n" in md
    assert "\n7 found something, 2 are clean, and 5 need a recorded session.\n" in md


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
    assert "server" in out.splitlines()[0] or ">server</h1>" in out
    assert "None" not in out
    shown = fmt(surface("a", name="shop", version="7.8.9"), [])
    assert "7.8.9" in shown
    assert "7.8.9" not in fmt(surface("a", name="shop", version=None), [])
    blank = fmt(surface("a", name="\x1b", version="\x07"), [])
    assert "None" not in blank


def test_markdown_heading():
    assert to_markdown(surface("a"), []).startswith("# shop 1.0\n")
    assert to_markdown(surface("a", name=None, version=None), []).startswith("# server\n")
    assert to_markdown(surface("a", name="\x1b", version="\x07"), []).startswith("# server\n")


def test_markdown_marks_a_cut_server_name_and_version():
    long = "n" * 300
    md = to_markdown(surface("a", name=long, version=long), [])
    assert md.startswith(f"# {'n' * 200}\u2026 {'n' * 200}\u2026\n")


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
    if tool_name is not None:
        assert '<code class="tn">-</code>' in to_html(surface("a"), [finding(tool_name, "m")])


def test_no_whole_server_section_without_such_findings():
    f = [finding("a")]
    assert "The whole surface" not in to_markdown(surface("a"), f)


def test_duplicate_tool_names_share_one_row_group():
    surf = surface("a", "a", "b")
    f = [finding("a", "one"), finding("a", "two")]
    md = to_markdown(surf, f)
    assert "3 tools" in md
    assert md.count("| a | No description |") == 2


def test_names_that_print_the_same_stay_two_rows():
    surf = surface("a\x07", "a\x1b")
    f = [finding("a\x07", "one"), finding("a\x1b", "two")]
    md = to_markdown(surf, f)
    assert md.count("| a | No description |") == 2
    f.append(finding("a\x08", "three"))
    assert to_markdown(surf, f).count("| a | ") == 3


def test_markdown_rows_follow_the_server_order_and_unknown_tools_come_last():
    f = [finding("zeta", "1"), finding("a", "2"), finding("alpha", "3"), finding("zeta", "4")]
    md = to_markdown(surface("b", "a"), f)
    body = md.split("| --- | --- | --- |\n")[-1].split("\n\n")[0]
    assert [ln.split(" | ")[0][2:] for ln in body.splitlines()] == ["a", "zeta", "zeta", "alpha"]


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
    assert "M" + "m" * (MESSAGE_LIMIT - 1) + "." in html_out
    assert "m" * MESSAGE_LIMIT not in html_out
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
        "server", "server_version", "capped", "tools", "findings", "summary", "recordings",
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
    assert f"\n{escaped}\u2019s only tool looks like a write with no confirmation step.\n" in r9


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


def three_kinds_of_empty_description() -> Report:
    tools = [
        ToolReport(name="cut", description="", capped=["description"]),
        ToolReport(name="bare"),
        ToolReport(name="full", description="Has one."),
    ]
    found = [finding(n, "m", "R5") for n in ("cut", "bare", "full")]
    base = build_report(surface("cut", "bare", "full"), found)
    return base.model_copy(update={"tools": tools})


def test_an_empty_description_that_was_cut_shows_the_cut_mark_in_both_formats():
    report = three_kinds_of_empty_description()
    md = render.to_markdown(report)
    assert "| cut | \u201c\u2026\u201d |" in md
    assert "| bare | No description |" in md
    page = render.to_html(report)
    assert "\u201c\u2026\u201d" in page and "No description" in page


def test_a_report_with_no_definition_anywhere_shows_a_dash_in_both_formats():
    fresh = build_report(surface("a", "b"), [finding("a", "m", "R5")])
    stored = fresh.model_copy(
        update={"tools": [ToolReport.model_validate({"name": n}) for n in "ab"]}
    )
    assert "| a | - | M. |" in render.to_markdown(stored)
    assert "No description" not in render.to_markdown(stored)
    assert "No description" not in render.to_html(stored)
    assert "| a | No description | M. |" in render.to_markdown(fresh)


def test_a_name_with_nothing_printable_in_what_was_read_cannot_start_a_list():
    report = build_report(surface("\x1b\t", "ok"), [])
    read = render.to_markdown(report).split("## What was read\n\n", 1)[1].split("\n\n", 1)[1]
    assert read == "- \\-\n- ok\n"
    capped = ToolReport(name="\x1b", capped=["name"])
    report = report.model_copy(update={"tools": [capped]})
    assert render.to_markdown(report).endswith("- \\-\n")


@pytest.mark.parametrize("fmt", [render.to_markdown, render.to_html])
def test_a_stored_report_with_huge_numbers_still_renders(fmt):
    huge_id = "R" + "9" * 5000
    base = build_report(surface("a", "b"), [finding("a", "m", huge_id)])
    data = base.model_dump()
    data["summary"]["tools"] = 10**5000
    data["summary"]["info"] = -(10**5000)
    page = fmt(Report.model_validate(data))
    assert "tools" in page
    assert render.to_markdown(base) and render.to_html(base)


# ---------------------------------------------------------------- fixes 1, section E


def two_r6(fix_a: str, fix_b: str, server="shop", tool_a="a") -> Report:
    """Two R6 findings with different fixes, so each row carries its own fix."""
    surf = surface(tool_a, "b", name=server)
    found = [
        Finding(
            rule="R6",
            severity="warning",
            tool=name,
            message=f"seen {name}: {fix}",
            fix=fix,
            doc=doc_url("R6"),
        )
        for name, fix in ((tool_a, fix_a), ("b", fix_b))
    ]
    return build_report(surf, found)


@pytest.mark.parametrize("hostile", HOSTILE)
def test_markdown_escapes_the_fix_printed_on_each_row(hostile):
    base = render.to_markdown(two_r6("cut one", "cut two"))
    page = render.to_markdown(two_r6(hostile + " one", hostile + " two"))
    assert_adds_no_structure(page, base)
    assert_adds_no_structure(render.to_markdown(two_r6(hostile + " x", "plain")), base)


def test_markdown_prints_the_fix_of_each_row_after_what_was_seen():
    page = render.to_markdown(two_r6("cut one", "cut two"))
    assert "| a | No description | Seen a. Cut one. |" in page
    assert "| b | No description | Seen b. Cut two. |" in page
    assert "\nFix: " not in page


def test_markdown_what_was_read_cannot_nest_a_list_or_a_heading():
    names = ["- a", "+ a", "1. a", "12) a", "= a", "# a", "> a", "* a", "\\- a", "-"]
    page = render.to_markdown(build_report(surface(*names), []))
    read = page.split("## What was read\n\n", 1)[1].split("\n\n", 1)[1].splitlines()
    assert len(read) == len(names)
    for line in read:
        assert line.startswith("- ")
        body = line[2:]
        assert not re.match(r"([-+*=>#]|[0-9]+[.)])(\s|$)", body), line
    assert read[0] == "- \\- a" and read[2] == "- 1\\. a"


def test_a_cut_name_shows_the_cut_mark_in_what_was_read_and_in_the_lead_in_both_formats():
    report = build_report(surface("cut", "ok", name="Acme"), [])
    report = report.model_copy(
        update={
            "tools": [ToolReport(name="cut", capped=["name"]), ToolReport(name="ok")],
            "capped": ["server"],
        }
    )
    assert "\n- cut\u2026\n- ok\n" in render.to_markdown(report)
    assert "<code>cut\u2026</code><code>ok</code>" in render.to_html(report)
    nine = build_report(surface("a", name="Acme"), [finding("a", "m", "R9", "critical")])
    nine = nine.model_copy(update={"capped": ["server"]})
    lead = "Acme\u2026\u2019s only tool looks like a write with no confirmation step."
    assert lead in render.to_markdown(nine)
    assert lead in render.to_html(nine)


def test_a_cut_parameter_name_and_type_show_the_cut_mark_in_both_formats():
    param = ParameterReport(
        name="status",
        required=False,
        type="string",
        description="open",
        enum=None,
        capped=["name", "type"],
    )
    report = span_report(0, 4, field="parameter", parameter="status", parameters=[param])
    assert "status\u2026 (string\u2026) \u201copen\u201d" in render.to_markdown(report)
    assert "<code>status\u2026</code> (string\u2026)" in render.to_html(report)


def long_named_report() -> Report:
    """A report stored before names were cut: no `capped`, yet the names are long."""
    base = build_report(surface("a", name="Acme"), [])
    tool_ = ToolReport(name="t" * 300)
    return base.model_copy(
        update={"server": "n" * 300, "server_version": "v" * 300, "tools": [tool_]}
    )


def test_a_name_longer_than_the_limit_in_an_older_report_gets_the_cut_mark_in_both_formats():
    report = long_named_report()
    md = render.to_markdown(report)
    assert md.startswith(f"# {'n' * 200}\u2026 {'v' * 200}\u2026\n")
    assert f"\n- {'t' * 200}\u2026\n" in md
    page = render.to_html(report)
    assert f'<h1 class="h1 sm">{"n" * 200}\u2026</h1>' in page
    assert f"<code>{'t' * 200}\u2026</code>" in page
    assert f"Server version {'v' * 200}\u2026." in page
    exact = report.model_copy(update={"server": "n" * 200})
    assert f"# {'n' * 200} " in render.to_markdown(exact)


def test_the_lead_names_a_long_server_with_the_cut_mark_too():
    base = build_report(surface("a", name="n" * 300), [finding("a", "m", "R9", "critical")])
    lead = f"{'n' * 200}\u2026\u2019s only tool looks like a write with no confirmation step."
    assert lead in render.to_markdown(base) and lead in render.to_html(base)


def test_markdown_what_was_read_says_it_as_the_page_does():
    from vetlayer.html_report import report_sections

    for names, sentence in [
        (("a", "b"), "The 2 tool names, in the order the server lists them."),
        (("a",), "The tool name, as the server lists it."),
        (("a", "a"), "The 2 tool names look the same here."),
    ]:
        report = build_report(surface(*names), [])
        md = render.to_markdown(report)
        assert f"## What was read\n\n{sentence}\n\n- " in md
        assert sentence in report_sections(report)
    # the same list of distinct names in both formats
    report = build_report(surface("a", "a", "b"), [])
    read = render.to_markdown(report).split("## What was read\n\n", 1)[1]
    assert read.splitlines()[-2:] == ["- a", "- b"]
    assert "The 2 tool names that look different here" in read


if __name__ == "__main__":
    GOLDEN_MD.parent.mkdir(parents=True, exist_ok=True)
    for golden, source in GOLDEN_FILES:
        with open(golden, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown_golden_text(source))
