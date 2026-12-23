"""R1: tools are tasks, not endpoints."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.r1 import RULE
from vetlayer.rules.words import mirrors_endpoint
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def named(*names):
    return [tool(n) for n in names]


def message(matches, total):
    return (
        f"{matches} of {total} tools are named like REST endpoints (verb_noun or verb_noun_by_id): "
        "design tools around the tasks an agent carries out, not one per endpoint"
    )


ROWS = [
    pytest.param([], None, id="no-tools"),
    pytest.param(named("get_tickets"), (1, 1), id="1-of-1-fires"),
    pytest.param(named("get_tickets", "find_customer_by_phone"), None, id="1-of-2-is-half-silent"),
    pytest.param(named("get_tickets", "list_parts", "find_bike_owner"), (2, 3), id="2-of-3-fires"),
    pytest.param(named("find_ticket_by_problem"), None, id="0-of-1-silent"),
    pytest.param(
        named(*(f"get_part{n}" for n in range(5)), *(f"find_part_for_{n}_job" for n in range(5))),
        None,
        id="5-of-10-silent",
    ),
    pytest.param(
        named(*(f"get_part{n}" for n in range(6)), *(f"find_part_for_{n}_job" for n in range(4))),
        (6, 10),
        id="6-of-10-fires",
    ),
    pytest.param(
        named(*(f"delete_part{n}" for n in range(8)), "post_ticket_comments"),
        (8, 9),
        id="8-of-9-fires",
    ),
    pytest.param(named("getTickets", "listParts", "deleteTicketById"), (3, 3), id="camel-case"),
    pytest.param(named("get-tickets", "put-ticket-by-id", "search-parts"), (2, 3), id="hyphenated"),
    pytest.param(
        named("post_ticket_comments", "search_tickets", "get", "get_ticket_by_name"),
        None,
        id="almost-matches",
    ),
    pytest.param(
        named("ticket_get", "get_ticket_by_id_v2", "propose_get_ticket", "get_ticket_by"),
        None,
        id="more-almost-matches",
    ),
    pytest.param(named("", "", "get_x"), None, id="empty-names"),
    pytest.param(
        named("get_ticket", "get_ticket", "get_ticket", "find_ticket_by_problem", "search_parts"),
        (3, 5),
        id="counts-tools-not-distinct-names",
    ),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_mirror_table(tools, expected):
    findings = RULE.check(surface(*tools))
    if expected is None:
        assert findings == []
        return
    (found,) = findings
    assert found.tool is None
    assert found.severity == "critical"
    assert found.message == message(*expected)


def test_message_is_fixed_text_plus_counts():
    (found,) = RULE.check(surface(*named("get_tickets", "list_parts", "find_bike_owner")))
    assert found.message == (
        "2 of 3 tools are named like REST endpoints (verb_noun or verb_noun_by_id): design "
        "tools around the tasks an agent carries out, not one per endpoint"
    )


def test_message_stays_short_for_any_counts():
    (found,) = RULE.check(surface(*(tool(f"get_t{n}") for n in range(100000))))
    assert len(found.message) <= 200
    assert "\n" not in found.message


def test_no_tool_text_in_the_message():
    odd = tool("get_SECRET", "SECRET").model_copy(update={"title": "SECRET"})
    (found,) = RULE.check(surface(odd))
    assert "SECRET" not in found.message


def test_fixtures():
    bad = load_file(FIXTURES / "r1" / "bad.json")
    (found,) = RULE.check(bad)
    assert (found.tool, found.severity) == (None, "critical")
    matches = sum(1 for t in bad.tools if mirrors_endpoint(t.name))
    assert matches * 2 > len(bad.tools)
    clean = load_file(FIXTURES / "r1" / "clean.json")
    assert RULE.check(clean) == []
    matches = sum(1 for t in clean.tools if mirrors_endpoint(t.name))
    assert (matches, len(clean.tools)) == (4, 8)
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []


def test_bikeshop_mirrors_endpoints_in_eight_of_nine_tools():
    shop = load_file(FIXTURES / "bikeshop.json")
    mirrored = [t.name for t in shop.tools if mirrors_endpoint(t.name)]
    assert len(shop.tools) == 9
    assert len(mirrored) == 8
    assert "post_ticket_comments" not in mirrored
    (found,) = RULE.check(shop)
    assert found.message == message(8, 9)
