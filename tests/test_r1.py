"""R1: tools are tasks, not endpoints."""

import re
from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.finding import Evidence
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
    pytest.param(named("get_tickets"), None, id="1-of-1-below-floor-silent"),
    pytest.param(
        named("get_tickets", "find_customer_by_phone"), None, id="1-of-2-below-floor-silent"
    ),
    pytest.param(named("get_tickets", "list_parts"), None, id="2-of-2-below-floor-silent"),
    pytest.param(
        named("get_tickets", "list_parts", "find_bike_owner"), None, id="2-of-3-below-floor-silent"
    ),
    pytest.param(
        named("get_tickets", "list_parts", "delete_ticket", "post_ticket_comments"),
        (3, 4),
        id="3-of-4-fires",
    ),
    pytest.param(
        named("get_tickets", "list_parts", "delete_ticket", "put_ticket_by_id"),
        (4, 4),
        id="4-of-4-fires",
    ),
    pytest.param(
        named("get_tickets", "list_parts", "post_ticket_comments", "plan_repair"),
        None,
        id="2-of-4-is-half-silent",
    ),
    pytest.param(
        named("get_tickets", "list_parts", "delete_ticket"), None, id="3-of-3-below-floor-silent"
    ),
    pytest.param(
        named("get_ticket", "get_ticket", "get_ticket", "get_ticket"),
        (4, 4),
        id="four-repeats-of-one-name-fire-as-4-of-4",
    ),
    pytest.param(named("find_ticket_by_problem"), None, id="0-of-1-below-floor-silent"),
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
    pytest.param(named("getTickets", "listParts", "deleteTicketById"), None, id="camel-case-small"),
    pytest.param(
        named("getTickets", "listParts", "deleteTicketById", "putPartById"),
        (4, 4),
        id="camel-case-fires",
    ),
    pytest.param(
        named("get-tickets", "put-ticket-by-id", "search-parts"), None, id="hyphenated-small"
    ),
    pytest.param(
        named("get-tickets", "put-ticket-by-id", "search-parts", "get-parts"),
        (3, 4),
        id="hyphenated-fires",
    ),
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
    pytest.param(named("", "", "get_x", "get_y"), None, id="empty-names"),
    pytest.param(
        named("", "get_x", "get_y", "list_z"), (3, 4), id="empty-names-do-not-dilute-or-count"
    ),
    pytest.param(
        named("find_ticket_by_problem", "plan_repair", "book_slot", "weigh_options"),
        None,
        id="0-of-4-silent",
    ),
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
    (found,) = RULE.check(
        surface(*named("get_tickets", "list_parts", "delete_ticket", "post_ticket_comments"))
    )
    assert found.message == (
        "3 of 4 tools are named like REST endpoints (verb_noun or verb_noun_by_id): design "
        "tools around the tasks an agent carries out, not one per endpoint"
    )


def test_message_stays_short_for_any_counts():
    (found,) = RULE.check(surface(*(tool(f"get_t{n}") for n in range(100000))))
    assert len(found.message) <= 200
    assert "\n" not in found.message


def test_no_tool_text_in_the_message():
    odd = tool("get_SECRET", "SECRET").model_copy(update={"title": "SECRET"})
    (found,) = RULE.check(surface(odd, *named("get_a", "get_b", "get_c")))
    assert "SECRET" not in found.message


def test_smallest_firing_surface_has_four_tools():
    firing = [n for n in range(7) if RULE.check(surface(*(tool(f"get_part{i}") for i in range(n))))]
    assert firing == [4, 5, 6]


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


def test_row_ids_state_the_real_counts():
    checked = 0
    for row in ROWS:
        found = re.match(r"^(\d+)-of-(\d+)-", row.id)
        if not found:
            continue
        tools = row.values[0]
        matches, total = int(found.group(1)), int(found.group(2))
        assert sum(1 for t in tools if mirrors_endpoint(t.name)) == matches, row.id
        assert len(tools) == total, row.id
        checked += 1
    assert checked


def endpoint_items(*names):
    return [Evidence(tool=n, field="name", note="named like a REST endpoint") for n in names]


def test_evidence_names_each_endpoint_like_tool_on_the_bike_shop():
    (found,) = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert found.evidence == endpoint_items(
        "get_tickets",
        "list_tickets",
        "get_ticket_by_id",
        "post_tickets",
        "put_ticket_by_id",
        "delete_ticket",
        "get_customers",
        "get_customer_by_id",
    )
    assert len(found.evidence) == 8  # the count in the message


def test_evidence_on_the_bad_fixture_keeps_surface_order():
    (found,) = RULE.check(load_file(FIXTURES / "r1" / "bad.json"))
    assert found.evidence == endpoint_items(
        "get_ticket",
        "list_customers",
        "get_part",
        "post_estimate",
        "put_ticket_by_id",
        "delete_part",
    )


def test_evidence_carries_the_name_as_served():
    names = ["get_tickets\u202e", "list_x", "get_y", "post_z"]
    (found,) = RULE.check(surface(*(tool(n) for n in names)))
    assert [e.tool for e in found.evidence] == names
    assert all((e.start, e.end) == (None, None) for e in found.evidence)


def test_the_fix_is_the_exact_text_of_the_message_tail():
    [found] = RULE.check(load_file(FIXTURES / "r1" / "bad.json"))
    assert found.fix == "design tools around the tasks an agent carries out, not one per endpoint"
