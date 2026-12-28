"""The recording rules' fixture files: the counts a rule reads, as JSON, in the shape of
`Recorded`. They hold counts and bike-shop tool names; an error of R8 also has the
message its words were counted from, which no rule is given."""

import json
from pathlib import Path

from vetlayer.rules.recorded import Answer, ErrorFact, Recorded

FIXTURES = Path(__file__).resolve().parent / "fixtures"
# Their fixture folders hold counts, not tool lists, so the tests of tool lists leave them out.
RECORDING_RULES = frozenset({"r8", "r12", "r14"})


def surface_fixtures(name: str) -> list[Path]:
    """The `<rule>/<name>` files that hold a tool list."""
    return sorted(p for p in FIXTURES.glob(f"*/{name}") if p.parent.name not in RECORDING_RULES)


def recorded_from(data: dict) -> Recorded:
    return Recorded(
        sessions=list(data["sessions"]),
        answers=[Answer(c["tool"], c["bytes"]) for c in data["calls"]],
        errors=[ErrorFact(*(e[field] for field in ErrorFact._fields)) for e in data["errors"]],
    )


def load(rule: str, name: str) -> Recorded:
    return recorded_from(json.loads((FIXTURES / rule / f"{name}.json").read_text("utf-8")))
