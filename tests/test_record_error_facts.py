"""What the recorder writes about the text of an error: a count of words and two yes-or-no facts.

The refusals first: no character of a text is written, the time to read one is bounded, and what
goes wrong here costs no event."""

import itertools
import json
import math
import time

import pytest
from recording import Session, tool

import vetlayer.record as record
from vetlayer.record import (
    MAX_CONTENT_BLOCKS,
    MAX_ERROR_TEXT,
    MAX_NAME,
    MAX_TOOLS,
    TOO_LARGE,
    Allowlist,
)
from vetlayer.rules import r8

FACTS = ("words", "names_tool", "names_param")
MARK = "plantedmark6620"
ENOUGH = " ".join(["word"] * 15)
SHOP = [
    tool("get_tickets", ["status", "customer_id"]),
    tool("delete_ticket", ["ticket_id"]),
    tool("list-bikes", ["bike.type", "max-price"]),
    tool("shop/close", []),
]


def text_of(*texts: object, **extra: object) -> dict:
    return {"isError": True, "content": [{"type": "text", "text": t} for t in texts], **extra}


def answered(session: Session, name: str = "delete_ticket", **members: object) -> dict:
    """The event of the answer to one call of the tool `name`."""
    session.result(session.call(name, {"ticket_id": 1}), **members)
    event = session.last()
    assert event["kind"] == "response" and event["tool"] in (name, "<unlisted>")
    return event


def facts(directory, *texts: str, name: str = "delete_ticket", tools=SHOP) -> tuple:
    session = Session(directory)
    if tools is not None:
        session.list_tools(tools)
    error = answered(session, name, result=text_of(*texts))["error"]
    assert list(error) == ["code", "message", *FACTS]
    return tuple(error[key] for key in FACTS)


# What is never written


ODD = {
    "plain": f"{MARK} ticket_id is not known to delete_ticket",
    "long": f"{MARK} " * 5000,
    "one long word": MARK * 5000,
    "controls": f"\x00\x1b[31m{MARK}\r\n\x85\u2028\u202e delete_ticket",
    "lone surrogates": f"\ud800{MARK}\udfff delete_ticket\udc00",
    "a marker": f"<redacted:9> <unlisted> {MARK}",
    "the shape of a token": MARK + "Qx7_Kd-" + "n4Vw_Z" * 6,
    "nothing but marks": MARK + "\u0301" * 9000,
}


def places(text: str) -> dict[str, dict]:
    block = {"type": "text", "text": text}
    return {
        "the message": {"error": {"code": -32000, "message": text}},
        "all of an error": {"error": {"code": text, "message": text, "data": text, text: text}},
        "an error that is text": {"error": text},
        "an error that is a list": {"error": [text, block]},
        "a message that is an object": {"error": {"message": {"text": text}}},
        "a block": {"result": text_of(text)},
        "each block": {"result": text_of(*[text] * 50)},
        "a block of another type": {"result": text_of() | {"content": [block | {"type": text}]}},
        "a text that is an object": {"result": text_of({"text": text}, [text])},
        "beside the text": {"result": text_of("short") | {"content": [{**block, "text": 1}, text]}},
        "content that is text": {"result": text_of() | {"content": text}},
        "structured content": {"result": text_of("no", structuredContent={"a": text, text: 1})},
    }


@pytest.mark.parametrize("place", places("x"))
@pytest.mark.parametrize("kind", ODD)
def test_no_character_of_an_error_text_is_written(tmp_path, kind, place):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    answered(session, **places(ODD[kind])[place])
    session.close()
    raw = session.raw()
    written = MARK.encode() in raw or b"\\ud800" in raw or b"\\u0301" in raw
    assert not written
    (event,) = [event for event in session.of_kind("response") if event.get("tool")]
    error = event["error"]
    assert list(error) == ["code", "message", *FACTS]
    assert type(error["words"]) in (int, type(None))
    assert all(type(error[key]) in (bool, type(None)) for key in FACTS[1:])
    assert session.last()["dropped"] == 0


def test_the_facts_are_the_same_wherever_in_the_text_the_name_stands(tmp_path):
    """No position is written, and none can be read out of the event."""
    raws = []
    for number, text in enumerate(("delete_ticket failed here", "here failed delete_ticket")):
        session = Session(tmp_path / str(number))
        session.list_tools(SHOP)
        raws.append(answered(session, result=text_of(text)) | {"session": ""})
    assert raws[0] == raws[1]


# Time


def spent(directory, tools: list, *texts: str, name: str = "delete_ticket") -> tuple[float, dict]:
    session = Session(directory)
    session.list_tools(tools)
    request = session.call(name, {})
    message = {"jsonrpc": "2.0", "id": request, "result": text_of(*texts)}
    started = time.process_time()
    session.server(message)
    seconds = time.process_time() - started
    return seconds, session.last()["error"]


FOUR_MIB = 4 * 1024 * 1024
BIG = {
    "marks that take a square of time to normalize": "a" + "\u0301" * 2**20 + "\u0316" * 2**20,
    "one word": "a" * FOUR_MIB,
    "short words": "a " * (FOUR_MIB // 2),
    "white space": " " * FOUR_MIB,
    "the start of a name again and again": "a." * (FOUR_MIB // 2),
}


def near_misses(length: int) -> list[dict]:
    """Tools whose names have every length, all start as the text does and are never in it."""
    names = []
    for size in range(3, 201):
        for first in ("a.", ".a"):
            names.append((first * 100)[: size - 1] + "!")
    for number in range(MAX_TOOLS - len(names)):
        names.append("a." * 90 + f"{number}!")
    params = [(first * 100)[: size - 1] + "?" for size in range(3, 28) for first in ("a.", ".a")]
    return [tool(name, params) for name in names[:length]]


@pytest.mark.parametrize("kind", BIG)
def test_the_time_to_read_a_text_is_bounded_whatever_it_holds_and_however_many_tools(
    tmp_path, kind
):
    """The bound is far from what it takes, and as far from what a search for each name, or a
    normalization of the text, would take."""
    tools = near_misses(MAX_TOOLS)
    seconds, error = spent(tmp_path, tools, BIG[kind], name=tools[0]["name"])
    assert seconds < 3
    assert error["names_tool"] is None and error["names_param"] is None  # not read to its end


def test_the_lookups_for_the_names_in_one_text_are_bounded(tmp_path):
    """Names that all begin as every place of the text does, one of each length: past the bound
    on lookups a fact is not known, and an event costs a few milliseconds, best of several runs."""
    names = ["!" * size + "?" for size in range(1, MAX_NAME)]
    params = ["!" * size + "#" for size in range(1, record.MAX_PARAMS)]
    session = Session(tmp_path)
    session.list_tools([tool(name, params) for name in names])
    best = math.inf
    for _ in range(5):
        started = time.perf_counter()
        for _ in range(20):
            request = session.call(names[0], {})
            session.result(request, error={"code": 1, "message": "!" * MAX_ERROR_TEXT})
        best = min(best, (time.perf_counter() - started) / 20)
    error = session.last()["error"]
    assert (error["words"], error["names_tool"], error["names_param"]) == (1, None, None)
    assert best < 0.015


def test_a_name_found_before_the_lookups_run_out_stands(tmp_path):
    tools = [tool("!" * size + "?") for size in range(1, MAX_NAME)]
    first = tools[0]["name"]
    rest = "!" * (MAX_ERROR_TEXT - 2)
    assert facts(tmp_path / "a", "!?" + rest, tools=tools, name=first)[1] is True
    assert facts(tmp_path / "b", rest + "!?", tools=tools, name=first)[1] is None


def test_a_text_is_not_folded_or_normalized(tmp_path, monkeypatch):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    request = session.call("delete_ticket", {})
    monkeypatch.setattr(record, "fold", None)
    monkeypatch.setattr(record, "unicodedata", None)
    session.server(
        {"jsonrpc": "2.0", "id": request, "error": {"code": 1, "message": "delete_ticket"}}
    )
    assert session.last()["error"]["names_tool"] is True


def test_no_more_than_the_first_part_of_a_text_is_read(tmp_path):
    lead = "w " * (MAX_ERROR_TEXT // 2)
    assert len(lead) == MAX_ERROR_TEXT
    whole = facts(tmp_path / "whole", lead)
    assert whole == (MAX_ERROR_TEXT // 2, False, False)
    after = facts(tmp_path / "after", lead + "delete_ticket ticket_id")
    assert after == (MAX_ERROR_TEXT // 2, None, None)


def test_a_name_that_the_part_read_cuts_is_not_a_name(tmp_path):
    """`get_tickets` cut to `get_ticket` would be another tool, and a name of which a part was
    read is not known to be there."""
    lead = "w " * (MAX_ERROR_TEXT // 2 - 5)
    assert len(lead) == MAX_ERROR_TEXT - len("get_ticket")
    tools = [tool("get_ticket", ["w_"]), tool("get_tickets", [])]
    assert facts(tmp_path / "a", lead + "get_tickets", tools=tools, name="get_ticket")[1:] == (
        None,
        None,
    )
    assert facts(tmp_path / "b", lead + "get_ticket", tools=tools, name="get_ticket")[1:] == (
        True,
        False,
    )
    assert facts(tmp_path / "c", lead + "get_ticket more", tools=tools, name="get_ticket")[1:] == (
        True,
        None,
    )


def test_a_name_that_goes_on_past_the_part_read_is_not_known(tmp_path):
    lead = "w " * (MAX_ERROR_TEXT // 2 - 3)
    assert len(lead) == MAX_ERROR_TEXT - len("list-b")
    assert facts(tmp_path, lead + "list-bikes")[1:] == (None, None)


def test_the_count_of_a_cut_text_is_written_only_where_r8_does_not_call_it_short():
    """The count of the part read is a floor: R8 must not call short what may go on for long."""
    assert r8.MIN_WORDS <= record.MIN_CUT_WORDS
    assert "MIN_CUT_WORDS (15)" in " ".join(record.__doc__.split())


def test_the_part_read_is_of_all_blocks_together(tmp_path):
    half = "w " * (MAX_ERROR_TEXT // 4)
    assert facts(tmp_path / "a", half, half) == (MAX_ERROR_TEXT // 2, False, False)
    assert facts(tmp_path / "b", half, half, "delete_ticket") == (MAX_ERROR_TEXT // 2, None, None)


def test_no_more_than_the_first_blocks_are_read(tmp_path):
    blocks = ["one"] * MAX_CONTENT_BLOCKS
    assert facts(tmp_path / "a", *blocks) == (MAX_CONTENT_BLOCKS, False, False)
    assert facts(tmp_path / "b", *blocks, "delete_ticket") == (MAX_CONTENT_BLOCKS, None, None)


def test_the_words_of_a_part_that_say_too_little_are_not_written(tmp_path):
    """The first part of a text with a very long word can hold few words of many."""
    long = "a" * MAX_ERROR_TEXT
    assert facts(tmp_path / "a", long) == (1, False, False)
    assert facts(tmp_path / "b", long + " " + ENOUGH) == (None, None, None)
    assert facts(tmp_path / "c", ENOUGH + " " + long) == (16, None, None)
    fourteen = " ".join(["word"] * (record.MIN_CUT_WORDS - 1))
    assert facts(tmp_path / "d", fourteen + " " + long) == (record.MIN_CUT_WORDS, None, None)


# What goes wrong


def test_a_fault_while_a_text_is_read_costs_the_facts_and_nothing_else(tmp_path, monkeypatch):
    def broken(*_):
        raise RuntimeError(MARK)

    monkeypatch.setattr(record, "_text_facts", broken)
    session = Session(tmp_path)
    session.list_tools(SHOP)
    assert answered(session, result=text_of("no"))["error"] == {
        "code": None,
        "message": "<redacted:null>",
    }
    assert answered(session, result={"content": []})["ok"] is True
    session.close()
    end = session.last()
    assert end["dropped"] == 0 and end["pairing_stopped"] == {"client": None, "server": None}


def test_an_event_that_is_shrunk_has_no_facts(tmp_path):
    keep = [f"*:result.k{number}" for number in range(100)]
    session = Session(tmp_path, allowlist=Allowlist.parse(keep))
    session.list_tools(SHOP)
    structured = {f"k{number}": "\u00e9" * 250 for number in range(100)}
    event = answered(session, result=text_of("delete_ticket", structuredContent=structured))
    assert event["error"] == TOO_LARGE and event["result"] == TOO_LARGE
    assert not set(FACTS) & set(event)


# Where they are not written


def test_an_answer_of_the_proxy_has_no_facts(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    session.list_tools(SHOP)
    for word, members in itertools.product(
        ("held", "refused"),
        ({"result": text_of("delete_ticket")}, {"error": {"code": 1, "message": "ticket_id"}}),
    ):
        request = next(session.ids)
        params = {"name": "delete_ticket", "arguments": {}}
        call = {"jsonrpc": "2.0", "id": request, "method": "tools/call", "params": params}
        cause = "used" if word == "refused" else None
        session.recorder.message("client", call, guard=word, cause=cause)
        session.recorder.message("proxy", {"jsonrpc": "2.0", "id": request, **members})
        event = session.last()
        assert event["from"] == "proxy" and event["ok"] is False
        assert set(event["error"]) == {"code", "message"}


def test_only_a_paired_answer_to_a_call_that_failed_has_facts(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    error = {"code": -32000, "message": "delete_ticket"}
    session.client({"jsonrpc": "2.0", "id": 70, "method": "resources/read", "params": {}})
    session.result(70, error=error)
    assert set(session.last()["error"]) == {"code", "message"}
    session.result(71, error=error)
    assert session.last()["unpaired"] == "unknown"
    assert set(session.last()["error"]) == {"code", "message"}
    for flag in (False, None, 1, "true"):
        event = answered(session, result=text_of("delete_ticket") | {"isError": flag})
        assert event["ok"] is True and "error" not in event
    lookalike = answered_unpaired(session, text_of("delete_ticket") | {"is_error": True})
    assert not set(FACTS) & set(json.dumps(lookalike).split('"'))


def answered_unpaired(session: Session, result: dict) -> dict:
    session.result(session.call("delete_ticket", {}), result=result | {"IsError": True})
    event = session.last()
    assert event["unpaired"] == "ambiguous"
    return event


def test_the_door_of_the_message_is_as_it_was(tmp_path):
    session = Session(tmp_path, allowlist=Allowlist.parse(["delete_ticket:error.message"]))
    session.list_tools(SHOP)
    error = {"code": -32000, "message": "ticket_id is not known"}
    assert answered(session, error=error)["error"] == {
        **error,
        "words": 4,
        "names_tool": False,
        "names_param": True,
    }
    long = {"code": 1, "message": "word " * 60}
    assert answered(session, error=long)["error"] == {
        "code": 1,
        "message": "<redacted:300>",
        "words": 60,
        "names_tool": False,
        "names_param": False,
    }


# What they say


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("", (0, False, False)),
        (" \t\n ", (0, False, False)),
        ("not found", (2, False, False)),
        ("a b  c\td\ne\u2003f", (6, False, False)),
        ("Call get_tickets.", (2, True, False)),
        ("Call `get_tickets`, then retry", (4, True, False)),
        ("get_tickets", (1, True, False)),
        ("(delete_ticket)", (1, True, False)),
        ("ticket_id must be a number", (5, False, True)),
        ("delete_ticket: ticket_id=9 is unknown", (4, True, True)),
        ("get_tickets_v2 my_get_tickets xget_tickets get_tickets2", (4, False, False)),
        ("Get_Tickets GET_TICKETS get-tickets", (3, False, False)),
        ("ticket id, ticketid", (3, False, False)),
        ("caf\u00e9get_tickets \u0436get_tickets get_tickets\u0660", (3, False, False)),
        ("status and customer_id are of another tool", (7, False, False)),
        ("use list-bikes", (2, True, False)),
        ("use list-bikes.", (2, True, False)),
        ("use my_list-bikes or list-bikes2", (4, False, False)),
        ("list-bikes_v2 failed", (2, False, False)),
        ("list bikes, list - bikes", (5, False, False)),
        ("tools/shop/close: gone", (2, True, False)),
        ("shop/closed", (1, False, False)),
        ("get_tickets/delete_ticket", (1, True, False)),
        ("list-get_tickets.", (1, True, False)),
    ],
)
def test_a_name_counts_when_it_stands_in_the_text_as_a_whole(tmp_path, text, found):
    assert facts(tmp_path, text) == found


def test_a_name_with_a_dash_a_dot_or_other_signs_is_found_among_the_parameters(tmp_path):
    for number, (text, found) in enumerate(
        [
            ("bike.type is missing", True),
            ("bike.types", False),
            ("no max-price.", True),
            ("max price", False),
            ("a bike.type-of", True),
        ]
    ):
        got = facts(tmp_path / str(number), text, name="list-bikes")
        assert got[2] is found, text


def test_names_that_begin_or_end_with_a_sign_or_hold_a_space(tmp_path):
    tools = [tool("delete_ticket", ["$filter", "a b", "c++"]), tool("ns.", [])]
    for number, (text, found) in enumerate(
        [
            ("use $filter", (False, True)),
            ("use $filters", (False, False)),
            ("a b", (False, True)),
            ("a  b", (False, False)),
            ("a bc", (False, False)),
            ("c++, please", (False, True)),
            ("xc++", (False, False)),
            ("c++11", (False, True)),
            ("ns.get", (True, False)),
            ("ns.", (True, False)),
            ("ns", (False, False)),
        ]
    ):
        assert facts(tmp_path / str(number), text, tools=tools)[1:] == found, text


def test_an_ordinary_word_that_is_the_name_of_a_parameter_counts(tmp_path):
    """A known limit, which the docstring states."""
    tools = [tool("delete_ticket", ["name"])]
    assert facts(tmp_path, "no such name", tools=tools) == (3, False, True)
    assert "an ordinary word" in " ".join(record.__doc__.split())


def test_a_word_or_a_name_never_spans_two_blocks(tmp_path):
    assert facts(tmp_path / "a", "delete_", "ticket") == (2, False, False)
    assert facts(tmp_path / "b", "delete_ticket", "s") == (2, True, False)


def test_only_the_text_of_text_blocks_is_read(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    blocks = [
        {"type": "image", "text": "delete_ticket", "data": "delete_ticket"},
        {"type": "resource", "resource": {"text": "delete_ticket"}},
        {"type": "text", "text": "not found"},
        {"type": "text"},
        {"text": "delete_ticket"},
    ]
    result = {"isError": True, "content": blocks, "structuredContent": {"a": "delete_ticket"}}
    error = answered(session, result=result)["error"]
    assert (error["words"], error["names_tool"], error["names_param"]) == (2, False, False)
    error = answered(session, error={"code": 1, "message": "no", "data": "delete_ticket"})["error"]
    assert (error["words"], error["names_tool"], error["names_param"]) == (1, False, False)


# What is not known


@pytest.mark.parametrize(
    "content",
    [
        "Unknown tool delete_ticket",
        {"type": "text", "text": "Unknown tool delete_ticket"},
        ["Unknown tool delete_ticket"],
        [{"type": "text", "text": "no"}, "delete_ticket"],
        [{"type": "text", "text": "no"}, ["delete_ticket"]],
        7,
    ],
)
def test_content_that_is_not_a_list_of_blocks_has_no_fact_known(tmp_path, content):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    written = answered(session, result={"isError": True, "content": content})["error"]
    assert [written[key] for key in FACTS] == [None, None, None]


@pytest.mark.parametrize("result", [{"isError": True}, {"isError": True, "content": None}])
def test_missing_or_null_content_is_no_text(tmp_path, result):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    written = answered(session, result=result)["error"]
    assert [written[key] for key in FACTS] == [0, False, False]


@pytest.mark.parametrize(
    ("text", "known"),
    [(7, False), (True, False), (["delete_ticket"], False), ({"text": "x"}, False), (None, True)],
)
def test_a_text_block_whose_text_is_not_text_has_no_fact_known_unless_it_is_none(
    tmp_path, text, known
):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    blocks = [{"type": "text", "text": "not found"}, {"type": "text", "text": text}]
    written = answered(session, result={"isError": True, "content": blocks})["error"]
    assert [written[key] for key in FACTS] == ([2, False, False] if known else [None] * 3)
    blocks[1] = {"type": "text"}
    written = answered(session, result={"isError": True, "content": blocks})["error"]
    assert [written[key] for key in FACTS] == [2, False, False]


@pytest.mark.parametrize("error", ["Unknown tool delete_ticket", ["delete_ticket"], 7, True, 2.5])
def test_an_error_that_is_not_an_object_has_no_fact_known(tmp_path, error):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    written = answered(session, error=error)["error"]
    assert [written[key] for key in FACTS] == [None, None, None]


@pytest.mark.parametrize(
    ("message", "known"),
    [(7, False), (True, False), (["delete_ticket"], False), ({"text": "x"}, False), (None, True)],
)
def test_a_message_that_is_not_text_has_no_fact_known_unless_it_is_none(tmp_path, message, known):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    written = answered(session, error={"code": 1, "message": message})["error"]
    assert [written[key] for key in FACTS] == ([0, False, False] if known else [None] * 3)
    written = answered(session, error={"code": 1})["error"]
    assert [written[key] for key in FACTS] == [0, False, False]


def test_without_a_tool_list_the_names_are_not_known(tmp_path):
    assert facts(tmp_path, "delete_ticket ticket_id", tools=None) == (2, None, None)


def test_the_parameters_of_a_tool_that_is_not_listed_are_not_known(tmp_path):
    assert facts(tmp_path, "call get_tickets", name="close_ticket") == (2, True, None)


@pytest.mark.parametrize("unnamed", [tool("l\u00f6schen"), {"name": 7}, tool("bad\nname")])
def test_a_list_with_a_tool_the_recorder_does_not_name_leaves_no_no(tmp_path, unnamed):
    """The text may name that tool, so that it names none is not known."""
    tools = [*SHOP, unnamed]
    assert facts(tmp_path / "a", "not found", tools=tools) == (2, None, False)
    assert facts(tmp_path / "b", "call get_tickets", tools=tools) == (2, True, False)


def test_a_list_with_more_tools_than_are_registered_leaves_no_no(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    session.list_tools([tool(f"t{number}") for number in range(MAX_TOOLS - len(SHOP))])
    assert answered(session, result=text_of("no"))["error"]["names_tool"] is False
    session.list_tools([tool("one_more")])
    assert answered(session, result=text_of("one_more"))["error"]["names_tool"] is None
    assert answered(session, result=text_of("get_tickets"))["error"]["names_tool"] is True


def test_a_tool_with_a_parameter_the_recorder_does_not_name_leaves_no_no(tmp_path):
    odd = [tool("delete_ticket", ["ticket_id", "gr\u00f6\u00dfe"])]
    many = [tool("delete_ticket", [f"p{number}" for number in range(record.MAX_PARAMS + 1)])]
    assert facts(tmp_path / "a", "not found", tools=odd) == (2, False, None)
    assert facts(tmp_path / "b", "no ticket_id", tools=odd) == (2, False, True)
    assert facts(tmp_path / "c", f"no p{record.MAX_PARAMS}", tools=many) == (2, False, None)
    assert facts(tmp_path / "d", "not found", tools=many) == (2, False, None)


def test_the_parameters_are_those_of_the_latest_list_that_names_the_tool(tmp_path):
    session = Session(tmp_path)
    session.list_tools(SHOP)
    session.list_tools([tool("delete_ticket", ["number"])])
    error = answered(session, result=text_of("which number"))["error"]
    assert (error["names_tool"], error["names_param"]) == (False, True)
    error = answered(session, result=text_of("which ticket_id, says get_tickets"))["error"]
    assert (error["names_tool"], error["names_param"]) == (True, False)
