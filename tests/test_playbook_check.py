"""`code_spans` and `check`: what the body names, and what is missing on the server."""

import time
from pathlib import Path

import pytest

from vetlayer.playbook import Playbook, check, code_spans, standing_text
from vetlayer.surface import load_file

SHOP = load_file(Path(__file__).resolve().parent / "fixtures" / "bikeshop.json")
TOOL_NAMES = [tool.name for tool in SHOP.tools]


def book(tools, body="", name="triage"):
    return Playbook(name, None, tuple(tools), body)


@pytest.mark.parametrize(
    ("body", "spans"),
    [
        ("Call `get_tickets` first.", ["get_tickets"]),
        ("Two: `a` and `b`.", ["a", "b"]),
        ("Double ``a `tick` b`` here.", ["a `tick` b"]),
        ("A span ` get_tickets ` with spaces.", ["get_tickets"]),
        ("A span `  two  ` with more.", ["two"]),
        ("An unclosed `run stays text.", []),
        ("Runs differ: ``a` and `b``c`.", ["a` and `b"]),
        ("Lines `join\nover a break` ok.", ["join over a break"]),
        ("Not across paragraphs `one\n\ntwo` here.", []),
        ("Escaped \\`not_a_span` text.", []),
        ("", []),
        ("no backticks", []),
        ("``` not a span ```", ["not a span"]),
    ],
)
def test_inline_code_spans_follow_commonmark(body, spans):
    assert code_spans(body) == spans


def test_a_fenced_block_is_skipped_whole():
    body = "Before `a`.\n```\n`hidden` ` and more\n```\nAfter `b`.\n"
    assert code_spans(body) == ["a", "b"]


def test_a_tilde_fence_is_skipped_and_only_a_matching_fence_closes_it():
    body = "~~~\n`hidden`\n```\n`still hidden`\n~~~~\n`shown`\n"
    assert code_spans(body) == ["shown"]


def test_a_longer_fence_needs_a_closing_fence_as_long():
    body = "````\n```\n`hidden`\n````\n`shown`\n"
    assert code_spans(body) == ["shown"]


def test_an_unclosed_fence_runs_to_the_end():
    assert code_spans("`a`\n```\n`b`\n") == ["a"]


def test_a_backtick_line_with_a_backtick_in_its_info_string_is_not_a_fence():
    assert code_spans("```a`b\n\n`c`\n") == ["c"]


def test_a_fence_may_be_indented_by_up_to_three_spaces():
    assert code_spans("   ```\n`hidden`\n   ```\n`shown`\n") == ["shown"]


def test_a_hundred_thousand_lone_backticks_finish_at_once():
    started = time.monotonic()
    for body in ("`" * 100_000, "` " * 100_000, "x`" * 100_000, ("`a" * 30_000 + "``") * 3):
        code_spans(body)
    assert time.monotonic() - started < 5


def test_runs_of_every_length_finish_at_once():
    body = " ".join("`" * n for n in range(1, 400))
    started = time.monotonic()
    code_spans(body)
    assert time.monotonic() - started < 5


CLEAN = book(["get_tickets", "get_ticket_by_id"], "Read `get_tickets`, then `get_ticket_by_id`.")


def test_a_clean_playbook_has_no_finding():
    assert check(CLEAN, SHOP) == []


def test_a_tool_missing_from_the_server_is_critical_and_named_by_position_and_name():
    found = check(book(["get_tickets", "close_ticket"]), SHOP)
    assert [(f.rule, f.severity, f.tool) for f in found] == [("R13", "critical", None)]
    assert "2" in found[0].message and "close_ticket" in found[0].message
    assert found[0].doc.endswith("#r13")


def test_missing_tools_come_one_per_distinct_entry_in_list_order():
    found = check(book(["zeta", "get_tickets", "alpha", "zeta"]), SHOP)
    assert [f.severity for f in found] == ["critical", "critical"]
    assert "zeta" in found[0].message and "alpha" in found[1].message
    assert "1" in found[0].message and "3" in found[1].message


def test_a_name_is_exact_so_a_case_or_space_difference_is_missing():
    found = check(book(["Get_Tickets", "get_tickets "]), SHOP)
    assert [f.severity for f in found] == ["critical", "critical"]


@pytest.mark.parametrize("text", ["a", "get_tickets", "A-b_c.9", "x" * 64])
def test_a_plain_word_is_standing_text(text):
    assert standing_text(text) == text


@pytest.mark.parametrize(
    "text",
    ["", "x" * 65, "a b", "a:b", "a[b", "a]b", "a(b", "a)b", "a,b", "a;b", "caf\u00e9", "a\nb",
     "a\x1bb", "<a>", None, 3],
)  # fmt: skip
def test_anything_else_is_not_standing_text(text):
    assert standing_text(text) is None


def test_an_entry_not_on_the_server_is_named_by_name_only_as_standing_text():
    shown = check(book(["x" * 64]), SHOP)[0]
    assert "x" * 64 in shown.message
    for entry in ("x" * 65, "two words", "a:b", "(close)", "line\nbreak\x1b[31m", "caf\u00e9"):
        found = check(book([entry]), SHOP)
        assert len(found) == 1 and found[0].severity == "critical"
        assert entry not in found[0].message
        assert found[0].message.startswith("entry 1 of tools is not a tool on the server")
        assert all(ch.isprintable() and ch.isascii() for ch in found[0].message)


def test_a_server_tool_named_in_a_span_but_not_listed_is_a_warning_naming_it():
    body = "Use `get_tickets`, then `put_ticket_by_id`, then `delete_ticket`, `put_ticket_by_id`."
    found = check(book(["get_tickets"], body), SHOP)
    assert [(f.severity, f.tool) for f in found] == [
        ("warning", "put_ticket_by_id"),
        ("warning", "delete_ticket"),
    ]
    assert all(f.rule == "R13" for f in found)


def test_a_critical_comes_before_the_warnings():
    found = check(book(["nope"], "Use `delete_ticket`."), SHOP)
    assert [f.severity for f in found] == ["critical", "warning"]


@pytest.mark.parametrize(
    "body",
    [
        "delete_ticket in plain text",
        "```\n`delete_ticket`\n```",
        "`delete_ticket now`",
        "`Delete_Ticket`",
        "`not_a_tool`",
        "``",
    ],
)
def test_only_a_span_that_is_a_server_tool_counts(body):
    assert check(book(["get_tickets"], body), SHOP) == []


def test_a_span_with_surrounding_spaces_still_counts():
    found = check(book(["get_tickets"], "` delete_ticket `"), SHOP)
    assert [f.tool for f in found] == ["delete_ticket"]


def test_a_listed_tool_in_a_span_is_not_a_warning():
    assert check(book(["delete_ticket"], "`delete_ticket`"), SHOP) == []


def test_the_bike_shop_tool_list_is_what_the_fixture_says():
    assert "get_tickets" in TOOL_NAMES and "delete_ticket" in TOOL_NAMES
