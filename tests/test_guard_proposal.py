"""The proposal: what a person is shown for a held call, and what is done to client text first.

A proposal shows every value its token binds or says how much it left out. The last part holds
that over random calls, templates and keys beside the arguments. Its checker (`Reader`) shares
no code with `proposal`: it has its own rendering of a value, its own reading of a template and
its own list of what a token binds, and it reads the text a client is answered with.
`VETLAYER_GUARD_SEEDS` sets the seeds of the long run, as for tests/test_guard_property.py.
"""

import json
import random
import re
import unicodedata
from dataclasses import dataclass

import pytest
from test_guard_property import UNSEEN, UNSEEN_CODES, seeds_from_environment, unsure
from test_record_property import PIECES

import vetlayer.guard as guard_module
from vetlayer.guard import Guard, GuardConfig, proposal

TOOLS = frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id"})
BOX = "\ufffd"
REPLACED = "Characters that cannot be shown were replaced with " + BOX + "."


def config(template: str | None = None, tool: str = "delete_ticket") -> GuardConfig:
    return GuardConfig(tools=TOOLS, proposals={} if template is None else {tool: template})


def shown(arguments: dict, template: str | None = None, tool: str = "delete_ticket") -> str:
    return proposal(config(template, tool), tool, arguments)


BESIDE = "Beside its arguments the call carries, as part of what is confirmed:"
MORE_BESIDE = "More beside its arguments, not shown: "
NOT_SHOWN_ABOVE = "Arguments not shown above:"
NOT_SHOWN = "Arguments not shown: "


def carrying(arguments: dict, beside: object, template: str | None = None) -> str:
    return proposal(config(template), "delete_ticket", arguments, beside=beside)


def unshowable(text: str) -> list[str]:
    """The characters of `text` a proposal must never hold, the line feed aside."""
    return [
        char
        for char in text
        if char != "\n"
        and (
            unicodedata.category(char)[0] == "C"
            or unicodedata.category(char) in ("Zl", "Zp")
            or ord(char) in UNSEEN_CODES
        )
    ]


def test_the_characters_that_cannot_be_shown_are_these_and_no_other():
    """Every code point, against the list and the categories of these tests."""
    for code in range(0x110000):
        char = chr(code)
        expected = char == "\n" or bool(unshowable(char))
        assert guard_module.cannot_be_shown(char) is expected, hex(code)


# Without a template


def test_the_tool_then_one_line_per_argument_in_the_clients_order():
    text = shown({"ticket_id": 7, "reason": "duplicate", "force": True, "note": None})
    assert text == (
        'Tool: delete_ticket\n"ticket_id": 7\n"reason": "duplicate"\n"force": true\n"note": null'
    )


def test_a_call_without_arguments_says_so():
    assert shown({}) == "Tool: delete_ticket\nNo arguments."


def test_values_are_compact_json_with_sorted_keys_and_their_own_letters():
    text = shown({"ticket": {"b": [1, 2.5, {"z": None, "a": "caf\u00e9 \u4e2d"}], "a": False}})
    assert text == (
        'Tool: delete_ticket\n"ticket": {"a":false,"b":[1,2.5,{"a":"caf\u00e9 \u4e2d","z":null}]}'
    )


def test_numbers_that_differ_as_json_are_shown_differently():
    text = shown({"a": 1, "b": 1.0, "c": True, "d": "1", "e": 10**30, "f": -0.0, "g": 1e100})
    assert text.split("\n")[1:] == [
        '"a": 1',
        '"b": 1.0',
        '"c": true',
        '"d": "1"',
        '"e": 1000000000000000000000000000000',
        '"f": -0.0',
        '"g": 1e+100',
    ]


def test_a_value_of_200_characters_is_whole_and_a_longer_one_is_cut_with_the_count():
    whole = shown({"note": "x" * 198})  # 200 with its quotes
    assert whole == 'Tool: delete_ticket\n"note": "' + "x" * 198 + '"'
    cut = shown({"note": "x" * 199})
    assert cut == 'Tool: delete_ticket\n"note": "' + "x" * 199 + " [cut; characters left out: 1]"
    long = shown({"note": "y" * 100_000})
    assert long == (
        'Tool: delete_ticket\n"note": "' + "y" * 199 + " [cut; characters left out: 99802]"
    )


def test_a_structured_value_is_cut_like_any_other():
    text = shown({"items": list(range(1000))})
    line = text.split("\n")[1]
    rendered = json.dumps(list(range(1000)), separators=(",", ":"))
    assert (
        line == '"items": ' + rendered[:200] + f" [cut; characters left out: {len(rendered) - 200}]"
    )


def test_an_argument_name_is_a_json_string_and_is_cut_the_same_way():
    assert shown({"k" * 198: 1}) == 'Tool: delete_ticket\n"' + "k" * 198 + '": 1'  # 200 as JSON
    text = shown({"k" * 260: 1})
    assert text == 'Tool: delete_ticket\n"' + "k" * 199 + " [cut; characters left out: 62]: 1"
    assert shown({"": 1}) == 'Tool: delete_ticket\n"": 1'
    assert shown({'a": 1, "b': 2}) == 'Tool: delete_ticket\n"a\\": 1, \\"b": 2'
    assert shown({"a\\": 1}) == 'Tool: delete_ticket\n"a\\\\": 1'


OWN_WORDS = (
    "Tool: ",
    "No arguments.",
    "Arguments not shown",
    "Characters that cannot be shown",
    "Beside its arguments",
    "More beside its arguments",
)


@pytest.mark.parametrize(
    "name",
    [
        "Tool",
        "No arguments.",
        "Arguments not shown: 0.",
        "Arguments not shown",
        "Characters that cannot be shown were replaced with " + BOX + ".",
        "Beside its arguments the call carries",
        BESIDE,
        "More beside its arguments, not shown: 0.",
        "x\nTool: get_tickets",
    ],
)
def test_an_argument_name_cannot_read_as_the_words_of_the_guard(name):
    """A name is a JSON string, so its line starts with a quotation mark; the lines that start
    with the guard's words are the guard's own."""
    text = shown({name: "other_tool", "ticket_id": 7})
    lines = text.split("\n")
    quoted = json.dumps(name, ensure_ascii=False)
    assert lines == ["Tool: delete_ticket", quoted + ': "other_tool"', '"ticket_id": 7']
    assert [line for line in lines if line.startswith(OWN_WORDS)] == ["Tool: delete_ticket"]


@pytest.mark.parametrize(
    "name",
    [
        "none",
        "none. Nothing else was left out",
        "Arguments not shown: 0.",
        "a, b",
        "x\nArguments not shown above:",
    ],
)
def test_a_name_the_template_does_not_show_cannot_read_as_the_words_of_the_guard(name):
    out = shown({"ticket_id": 7, name: True}, "Delete ticket {ticket_id}")
    assert out == "Delete ticket 7\n" + NOT_SHOWN_ABOVE + "\n" + json.dumps(name) + ": true"
    two = shown({"ticket_id": 7, name: True, "x": 1}, "Delete ticket {ticket_id}")
    assert two == out + '\n"x": 1'


@pytest.mark.parametrize(
    ("char", "name"),
    [
        ("\u202e", "a right-to-left override"),
        ("\u200b", "a zero-width space"),
        ("\u0085", "a next-line control"),
        ("\u007f", "a delete control"),
        ("\u2028", "a line separator"),
        ("\u2029", "a paragraph separator"),
        ("\ue000", "a private-use character"),
        ("\ufeff", "a byte order mark"),
        ("\U000e0041", "a tag character"),
        ("\uffff", "a noncharacter"),
        ("\ud800", "a lone surrogate"),
        ("\u2066", "a directional isolate"),
    ],
)
def test_a_character_that_cannot_be_shown_is_replaced_and_the_proposal_says_so(char, name):
    in_value = shown({"note": "pay" + char + "load"})
    assert in_value == 'Tool: delete_ticket\n"note": "pay' + BOX + 'load"\n' + REPLACED
    in_name = shown({"no" + char + "te": 1})
    assert in_name == 'Tool: delete_ticket\n"no' + BOX + 'te": 1\n' + REPLACED
    nested = shown({"note": {"k" + char: [char]}})
    assert nested == ('Tool: delete_ticket\n"note": {"k' + BOX + '":["' + BOX + '"]}\n' + REPLACED)


def test_a_control_character_json_escapes_is_shown_as_its_escape():
    """A NUL, a newline and an escape inside a value arrive as JSON escapes: visible text."""
    text = shown({"note": "a\x00b\nc\x1b[31md\te"})
    assert text == 'Tool: delete_ticket\n"note": "a\\u0000b\\nc\\u001b[31md\\te"'


def test_a_control_character_in_a_name_is_shown_as_its_escape_too():
    text = shown({"a\x00b\nc\rd\te\x1bf": 1})
    assert text == 'Tool: delete_ticket\n"a\\u0000b\\nc\\rd\\te\\u001bf": 1'


def test_a_name_cannot_start_a_line_of_its_own():
    text = shown({"ticket_id: 7\nforce": True})
    assert text.split("\n") == ["Tool: delete_ticket", '"ticket_id: 7\\nforce": true']


@pytest.mark.parametrize("code", UNSEEN)
def test_a_character_that_shows_as_nothing_is_replaced_and_the_proposal_says_so(code):
    """Fillers, variation selectors and blanks that are not of a category `C`: without this
    `"bob"` and `"bob" + filler` would be one text for two different calls."""
    char = chr(code)
    assert unicodedata.category(char)[0] != "C" or code == 0x180E
    plain = shown({"to": "bob"})
    assert plain == 'Tool: delete_ticket\n"to": "bob"'
    in_value = shown({"to": "bob" + char})
    assert in_value == 'Tool: delete_ticket\n"to": "bob' + BOX + '"\n' + REPLACED
    in_name = shown({"to" + char: "bob"})
    assert in_name == 'Tool: delete_ticket\n"to' + BOX + '": "bob"\n' + REPLACED
    under_template = shown({"to": "bo" + char + "b"}, "Send to {to}")
    assert under_template == 'Send to "bo' + BOX + 'b"\n' + REPLACED


@pytest.mark.parametrize(
    "text",
    [
        "caf\u00e9",
        "cafe\u0301",
        "\u4e2d\u6587",
        "\U0001f6b2",
        "a\u00a0b",
        "\u05d0 100",
        "\u0e01\u0e34",
    ],
)
def test_letters_marks_and_spaces_a_person_can_see_are_left_alone(text):
    assert shown({"to": text}) == 'Tool: delete_ticket\n"to": "' + text + '"'


def test_a_replaced_character_beyond_the_cut_is_not_reported():
    text = shown({"note": "x" * 300 + "\u202e"})
    assert REPLACED not in text
    assert BOX not in text


def test_the_replacement_character_itself_is_left_alone_and_not_reported():
    assert shown({"note": BOX}) == 'Tool: delete_ticket\n"note": "' + BOX + '"'


def test_the_tool_name_is_cleaned_and_cut_too():
    made = GuardConfig(tools=frozenset({"t" * 300}))
    assert (
        proposal(made, "del\u202eete", {}) == "Tool: del" + BOX + "ete\nNo arguments.\n" + REPLACED
    )
    assert proposal(made, "t" * 300, {}) == (
        "Tool: " + "t" * 200 + " [cut; characters left out: 100]\nNo arguments."
    )


FORMAT_SYNTAX = [
    "{0.__class__}",
    "{ticket_id}",
    "{ticket_id.__class__.__mro__}",
    "{0}",
    "{}",
    "{{}}",
    "%s",
    "%(ticket_id)s",
    "%n",
    "${ticket_id}",
    "{ticket_id!r:>99999}",
]


@pytest.mark.parametrize("text", FORMAT_SYNTAX)
def test_format_syntax_in_a_value_or_a_name_is_text(text):
    assert shown({"ticket_id": 7, "note": text}) == (
        'Tool: delete_ticket\n"ticket_id": 7\n"note": ' + json.dumps(text)
    )
    assert shown({"ticket_id": 7, text: 1}) == (
        'Tool: delete_ticket\n"ticket_id": 7\n' + json.dumps(text) + ": 1"
    )


@pytest.mark.parametrize("text", FORMAT_SYNTAX)
def test_format_syntax_in_a_value_is_text_under_a_template_too(text):
    """A rendered value is not scanned again: `{ticket_id}` inside a value stays as it is."""
    out = shown({"ticket_id": 7, "note": text}, "Delete {ticket_id}: {note} ({ticket_id})")
    assert out == "Delete 7: " + json.dumps(text) + " (7)"
    named = shown({"ticket_id": 7, text: 1}, "Delete {ticket_id}")
    assert named == "Delete 7\n" + NOT_SHOWN_ABOVE + "\n" + json.dumps(text) + ": 1"


def test_the_renderer_does_not_use_format_or_percent_on_text():
    source = open(guard_module.__file__, encoding="utf-8").read()
    assert ".format(" not in source
    assert ".format_map(" not in source
    assert "Template(" not in source
    assert '" %' not in source and "' %" not in source


# The whole proposal


def lines_of(count: int, width: int = 40) -> dict:
    return {f"k{index:04d}": "v" * width for index in range(count)}


def test_the_proposal_is_at_most_4000_characters_and_says_how_many_arguments_it_left_out():
    arguments = lines_of(500)
    text = shown(arguments)
    assert len(text) <= 4000
    lines = text.split("\n")
    assert lines[0] == "Tool: delete_ticket"
    kept = lines[1:-1]
    assert kept == [f'"k{index:04d}": "{"v" * 40}"' for index in range(len(kept))]
    assert lines[-1] == f"Arguments not shown: {500 - len(kept)}."
    assert 60 < len(kept) < 500
    # One more line would not have fitted.
    more = "\n".join([*lines[:-1], f'"k{len(kept):04d}": "{"v" * 40}"', lines[-1]])
    assert len(more) > 4000


def exact(total: int) -> dict:
    """Arguments whose proposal is exactly `total` characters long when nothing is left out."""
    head = len("Tool: delete_ticket")
    arguments: dict[str, str] = {}
    length = head
    index = 0
    while total - length > 150:
        arguments[f"k{index:03d}"] = "v" * 90  # '\n"kNNN": ' + quotes + 90 = 101
        length += 101
        index += 1
    rest = total - length - len('\n"last": ""')
    arguments["last"] = "w" * rest
    return arguments


def test_a_proposal_of_exactly_4000_characters_is_whole_and_one_more_is_not():
    whole = shown(exact(4000))
    assert len(whole) == 4000
    assert "Arguments not shown" not in whole
    over = shown(exact(4001))
    assert len(over) <= 4000
    assert over.split("\n")[-1] == "Arguments not shown: 1."
    assert over.split("\n")[:-1] == whole.split("\n")[:-1]


def test_cut_values_cut_names_and_replaced_characters_still_fit():
    arguments = {("n\u202e" * 150) + str(index): "\u200b" * 500 for index in range(200)}
    text = shown(arguments)
    assert len(text) <= 4000
    assert text.split("\n")[-1] == REPLACED
    assert text.split("\n")[-2].startswith("Arguments not shown: 19")
    assert unshowable(text) == []


def test_ten_thousand_arguments_are_counted():
    text = shown({f"a{index}": index for index in range(10_000)})
    assert len(text) <= 4000
    kept = len(text.split("\n")) - 2
    assert text.split("\n")[-1] == f"Arguments not shown: {10_000 - kept}."


# With a template


def test_a_template_shows_the_arguments_it_names():
    out = shown(
        {"ticket_id": 7, "reason": "duplicate"}, "Delete ticket {ticket_id} because {reason}."
    )
    assert out == 'Delete ticket 7 because "duplicate".'


def test_a_template_is_followed_by_the_arguments_it_did_not_show_with_their_values():
    out = shown(
        {"force": True, "ticket_id": 7, "note": {"b": 1, "a": "x"}}, "Delete ticket {ticket_id}."
    )
    assert out == (
        'Delete ticket 7.\nArguments not shown above:\n"force": true\n"note": {"a":"x","b":1}'
    )


def test_a_value_the_template_does_not_show_is_cut_and_cleaned_like_any_other():
    out = shown({"ticket_id": 7, "note": "a\u202eb" + "x" * 300}, "Delete {ticket_id}")
    assert out == (
        'Delete 7\nArguments not shown above:\n"note": "a'
        + BOX
        + "b"
        + "x" * 196
        + " [cut; characters left out: 105]\n"
        + REPLACED
    )


def test_a_value_the_template_shows_cut_says_so_where_it_stands_and_is_not_listed_again():
    out = shown({"note": "x" * 300}, "Note {note}.")
    assert out == 'Note "' + "x" * 199 + " [cut; characters left out: 102]."


def test_the_same_lines_stand_under_a_template_and_without_one():
    arguments = {"a": 1, "b\u202e": ["x" * 300], "c": {"d": None}, "e" * 300: "\u200b"}
    without = shown(arguments).split("\n")
    under = shown(arguments, "Delete a ticket.").split("\n")
    assert without[0] == "Tool: delete_ticket"
    assert under[:2] == ["Delete a ticket.", NOT_SHOWN_ABOVE]
    assert under[2:] == without[1:]


def test_a_placeholder_without_an_argument_says_so_in_fixed_words():
    out = shown({"force": True}, "Delete ticket {ticket_id}.")
    assert out == 'Delete ticket [not given].\nArguments not shown above:\n"force": true'


def test_a_template_without_placeholders_is_followed_by_every_argument():
    out = shown({"ticket_id": 7}, "Delete a ticket.")
    assert out == 'Delete a ticket.\nArguments not shown above:\n"ticket_id": 7'
    assert shown({}, "Delete a ticket.") == "Delete a ticket."


def test_a_placeholder_may_repeat():
    out = shown({"a": 1, "b": "x"}, "{a} {b} {a}\n{b}-{a}")
    assert out == '1 "x" 1\n"x"-1'


@pytest.mark.parametrize(
    "template",
    ["{a}{b}", "{a}{a}", "x{a}{b}y", "{a} {b}{c}", "{ticket_id}{ticket_id}{ticket_id}"],
)
def test_a_template_in_which_two_placeholders_touch_is_refused(template):
    """`{a}{b}` shows 1 and 23 as it shows 12 and 3: one text for two different calls."""
    with pytest.raises(ValueError) as caught:
        config(template)
    assert str(caught.value) == (
        "guard: a template may hold text and {name} placeholders and no other brace"
    )


@pytest.mark.parametrize("template", ["{a} {b}", "{a}-{b}", "{a}\n{b}", "{a},{b}", "{a}"])
def test_placeholders_with_text_between_them_are_a_template(template):
    assert shown({"a": 1, "b": 23}, template) != shown({"a": 12, "b": 3}, template)


def test_only_a_top_level_argument_is_named_by_a_placeholder():
    out = shown({"ticket": {"id": 7}, "id": 8}, "Delete {id} of {ticket}")
    assert out == 'Delete 8 of {"id":7}'


def test_a_template_value_is_cleaned_and_cut_like_any_other():
    out = shown({"note": "a\u202eb" + "x" * 300}, "Note {note} end")
    assert out == (
        'Note "a' + BOX + "b" + "x" * 196 + " [cut; characters left out: 105] end\n" + REPLACED
    )


def test_the_text_of_a_template_keeps_its_line_feeds_and_nothing_else_that_cannot_be_shown():
    out = shown({"ticket_id": 7}, "Delete\n\tticket\u202e {ticket_id}\r\n\u2028now")
    assert out == ("Delete\n" + BOX + "ticket" + BOX + " 7" + BOX + "\n" + BOX + "now\n" + REPLACED)


def test_a_name_the_template_does_not_show_is_cleaned_and_cut():
    out = shown({"a\u202eb": 1, "k" * 250: 2, "ticket_id": 7}, "Delete {ticket_id}")
    assert out == (
        'Delete 7\nArguments not shown above:\n"a'
        + BOX
        + 'b": 1\n"'
        + "k" * 199
        + " [cut; characters left out: 52]: 2\n"
        + REPLACED
    )


def test_an_argument_no_placeholder_can_name_is_among_those_not_shown_above():
    out = shown({"ticket-id": 7, "": 1, "t\u00efcket": 2}, "Delete {ticket_id}")
    assert out == (
        'Delete [not given]\nArguments not shown above:\n"ticket-id": 7\n"": 1\n"t\u00efcket": 2'
    )


def test_a_long_template_is_cut_and_what_fell_away_is_listed_with_its_value():
    template = "Delete {first} " + "x" * 3100 + " {second}"
    out = shown({"first": 1, "second": 2}, template)
    assert len(out) <= 4000
    assert out.split("\n") == [
        "Delete 1 " + "x" * 2991 + " [cut; characters left out: 111]",
        NOT_SHOWN_ABOVE,
        '"second": 2',
    ]


def test_a_placeholder_the_cut_goes_through_counts_as_not_shown():
    template = "x" * 2990 + "{note}"
    out = shown({"note": "abcdefghijklmnop"}, template)
    assert out.split("\n") == [
        "x" * 2990 + '"abcdefghi' + " [cut; characters left out: 8]",
        NOT_SHOWN_ABOVE,
        '"note": "abcdefghijklmnop"',
    ]


def test_a_placeholder_that_ends_where_the_cut_begins_is_shown():
    out = shown({"note": "abcdefgh"}, "x" * 2990 + "{note}y")
    assert out == "x" * 2990 + '"abcdefgh" [cut; characters left out: 1]'


def test_many_arguments_a_template_does_not_show_are_listed_while_they_fit_then_counted():
    arguments = {"ticket_id": 7, **{f"extra_{index:04d}": index for index in range(2000)}}
    out = shown(arguments, "Delete {ticket_id}")
    assert len(out) <= 4000
    lines = out.split("\n")
    assert lines[:2] == ["Delete 7", NOT_SHOWN_ABOVE]
    listed = lines[2:-1]
    assert listed == [f'"extra_{index:04d}": {index}' for index in range(len(listed))]
    assert lines[-1] == f"Arguments not shown: {2000 - len(listed)}."
    assert 200 < len(listed) < 2000
    assert len(out) + 1 + len(f'"extra_{len(listed):04d}": {len(listed)}') > 4000


def test_a_long_template_and_many_long_names_still_fit():
    arguments = {("n\u202e" * 150) + str(index): 1 for index in range(300)}
    out = shown(arguments, "y" * 5000)
    assert len(out) <= 4000
    assert out.split("\n")[-1] == REPLACED
    assert out.split("\n")[-2].startswith("Arguments not shown: 29")
    assert unshowable(out) == []


def test_the_last_arguments_are_shown_whole_rather_than_counted():
    """The count of what is left out is written only when something is: a short last line that
    takes less room than the count stands in its place."""
    arguments = exact(4000 - len('\n"z": 1')) | {"z": 1}
    text = shown(arguments)
    assert len(text) == 4000
    assert text.split("\n")[-1] == '"z": 1'
    over = shown({**arguments, "last": arguments["last"] + "w"})
    assert over.split("\n")[-1] == "Arguments not shown: 2."


# What a call carries beside its arguments


def test_a_call_that_carries_nothing_beside_its_arguments_has_no_line_for_it():
    assert carrying({"ticket_id": 7}, {}) == shown({"ticket_id": 7})
    assert carrying({"ticket_id": 7}, None) == shown({"ticket_id": 7})
    assert carrying({"ticket_id": 7}, {}, "Delete {ticket_id}") == "Delete 7"


def test_what_a_call_carries_beside_its_arguments_is_shown_with_its_values_after_them():
    carried = {"inputResponses": {"q1": {"action": "accept"}}, "task": {"ttl": 60000}}
    text = carrying({"ticket_id": 7, "force": True}, carried)
    assert text == (
        'Tool: delete_ticket\n"ticket_id": 7\n"force": true\n'
        "Beside its arguments the call carries, as part of what is confirmed:\n"
        '"inputResponses": {"q1":{"action":"accept"}}\n"task": {"ttl":60000}'
    )
    assert carrying({}, {"task": None}) == (
        "Tool: delete_ticket\nNo arguments.\n" + BESIDE + '\n"task": null'
    )


def test_under_a_template_what_is_carried_beside_comes_after_the_arguments_not_shown():
    text = carrying({"ticket_id": 7, "force": True}, {"task": 1}, "Delete ticket {ticket_id}.")
    assert text == (
        'Delete ticket 7.\nArguments not shown above:\n"force": true\n' + BESIDE + '\n"task": 1'
    )
    assert carrying({"ticket_id": 7}, {"task": 1}, "Delete ticket {ticket_id}.") == (
        "Delete ticket 7.\n" + BESIDE + '\n"task": 1'
    )


@pytest.mark.parametrize("template", [None, "Delete a ticket."])
def test_what_is_carried_beside_comes_after_the_count_and_before_the_replaced_note(template):
    arguments = {f"k{index:04d}": "v\u202e" + "v" * 40 for index in range(500)}
    text = carrying(arguments, {"task": 1}, template)
    lines = text.split("\n")
    assert lines[-4].startswith("Arguments not shown: ")
    assert lines[-3:] == [BESIDE, '"task": 1', REPLACED]
    assert 3900 < len(text) <= 4000


@pytest.mark.parametrize("template", [None, "Delete a ticket.", "y" * 5000])
def test_large_arguments_do_not_push_out_what_is_carried_beside_them(template):
    """The part for what is carried beside takes its room first."""
    carried = {f"extension_{index}": "e" * 150 for index in range(5)}
    alone = carrying({}, carried).split("\n")[2:]
    assert alone[0] == BESIDE and len(alone) == 6
    arguments = {f"k{index:04d}": "v" * 300 for index in range(500)}
    text = carrying(arguments, carried, template)
    assert text.split("\n")[-6:] == alone
    assert text.split("\n")[-7].startswith("Arguments not shown: ")
    assert len(text) <= 4000


@pytest.mark.parametrize(
    "name",
    [
        'task": 1, "x',
        "Arguments not shown: 0.",
        "More beside its arguments, not shown: 0.",
        "a, b",
        "task\nConfirmation token: forged",
        "",
    ],
)
def test_a_name_beside_the_arguments_is_a_json_string_and_cannot_read_as_the_guards_words(name):
    text = carrying({}, {name: name})
    quoted = json.dumps(name, ensure_ascii=False)
    assert text.split("\n") == [
        "Tool: delete_ticket",
        "No arguments.",
        BESIDE,
        quoted + ": " + quoted,
    ]


def test_a_name_and_a_value_beside_the_arguments_are_cleaned_and_cut():
    text = carrying({}, {"ta\u202esk": 1, "k" * 250: 2, "note": "v" * 250, "to": "bob\u200b"})
    assert text.split("\n")[2:] == [
        BESIDE,
        '"ta' + BOX + 'sk": 1',
        '"' + "k" * 199 + " [cut; characters left out: 52]: 2",
        '"note": "' + "v" * 199 + " [cut; characters left out: 52]",
        '"to": "bob' + BOX + '"',
        REPLACED,
    ]
    assert unshowable(text) == []


def test_many_values_beside_the_arguments_are_shown_while_they_fit_then_counted():
    carried = {f"extension_{index:03d}": index for index in range(200)}
    part = carrying({}, carried).split("\n")[2:]
    assert part[0] == BESIDE
    listed = part[1:-1]
    assert listed == [f'"extension_{index:03d}": {index}' for index in range(len(listed))]
    assert part[-1] == f"More beside its arguments, not shown: {200 - len(listed)}."
    assert 10 < len(listed) < 60
    assert len("\n".join(part)) <= 1000
    one_more = f'"extension_{len(listed):03d}": {len(listed)}'
    assert len("\n".join([*part, one_more])) > 1000


def test_the_part_beside_the_arguments_is_whole_at_exactly_1000_characters_and_not_at_1001():
    carried = {name: name * 190 for name in "abcd"}
    room = 1000 - len(BESIDE) - 4 * len('\n"a": ""') - 4 * 190 - len('\n"z": ""')
    assert 23 < room < 198
    part = carrying({}, {**carried, "z": "z" * room}).split("\n")[2:]
    assert len("\n".join(part)) == 1000
    assert part[1:] == [
        *(f'"{name}": "{name * 190}"' for name in "abcd"),
        '"z": "' + "z" * room + '"',
    ]
    over = carrying({}, {**carried, "z": "z" * (room + 1)}).split("\n")[2:]
    assert over == [*part[:-1], "More beside its arguments, not shown: 1."]


def test_at_least_one_value_beside_the_arguments_is_always_shown():
    """The longest line there is, a name and a value that are both cut, fits in the part."""
    carried = {("n\u202e" * 150) + str(index): "\u200b" * 10**6 for index in range(300)}
    part = carrying({}, carried).split("\n")[2:]
    assert part[1].count(" [cut; characters left out: ") == 2
    assert part[-2].startswith("More beside its arguments, not shown: 29")
    assert len("\n".join(part[:-1])) <= 1000


def test_what_is_beside_the_arguments_is_shown_in_the_order_it_is_given():
    """Not sorted: the order is the client's, and it decides what is shown when not all of it
    fits."""
    text = carrying({}, {"task": 1, "inputResponses": 2, "a_first": 3})
    assert text.split("\n")[3:] == ['"task": 1', '"inputResponses": 2', '"a_first": 3']


@pytest.mark.parametrize("carried", [{"ta\u202esk": 1}, {"task": "\u202e"}])
def test_under_a_template_a_replaced_character_beside_the_arguments_is_reported(carried):
    """Also when nothing in the template's own text or values was replaced."""
    line = carrying({}, carried).split("\n")[3]
    assert BOX in line
    assert carrying({"ticket_id": 7}, carried, "Delete {ticket_id}") == "\n".join(
        ["Delete 7", BESIDE, line, REPLACED]
    )
    assert carrying({"ticket_id": 7, "force": True}, carried, "Delete {ticket_id}") == (
        "\n".join(["Delete 7", NOT_SHOWN_ABOVE, '"force": true', BESIDE, line, REPLACED])
    )
    assert REPLACED not in carrying({"ticket_id": 7}, {"task": 1}, "Delete {ticket_id}")


def test_a_replaced_character_beside_the_arguments_that_was_left_out_is_not_reported():
    carried = {**{f"extension_{index:03d}": index for index in range(200)}, "last": "\u202e"}
    assert REPLACED not in carrying({}, carried)


def test_a_replaced_character_in_a_line_that_gave_way_to_the_count_is_not_reported():
    """The line would have fitted by itself, but not with the count of those after it."""
    line = '\n"r": "' + BOX + '"'
    arguments = exact(4000 - len(line)) | {"r": "\u202e", "z": 1}
    text = shown(arguments)
    assert text.split("\n")[-1] == "Arguments not shown: 3."
    assert BOX not in text


def test_a_value_that_ends_at_the_cut_is_shown_and_one_that_ends_a_character_past_it_is_not():
    """The cut takes the last character of the second value, so it is listed under the line of
    the guard's own."""
    for value in (7, "seven", {"a": [1, 2]}):
        size = len(own_json(value))
        fits = shown({"ticket_id": value}, "y" * (3000 - size) + "{ticket_id}")
        assert fits == "y" * (3000 - size) + own_json(value)
        past = shown({"ticket_id": value}, "y" * (3001 - size) + "{ticket_id}")
        assert past == (
            "y" * (3001 - size)
            + own_json(value)[:-1]
            + " [cut; characters left out: 1]\n"
            + NOT_SHOWN_ABOVE
            + '\n"ticket_id": '
            + own_json(value)
        )
        # The same where more text follows.
        for text, listed in (("y" * (3000 - size), False), ("y" * (3001 - size), True)):
            given = shown({"ticket_id": value}, text + "{ticket_id}" + "z" * 50)
            assert (NOT_SHOWN_ABOVE in given) is listed


def test_a_value_is_rendered_once_however_often_the_template_names_it(monkeypatch):
    """The rendering of a value costs time that grows with its size."""
    real = guard_module._json
    asked: list[object] = []

    def counted(value: object) -> str:
        asked.append(value)
        return real(value)

    monkeypatch.setattr(guard_module, "_json", counted)
    arguments = {"a": ["x" * 500], "b": "y" * 500, "c": 3, "unused": [4]}
    carried = {"task": {"ttl": 5}}
    cut_through = "y" * 2990 + "{b}"  # so the value is listed as well, from the one rendering
    often = " ".join(["{a}", "{b}", "{c}", "{none}"] * 300)
    for template in (None, often, "{a} {a} {a}", "z", cut_through):
        asked.clear()
        text = carrying(arguments, carried, template)
        values = [value for value in asked if value not in ("a", "b", "c", "unused", "task")]
        wanted = [*arguments.values(), *carried.values()]
        assert sorted(map(repr, values)) == sorted(map(repr, wanted)), template
        assert len(text) <= 4000
    asked.clear()
    huge = carrying({"a": "x" * 4_000_000}, None, "{a} " * 660)
    assert asked.count("x" * 4_000_000) == 1 and len(huge) <= 4000


def test_a_template_leaves_room_for_every_line_of_the_guard():
    """The rendering is cut earlier than at 3,000 characters when a large part beside the
    arguments needs the room, so every count and note still fits."""
    carried = {f"extension_{index}": "e" * 190 for index in range(300)}
    arguments = {("a\u202e" * 150) + str(index): 1 for index in range(300)}
    text = carrying(arguments, carried, "y" * 5000)
    assert len(text) <= 4000
    lines = text.split("\n")
    beside = lines.index(BESIDE)
    part = lines[beside:-1] if lines[-1] == REPLACED else lines[beside:]
    size = len("\n".join(part))
    assert 800 < size <= 1000
    kept = 3800 - (1 + size)
    assert lines[0] == "y" * kept + f" [cut; characters left out: {5000 - kept}]"
    assert lines[1] == NOT_SHOWN_ABOVE
    assert lines[beside - 1] == "Arguments not shown: 300."
    small = carrying(arguments, {"task": 1}, "y" * 5000)
    assert small.startswith("y" * 3000 + " [cut; characters left out: 2000]\n")


def test_the_longest_names_arguments_and_template_still_fit_in_4000_characters():
    carried = {("n\u202e" * 150) + str(index): "\u200b" * 500 for index in range(300)}
    arguments = {("a\u202e" * 150) + str(index): "\u200b" * 500 for index in range(300)}
    for template in (None, "y" * 5000, "Delete {ticket_id} " + "z" * 2990):
        text = carrying(arguments, carried, template)
        assert len(text) <= 4000
        lines = text.split("\n")
        assert lines[-1] == REPLACED
        assert lines[-2].startswith("More beside its arguments, not shown: 29")
        assert BESIDE in lines
        assert unshowable(text) == []


class Mapped(dict):
    pass


@pytest.mark.parametrize(
    "beside",
    [["task"], "task", {5: 1}, {None: 1}, {"task": 1, ("x",): 2}, {b"task": 1}, Mapped(task=1)],
)
def test_what_is_beside_the_arguments_must_be_exactly_a_dict_with_string_keys(beside):
    with pytest.raises(TypeError):
        carrying({}, beside)


def test_a_value_beside_the_arguments_that_json_cannot_say_is_refused():
    with pytest.raises(ValueError):
        carrying({}, {"task": float("nan")})


# Hostile text


def test_no_hostile_piece_leaves_a_character_that_cannot_be_shown():
    for piece in PIECES:
        for arguments in ({"note": piece}, {piece: 1}, {"note": {piece: [piece, {"k": piece}]}}):
            beside = carrying({}, arguments)
            assert unshowable(beside) == [], (piece, beside)
            plain = shown(arguments)
            assert unshowable(plain) == [], (piece, plain)
            templated = shown(arguments, "Note {note}.")
            assert unshowable(templated) == [], (piece, templated)
            assert len(plain) <= 4000 and len(templated) <= 4000


@pytest.mark.parametrize("template", [None, "Delete {a0} for good."])
def test_only_the_values_that_may_fit_are_rendered(template, monkeypatch):
    """However many a call carries: the work for a proposal does not grow with those that are
    only counted."""
    rendered: list[object] = []
    real = guard_module._json

    def counting(value: object) -> str:
        rendered.append(value)
        return real(value)

    monkeypatch.setattr(guard_module, "_json", counting)
    many = {f"a{index}": index for index in range(100_000)}
    text = carrying(many, {f"b{index}": index for index in range(100_000)}, template)
    monkeypatch.undo()
    assert len(text) <= 4000
    assert len(rendered) < 1000
    assert (
        "\nArguments not shown: 99" in text and "\nMore beside its arguments, not shown: 99" in text
    )


def test_the_input_is_not_changed():
    arguments = {"ticket_id": 7, "note": {"b": [1, 2], "a": "x\u202e"}}
    carried = {"task": {"b": ["y\u202e"], "a": 1}, "a_first": 1}
    before = json.dumps([arguments, carried])
    shown(arguments)
    carrying(arguments, carried)
    carrying(arguments, carried, "Delete {ticket_id}")
    shown(arguments, "Delete {ticket_id}")
    assert json.dumps([arguments, carried]) == before
    assert list(arguments) == ["ticket_id", "note"]


# The question a loader asks before it builds a config

NOT_TEMPLATES = [
    "Delete {ticket_id",
    "Delete ticket_id}",
    "{",
    "}",
    "Delete {}",
    "Delete {{ticket_id}}",
    "{{",
    "}}",
    "Delete {ticket_id!r}",
    "Delete {ticket_id:>10}",
    "Delete {ticket.id}",
    "Delete {ticket[0]}",
    "Delete {0.__class__}",
    "Delete {ticket id}",
    "Delete {t\u00efcket}",
    "Delete {" + "a" * 65 + "}",
    "Delete {a{b}}",
    "Delete {ticket_id}}",
    "Delete {ticket_id\n}",
    "Delete {ticket_id\u3164}",
    "Delete {ticket_id\ufe0f}",
]

TEMPLATES = [
    "",
    "Delete a ticket.",
    "Delete ticket {ticket_id}",
    "{a} {b_2} and {" + "c" * 64 + "}\nplain",
    "{0}",
    "%s ${x} %(a)s",
    "t\u00efcket {ticket_id}",
]


@pytest.mark.parametrize("text", NOT_TEMPLATES)
def test_a_text_with_a_brace_outside_a_placeholder_is_not_a_template(text):
    assert guard_module.is_template(text) is False
    with pytest.raises(ValueError):
        config(text)


@pytest.mark.parametrize("text", TEMPLATES)
def test_a_text_of_text_and_placeholders_is_a_template(text):
    assert guard_module.is_template(text) is True
    assert config(text).proposals["delete_ticket"] == text


class Text(str):
    pass


@pytest.mark.parametrize("value", [None, 5, True, b"Delete", ["Delete"], {"a": "b"}, Text("x")])
def test_a_value_that_is_not_exactly_a_string_is_not_a_template(value):
    assert guard_module.is_template(value) is False


def test_the_question_is_public_and_agrees_with_the_config_on_every_hostile_piece():
    assert "is_template" in guard_module.__all__
    for piece in PIECES:
        for text in (piece, "Delete {" + piece + "}", "{ticket_id}" + piece):
            try:
                config(text)
            except ValueError:
                accepted = False
            else:
                accepted = True
            assert guard_module.is_template(text) is accepted


# Every bound value is shown, or how much of it is not


def own_piece(whole: str) -> tuple[str, bool]:
    """The reader's own rendering of a text: its first 200 characters, those that cannot be
    shown replaced, and the number of the rest. With it, whether one was replaced."""
    head = "".join(BOX if unshowable(char) or char == "\n" else char for char in whole[:200])
    rest = f" [cut; characters left out: {len(whole) - 200}]" if len(whole) > 200 else ""
    return head + rest, head != whole[:200]


def own_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def own_line(name: str, value: object) -> tuple[str, bool]:
    (left, in_name), (right, in_value) = own_piece(own_json(name)), own_piece(own_json(value))
    return f"{left}: {right}", in_name or in_value


@dataclass
class Reader:
    """What is wrong with a proposal, read against what its token binds."""

    tool: str
    template: str | None
    arguments: dict
    beside: dict

    def problems(self, text: str) -> list[str]:
        found: list[str] = []
        if len(text) > 4000:
            found.append("too long")
        if unshowable(text):
            found.append("unseen")
        lines = text.split("\n")
        noted = lines[-1] == REPLACED
        if noted:
            lines.pop()
        replaced = False
        if self.beside:
            if BESIDE not in lines:
                return [*found, "beside missing"]
            start = len(lines) - 1 - lines[::-1].index(BESIDE)
            part = "\n".join(lines[start:])
            if len(part) > 1000:
                found.append("beside too long")
            replaced |= self.listed(
                lines[start + 1 :], self.beside, MORE_BESIDE, 1000 - len(part), 0, "beside", found
            )
            lines = lines[:start]
        elif BESIDE in lines or any(line.startswith(MORE_BESIDE) for line in lines):
            found.append("beside unexpected")
        spare = 4000 - len(text)
        note = 0 if noted else 1 + len(REPLACED)
        if self.template is None:
            head, changed = own_piece(self.tool)
            replaced |= changed
            if lines[0] != "Tool: " + head:
                found.append("tool")
            if self.arguments:
                replaced |= self.listed(
                    lines[1:], self.arguments, NOT_SHOWN, spare, note, "arguments", found
                )
            elif lines[1:] != ["No arguments."]:
                found.append("no arguments")
        else:
            under: list[str] | None = None
            if NOT_SHOWN_ABOVE in lines:
                start = len(lines) - 1 - lines[::-1].index(NOT_SHOWN_ABOVE)
                lines, under = lines[:start], lines[start + 1 :]
            whole, changed = self.rendered("\n".join(lines), found)
            replaced |= changed
            rest = {name: item for name, item in self.arguments.items() if name not in whole}
            if bool(rest) != (under is not None):
                found.append("heading")
            if under is not None:
                replaced |= self.listed(under, rest, NOT_SHOWN, spare, note, "arguments", found)
        if noted != replaced:
            found.append("replaced note")
        return found

    def listed(self, lines, items, count_words, spare, note, where, found) -> bool:
        """Lines that show the first of `items`, in order, and count the others. True when a
        character of one that is shown was replaced."""
        counted = 0
        if lines and lines[-1].startswith(count_words):
            counted = int(lines.pop().removeprefix(count_words).removesuffix("."))
            if counted < 1:
                found.append(where + " counts none")
        if len(lines) + counted != len(items):
            found.append(where + " do not add up")
        wanted = [own_line(name, value) for name, value in list(items.items())[: len(lines) + 1]]
        if lines != [line for line, _ in wanted[: len(lines)]]:
            found.append(where + " not as sent")
        if counted and len(wanted) > len(lines):
            following, changed = wanted[len(lines)]
            count_line = 1 + len(count_words) + len(f"{counted}.")
            fewer = 1 + len(count_words) + len(f"{counted - 1}.") if counted > 1 else 0
            grows = 1 + len(following) - count_line + fewer + (note if changed else 0)
            if grows <= spare:
                found.append(where + " left out though it fits")
        return any(changed for _, changed in wanted[: len(lines)])

    def rendered(self, body: str, found: list[str]) -> tuple[set[str], bool]:
        """The arguments a rendered template shows, each whole or with its own count of what
        was cut, and whether a character of it was replaced."""
        shown, given, ends = "", "", {}
        for text, name in re.findall(r"([^{}]+)|\{(\w+)\}", self.template or ""):
            if text:
                given += text
                shown += "\n".join(
                    "".join(BOX if unshowable(char) else char for char in line)
                    for line in text.split("\n")
                )
            elif name in self.arguments:
                whole = own_json(self.arguments[name])
                shown += own_piece(whole)[0]
                given += whole[:200] + own_piece(whole)[0][200:]
                ends.setdefault(name, len(shown))
            else:
                shown += "[not given]"
                given += "[not given]"
        kept = len(shown)
        if body != shown:
            cut = re.fullmatch(r"(.*) \[cut; characters left out: (\d+)\]", body, re.DOTALL)
            kept = len(cut[1]) if cut else -1
            if cut is None or cut[1] != shown[:kept] or int(cut[2]) != len(shown) - kept:
                found.append("template")
                return set(), False
            if kept < 2799:
                found.append("template cut early")
        if kept > 3000:
            found.append("template too long")
        return {name for name, end in ends.items() if end <= kept}, shown[:kept] != given[:kept]


class Caller:
    """A seeded maker of a held call: its tool, its template, its arguments and what it carries
    beside them."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)

    def text(self) -> str:
        rng = self.rng
        roll = rng.random()
        if roll < 0.5:
            return rng.choice(["ticket_id", "title", "note", "force", "a", "b_2", "", "caf\u00e9"])
        if roll < 0.8:
            return "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 3)))
        if roll < 0.9:
            own = [BESIDE, NOT_SHOWN_ABOVE, REPLACED, NOT_SHOWN + "0.", MORE_BESIDE + "0."]
            return rng.choice(["", "x\n"]) + rng.choice(own)
        return rng.choice(["w", "\u202e", "\u00e9", '"']) * rng.randint(90, 400)

    def value(self, depth: int = 0) -> object:
        rng = self.rng
        roll = rng.random()
        if depth < 3 and roll < 0.15:
            return {self.text(): self.value(depth + 1) for _ in range(rng.randint(0, 3))}
        if depth < 3 and roll < 0.3:
            return [self.value(depth + 1) for _ in range(rng.randint(0, 4))]
        if roll < 0.7:
            return self.text()
        return rng.choice([0, 7, -3, 1.0, 1e100, True, False, None, 10**250])

    def items(self) -> dict:
        rng = self.rng
        count = rng.choice([0, 0, 1, 2, 3, 5, 8, 20, 60, 400])
        out: dict[str, object] = {}
        for index in range(count):
            key = self.text()[:250]  # a longer name is a look-alike and is never held
            out[key if key not in out else key + str(index)] = self.value()
        return out

    def template(self, arguments: dict) -> str | None:
        rng = self.rng
        if rng.random() < 0.35:
            return None
        names = [name for name in arguments if re.fullmatch(r"[A-Za-z0-9_]{1,64}", name)]
        parts: list[str] = []
        for _ in range(rng.randint(0, 6)):
            text = rng.choice(
                [" of ", "\n", ": ", "Change ", "a\u202eb", "\t", "x" * 40, "y" * 900]
            )
            parts.append(text if rng.random() < 0.95 else "z" * rng.randint(2700, 3300))
            if rng.random() < 0.7:
                parts.append("{" + rng.choice([*names, "ticket_id", "absent"]) + "}")
        return "".join(parts)

    def call(self) -> tuple[str, str | None, dict, dict]:
        tool = self.rng.choice(["delete_ticket", "delete_ticket", "del\u202eete", "t" * 300])
        arguments = self.items()
        known = self.rng.sample(["task", "inputResponses", "requestState"], self.rng.randint(0, 3))
        beside = {**{name: self.value() for name in known}, **self.items()}
        return tool, self.template(arguments), arguments, beside


PROPOSAL_SEEDS = seeds_from_environment(range(3000))


def test_a_proposal_shows_every_value_it_binds_or_says_how_much_it_left_out():
    failures: dict[int, list[str]] = {}
    for seed in PROPOSAL_SEEDS:
        tool, template, arguments, beside = Caller(seed).call()
        made = GuardConfig(
            tools=frozenset(), proposals={} if template is None else {tool: template}
        )
        text = proposal(made, tool, arguments, beside=beside)
        found = Reader(tool, template, arguments, beside).problems(text)
        if found:
            failures[seed] = found
    assert not failures, (len(failures), dict(list(failures.items())[:5]))


def answered_proposal(guard: Guard, message: dict) -> str | None:
    """The proposal a client is answered with for a call, or None when it is not held."""
    decision = guard.decide(message)
    if decision.guard != "held":
        return None
    text = decision.message["result"]["content"][0]["text"]
    _, _, rest = text.partition("\nProposal:\n")
    lines = rest.split("\n\nConfirmation token: ")[0].split("\n")
    assert all(line.startswith("  ") for line in lines)
    return "\n".join(line[2:] for line in lines)


def test_a_held_answer_shows_every_value_its_token_binds_or_says_how_much_it_left_out():
    """The same through the guard: what is bound is read from the call the client sent, all of
    `params` but the name, the arguments and `_meta`."""
    held = 0
    for seed in PROPOSAL_SEEDS:
        caller = Caller(seed)
        tool, template, *mappings = caller.call()
        if unshowable(tool):  # no such tool can be guarded
            tool = "delete_ticket"
        arguments, beside = (  # and no call with such a name is held
            {name: item for name, item in mapping.items() if not unsure(name)}
            for mapping in mappings
        )
        params = [("name", tool), ("arguments", arguments), ("_meta", {"k": 1}), *beside.items()]
        caller.rng.shuffle(params)
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": dict(params)}
        made = GuardConfig(
            tools=frozenset({tool}), proposals={} if template is None else {tool: template}
        )
        text = answered_proposal(Guard(made, lambda: 0.0), message)
        if text is None:
            continue
        held += 1
        bound = {
            name: item
            for name, item in message["params"].items()
            if name not in ("name", "arguments", "_meta")
        }
        assert Reader(tool, template, arguments, bound).problems(text) == [], seed
    assert held > 0.9 * len(PROPOSAL_SEEDS)


def test_the_random_calls_reach_every_kind_of_proposal():
    seen: dict[str, int] = {}
    for seed in range(1500):
        tool, template, arguments, beside = Caller(seed).call()
        text = proposal(config(template, tool), tool, arguments, beside=beside)
        for kind, there in {
            "template": template is not None,
            "listed under a template": NOT_SHOWN_ABOVE in text.split("\n"),
            "arguments counted": "\n" + NOT_SHOWN in text,
            "beside": bool(beside),
            "beside counted": "\n" + MORE_BESIDE in text,
            "cut": " [cut; characters left out: " in text,
            "replaced": text.endswith(REPLACED),
            "template cut": template is not None and len(text.split(NOT_SHOWN_ABOVE)[0]) > 2790,
            "nearly full": len(text) > 3950,
        }.items():
            seen[kind] = seen.get(kind, 0) + there
    assert all(count >= 30 for count in seen.values()), seen


def test_the_reader_reports_a_proposal_that_says_less_than_it_binds():
    arguments = {f"k{index:03d}": "v" * 90 for index in range(100)}
    beside = {f"b{index:03d}": index for index in range(100)}
    for template in (None, "Delete {k000}."):
        reader = Reader("delete_ticket", template, arguments, beside)
        text = proposal(config(template), "delete_ticket", arguments, beside=beside)
        assert reader.problems(text) == []
        lines = text.split("\n")
        count = next(line for line in lines if line.startswith(NOT_SHOWN))
        more = next(line for line in lines if line.startswith(MORE_BESIDE))
        for tampered, words in (
            (text.replace(count, NOT_SHOWN + "1."), "arguments do not add up"),
            (text.replace("\n" + count, ""), "arguments do not add up"),
            (text.replace("\n" + lines[4], ""), "arguments do not add up"),
            (text.replace("\n" + lines[4], "", 1).replace(count, NOT_SHOWN + "99."), "add up"),
            (text.replace('"k002": "v', '"k002": "w'), "arguments not as sent"),
            (text.replace(more, MORE_BESIDE + "1."), "beside do not add up"),
            (text.replace("\n" + more, ""), "beside do not add up"),
            (text.replace('"b002": 2', '"b002": 3'), "beside not as sent"),
            (text.split("\n" + BESIDE)[0], "beside missing"),
            (text + "\n" + REPLACED, "replaced note"),
            (text.replace('"v', '"\u200b', 1), "unseen"),
        ):
            assert tampered != text
            assert any(words in problem for problem in reader.problems(tampered)), words
    one = Reader("delete_ticket", "Note {note}", {"note": "x" * 300}, {})
    good = shown({"note": "x" * 300}, "Note {note}")
    assert one.problems(good) == []
    assert one.problems(good.replace("out: 102", "out: 101")) == ["template", "heading"]
    fits = Reader("delete_ticket", None, {"a": 1, "b": 2, "c": 3}, {})
    assert fits.problems('Tool: delete_ticket\n"a": 1\nArguments not shown: 2.') == [
        "arguments left out though it fits"
    ]
