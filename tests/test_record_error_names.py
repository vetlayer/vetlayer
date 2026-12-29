"""Which names an error text holds: another tool than the one called, a parameter, and the called
tool itself. The official Python SDK starts every tool exception with "Error executing tool
<name>", so the called tool's own name says nothing of what to do next."""

import pytest
from recording import Session, tool

import vetlayer.record as record
from vetlayer.record import MAX_ERROR_TEXT

KEYS = ["code", "message", "words", "names_tool", "names_param", "names_called_tool"]
LISTED = [
    tool("get_bike", ["bike_id"]),
    tool("get_bikes", ["status"]),
    tool("get-bike", ["bike_id"]),
    tool("get-bike-parts", ["bike_id"]),
    tool("delete_ticket", ["ticket_id"]),
]
SDK = "Error executing tool {}"


def error_of(directory, called: object, *texts: object, tools=LISTED) -> dict:
    """The `error` written for a call of `called` answered with a result of `texts`."""
    session = Session(directory)
    if tools is not None:
        session.list_tools(tools)
    request = session.call(called, {})
    content = [{"type": "text", "text": text} for text in texts]
    session.result(request, {"isError": True, "content": content})
    error = session.last()["error"]
    assert list(error) == KEYS
    return error


def named(directory, called: object, *texts: object, tools=LISTED) -> tuple:
    """`names_tool` and `names_called_tool` for a call of `called` answered with `texts`."""
    error = error_of(directory, called, *texts, tools=tools)
    return error["names_tool"], error["names_called_tool"]


def test_the_sdk_sentence_for_the_called_tool_alone_names_no_other_tool(tmp_path):
    assert named(tmp_path, "get_bike", SDK.format("get_bike") + ": not found") == (False, True)


def test_the_sdk_sentence_and_another_listed_tool_names_both(tmp_path):
    text = SDK.format("get_bike") + ": call get_bikes first"
    assert named(tmp_path, "get_bike", text) == (True, True)


def test_only_another_tool(tmp_path):
    assert named(tmp_path, "get_bike", "call get_bikes first") == (True, False)


def test_neither_the_called_tool_nor_another(tmp_path):
    assert named(tmp_path, "get_bike", "not found") == (False, False)


def test_a_called_tool_that_was_not_listed_is_looked_for_by_the_name_in_the_request(tmp_path):
    error = error_of(tmp_path / "a", "rent_bike", "Unknown tool: rent_bike")
    assert (error["names_tool"], error["names_param"], error["names_called_tool"]) == (
        False,
        None,
        True,
    )
    assert named(tmp_path / "b", "rent_bike", "Unknown tool: rent_bike, try get_bike") == (
        True,
        True,
    )


def test_a_name_inside_the_called_name_is_not_another_tool(tmp_path):
    """`get-bike` stands inside `get-bike-parts`, by the rule that a sign may follow a name."""
    called = "get-bike-parts"
    assert named(tmp_path / "a", called, SDK.format(called)) == (False, True)
    text = "get-bike-parts failed; call get-bike first"
    assert named(tmp_path / "b", called, text) == (True, True)


def test_a_longer_tool_that_holds_the_called_name_is_another_tool(tmp_path):
    assert named(tmp_path, "get-bike", SDK.format("get-bike-parts")) == (True, True)


def test_a_look_alike_of_the_called_name_is_not_the_called_name(tmp_path):
    assert named(tmp_path, "get_bike", "get_bikes failed") == (True, False)
    assert named(tmp_path / "b", "get_bike", "Get_Bike failed") == (False, False)


def test_no_name_spans_two_blocks(tmp_path):
    assert named(tmp_path / "a", "get_bike", "get_", "bike") == (False, False)
    text = SDK.format("get_bike")
    assert named(tmp_path / "b", "get_bike", text, "use get_bikes") == (True, True)


def test_a_cut_text(tmp_path):
    lead = "w " * (MAX_ERROR_TEXT // 2)
    assert named(tmp_path / "a", "get_bike", lead + "get_bike get_bikes") == (None, None)
    assert named(tmp_path / "b", "get_bike", "get_bike " + lead) == (None, True)
    assert named(tmp_path / "c", "get_bike", "get_bikes " + lead) == (True, None)


@pytest.mark.parametrize("called", ["gro\u00dfes_rad", "two\nlines", 7, None, "<bike>"])
def test_a_called_name_that_cannot_be_looked_for(tmp_path, called):
    """A tool found may lie inside the called name, so only that none is found is known."""
    assert named(tmp_path / "a", called, "not found") == (False, None)
    assert named(tmp_path / "b", called, "call get_bikes") == (None, None)


def test_without_a_tool_list_only_the_called_name_is_known(tmp_path):
    assert named(tmp_path, "get_bike", SDK.format("get_bike"), tools=None) == (None, True)


def test_a_list_with_a_tool_the_recorder_does_not_name_leaves_no_no(tmp_path):
    tools = [*LISTED, tool("gro\u00dfes_rad")]
    assert named(tmp_path / "a", "get_bike", SDK.format("get_bike"), tools=tools) == (None, True)
    assert named(tmp_path / "b", "get_bike", "use get_bikes", tools=tools) == (True, False)


def test_an_error_that_is_not_read_has_no_fact_known(tmp_path):
    session = Session(tmp_path)
    session.list_tools(LISTED)
    session.result(session.call("get_bike", {}), error="Unknown tool get_bike")
    error = session.last()["error"]
    assert list(error) == KEYS
    assert [error[key] for key in KEYS[2:]] == [None] * 4


def test_the_count_of_words_is_of_the_text_as_it_is(tmp_path):
    assert error_of(tmp_path, "get-bike-parts", SDK.format("get-bike-parts"))["words"] == 4


def test_a_protocol_error_is_read_the_same_way(tmp_path):
    session = Session(tmp_path)
    session.list_tools(LISTED)
    message = SDK.format("get_bike")
    session.result(session.call("get_bike", {}), error={"code": -32602, "message": message})
    error = session.last()["error"]
    assert (error["names_tool"], error["names_called_tool"]) == (False, True)


def test_when_the_tries_run_out_a_called_name_found_stands_and_other_tools_are_not_known(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(record, "MAX_LOOKUPS", 2)
    text = "get_bike get_bikes get_bike get_bike"
    assert named(tmp_path / "a", "get_bike", text) == (None, True)
    assert named(tmp_path / "b", "-bike", "- - - -bike") == (False, None)


def test_a_parameter_counts_wherever_it_stands_also_inside_the_called_name(tmp_path):
    tools = [tool("get-bike", ["bike"])]
    error = error_of(tmp_path, "get-bike", SDK.format("get-bike"), tools=tools)
    assert (error["names_tool"], error["names_param"], error["names_called_tool"]) == (
        False,
        True,
        True,
    )


# R8


def lint_of(directory, *answers: tuple[str, str]) -> str:
    """The text of `lint --from-recording` over one session of calls answered with errors."""
    from test_cli import invoke

    session = Session(directory)
    session.list_tools(LISTED)
    for called, text in answers:
        session.result(session.call(called, {}), {"isError": True, "content": [
            {"type": "text", "text": text}
        ]})  # fmt: skip
    session.close()
    return invoke("lint", "--from-recording", str(directory)).stdout


ON_ITS_OWN = SDK.format("get_bike") + ": the bike could not be found in the shop today, sorry."
NAMES_ANOTHER = (
    SDK.format("get_bike") + ": the bike is out on loan today, so please call get_bikes."
)
NAMES_A_PARAM = SDK.format("get_bike") + ": no bike has that bike_id in the shop today, so retry."


def test_r8_a_tool_whose_every_error_names_only_itself_names_no_other_tool(tmp_path):
    assert len(ON_ITS_OWN.split()) >= 15
    out = lint_of(tmp_path, ("get_bike", ON_ITS_OWN), ("get_bike", ON_ITS_OWN))
    assert ("  info  get_bike  2 of 2 error messages name no other tool and no parameter: ") in out
    assert "could not be found" not in out


@pytest.mark.parametrize("text", [NAMES_ANOTHER, NAMES_A_PARAM])
def test_r8_an_error_that_names_another_tool_or_a_parameter_is_no_finding(tmp_path, text):
    assert len(text.split()) >= 15
    out = lint_of(tmp_path, ("get_bike", text))
    assert "R8  Errors are instructions" not in out


# The cut


SHORT_AND_LONG = [tool("get-bike"), tool("get-bike-parts")]
NOT_LISTED = [tool("get-bike")]


@pytest.mark.parametrize("tools", [SHORT_AND_LONG, NOT_LISTED], ids=["listed", "not listed"])
def test_a_name_that_the_cut_may_hide_inside_the_called_name_is_not_a_find(tmp_path, tools):
    """The part read ends right after `get-bike`: the rest may be `-parts`, the called name."""
    lead = "w " * (MAX_ERROR_TEXT // 2 - 4)
    assert len(lead) + len("get-bike") == MAX_ERROR_TEXT
    called = "get-bike-parts"
    one = named(tmp_path / "a", called, lead + called, tools=tools)
    two = named(
        tmp_path / "b", called, "x " * (MAX_ERROR_TEXT // 2 - 4), called + ": no", tools=tools
    )
    assert one == two == (None, None)


@pytest.mark.parametrize("tools", [SHORT_AND_LONG, NOT_LISTED], ids=["listed", "not listed"])
def test_the_called_name_read_whole_before_the_cut(tmp_path, tools):
    lead = "w " * (MAX_ERROR_TEXT // 2 - 7)
    called = "get-bike-parts"
    assert len(lead) + len(called) == MAX_ERROR_TEXT
    assert named(tmp_path, called, lead + called + " more", tools=tools) == (None, True)


@pytest.mark.parametrize("tools", [SHORT_AND_LONG, NOT_LISTED], ids=["listed", "not listed"])
def test_another_tool_well_before_the_cut_is_a_find(tmp_path, tools):
    text = "get-bike first, " + "w " * MAX_ERROR_TEXT
    assert named(tmp_path, "get-bike-parts", text, tools=tools) == (True, None)


@pytest.mark.parametrize("tools", [SHORT_AND_LONG, NOT_LISTED], ids=["listed", "not listed"])
@pytest.mark.parametrize(("before", "found"), [("", True), ("(", None)])
def test_at_the_edge_another_tool_is_a_find_only_where_no_called_name_can_hold_it(
    tmp_path, tools, before, found
):
    """A place of the called name that holds `get-bike` and ends past the cut would start where
    `get-bike` does: after the length of the called name before the cut, it may."""
    called = "get-bike-parts"
    lead = "w " * ((MAX_ERROR_TEXT - len(called)) // 2) + before
    assert len(lead) == MAX_ERROR_TEXT - len(called) + len(before)
    text = lead + "get-bike " + "w " * 20
    assert named(tmp_path, called, text, tools=tools) == (found, None)


def test_the_places_of_the_called_name_are_those_of_each_block(tmp_path):
    called = "get-bike-parts"
    assert named(tmp_path, called, "x", SDK.format(called), tools=SHORT_AND_LONG) == (False, True)


def test_the_called_name_and_the_other_tools_have_tries_of_their_own(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "MAX_LOOKUPS", 4)
    assert named(tmp_path, "-bike", "- - - - get_bikes") == (True, False)


def test_a_parameter_found_just_before_the_cut_counts(tmp_path):
    text = "w " * (MAX_ERROR_TEXT // 2 - 4) + "bike_id is wrong"
    assert error_of(tmp_path, "get-bike-parts", text)["names_param"] is True
