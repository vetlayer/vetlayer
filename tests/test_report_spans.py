"""No evidence span of a report can index past the text the report holds.

Seeded surfaces full of hostile text (control characters, lone surrogates, bidi and zero-width
characters, very long strings, repeated tool names, schemas that are not what they should be,
long parameter lists) go through every rule and `build_report`; each span that is still there
indexes the held text, and every span that cannot is null.
"""

import random

import vetlayer.render as render
from vetlayer.render import Report, build_report
from vetlayer.report_json import report_json
from vetlayer.rules import RULES, Evidence, Finding, doc_url, run
from vetlayer.surface import Surface, Tool

SURFACES = 160
READS = ["get", "list", "search", "find", "fetch"]
WRITES = ["delete", "post", "put", "update", "create", "remove", "send", "overwrite"]
NOUNS = ["ticket", "bike", "note", "part", "visit", "customer"]
HOSTILE = [
    "\x00",
    "\x1b[2K\x07",
    "\r\n\t",
    "a\ud800b",
    "\udfff",
    "\ud83d\ude00",
    "\u202e",
    "\u2066",
    "\u200b\u200d",
    "\u2028\u2029",
    "\u0130",
    "\ufeff",
    "e\u0301",
]
DESCRIPTIONS = [
    "",
    "Deletes the ticket.",
    "Get a ticket.",
    "Use this when the agent needs one ticket, not a list; use list_tickets for a list.",
    "Sends a message to the customer, only after the visit is booked and the part is ordered.",
    "Restore the note. Status: one of open, closed, pending.",
    "A ticket.",
]
LISTINGS = [
    "Status: one of open, closed, pending.",
    "Allowed values: red, green, blue.",
    "One of: asc, desc.",
    "Either low or high.",
]
PARAMETER_TYPES = ["string", "integer", "object", "array", "boolean", ["string", "null"], None]


def hostile(rng: random.Random, text: str) -> str:
    """`text` with hostile pieces spliced in at random places."""
    for _ in range(rng.randint(0, 3)):
        at = rng.randint(0, len(text))
        text = text[:at] + rng.choice(HOSTILE) + text[at:]
    return text


def description(rng: random.Random) -> str:
    text = rng.choice(DESCRIPTIONS)
    if rng.random() < 0.4:
        text += " " + rng.choice(LISTINGS)
    if rng.random() < 0.15:
        text = "pad " * rng.randint(500, 800) + text
    return hostile(rng, text) if rng.random() < 0.5 else text


def schema(rng: random.Random):
    roll = rng.random()
    if roll < 0.08:
        return rng.choice(["string", None, 3, ["object"]])
    out: dict = {}
    kind = rng.choice(PARAMETER_TYPES)
    if kind is not None:
        out["type"] = kind
    if rng.random() < 0.8:
        out["description"] = description(rng)
    if rng.random() < 0.15:
        out["enum"] = rng.sample(["a", "b", 1, None, True], rng.randint(1, 4))
    return out


def properties(rng: random.Random):
    roll = rng.random()
    if roll < 0.05:
        return rng.choice([[], "x", None, 4])
    count = rng.choice([0, 1, 2, 3, 5, 8, 60])
    return {
        hostile(rng, f"{rng.choice(NOUNS)}_{n}") if rng.random() < 0.3 else f"p{n}": schema(rng)
        for n in range(count)
    }


def tool(rng: random.Random, taken: list[str], reads: float) -> Tool:
    if taken and rng.random() < 0.2:
        name = rng.choice(taken)
    else:
        verb = rng.choice(READS if rng.random() < reads else WRITES)
        name = f"{verb}_{rng.choice(NOUNS)}"
        if rng.random() < 0.3:
            name += "_by_id"
        if rng.random() < 0.2:
            name = hostile(rng, name)
        if rng.random() < 0.03:
            name = rng.choice(["", "wRite", "x" * 300])
    taken.append(name)
    props = properties(rng)
    required = [k for k in props if rng.random() < 0.3] if isinstance(props, dict) else "p0"
    if rng.random() < 0.05:
        required = rng.choice([None, 7, ["nope", 1]])
    annotations = rng.choice([None, None, {"destructiveHint": True}, {"readOnlyHint": True}, 5])
    return Tool(
        name=name,
        description=description(rng),
        inputSchema={"type": "object", "properties": props, "required": required},
        annotations=annotations if isinstance(annotations, dict | None) else None,
    )


def overlong(surf: Surface) -> list[Finding]:
    """Findings no rule makes: spans that end past the text they point into."""
    first = surf.tools[0]
    items = [
        Evidence(field="name", start=0, end=len(first.name) + 3, note="past the name"),
        Evidence(field="description", start=0, end=len(first.description) + 5, note="past it"),
    ]
    return [
        Finding(
            rule="R4", severity="info", tool=first.name, message="m", doc=doc_url("R4")
        ).model_copy(update={"evidence": [item]})
        for item in items
    ]


def generated(seed: int) -> Surface:
    rng = random.Random(seed)
    reads = rng.choice([0.5, 0.85, 0.95])
    taken: list[str] = []
    count = rng.choice([1, 2, 4, 6, 10, 18, 30])
    return Surface(tools=[tool(rng, taken, reads) for _ in range(count)])


def held_value(report: Report, owner: str, item) -> str | None:
    """The report's text that `item` indexes, or None when the report does not hold it."""
    target = next((t for t in report.tools if t.name == owner), None)
    if target is None:
        return None
    if item.field == "name":
        return target.name
    if item.field == "description":
        return target.description
    kept = next((p for p in target.parameters if p.name == item.parameter), None)
    return None if kept is None else kept.description


def raw_values(surf: Surface, owner: str, item) -> set[str]:
    """What every tool of that cleaned name served for the field `item` indexes."""
    values: set[str] = set()
    for t in surf.tools:
        if render._text(t.name) != owner:
            continue
        if item.field == "name":
            values.add(t.name)
        elif item.field == "description":
            values.add(t.description)
        else:
            props = t.input_schema.get("properties")
            if isinstance(props, dict):
                values.update(
                    render._raw_text(s)
                    for k, s in props.items()
                    if isinstance(k, str) and render._text(k) == item.parameter
                )
    return values


def test_every_span_of_a_report_indexes_the_text_the_report_holds(monkeypatch):
    rules_seen: set[str] = set()
    kept = nulled = 0
    for seed in range(SURFACES):
        surf = generated(seed)
        if seed % 4 == 0:
            monkeypatch.setattr(render, "TEXT_BUDGET", 300 + seed * 20)
        else:
            monkeypatch.undo()
        by_rules = run(surf)
        rules_seen.update(f.rule for f in by_rules)
        findings = [*by_rules, *overlong(surf)]
        for found in findings:
            for item in found.evidence:
                if item.start is not None:
                    assert item.field in ("name", "description", "parameter")
                    assert item.field != "parameter" or item.parameter is not None
                    assert 0 <= item.start < item.end
        report = build_report(surf, findings)
        for found in [*report.findings, *(f for t in report.tools for f in t.findings)]:
            for item in found.evidence:
                if item.field in ("required", "annotations", "surface") or (
                    item.field == "parameter" and item.parameter is None
                ):
                    assert item.start is None and item.end is None
                    continue
                if item.start is None:
                    continue
                owner = item.tool if item.tool is not None else found.tool
                value = held_value(report, owner, item)
                assert value is not None, (seed, item)
                assert 0 <= item.start < item.end <= len(value), (seed, item)
                # A kept span indexes the same text in every tool served under that name.
                served = raw_values(surf, owner, item)
                assert len(served) == 1, (seed, item)
                assert next(iter(served))[: item.end] == value[: item.end], (seed, item)
                kept += 1
        assert Report.model_validate_json(report_json(report)) == report
        for raw, cleaned in zip(findings, report.findings, strict=True):
            for before, after in zip(raw.evidence, cleaned.evidence, strict=True):
                nulled += before.start is not None and after.start is None
    assert rules_seen == {rule.id for rule in RULES}
    assert kept > 100
    assert nulled > 100
