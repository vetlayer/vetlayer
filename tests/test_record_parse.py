"""`parse_message`: the parser the proxy uses so that a message a peer might read differently
(a repeated key, a constant that is not JSON) is never taken at face value."""

import json

import pytest

from vetlayer.record import AMBIGUOUS, BLANK, parse_message

PLAIN = [
    ('{"jsonrpc":"2.0","id":1,"method":"ping"}', {"jsonrpc": "2.0", "id": 1, "method": "ping"}),
    ('[1,2,{"a":[]}]', [1, 2, {"a": []}]),
    ("5", 5),
    ('"text"', "text"),
    ("null", None),
    ("true", True),
    ('{"a":1,"A":2}', {"a": 1, "A": 2}),
    ('{"a":{"a":1},"b":{"a":2}}', {"a": {"a": 1}, "b": {"a": 2}}),
    ('{"a":[{"a":1},{"a":2}]}', {"a": [{"a": 1}, {"a": 2}]}),
]


@pytest.mark.parametrize(("text", "expected"), PLAIN)
def test_a_plain_message_is_parsed_as_json_does(text, expected):
    assert parse_message(text) == expected
    assert parse_message(text.encode()) == expected


DUPLICATES = [
    '{"id":5,"id":6,"method":"ping"}',
    '{"jsonrpc":"2.0","method":"tools/call","id":1,"params":{"name":"a","name":"b"}}',
    '{"params":{"arguments":{"x":1,"x":2}}}',
    '{"a":{"b":{"c":{"d":{"e":{"f":{"g":1,"g":2}}}}}}}',
    '[{"a":1},{"b":1,"b":2}]',
    '{"\\u0069d":1,"id":2}',
    '{"id":1,"\\u0069d":2}',
    '{"a":1,"a":1}',
    '{"":1,"":2}',
]


@pytest.mark.parametrize("text", DUPLICATES)
def test_a_repeated_key_at_any_depth_is_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS
    assert parse_message(text.encode()) is AMBIGUOUS


@pytest.mark.parametrize("text", ['{"NaN":1}', '{"a":"NaN"}'])
def test_a_key_or_string_that_spells_a_constant_is_fine(text):
    assert parse_message(text) == json.loads(text)


@pytest.mark.parametrize("text", ['{"a":NaN}', "[Infinity]", '{"a":-Infinity}', "NaN", "[1,NaN]"])
def test_the_constants_that_are_not_json_make_it_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS


def test_deep_nesting_is_ambiguous_and_never_a_stack_overflow():
    assert parse_message("[" * 100_000 + "]" * 100_000) is AMBIGUOUS


def test_moderate_nesting_parses():
    text = "[" * 50 + "]" * 50
    assert parse_message(text) is not AMBIGUOUS


@pytest.mark.parametrize(
    "text", ["{", "[1,", '{"a":}', "nope", "{'a':1}", '{"a":1} x', "\ufeff{}", "01", "+1", "1e999"]
)
def test_text_that_is_not_strict_json_is_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS
    assert parse_message(text.encode()) is AMBIGUOUS


def test_invalid_utf8_is_ambiguous():
    assert parse_message(b'{"a":"\xff\xfe"}') is AMBIGUOUS
    assert parse_message(b"\xff") is AMBIGUOUS


def test_utf16_bytes_are_not_guessed_at():
    assert parse_message('{"a":1}'.encode("utf-16")) is AMBIGUOUS


def test_a_str_that_cannot_be_utf8_is_ambiguous():
    assert parse_message('{"a":"\\ud83d\\ude00"}') == {"a": "\U0001f600"}
    assert parse_message('{"a":"\ud800"}') is AMBIGUOUS


@pytest.mark.parametrize("text", ["", " ", "\r", "\t\n", " \r\n\t "])
def test_blank_text_is_blank(text):
    assert parse_message(text) is BLANK
    assert parse_message(text.encode()) is BLANK


@pytest.mark.parametrize("text", ["\x0b", "\x0c", "\u00a0", "\u2028"])
def test_whitespace_that_json_does_not_allow_is_not_blank(text):
    assert parse_message(text) is AMBIGUOUS


@pytest.mark.parametrize("value", [None, 5, [], {}, object(), bytearray(b"{}")])
def test_anything_but_text_is_a_type_error(value):
    with pytest.raises(TypeError):
        parse_message(value)  # type: ignore[arg-type]


def test_a_five_mebibyte_string_parses():
    big = "x" * (5 * 1024 * 1024)
    assert parse_message(json.dumps({"a": big})) == {"a": big}


def test_a_huge_integer_is_never_an_exception():
    assert parse_message("1" * 10_000) is AMBIGUOUS


def test_nothing_escapes_for_any_text():
    inputs = [
        "[" * 100_000,
        "{" * 100_000,
        '{"a":' * 50_000,
        "\x00",
        '"\\ud800"',
        '{"a":1,"a":NaN}',
    ]
    for text in inputs:
        parse_message(text)


def test_the_sentinel_is_not_json_and_not_equal_to_anything_else():
    assert AMBIGUOUS != {} and AMBIGUOUS is not None and repr(AMBIGUOUS)
    assert not isinstance(AMBIGUOUS, dict | list | str | int)


REQUEST = (
    '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
    '"params":{"name":"get_customer","arguments":{"customer_id":"c1"}}}'
)
HIDDEN = '{"jsonrpc":"2.0","method":"notifications/progress","params":\r' + REQUEST + "\r}"


@pytest.mark.parametrize(
    "text",
    [
        HIDDEN,
        "\r" + REQUEST,
        REQUEST.replace(",", ",\r", 1),
        '{"a":1}\r{"b":2}',
        "\r\n" + REQUEST,
        REQUEST.replace(":", ":\r", 1) + "\r\n",
    ],
    ids=[
        "hidden request",
        "leading CR",
        "CR after a comma",
        "two objects",
        "leading CRLF",
        "CR then CRLF",
    ],
)
def test_a_carriage_return_anywhere_but_the_end_is_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS
    assert parse_message(text.encode()) is AMBIGUOUS


@pytest.mark.parametrize("ending", ["", "\n", "\r", "\r\n", "\r\r\r", "\r\n\r\n", "\n\n"])
def test_trailing_line_endings_stay_plain(ending):
    assert parse_message(REQUEST + ending)["id"] == 5
    assert parse_message((REQUEST + ending).encode())["id"] == 5


@pytest.mark.parametrize("text", ["\r", "\r\n", "\n\r", " \r\r"])
def test_a_line_of_only_line_endings_is_blank(text):
    assert parse_message(text) is BLANK
    assert parse_message(text.encode()) is BLANK


@pytest.mark.parametrize(
    "text",
    [
        '{"a":"\\ud800"}',
        '{"\\ud800":1}',
        '{"a":{"b":["x","\\udfff"]}}',
        '{"a":"\\ud83d"}',
        '{"a":"\\ude00\\ud83d"}',
        '"\\ud800"',
        '{"a":"\\u0041\\ud800"}',
    ],
)
def test_a_lone_surrogate_escape_is_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS
    assert parse_message(text.encode()) is AMBIGUOUS


def test_a_surrogate_pair_escape_and_other_escapes_stay_plain():
    assert parse_message('{"a":"\\ud83d\\ude00\\u0041\\n"}') == {"a": "\U0001f600A\n"}
    assert parse_message('{"\\ud83d\\ude00":1}') == {"\U0001f600": 1}


def test_a_line_without_escapes_is_not_scanned_for_surrogates(monkeypatch):
    import vetlayer.record as record

    calls = []
    real = record._has_lone_surrogate
    monkeypatch.setattr(record, "_has_lone_surrogate", lambda v: calls.append(v) or real(v))
    parse_message('{"a":"plain"}')
    assert calls == []
    parse_message('{"a":"\\u0041"}')
    assert len(calls) == 1


@pytest.mark.parametrize(
    "text",
    [
        REQUEST.replace(",", ",\n", 1),
        "\n" + REQUEST,
        '{"a":1}\n{"b":2}',
        REQUEST.replace(":", ":\n", 1) + "\n",
        "\r\n" + REQUEST + "\r\n",
    ],
    ids=["LF between tokens", "leading LF", "two objects", "LF then ending", "leading CRLF"],
)
def test_a_line_feed_anywhere_but_the_end_is_ambiguous(text):
    assert parse_message(text) is AMBIGUOUS
    assert parse_message(text.encode()) is AMBIGUOUS
