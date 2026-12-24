"""No served string is held at unbounded length: names are cut at 200 and marked, and every
finding names the held, cut name."""

import json
import random

import pytest

from tests.builders import surface, tool
from tests.test_report_spans import generated
from vetlayer.render import (
    PARAMETER_NAME_LIMIT,
    SERVER_LIMIT,
    TOOL_NAME_LIMIT,
    Report,
    build_report,
)
from vetlayer.report_json import report_json
from vetlayer.rules import Evidence, Finding, doc_url, r6, r7, run
from vetlayer.surface import Surface, Tool

LIMIT = 200


def test_the_limits_are_200():
    assert PARAMETER_NAME_LIMIT == TOOL_NAME_LIMIT == SERVER_LIMIT == LIMIT


def test_a_parameter_name_of_200_is_whole_and_of_201_is_cut_and_marked():
    exact, over = "n" * LIMIT, "m" * (LIMIT + 1)
    held = build_report(surface(tool(properties={exact: {}, over: {}, "s": {}})), []).tools[0]
    assert [p.name for p in held.parameters] == [exact, over[:LIMIT], "s"]
    assert [p.capped for p in held.parameters] == [[], ["name"], []]
    assert held.capped == []


def test_the_name_mark_comes_first_among_a_parameters_marks():
    schema = {"type": "t" * 90, "description": "d" * 600}
    held = build_report(surface(tool(properties={"n" * 300: schema})), []).tools[0]
    assert held.parameters[0].capped == ["name", "type", "description"]


def test_a_tool_name_of_200_is_whole_and_of_201_is_cut_and_marked():
    exact, over = "a" * LIMIT, "b" * (LIMIT + 1)
    report = build_report(surface(tool(name=exact), tool(name=over)), [])
    assert [t.name for t in report.tools] == [exact, over[:LIMIT]]
    assert [t.capped for t in report.tools] == [[], ["name"]]
    assert report.summary.tools == 2


def test_an_entry_is_marked_name_when_any_tool_it_stands_for_had_its_name_cut():
    whole, over = "x" * LIMIT, "x" * LIMIT + "b"
    cut_second = build_report(
        surface(tool(name=whole, description="first"), tool(name=over, description="second")), []
    )
    [entry] = cut_second.tools
    assert (entry.name, entry.description, entry.capped) == (whole, "first", ["name"])
    cut_first = build_report(
        surface(tool(name=over, description="first"), tool(name=whole, description="second")), []
    )
    [entry] = cut_first.tools
    assert (entry.description, entry.capped) == ("first", ["name"])
    equal = build_report(
        surface(tool(name=whole, description="first"), tool(name=whole, description="second")), []
    )
    [entry] = equal.tools
    assert (entry.description, entry.capped) == ("first", [])


def test_parameter_keys_sharing_their_first_200_characters_are_held_apart():
    exact, over = "k" * LIMIT, "k" * LIMIT + "z"
    held = build_report(surface(tool(properties={exact: {}, over: {}})), []).tools[0]
    assert [p.name for p in held.parameters] == [exact, exact]
    assert [p.capped for p in held.parameters] == [[], ["name"]]


def test_the_name_mark_comes_first_among_a_tools_marks():
    t = tool(name="n" * 300, description="d" * 2500, properties={f"p{i}": {} for i in range(51)})
    assert build_report(surface(t), []).tools[0].capped == ["name", "description", "parameters"]


def test_the_server_name_and_version_are_cut_at_200_and_named_in_capped():
    exact, over = "s" * LIMIT, "v" * (LIMIT + 1)
    plain = build_report(Surface(server_name=exact, server_version=exact, tools=[]), [])
    assert (plain.server, plain.server_version, plain.capped) == (exact, exact, [])
    both = build_report(Surface(server_name=over, server_version=over, tools=[]), [])
    assert both.server == over[:LIMIT] == both.server_version[:LIMIT]
    assert len(both.server_version) == LIMIT
    assert both.capped == ["server", "server_version"]
    version = build_report(Surface(server_name="x", server_version=over, tools=[]), [])
    assert version.capped == ["server_version"]
    name = build_report(Surface(server_name=over, server_version="1", tools=[]), [])
    assert name.capped == ["server"]


def test_report_fields_put_capped_after_the_server_version_and_a_report_without_it_loads():
    assert list(Report.model_fields) == [
        "server",
        "server_version",
        "capped",
        "tools",
        "findings",
        "summary",
    ]
    document = json.loads(report_json(build_report(surface(tool()), [])))
    assert document["capped"] == []
    del document["capped"]
    assert Report.model_validate_json(json.dumps(document)).capped == []


def test_findings_about_a_long_named_parameter_carry_the_held_name():
    name = "q" * 300
    t = tool(
        properties={
            name: {"type": "string", "description": "Mode: fast, slow"},
            "o" * 300: {"type": "object"},
        }
    )
    surf = surface(t)
    found = [*r7.RULE.check(surf), *r6.RULE.check(surf)]
    assert {f.rule for f in found} == {"R6", "R7"}
    report = build_report(surf, found)
    held = report.tools[0].parameters
    assert [p.name for p in held] == [name[:LIMIT], ("o" * 300)[:LIMIT]]
    for f in report.findings:
        [item] = f.evidence
        assert item.parameter in {p.name for p in held}
    r7_found = next(f for f in report.findings if f.rule == "R7")
    item = r7_found.evidence[0]
    assert item.parameter == held[0].name
    assert item.start is not None and item.end is not None
    assert held[0].description[item.start : item.end] == "fast, slow"


def test_a_finding_about_a_long_named_tool_names_the_held_tool():
    name = "delete_" + "t" * 300
    surf = surface(tool(name=name, properties={"id": {"type": "string"}}))
    report = build_report(surf, run(surf))
    assert report.findings
    for f in report.findings:
        assert f.tool == report.tools[0].name == name[:LIMIT]
        for item in f.evidence:
            assert item.tool in (None, name[:LIMIT])


def _finding(*items, tool_name):
    return Finding(
        rule="R4",
        severity="info",
        tool=tool_name,
        message="m",
        doc=doc_url("R4"),
        evidence=list(items),
    )


def test_tools_sharing_their_first_200_characters_make_one_entry():
    first, second = "a" * LIMIT + "1", "a" * LIMIT + "2"
    surf = surface(
        tool(name=first, description="one description"),
        tool(name=second, description="another text"),
    )
    span = Evidence(field="description", start=0, end=3, note="n")
    report = build_report(surf, [_finding(span, tool_name=second)])
    assert [t.name for t in report.tools] == ["a" * LIMIT]
    assert report.tools[0].description == "one description"
    assert report.findings[0].tool == "a" * LIMIT
    assert report.findings[0].evidence[0].start is None
    assert report.summary.tools == 2


def test_tools_sharing_their_first_200_characters_and_a_description_keep_the_span():
    first, second = "a" * LIMIT + "1", "a" * LIMIT + "2"
    surf = surface(
        tool(name=first, description="same description"),
        tool(name=second, description="same description"),
    )
    span = Evidence(field="description", start=0, end=3, note="n")
    report = build_report(surf, [_finding(span, tool_name=second)])
    kept = report.findings[0].evidence[0]
    assert (kept.start, kept.end) == (0, 3)


def test_a_name_span_is_kept_only_inside_the_held_name_and_the_prefix_agrees():
    name = "w" * 300
    surf = surface(tool(name=name))
    inside = Evidence(field="name", start=0, end=LIMIT, note="n")
    past = Evidence(field="name", start=0, end=LIMIT + 1, note="n")
    report = build_report(surf, [_finding(inside, past, tool_name=name)])
    kept, dropped = report.findings[0].evidence
    assert (kept.start, kept.end) == (0, LIMIT)
    assert (dropped.start, dropped.end) == (None, None)
    differing = surface(tool(name="x" * 300), tool(name="x" * 250 + "y" * 50))
    again = build_report(differing, [_finding(inside, tool_name="x" * 300)])
    assert again.findings[0].evidence[0].start is None


def test_the_budget_counts_the_held_parameter_name(monkeypatch):
    import vetlayer.render as render

    monkeypatch.setattr(render, "TOOL_CHARGE", 0)
    t = tool(description="d", properties={"n" * 300: {"type": "string"}})
    defined = render._define(t)
    assert render._definition_length(defined) == 1 + LIMIT + len("string")
    monkeypatch.setattr(render, "TEXT_BUDGET", 1 + LIMIT + len("string"))
    kept = build_report(surface(t), []).tools[0]
    assert [p.name for p in kept.parameters] == ["n" * LIMIT]
    assert kept.parameters[0].capped == ["name"]
    monkeypatch.setattr(render, "TEXT_BUDGET", LIMIT)
    short = build_report(surface(t), []).tools[0]
    assert short.parameters == [] and short.capped == ["parameters"]


def test_the_name_mark_survives_the_budget_cut(monkeypatch):
    import vetlayer.render as render

    monkeypatch.setattr(render, "TOOL_CHARGE", 0)
    monkeypatch.setattr(render, "TEXT_BUDGET", 10)
    t = tool(name="n" * 300, description="d" * 50)
    held = build_report(surface(t), []).tools[0]
    assert held.capped == ["name", "description"]


def test_a_cut_parameter_name_keeps_its_name_mark_when_the_budget_cuts_its_description(
    monkeypatch,
):
    import vetlayer.render as render

    monkeypatch.setattr(render, "TOOL_CHARGE", 0)
    t = tool(properties={"n" * 300: {"description": "d" * 50}})
    full = render._definition_length(render._define(t))
    assert full == LIMIT + 50
    monkeypatch.setattr(render, "TEXT_BUDGET", LIMIT + 20)
    [p] = build_report(surface(t), []).tools[0].parameters
    assert p.name == "n" * LIMIT
    assert len(p.description) == 20
    assert p.capped == ["name", "description"]


# ------------------------------------------------------------------ a walk over the printed JSON


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for member in node:
            yield from _strings(member)
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)


def _marker(rng: random.Random, label: str) -> str:
    letters = "abcdefghijklmnopqrstuvwxyz"
    return label + "".join(rng.choice(letters) for _ in range(5000 - len(label)))


def _hostile(seed: int):
    rng = random.Random(seed)
    base = generated(seed)
    marks = {
        label: _marker(rng, label)
        for label in (
            "server",
            "version",
            "toolname",
            "writename",
            "paramname",
            "objname",
            "listname",
            "type",
            "description",
            "enum",
            "required",
            "paramdesc",
        )
    }
    long_tool = {
        "name": marks["toolname"],
        "description": marks["description"],
        "inputSchema": {
            "type": "object",
            "properties": {
                marks["paramname"]: {
                    "type": marks["type"],
                    "description": marks["paramdesc"],
                    "enum": [marks["enum"], "ok"],
                },
                marks["objname"]: {"type": "object"},
                marks["listname"]: {"type": "string", "description": "Mode: fast, slow"},
            },
            "required": [marks["required"], marks["paramname"]],
        },
    }
    write = {
        "name": "delete_" + marks["writename"],
        "description": "",
        "inputSchema": {"type": "object", "properties": {marks["objname"]: {"type": "object"}}},
    }
    surf = Surface(
        server_name=marks["server"],
        server_version=marks["version"],
        tools=[*base.tools, Tool.model_validate(long_tool), Tool.model_validate(write)],
    )
    return surf, marks


@pytest.mark.parametrize("seed", range(0, 160, 8))
def test_no_served_string_is_printed_at_full_length(seed):
    surf, marks = _hostile(seed)
    report = build_report(surf, run(surf))
    text = report_json(report)
    document = json.loads(text)
    assert any(f["rule"] in ("R6", "R7") for f in document["findings"])
    for value in _strings(document):
        assert len(value) <= 2000
    for f in document["findings"]:
        assert len(f["message"]) < 500
    for label, mark in marks.items():
        assert mark not in text, label
        assert mark not in report_json(Report.model_validate_json(text))
