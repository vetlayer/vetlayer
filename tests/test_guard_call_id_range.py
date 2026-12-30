"""A guarded call with an id that is a str or an int that pairing does not accept (row 12a).

Such a call is refused, cause `call_id_range`: never held, never forwarded, no token made and
nothing counted as forwarded. It is answered with the tool result of a refused `tools/call`, its
id written back exactly as the client sent it, so the client does not wait for an answer that
never comes. When that id cannot be written back within the bound (`MAX_ANSWERED_ID`), or at
all, the call is dropped instead, as every refusal is whose id cannot be written back.
"""

import json
import sys

import pytest
from test_guard import (
    ARGS,
    Clock,
    Tokens,
    assert_dropped,
    call,
    confirming,
    hold,
    make,
    refusal,
)

from vetlayer import record, report
from vetlayer.guard import CAUSES, MAX_ANSWERED_ID, REFUSALS, Guard, serialize

SENTENCE = (
    "Nothing was done. VetLayer holds or passes on a call of this tool only when its id is a "
    "whole number from 0 to 2147483647, or a string of 1 to 128 printable ASCII characters "
    "(U+0020 to U+007E) that does not start or end with a space. A confirmation token sent with "
    "this call may now be spent: do not send it again. Send the call again with such an id and "
    "without a token."
)
MEANING = (
    "a call of a guarded tool had an id that VetLayer does not answer with a proposal: a whole "
    "number below 0 or above 2147483647, or a string that is empty, longer than 128 characters, "
    "with a character outside printable ASCII, or with a space at either end"
)
# Ids that are exactly an int or a str and that pairing does not accept, each written back.
ANSWERED = {
    "-1": -1,
    "2**31": 2**31,
    "2**63": 2**63,
    "-(2**63)": -(2**63),
    "an empty string": "",
    "a string of 129 characters": "x" * 129,
    "a leading space": " a",
    "a trailing space": "a ",
    "U+00E9": "caf\u00e9",
    "U+0000": "a\u0000b",
    "U+007F": "a\u007fb",
    "an astral character": "\U0001f6b2",
    # Changed by lower-casing, by NFC and by NFKC: it comes back as it was sent.
    "a string that case and normalization change": "Caf\u00c9 e\u0301 \uff21",
}
# Ids that are such an int or str too, and that cannot be written back within the bound, or at
# all: the call is dropped.
DROPPED = {
    "a 4,000-digit int": int("9" * 4000),
    "a lone surrogate": "a\ud800b",
    "a str of a megabyte": "x" * 2**20,
    "an int past the digits Python writes": 10**5000,
}


def guarded_call(request_id: object, arguments: dict | None = None) -> dict:
    return call("delete_ticket", ARGS if arguments is None else arguments, request_id=request_id)


def assert_nothing_happened(made: Guard, tokens: Tokens, forwarded: int = 0) -> None:
    assert tokens.made == 0
    assert made.forwarded_calls == forwarded
    assert made._outstanding == {}


# The cause


def test_the_cause_stands_right_after_call_id_and_has_its_sentence():
    assert CAUSES[CAUSES.index("call_id") + 1] == "call_id_range"
    assert CAUSES[CAUSES.index("call_id_range") + 1] == "cap"
    assert REFUSALS["call_id_range"] == SENTENCE
    assert tuple(REFUSALS) == CAUSES


def test_the_recorder_knows_the_cause_and_the_report_says_what_it_means():
    causes = record.GUARD_CAUSES
    assert causes[causes.index("call_id") + 1] == "call_id_range"
    assert causes[causes.index("call_id_range") + 1] == "cap"
    assert report.GUARD_CAUSE_MEANINGS["call_id_range"] == MEANING


def test_the_sentence_says_what_pairing_accepts():
    """Each number of the sentence is the bound `record.id_kind` keeps."""
    assert record.MAX_ID - 1 == 2147483647 and record.MAX_ID_TEXT == 128
    assert record.id_kind(2147483647) == "int" and record.id_kind(2147483648) is None
    assert record.id_kind(0) == "int" and record.id_kind(-1) is None
    assert record.id_kind(" ") is None and record.id_kind("~ !") == "str"
    assert record.id_kind("a" * 128) == "str" and record.id_kind("a" * 129) is None
    assert record.id_kind("\x7f") is None and record.id_kind("\x1f") is None


# Every path of a refusal: nothing goes on, no token, no hold, nothing counted


@pytest.mark.parametrize("value", [*ANSWERED, *DROPPED])
def test_a_guarded_first_call_with_such_an_id_is_refused_and_nothing_goes_on(value):
    tokens = Tokens()
    made = make(tokens=tokens)
    request_id = {**ANSWERED, **DROPPED}[value]
    decision = made.decide(guarded_call(request_id))
    assert decision.guard == "refused" and decision.cause == "call_id_range"
    assert decision.kind in ("answer", "drop")
    assert decision.tool == "delete_ticket"
    assert_nothing_happened(made, tokens)


@pytest.mark.parametrize("value", DROPPED)
def test_an_id_that_cannot_be_written_back_within_the_bound_is_dropped(value):
    made = make()
    assert_dropped(made.decide(guarded_call(DROPPED[value])), "call_id_range")
    assert made.dropped == 1


@pytest.mark.parametrize("value", ANSWERED)
def test_a_confirmation_with_such_an_id_does_not_run_and_spends_its_token(value):
    """The spending step runs before anything is decided (row 4): the token is spent by the
    message that presents it, whatever becomes of it. So the confirmation with an id out of
    range costs the token, and the same confirmation with a good id is refused as `used`; the
    answer tells the client that the token may be spent and not to send it again."""
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    token = tokens.token(0)
    decision = made.decide(confirming("delete_ticket", ARGS, token, ANSWERED[value]))
    assert decision.guard == "refused" and decision.cause == "call_id_range"
    assert made.forwarded_calls == 0 and made._outstanding == {}
    again = made.decide(confirming("delete_ticket", ARGS, token, 3))
    assert again.cause == "used" and made.forwarded_calls == 0
    assert tokens.made == 1


def test_a_held_call_whose_confirmation_never_came_can_still_be_confirmed_after_one_out_of_range():
    """An id out of range on a call without the token touches no proposal."""
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    made.decide(guarded_call(-1))
    decision = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 5))
    assert decision.guard == "confirmed" and made.forwarded_calls == 1


# A token that stands in the call elsewhere than as the token parameter is not presented: the
# answer says it may be spent, and it stays good for its own call.
ELSEWHERE = {
    "deeper in an argument": lambda token: {**ARGS, "note": {"confirm_token": token}},
    "as the value of another argument": lambda token: {**ARGS, "reason": token},
}


@pytest.mark.parametrize("where", ELSEWHERE)
def test_a_token_not_presented_by_such_a_call_still_confirms_its_own_call(where):
    tokens = Tokens()
    made = make(tokens=tokens)
    hold(made)
    token = tokens.token(0)
    decision = made.decide(guarded_call(2**31, ELSEWHERE[where](token)))
    assert decision.message == refusal(2**31, "call_id_range")
    assert made.forwarded_calls == 0 and tokens.made == 1
    again = made.decide(confirming("delete_ticket", ARGS, token, 3))
    assert again.guard == "confirmed" and made.forwarded_calls == 1


@pytest.mark.parametrize("value", ["-1", "2**31", "an empty string"])
def test_a_batch_with_such_a_call_is_dropped_as_every_batch_with_a_call(value):
    tokens = Tokens()
    made = make(tokens=tokens)
    assert_dropped(made.decide([guarded_call(ANSWERED[value])]), "unreadable")
    assert_nothing_happened(made, tokens)


def test_a_session_at_its_cap_names_the_id_before_the_cap():
    """Row 12a comes before row 12b."""
    tokens = Tokens()
    made = make(tokens=tokens, max_calls=1)
    made.decide(call("get_tickets", {}))
    decision = made.decide(guarded_call(2**31))
    assert decision.cause == "call_id_range" and decision.kind == "answer"
    assert_nothing_happened(made, tokens, forwarded=1)


# Later rows: the id is named before row 12c and before the rows of the token, so a call that
# one of them would refuse gets `call_id_range`, with its id.

LATER = {
    "a tool marked as having the token parameter": ARGS,
    "a token parameter that is a number": {**ARGS, "confirm_token": 5},
    "a token parameter that is null": {**ARGS, "confirm_token": None},
    "a token parameter that is a list": {**ARGS, "confirm_token": ["x"]},
    "a token nobody was given": {**ARGS, "confirm_token": "nope"},
}


@pytest.mark.parametrize("what", LATER)
def test_the_id_is_named_before_every_later_row(what):
    tokens = Tokens()
    made = make(tokens=tokens)
    if what.startswith("a tool marked"):
        made.mark_token_param_taken("delete_ticket")
    decision = made.decide(guarded_call(2**31, LATER[what]))
    assert decision.message == refusal(2**31, "call_id_range")
    assert decision.tool == "delete_ticket"
    assert made.dropped == 0
    assert_nothing_happened(made, tokens)


@pytest.mark.parametrize("cause", ["other_tool", "other_arguments", "expired"])
def test_the_id_is_named_before_what_is_wrong_with_a_live_token(cause):
    """A token of this session, given for another tool, for other arguments, or expired: the
    id is named first, and the token, which the call presents as the token parameter, is
    spent."""
    later = 10_000 if cause == "expired" else 0
    tool = "post_tickets" if cause == "other_tool" else "delete_ticket"
    arguments = {"ticket_id": 8} if cause == "other_arguments" else ARGS
    # With an id that pairing accepts, the same call is refused with `cause`.
    twin_clock = Clock()
    twin = make(clock=twin_clock, tokens=Tokens())
    hold(twin)
    twin_clock.now += later
    assert twin.decide(confirming(tool, arguments, Tokens.token(0), 3)).cause == cause
    tokens = Tokens()
    clock = Clock()
    made = make(clock=clock, tokens=tokens)
    hold(made)
    clock.now += later
    decision = made.decide(confirming(tool, arguments, tokens.token(0), 2**31))
    assert decision.message == refusal(2**31, "call_id_range")
    assert decision.tool == tool
    assert made.dropped == 0
    assert tokens.made == 1
    assert made.forwarded_calls == 0 and made._outstanding == {}
    clock.now -= later
    again = made.decide(confirming("delete_ticket", ARGS, tokens.token(0), 3))
    assert again.cause == "used" and made.forwarded_calls == 0


def test_a_line_with_such_an_id_is_refused_as_the_parsed_call_is():
    tokens = Tokens()
    made = make(tokens=tokens)
    line = json.dumps(guarded_call(2**31)).encode() + b"\n"
    decision = made.decide_line(line, 1024)
    assert decision.cause == "call_id_range" and decision.kind == "answer"
    assert_nothing_happened(made, tokens)


@pytest.mark.parametrize(
    ("raw", "cause"),
    [
        (b'"a\\ud800b"', "unreadable"),  # a lone surrogate: no strict reader reads the line
        (b"9" * 4301, "unreadable"),  # more digits than the reader turns into an int
    ],
)
def test_a_line_whose_id_no_strict_reader_reads_is_dropped_before_any_row(raw, cause):
    tokens = Tokens()
    made = make(tokens=tokens)
    line = (
        b'{"jsonrpc":"2.0","id":'
        + raw
        + b',"method":"tools/call","params":{"name":"delete_ticket"}}\n'
    )
    assert_dropped(made.decide_line(line, 2**20), cause)
    assert_nothing_happened(made, tokens)


def test_the_limits_this_python_has_on_the_digits_of_an_int():
    """The reader reads an int of at most 4300 digits, and `json.dumps` writes no more; an
    int of 4000 digits is read, and is past `MAX_ANSWERED_ID`."""
    assert sys.get_int_max_str_digits() == 4300
    assert len(json.dumps(int("9" * 4000))) > MAX_ANSWERED_ID
    with pytest.raises(ValueError):
        json.dumps(10**5000)


# The answer


@pytest.mark.parametrize("value", ANSWERED)
def test_such_a_call_is_answered_with_its_id_written_back(value):
    made = make()
    request_id = ANSWERED[value]
    decision = made.decide(guarded_call(request_id))
    assert decision.kind == "answer" and decision.guard == "refused"
    assert decision.cause == "call_id_range" and decision.tool == "delete_ticket"
    assert decision.message == refusal(request_id, "call_id_range")
    assert decision.line == serialize(decision.message)
    written = json.loads(decision.line)["id"]
    assert type(written) is type(request_id) and written == request_id
    assert made.dropped == 0


def test_the_bound_is_on_the_id_as_it_is_written():
    """An id is written back when its JSON, as `serialize` writes it, has at most
    `MAX_ANSWERED_ID` characters; a character outside ASCII takes six or twelve there."""
    assert MAX_ANSWERED_ID == 1024
    fits = "x" * (MAX_ANSWERED_ID - 2)
    assert make().decide(guarded_call(fits)).kind == "answer"
    assert_dropped(make().decide(guarded_call(fits + "x")), "call_id_range")
    escaped = "\u00e9" * ((MAX_ANSWERED_ID - 2) // 6)
    assert make().decide(guarded_call(escaped)).kind == "answer"
    assert_dropped(make().decide(guarded_call(escaped + "\u00e9")), "call_id_range")
    digits = int("9" * MAX_ANSWERED_ID)
    assert make().decide(guarded_call(digits)).kind == "answer"
    assert_dropped(make().decide(guarded_call(digits * 10)), "call_id_range")
    assert_dropped(make().decide(guarded_call(-digits)), "call_id_range")


def test_an_unguarded_call_with_such_an_id_is_still_forwarded():
    made = make()
    assert made.decide(call("get_tickets", {}, request_id=2**31)).kind == "forward"
    assert made.forwarded_calls == 1


# Earlier rows. A refusal before row 12a is answered with such an id written back as row 12a's
# is, so a guarded-looking call with an id out of range that an earlier row refuses gets that
# row's cause as an answer, as it does with the id 1. A batch is never answered.

EARLIER = {
    "row 3, a batch": (
        '[{"jsonrpc":"2.0","id":@,"method":"tools/call","params":%}]',
        "unreadable",
    ),
    "row 5, a key that changes objects": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":{"name":"delete_ticket",'
        '"arguments":{"ticket_id":7,"x":{"__proto__":{}}}}}',
        "unsafe_key",
    ),
    "row 5, a look-alike top-level key": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":%,"ID":5}',
        "lookalike",
    ),
    "row 6, a look-alike method": (
        '{"jsonrpc":"2.0","id":@,"method":"Tools/Call","params":%}',
        "lookalike",
    ),
    "row 6, jsonrpc not 2.0": (
        '{"jsonrpc":"1.0","id":@,"method":"tools/call","params":%}',
        "jsonrpc_version",
    ),
    "row 6, an extra key": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":%,"x":1}',
        "extra_key",
    ),
    "row 7, arguments that are a list": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":{"name":"delete_ticket",'
        '"arguments":[7]}}',
        "unreadable",
    ),
    "row 7, a look-alike key of params": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":{"name":"delete_ticket",'
        '"Arguments":{}}}',
        "lookalike",
    ),
    "row 8, a look-alike tool name": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":{"name":"DELETE_TICKET",'
        '"arguments":{"ticket_id":7}}}',
        "lookalike",
    ),
    "row 10, a look-alike of the token parameter": (
        '{"jsonrpc":"2.0","id":@,"method":"tools/call","params":{"name":"delete_ticket",'
        '"arguments":{"ticket_id":7,"Confirm_Token":"x"}}}',
        "lookalike",
    ),
}
PARAMS = '{"name":"delete_ticket","arguments":{"ticket_id":7}}'


def earlier_line(template: str, request_id: str) -> bytes:
    return template.replace("%", PARAMS).replace("@", request_id).encode() + b"\n"


@pytest.mark.parametrize("what", EARLIER)
def test_an_earlier_row_answers_a_call_with_an_id_out_of_range(what):
    template, cause = EARLIER[what]
    made = make()
    decision = made.decide_line(earlier_line(template, "2147483648"), 1 << 20)
    readable = make().decide_line(earlier_line(template, "1"), 1 << 20)
    assert made.forwarded_calls == 0
    if what.startswith("row 3"):
        assert_dropped(decision, cause)  # a batch is never answered
        assert_dropped(readable, cause)
        assert made.dropped == 1
    else:
        assert (decision.kind, decision.cause) == ("answer", cause)
        assert (readable.kind, readable.cause) == ("answer", cause)
        assert json.loads(decision.line)["id"] == 2147483648
        assert decision.message == {**readable.message, "id": 2147483648}
        assert decision.tool == readable.tool
        assert made.dropped == 0
