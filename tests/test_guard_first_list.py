"""`FirstToolList`: whether the server's first complete tool list names every guarded tool."""

import pytest
from test_guard import DictSub, ListSub, StrSub

from vetlayer.guard import FirstToolList

TOOLS = frozenset({"delete_ticket", "post_tickets"})
BOTH = ["get_tickets", "delete_ticket", "post_tickets"]
ONE = ["get_tickets", "delete_ticket"]
NO_CURSOR = object()


def request(cursor: object = NO_CURSOR) -> dict:
    message: dict = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    if cursor is not NO_CURSOR:
        message["params"] = {"cursor": cursor}
    return message


def page(names: list, **result: object) -> dict:
    """An answer with a tool for each of `names`."""
    tools = [{"name": name, "inputSchema": {"type": "object"}} for name in names]
    return {"jsonrpc": "2.0", "id": 1, "result": {"tools": tools, **result}}


def ask(first: FirstToolList, answer: object, cursor: object = NO_CURSOR) -> bool:
    """One request and its answer; True when a name is found not to be listed."""
    return first.answered(first.asked(request(cursor)), answer)


@pytest.fixture
def first() -> FirstToolList:
    return FirstToolList(TOOLS)


def assert_undecided(first: FirstToolList) -> None:
    """Nothing has been decided and no chain is spoiled: a whole list that lacks a name says so."""
    assert ask(first, page(ONE)) is True


# One page


def test_a_list_with_every_name_says_nothing_then_or_later(first):
    assert ask(first, page(BOTH)) is False
    assert ask(first, page([])) is False


@pytest.mark.parametrize(
    "names",
    [
        [],
        ONE,
        [*ONE, "post_ticket"],
        [*ONE, "Post_tickets"],
        [*ONE, "post-tickets"],
        [*ONE, "p\u043est_tickets"],
        [*ONE, "post_tickets\u200b"],
        [*ONE, 7, None, ["post_tickets"], StrSub("post_tickets")],
    ],
    ids=["empty", "missing", "typo", "case", "hyphen", "Cyrillic", "unseen", "no str"],
)
def test_a_list_without_a_name_says_so_once(first, names):
    assert ask(first, page(names)) is True
    assert ask(first, page(names)) is False


def test_an_entry_that_is_not_exactly_a_dict_names_nothing(first):
    answer = page(ONE)
    answer["result"]["tools"] += ["post_tickets", ["name", "post_tickets"], None]
    answer["result"]["tools"].append(DictSub({"name": "post_tickets"}))
    assert ask(first, answer) is True


@pytest.mark.parametrize("params", [{}, None, {"cursor": None}, {"_meta": {"progressToken": 1}}])
def test_a_request_without_a_cursor_starts_a_chain(first, params):
    assert first.answered(first.asked({**request(), "params": params}), page(ONE)) is True


# Pages


def test_a_name_on_the_last_page_is_listed(first):
    assert ask(first, page(["delete_ticket"], nextCursor="a")) is False
    assert ask(first, page([], nextCursor="b"), "a") is False
    assert ask(first, page(["post_tickets"], nextCursor=None), "b") is False
    assert ask(first, page([])) is False  # it was decided


def test_a_name_on_no_page_is_not_listed(first):
    assert ask(first, page(["get_tickets"], nextCursor="a")) is False
    assert ask(first, page(["delete_ticket"], nextCursor="b"), "a") is False
    assert ask(first, page(["put_ticket_by_id"]), "b") is True


@pytest.mark.parametrize("cursor", ["b", "", "A", 7, ["a"], StrSub("a")])
def test_a_page_of_another_cursor_does_not_go_on_with_the_chain(first, cursor):
    ask(first, page(ONE, nextCursor="a"))
    assert ask(first, page([]), cursor) is False
    assert ask(first, page(["post_tickets"]), "a") is False
    assert ask(first, page([])) is False  # it was decided


def test_an_empty_cursor_is_a_cursor_and_not_the_end(first):
    assert ask(first, page(ONE, nextCursor="")) is False
    assert ask(first, page([]), "") is True


def test_a_cursor_before_any_list_is_of_no_chain(first):
    assert ask(first, page([]), "a") is False
    assert_undecided(first)


@pytest.mark.parametrize("params", [[], "a", 7, DictSub({})])
def test_a_request_whose_params_cannot_be_read_is_of_no_chain(first, params):
    assert first.answered(first.asked({**request(), "params": params}), page([])) is False
    assert_undecided(first)


def test_a_page_asked_for_twice_counts_once(first):
    """Both pages have the same cursor, so the second answer is no page after the first."""
    ask(first, page(ONE, nextCursor="a"))
    one, two = first.asked(request("a")), first.asked(request("a"))
    assert first.answered(one, page([], nextCursor="a")) is False
    assert first.answered(two, page([])) is False
    assert ask(first, page([]), "a") is True


def test_a_new_first_page_starts_the_chain_again(first):
    ask(first, page(["post_tickets"], nextCursor="a"))
    of_the_first = first.asked(request("a"))
    ask(first, page(["delete_ticket"], nextCursor="a"))
    assert first.answered(of_the_first, page([])) is False
    assert ask(first, page([]), "a") is True


def test_the_first_of_two_whole_lists_decides(first):
    one, two = first.asked(request()), first.asked(request())
    assert first.answered(two, page(BOTH)) is False
    assert first.answered(one, page([])) is False


# Answers that do not decide

UNREADABLE = {
    "nothing": None,
    "a list": [page([])],
    "a dict of another type": DictSub(page([])),
    "an error": {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "no"}},
    "an error and a result": {**page([]), "error": {"code": -32603, "message": "no"}},
    "no result": {"jsonrpc": "2.0", "id": 1},
    "a result that is no object": {"jsonrpc": "2.0", "id": 1, "result": []},
    "no tools": {"jsonrpc": "2.0", "id": 1, "result": {}},
    "tools that are no list": {"jsonrpc": "2.0", "id": 1, "result": {"tools": {}}},
    "tools of another type": {"jsonrpc": "2.0", "id": 1, "result": {"tools": ListSub()}},
    "a cursor that is a number": page([], nextCursor=2),
    "a cursor that is false": page([], nextCursor=False),
    "a cursor that is no plain str": page([], nextCursor=StrSub("a")),
}


@pytest.mark.parametrize("what", UNREADABLE)
def test_an_answer_that_cannot_be_read_does_not_decide(first, what):
    assert ask(first, UNREADABLE[what]) is False
    assert_undecided(first)


@pytest.mark.parametrize("what", UNREADABLE)
def test_a_page_that_cannot_be_read_can_be_asked_for_again(first, what):
    ask(first, page(ONE, nextCursor="a"))
    assert ask(first, UNREADABLE[what], "a") is False
    assert ask(first, page(["post_ticket"]), "a") is True


def test_a_place_that_is_none_is_no_place(first):
    assert first.answered(None, page([])) is False
    assert_undecided(first)
