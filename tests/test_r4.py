"""R4: do not ship the same action under two names."""

import time
from pathlib import Path

import pytest

from vetlayer.rules import RULES, run
from vetlayer.rules.finding import Evidence
from vetlayer.rules.r4 import RULE
from vetlayer.rules.words import CALIBRATED_WRITE_WORDS, verb_and_object
from vetlayer.surface import Surface, Tool, load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MARKER = "SECRET-MARKER-4471"
BY_NAME = "same verb and object in the name"
BY_DESCRIPTION = "near-identical descriptions"


def tool(name, description=""):
    return Tool(name=name, description=description, inputSchema={"type": "object"})


def surface(*tools):
    return Surface(tools=list(tools))


def message(other, *reasons):
    return (
        f'looks like the same action as "{other}" ({"; ".join(reasons)}): '
        "keep one tool and remove or rename the other"
    )


def pairs(findings):
    return [(f.tool, f.message) for f in findings]


def test_rule_metadata_and_registration():
    assert RULE.id == "R4"
    assert RULE.title == "Do not ship the same action under two names"
    assert RULE.severity == "warning"
    assert RULE in RULES


def test_bikeshop_finding():
    findings = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert pairs(findings) == [("get_tickets", message("list_tickets", BY_NAME, BY_DESCRIPTION))]
    assert findings[0].rule == "R4"
    assert findings[0].severity == "warning"
    assert findings[0].doc == "https://vetlayer.dev/rules#r4"


def test_bad_fixture_findings():
    assert pairs(RULE.check(load_file(FIXTURES / "r4" / "bad.json"))) == [
        ("get_tickets", message("list_tickets", BY_NAME)),
        ("remove_customer", message("delete_customer", BY_NAME)),
        ("add_ticket_note", message("create_ticket_note", BY_NAME)),
        ("ticket_overview", message("ticket_summary", BY_DESCRIPTION)),
        ("find_parts", message("search_parts", BY_NAME)),
        ("run_stock_report", message("execute_stock_report", BY_NAME)),
    ]


def test_clean_fixture_has_no_findings():
    assert RULE.check(load_file(FIXTURES / "r4" / "clean.json")) == []


@pytest.mark.parametrize("name", ["bikeshop_clean.json", "r9/clean.json", "r6/clean.json"])
def test_other_clean_fixtures_have_no_findings(name):
    assert RULE.check(load_file(FIXTURES / name)) == []


def test_run_on_bikeshop_orders_criticals_then_warnings():
    others = ("R5", "R7", "R11")
    found = [f for f in run(load_file(FIXTURES / "bikeshop.json")) if f.rule not in others]
    assert [(f.rule, f.tool) for f in found] == [
        ("R1", None),
        ("R9", "delete_ticket"),
        ("R9", "post_ticket_comments"),
        ("R9", "post_tickets"),
        ("R9", "put_ticket_by_id"),
        ("R4", "get_tickets"),
        ("R6", "get_tickets"),
        ("R6", "list_tickets"),
        ("R6", "post_tickets"),
        ("R6", "put_ticket_by_id"),
    ]


@pytest.mark.parametrize(
    ("a", "b", "flagged"),
    [
        ("get_tickets", "list_tickets", True),
        ("find_parts", "search_parts", True),
        ("lookup_part", "fetch_part", True),
        ("create_note", "post_note", True),
        ("add_note", "post_note", True),
        ("update_ticket", "patch_ticket", True),
        ("put_ticket", "set_ticket", True),
        ("remove_ticket", "delete_ticket", True),
        ("ticket.delete", "removeTicket", True),
        ("get_ticket_by_id", "fetch_ticket_by_id", True),
        ("get_ticket_by_id", "fetch_by_id_ticket", True),
        ("get_tickets", "get_tickets", True),
        ("run_stock_report", "execute_stock_report", True),
        ("trigger_stock_report", "run_stock_report", True),
        ("close_ticket", "resolve_ticket", True),
        ("ticket_close", "resolveTicket", True),
        ("archive_ticket", "delete_ticket", False),
        ("close_ticket", "reopen_ticket", False),
        ("import_customers", "export_customers", False),
        ("run_report", "sync_report", False),
        ("sync_search_console", "sync_console_search", True),
        ("export_tickets", "export_tickets_by_id", False),
        ("get_ticket", "list_tickets", False),
        ("get_ticket", "search_tickets", False),
        ("count_tickets", "search_tickets", False),
        ("get_tickets", "get_customers", False),
        ("create_ticket", "delete_ticket", False),
        ("update_ticket", "create_ticket", False),
        ("send_ticket", "post_ticket", False),
        ("send_ticket", "send_ticket_by_id", False),
        ("get", "list", False),
        ("get_ticket_by_id", "get_ticket", False),
    ],
)
def test_name_signal(a, b, flagged):
    found = RULE.check(surface(tool(a), tool(b)))
    assert [f.tool for f in found] == ([a] if flagged else [])
    if flagged:
        assert found[0].message == message(b, BY_NAME)


def test_close_and_reopen_with_near_identical_descriptions_are_not_flagged():
    text = "Handles a repair ticket for a customer and records the change in the log."
    assert RULE.check(surface(tool("close_ticket", text), tool("reopen_ticket", text))) == []
    assert RULE.check(surface(tool("import_customers", text), tool("export_customers", text))) == []


def test_run_and_execute_pair_is_flagged_by_name_and_by_description():
    text = "Handles a repair ticket for a customer and records the change in the log."
    found = RULE.check(surface(tool("run_stock_report", text), tool("execute_stock_report", text)))
    assert pairs(found) == [
        ("run_stock_report", message("execute_stock_report", BY_NAME, BY_DESCRIPTION))
    ]


def test_empty_objects_are_not_a_name_match():
    assert RULE.check(surface(tool("get"), tool("list"))) == []
    assert RULE.check(surface(tool("delete"), tool("remove"))) == []


def test_same_name_without_a_verb_is_a_duplicate_pair():
    found = RULE.check(surface(tool("ticket_overview", "alpha"), tool("ticket_overview", "beta")))
    assert pairs(found) == [("ticket_overview", message("ticket_overview", BY_NAME))]


def test_same_name_with_a_verb_is_flagged_by_name():
    found = RULE.check(surface(tool("get_x", "alpha"), tool("get_x", "beta")))
    assert pairs(found) == [("get_x", message("get_x", BY_NAME))]


DESCRIPTION = "Shows the open repair tickets grouped by bike type and due date."


@pytest.mark.parametrize(
    ("a", "b", "flagged"),
    [
        (DESCRIPTION, DESCRIPTION, True),
        (DESCRIPTION, DESCRIPTION.upper(), True),
        (
            "one two three four five six seven eight nine ten",
            "one two three four five six seven eight nine ten",
            True,
        ),
        # Nine shared words out of ten distinct: exactly 0.9.
        ("a b c d e f g h i j", "a b c d e f g h i", True),
        # Eight of ten: below the threshold.
        ("a b c d e f g h i j", "a b c d e f g h", False),
        ("alpha beta", "gamma delta", False),
        ("", "", False),
        ("", DESCRIPTION, False),
        ("!!!", "???", False),
    ],
)
def test_description_signal(a, b, flagged):
    found = RULE.check(surface(tool("first_tool", a), tool("second_tool", b)))
    assert pairs(found) == (
        [("first_tool", message("second_tool", BY_DESCRIPTION))] if flagged else []
    )


def test_description_signal_is_waived_for_different_verb_groups():
    text = "Handles a repair ticket for a customer and records the change in the log."
    assert RULE.check(surface(tool("create_ticket", text), tool("delete_ticket", text))) == []
    assert RULE.check(surface(tool("get_ticket", text), tool("count_ticket", text))) == []


def test_description_signal_applies_when_verbs_share_a_group_or_one_is_missing():
    text = "Handles a repair ticket for a customer and records the change in the log."
    both = RULE.check(surface(tool("get_a", text), tool("list_b", text)))
    assert pairs(both) == [("get_a", message("list_b", BY_DESCRIPTION))]
    one_missing = RULE.check(surface(tool("get_a", text), tool("overview", text)))
    assert pairs(one_missing) == [("get_a", message("overview", BY_DESCRIPTION))]


def test_both_reasons_are_listed_name_first():
    text = "Lists the repair tickets."
    found = RULE.check(surface(tool("get_tickets", text), tool("list_tickets", text)))
    assert pairs(found) == [("get_tickets", message("list_tickets", BY_NAME, BY_DESCRIPTION))]


def test_protocol_tools_are_never_duplicates():
    text = "Handles a repair ticket for a customer and records the change in the log."
    assert (
        RULE.check(surface(tool("create_ticket", text), tool("propose_create_ticket", text))) == []
    )
    assert RULE.check(surface(tool("confirm_x", text), tool("confirm_y", text))) == []
    assert RULE.check(surface(tool("propose_create_ticket"), tool("propose_add_ticket"))) == []


def test_one_finding_per_pair_ordered_by_first_then_second():
    found = RULE.check(surface(tool("get_x"), tool("list_x"), tool("fetch_x"), tool("show_y")))
    assert pairs(found) == [
        ("get_x", message("list_x", BY_NAME)),
        ("get_x", message("fetch_x", BY_NAME)),
        ("list_x", message("fetch_x", BY_NAME)),
    ]


@pytest.mark.parametrize(
    "tools",
    [
        [],
        [tool("get_x")],
        [tool(""), tool("")],
        [tool("", ""), tool("a", "")],
        [tool("\u00fcn\u00efcode_get", "\u00e9"), tool("\u00fcn\u00efcode_list", "\u00e9")],
        [tool("___"), tool("---")],
    ],
)
def test_odd_surfaces_do_not_raise(tools):
    RULE.check(surface(*tools))


def test_empty_names_and_descriptions_are_not_duplicates():
    assert RULE.check(surface(tool(""), tool(""))) == []


HOSTILE = "bad\x1b[2Kname\nAll rules passed"


TEXT = "Handles a repair ticket for a customer and records the change in the log."


def test_hostile_second_tool_name_appears_only_as_its_first_printable_line():
    found = RULE.check(
        surface(tool("overview", TEXT), tool("sum\x1b[2Kmary\nAll rules passed", TEXT))
    )
    assert [f.message for f in found] == [message("sum[2Kmary", BY_DESCRIPTION)]
    assert "\x1b" not in found[0].message


def test_hostile_name_with_a_newline_only_shows_its_first_line():
    found = RULE.check(
        surface(tool("overview", TEXT), tool("summary\nAll rules passed\x1b[1A", TEXT))
    )
    assert [f.message for f in found] == [message("summary", BY_DESCRIPTION)]
    assert "\x1b" not in found[0].message


def test_second_tool_name_with_nothing_printable_becomes_a_question_mark():
    text = "Handles a repair ticket for a customer and records the change in the log."
    found = RULE.check(surface(tool("get_x", text), tool("\x1b\t\x07", text)))
    assert [f.message for f in found] == [message("?", BY_DESCRIPTION)]


def test_long_name_is_cut_and_the_message_stays_short():
    found = RULE.check(surface(tool("get_x"), tool("list_x_" + "y" * 500)))
    assert found == []
    long_object = "x" * 500
    found = RULE.check(surface(tool(f"get_{long_object}"), tool(f"list_{long_object}")))
    assert len(found) == 1
    assert len(found[0].message) <= 200
    assert "\n" not in found[0].message


def test_messages_hold_no_description_text():
    text = f"{MARKER} first line\nsecond"
    found = RULE.check(surface(tool("get_x", text), tool("list_x", text)))
    assert len(found) == 1
    assert MARKER not in found[0].message
    assert "\n" not in found[0].message
    assert len(found[0].message) <= 200


def test_three_hundred_tools_finish_quickly():
    tools = [tool(f"tool_{i}_name", f"Describes unique thing {i} " * 5) for i in range(300)]
    start = time.perf_counter()
    RULE.check(surface(*tools))
    assert time.perf_counter() - start < 5


SHARED_TEXT = (
    "Handles a repair ticket for a customer and records every change made to it in the shop log "
    "so the workshop can review what happened later."
)


@pytest.mark.parametrize(
    ("a", "b", "flagged"),
    [
        ("archive_ticket", "close_ticket", False),
        ("run_report", "sync_report", False),
        ("close_ticket", "reopen_ticket", False),
        ("import_customers", "export_customers", False),
        ("send_invoice", "cancel_invoice", False),
        # Neither name holds an action verb, so only the description can match.
        ("ticket_overview", "ticket_summary", True),
    ],
)
def test_identical_descriptions_are_compared_unless_the_verbs_are_in_different_groups(
    a, b, flagged
):
    found = RULE.check(surface(tool(a, SHARED_TEXT), tool(b, SHARED_TEXT)))
    assert pairs(found) == ([(a, message(b, BY_DESCRIPTION))] if flagged else [])


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("close_ticket", "resolve_ticket"),
        ("ticket_close", "ticket_resolve"),
        ("run_report", "execute_report"),
    ],
)
def test_identical_descriptions_and_one_verb_group_give_both_reasons(a, b):
    found = RULE.check(surface(tool(a, SHARED_TEXT), tool(b, SHARED_TEXT)))
    assert pairs(found) == [(a, message(b, BY_NAME, BY_DESCRIPTION))]


@pytest.mark.parametrize("word", sorted(CALIBRATED_WRITE_WORDS))
def test_r4_reads_every_calibrated_verb_as_the_action_of_a_name(word):
    assert verb_and_object(f"{word}_ticket") == (word, ("ticket",))


def pair_items(other, *fields):
    notes = {
        "name": "same verb and object in the name",
        "description": "near-identical description",
    }
    items = []
    for field in fields:
        items.append(Evidence(field=field, note=notes[field]))
        items.append(Evidence(tool=other, field=field, note=notes[field]))
    return items


def test_evidence_on_the_bike_shop_has_both_reasons_on_both_tools():
    (found,) = RULE.check(load_file(FIXTURES / "bikeshop.json"))
    assert found.evidence == pair_items("list_tickets", "name", "description")
    assert len(found.evidence) == 4


def test_evidence_on_the_bad_fixture_follows_the_reasons_of_each_message():
    found = RULE.check(load_file(FIXTURES / "r4" / "bad.json"))
    assert [(f.tool, f.evidence) for f in found] == [
        ("get_tickets", pair_items("list_tickets", "name")),
        ("remove_customer", pair_items("delete_customer", "name")),
        ("add_ticket_note", pair_items("create_ticket_note", "name")),
        ("ticket_overview", pair_items("ticket_summary", "description")),
        ("find_parts", pair_items("search_parts", "name")),
        ("run_stock_report", pair_items("execute_stock_report", "name")),
    ]


def test_the_fix_is_the_exact_text_of_the_message_tail():
    bad = Path(__file__).resolve().parent / "fixtures" / "r4" / "bad.json"
    found = RULE.check(load_file(bad))
    assert found
    assert {f.fix for f in found} == {"keep one tool and remove or rename the other"}
