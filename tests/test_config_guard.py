"""The `[guard]` table of the proxy's config file: every refusal, none with a value of the file."""

import dataclasses
import inspect
import json
import stat
from pathlib import Path

import pytest
from test_config import PREFIX, SECRET, SENTENCES, put, refusal
from test_guard import (
    ARGS,
    CHANGING_PARAMETER_MESSAGE,
    CHANGING_TOKEN_MESSAGE,
    EDGES_PARAMETER_MESSAGE,
    EDGES_TOOL_MESSAGE,
    EXPIRES_MESSAGE,
    IDEMPOTENCY_MESSAGE,
    IDEMPOTENCY_TOKEN_MESSAGE,
    MAX_CALLS_MESSAGE,
    PROPOSALS_MESSAGE,
    TEMPLATE_MESSAGE,
    TOKEN_PARAM_MESSAGE,
    TOOLS_MESSAGE,
    UNSEEN_PARAMETER_MESSAGE,
    UNSEEN_TOOL_MESSAGE,
    Clock,
    Tokens,
    call,
)
from test_guard_property import NEWER, UNSEEN
from test_guard_proposal import NOT_TEMPLATES, TEMPLATES
from test_record_property import PIECES

import vetlayer.config as config_module
import vetlayer.guard as guard_module
from vetlayer.config import CONFIG_ERRORS, GUARD_CONFIG_ERRORS, Config, ConfigError, load_config
from vetlayer.guard import MAX_FOLDED, Guard, GuardConfig, fold_shown, is_template, proposal
from vetlayer.record import Allowlist

# A second marker, which is also a legal token parameter.
MARK = SECRET.replace("-", "_")
FILE = PREFIX + "config.toml: "

GUARD_SENTENCES = {
    "guard_not_table": FILE + "guard must be a table.",
    "unknown_guard_key": FILE
    + "[guard] has a key that is not known; the keys are tools, expires_s, max_calls, "
    "token_param, require_recording, proposal and idempotency.",
    "tools_type": FILE + "[guard] tools must be an array of strings.",
    "tools_many": FILE + "[guard] tools holds more than 1000 entries.",
    "tools_entry": FILE
    + "[guard] tools entry {0} is not a tool name of 1 to 200 characters without a control "
    "or invisible character and without white space at either end.",
    "tools_repeat": FILE + "[guard] tools entry {0} repeats an earlier entry.",
    "tools_star": FILE
    + "[guard] tools entry {0} is *; the guard list holds exact tool names and has no wildcard.",
    "expires_s": FILE + "[guard] expires_s must be a whole number from 30 to 3600.",
    "max_calls": FILE + "[guard] max_calls must be a whole number from 1 to 1000000000.",
    "token_param": FILE
    + "[guard] token_param must be 1 to 64 of the characters A-Z, a-z, 0-9 and underscore.",
    "token_param_changing": FILE
    + "[guard] token_param must not be __proto__ or json_class: some servers read such a key as "
    "a change to an object, not as a name. Give it another name.",
    "require_recording": FILE + "[guard] require_recording must be true or false.",
    "proposal_not_table": FILE + "[guard] proposal must be a table.",
    "proposal_tool": FILE + "[guard.proposal] has a key that is not an entry of [guard] tools.",
    "proposal_template": FILE
    + "[guard.proposal] has a value that is not a template: a string of at most 2000 "
    "characters whose only braces are {name} placeholders.",
    "idempotency_not_table": FILE + "[guard] idempotency must be a table.",
    "idempotency_tool": FILE
    + "[guard.idempotency] has a key that is not an entry of [guard] tools.",
    "idempotency_name": FILE
    + "[guard.idempotency] has a value that is not a parameter name: a string of 1 to 200 "
    "characters without a control or invisible character and without white space at either end.",
    "idempotency_token_param": FILE
    + "[guard.idempotency] has a value that is the token parameter or looks like it.",
    "idempotency_changing": FILE
    + "[guard.idempotency] has a value that is __proto__, << or json_class: some servers read "
    "such a key as a change to an object, not as a name. Remove that entry or name another "
    "parameter.",
    "keep_token_param": FILE
    + "[record] keep entry {0} names the token parameter of [guard] or a name that looks "
    "like it, is longer than 256 characters, or has a character VetLayer does not know.",
    "line_separator": PREFIX
    + "config.toml has a line separator that TOML does not read as the end of a line "
    "(U+0085, U+2028 or U+2029); remove it, or write it as an escape inside a string.",
}
ALL_SENTENCES = {**SENTENCES, **GUARD_SENTENCES}


def sentence(key: str, position: int | None = None) -> str:
    text = ALL_SENTENCES[key]
    return text if position is None else text.replace("{0}", str(position))


def q(text: str) -> str:
    """`text` as a TOML basic string, with every character outside printable ASCII escaped."""
    out = []
    for char in text:
        code = ord(char)
        if char in '"\\':
            out.append("\\" + char)
        elif 0x20 <= code < 0x7F:
            out.append(char)
        elif code <= 0xFFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(f"\\U{code:08x}")
    return '"' + "".join(out) + '"'


def guard(*lines: str) -> str:
    return "[guard]\n" + "".join(line + "\n" for line in lines)


def under(table: str, *lines: str, tools: str | None = None) -> str:
    """A file whose `[guard.<table>]` holds `lines`; the tools are two, one of them marked."""
    listed = f'["delete_ticket", "{SECRET}"]' if tools is None else tools
    return f"[guard]\ntools = {listed}\n[guard.{table}]\n" + "".join(x + "\n" for x in lines)


def loader_key(directory) -> str | None:
    """The key of the refusal `load_config` gives, or None when it gives a config."""
    try:
        load_config(directory)
    except ConfigError as error:
        return error.key
    return None


def test_the_table_of_guard_sentences_is_the_one_in_these_tests():
    assert dict(GUARD_CONFIG_ERRORS) == GUARD_SENTENCES
    assert not set(GUARD_CONFIG_ERRORS) & set(CONFIG_ERRORS)
    for key, text in GUARD_SENTENCES.items():
        assert text.startswith(PREFIX + "config.toml") and text.endswith(".")
        assert str(ConfigError(key)) == text
        assert ConfigError(key).key == key


def test_a_position_is_written_into_its_sentence_and_nothing_else_is_filled_in():
    assert str(ConfigError("tools_entry", 7)) == GUARD_SENTENCES["tools_entry"].replace("{0}", "7")
    assert str(ConfigError("tools_repeat", 0)).startswith(FILE + "[guard] tools entry 0 repeats")
    assert str(ConfigError("keep_token_param", 12)).startswith(FILE + "[record] keep entry 12 ")
    assert "{name}" in str(ConfigError("proposal_template"))
    assert "{name}" in str(ConfigError("proposal_template", 3))


# Refusals first: each row is a file, the key of its sentence, and a position when it has one.

NOT_A_TABLE = [
    f'guard = "{SECRET}"\n',
    "guard = 5\n",
    "guard = true\n",
    f'guard = ["{SECRET}"]\n',
    f'[[guard]]\ntools = ["{SECRET}"]\n',
    f"[record]\nmax_file_mb = 8\n[[guard]]\n{SECRET} = 1\n",
    "guard = 2000-01-01\n",
]

UNKNOWN_KEY = [
    guard(f"{SECRET} = 1"),
    guard(f'keep = ["{SECRET}"]'),
    guard("proposals = {}"),
    guard("Tools = []"),
    guard("enabled = false"),
    guard("off = true"),
    guard('tool = "delete_ticket"'),
    guard("max_file_mb = 8"),
    guard('tools = ["delete_ticket"]', f'{SECRET} = "x"'),
    f"[guard.{SECRET}]\n",
    f'[guard]\ntools = []\n[guard.proposal]\n[guard.{SECRET}]\nx = "{SECRET}"\n',
    "guard = { on = false }\n",
    f'guard.{SECRET} = "x"\n',
]

TOOLS_TYPE = [
    guard(f'tools = "{SECRET}"'),
    guard("tools = 5"),
    guard("tools = true"),
    guard("tools = [5]"),
    guard("tools = [1.5]"),
    guard(f'tools = ["delete_ticket", ["{SECRET}"]]'),
    guard(f'tools = {{ a = "{SECRET}" }}'),
    guard(f'tools = ["{SECRET}", true]'),
    guard(f'tools = ["{SECRET}", {{ name = "delete_ticket" }}]'),
    f"[guard.tools]\n{SECRET} = 1\n",
]

# A look-alike of the token parameter by a character that cannot be seen.
UNSEEN_LOOKALIKE = "confirm\u200b_token"

# Characters a reader of the file cannot see or cannot be shown: every Unicode category that
# starts with `C`, and the line and paragraph separators. A surrogate cannot stand in a file.
INVISIBLE = {
    "zero width space": "\u200b",
    "zero width non-joiner": "\u200c",
    "zero width joiner": "\u200d",
    "word joiner": "\u2060",
    "byte order mark": "\ufeff",
    "soft hyphen": "\u00ad",
    "left-to-right mark": "\u200e",
    "arabic letter mark": "\u061c",
    "right-to-left override": "\u202e",
    "left-to-right embedding": "\u202a",
    "pop directional formatting": "\u202c",
    "left-to-right isolate": "\u2066",
    "pop directional isolate": "\u2069",
    "mongolian vowel separator": "\u180e",
    "tag letter": "\U000e0041",
    "private use": "\ue000",
    "private use in plane 15": "\U000f0000",
    "not assigned": "\u0378",
    "noncharacter": "\uffff",
    "line separator": "\u2028",
    "paragraph separator": "\u2029",
    "next line": "\u0085",
    "null": "\u0000",
    # Of no category `C`: letters, marks and a symbol that show as nothing or as a blank.
    "hangul filler": "\u3164",
    "halfwidth hangul filler": "\uffa0",
    "hangul choseong filler": "\u115f",
    "blank hieroglyph": "\U00013441",
    "null notehead": "\U0001d159",
    "combining grapheme joiner": "\u034f",
    "variation selector 16": "\ufe0f",
    "variation selector 17": "\U000e0100",
    "blank braille pattern": "\u2800",
    "object replacement character": "\ufffc",
}

# Characters that stay: they can be seen, or they are a space inside a name.
SEEN_INSIDE = {
    "space": " ",
    "no-break space": "\u00a0",
    "ideographic space": "\u3000",
    "letter with a diaeresis": "\u00f6",
    "combining acute accent": "\u0301",
    "bicycle": "\U0001f6b2",
    "full stop": ".",
    "colon": ":",
}

BAD_TOOL_NAMES = [
    "",
    " ",
    SECRET + " ",
    " " + SECRET,
    SECRET + "\n",
    "\t" + SECRET,
    SECRET + "\u0000x",
    "de\nlete" + SECRET,
    SECRET + "\u007f",
    "\u0085" + SECRET,
    "\u3000" + SECRET,
    "\u001b[31m" + SECRET,
    SECRET + "x" * (201 - len(SECRET)),
    "x" * 201,
    *["delete" + char + "ticket" for char in INVISIBLE.values()],
    SECRET + "\u200b",
    "\ufeff" + SECRET,
    "\u202e" + SECRET + "\u202c",
]

NOT_WHOLE_NUMBERS = [
    f'"{SECRET}"',
    '"300"',
    "true",
    "false",
    "300.0",
    "1e3",
    "inf",
    "nan",
    "[300]",
    "2000-01-01",
    "{ s = 300 }",
]

BAD_TOKEN_PARAMS = [
    q(SECRET),
    q(""),
    q("a" * 65),
    q("confirm token"),
    q("confirm-token"),
    q("confirm_token\n"),
    q(" confirm_token"),
    q("confirm_token "),
    q("t\u00f6ken"),
    q("\uff54oken"),
    q("{confirm_token}"),
    q("confirm.token"),
    "5",
    "true",
    f'["{SECRET}"]',
    f'{{ name = "{SECRET}" }}',
]

LOOKS_LIKE_THE_TOKEN_PARAM = [
    "confirm_token",
    "Confirm_Token",
    "CONFIRM_TOKEN",
    "confirm_token ",
    " confirm_token",
    "con-firm_token",
    "confirm_token!",
    "\uff43\uff4f\uff4e\uff46\uff49\uff52\uff4d_\uff54\uff4f\uff4b\uff45\uff4e",
]

BAD_PARAMETER_NAMES = [
    *[q("idempotency" + char + "key") for char in INVISIBLE.values()],
    *[q(name) for name in (" ", "\u00a0", SECRET + " ", " " + SECRET, SECRET + "\u00a0")],
    *[q(name) for name in ("\u3000" + SECRET, SECRET + "\u2003")],
    q(UNSEEN_LOOKALIKE),
    q(SECRET + "\u200b"),
    q("\ufeff" + SECRET),
    "5",
    "true",
    "1.5",
    f'["{SECRET}"]',
    f'{{ name = "{SECRET}" }}',
    q(""),
    q("x" * 201),
    q(SECRET + "x" * 200),
    q(SECRET + "\u0000"),
    q("a\nb" + SECRET),
    q(SECRET + "\u007f"),
    q("\u0085" + SECRET),
]

NOT_A_SUBTABLE = [f'"{SECRET}"', f'["{SECRET}"]', "5", "true", f'[{{ a = "{SECRET}" }}]']

NOT_A_GUARDED_TOOL = [
    f'{q(SECRET + "-other")} = "x"',
    'Delete_Ticket = "x"',
    '"delete_ticket " = "x"',
    '"*" = "x"',
    '"" = "x"',
    f'delete_ticket = "x"\npost_tickets = "{SECRET}"',
]

# What `str.splitlines` and many editors break a line at, and TOML does not.
LINE_SEPARATORS = ["\u0085", "\u2028", "\u2029"]

# Files in which `[guard]` stands on a line of its own for a reader, and in a comment for TOML.
GUARD_IN_A_COMMENT = [
    '# guard the write tools{0}[guard]{0}tools = ["delete_ticket"]\n',
    '[record]\nmax_file_mb = 8  # the cap{0}[guard]{0}tools = ["delete_ticket"]\n',
]

RAW_SEPARATOR = [
    *GUARD_IN_A_COMMENT,
    "{0}",
    "# a comment{0}\n",
    "[record]\nmax_file_mb = 8 # the cap{0}\n",
    '[record]\nkeep = ["*:args.a{0}b"]\n',
    "[guard]\ntools = ['delete{0}ticket']\n",
    f'[guard]\ntools = ["{SECRET}"]\n[guard.proposal]\n"{SECRET}" = "Delete{{0}}{SECRET}"\n',
    f"[guard]\ntools = [\"{SECRET}\"]\n[guard.idempotency]\n\"{SECRET}\" = '''key{{0}}'''\n",
    f'[upstream]\ncommand = "{SECRET}{{0}}"\n',
    f"[{SECRET}]{{0}}\n",
    f"this is not toml {SECRET}{{0}}\n",
]

GUARD_REFUSED: list[tuple[str, str, int | None]] = [
    *[
        (shape.replace("{0}", separator), "line_separator", None)
        for shape in RAW_SEPARATOR
        for separator in LINE_SEPARATORS
    ],
    *[(text, "guard_not_table", None) for text in NOT_A_TABLE],
    *[(text, "unknown_guard_key", None) for text in UNKNOWN_KEY],
    *[(text, "tools_type", None) for text in TOOLS_TYPE],
    *[
        (guard(f'tools = ["delete_ticket", "post_tickets", {q(name)}]'), "tools_entry", 2)
        for name in BAD_TOOL_NAMES
    ],
    (guard(f"tools = [{q(SECRET + ' ')}]"), "tools_entry", 0),
    (guard(f'tools = ["{SECRET}", "delete_ticket", "{SECRET}"]'), "tools_repeat", 2),
    (guard('tools = ["delete_ticket", "delete_ticket"]'), "tools_repeat", 1),
    (guard('tools = ["*"]'), "tools_star", 0),
    (guard(f'tools = ["{SECRET}", "delete_ticket", "*"]'), "tools_star", 2),
    (guard('tools = ["*", "*"]'), "tools_star", 0),
    (under("proposal", '"*" = "Delete"', tools=f'["{SECRET}", "*"]'), "tools_star", 1),
    (under("idempotency", '"*" = "key"', tools=f'["{SECRET}", "*"]'), "tools_star", 1),
    *[(guard(f"expires_s = {value}"), "expires_s", None) for value in NOT_WHOLE_NUMBERS],
    *[
        (guard(f"expires_s = {value}"), "expires_s", None)
        for value in ("29", "3601", "0", "-300", "100000000000000000000000000000000")
    ],
    *[(guard(f"max_calls = {value}"), "max_calls", None) for value in NOT_WHOLE_NUMBERS],
    *[
        (guard(f"max_calls = {value}"), "max_calls", None)
        for value in ("0", "-1", "1000000001", "100000000000000000000000000000000", "0x3b9aca01")
    ],
    (guard("require_recording = 1"), "require_recording", None),
    (guard(f'require_recording = "{SECRET}"'), "require_recording", None),
    *[(guard(f"token_param = {value}"), "token_param", None) for value in BAD_TOKEN_PARAMS],
    *[(guard(f"proposal = {value}"), "proposal_not_table", None) for value in NOT_A_SUBTABLE],
    (
        f'[guard]\ntools = ["delete_ticket"]\n[[guard.proposal]]\ndelete_ticket = "{SECRET}"\n',
        "proposal_not_table",
        None,
    ),
    *[(under("proposal", line), "proposal_tool", None) for line in NOT_A_GUARDED_TOOL],
    (f'[guard.proposal]\ndelete_ticket = "{SECRET}"\n', "proposal_tool", None),
    (under("proposal", f'delete_ticket = "{SECRET}"', tools="[]"), "proposal_tool", None),
    *[
        (under("proposal", f"{q(SECRET)} = {value}"), "proposal_template", None)
        for value in ("5", "true", "1.5", f'["{SECRET}"]', "2000-01-01")
    ],
    (f'[guard]\ntools = ["a"]\n[guard.proposal.a]\n{SECRET} = "x"\n', "proposal_template", None),
    *[
        (under("proposal", f"delete_ticket = {q(text)}"), "proposal_template", None)
        for text in [
            *NOT_TEMPLATES,
            "Delete {" + SECRET + "}",
            "{" + SECRET,
            SECRET + "}",
            SECRET + "x" * (2001 - len(SECRET)),
            "Delete {ticket_id} " * 100 + "x" * 101,
        ]
    ],
    *[(guard(f"idempotency = {value}"), "idempotency_not_table", None) for value in NOT_A_SUBTABLE],
    (
        f'[guard]\ntools = ["post_tickets"]\n[[guard.idempotency]]\npost_tickets = "{SECRET}"\n',
        "idempotency_not_table",
        None,
    ),
    *[(under("idempotency", line), "idempotency_tool", None) for line in NOT_A_GUARDED_TOOL],
    (f'[guard.idempotency]\npost_tickets = "{SECRET}"\n', "idempotency_tool", None),
    (under("idempotency", f'post_tickets = "{SECRET}"', tools="[]"), "idempotency_tool", None),
    *[
        (under("idempotency", f"{q(SECRET)} = {value}"), "idempotency_name", None)
        for value in BAD_PARAMETER_NAMES
    ],
    (f'[guard]\ntools = ["a"]\n[guard.idempotency.a]\n{SECRET} = "x"\n', "idempotency_name", None),
    *[
        (under("idempotency", f"{q(SECRET)} = {q(name)}"), "idempotency_token_param", None)
        for name in LOOKS_LIKE_THE_TOKEN_PARAM
    ],
    *[
        (
            f'[guard]\ntools = ["post_tickets"]\ntoken_param = "{MARK}"\n'
            f"[guard.idempotency]\npost_tickets = {q(name)}\n",
            "idempotency_token_param",
            None,
        )
        for name in (MARK, MARK.upper(), MARK.replace("_", "_-", 1), MARK + "?")
    ],
    *[
        (under("idempotency", f"{q(SECRET)} = {q(name)}"), "idempotency_changing", None)
        for name in ("__proto__", "<<", "json_class")
    ],
    *[
        (guard(f"tools = [{q(SECRET)}]", f"token_param = {q(name)}"), "token_param_changing", None)
        for name in ("__proto__", "json_class")
    ],
    (f'[record]\nkeep = ["{SECRET}:args.confirm_token"]\n[guard]\n', "keep_token_param", 0),
    (
        '[record]\nkeep = ["*:args.status", "*:args.limit", "*:args.confirm_token"]\n[guard]\n',
        "keep_token_param",
        2,
    ),
    *[
        (f"[guard]\n[record]\nkeep = [{q(entry)}]\n", "keep_token_param", 0)
        for entry in [
            *["delete_ticket:args." + name.strip() for name in LOOKS_LIKE_THE_TOKEN_PARAM],
            "delete_ticket:args." + UNSEEN_LOOKALIKE,
            "*:args.CONFIRM_TOKEN." + SECRET,
            "*:args.confirm_token.value",
            SECRET + ":with:colons:args.confirm_token",
            "*:result.status:args.Confirm_Token",
        ]
    ],
    ('guard = {}\n[record]\nkeep = ["*:args.confirm_token"]\n', "keep_token_param", 0),
    (
        f'[record]\nkeep = ["{SECRET}:args.ok", "*:args.{MARK.upper()}"]\n'
        f'[guard]\ntoken_param = "{MARK}"\n',
        "keep_token_param",
        1,
    ),
]


@pytest.mark.parametrize(("text", "key", "position"), GUARD_REFUSED)
def test_a_guard_table_that_is_not_in_the_format_is_refused_with_its_fixed_sentence(
    tmp_path, text, key, position
):
    error = refusal(put(tmp_path, text))
    assert error.key == key
    assert str(error) == sentence(key, position)
    for mark in (SECRET, MARK):
        assert mark not in str(error) and mark not in repr(error)


def test_every_guard_sentence_has_a_refused_file():
    assert {key for _, key, _ in GUARD_REFUSED} | {"tools_many"} == set(GUARD_SENTENCES)


def test_more_than_a_thousand_tools_are_refused_before_any_is_looked_at(tmp_path):
    names = ", ".join(f'"t{n}"' for n in range(1001))
    assert refusal(put(tmp_path, guard(f"tools = [{names}]"))).key == "tools_many"
    numbers = ", ".join(["1"] * 1001)
    error = refusal(put(tmp_path, guard(f"tools = [{numbers}]")))
    assert error.key == "tools_many"
    assert str(error) == GUARD_SENTENCES["tools_many"]
    same = ", ".join(['""'] * 1001)
    assert refusal(put(tmp_path, guard(f"tools = [{same}]"))).key == "tools_many"


@pytest.mark.parametrize(
    ("text", "key", "position"),
    [
        (guard('tools = ["a", "a", ""]'), "tools_repeat", 1),
        (guard('tools = ["a", "", "a"]'), "tools_entry", 1),
        (guard('tools = ["a", " a"]'), "tools_entry", 1),
        (guard('tools = ["*", ""]'), "tools_star", 0),
        (guard('tools = ["a", "a", "*"]'), "tools_repeat", 1),
        (guard("tools = 5", f"{SECRET} = 1"), "unknown_guard_key", None),
        (guard("tools = 5", "expires_s = 1"), "tools_type", None),
        (guard("expires_s = 1", "max_calls = 0"), "expires_s", None),
        (guard("max_calls = 0", "require_recording = 1"), "max_calls", None),
        (guard("require_recording = 1", 'token_param = ""'), "require_recording", None),
        (guard('token_param = ""', "proposal = 5"), "token_param", None),
        (guard("proposal = 5", "idempotency = 5"), "proposal_not_table", None),
        (f"[guard]\ntools = 5\n[upstream]\n{SECRET} = 1\n", "upstream_table", None),
        (f"[guard]\ntools = 5\n[{SECRET}]\n", "unknown_table", None),
        (f'[guard]\ntools = 5\n[record]\n{SECRET} = "x"\n', "unknown_record_key", None),
        ("[guard]\ntools = 5\n[record]\nmax_file_mb = 0\n", "max_file_mb", None),
        (f'[guard]\n[record]\nkeep = ["*:args.confirm_token", "{SECRET}"]\n', "keep_entry", 1),
        ('[guard]\nexpires_s = 1\n[record]\nkeep = ["*:args.confirm_token"]\n', "expires_s", None),
        (
            '[guard]\ntoken_param = "a b"\n[record]\nkeep = ["*:args.confirm_token"]\n',
            "token_param",
            None,
        ),
    ],
)
def test_the_first_thing_wrong_is_the_one_that_is_named(tmp_path, text, key, position):
    error = refusal(put(tmp_path, text))
    assert error.key == key
    assert str(error) == sentence(key, position)


def test_the_sentence_for_an_unknown_table_names_both_tables(tmp_path):
    error = refusal(put(tmp_path, f"[guards]\n{SECRET} = 1\n"))
    assert error.key == "unknown_table"
    assert str(error) == (
        PREFIX + "config.toml has a table or key that is not known; "
        "the tables are [record] and [guard]."
    )


# A name holds no character that cannot be seen


def test_a_proposal_shows_the_characters_called_invisible_replaced_and_no_other():
    shown = GuardConfig(tools=frozenset())
    for name, char in INVISIBLE.items():
        assert "\ufffd" in proposal(shown, "delete" + char + "ticket", {}), name
    for name, char in SEEN_INSIDE.items():
        assert "\ufffd" not in proposal(shown, "delete" + char + "ticket", {}), name


PLACES_IN_A_NAME = ["{0}" + SECRET, SECRET[:6] + "{0}" + SECRET[6:], SECRET + "{0}"]


@pytest.mark.parametrize("place", PLACES_IN_A_NAME, ids=["start", "middle", "end"])
def test_a_filler_a_selector_or_a_blank_anywhere_in_a_name_is_refused(tmp_path, place):
    """Every character that shows as nothing or as a blank without being of a category `C`: a
    person reads `delete_ticket`, and calls of `delete_ticket` would be refused, never held."""
    assert len(UNSEEN) > 260 and {0x3164, 0xFE0F, 0x2800, 0x115F, 0xE0100} <= set(UNSEEN)
    for code in UNSEEN:
        name = place.replace("{0}", chr(code))
        for text, expected in (
            (guard(f'tools = ["delete_ticket", {q(name)}]'), sentence("tools_entry", 1)),
            (under("idempotency", f"delete_ticket = {q(name)}"), sentence("idempotency_name")),
        ):
            error = refusal(put(tmp_path, text))
            assert str(error) == expected, hex(code)
            assert SECRET not in repr(error)


@pytest.mark.parametrize("name", INVISIBLE)
@pytest.mark.parametrize("place", ["{0}delete_ticket", "delete{0}ticket", "delete_ticket{0}"])
def test_a_tool_name_with_a_character_that_cannot_be_seen_is_refused(tmp_path, name, place):
    tool = place.replace("{0}", INVISIBLE[name])
    error = refusal(put(tmp_path, guard(f'tools = ["delete_ticket", {q(tool)}]')))
    assert str(error) == sentence("tools_entry", 1)


@pytest.mark.parametrize("name", INVISIBLE)
@pytest.mark.parametrize("place", ["{0}idempotency_key", "idempotency{0}key", "idempotency_key{0}"])
def test_an_idempotency_parameter_with_a_character_that_cannot_be_seen_is_refused(
    tmp_path, name, place
):
    parameter = place.replace("{0}", INVISIBLE[name])
    text = under("idempotency", f"delete_ticket = {q(parameter)}")
    assert str(refusal(put(tmp_path, text))) == sentence("idempotency_name")


@pytest.mark.parametrize("name", SEEN_INSIDE)
def test_a_space_or_a_character_that_can_be_seen_inside_a_name_is_read(tmp_path, name):
    tool = "delete" + SEEN_INSIDE[name] + "ticket"
    parameter = "idempotency" + SEEN_INSIDE[name] + "key"
    text = f"[guard]\ntools = [{q(tool)}]\n[guard.idempotency]\n{q(tool)} = {q(parameter)}\n"
    found = load_config(put(tmp_path, text)).guard
    assert found.tools == frozenset({tool})
    assert dict(found.idempotency) == {tool: parameter}


def test_the_loader_refuses_in_a_name_exactly_what_a_proposal_shows_replaced(tmp_path):
    """Over every code point, inside a name: white space at its ends has a rule of its own."""
    shown = GuardConfig(tools=frozenset())
    replaced: set[int] = set()
    for start in range(0, 0x110000, 200):  # as many as a proposal shows of one tool name
        chars = "".join(chr(code) for code in range(start, min(start + 200, 0x110000)))
        head = proposal(shown, chars, {}).removeprefix("Tool: ")[: len(chars)]
        replaced |= {ord(a) for a, b in zip(chars, head, strict=True) if a != b}
    assert set(UNSEEN) < replaced

    def refuses(read, key: str) -> set[int]:
        found: set[int] = set()
        for code in range(0x110000):
            try:
                read("delete" + chr(code) + "ticket")
            except ConfigError as error:
                assert error.key == key
                found.add(code)
        return found

    def as_tool(name: str) -> None:
        config_module._guard_tools({"tools": [name]})

    def as_parameter(name: str) -> None:
        table = {"idempotency": {"post_tickets": name}}
        config_module._idempotency(table, frozenset({"post_tickets"}), "confirm_token")

    assert refuses(as_tool, "tools_entry") == replaced
    assert refuses(as_parameter, "idempotency_name") == replaced
    # What is left is read out of a file, a thousand names at a time.
    names = ["delete" + chr(code) + "ticket" for code in range(0x110000) if code not in replaced]
    assert len(names) > 100_000
    for start in range(0, len(names), 1000):
        some = names[start : start + 1000]
        found = loaded(tmp_path, guard("tools = [" + ",".join(q(name) for name in some) + "]"))
        assert found.tools == frozenset(some)
        lines = "".join(f"t{index}={q(name)}\n" for index, name in enumerate(some))
        tools = ",".join(f'"t{index}"' for index in range(len(some)))
        text = f"[guard]\ntools = [{tools}]\n[guard.idempotency]\n{lines}"
        assert list(loaded(tmp_path, text).idempotency.values()) == some


@pytest.mark.parametrize("place", ["{0}confirm_token", "confirm{0}_token", "confirm_token{0}"])
def test_a_keep_entry_that_reads_as_the_token_parameter_is_refused(tmp_path, place):
    """With a `[guard]` table; a character that cannot be shown does not make it another name
    for the person who reads the file."""
    codes = [*UNSEEN, *(ord(char) for char in INVISIBLE.values())]
    for code in codes:
        char = chr(code)
        if char == "\u0000" or char == "\u0085":
            continue  # a control character is refused in any `keep` entry
        entry = "*:args." + place.replace("{0}", char)
        text = f'[record]\nkeep = ["*:args.status", {q(entry)}]\n'
        with_guard = refusal(put(tmp_path, text + "[guard]\n"))
        if entry != entry.strip():  # the separators are white space, which has its own rule
            assert with_guard.key == "keep_entry"
            continue
        assert str(with_guard) == sentence("keep_token_param", 1), hex(code)
        assert load_config(put(tmp_path, text)).guard is None


def test_what_the_refusal_of_a_lookalike_says_of_the_list_of_guarded_tools_is_so(tmp_path):
    """Each of these names is refused while another tool is guarded. The list takes those the
    text says it takes, and with it the call is held."""
    guarded = GuardConfig(tools=frozenset({"delete_ticket"}))
    takes = ["delete-ticket", "\u524a\u9664", "caf\u00e9_list", "\u5220" * 200, "a\u3000\u524a"]
    refuses = ["k" * 257, "\u5220" * 201, "delete_ticket ", "delete_ticket\u200b", "\u524a\x7f"]
    for name in (*takes, *refuses):
        params = {"name": name, "arguments": {}}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        assert Guard(guarded, lambda: 0.0).decide(message).cause == "lookalike"
        text = guard(f"tools = [{q(name)}]")
        if name in refuses:
            assert refusal(put(tmp_path, text)).key == "tools_entry"
        else:
            made = Guard(loaded(tmp_path, text), lambda: 0.0)
            assert made.decide(message).guard == "held"


def test_a_limit_a_guarded_name_with_a_letter_of_another_script_guards_only_that_name(tmp_path):
    """U+0435 looks like the first `e` of `delete_ticket`. The file is accepted, and the tool a
    person reads in it passes without a proposal and without a refusal."""
    written = "d\u0435lete_ticket"
    settings = loaded(tmp_path, guard(f"tools = [{q(written)}]"))
    assert settings.tools == {written}
    made = Guard(settings, lambda: 0.0)
    for name, kind, said in (("delete_ticket", "forward", None), (written, "answer", "held")):
        params = {"name": name, "arguments": {"ticket_id": 7}}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        decision = made.decide(message)
        assert (decision.kind, decision.guard) == (kind, said)
    text = " ".join(config_module.__doc__.split())
    assert "`d<U+0435>lete_ticket`" in text and "passes unguarded and without a refusal" in text
    assert (
        "Only `vetlayer report` shows a sign of it, for a session with a recorded tool list: its "
        "section 9 counts the name among those no list names, with `?` for the letter "
        "(`\\u0435` in JSON);"
    ) in text


def test_the_format_says_that_a_tool_outside_ascii_must_be_guarded_by_its_exact_name():
    text = " ".join(config_module.__doc__.split())
    assert (
        "A tool whose name has a character outside printable ASCII cannot be called while the "
        "guard is on, unless it is guarded by exactly that name."
    ) in text


def test_a_keep_entry_the_guard_cannot_fold_is_refused_with_a_guard_table(tmp_path):
    """A name too long to fold, or with a character not known here, looks like the token
    parameter to the guard, so no call under it is ever forwarded."""
    for name in ("k" * 257, NEWER + "onfirm_token", NEWER):
        text = f"[record]\nkeep = [{q('*:args.' + name)}]\n"
        assert str(refusal(put(tmp_path, text + "[guard]\n"))) == sentence("keep_token_param", 0)
        assert load_config(put(tmp_path, text)).guard is None


def test_the_package_says_once_which_characters_cannot_be_shown():
    """The rule and the list are in `vetlayer.guard`; the loader asks it."""
    assert config_module.cannot_be_shown is guard_module.cannot_be_shown
    assert config_module.looks_like is guard_module.looks_like
    assert not hasattr(config_module, "fold") and not hasattr(config_module, "fold_shown")
    assert "cannot_be_shown" in guard_module.__all__
    source = inspect.getsource(config_module)
    assert source.count("unicodedata.category(") == 1  # the control characters of `keep`
    for words in ('"Zl"', '"Zp"', '[0] == "C"', "0x3164"):
        assert words not in source
        assert inspect.getsource(guard_module).count(words) == 1


# The guard list has no wildcard


@pytest.mark.parametrize(
    ("table", "key"), [("proposal", "proposal_tool"), ("idempotency", "idempotency_tool")]
)
def test_a_star_is_a_key_of_neither_table_of_tools(tmp_path, table, key):
    """A key of either table is an entry of `tools`, and `*` is never an entry of `tools`."""
    listed = refusal(put(tmp_path, under(table, '"*" = "x"', tools='["delete_ticket", "*"]')))
    assert str(listed) == sentence("tools_star", 1)
    alone = refusal(put(tmp_path, under(table, '"*" = "x"', tools='["delete_ticket"]')))
    assert str(alone) == sentence(key)
    assert refusal(put(tmp_path, f'[guard.{table}]\n"*" = "x"\n')).key == key


def test_a_star_means_every_tool_in_keep_and_nothing_in_the_guard_list(tmp_path):
    text = '[record]\nkeep = ["*:args.status"]\n[guard]\ntools = ["*"]\n'
    assert str(refusal(put(tmp_path, text))) == sentence("tools_star", 0)
    assert str(ConfigError("tools_star", 3)).startswith(FILE + "[guard] tools entry 3 is *; ")


# A line separator that TOML does not read as the end of a line


@pytest.mark.parametrize("separator", LINE_SEPARATORS)
@pytest.mark.parametrize("shape", GUARD_IN_A_COMMENT)
def test_a_guard_table_after_a_line_break_toml_does_not_know_is_refused(tmp_path, shape, separator):
    text = shape.replace("{0}", separator)
    assert "[guard]" in text.splitlines()  # a line of its own for whatever breaks lines there
    error = refusal(put(tmp_path, text))
    assert error.key == "line_separator"
    assert str(error) == GUARD_SENTENCES["line_separator"]


def breaks_a_line(char: str) -> bool:
    return len(("a" + char + "b").splitlines()) == 2


def test_no_character_that_breaks_a_line_for_a_reader_hides_a_guard_table_from_toml(tmp_path):
    breakers = [chr(code) for code in range(0x110000) if breaks_a_line(chr(code))]
    assert set(LINE_SEPARATORS) < set(breakers) and "\n" in breakers
    for char in breakers:
        for shape in GUARD_IN_A_COMMENT:
            text = shape.replace("{0}", char)
            directory = put(tmp_path, text)
            if char == "\n":
                assert load_config(directory).guard is not None
            else:
                expected = "line_separator" if char in LINE_SEPARATORS else "bad_toml"
                assert refusal(directory).key == expected, hex(ord(char))


def test_a_carriage_return_with_a_line_feed_ends_a_line_for_toml_too(tmp_path):
    text = '# guard the write tools\r\n[guard]\r\ntools = ["delete_ticket"]\r\n'
    assert load_config(put(tmp_path, text)).guard.tools == frozenset({"delete_ticket"})


def test_the_line_separator_is_looked_for_before_the_file_is_parsed(tmp_path, monkeypatch):
    def parsed(text):
        raise AssertionError("the file was parsed")

    monkeypatch.setattr("vetlayer.config.tomllib.loads", parsed)
    for separator in LINE_SEPARATORS:
        assert refusal(put(tmp_path, f"# x{separator}\n")).key == "line_separator"


# A marked value in every position of the table, then one thing wrong at a time.

MARKED_TOOLS = (SECRET, SECRET + "-2")


def marked(**changes: str) -> str:
    """A file with a marked value in every position; `changes` replace whole parts of it."""
    parts = {
        "record": f'[record]\nkeep = ["{SECRET}:args.{SECRET}", "*:result.{MARK}"]',
        "tools": f'[guard]\ntools = ["{MARKED_TOOLS[0]}", "{MARKED_TOOLS[1]}"]',
        "expires_s": "expires_s = 3600",
        "max_calls": "max_calls = 1",
        "token_param": f'token_param = "{MARK}"',
        "proposal": f'[guard.proposal]\n"{SECRET}" = "Delete {{{MARK}}} of {SECRET}"',
        "idempotency": f'[guard.idempotency]\n"{SECRET}-2" = "{SECRET}"',
    }
    assert set(changes) <= set(parts)
    parts.update(changes)
    return "\n".join(parts.values()) + "\n"


MARKED_REFUSED: list[tuple[dict[str, str], str, int | None]] = [
    ({"record": f'[record]\nkeep = ["{SECRET}:args.{SECRET}", "*:args.{MARK}"]'}, "keep", 1),
    ({"record": f'[record]\nkeep = ["{SECRET}:args.{MARK.upper()}.{SECRET}"]'}, "keep", 0),
    ({"record": f'[record]\nkeep = ["{SECRET}"]'}, "keep_entry", 0),
    ({"tools": f'[guard]\ntools = ["{SECRET}", "{SECRET}-2", "{SECRET}"]'}, "tools_repeat", 2),
    ({"tools": f'[guard]\ntools = ["{SECRET}", "{SECRET}-2", "{SECRET} "]'}, "tools_entry", 2),
    ({"tools": f'[guard]\ntools = ["{SECRET}", "{SECRET}-2", 7]'}, "tools_type", None),
    ({"tools": f'[guard]\ntools = ["{SECRET}"]'}, "idempotency_tool", None),
    ({"tools": f'[guard]\ntools = ["{SECRET}-2"]'}, "proposal_tool", None),
    ({"tools": "[guard]"}, "proposal_tool", None),
    ({"expires_s": f'expires_s = "{SECRET}"'}, "expires_s", None),
    ({"expires_s": "expires_s = 3601"}, "expires_s", None),
    ({"max_calls": f'max_calls = "{SECRET}"'}, "max_calls", None),
    ({"max_calls": "max_calls = 0"}, "max_calls", None),
    ({"token_param": f'token_param = "{SECRET}"'}, "token_param", None),
    ({"token_param": f'token_param = "{MARK}"\n{SECRET} = "{MARK}"'}, "unknown_guard_key", None),
    ({"proposal": f'[guard.proposal]\n"{SECRET}" = "Delete {{{SECRET}}}"'}, "template", None),
    ({"proposal": f'[guard.proposal]\n"{SECRET}" = "{MARK}}}"'}, "template", None),
    ({"proposal": f'[guard.proposal]\n"{MARK}" = "Delete {{{MARK}}}"'}, "proposal_tool", None),
    ({"proposal": f'[guard]\nproposal = "{SECRET}"'}, "bad_toml", None),
    ({"proposal": f'proposal = "{SECRET}"'}, "proposal_not_table", None),
    ({"idempotency": f'[guard.idempotency]\n"{SECRET}-2" = "{MARK}"'}, "token", None),
    ({"idempotency": f'[guard.idempotency]\n"{SECRET}-2" = "{MARK.upper()}"'}, "token", None),
    ({"idempotency": f'[guard.idempotency]\n"{SECRET}-2" = ""'}, "idempotency_name", None),
    ({"idempotency": f'[guard.idempotency]\n"{MARK}" = "{SECRET}"'}, "idempotency_tool", None),
    ({"idempotency": f'idempotency = ["{SECRET}"]'}, "proposal_tool", None),
]
SHORT = {
    "keep": "keep_token_param",
    "template": "proposal_template",
    "token": "idempotency_token_param",
}


@pytest.mark.parametrize(("changes", "key", "position"), MARKED_REFUSED)
def test_no_refusal_repeats_a_value_whatever_position_it_stands_in(
    tmp_path, changes, key, position
):
    error = refusal(put(tmp_path, marked(**changes)))
    key = SHORT.get(key, key)
    assert error.key == key
    assert str(error) == sentence(key, position)
    for mark in (SECRET, MARK, MARK.upper()):
        assert mark not in str(error) and mark not in repr(error)


# The loader raises nothing but its own error

SWEPT_VALUES = [
    '"x"',
    '""',
    f'"{SECRET}"',
    '"{"',
    '"{x}"',
    "5",
    "0",
    "-1",
    "30",
    "1.5",
    "true",
    "false",
    "[]",
    '["x"]',
    "[1]",
    "[[1]]",
    '[["x"]]',
    "{}",
    '{ x = "x" }',
    "{ x = 1 }",
    '{ x = { x = "x" } }',
    "2000-01-01",
    "12:00:00",
    "2000-01-01T00:00:00Z",
    "inf",
    "nan",
]
SWEPT_KEYS = [
    "tools",
    "expires_s",
    "max_calls",
    "require_recording",
    "token_param",
    "proposal",
    "idempotency",
]


def test_every_type_of_value_in_every_position_gives_a_config_or_a_config_error(tmp_path):
    texts = [f"guard = {value}\n" for value in SWEPT_VALUES]
    for value in SWEPT_VALUES:
        texts += [guard(f"{key} = {value}") for key in SWEPT_KEYS]
        texts += [guard('tools = ["x"]', f"{key} = {value}") for key in SWEPT_KEYS[1:]]
        texts += [under(table, f"x = {value}", tools='["x"]') for table in SWEPT_KEYS[5:]]
        texts.append(f"[record]\nkeep = {value}\n[guard]\n")
    refused = 0
    for text in texts:
        try:
            made = load_config(put(tmp_path, text))
        except ConfigError as error:
            refused += 1
            assert str(error) == sentence(error.key, 0 if "{0}" in sentence(error.key) else None)
            assert SECRET not in str(error)
        else:
            assert type(made) is Config
    assert refused > len(texts) // 2


def test_a_fault_while_the_table_is_read_is_still_a_config_error(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError(f"quoted {SECRET}")

    monkeypatch.setattr(config_module, "is_template", broken)
    error = refusal(put(tmp_path, under("proposal", 'delete_ticket = "Delete"')))
    assert type(error) is ConfigError
    assert error.key == "unreadable"
    assert SECRET not in str(error) and SECRET not in repr(error)


# Whatever the constructor of the guard's config refuses, the loader refused first.
# Each row: the lines under [guard], what the constructor is given, its message, the loader's key.

TOOLS_LINE = 'tools = ["delete_ticket", "post_tickets"]'
CONSTRUCTOR: list[tuple[str, dict, str, str]] = [
    *[
        (
            f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = {q(name)}",
            {"idempotency": {"post_tickets": name}},
            CHANGING_PARAMETER_MESSAGE,
            "idempotency_changing",
        )
        for name in ("__proto__", "<<", "json_class")
    ],
    *[
        (
            f"{TOOLS_LINE}\ntoken_param = {q(name)}",
            {"token_param": name},
            CHANGING_TOKEN_MESSAGE,
            "token_param_changing",
        )
        for name in ("__proto__", "json_class")
    ],
    ('tools = "delete_ticket"', {"tools": "delete_ticket"}, TOOLS_MESSAGE, "tools_type"),
    (
        'tools = ["delete_ticket", 5]',
        {"tools": frozenset({"delete_ticket", 5})},
        TOOLS_MESSAGE,
        "tools_type",
    ),
    *[
        (
            f"tools = [{q(name)}]",
            {"tools": frozenset({name})},
            UNSEEN_TOOL_MESSAGE,
            "tools_entry",
        )
        for name in ("delete_ticket\u3164", "delete\ufe0f_ticket", "\u200bdelete_ticket")
    ],
    *[
        (
            f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = {q(name)}",
            {"idempotency": {"post_tickets": name}},
            UNSEEN_PARAMETER_MESSAGE,
            "idempotency_name",
        )
        for name in ("idempotency_key\u3164", "\u2800idempotency_key", "idempotency\u200b_key")
    ],
    *[
        (f"tools = [{q(name)}]", {"tools": frozenset({name})}, EDGES_TOOL_MESSAGE, "tools_entry")
        for name in ("delete_ticket ", "\u00a0delete_ticket", " ")
    ],
    *[
        (
            f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = {q(name)}",
            {"idempotency": {"post_tickets": name}},
            EDGES_PARAMETER_MESSAGE,
            "idempotency_name",
        )
        for name in ("idempotency_key ", "\u00a0idempotency_key", " ")
    ],
    *[
        (f"{TOOLS_LINE}\nexpires_s = {text}", {"expires_s": value}, EXPIRES_MESSAGE, "expires_s")
        for text, value in (
            ("29", 29),
            ("3601", 3601),
            ("300.0", 300.0),
            ("true", True),
            ('"300"', "300"),
        )
    ],
    *[
        (f"{TOOLS_LINE}\nmax_calls = {text}", {"max_calls": value}, MAX_CALLS_MESSAGE, "max_calls")
        for text, value in (("0", 0), ("-1", -1), ("1.0", 1.0), ("true", True), ('"3"', "3"))
    ],
    *[
        (
            f"{TOOLS_LINE}\ntoken_param = {q(value)}",
            {"token_param": value},
            TOKEN_PARAM_MESSAGE,
            "token_param",
        )
        for value in (
            "",
            "a" * 65,
            "confirm token",
            "confirm-token",
            "confirm_token\n",
            "t\u00f6ken",
            "{confirm_token}",
        )
    ],
    (f"{TOOLS_LINE}\ntoken_param = 5", {"token_param": 5}, TOKEN_PARAM_MESSAGE, "token_param"),
    (
        f'{TOOLS_LINE}\nproposal = ["delete_ticket"]',
        {"proposals": ["delete_ticket"]},
        PROPOSALS_MESSAGE,
        "proposal_not_table",
    ),
    (f"{TOOLS_LINE}\nproposal = 5", {"proposals": 5}, PROPOSALS_MESSAGE, "proposal_not_table"),
    (
        f"{TOOLS_LINE}\n[guard.proposal]\ndelete_ticket = 5",
        {"proposals": {"delete_ticket": 5}},
        PROPOSALS_MESSAGE,
        "proposal_template",
    ),
    *[
        (
            f"{TOOLS_LINE}\n[guard.proposal]\ndelete_ticket = {q(text)}",
            {"proposals": {"delete_ticket": text}},
            TEMPLATE_MESSAGE,
            "proposal_template",
        )
        for text in NOT_TEMPLATES
    ],
    (
        f'{TOOLS_LINE}\nidempotency = ["post_tickets"]',
        {"idempotency": ["post_tickets"]},
        IDEMPOTENCY_MESSAGE,
        "idempotency_not_table",
    ),
    (
        f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = 5",
        {"idempotency": {"post_tickets": 5}},
        IDEMPOTENCY_MESSAGE,
        "idempotency_name",
    ),
    *[
        (
            f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = {q(name)}",
            {"idempotency": {"post_tickets": name}},
            IDEMPOTENCY_TOKEN_MESSAGE,
            "idempotency_token_param",
        )
        for name in LOOKS_LIKE_THE_TOKEN_PARAM
    ],
    (
        f"{TOOLS_LINE}\n[guard.idempotency]\npost_tickets = {q(UNSEEN_LOOKALIKE)}",
        {"idempotency": {"post_tickets": UNSEEN_LOOKALIKE}},
        IDEMPOTENCY_TOKEN_MESSAGE,
        "idempotency_name",
    ),
    (
        f'{TOOLS_LINE}\ntoken_param = "vl_token"\n[guard.idempotency]\npost_tickets = "VL_token"',
        {"token_param": "vl_token", "idempotency": {"post_tickets": "VL_token"}},
        IDEMPOTENCY_TOKEN_MESSAGE,
        "idempotency_token_param",
    ),
]


@pytest.mark.parametrize(("lines", "given", "message", "key"), CONSTRUCTOR)
def test_what_the_constructor_refuses_the_loader_refused_first(
    tmp_path, monkeypatch, lines, given, message, key
):
    with pytest.raises(ValueError) as built:
        GuardConfig(**{"tools": frozenset({"delete_ticket", "post_tickets"}), **given})
    assert str(built.value) == message
    asked: list[dict] = []
    monkeypatch.setattr(
        config_module, "GuardConfig", lambda **kwargs: asked.append(kwargs), raising=False
    )
    with pytest.raises(Exception) as caught:
        load_config(put(tmp_path, "[guard]\n" + lines + "\n"))
    assert type(caught.value) is ConfigError
    assert caught.value.key == key
    assert asked == [], "the constructor was reached with a value the loader should have refused"


def test_the_rows_above_hold_every_refusal_the_constructor_has():
    assert {message for _, _, message, _ in CONSTRUCTOR} == {
        TOOLS_MESSAGE,
        UNSEEN_TOOL_MESSAGE,
        UNSEEN_PARAMETER_MESSAGE,
        EDGES_TOOL_MESSAGE,
        EDGES_PARAMETER_MESSAGE,
        EXPIRES_MESSAGE,
        MAX_CALLS_MESSAGE,
        TOKEN_PARAM_MESSAGE,
        PROPOSALS_MESSAGE,
        TEMPLATE_MESSAGE,
        IDEMPOTENCY_MESSAGE,
        IDEMPOTENCY_TOKEN_MESSAGE,
        CHANGING_TOKEN_MESSAGE,
        CHANGING_PARAMETER_MESSAGE,
    }
    source = inspect.getsource(GuardConfig.__post_init__)
    assert source.count("raise ValueError(") == 11
    assert source.count("_text_mapping(") == 2
    assert source.count("_scan(") == 1


def in_a_file(text: str) -> bool:
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


CANDIDATES = [
    *[piece for piece in PIECES if in_a_file(piece)],
    *NOT_TEMPLATES,
    *TEMPLATES,
    *LOOKS_LIKE_THE_TOKEN_PARAM,
    UNSEEN_LOOKALIKE,
    "a",
    "A1_" * 21 + "b",
    "A1_" * 21 + "bc",
    "_",
    "0",
    "vl_token",
    "token\u0661",
    "tok\u0131n",
    "__proto__",
    "<<",
    "json_class",
    "constructor",
    "prototype",
]


@pytest.mark.parametrize("text", CANDIDATES)
def test_the_loader_and_the_constructor_agree_on_a_token_parameter(tmp_path, text):
    try:
        GuardConfig(tools=frozenset(), token_param=text)
    except ValueError:
        refused = True
    else:
        refused = False
    key = loader_key(put(tmp_path, guard(f"token_param = {q(text)}")))
    assert (key in ("token_param", "token_param_changing")) is refused


@pytest.mark.parametrize("text", CANDIDATES)
def test_the_loader_and_the_guard_agree_on_a_template(tmp_path, text):
    for template in (text, "Delete {" + text + "}", "{ticket_id}" + text):
        key = loader_key(put(tmp_path, under("proposal", f"delete_ticket = {q(template)}")))
        refused = not is_template(template) or len(template) > 2000
        assert (key == "proposal_template") == refused


@pytest.mark.parametrize("text", CANDIDATES)
def test_the_loader_and_the_constructor_agree_on_an_idempotency_parameter(tmp_path, text):
    try:
        GuardConfig(tools=frozenset({"delete_ticket"}), idempotency={"delete_ticket": text})
    except ValueError:
        refused = True
    else:
        refused = False
    key = loader_key(put(tmp_path, under("idempotency", f"delete_ticket = {q(text)}")))
    assert key != "idempotency_token_param" or refused
    if refused:
        assert key in ("idempotency_token_param", "idempotency_name", "idempotency_changing")
    else:
        assert key != "idempotency_name" or not 1 <= len(text) <= 200


# A name the guard would write as a key that changes objects


@pytest.mark.parametrize("name", ["__proto__", "json_class"])
def test_a_token_parameter_that_changes_objects_is_refused(tmp_path, name):
    error = refusal(put(tmp_path, guard('tools = ["delete_ticket"]', f"token_param = {q(name)}")))
    assert str(error) == sentence("token_param_changing")
    assert error.key == "token_param_changing"


def test_a_token_parameter_of_two_angle_brackets_is_not_a_parameter_name(tmp_path):
    error = refusal(put(tmp_path, guard('tools = ["delete_ticket"]', 'token_param = "<<"')))
    assert str(error) == sentence("token_param")


@pytest.mark.parametrize("name", ["__proto__", "<<", "json_class"])
def test_an_idempotency_parameter_that_changes_objects_is_refused(tmp_path, name):
    error = refusal(put(tmp_path, under("idempotency", f"delete_ticket = {q(name)}")))
    assert str(error) == sentence("idempotency_changing")
    assert error.key == "idempotency_changing"


def test_each_sentence_lists_exactly_the_names_that_reach_it_and_says_what_to_change(tmp_path):
    """`<<` is not a token parameter name, so the token sentences cannot name it."""
    reach: dict[str, set[str]] = {"token_param_changing": set(), "idempotency_changing": set()}
    for name in ("__proto__", "<<", "json_class"):
        for text in (
            guard('tools = ["delete_ticket"]', f"token_param = {q(name)}"),
            under("idempotency", f"delete_ticket = {q(name)}"),
        ):
            key = refusal(put(tmp_path, text)).key
            reach.setdefault(key, set()).add(name)
    assert reach["token_param_changing"] == {"__proto__", "json_class"}
    assert reach["idempotency_changing"] == {"__proto__", "<<", "json_class"}
    assert " be __proto__ or json_class:" in sentence("token_param_changing")
    assert "<<" not in sentence("token_param_changing")
    assert " __proto__, << or json_class:" in sentence("idempotency_changing")
    assert sentence("token_param_changing").endswith(" Give it another name.")
    assert sentence("idempotency_changing").endswith(
        " Remove that entry or name another parameter."
    )
    assert "<<" not in CHANGING_TOKEN_MESSAGE and "<<" in CHANGING_PARAMETER_MESSAGE


@pytest.mark.parametrize(
    "name", ["constructor", "prototype", "__proto", "x__proto__", "JSON_CLASS"]
)
def test_a_name_that_only_resembles_one_is_read(tmp_path, name):
    text = guard('tools = ["delete_ticket"]', f"token_param = {q(name)}")
    assert load_config(put(tmp_path, text)).guard.token_param == name
    found = load_config(put(tmp_path, under("idempotency", f"delete_ticket = {q(name)}")))
    assert dict(found.guard.idempotency) == {"delete_ticket": name}


# Without the table the guard is off and a keep entry names any argument


def test_without_a_guard_table_a_keep_entry_may_name_any_argument(tmp_path):
    entries = ["*:args.confirm_token", "delete_ticket:args.Confirm_Token", "*:args.vl_token"]
    text = "[record]\nkeep = [" + ", ".join(map(q, entries)) + "]\n"
    assert load_config(put(tmp_path, text)).allowlist == Allowlist.parse(entries)


def test_two_names_with_one_fold_are_two_guarded_tools_of_the_file(tmp_path):
    """As a server may list them: each is held and confirmed under its own name."""
    names = ["delete_ticket", "delete-ticket"]
    found = loaded(tmp_path, guard(f"tools = {json.dumps(names)}"))
    assert found.tools == frozenset(names)
    tokens = Tokens()
    made = Guard(found, Clock(), tokens)
    for number, name in enumerate(names):
        assert made.decide(call(name, ARGS)).guard == "held"
        confirmed = made.decide(call(name, {**ARGS, "confirm_token": tokens.token(number)}, 2))
        assert (confirmed.guard, confirmed.tool) == ("confirmed", name)


def test_the_word_guard_in_a_comment_or_a_keep_entry_is_not_a_guard_table(tmp_path):
    text = '# [guard]\n[record]\nkeep = ["guard:args.guard", "*:result.guard"]  # guard\n'
    made = load_config(put(tmp_path, text))
    assert made.allowlist == Allowlist.parse(["guard:args.guard", "*:result.guard"])
    assert made.max_file_bytes == 64 * 1024 * 1024


# The accepted shapes

MIB = 1024 * 1024
BIKE_SHOP_TOOLS = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "bikeshop.json").read_text()
)["tools"]

BIKE_SHOP = """\
[record]
keep = ["list_tickets:args.status"]

[guard]
tools = ["delete_ticket", "post_tickets"]
expires_s = 300
max_calls = 200
token_param = "confirm_token"

[guard.proposal]
delete_ticket = "Delete ticket {ticket_id}"

[guard.idempotency]
post_tickets = "idempotency_key"
"""


def made(**settings: object) -> GuardConfig:
    return GuardConfig(**{"tools": frozenset(), **settings})  # type: ignore[arg-type]


def loaded(tmp_path, text: str) -> GuardConfig:
    found = load_config(put(tmp_path, text)).guard
    assert type(found) is GuardConfig
    return found


def settings(found: GuardConfig) -> tuple:
    return (
        found.tools,
        found.expires_s,
        found.max_calls,
        found.token_param,
        dict(found.proposals),
        dict(found.idempotency),
    )


def test_no_file_gives_no_guard(tmp_path):
    assert load_config(tmp_path / "absent").guard is None
    assert load_config(tmp_path).guard is None
    assert Config().guard is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# [guard]\n",
        "[record]\n",
        '[record]\nkeep = ["list_tickets:args.status", "*:args.confirm_token"]\nmax_file_mb = 8\n',
    ],
)
def test_a_file_without_the_table_gives_its_record_settings_and_no_guard(tmp_path, text):
    found = load_config(put(tmp_path, text))
    assert found.guard is None
    assert found == Config(found.allowlist, found.max_file_bytes)
    if "keep" in text:
        entries = ["list_tickets:args.status", "*:args.confirm_token"]
        assert found == Config(Allowlist.parse(entries), 8 * MIB)
    else:
        assert found == Config(Allowlist.empty(), 64 * MIB)


@pytest.mark.parametrize(
    "text",
    [
        "[guard]\n",
        "guard = {}\n",
        guard("tools = []"),
        "[guard.proposal]\n",
        "[guard.idempotency]\n",
        "[guard]\nproposal = {}\nidempotency = {}\n",
        "[record]\nmax_file_mb = 8\n[guard]\n",
    ],
)
def test_an_empty_table_turns_the_guard_on_with_the_defaults(tmp_path, text):
    found = loaded(tmp_path, text)
    assert settings(found) == (frozenset(), 300, None, "confirm_token", {}, {})
    assert settings(found) == settings(GuardConfig(tools=frozenset()))


ONE_TOOL = 'tools = ["delete_ticket"]'
LONG_TEMPLATE = "Delete ticket {ticket_id}\n" + "x" * (2000 - 26)
ACCEPTED: list[tuple[str, GuardConfig]] = [
    (guard('tools = ["delete_ticket"]'), made(tools=frozenset({"delete_ticket"}))),
    (
        guard('tools = ["delete_ticket", "post_tickets", "put_ticket_by_id"]'),
        made(tools=frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id"})),
    ),
    (
        guard(
            f"tools = [{q('Delete Ticket')}, {q('gr\u00f6\u00dfe:l\u00f6schen')}, {q('t' * 200)}]"
        ),
        made(tools=frozenset({"Delete Ticket", "gr\u00f6\u00dfe:l\u00f6schen", "t" * 200})),
    ),
    (
        guard('tools = ["delete_ticket", "Delete_Ticket"]'),
        made(tools=frozenset({"delete_ticket", "Delete_Ticket"})),
    ),
    (
        guard('tools = ["delete_*", "**", "*_ticket", "*.*"]'),
        made(tools=frozenset({"delete_*", "**", "*_ticket", "*.*"})),
    ),
    (guard("expires_s = 30"), made(expires_s=30)),
    (guard("expires_s = 3600"), made(expires_s=3600)),
    (guard("expires_s = 0x12c"), made(expires_s=300)),
    (guard("max_calls = 1"), made(max_calls=1)),
    (guard("max_calls = 200"), made(max_calls=200)),
    (guard("max_calls = 1000000000"), made(max_calls=10**9)),
    (guard("max_calls = 1_000_000_000"), made(max_calls=10**9)),
    (guard("max_calls = 0x3b9aca00"), made(max_calls=10**9)),
    (guard('token_param = "a"'), made(token_param="a")),
    (guard('token_param = "vl_token"'), made(token_param="vl_token")),
    (guard(f'token_param = "{"A1_" * 21}b"'), made(token_param="A1_" * 21 + "b")),
    (guard('token_param = "_"'), made(token_param="_")),
    *[
        (
            under("proposal", f"delete_ticket = {q(template)}"),
            made(tools=frozenset({"delete_ticket", SECRET}), proposals={"delete_ticket": template}),
        )
        for template in (*TEMPLATES, LONG_TEMPLATE, "Delete\u202e {ticket_id}\u0000")
    ],
    (
        under("proposal", 'delete_ticket = "Delete {ticket_id}"', f'{q(SECRET)} = "x"'),
        made(
            tools=frozenset({"delete_ticket", SECRET}),
            proposals={"delete_ticket": "Delete {ticket_id}", SECRET: "x"},
        ),
    ),
    *[
        (
            under("idempotency", f"delete_ticket = {q(name)}"),
            made(tools=frozenset({"delete_ticket", SECRET}), idempotency={"delete_ticket": name}),
        )
        for name in (
            "idempotency_key",
            "k",
            "k" * 200,
            "Idempotency-Key",
            "a key",
            "confirmtoken",
            "confirm_tokens",
            "gr\u00f6\u00dfe",
        )
    ],
    (
        f'[guard]\n{ONE_TOOL}\ntoken_param = "vl_token"\n'
        '[guard.idempotency]\ndelete_ticket = "VL-TOKEN"\n',
        made(
            tools=frozenset({"delete_ticket"}),
            token_param="vl_token",
            idempotency={"delete_ticket": "VL-TOKEN"},
        ),
    ),
    (
        f'[guard]\n{ONE_TOOL}\ntoken_param = "vl_token"\n'
        '[guard.idempotency]\ndelete_ticket = "confirm_token"\n',
        made(
            tools=frozenset({"delete_ticket"}),
            token_param="vl_token",
            idempotency={"delete_ticket": "confirm_token"},
        ),
    ),
    (
        f'[guard]\n{ONE_TOOL}\n[guard.proposal]\ndelete_ticket = "Delete {{ticket_id}}"\n'
        '[guard.idempotency]\ndelete_ticket = "idempotency_key"\n',
        made(
            tools=frozenset({"delete_ticket"}),
            proposals={"delete_ticket": "Delete {ticket_id}"},
            idempotency={"delete_ticket": "idempotency_key"},
        ),
    ),
    (
        'guard = { tools = ["delete_ticket"], proposal = { delete_ticket = "Delete" } }\n',
        made(tools=frozenset({"delete_ticket"}), proposals={"delete_ticket": "Delete"}),
    ),
    (
        'guard.tools = ["delete_ticket"]\nguard.expires_s = 60\n',
        made(tools=frozenset({"delete_ticket"}), expires_s=60),
    ),
]


@pytest.mark.parametrize(("text", "expected"), ACCEPTED)
def test_a_table_in_the_format_is_read(tmp_path, text, expected):
    found = loaded(tmp_path, text)
    assert settings(found) == settings(expected)
    assert repr(found).startswith("GuardConfig(")


@pytest.mark.parametrize("key", ["max_calls", "expires_s"])
def test_a_number_of_twenty_thousand_digits_is_refused(tmp_path, key):
    """Such a number can be read from base 16 and cannot be printed in base 10."""
    error = refusal(put(tmp_path, guard(f"{key} = 0x1" + "0" * 20000)))
    assert str(error) == sentence(key)
    decimal = refusal(put(tmp_path, guard(f"{key} = 1" + "0" * 20000)))
    assert decimal.key in (key, "bad_toml")


def test_a_config_with_the_largest_numbers_can_be_printed(tmp_path):
    text = "[record]\nmax_file_mb = 1024\n" + guard("expires_s = 3600", "max_calls = 1000000000")
    found = load_config(put(tmp_path, text))
    assert found.guard.max_calls == 1_000_000_000
    assert "max_calls=1000000000" in repr(found)


def test_a_thousand_tools_are_read(tmp_path):
    names = [f"t{n}" for n in range(1000)]
    found = loaded(tmp_path, guard("tools = [" + ", ".join(map(q, names)) + "]"))
    assert found.tools == frozenset(names)


def test_the_bike_shop_example_is_read(tmp_path):
    found = load_config(put(tmp_path, BIKE_SHOP))
    assert found.allowlist == Allowlist.parse(["list_tickets:args.status"])
    assert found.max_file_bytes == 64 * MIB
    assert settings(found.guard) == (
        frozenset({"delete_ticket", "post_tickets"}),
        300,
        200,
        "confirm_token",
        {"delete_ticket": "Delete ticket {ticket_id}"},
        {"post_tickets": "idempotency_key"},
    )


def test_the_example_names_tools_and_a_parameter_of_the_bike_shop():
    properties = {tool["name"]: tool["inputSchema"]["properties"] for tool in BIKE_SHOP_TOOLS}
    assert {"delete_ticket", "post_tickets", "list_tickets"} <= set(properties)
    assert "ticket_id" in properties["delete_ticket"]
    assert "status" in properties["list_tickets"]
    assert "idempotency_key" not in properties["post_tickets"]
    assert "confirm_token" not in properties["delete_ticket"] | properties["post_tickets"]


def test_the_file_with_a_marked_value_in_every_position_is_read(tmp_path):
    found = load_config(put(tmp_path, marked()))
    assert found.allowlist == Allowlist.parse([f"{SECRET}:args.{SECRET}", f"*:result.{MARK}"])
    assert settings(found.guard) == (
        frozenset(MARKED_TOOLS),
        3600,
        1,
        MARK,
        {SECRET: f"Delete {{{MARK}}} of {SECRET}"},
        {SECRET + "-2": SECRET},
    )


@pytest.mark.parametrize(
    "entry",
    [
        "*:result.confirm_token",
        "delete_ticket:result.structuredContent.confirm_token",
        "*:args.ticket.confirm_token",
        "*:args.confirmtoken",
        "*:args.confirm_tokens",
        "*:args.token",
        "confirm_token:args.status",
        "args.confirm_token:args.status",
        "*:error.message",
    ],
)
def test_a_keep_entry_that_does_not_start_at_the_token_parameter_is_kept(tmp_path, entry):
    found = load_config(put(tmp_path, f"[record]\nkeep = [{q(entry)}]\n[guard]\n"))
    assert found.allowlist == Allowlist.parse([entry])
    assert found.guard is not None


def test_another_token_parameter_frees_the_usual_name_for_keep(tmp_path):
    text = '[record]\nkeep = ["*:args.confirm_token"]\n[guard]\ntoken_param = "vl_token"\n'
    found = load_config(put(tmp_path, text))
    assert found.allowlist == Allowlist.parse(["*:args.confirm_token"])
    assert found.guard.token_param == "vl_token"


def test_the_loader_builds_the_guards_own_config(tmp_path, monkeypatch):
    asked: list[dict] = []

    def spy(**kwargs):
        asked.append(kwargs)
        return GuardConfig(**kwargs)

    monkeypatch.setattr(config_module, "GuardConfig", spy)
    found = load_config(put(tmp_path, BIKE_SHOP)).guard
    assert type(found) is GuardConfig
    assert [sorted(kwargs) for kwargs in asked] == [
        ["expires_s", "idempotency", "max_calls", "proposals", "token_param", "tools"]
    ]
    assert load_config(put(tmp_path, "[record]\n")).guard is None
    assert len(asked) == 1


def test_a_refusal_of_the_constructor_would_still_be_a_config_error(tmp_path, monkeypatch):
    def refuses(**kwargs):
        raise ValueError(f"guard: quoted {SECRET}")

    monkeypatch.setattr(config_module, "GuardConfig", refuses)
    error = refusal(put(tmp_path, "[guard]\n"))
    assert type(error) is ConfigError
    assert error.key == "unreadable"
    assert SECRET not in str(error) and SECRET not in repr(error)


def test_the_config_and_its_guard_cannot_be_changed(tmp_path):
    found = load_config(put(tmp_path, BIKE_SHOP))
    with pytest.raises(dataclasses.FrozenInstanceError):
        found.guard = None  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        found.guard.tools = frozenset()  # type: ignore[misc,union-attr]
    with pytest.raises(TypeError):
        found.guard.proposals["post_tickets"] = "{"  # type: ignore[index,union-attr]
    with pytest.raises(TypeError):
        found.guard.idempotency["delete_ticket"] = "confirm_token"  # type: ignore[index,union-attr]
    fields = {"allowlist", "max_file_bytes", "max_total_bytes", "guard", "require_recording"}
    assert set(Config.__dataclass_fields__) == fields


def test_the_defaults_of_the_file_are_the_defaults_of_the_guard():
    assert config_module.DEFAULT_EXPIRES_S == GuardConfig(tools=frozenset()).expires_s
    assert config_module.DEFAULT_TOKEN_PARAM == GuardConfig(tools=frozenset()).token_param


def test_loading_a_file_with_the_table_never_writes_or_changes_it(tmp_path):
    directory = put(tmp_path, BIKE_SHOP)
    path = directory / "config.toml"
    path.chmod(0o640)
    before = path.stat()
    assert load_config(directory).guard is not None
    after = path.stat()
    assert stat.S_IMODE(after.st_mode) == 0o640
    assert (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size)
    assert sorted(found.name for found in directory.iterdir()) == ["config.toml"]


# A line separator written as an escape inside a string is a character of the string

ESCAPES = {"\\u0085": "\u0085", "\\u2028": "\u2028", "\\u2029": "\u2029"}


@pytest.mark.parametrize("escape", ESCAPES)
def test_a_line_separator_written_as_an_escape_inside_a_template_is_read(tmp_path, escape):
    text = under("proposal", f'delete_ticket = "Delete{escape}ticket {{ticket_id}}"')
    assert not any(separator in text for separator in LINE_SEPARATORS)
    found = loaded(tmp_path, text)
    assert found.proposals["delete_ticket"] == "Delete" + ESCAPES[escape] + "ticket {ticket_id}"


@pytest.mark.parametrize("escape", ["\\u2028", "\\u2029"])
@pytest.mark.parametrize("table", ["", "[guard]\n"])
def test_a_line_separator_written_as_an_escape_inside_a_keep_entry_is_read(tmp_path, escape, table):
    text = f'[record]\nkeep = ["*:args.a{escape}b"]\n{table}'
    found = load_config(put(tmp_path, text))
    assert found.allowlist == Allowlist.parse(["*:args.a" + ESCAPES[escape] + "b"])


def test_the_escape_of_a_control_character_is_refused_where_the_character_is(tmp_path):
    error = refusal(put(tmp_path, '[record]\nkeep = ["*:args.a\\u0085b"]\n'))
    assert error.key == "keep_entry"
    assert str(error) == sentence("keep_entry", 0)


# A name the file accepts is one the guard folds: a longer one is a look-alike to the guard


def longest_token_param() -> int:
    """The length of the longest token parameter the file accepts, of those up to one more
    than the guard folds."""
    pattern = config_module._TOKEN_PARAM
    return max(n for n in range(1, MAX_FOLDED + 2) if pattern.fullmatch("t" * n))


def of_length(word: str, length: int) -> str:
    """`word`, repeated and cut to `length` characters."""
    return (word * (length // len(word) + 1))[:length]


def test_no_name_the_table_accepts_is_longer_than_the_guard_folds(tmp_path):
    assert config_module.MAX_TOOL_NAME <= MAX_FOLDED
    assert config_module.MAX_PARAMETER_NAME <= MAX_FOLDED
    assert longest_token_param() <= MAX_FOLDED
    long = of_length("delete_ticket_", MAX_FOLDED + 1)
    assert loader_key(put(tmp_path, guard(f"tools = [{q(long)}]"))) == "tools_entry"
    assert loader_key(put(tmp_path, guard(f"token_param = {q(long)}"))) == "token_param"
    text = under("idempotency", f"delete_ticket = {q(long)}")
    assert loader_key(put(tmp_path, text)) == "idempotency_name"


def test_a_table_of_the_longest_names_holds_a_call_and_confirms_it(tmp_path, monkeypatch):
    """An exact name is matched before anything is folded, so a call under a name too long to
    fold would be held and confirmed as well: what such a name breaks is the cap of the fold,
    and the lengths of everything the loader and the guard fold are looked at for that."""
    folded: list[int] = []

    def measured(text: str) -> str:
        folded.append(len(text))
        return fold_shown(text)

    monkeypatch.setattr(guard_module, "fold_shown", measured)
    tool = of_length("delete_ticket_", config_module.MAX_TOOL_NAME)
    token_param = of_length("confirm_token_", longest_token_param())
    fill = of_length("idempotency_key_", config_module.MAX_PARAMETER_NAME)
    text = (
        guard(f"tools = [{q(tool)}]", f"token_param = {q(token_param)}")
        + f"[guard.idempotency]\n{q(tool)} = {q(fill)}\n"
    )
    found = load_config(put(tmp_path, text)).guard
    assert found is not None
    assert (found.tools, found.token_param) == (frozenset({tool}), token_param)
    assert dict(found.idempotency) == {tool: fill}
    tokens = Tokens()
    made = Guard(found, Clock(), tokens)
    held = made.decide(call(tool, ARGS))
    assert (held.kind, held.guard, held.cause, held.tool) == ("answer", "held", None, tool)
    confirmed = made.decide(call(tool, {**ARGS, token_param: tokens.token(0)}, 2))
    assert (confirmed.kind, confirmed.guard, confirmed.cause) == ("rewrite", "confirmed", None)
    assert confirmed.tool == tool
    sent = confirmed.message["params"]["arguments"]
    assert list(sent) == [*ARGS, fill]
    assert {key: sent[key] for key in ARGS} == ARGS
    assert folded and max(folded) <= MAX_FOLDED
    assert {len(tool), len(token_param), len(fill)} <= set(folded)


def test_the_docstring_says_that_a_limit_of_calls_is_refused_over_http():
    text = " ".join(config_module.__doc__.split())
    assert "A proxy over HTTP does not start with a file that sets `max_calls`" in text


# `require_recording`, which the relay over HTTP keeps to and the guard itself does not know


@pytest.mark.parametrize(
    "value",
    ["1", "0", "1.0", '"true"', '""', f'"{SECRET}"', "[true]", "{ on = true }", "2000-01-01"],
)
def test_require_recording_is_a_boolean_and_nothing_else(tmp_path, value):
    error = refusal(put(tmp_path, guard(TOOLS_LINE, f"require_recording = {value}")))
    assert error.key == "require_recording"
    assert str(error) == sentence("require_recording")


def test_require_recording_is_no_key_of_the_record_table(tmp_path):
    assert loader_key(put(tmp_path, "[record]\nrequire_recording = true\n")) == "unknown_record_key"


@pytest.mark.parametrize(
    ("line", "found"),
    [("require_recording = true", True), ("require_recording = false", False), ("", False)],
)
def test_require_recording_is_what_the_file_says_and_false_when_it_is_left_out(
    tmp_path, line, found
):
    config = load_config(put(tmp_path, guard(TOOLS_LINE, line)))
    assert config.require_recording is found
    assert config.guard == load_config(put(tmp_path, guard(TOOLS_LINE))).guard


def test_without_a_table_or_a_file_nothing_has_to_be_recorded(tmp_path):
    assert load_config(tmp_path).require_recording is False
    assert load_config(put(tmp_path, "[record]\n")).require_recording is False
