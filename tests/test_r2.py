"""R2: a direct tool only where a record moves."""

from pathlib import Path

import pytest
from builders import surface, tool

from vetlayer.rules.finding import Evidence
from vetlayer.rules.r2 import RATIO, RULE
from vetlayer.rules.words import CALIBRATED_WRITE_WORDS, read_indicator, write_indicator
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def reads(count):
    return [tool(f"get_thing_{n}") for n in range(count)]


def writes(count):
    return [tool(f"create_thing_{n}") for n in range(count)]


def message(read_count, write_count):
    looks = "1 looks like a write" if write_count == 1 else f"{write_count} look like writes"
    return (
        f"{read_count} tools look like reads and {looks}, three to one or more: fold the "
        "reads into a few broad search tools with filters, and keep one tool per write"
    )


ROWS = [
    pytest.param(reads(3) + writes(1), (3, 1), id="3-reads-1-write-fires"),
    pytest.param(reads(2) + writes(1), None, id="2-1-silent"),
    pytest.param(reads(5) + writes(2), None, id="5-2-silent"),
    pytest.param(reads(6) + writes(2), (6, 2), id="6-2-fires"),
    pytest.param(reads(9) + writes(3), (9, 3), id="9-3-fires"),
    pytest.param(reads(8) + writes(3), None, id="8-3-silent"),
    pytest.param(reads(7) + writes(2), (7, 2), id="7-2-fires-above-three-to-one"),
    pytest.param(reads(4) + writes(0), None, id="no-writes-silent"),
    pytest.param([], None, id="no-tools"),
    pytest.param(writes(2), None, id="only-writes"),
    pytest.param(
        [tool(f"ticket_{n}", "Lists open tickets.") for n in range(3)]
        + [tool("ticket_note", "Adds a note.")],
        (3, 1),
        id="reads-by-description-only",
    ),
    pytest.param(
        reads(3)
        + [tool("propose_create_ticket"), tool("confirm_create_ticket"), tool("propose_get_x")]
        + writes(1),
        (3, 1),
        id="protocol-tools-are-neither-and-writes-still-counted",
    ),
    pytest.param(
        reads(2)
        + [tool("propose_get_a"), tool("confirm_get_b"), tool("propose_get_c")]
        + writes(1),
        None,
        id="protocol-tools-are-not-reads",
    ),
    pytest.param(
        reads(2)
        + [tool("ticket_status"), tool("estimate_totals", "Totals of a ticket.")]
        + writes(1),
        None,
        id="tools-with-no-verb-are-not-reads",
    ),
    pytest.param(
        reads(3) + [tool("propose_delete_ticket"), tool("confirm_pay_invoice")],
        None,
        id="protocol-tools-are-not-writes",
    ),
]


@pytest.mark.parametrize(("tools", "expected"), ROWS)
def test_ratio_table(tools, expected):
    findings = RULE.check(surface(*tools))
    if expected is None:
        assert findings == []
        return
    (found,) = findings
    assert found.tool is None
    assert found.severity == "warning"
    assert found.message == message(*expected)


def test_ratio_is_three():
    assert RATIO == 3


def test_message_is_fixed_text_plus_counts():
    (found,) = RULE.check(surface(*reads(6), *writes(2)))
    assert found.message == (
        "6 tools look like reads and 2 look like writes, three to one or more: fold the reads "
        "into a few broad search tools with filters, and keep one tool per write"
    )


def test_message_is_singular_for_one_write_tool():
    (found,) = RULE.check(surface(*reads(3), *writes(1)))
    assert found.message.startswith("3 tools look like reads and 1 looks like a write, ")


def test_message_stays_short_for_any_counts():
    (found,) = RULE.check(surface(*reads(100000), *writes(1000)))
    assert len(found.message) <= 200
    assert "\n" not in found.message


def test_no_tool_text_in_the_message():
    odd = tool("get_SECRET", "SECRET read").model_copy(update={"title": "SECRET"})
    (found,) = RULE.check(surface(odd, odd, odd, *writes(1)))
    assert "SECRET" not in found.message


def counts(loaded):
    return (
        sum(1 for t in loaded.tools if read_indicator(t.name, t.description, t.annotations)),
        sum(1 for t in loaded.tools if write_indicator(t.name, t.description, t.annotations)),
    )


def test_fixtures():
    bad = load_file(FIXTURES / "r2" / "bad.json")
    (found,) = RULE.check(bad)
    assert (found.tool, found.severity, found.message) == (None, "warning", message(6, 2))
    assert counts(bad) == (6, 2)
    clean = load_file(FIXTURES / "r2" / "clean.json")
    assert RULE.check(clean) == []
    assert len(clean.tools) == 7
    assert counts(clean) == (5, 2)


def test_bikeshop_has_five_reads_and_four_writes_so_r2_is_silent():
    shop = load_file(FIXTURES / "bikeshop.json")
    read_count = sum(1 for t in shop.tools if read_indicator(t.name, t.description, t.annotations))
    write_count = sum(
        1 for t in shop.tools if write_indicator(t.name, t.description, t.annotations)
    )
    assert (read_count, write_count) == (5, 4)
    assert RULE.check(shop) == []
    assert RULE.check(load_file(FIXTURES / "bikeshop_clean.json")) == []


def neutral(count, annotations):
    return [tool(f"item_tool_{n}", annotations=annotations) for n in range(count)]


def test_counts_follow_annotations():
    # No tool has a verb in its name: the split exists only in the annotations.
    tools = neutral(6, {"readOnlyHint": True}) + neutral(2, {"destructiveHint": True})
    (found,) = RULE.check(surface(*tools))
    assert found.message == message(6, 2)


def test_annotations_can_clear_the_ratio():
    tools = reads(6) + [
        tool(f"create_thing_{n}", annotations={"readOnlyHint": True}) for n in range(2)
    ]
    # The "writes" are annotated read-only: 8 reads, no writes.
    assert RULE.check(surface(*tools)) == []
    tools = reads(6) + writes(2) + [tool("get_x", annotations={"destructiveHint": True})] * 3
    # Three read-looking tools are destructive: 6 reads, 5 writes.
    assert RULE.check(surface(*tools)) == []


def test_annotations_can_trigger_the_ratio():
    tools = reads(3) + [tool("order_tool", annotations={"destructiveHint": True})]
    (found,) = RULE.check(surface(*tools))
    assert found.message == message(3, 1)


def test_idempotent_hint_leaves_a_write_found_by_its_name_counted():
    tools = reads(3) + [tool("delete_order", annotations={"idempotentHint": True})]
    (found,) = RULE.check(surface(*tools))
    assert found.message.startswith("3 tools look like reads and 1 looks like a write")


def test_protocol_tools_count_only_through_their_annotations():
    read_hinted = tool("propose_x", annotations={"readOnlyHint": True})
    write_hinted = tool("confirm_x", annotations={"destructiveHint": True})
    unhinted = [tool("propose_y"), tool("confirm_y"), tool("confirm_z", annotations={})]
    assert RULE.check(surface(*reads(2), *unhinted, write_hinted)) == []
    (found,) = RULE.check(surface(*reads(2), read_hinted, write_hinted))
    assert found.message == message(3, 1)
    assert RULE.check(surface(*reads(2), read_hinted, *unhinted)) == []


@pytest.mark.parametrize("word", sorted(CALIBRATED_WRITE_WORDS))
def test_each_calibrated_verb_counts_as_a_write(word):
    (found,) = RULE.check(surface(*reads(3), tool(f"{word}_thing")))
    assert found.message == message(3, 1)


def test_export_does_not_count_unless_a_destructive_hint_makes_it_a_write():
    assert RULE.check(surface(*reads(3), tool("export_tickets"))) == []
    assert RULE.check(surface(*reads(3), tool("ticket_tool", "Exports tickets."))) == []
    hinted = tool("export_tickets", annotations={"destructiveHint": True})
    (found,) = RULE.check(surface(*reads(3), hinted))
    assert found.message == message(3, 1)


def test_name_containing_write_counts_as_a_write():
    (found,) = RULE.check(surface(*reads(3), tool("overwrite_file")))
    assert found.message == message(3, 1)


def test_odd_annotation_values_give_no_signal():
    odd = {"readOnlyHint": "true", "destructiveHint": 1}
    assert RULE.check(surface(*reads(3), tool("create_x", annotations=odd))) != []
    assert RULE.check(surface(*reads(3), tool("item_tool", annotations=odd))) == []


def test_evidence_counts_reads_and_writes_on_the_bad_fixture():
    (found,) = RULE.check(load_file(FIXTURES / "r2" / "bad.json"))
    assert found.evidence == [
        Evidence(field="surface", note="6 tools look like reads and 2 look like writes")
    ]


def test_evidence_uses_the_singular_for_one_write_tool():
    (found,) = RULE.check(surface(*reads(3), *writes(1)))
    assert found.evidence == [
        Evidence(field="surface", note="3 tools look like reads and 1 looks like a write")
    ]


def test_the_fix_is_the_exact_text_of_the_message_tail():
    [found] = RULE.check(load_file(FIXTURES / "r2" / "bad.json"))
    assert found.fix == (
        "fold the reads into a few broad search tools with filters, and keep one tool per write"
    )
