"""The facts of a report, worked out once: catalog, results, counts, steps and wording."""

import html
import json
import re
import time
from pathlib import Path

import pytest
from recorded_fixtures import surface_fixtures

from vetlayer import summary
from vetlayer.render import (
    ParameterReport,
    Report,
    ToolReport,
    build_report,
    to_html,
    to_markdown,
)
from vetlayer.rules import NOT_RUN, RULES, Evidence, Finding, doc_url, r5, run
from vetlayer.summary import ALL_WORDING, summarize
from vetlayer.surface import Surface, Tool, load_file

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP = ROOT / "tests" / "fixtures" / "bikeshop.json"
LINEAR = ROOT / "docs" / "examples" / "mcp.linear.app" / "report.json"

R5_THIN = "description is thin (only 2 of the 20 words wanted; nothing saying when to use it)"
NO_WHEN = "2 words, no when-to-use word"


def ev(note: str, field="description", tool=None) -> Evidence:
    return Evidence(field=field, note=note, tool=tool)


def fnd(rule, severity, tool, seen="seen", fix="do it", evidence=None) -> Finding:
    message = f"{seen}: {fix}" if fix else seen
    return Finding(
        rule=rule,
        severity=severity,
        tool=tool,
        message=message,
        fix=fix,
        doc=doc_url(rule),
        evidence=[] if evidence is None else evidence,
    )


def rep(names: list[str], findings: list[Finding], server: str | None = "shop") -> Report:
    tools = [Tool(name=n, input_schema={}) for n in names]
    return build_report(Surface(server_name=server, server_version="1", tools=tools), findings)


def names(n: int) -> list[str]:
    return [f"t{i}" for i in range(n)]


def many(rule: str, severity: str, count: int, **kwargs) -> list[Finding]:
    return [fnd(rule, severity, f"t{i}", **kwargs) for i in range(count)]


def bikeshop() -> Report:
    surf = load_file(BIKESHOP)
    return build_report(surf, run(surf))


def by_id(result, rule_id: str):
    return next(r for g in result.groups for r in g.rules if r.id == rule_id)


def section(result, rule_id: str):
    return next(s for s in result.sections if s.id == rule_id)


def step_of(result, rule_id: str):
    return next(s for s in result.ranked if s.rule_id == rule_id)


# ---------------------------------------------------------------- the catalog


def test_the_catalog_is_fourteen_rules_in_four_groups_in_order():
    result = summarize(rep([], []))
    assert [g.title for g in result.groups] == [
        "The surface",
        "Each tool",
        "Writes and safety",
        "Workflows and results",
    ]
    assert [[r.id for r in g.rules] for g in result.groups] == [
        ["R1", "R2", "R3", "R4"],
        ["R5", "R6", "R7", "R8"],
        ["R9", "R10", "R11", "R12"],
        ["R13", "R14"],
    ]


def test_titles_come_from_the_lists_of_rules_the_tool_runs_and_does_not_run():
    result = summarize(rep([], []))
    for rule in (*RULES, *NOT_RUN):
        assert by_id(result, rule.id).title == rule.title


def test_the_titles_of_the_five_rules_that_are_not_run():
    result = summarize(rep([], []))
    assert {r: by_id(result, r).title for r in ("R8", "R10", "R12", "R13", "R14")} == {
        "R8": "Errors are instructions",
        "R10": "The agent can never do more than the person behind it",
        "R12": "Cap tool calls per session",
        "R13": "A playbook ships only if the plain-text version works",
        "R14": "Bound every result",
    }


# ---------------------------------------------------------------- results


def test_a_rule_without_findings_is_clean_when_registered_and_needs_a_session_when_not():
    result = summarize(rep(["a"], []))
    for rule_id in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"):
        r = by_id(result, rule_id)
        assert (r.result, r.result_word, r.where) == ("clean", "Clean", None), rule_id
    for rule_id in ("R8", "R10", "R12", "R14"):
        r = by_id(result, rule_id)
        assert (r.result, r.result_word, r.where) == ("needs", "Needs a session", None), rule_id
    r13 = by_id(result, "R13")
    assert (r13.result, r13.result_word) == ("needs", "Needs your playbooks")


def test_the_result_is_the_worst_severity_among_the_findings():
    found = [
        fnd("R5", "info", "a"),
        fnd("R5", "warning", "b"),
        fnd("R6", "info", "a"),
        fnd("R7", "critical", "a"),
        fnd("R7", "warning", "b"),
    ]
    result = summarize(rep(["a", "b"], found))
    assert by_id(result, "R5").result == "warning"
    assert by_id(result, "R5").result_word == "Warning"
    assert by_id(result, "R6").result == "info"
    assert by_id(result, "R6").result_word == "Info"
    assert by_id(result, "R7").result == "critical"
    assert by_id(result, "R7").result_word == "Critical"


def test_a_finding_for_a_rule_that_needs_a_session_gives_that_rule_a_result():
    result = summarize(rep(["a"], [fnd("R8", "warning", "a", seen="an error says nothing")]))
    assert by_id(result, "R8").result == "warning"
    assert by_id(result, "R8").where == "1 tool"


def test_a_finding_for_a_rule_outside_the_catalog_has_no_tile_and_is_not_lost():
    result = summarize(rep(["a"], [fnd("R99", "warning", "a", seen="odd thing")]))
    assert all(r.id != "R99" for g in result.groups for r in g.rules)
    assert sum(len(g.rules) for g in result.groups) == 14
    [only] = result.sections
    assert (only.id, only.title, only.result, only.where) == ("R99", "R99", "warning", "1 tool")
    assert only.sentence == "Odd thing."
    assert only.served
    assert result.sentence == "9 are clean, and 5 need a recorded session."


# ---------------------------------------------------------------- the numbers and the sentence


@pytest.mark.parametrize(
    ("counts", "line"),
    [
        ((9, 5, 21, 0), "9 tools, 5 critical, 21 warnings."),
        ((1, 1, 1, 0), "1 tool, 1 critical, 1 warning."),
        ((0, 0, 0, 0), "0 tools, 0 critical, 0 warnings."),
        ((4, 0, 2, 1), "4 tools, 0 critical, 2 warnings, 1 info."),
        ((4, 1, 0, 26), "4 tools, 1 critical, 0 warnings, 26 info."),
    ],
)
def test_the_numbers_line(counts, line):
    tools, crit, warn, info = counts
    found = many("R5", "critical", crit) + many("R6", "warning", warn) + many("R7", "info", info)
    result = summarize(rep(names(max(tools, 1))[:tools], found))
    assert result.numbers_line == line
    assert (result.numbers.critical, result.numbers.warnings, result.numbers.info) == (
        crit,
        warn,
        info,
    )


def test_the_sentence_of_the_bike_shop():
    result = summarize(bikeshop())
    assert result.sentence == "7 found something, 2 are clean, and 5 need a recorded session."


@pytest.mark.parametrize(
    ("rules", "sentence"),
    [
        # nothing found: 9 clean, 5 need
        ([], "9 are clean, and 5 need a recorded session."),
        # one clean, one found: singular forms
        (
            ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9"],
            "8 found something, 1 is clean, and 5 need a recorded session.",
        ),
        (
            ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11", "R8", "R10", "R12", "R13"],
            "13 found something, and 1 needs a recorded session.",
        ),
        (
            [
                "R1",
                "R2",
                "R3",
                "R4",
                "R5",
                "R6",
                "R7",
                "R9",
                "R11",
                "R8",
                "R10",
                "R12",
                "R13",
                "R14",
            ],
            "14 found something.",
        ),
        (
            ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"],
            "9 found something, and 5 need a recorded session.",
        ),
        (
            ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R8", "R10", "R12", "R13", "R14"],
            "13 found something, and 1 is clean.",
        ),
    ],
)
def test_the_sentence_drops_zero_parts_and_uses_singulars(rules, sentence):
    result = summarize(rep(["a"], [fnd(r, "warning", None) for r in rules]))
    assert result.sentence == sentence


# ---------------------------------------------------------------- counting and where


def test_where_for_the_bike_shop():
    result = summarize(bikeshop())
    assert by_id(result, "R1").where == "The whole surface"
    assert by_id(result, "R4").where == "1 pair"
    assert by_id(result, "R5").where == "9 tools"
    assert by_id(result, "R6").where == "4 tools"
    assert by_id(result, "R7").where == "3 tools"
    assert by_id(result, "R9").where == "4 tools"
    assert by_id(result, "R11").where == "4 tools"
    assert by_id(result, "R2").where is None
    assert result.clean_line == "R2 and R3 ran and found nothing."


@pytest.mark.parametrize(
    ("ids", "line"),
    [
        (["R1", "R2", "R7"], "R1, R2 and R7 ran and found nothing."),
        (["R2"], "R2 ran and found nothing."),
    ],
)
def test_the_clean_line(ids, line):
    every = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"]
    found = [fnd(r, "warning", "a") for r in every if r not in ids]
    assert summarize(rep(["a"], found)).clean_line == line


def test_no_clean_line_when_every_registered_rule_found_something():
    every = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"]
    assert summarize(rep(["a"], [fnd(r, "warning", "a") for r in every])).clean_line is None


def test_r5_r9_and_r11_count_findings_and_other_rules_count_distinct_tool_names():
    tools = ["a", "a", "b"]
    found = [
        fnd("R5", "warning", "a"),
        fnd("R5", "warning", "a"),
        fnd("R6", "warning", "a"),
        fnd("R6", "warning", "a"),
        fnd("R6", "warning", "b"),
        fnd("R9", "critical", "a"),
        fnd("R9", "critical", "a"),
        fnd("R11", "warning", "a"),
        fnd("R11", "warning", "a"),
        fnd("R7", "warning", "ghost"),
        fnd("R7", "warning", "ghost"),
    ]
    result = summarize(rep(tools, found))
    assert by_id(result, "R5").where == "2 tools"
    assert by_id(result, "R6").where == "2 tools"
    assert by_id(result, "R9").where == "2 tools"
    assert by_id(result, "R11").where == "2 tools"
    assert by_id(result, "R7").where == "1 tool"


def test_info_is_counted_apart():
    found = (
        many("R5", "warning", 62)
        + [fnd("R5", "info", f"i{i}") for i in range(26)]
        + [fnd("R6", "info", "x"), fnd("R6", "info", "y")]
        + [fnd("R7", "warning", "x"), fnd("R7", "info", "y")]
    )
    result = summarize(rep(names(3), found))
    assert by_id(result, "R5").where == "62 tools, 26 info"
    assert by_id(result, "R6").where == "2 tools"
    assert by_id(result, "R7").where == "1 tool, 1 info"


def test_r4_counts_the_tools_the_pairs_touch():
    def pair(a, b):
        return fnd("R4", "warning", a, evidence=[ev("same", "name"), ev("same", "name", b)])

    one = summarize(rep(["a", "b"], [pair("a", "b")]))
    assert by_id(one, "R4").where == "1 pair"
    three = summarize(rep(["a", "b", "c"], [pair("a", "b"), pair("a", "c")]))
    assert by_id(three, "R4").where == "3 tools"
    same_name = summarize(rep(["a", "a"], [pair("a", "a"), pair("a", "a")]))
    assert by_id(same_name, "R4").where == "2 tools"
    assert step_of(same_name, "R4").chip == "R4, 2 tools"
    assert step_of(one, "R4").chip == "R4, 1 pair"


def test_a_rule_whose_findings_name_no_tool_is_the_whole_surface_and_touches_none():
    found = [fnd("R2", "warning", None, evidence=[ev("8 read tools and 2 write tools")])]
    result = summarize(rep(["a"], found))
    assert by_id(result, "R2").where == "The whole surface"
    assert step_of(result, "R2").chip == "R2, whole surface"


# ---------------------------------------------------------------- evidence facts


def r1_finding(k: int) -> Finding:
    return fnd(
        "R1", "critical", None, evidence=[ev("named like", "name", f"t{i}") for i in range(k)]
    )


def r2_finding(note: str | None) -> Finding:
    return fnd("R2", "warning", None, evidence=[] if note is None else [ev(note, "surface")])


def r3_finding(note: str | None) -> Finding:
    return fnd("R3", "critical", None, evidence=[] if note is None else [ev(note, "surface")])


def test_r1_counts_its_name_evidence_items():
    result = summarize(rep(names(5), [r1_finding(4)]))
    step = step_of(result, "R1")
    assert (
        step.sentence == "4 of the 5 names are a verb and a noun in the shape of a REST endpoint."
    )
    assert section(result, "R1").sentence == (
        "4 of the 5 tool names are a verb and a noun in the shape of a REST endpoint."
    )


def test_r2_reads_its_counts_from_the_note():
    result = summarize(
        rep(names(11), [r2_finding("8 read tools and 2 write tools")]), server="shop"
    )
    assert (
        step_of(result, "R2").heading
        == "Fold the tools that look like reads into fewer, broader ones"
    )
    assert step_of(result, "R2").sentence == (
        "8 tools look like reads and 2 look like writes. Reads can be few and broad."
    )
    assert section(result, "R2").sentence == "8 tools look like reads and 2 look like writes."
    assert result.lead == "shop has eight tools that look like reads and two that look like writes."
    one = summarize(rep(names(11), [r2_finding("12 read tools and 1 write tool")]), server="shop")
    assert step_of(one, "R2").sentence == (
        "12 tools look like reads and 1 looks like a write. Reads can be few and broad."
    )
    assert section(one, "R2").sentence == "12 tools look like reads and 1 looks like a write."
    assert one.lead == "shop has 12 tools that look like reads and one that looks like a write."


def test_r3_reads_n_and_the_limit_from_the_note():
    result = summarize(rep(names(3), [r3_finding("139 tools; the budget is 25")]), server="shop")
    assert step_of(result, "R3").heading == "Cut the always-on surface"
    expected = "139 tools, over the budget of 25."
    assert step_of(result, "R3").sentence == expected
    assert section(result, "R3").sentence == expected
    assert result.lead == "shop lists 139 tools, over the budget of 25."
    assert summarize(
        rep(names(3), [r3_finding("9 tools; the budget is 5")]), server="shop"
    ).lead == ("shop lists nine tools, over the budget of 5.")


# ---------------------------------------------------------------- fallbacks


@pytest.mark.parametrize(
    "finding",
    [
        r2_finding(None),
        r2_finding("eight read tools and two write tools"),
        r2_finding("+8 read tools and 2 write tools"),
        r2_finding("8 read tools and 2 write tools "),
        r2_finding("8 read tools and 2 write tools\n"),
        r2_finding("\u0668 read tools and 2 write tools"),
        r2_finding("1234567890 read tools and 2 write tools"),
        r2_finding("8 read tools and 2 write tools, plus more"),
        r3_finding(None),
        r3_finding("a lot of tools; the budget is 25"),
        r3_finding("139 tools; the budget is \u0662\u0665"),
        r3_finding("139 tools; the budget is 25 "),
        r3_finding("1234567890 tools; the budget is 25"),
        r1_finding(0),
    ],
    ids=lambda f: f"{f.rule}-{f.evidence[0].note if f.evidence else 'none'}"[:40],
)
def test_facts_that_are_missing_or_do_not_parse_use_the_fallback_wording(finding):
    result = summarize(rep(["a"], [finding]))
    title = by_id(result, finding.rule).title
    step = step_of(result, finding.rule)
    assert step.heading == title
    assert step.sentence == "Seen."
    assert step.served
    assert result.lead == f"Start with {finding.rule}: {title}."
    assert section(result, finding.rule).sentence == "Seen."


def test_a_nine_digit_number_still_parses():
    result = summarize(rep(["a"], [r3_finding("123456789 tools; the budget is 25")]))
    assert step_of(result, "R3").sentence == "123456789 tools, over the budget of 25."


def test_r5_without_evidence_keeps_its_wording_but_does_not_claim_silence():
    found = [fnd("R5", "warning", "a"), fnd("R5", "warning", "b")]
    step = step_of(summarize(rep(["a", "b"], found)), "R5")
    assert step.sentence == "2 descriptions are under 20 words."


def test_the_fallback_step_sentence_is_the_first_findings_seen_as_a_sentence():
    found = [fnd("R99", "warning", "b", seen="the thing: is odd"), fnd("R99", "warning", "a")]
    result = summarize(rep(["a", "b"], found))
    step = step_of(result, "R99")
    assert (step.heading, step.sentence, step.chip) == ("R99", "The thing: is odd.", "R99, 2 tools")
    assert step.served
    assert result.lead == "Start with R99."


def test_a_finding_for_r8_is_a_step_with_the_catalog_title_and_the_fallback_wording():
    result = summarize(rep(["a"], [fnd("R8", "critical", "a", seen="an error says nothing")]))
    [step] = result.steps
    assert step.heading == "Errors are instructions"
    assert step.sentence == "An error says nothing."
    assert step.chip == "R8, 1 tool"
    assert result.lead == "Start with R8: Errors are instructions."


# ---------------------------------------------------------------- steps and their order


def chips(result) -> list[str]:
    return [s.chip for s in result.steps]


def test_the_steps_of_the_bike_shop():
    result = summarize(bikeshop(), server="bikeshop")
    assert chips(result) == ["R9, 4 tools", "R1, whole surface", "R5, 9 tools"]
    assert [s.heading for s in result.steps] == [
        "Add a confirmation step to 4 tools that look like writes",
        "Name tools for tasks, not endpoints",
        "Write fuller descriptions for 9 tools",
    ]
    assert [s.sentence for s in result.steps] == [
        "None has a confirmation parameter, and no propose or confirm tool sits beside it.",
        "8 of the 9 names are a verb and a noun in the shape of a REST endpoint.",
        "9 descriptions are under 20 words. None of them says when to reach for the tool.",
    ]
    assert [s.severity for s in result.steps] == ["critical", "critical", "warning"]
    assert (
        result.lead == "Four of bikeshop’s nine tools look like writes with no confirmation step."
    )
    assert [s.rule_id for s in result.ranked][:3] == ["R9", "R1", "R5"]
    assert [s.rule_id for s in result.ranked] == ["R9", "R1", "R5", "R6", "R11", "R7", "R4"]


def test_the_steps_of_the_linear_example():
    report = Report.model_validate_json(LINEAR.read_text(encoding="utf-8"))
    result = summarize(report, server="linear-agent")
    assert chips(result) == ["R9, 93 tools", "R3, whole surface", "R11, 90 tools"]
    assert by_id(result, "R5").where == "62 tools, 26 info"
    r5_step = step_of(result, "R5")
    assert r5_step.sentence == "62 descriptions are under 20 words."
    assert "None of them says when" not in r5_step.sentence
    assert (
        result.lead == "93 of linear-agent’s 139 tools look like writes with no confirmation step."
    )


def test_r5_says_none_says_when_only_if_every_finding_is_silent():
    silent = [fnd("R5", "warning", "a", evidence=[ev(NO_WHEN)])]
    empty = [fnd("R5", "critical", "b", evidence=[ev("no words")])]
    heard = [fnd("R5", "warning", "c", evidence=[ev("2 words")])]
    both = summarize(rep(["a", "b", "c"], silent + empty))
    assert step_of(both, "R5").sentence == (
        "2 descriptions are under 20 words. None of them says when to reach for the tool."
    )
    mixed = summarize(rep(["a", "b", "c"], silent + empty + heard))
    assert step_of(mixed, "R5").sentence == "3 descriptions are under 20 words."
    info_too = summarize(
        rep(["a", "b", "c"], silent + [fnd("R5", "info", "c", evidence=[ev("x")])])
    )
    assert step_of(info_too, "R5").sentence.endswith("It does not say when to reach for the tool.")


def r5_all(severity, count, only=False):
    found = [fnd("R5", severity, f"t{i}", evidence=[ev("no words")]) for i in range(count)]
    return summarize(rep([f.tool for f in found] + ([] if only else ["x", "y"]), found), server="s")


def test_r5_says_empty_when_every_one_of_them_is_empty():
    many = r5_all("critical", 3)
    assert step_of(many, "R5").sentence == ("3 descriptions are empty.")
    assert many.lead == "Three of s’s five tools have an empty description."
    one = r5_all("critical", 1)
    assert step_of(one, "R5").sentence == ("1 description is empty.")
    assert one.lead == "One of s’s three tools has an empty description."
    assert r5_all("critical", 1, only=True).lead == "s’s only tool has an empty description."
    some = summarize(
        rep(
            ["a", "b"],
            [fnd("R5", "critical", "a", evidence=[ev("no words")]), fnd("R5", "warning", "b")],
        ),
        server="s",
    )
    assert step_of(some, "R5").sentence == "2 descriptions are under 20 words."
    assert some.lead == "Two of s’s two tools have a description under 20 words."


def test_critical_rules_come_first_then_more_tools_then_the_lower_rule_number():
    found = (
        many("R6", "warning", 5)
        + many("R7", "warning", 5)
        + many("R11", "warning", 7)
        + [fnd("R9", "critical", "t0")]
        + [r3_finding("139 tools; the budget is 25")]
        + [fnd("R5", "critical", "t0")]
    )
    result = summarize(rep(names(8), found))
    assert [s.rule_id for s in result.ranked] == ["R5", "R9", "R3", "R11", "R6", "R7"]
    assert [s.rule_id for s in result.steps] == ["R5", "R9", "R3"]


def test_a_whole_surface_rule_counts_as_touching_no_tool():
    found = [
        r1_finding(3),
        fnd("R9", "critical", "t0"),
        r2_finding("9 read tools and 3 write tools"),
    ]
    result = summarize(rep(names(4), found))
    assert [s.rule_id for s in result.ranked] == ["R9", "R1", "R2"]


def test_a_rule_number_is_compared_as_a_number():
    found = [fnd("R11", "warning", "a"), fnd("R9", "warning", "a")]
    assert [s.rule_id for s in summarize(rep(["a"], found)).ranked] == ["R9", "R11"]


def test_at_most_three_steps():
    found = [fnd(r, "warning", "a") for r in ("R5", "R6", "R7", "R9", "R11")]
    result = summarize(rep(["a"], found))
    assert len(result.steps) == 3
    assert len(result.ranked) == 5


def test_info_alone_never_makes_a_step():
    result = summarize(rep(["a"], [fnd("R5", "info", "a")]))
    assert result.steps == ()
    assert result.ranked == ()


# ---------------------------------------------------------------- the cases with no step


CI_COMMAND = "vetlayer lint --url https://mcp.example.com/mcp --fail-on warning"


def test_no_findings_at_all():
    result = summarize(rep(["a", "b"], []))
    assert result.steps == ()
    assert result.clean
    assert result.lead == "Nothing to fix. Every rule that reads a tool list came back clean."
    assert result.ci_sentence == "Run the same check in CI so it stays that way."
    assert result.ci_command == CI_COMMAND


def test_only_info():
    result = summarize(rep(["a"], [fnd("R5", "info", "a")]))
    assert not result.clean
    assert result.lead == "Nothing to fix first. What was found is for information only."
    assert (result.ci_sentence, result.ci_command) == (None, None)


def test_zero_tools_and_no_findings():
    result = summarize(rep([], []))
    assert result.clean
    assert result.lead == "The server listed no tools, so there was nothing to check."
    assert (result.ci_sentence, result.ci_command) == (None, None)


def test_findings_present_means_a_lead_from_the_first_step_and_no_command():
    result = summarize(rep(["a"], [fnd("R9", "critical", "a")]))
    assert not result.clean
    assert (result.ci_sentence, result.ci_command) == (None, None)


# ---------------------------------------------------------------- seen and fix


@pytest.mark.parametrize(
    ("message", "fix", "seen", "fix_sentence"),
    [
        ("looks odd: do the thing", "do the thing", "Looks odd.", "Do the thing."),
        ("looks odd; do the thing", "do the thing", "Looks odd.", "Do the thing."),
        ("a: b: do it", "do it", "A: b.", "Do it."),
        ("looks odd (a: b): fix a: b", "fix a: b", "Looks odd (a: b).", "Fix a: b."),
        ("looks odd.: do it.", "do it.", "Looks odd.", "Do it."),
        ("only a message", "", "Only a message.", ""),
        ("odd: with a colon", "", "Odd: with a colon.", ""),
        ("looks odddo it", "do it", "Looks odd.", "Do it."),
        ("do it", "do it", "", "Do it."),
        ("élan: do it", "do it", "Élan.", "Do it."),
    ],
)
def test_seen_and_fix_of_a_finding(message, fix, seen, fix_sentence):
    finding = Finding(rule="R6", severity="warning", tool="a", message=message, fix=fix, doc="d")
    result = summarize(rep(["a", "b"], [finding, fnd("R6", "warning", "b")]))
    row = section(result, "R6").rows[0]
    assert (row.seen, row.fix) == (seen, fix_sentence)


def test_seen_and_fix_are_never_split_at_a_colon():
    finding = Finding(
        rule="R6",
        severity="warning",
        tool="a",
        message='parameter "a: b" is odd: fix it',
        fix="fix it",
        doc="d",
    )
    row = section(summarize(rep(["a"], [finding])), "R6").rows[0]
    assert row.seen == 'Parameter "a: b" is odd.'


# ---------------------------------------------------------------- rows


def test_rows_are_worst_first_then_in_server_order_with_unknown_tools_last():
    found = [
        fnd("R6", "warning", "c"),
        fnd("R6", "info", "a"),
        fnd("R6", "warning", "ghost2"),
        fnd("R6", "warning", "a"),
        fnd("R6", "critical", "b"),
        fnd("R6", "warning", "ghost1"),
        fnd("R6", "warning", "ghost2"),
    ]
    rows = section(summarize(rep(["a", "b", "c"], found)), "R6").rows
    assert [(r.severity, r.tool.plain) for r in rows] == [
        ("critical", "b"),
        ("warning", "a"),
        ("warning", "c"),
        ("warning", "ghost2"),
        ("warning", "ghost2"),
        ("warning", "ghost1"),
        ("info", "a"),
    ]
    assert section(summarize(rep(["a", "b", "c"], found)), "R6").mixed


def test_one_fix_line_when_the_fixes_agree_and_one_per_row_when_they_differ():
    same = summarize(rep(["a", "b"], [fnd("R6", "warning", "a"), fnd("R6", "warning", "b")]))
    s = section(same, "R6")
    assert (s.fix, s.per_row_fix, s.mixed) == ("Do it.", False, False)
    differ = summarize(
        rep(["a", "b"], [fnd("R6", "warning", "a"), fnd("R6", "warning", "b", fix="do that")])
    )
    d = section(differ, "R6")
    assert (d.fix, d.per_row_fix) == ("", True)
    assert [r.fix for r in d.rows] == ["Do it.", "Do that."]
    none = summarize(rep(["a"], [fnd("R6", "warning", "a", fix="")]))
    n = section(none, "R6")
    assert (n.fix, n.per_row_fix) == ("", False)


def test_a_whole_surface_rule_has_no_rows_and_r1_lists_its_names_apart():
    found = Finding(
        rule="R1",
        severity="critical",
        message="3 of 4: fix it",
        fix="fix it",
        doc="d",
        evidence=[ev("x", "name", "a"), ev("x", "name", "c"), ev("x", "name", "d")],
    )
    report = rep(["a", "b", "c", "d"], [found])
    s = section(summarize(report), "R1")
    assert s.rows == ()
    assert s.whole
    assert s.fix == "Fix it."
    assert [t.plain for t in s.matching] == ["a", "c", "d"]
    assert [t.plain for t in s.others] == ["b"]


def test_a_rows_served_cell_is_the_parameter_or_the_description():
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[
            Tool(
                name="a",
                description="Gets a thing.",
                input_schema={
                    "type": "object",
                    "properties": {"status": {"type": "string", "description": "open, closed"}},
                },
            ),
            Tool(name="b", input_schema={}),
        ],
    )
    found = [
        fnd(
            "R7",
            "warning",
            "a",
            evidence=[Evidence(field="parameter", parameter="status", start=0, end=4, note="x")],
        ),
        fnd("R5", "warning", "a", evidence=[ev("x")]),
        fnd("R5", "warning", "b", evidence=[ev("x")]),
        fnd("R5", "warning", "ghost", evidence=[ev("x")]),
    ]
    result = summarize(build_report(surf, found))
    [r7] = section(result, "R7").rows
    assert r7.served.kind == "parameter"
    assert (r7.served.parameter, r7.served.type) == ("status", "string")
    assert (r7.served.text.before, r7.served.text.span, r7.served.text.after) == (
        "",
        "open",
        ", closed",
    )
    rows = {r.tool.plain: r.served for r in section(result, "R5").rows}
    assert rows["a"].kind == "description"
    assert rows["a"].text.plain == "Gets a thing."
    assert rows["b"].kind == "description" and rows["b"].text is None
    assert rows["ghost"].kind == "none"


# ---------------------------------------------------------------- tools


def test_tool_sections_whole_surface_first_then_server_order_then_unlisted_tools():
    found = [
        fnd("R6", "warning", "b"),
        fnd("R5", "info", "b"),
        fnd("R9", "critical", "b"),
        fnd("R2", "warning", None, evidence=[ev("8 read tools and 2 write tools", "surface")]),
        fnd("R7", "warning", "ghost"),
        fnd("R5", "warning", "a"),
    ]
    result = summarize(rep(["a", "b", "c"], found))
    assert [t.tool.plain if t.tool else None for t in result.tool_sections] == [
        None,
        "a",
        "b",
        "ghost",
    ]
    b = result.tool_sections[2]
    assert [(f.rule_id, f.severity) for f in b.findings] == [
        ("R9", "critical"),
        ("R6", "warning"),
        ("R5", "info"),
    ]
    assert result.tools_without_findings == 1
    assert result.no_findings_line == "1 tool has no findings."


@pytest.mark.parametrize(
    ("unlisted", "line"),
    [(0, None), (2, "2 tools have no findings.")],
)
def test_the_tools_without_findings_line(unlisted, line):
    found = [fnd("R6", "warning", "t0")]
    result = summarize(rep(names(1 + unlisted), found))
    assert result.no_findings_line == line


# ---------------------------------------------------------------- wording


def tab(rule, k, n, w=None) -> summary.ReportSummary:
    found = {
        "R4": lambda i: (
            [fnd("R4", "warning", "t0", evidence=[ev("s", "name"), ev("s", "name", f"t{i}")])]
            if i
            else []
        ),
        "R5": lambda i: [fnd("R5", "warning", f"t{i}", evidence=[ev(NO_WHEN)])],
        "R6": lambda i: [fnd("R6", "warning", f"t{i}")],
        "R7": lambda i: [fnd("R7", "warning", f"t{i}")],
        "R9": lambda i: [fnd("R9", "critical", f"t{i}")],
        "R11": lambda i: [fnd("R11", "warning", f"t{i}")],
    }[rule]
    findings = [f for i in range(k) for f in found(i)]
    return summarize(rep(names(n), findings), server="shop")


WORDING_ROWS = {
    "R4": (
        "Keep one tool per action",
        "3 tools look like the same action as another tool.",
        "Three of shop’s nine tools look like the same action as another tool.",
    ),
    "R5": (
        "Write fuller descriptions for 4 tools",
        "4 descriptions are under 20 words. None of them says when to reach for the tool.",
        "Four of shop’s nine tools have a description under 20 words.",
    ),
    "R6": (
        "Cut the required parameters and give objects a shape",
        "4 tools ask for more than six required parameters or take a free-form object.",
        "Four of shop’s nine tools ask for more than six required parameters "
        "or take a free-form object.",
    ),
    "R7": (
        "List allowed values as enums",
        "4 tools list the allowed values in a description, with no enum in the schema.",
        "Four of shop’s nine tools take free text where the allowed values are known.",
    ),
    "R9": (
        "Add a confirmation step to 4 tools that look like writes",
        "None has a confirmation parameter, and no propose or confirm tool sits beside it.",
        "Four of shop’s nine tools look like writes with no confirmation step.",
    ),
    "R11": (
        "Make 4 tools that look like writes safe to retry",
        "None takes an idempotency key, so a retried call may repeat the write.",
        "Four of shop’s nine tools may repeat a write when a call is retried.",
    ),
}
WORDING_ONE = {
    "R5": (
        "Write a fuller description for one tool",
        "1 description is under 20 words. It does not say when to reach for the tool.",
        "One of shop’s nine tools has a description under 20 words.",
        "shop’s only tool has a description under 20 words.",
    ),
    "R6": (
        "Cut the required parameters and give objects a shape",
        "1 tool asks for more than six required parameters or takes a free-form object.",
        "One of shop’s nine tools asks for more than six required parameters "
        "or takes a free-form object.",
        "shop’s only tool asks for more than six required parameters or takes a free-form object.",
    ),
    "R7": (
        "List allowed values as enums",
        "1 tool lists the allowed values in a description, with no enum in the schema.",
        "One of shop’s nine tools takes free text where the allowed values are known.",
        "shop’s only tool takes free text where the allowed values are known.",
    ),
    "R9": (
        "Add a confirmation step to one tool that looks like a write",
        "It has no confirmation parameter, and no propose or confirm tool sits beside it.",
        "One of shop’s nine tools looks like a write with no confirmation step.",
        "shop’s only tool looks like a write with no confirmation step.",
    ),
    "R11": (
        "Make one tool that looks like a write safe to retry",
        "It takes no idempotency key, so a retried call may repeat the write.",
        "One of shop’s nine tools may repeat a write when a call is retried.",
        "shop’s only tool may repeat a write when a call is retried.",
    ),
}


@pytest.mark.parametrize("rule", sorted(WORDING_ROWS))
def test_wording_rows_in_the_plural(rule):
    heading, sentence, lead = WORDING_ROWS[rule]
    k = 3 if rule == "R4" else 4
    result = tab(rule, k, 9)
    step = step_of(result, rule)
    assert (step.heading, step.sentence) == (heading, sentence)
    assert result.lead == lead


@pytest.mark.parametrize("rule", sorted(WORDING_ONE))
def test_wording_rows_in_the_singular_and_for_a_server_with_one_tool(rule):
    heading, sentence, lead, only = WORDING_ONE[rule]
    result = tab(rule, 1, 9)
    step = step_of(result, rule)
    assert (step.heading, step.sentence) == (heading, sentence)
    assert result.lead == lead
    assert step.chip == f"{rule}, 1 tool"
    alone = tab(rule, 1, 1)
    assert alone.lead == only
    assert step_of(alone, rule).heading == heading


def test_the_lead_for_a_server_with_one_tool_uses_the_name_as_given():
    found = [fnd("R9", "critical", "t0")]
    assert summarize(rep(["t0"], found), server="Acme Desk").lead == (
        "Acme Desk’s only tool looks like a write with no confirmation step."
    )
    assert summarize(rep(["t0"], found), server=None).lead == (
        "This server’s only tool looks like a write with no confirmation step."
    )
    assert summarize(rep(["t0", "t1"], found), server=None).lead == (
        "One of this server’s two tools looks like a write with no confirmation step."
    )


@pytest.mark.parametrize(
    ("k", "n", "start"),
    [
        (1, 12, "One of"),
        (2, 12, "Two of"),
        (9, 12, "Nine of"),
        (10, 12, "10 of"),
        (12, 12, "12 of"),
    ],
)
def test_numbers_one_to_nine_are_words_in_the_lead_and_numerals_elsewhere(k, n, start):
    result = summarize(rep(names(n), many("R9", "critical", k)), server="s")
    assert result.lead.startswith(start + " s’s 12 tools")
    assert step_of(result, "R9").heading.endswith(f"to {k} tools that look like writes") or k == 1


def test_the_lead_words_for_n():
    result = summarize(rep(names(9), many("R9", "critical", 2)), server="s")
    assert result.lead == "Two of s’s nine tools look like writes with no confirmation step."


def test_the_server_is_this_server_when_nothing_is_printable():
    found = [r2_finding("8 read tools and 2 write tools")]
    assert summarize(rep(["a"], found), server=None).lead == (
        "This server has eight tools that look like reads and two that look like writes."
    )
    r4 = [fnd("R4", "warning", "a", evidence=[ev("s", "name"), ev("s", "name", "b")])]
    assert summarize(rep(["a", "b"], r4), server=None).lead == (
        "Two of this server’s two tools look like the same action as another tool."
    )


def test_the_sentence_inside_r4_for_one_pair_and_many():
    one = tab("R4", 2, 9)
    assert section(one, "R4").sentence == "Two tools look like the same action."
    many_ = tab("R4", 3, 9)
    assert section(many_, "R4").sentence == "3 tools look like the same action as another tool."


@pytest.mark.parametrize(
    ("critical", "warning", "info", "sentence"),
    [
        (0, 4, 0, "4 descriptions are under 20 words."),
        (1, 3, 0, "4 descriptions are under 20 words, 1 of them empty."),
        (2, 2, 0, "4 descriptions are under 20 words, 2 of them empty."),
        (4, 0, 0, "4 descriptions are empty."),
        (0, 1, 0, "1 description is under 20 words."),
        (1, 0, 0, "1 description is empty."),
        (
            0,
            4,
            1,
            "4 descriptions are under 20 words. "
            "1 more is long enough but says nothing about when to use the tool.",
        ),
        (
            0,
            4,
            26,
            "4 descriptions are under 20 words. "
            "26 more are long enough but say nothing about when to use the tool.",
        ),
        (0, 0, 26, "26 descriptions are long enough but say nothing about when to use the tool."),
        (0, 0, 1, "1 description is long enough but says nothing about when to use the tool."),
        (
            1,
            3,
            2,
            "4 descriptions are under 20 words, 1 of them empty. "
            "2 more are long enough but say nothing about when to use the tool.",
        ),
    ],
)
def test_the_sentence_inside_r5(critical, warning, info, sentence):
    assert r5.MIN_WORDS == 20
    found = (
        [fnd("R5", "critical", f"c{i}") for i in range(critical)]
        + [fnd("R5", "warning", f"w{i}") for i in range(warning)]
        + [fnd("R5", "info", f"i{i}") for i in range(info)]
    )
    result = summarize(rep([f.tool for f in found], found))
    assert section(result, "R5").sentence == sentence


def test_the_sentences_inside_r9_and_r11():
    many_r9 = tab("R9", 4, 9)
    assert section(many_r9, "R9").sentence == (
        "Each of these looks like a write, and has no confirmation parameter and "
        "no propose or confirm tool beside it."
    )
    assert section(tab("R9", 1, 9), "R9").sentence == (
        "It looks like a write, and has no confirmation parameter and "
        "no propose or confirm tool beside it."
    )
    assert section(tab("R11", 4, 9), "R11").sentence == (
        "Each of these looks like a write and takes no idempotency key, "
        "so a retried call may repeat the write."
    )
    assert section(tab("R11", 1, 9), "R11").sentence == (
        "It looks like a write and takes no idempotency key, "
        "so a retried call may repeat the write."
    )
    assert section(tab("R6", 4, 9), "R6").sentence == step_of(tab("R6", 4, 9), "R6").sentence
    assert section(tab("R7", 1, 9), "R7").sentence == step_of(tab("R7", 1, 9), "R7").sentence


def test_a_rules_result_line_inputs_are_on_its_section():
    result = summarize(bikeshop(), server="bikeshop")
    r9 = section(result, "R9")
    assert (r9.result_word, r9.where, r9.mixed) == ("Critical", "4 tools", False)
    r1 = section(result, "R1")
    assert (r1.result_word, r1.where) == ("Critical", "The whole surface")
    assert [s.id for s in result.sections] == ["R1", "R4", "R5", "R6", "R7", "R9", "R11"]


# ---------------------------------------------------------------- our own wording needs no escaping

HTML_SPECIAL = set("&<>\"'")
MD_SPECIAL = set("\\`*_[]<>|#!&~$@")


def test_our_wording_holds_nothing_that_needs_escaping_in_html_or_markdown():
    assert ALL_WORDING
    for text in ALL_WORDING:
        assert html.escape(text, quote=True) == text, text
        assert not MD_SPECIAL & set(text), text
        assert "://" not in text and not re.search(r"www\.", text, re.I), text
        assert text == text.strip() and "\n" not in text, text
        assert text.isprintable(), text


def test_every_wording_string_has_its_own_row_of_the_table():
    flat = " ".join(ALL_WORDING)
    for rule in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11"):
        assert rule in summary.WORDING
    for phrase in (
        "Nothing to fix. Every rule that reads a tool list came back clean.",
        "Needs your playbooks",
        "Run the same check in CI so it stays that way.",
    ):
        assert phrase in flat
    assert summary.CI_COMMAND == CI_COMMAND


# ---------------------------------------------------------------- hostile and large reports


def test_two_thousand_tools_work_out_in_well_under_a_second():
    tools = names(2000)
    found = (
        [fnd("R5", "warning", t, evidence=[ev(NO_WHEN)]) for t in tools]
        + [fnd("R9", "critical", t) for t in tools]
        + [fnd("R6", "warning", t) for t in tools]
        + [
            fnd("R4", "warning", t, evidence=[ev("s", "name"), ev("s", "name", "t1")])
            for t in tools
        ]
    )
    report = rep(tools, found)
    start = time.perf_counter()
    result = summarize(report, server="big")
    assert time.perf_counter() - start < 1.0
    assert by_id(result, "R9").where == "2000 tools"
    assert result.tools_without_findings == 0


def test_summarize_does_not_change_the_report():
    report = bikeshop()
    before = report.model_dump()
    summarize(report, server="x")
    assert report.model_dump() == before
    assert summarize(report, server="x") == summarize(report, server="x")


def test_a_finding_whose_rule_is_unknown_and_has_no_tool_still_has_a_row():
    found = [fnd("R99", "warning", None, seen="a"), fnd("R99", "warning", None, seen="b")]
    s = section(summarize(rep(["a"], found)), "R99")
    assert [r.seen for r in s.rows] == ["A.", "B."]
    assert [r.tool.plain for r in s.rows] == ["The whole surface"] * 2
    assert s.whole


# ---------------------------------------------------------------- served text and spans

make = summary._make_text


def shown(raw, span=None, capped=False, collapse=True, limit=160):
    text = make(raw, span, collapse=collapse, limit=limit, capped=capped)
    return None if text is None else (text.before, text.span, text.after)


def test_a_description_is_one_line_with_runs_of_white_space_made_one_space():
    assert shown("  Gets\n\n a\t thing.  ") == ("Gets a thing.", "", "")
    assert shown("") is None
    assert shown(" \n\x1b\u2028 ") is None


def test_a_cut_description_ends_in_an_ellipsis_and_a_capped_one_too():
    assert shown("x" * 160) == ("x" * 160, "", "")
    assert shown("x" * 161) == ("x" * 160 + "\u2026", "", "")
    assert shown("short", capped=True) == ("short\u2026", "", "")


def test_a_span_is_marked_and_the_text_around_it_kept():
    assert shown("Gets open tickets.", (5, 9)) == ("Gets ", "open", " tickets.")
    assert shown("Gets open tickets.", (0, 4)) == ("", "Gets", " open tickets.")
    assert shown("Gets open tickets.", (5, 18)) == ("Gets ", "open tickets.", "")


def test_a_span_past_the_cut_gets_a_window_that_holds_it():
    raw = "a" * 300 + "SPAN" + "b" * 300
    before, span, after = shown(raw, (300, 304))
    assert span == "SPAN"
    assert before.startswith("\u2026") and after.endswith("\u2026")
    assert len(before) + len(span) + len(after) <= 160 + 2
    assert before.count("a") + after.count("b") + 4 >= 150
    tail = shown("a" * 300 + "SPAN" + "b" * 10, (300, 304))
    assert tail[1:] == ("SPAN", "b" * 10)
    assert tail[0].startswith("\u2026") and len(tail[0]) + 4 + 10 == 160 + 1
    head = shown("a" * 300, (10, 14))
    assert head == ("a" * 10, "aaaa", "a" * 146 + "\u2026")


def test_a_span_longer_than_the_window_is_cut_to_it():
    before, span, after = shown("z" * 500, (100, 400))
    assert (before, span, after) == ("\u2026", "z" * 160, "\u2026")


@pytest.mark.parametrize(
    "span",
    [(0, 99), (5, 4), (3, 3), (-1, 2), (10, 11), (0, 10**30), (2**70, 2**71), (4, 2**63)],
)
def test_offsets_that_do_not_fit_the_text_mean_no_mark(span):
    assert shown("short text", span) == ("short text", "", "")


def test_a_span_on_a_combining_character_or_on_dropped_characters_never_raises():
    assert shown("e\u0301x", (1, 2)) == ("e", "\u0301", "x")
    assert shown("a\x1b\x1bb", (1, 3)) == ("ab", "", "")
    assert shown("a\n\n\nb", (1, 4)) == ("a", " ", "b")
    assert shown("\n\nab", (0, 2)) == ("ab", "", "")


def test_a_name_is_its_first_line_with_unprintable_characters_dropped():
    assert shown("delete_\u202eticket\u2028x", None, collapse=False, limit=200) == (
        "delete_ticket",
        "",
        "",
    )
    assert shown("delete_ticket", (0, 6), collapse=False, limit=200) == ("", "delete", "_ticket")
    assert shown("ab\ncd", (3, 5), collapse=False, limit=200) == ("ab", "", "")
    assert summary._name_text("\x1b\t", None, False).plain == "-"
    assert summary._name_text("abc", None, True).plain == "abc\u2026"


def test_a_rows_name_is_marked_where_the_evidence_says_and_the_text_where_it_says():
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[Tool(name="delete_ticket", description="Delete it now.", input_schema={})],
    )
    found = [
        fnd(
            "R9",
            "critical",
            "delete_ticket",
            evidence=[
                Evidence(field="name", start=0, end=6, note="write verb"),
                Evidence(field="description", start=0, end=6, note="x"),
            ],
        ),
        fnd(
            "R5",
            "warning",
            "delete_ticket",
            evidence=[Evidence(tool="other", field="description", start=0, end=3, note="x")],
        ),
    ]
    result = summarize(build_report(surf, found))
    [r9] = section(result, "R9").rows
    assert (r9.tool.before, r9.tool.span, r9.tool.after) == ("", "delete", "_ticket")
    assert r9.served.text.plain == "Delete it now."
    assert r9.served.text.span == "Delete"  # any item on the tool with offsets marks its field
    [r5] = section(result, "R5").rows
    assert not r5.tool.marked and not r5.served.text.marked  # a span on another tool is not used


def test_no_middle_dot_in_our_wording_or_in_the_rendered_markdown():
    from vetlayer.render import to_markdown

    assert not [w for w in summary.ALL_WORDING if "\u00b7" in w]
    surf = load_file(ROOT / "tests" / "fixtures" / "bikeshop.json")
    assert "\u00b7" not in to_markdown(build_report(surf, run(surf)))


def test_a_stored_rule_id_of_thousands_of_digits_does_not_stop_the_summary():
    huge = "R" + "9" * 5000
    found = [
        fnd(huge, "warning", "a"),
        fnd("R100", "warning", "b"),
        fnd("R010", "warning", "c"),
        fnd("R9", "warning", "d"),
    ]
    result = summarize(rep(["a", "b", "c", "d"], found))
    assert [s.id for s in result.sections][-4:] == ["R9", "R010", "R100", huge]
    assert [t.rule_id for t in result.ranked] == ["R9", "R010", "R100", huge]


def test_a_tool_section_holds_the_description_cut_for_one_line_and_whether_the_tool_is_held():
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[
            Tool(name="a", description="x" * 120, input_schema={}),
            Tool(name="b", input_schema={}),
            Tool(name="c", description="Line one.\n\n  line   two.", input_schema={}),
        ],
    )
    found = [
        fnd("R5", "warning", "a"),
        fnd("R5", "warning", "b"),
        fnd("R5", "warning", "c"),
        fnd("R5", "warning", "ghost"),
        fnd("R2", "warning", None, evidence=[ev("8 read tools and 2 write tools", "surface")]),
    ]
    whole, a, b, c, ghost = summarize(build_report(surf, found)).tool_sections
    assert whole.tool is None and whole.description is None and whole.held
    assert a.description.plain == "x" * summary.TOOL_LINE_SHOWN + "\u2026" and a.held
    assert b.description is None and b.held
    assert c.description.plain == "Line one. line two." and c.held
    assert ghost.description is None and not ghost.held


def test_a_row_says_whether_it_is_the_whole_surface():
    found = [
        fnd("R1", "critical", None, evidence=[ev("n", "name", "t0")]),
        fnd("R5", "warning", "t0"),
    ]
    result = summarize(rep(["t0", "t1"], found))
    assert [r.whole for r in section(result, "R5").rows] == [False]
    assert section(result, "R1").rows == ()
    two = [fnd("R3", "critical", None), fnd("R3", "warning", "t0")]
    assert [r.whole for r in section(summarize(rep(["t0"], two)), "R3").rows] == [True, False]


# ---------------------------------------------------------------- fixes 1, section A


def test_r4_says_looks_like_never_does_the_same_thing():
    pair = fnd("R4", "warning", "a", evidence=[ev("s", "name"), ev("s", "name", "a")])
    only = summarize(rep(["a"], [pair]), server="shop")
    assert only.lead == "shop’s only tool looks like the same action as another tool."
    assert summarize(rep(["a"], [pair]), server=None).lead == (
        "This server’s only tool looks like the same action as another tool."
    )
    assert summary.WORDING["R4"].lead_one == (
        "{K} of {s}’s {N} tools looks like the same action as another tool."
    )
    two = summarize(rep(["a", "a", "b"], [pair]), server="shop")
    assert section(two, "R4").sentence == "Two tools look like the same action."
    for text in summary.ALL_WORDING:
        assert "do the same thing" not in text and "share an action" not in text


def test_r11_says_may_repeat_everywhere():
    row = summary.WORDING["R11"]
    for text in (row.sentence, row.sentence_one, row.section, row.section_one):
        assert "may repeat the write" in text
    for text in (row.lead, row.lead_one, row.lead_only):
        assert "may repeat a write when a call is retried" in text


def r6_evidence(kind):
    if kind == "required":
        return [Evidence(field="required", note="7 required parameters")]
    if kind == "object":
        return [Evidence(field="parameter", parameter="p", note="object type")]
    return []


@pytest.mark.parametrize(
    ("kinds", "heading"),
    [
        (["required"], "Cut the required parameters"),
        (["required", "required"], "Cut the required parameters"),
        (["object"], "Give object parameters a shape"),
        (["object", "object"], "Give object parameters a shape"),
        (["required", "object"], "Cut the required parameters and give objects a shape"),
        ([None], "Cut the required parameters and give objects a shape"),
        (["required", None], "Cut the required parameters and give objects a shape"),
    ],
)
def test_the_r6_heading_follows_the_evidence_of_its_findings(kinds, heading):
    found = [fnd("R6", "warning", f"t{i}", evidence=r6_evidence(k)) for i, k in enumerate(kinds)]
    result = summarize(rep(names(len(kinds)), found))
    assert step_of(result, "R6").heading == heading


def test_the_r6_heading_ignores_info_findings():
    found = [
        fnd("R6", "warning", "t0", evidence=r6_evidence("required")),
        fnd("R6", "info", "t1", evidence=r6_evidence("object")),
    ]
    assert step_of(summarize(rep(names(2), found)), "R6").heading == "Cut the required parameters"


def test_the_r6_heading_matches_what_the_rule_really_writes():
    from vetlayer.rules import r6

    big = Tool(
        name="big",
        input_schema={"required": list("abcdefg"), "properties": {}},
    )
    loose = Tool(name="loose", input_schema={"properties": {"o": {"type": "object"}}})
    surf = Surface(server_name="s", server_version=None, tools=[big])
    assert step_of(summarize(build_report(surf, r6.RULE.check(surf))), "R6").heading == (
        "Cut the required parameters"
    )
    surf = Surface(server_name="s", server_version=None, tools=[loose])
    assert step_of(summarize(build_report(surf, r6.RULE.check(surf))), "R6").heading == (
        "Give object parameters a shape"
    )
    surf = Surface(server_name="s", server_version=None, tools=[big, loose])
    assert step_of(summarize(build_report(surf, r6.RULE.check(surf))), "R6").heading == (
        "Cut the required parameters and give objects a shape"
    )


# ---------------------------------------------------------------- fixes 1, section B


def defined_report(*tools: "ToolReport", findings=()) -> Report:
    base = rep([t.name for t in tools], list(findings))
    return base.model_copy(update={"tools": list(tools)})


def test_an_empty_description_that_was_cut_shows_the_cut_mark_not_no_description():
    cut = ToolReport(name="a", description="", capped=["description"])
    param = ParameterReport(
        name="p", required=False, type="string", description="", enum=None, capped=["description"]
    )
    withp = ToolReport(name="b", description="Has one.", parameters=[param])
    found = [
        fnd("R5", "warning", "a"),
        fnd("R7", "warning", "b", evidence=[Evidence(field="parameter", parameter="p", note="x")]),
    ]
    result = summarize(defined_report(cut, withp, findings=found))
    [row] = section(result, "R5").rows
    assert row.served.kind == "description" and row.served.text.plain == "\u2026"
    [prow] = section(result, "R7").rows
    assert prow.served.text.plain == "\u2026"
    tool_a = next(t for t in result.tool_sections if t.tool.plain == "a")
    assert tool_a.description.plain == "\u2026"


def test_a_report_with_no_definition_text_anywhere_shows_a_dash_not_no_description():
    older = defined_report(
        ToolReport(name="a"), ToolReport(name="b"), findings=[fnd("R5", "warning", "a")]
    )
    result = summarize(older)
    [row] = section(result, "R5").rows
    assert row.served.kind == "none"
    assert next(t for t in result.tool_sections if t.tool.plain == "a").held is False


def test_a_tool_whose_description_really_is_empty_in_a_current_report_says_so():
    current = defined_report(
        ToolReport(name="a", description=""),
        ToolReport(name="b", description="Has one."),
        findings=[fnd("R5", "warning", "a")],
    )
    result = summarize(current)
    [row] = section(result, "R5").rows
    assert row.served.kind == "description" and row.served.text is None
    tool_a = next(t for t in result.tool_sections if t.tool.plain == "a")
    assert tool_a.held and tool_a.description is None


# ---------------------------------------------------------------- fixes 1, section C


def pair_without_evidence(a):
    return fnd("R4", "warning", a, evidence=[ev("same", "name")])


def test_r4_without_a_named_other_tool_uses_the_fallback_wording_and_counts_pairs():
    named = fnd("R4", "warning", "a", evidence=[ev("s", "name"), ev("s", "name", "b")])
    found = [named, pair_without_evidence("c"), pair_without_evidence("d")]
    result = summarize(rep(["a", "b", "c", "d"], found), server="shop")
    step = step_of(result, "R4")
    assert step.heading == "Do not ship the same action under two names"
    assert step.lead == "Start with R4: Do not ship the same action under two names."
    assert step.sentence == "Seen."
    assert step.served
    assert by_id(result, "R4").where == "3 pairs"
    assert step.chip == "R4, 3 pairs"
    assert section(result, "R4").sentence == "Seen."


def test_r4_with_one_finding_and_no_other_tool_says_one_pair():
    result = summarize(rep(["a", "b"], [pair_without_evidence("a")]))
    assert by_id(result, "R4").where == "1 pair"
    assert step_of(result, "R4").chip == "R4, 1 pair"
    assert step_of(result, "R4").lead.startswith("Start with R4")
    bare = summarize(rep(["a", "b"], [fnd("R4", "warning", "a")]))
    assert by_id(bare, "R4").where == "1 pair"


def test_r4_pairs_with_info_findings_count_both_apart():
    found = [pair_without_evidence("a"), fnd("R4", "info", "b")]
    result = summarize(rep(["a", "b"], found))
    assert by_id(result, "R4").where == "1 pair, 1 info"


def test_two_tools_of_the_same_name_are_accepted_as_two_tools():
    # The report cannot tell two tools of one name apart, so a pair of them counts the name once
    # and reads as two tools; the sentence says two tools look alike, which is true of the pair.
    pair = fnd("R4", "warning", "a", evidence=[ev("s", "name"), ev("s", "name", "a")])
    result = summarize(rep(["a", "a"], [pair]))
    assert by_id(result, "R4").where == "1 pair"
    assert step_of(result, "R4").sentence == "2 tools look like the same action as another tool."


# ---------------------------------------------------------------- fixes 1, section D


def test_a_description_is_flattened_once_for_all_the_findings_of_a_tool(monkeypatch):
    calls = []
    real = summary._flatten

    def counting(raw, start, end, collapse):
        calls.append((len(raw), start, end, collapse))
        return real(raw, start, end, collapse)

    monkeypatch.setattr(summary, "_flatten", counting)
    long = "word " * 2000
    tool = ToolReport(name="a", description=long)
    found = [fnd(f"R{n}", "warning", "a") for n in (5, 6, 7, 9, 11)]
    found += [fnd("R4", "info", "a") for _ in range(20)]
    result = summarize(defined_report(tool, findings=found))
    assert sum(len(s.rows) for s in result.sections) == 25
    described = [c for c in calls if c[0] == len(long)]
    assert len(described) == 1, described
    # a second span on the same tool is a second key
    calls.clear()
    spans = [
        fnd(
            "R5", "warning", "a", evidence=[Evidence(field="description", start=0, end=4, note="x")]
        ),
        fnd(
            "R5", "warning", "a", evidence=[Evidence(field="description", start=0, end=4, note="x")]
        ),
        fnd(
            "R5", "warning", "a", evidence=[Evidence(field="description", start=5, end=9, note="x")]
        ),
    ]
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[Tool(name="a", description=long[:1500], input_schema={})],
    )
    summarize(build_report(surf, spans))
    assert len([c for c in calls if c[0] == 1500]) == 3  # none, (0, 4), (5, 9)


def test_the_flatten_cache_does_not_outlive_one_summarize_call():
    tool = ToolReport(name="a", description="One.")
    first = summarize(defined_report(tool, findings=[fnd("R5", "warning", "a")]))
    changed = ToolReport(name="a", description="Two.")
    second = summarize(defined_report(changed, findings=[fnd("R5", "warning", "a")]))
    assert section(first, "R5").rows[0].served.text.plain == "One."
    assert section(second, "R5").rows[0].served.text.plain == "Two."


# ---------------------------------------------------------------- fixes 1, section E


def held_with(*tools: ToolReport, findings=()) -> Report:
    return defined_report(*tools, findings=findings)


def test_a_parameters_name_and_type_show_the_cut_mark_when_they_were_cut():
    param = ParameterReport(
        name="status",
        required=False,
        type="string",
        description="open",
        enum=None,
        capped=["name", "type", "description"],
    )
    tool = ToolReport(name="a", description="d", parameters=[param])
    item = Evidence(field="parameter", parameter="status", note="x")
    found = [fnd("R7", "warning", "a", evidence=[item])]
    [row] = section(summarize(held_with(tool, findings=found)), "R7").rows
    cell = row.served
    assert (cell.parameter, cell.type, cell.text.plain) == (
        "status\u2026",
        "string\u2026",
        "open\u2026",
    )
    plain = ParameterReport(
        name="status", required=False, type="string", description="", enum=None, capped=[]
    )
    tool = ToolReport(name="a", description="d", parameters=[plain])
    [row] = section(summarize(held_with(tool, findings=found)), "R7").rows
    assert (row.served.parameter, row.served.type) == ("status", "string")


def test_a_cut_description_with_a_span_keeps_the_cut_mark_after_the_span():
    raw = "Gets open tickets."
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[Tool(name="a", description=raw, input_schema={})],
    )
    item = Evidence(field="description", start=5, end=9, note="x")
    report = build_report(surf, [fnd("R5", "warning", "a", evidence=[item])])
    report = report.model_copy(
        update={"tools": [report.tools[0].model_copy(update={"capped": ["description"]})]}
    )
    [row] = section(summarize(report), "R5").rows
    text = row.served.text
    assert (text.before, text.span, text.after) == ("Gets ", "open", " tickets.\u2026")


def test_a_cut_tool_name_shows_the_cut_mark_in_a_row_and_in_the_by_tool_list():
    tool = ToolReport(name="long", description="d", capped=["name"])
    result = summarize(held_with(tool, findings=[fnd("R5", "warning", "long")]))
    assert section(result, "R5").rows[0].tool.plain == "long\u2026"
    assert result.tool_sections[0].tool.plain == "long\u2026"


@pytest.mark.parametrize("other", ["b", "long"])
def test_an_evidence_item_about_another_tool_gives_neither_the_span_nor_the_cell(other):
    surf = Surface(
        server_name="s",
        server_version=None,
        tools=[
            Tool(
                name="a",
                description="Gets open tickets.",
                input_schema={
                    "properties": {"p": {"type": "string", "description": "open or closed"}}
                },
            ),
            Tool(name="b", description="Another one.", input_schema={}),
        ],
    )
    items = [
        Evidence(tool=other, field="parameter", parameter="p", start=0, end=4, note="x"),
        Evidence(tool=other, field="name", start=0, end=1, note="x"),
        Evidence(tool=other, field="description", start=5, end=9, note="x"),
    ]
    [row] = section(
        summarize(build_report(surf, [fnd("R7", "warning", "a", evidence=items)])), "R7"
    ).rows
    assert row.served.kind == "description"  # not the parameter the other tool's item names
    assert row.served.text.plain == "Gets open tickets." and not row.served.text.marked
    assert not row.tool.marked
    # the same items on the finding's own tool do mark
    own = [i.model_copy(update={"tool": None}) for i in items]
    [row] = section(
        summarize(build_report(surf, [fnd("R7", "warning", "a", evidence=own)])), "R7"
    ).rows
    assert row.served.kind == "parameter" and row.served.text.span == "open"
    assert row.tool.span == "a"


def test_a_span_after_leading_white_space_marks_the_same_characters():
    assert shown("   Gets open tickets.", (3, 7)) == ("", "Gets", " open tickets.")
    assert shown("\n\t Gets open tickets.", (8, 12)) == ("Gets ", "open", " tickets.")
    assert shown("  \x1b Gets open", (4, 8)) == ("", "Gets", " open")


def test_a_span_in_a_name_after_leading_spaces_marks_the_same_characters():
    # Only a name keeps its leading spaces until the end, so only there does the shift matter.
    assert shown("  ab_cd", (2, 4), collapse=False, limit=200) == ("", "ab", "_cd")
    assert shown(" \t x_y", (3, 4), collapse=False, limit=200) == ("", "x", "_y")
    assert shown("  ", (0, 2), collapse=False, limit=200) is None


# ---------------------------------------------------------------- fixes 2: rows and look-ups


def test_a_single_whole_surface_finding_keeps_its_row_unless_the_rule_is_r1_r2_or_r3():
    for rule in ("R5", "R9", "R99", "R4"):
        result = summarize(rep(["a"], [fnd(rule, "warning", None)]))
        [row] = section(result, rule).rows
        assert row.whole and row.tool.plain == "The whole surface" and row.seen == "Seen."
    for rule in ("R1", "R2", "R3"):
        result = summarize(rep(["a"], [fnd(rule, "warning", None)]))
        assert section(result, rule).rows == ()


def test_the_parameters_of_a_tool_are_looked_up_in_a_dict_not_searched_for_each_finding():
    reads = []

    class Counting(ParameterReport):
        def __getattribute__(self, name):
            if name == "name":
                reads.append(1)
            return super().__getattribute__(name)

    params = [
        Counting(name=f"p{i}", required=False, type="string", description="d", enum=None, capped=[])
        for i in range(60)
    ]
    tool = ToolReport(name="a", description="d", parameters=params)
    found = [
        fnd(
            "R7",
            "warning",
            "a",
            evidence=[Evidence(field="parameter", parameter=f"p{i % 60}", note="x")],
        )
        for i in range(300)
    ]
    result = summarize(held_with(tool, findings=found))
    assert len(section(result, "R7").rows) == 300
    assert len(reads) <= 60 * 2, len(reads)  # a linear search would read about 9000


# ---------------------------------------------------------------- fixes 3: stored or empty


def test_a_fresh_report_on_a_tool_with_no_description_says_no_description_in_all_three_places():
    from vetlayer.render import to_markdown

    surf = Surface(server_name="s", server_version=None, tools=[Tool(name="a", input_schema={})])
    fresh = build_report(surf, [fnd("R5", "warning", "a")])
    again = Report.model_validate_json(fresh.model_dump_json())
    for report in (fresh, again):
        result = summarize(report)
        [row] = section(result, "R5").rows
        assert row.served.kind == "description" and row.served.text is None
        assert result.tool_sections[0].held and result.tool_sections[0].description is None
        assert "| a | No description |" in to_markdown(report)


def test_a_stored_report_whose_tool_entries_hold_only_a_name_shows_a_dash():
    from vetlayer.render import to_markdown

    stored = Report.model_validate(
        {
            "server": "s",
            "server_version": None,
            "tools": [{"name": "a"}],
            "findings": [fnd("R5", "warning", "a").model_dump()],
            "summary": {"tools": 1, "findings": 1, "critical": 0, "warning": 1, "info": 0},
        }
    )
    result = summarize(stored)
    assert section(result, "R5").rows[0].served.kind == "none"
    assert result.tool_sections[0].held is False
    assert "| a | - |" in to_markdown(stored)


# ---------------------------------------------------------------- fixes 3: what was read


def read_of(names, listed=None):
    report = defined_report(*[ToolReport(name=n, description="d") for n in names])
    if listed is not None:
        report = report.model_copy(
            update={"summary": report.summary.model_copy(update={"tools": listed})}
        )
    result = summarize(report)
    return result.read_sentence, result.read_names


@pytest.mark.parametrize(
    ("names", "listed", "sentence", "shown"),
    [
        ([], None, "No tools.", ()),
        (["a"], None, "The tool name, as the server lists it.", ("a",)),
        (
            ["a", "b", "c"],
            None,
            "The 3 tool names, in the order the server lists them.",
            ("a", "b", "c"),
        ),
        (
            ["a", "b"],
            3,
            "The 2 tool names that look different here, in the order the server lists them.",
            ("a", "b"),
        ),
        (
            ["a", "b", "a"],
            None,
            "The 2 tool names that look different here, in the order the server lists them.",
            ("a", "b"),
        ),
        (
            ["a\x07", "a\x1b", "b"],
            None,
            "The 2 tool names that look different here, in the order the server lists them.",
            ("a", "b"),
        ),
        (["a"], 4, "The 4 tool names look the same here.", ("a",)),
        (["a", "a"], None, "The 2 tool names look the same here.", ("a",)),
        (["a\x07", "a\x1b"], None, "The 2 tool names look the same here.", ("a",)),
        (["\x1b", "\t"], None, "The 2 tool names look the same here.", ("-",)),
    ],
)
def test_what_was_read_says_how_many_names_and_lists_the_distinct_ones(
    names, listed, sentence, shown
):
    assert read_of(names, listed) == (sentence, shown)


def test_a_cut_name_keeps_its_mark_in_the_list_of_names():
    tool = ToolReport(name="a", description="d", capped=["name"])
    assert summarize(defined_report(tool)).read_names == ("a\u2026",)


# ---------------------------------------------------------------- fixes 3: look-ups and keys


def two_parameters(first: str, second: str, d1: str, d2: str) -> ToolReport:
    def make(name, text):
        return ParameterReport(
            name=name, required=False, type="object", description=text, enum=None, capped=[]
        )

    return ToolReport(name="a", description="d", parameters=[make(first, d1), make(second, d2)])


def served_texts(tool: ToolReport, *parameters: str) -> list[str]:
    found = [
        fnd("R6", "warning", "a", evidence=[Evidence(field="parameter", parameter=p, note="x")])
        for p in parameters
    ]
    rows = section(summarize(held_with(tool, findings=found)), "R6").rows
    return [r.served.text.plain for r in rows]


def test_two_free_form_objects_of_one_tool_each_show_their_own_description():
    tool = two_parameters("p1", "p2", "the first object", "the second object")
    assert served_texts(tool, "p1", "p2") == ["the first object", "the second object"]
    assert served_texts(tool, "p2", "p1") == ["the second object", "the first object"]


def test_the_first_of_two_parameters_with_one_name_is_the_one_shown():
    tool = two_parameters("p", "p", "from the first", "from the second")
    assert served_texts(tool, "p", "p") == ["from the first", "from the first"]


# ---------------------------------------------------------------- R9 as a warning, and mixed


def r9_report(*tool_names: str) -> Report:
    """What the real R9 finds on tools with these names (and a good description)."""
    text = "Use this when the customer asks for it at the counter. " * 3
    listed = Surface(
        server_name="bikeshop",
        server_version="1",
        tools=[Tool(name=n, description=text, input_schema={}) for n in tool_names],
    )
    return build_report(listed, [f for f in run(listed) if f.rule == "R9"])


def test_the_r9_and_r11_headings_do_not_say_that_no_other_tool_looks_like_a_write():
    # two tools look like writes; one has a confirmation step, the other an idempotency key
    text = "Use this when the customer asks for it at the counter. " * 3
    listed = Surface(
        server_name="bikeshop",
        server_version="1",
        tools=[
            Tool(name="delete_ticket", description=text, input_schema=_with("idempotency_key")),
            Tool(name="update_ticket", description=text, input_schema=_with("confirm")),
        ],
    )
    result = summarize(build_report(listed, run(listed)), server="bikeshop")
    assert [st.heading for st in result.steps] == [
        "Add a confirmation step to one tool that looks like a write",
        "Make one tool that looks like a write safe to retry",
    ]


def _with(parameter: str) -> dict:
    return {"type": "object", "properties": {parameter: {"type": "string"}}}


def test_r9_with_only_warnings_is_a_warning_step_in_the_same_words():
    result = summarize(r9_report("run_stock_report", "resolve_part", "get_bike"), server="bikeshop")
    assert (result.numbers.critical, result.numbers.warnings) == (0, 2)
    tile = by_id(result, "R9")
    assert (tile.result, tile.result_word, tile.where) == ("warning", "Warning", "2 tools")
    step = step_of(result, "R9")
    assert (step.severity, step.chip) == ("warning", "R9, 2 tools")
    assert step.heading == "Add a confirmation step to 2 tools that look like writes"
    assert (
        result.lead == "Two of bikeshop’s three tools look like writes with no confirmation step."
    )
    assert not section(result, "R9").mixed


def test_r9_with_both_severities_says_how_many_of_each():
    result = summarize(
        r9_report("delete_ticket", "run_stock_report", "resolve_part", "get_bike"),
        server="bikeshop",
    )
    assert (result.numbers.critical, result.numbers.warnings) == (1, 2)
    tile, part = by_id(result, "R9"), section(result, "R9")
    assert tile.result == "critical" and tile.where == part.where == "3 tools, 1 of them critical"
    step = step_of(result, "R9")
    assert (step.severity, step.chip) == ("critical", "R9, 3 tools, 1 of them critical")
    assert step.heading == "Add a confirmation step to 3 tools that look like writes"
    assert (
        result.lead == "Three of bikeshop’s four tools look like writes with no confirmation step."
    )
    assert part.mixed
    assert [(r.tool.plain, r.severity) for r in part.rows] == [
        ("delete_ticket", "critical"),
        ("run_stock_report", "warning"),
        ("resolve_part", "warning"),
    ]


def test_one_critical_and_one_warning():
    result = summarize(r9_report("delete_ticket", "run_stock_report"), server="bikeshop")
    assert by_id(result, "R9").where == "2 tools, 1 of them critical"


def test_a_warning_r9_comes_after_every_critical_rule():
    found = [
        *r9_report("run_a", "run_b", "run_c").findings,
        fnd("R5", "critical", "run_a", evidence=[ev("no words")]),
    ]
    result = summarize(rep(["run_a", "run_b", "run_c"], found), server="s")
    assert [(st.rule_id, st.severity) for st in result.ranked] == [
        ("R5", "critical"),
        ("R9", "warning"),
    ]


def test_r5_with_empty_thin_and_silent_descriptions_says_how_many_of_each():
    found = [
        fnd("R5", "critical", "a", evidence=[ev("no words")]),
        fnd("R5", "warning", "b", evidence=[ev("2 words")]),
        fnd("R5", "warning", "c", evidence=[ev("3 words")]),
        fnd("R5", "info", "d", evidence=[ev("30 words, no when-to-use word")]),
    ]
    result = summarize(rep(["a", "b", "c", "d"], found))
    assert by_id(result, "R5").where == "3 tools, 1 of them critical, 1 info"
    assert step_of(result, "R5").chip == "R5, 3 tools, 1 of them critical"


def test_a_split_is_shown_only_when_it_says_something():
    def where(*found: Finding) -> str:
        return section(summarize(rep(["a", "b"], list(found))), found[0].rule).where

    whole = fnd("R20", "critical", None)
    assert where(whole, fnd("R20", "warning", "a")) == "1 tool"
    assert where(fnd("R20", "critical", "a"), fnd("R20", "warning", "a")) == "1 tool"
    assert where(fnd("R20", "critical", "a"), fnd("R20", "warning", "b")) == (
        "2 tools, 1 of them critical"
    )
    empty = fnd("R5", "critical", "a", evidence=[ev("no words")])
    silent = fnd("R5", "info", "b", evidence=[ev("30 words, no when-to-use word")])
    assert where(empty, silent) == "1 tool, 1 info"


def test_the_split_is_in_the_list_of_our_own_wording():
    assert summary.SOME_CRITICAL in ALL_WORDING


@pytest.mark.parametrize("name", ["RESULT_WORD_AS_CHECKED", "SENTENCE_AS_CHECKED"])
def test_the_wording_of_a_rule_that_checked_in_part_is_in_the_list_of_our_own_wording(name):
    assert getattr(summary, name) in ALL_WORDING


def test_both_formats_show_a_mixed_r9_the_same_way():
    report = r9_report("delete_ticket", "run_stock_report", "resolve_part")
    md, page = to_markdown(report), to_html(report)
    said = "3 tools, 1 of them critical"
    assert f"(R9, {said})" in md and f"| Critical | {said} |" in md
    assert f"\nCritical, {said}\n" in md
    rows = [line.split(" | ")[0] for line in md.splitlines() if "Looks like a write" in line]
    assert [row.rsplit(" ", 1)[1] for row in rows] == ["(critical)", "(warning)", "(warning)"]
    assert f"R9, {said}</span>" in page and f'<span class="scope">{said}</span>' in page


# ---------------------------------------------------------------- only what the list shows

BANNED = re.compile(
    r"without asking|will reject|agents guess|guessing|agents choose|context fills|"
    r"on every turn|too thin|same thing|(?<!like the )same action as",
    re.IGNORECASE,
)


def _banned_in(text: str) -> list[str]:
    return [m.group(0) for m in BANNED.finditer(text)]


def _files_with_a_banned_phrase(paths: list[Path]) -> dict[str, list[str]]:
    hits = {f"{p.parent.name}/{p.name}": _banned_in(p.read_text(encoding="utf-8")) for p in paths}
    return {name: found for name, found in hits.items() if found}


def test_the_reads_and_writes_note_is_read_in_its_new_and_its_old_words():
    for note in (
        "8 tools look like reads and 2 look like writes",
        "8 read tools and 2 write tools",
    ):
        result = summarize(rep(names(11), [r2_finding(note)]), server="shop")
        assert (
            result.lead
            == "shop has eight tools that look like reads and two that look like writes."
        )
    for note in (
        "3 tools look like reads and 1 looks like a write",
        "3 read tools and 1 write tool",
    ):
        result = summarize(rep(names(11), [r2_finding(note)]), server="shop")
        assert (
            result.lead
            == "shop has three tools that look like reads and one that looks like a write."
        )


def test_our_own_wording_says_only_what_the_tool_list_shows():
    assert [(t, _banned_in(t)) for t in ALL_WORDING if _banned_in(t)] == []


def test_rule_messages_and_fixes_say_only_what_the_tool_list_shows():
    fixtures = ROOT / "tests" / "fixtures"
    paths = [fixtures / "bikeshop.json", *surface_fixtures("bad.json")]
    assert len(paths) > 5
    found = []
    for path in paths:
        for finding in run(load_file(path)):
            for text in (finding.message, finding.fix):
                if _banned_in(text):
                    found.append((path.name, finding.rule, text))
    assert found == []


def test_goldens_and_example_reports_hold_none_of_the_phrases():
    paths = [
        *sorted((ROOT / "tests" / "golden").glob("*")),
        *sorted((ROOT / "docs" / "examples").glob("*/report.md")),
    ]
    assert len(paths) >= 8
    assert _files_with_a_banned_phrase(paths) == {}


def test_the_messages_saved_in_the_example_reports_hold_none_of_the_phrases():
    saved = sorted((ROOT / "docs" / "examples").glob("*/report.json"))
    assert len(saved) == 3
    for path in saved:
        for found in json.loads(path.read_text(encoding="utf-8"))["findings"]:
            assert _banned_in(found["message"]) == [] and _banned_in(found["fix"]) == [], path


def test_a_banned_phrase_is_told_for_every_file_even_when_two_share_a_name(tmp_path):
    for host in ("a", "b"):
        (tmp_path / host).mkdir()
        (tmp_path / host / "report.md").write_text("agents guess" if host == "a" else "fine")
    paths = sorted(tmp_path.glob("*/report.md"))
    assert list(_files_with_a_banned_phrase(paths).values()) == [["agents guess"]]
