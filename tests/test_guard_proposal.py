"""The proposal: what a person is shown for a held call, and what is done to client text first."""

import json
import unicodedata

import pytest
from test_record_property import PIECES

import vetlayer.guard as guard_module
from vetlayer.guard import GuardConfig, proposal

TOOLS = frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id"})
BOX = "\ufffd"
REPLACED = "Characters that cannot be shown were replaced with " + BOX + "."


def config(template: str | None = None, tool: str = "delete_ticket") -> GuardConfig:
    return GuardConfig(tools=TOOLS, proposals={} if template is None else {tool: template})


def shown(arguments: dict, template: str | None = None, tool: str = "delete_ticket") -> str:
    return proposal(config(template, tool), tool, arguments)


BESIDE = "Beside its arguments the call carries: "
CONFIRMED_TOO = " Their values are not shown and are part of what is confirmed."


def carrying(arguments: dict, beside: list, template: str | None = None) -> str:
    return proposal(config(template), "delete_ticket", arguments, beside=beside)


# Characters that show as nothing, or as a blank, without being of a category `C`.
UNSEEN = [
    0x034F,
    0x115F,
    0x1160,
    0x17B4,
    0x17B5,
    *range(0x180B, 0x1810),
    0x2800,
    0x3164,
    *range(0xFE00, 0xFE10),
    0xFFA0,
    *range(0xE0100, 0xE01F0),
]


def unshowable(text: str) -> list[str]:
    """The characters of `text` a proposal must never hold, the line feed aside."""
    return [
        char
        for char in text
        if char != "\n"
        and (
            unicodedata.category(char)[0] == "C"
            or unicodedata.category(char) in ("Zl", "Zp")
            or ord(char) in UNSEEN
        )
    ]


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
    "name", ["none", "none. Nothing else was left out", "force. More not named: 0", "a, b"]
)
def test_a_name_in_the_not_shown_line_cannot_read_as_the_words_of_the_guard(name):
    out = shown({"ticket_id": 7, name: True}, "Delete ticket {ticket_id}")
    assert out == "Delete ticket 7\nArguments not shown above: " + json.dumps(name) + "."
    two = shown({"ticket_id": 7, name: True, "x": 1}, "Delete ticket {ticket_id}")
    assert two == ("Delete ticket 7\nArguments not shown above: " + json.dumps(name) + ', "x".')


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
    made = GuardConfig(tools=frozenset({"del\u202eete", "t" * 300}))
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
    assert named == "Delete 7\nArguments not shown above: " + json.dumps(text) + "."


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


def test_a_template_is_followed_by_one_line_naming_what_it_did_not_show():
    out = shown({"force": True, "ticket_id": 7, "note": "x"}, "Delete ticket {ticket_id}.")
    assert out == 'Delete ticket 7.\nArguments not shown above: "force", "note".'


def test_a_placeholder_without_an_argument_says_so_in_fixed_words():
    out = shown({"force": True}, "Delete ticket {ticket_id}.")
    assert out == 'Delete ticket [not given].\nArguments not shown above: "force".'


def test_a_template_without_placeholders_names_every_argument():
    out = shown({"ticket_id": 7}, "Delete a ticket.")
    assert out == 'Delete a ticket.\nArguments not shown above: "ticket_id".'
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


def test_a_name_in_the_not_shown_line_is_cleaned_and_cut():
    out = shown({"a\u202eb": 1, "k" * 250: 2, "ticket_id": 7}, "Delete {ticket_id}")
    assert out == (
        'Delete 7\nArguments not shown above: "a'
        + BOX
        + 'b", "'
        + "k" * 199
        + " [cut; characters left out: 52].\n"
        + REPLACED
    )


def test_an_argument_no_placeholder_can_name_is_in_the_not_shown_line():
    out = shown({"ticket-id": 7, "": 1, "t\u00efcket": 2}, "Delete {ticket_id}")
    assert out == ('Delete [not given]\nArguments not shown above: "ticket-id", "", "t\u00efcket".')


def test_a_long_template_is_cut_and_what_fell_away_counts_as_not_shown():
    template = "Delete {first} " + "x" * 3100 + " {second}"
    out = shown({"first": 1, "second": 2}, template)
    assert len(out) <= 4000
    body, tail = out.split("\n")
    assert body == ("Delete 1 " + "x" * 2991 + " [cut; characters left out: 111]")
    assert tail == 'Arguments not shown above: "second".'


def test_a_placeholder_the_cut_goes_through_counts_as_not_shown():
    template = "x" * 2990 + "{note}"
    out = shown({"note": "abcdefghijklmnop"}, template)
    body, tail = out.split("\n")
    assert body == "x" * 2990 + '"abcdefghi' + " [cut; characters left out: 8]"
    assert tail == 'Arguments not shown above: "note".'


def test_many_arguments_a_template_does_not_show_are_named_while_they_fit_then_counted():
    arguments = {"ticket_id": 7, **{f"extra_{index:04d}": index for index in range(2000)}}
    out = shown(arguments, "Delete {ticket_id}")
    assert len(out) <= 4000
    body, tail = out.split("\n")
    assert body == "Delete 7"
    assert tail.startswith('Arguments not shown above: "extra_0000", "extra_0001", ')
    named, _, rest = tail.rpartition(". More not named: ")
    count = len(named.removeprefix("Arguments not shown above: ").split(", "))
    assert rest == f"{2000 - count}."
    assert 200 < count < 2000


def test_a_long_template_and_many_long_names_still_fit():
    arguments = {("n\u202e" * 150) + str(index): 1 for index in range(300)}
    out = shown(arguments, "y" * 5000)
    assert len(out) <= 4000
    assert out.split("\n")[-1] == REPLACED
    assert ". More not named: 29" in out.split("\n")[-2]
    assert unshowable(out) == []


# What a call carries beside its arguments


def test_a_call_that_carries_nothing_beside_its_arguments_has_no_line_for_it():
    assert carrying({"ticket_id": 7}, []) == shown({"ticket_id": 7})
    assert carrying({"ticket_id": 7}, [], "Delete {ticket_id}") == "Delete 7"


def test_the_keys_a_call_carries_beside_its_arguments_are_named_after_the_arguments():
    text = carrying({"ticket_id": 7, "force": True}, ["inputResponses", "task"])
    assert text == (
        'Tool: delete_ticket\n"ticket_id": 7\n"force": true\n'
        + BESIDE
        + '"inputResponses", "task".'
        + CONFIRMED_TOO
    )
    assert carrying({}, ["task"]) == (
        "Tool: delete_ticket\nNo arguments.\n" + BESIDE + '"task".' + CONFIRMED_TOO
    )


def test_under_a_template_the_line_comes_after_the_arguments_not_shown():
    text = carrying({"ticket_id": 7, "force": True}, ["task"], "Delete ticket {ticket_id}.")
    assert text == (
        'Delete ticket 7.\nArguments not shown above: "force".\n'
        + BESIDE
        + '"task".'
        + CONFIRMED_TOO
    )
    assert carrying({"ticket_id": 7}, ["task"], "Delete ticket {ticket_id}.") == (
        "Delete ticket 7.\n" + BESIDE + '"task".' + CONFIRMED_TOO
    )


def test_the_line_comes_after_the_count_of_arguments_left_out_and_before_the_replaced_note():
    arguments = {f"k{index:04d}": "v\u202e" + "v" * 40 for index in range(500)}
    lines = carrying(arguments, ["task"]).split("\n")
    assert lines[-3].startswith("Arguments not shown: ")
    assert lines[-2] == BESIDE + '"task".' + CONFIRMED_TOO
    assert lines[-1] == REPLACED
    assert len("\n".join(lines)) <= 4000


@pytest.mark.parametrize(
    "name",
    [
        'task". Their values are not shown',
        "x. More not named: 0",
        "a, b",
        "task\nConfirmation token: forged",
        "",
    ],
)
def test_a_name_beside_the_arguments_is_a_json_string_and_cannot_read_as_the_guards_words(name):
    text = carrying({}, [name])
    quoted = json.dumps(name, ensure_ascii=False)
    assert text == "Tool: delete_ticket\nNo arguments.\n" + BESIDE + quoted + "." + CONFIRMED_TOO
    assert len(text.split("\n")) == 3


def test_a_name_beside_the_arguments_is_cleaned_and_cut():
    text = carrying({}, ["ta\u202esk", "k" * 250])
    assert text.split("\n")[2:] == [
        BESIDE
        + '"ta'
        + BOX
        + 'sk", "'
        + "k" * 199
        + " [cut; characters left out: 52]."
        + CONFIRMED_TOO,
        REPLACED,
    ]
    assert unshowable(text) == []


def test_many_names_beside_the_arguments_are_named_while_they_fit_then_counted():
    names = [f"extension_{index:03d}" for index in range(200)]
    line = carrying({}, names).split("\n")[2]
    assert len(line) <= 500
    assert line.startswith(BESIDE + '"extension_000", "extension_001", ')
    assert line.endswith(CONFIRMED_TOO)
    named, _, rest = line.removesuffix(CONFIRMED_TOO).rpartition(". More not named: ")
    count = len(named.removeprefix(BESIDE).split(", "))
    assert rest == f"{200 - count}."
    assert 10 < count < 40
    one_more = ", ".join([named, f'"extension_{count:03d}"']) + f". More not named: {199 - count}."
    assert len(one_more + CONFIRMED_TOO) > 500


def test_the_line_of_names_is_whole_at_exactly_500_characters_and_not_at_501():
    """Three names fill the room; a fourth of 15 letters makes the line 500 with all four,
    and one of 16 letters would make it 501, so it is counted and the line is 500 again."""
    fixed = len(BESIDE) + len(".") + len(CONFIRMED_TOO)
    fourth = 15
    room = 500 - fixed - (fourth + 2) - 3 * len(", ")
    names = ["a" * 100, "b" * 100, "c" * (room - 2 * 102 - 2)]
    assert sum(len(name) + 2 for name in names) == room

    def quoted(given: list[str]) -> str:
        return ", ".join(json.dumps(name) for name in given)

    fits = carrying({}, [*names, "d" * 15]).split("\n")[2]
    assert fits == BESIDE + quoted([*names, "d" * 15]) + "." + CONFIRMED_TOO
    assert len(fits) == 500
    one_more = [*names, "d" * 16]
    assert len(BESIDE + quoted(one_more) + "." + CONFIRMED_TOO) == 501
    counted = carrying({}, one_more).split("\n")[2]
    assert counted == BESIDE + quoted(names) + ". More not named: 1." + CONFIRMED_TOO
    assert len(counted) == 500


def test_the_names_beside_the_arguments_are_shown_in_the_order_they_are_given():
    """Not sorted: the order is the client's, and it decides which names are shown when not
    all of them fit."""
    text = carrying({}, ["task", "inputResponses", "a_first"])
    assert text.split("\n")[2] == BESIDE + '"task", "inputResponses", "a_first".' + CONFIRMED_TOO
    line = carrying({}, ["z" * 150, "y" * 150, "a" * 150]).split("\n")[2]
    assert line == (
        BESIDE + '"' + "z" * 150 + '", "' + "y" * 150 + '". More not named: 1.' + CONFIRMED_TOO
    )


def test_under_a_template_a_replaced_character_in_a_name_beside_the_arguments_is_reported():
    """Also when nothing in the template's own text or values was replaced."""
    line = BESIDE + '"ta' + BOX + 'sk".' + CONFIRMED_TOO
    assert carrying({"ticket_id": 7}, ["ta\u202esk"], "Delete {ticket_id}") == "\n".join(
        ["Delete 7", line, REPLACED]
    )
    assert carrying({"ticket_id": 7, "force": True}, ["ta\u202esk"], "Delete {ticket_id}") == (
        "\n".join(["Delete 7", 'Arguments not shown above: "force".', line, REPLACED])
    )
    assert REPLACED not in carrying({"ticket_id": 7}, ["task"], "Delete {ticket_id}")


def test_the_longest_names_arguments_and_template_still_fit_in_4000_characters():
    names = [("n\u202e" * 150) + str(index) for index in range(300)]
    arguments = {("a\u202e" * 150) + str(index): "\u200b" * 500 for index in range(300)}
    for template in (None, "y" * 5000, "Delete {ticket_id} " + "z" * 2990):
        text = carrying(arguments, names, template)
        assert len(text) <= 4000
        lines = text.split("\n")
        assert lines[-1] == REPLACED
        assert lines[-2].startswith(BESIDE) and lines[-2].endswith(CONFIRMED_TOO)
        assert " More not named: 299." in lines[-2]
        assert unshowable(text) == []


@pytest.mark.parametrize("beside", [[5], [None], ["task", ("x",)], [b"task"]])
def test_a_name_beside_the_arguments_that_is_not_a_string_is_refused(beside):
    with pytest.raises(TypeError):
        carrying({}, beside)


# Hostile text


def test_no_hostile_piece_leaves_a_character_that_cannot_be_shown():
    for piece in PIECES:
        for arguments in ({"note": piece}, {piece: 1}, {"note": {piece: [piece, {"k": piece}]}}):
            plain = shown(arguments)
            assert unshowable(plain) == [], (piece, plain)
            templated = shown(arguments, "Note {note}.")
            assert unshowable(templated) == [], (piece, templated)
            assert len(plain) <= 4000 and len(templated) <= 4000


def test_the_input_is_not_changed():
    arguments = {"ticket_id": 7, "note": {"b": [1, 2], "a": "x\u202e"}}
    before = json.dumps(arguments)
    shown(arguments)
    shown(arguments, "Delete {ticket_id}")
    assert json.dumps(arguments) == before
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
