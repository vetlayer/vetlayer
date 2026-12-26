"""The `guard` events: the names of the tools the guard holds calls to, written by a recorder
that is given them.

The names come from the user's own config, which bounds and checks them. The recorder writes
them right after `session_start`, split so that every line stays within the line limit, and it
writes none without a token parameter, which is what says that the guard is on.
"""

import json

import pytest
from recording import Session

from vetlayer import config, record

LIMIT = record.MAX_LINE_BYTES


def guarded(directory, tools, **options) -> Session:
    return Session(directory, token_param="confirm_token", guarded_tools=tools, **options)


def named(session: Session) -> list[str]:
    return [name for event in session.of_kind("guard") for name in event["tools"]]


# What is not written


@pytest.mark.parametrize("tools", [frozenset(), (), []])
def test_no_names_give_no_event(tmp_path, tools):
    session = guarded(tmp_path, tools)
    assert [event["kind"] for event in session.events()] == ["session_start"]


def test_a_recorder_without_a_token_parameter_writes_no_names(tmp_path):
    session = Session(tmp_path, guarded_tools=frozenset({"delete_ticket"}))
    assert [event["kind"] for event in session.events()] == ["session_start"]
    assert b"delete_ticket" not in session.raw() and "guard" not in session.last()


def test_a_recorder_that_is_given_no_names_writes_what_it_writes_without_the_parameter(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    assert [event["kind"] for event in session.events()] == ["session_start"]
    assert session.recorder.dropped == 0


def test_the_event_holds_the_names_and_nothing_of_the_token_parameter(tmp_path):
    session = Session(
        tmp_path, token_param="zq_token_param", guarded_tools=frozenset({"delete_ticket"})
    )
    (event,) = session.of_kind("guard")
    assert sorted(event) == ["kind", "seq", "session", "t", "tools"]
    assert b"zq_token_param" not in session.raw()


def test_a_value_that_is_no_text_is_not_written_and_nothing_is_raised(tmp_path):
    session = guarded(tmp_path, [7, None, "delete_ticket", b"zq-bytes", ["zq-list"]])
    assert named(session) == ["delete_ticket"]


def test_names_that_do_not_fit_the_file_are_counted_and_never_raised(tmp_path):
    session = guarded(tmp_path, {f"tool_{n:04}" for n in range(500)}, max_file_bytes=2000)
    assert [event["kind"] for event in session.events()] == ["session_start", "truncated"]
    assert session.recorder.dropped == 1


def test_a_recorder_that_cannot_open_its_file_takes_names_without_raising(tmp_path):
    (tmp_path / "file").write_text("x")
    session = guarded(tmp_path / "file", {"delete_ticket"})
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert session.recorder.dropped == 3


# What is written


def test_the_names_are_one_event_right_after_the_start_in_name_order(tmp_path):
    session = guarded(tmp_path, frozenset({"put_ticket_by_id", "delete_ticket", "a tool"}))
    session.client({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    start, event, request = session.events()
    assert (start["kind"], start["seq"], start["guard"]) == ("session_start", 0, True)
    assert (event["kind"], event["seq"]) == ("guard", 1)
    assert event["tools"] == ["a tool", "delete_ticket", "put_ticket_by_id"]
    assert event["session"] == start["session"] and event["t"] > start["t"]
    assert (request["kind"], request["seq"]) == ("request", 2)
    assert session.recorder.dropped == 0


@pytest.mark.parametrize("char", ["a", '"', "é", "\U0001f6b2"])
def test_the_most_names_of_the_longest_kind_are_all_written_within_the_line_limit(tmp_path, char):
    """As many names as the config takes, each as long as it takes, in the characters that take
    one, two, six and twelve bytes in a line."""
    width = config.MAX_TOOL_NAME
    names = {f"{n:04}" + char * (width - 4) for n in range(config.MAX_GUARD_TOOLS)}
    session = guarded(tmp_path, frozenset(names))
    assert named(session) == sorted(names)
    lines = session.raw().splitlines(keepends=True)
    assert len(lines) > 2 and max(map(len, lines)) <= LIMIT
    assert all(event["tools"] for event in session.of_kind("guard"))
    assert session.recorder.dropped == 0


@pytest.mark.parametrize("width", [80, 100, 120])
def test_the_commas_between_many_shorter_names_are_counted(tmp_path, width):
    """A line takes hundreds of names of this length, and their commas alone take more bytes
    than the allowance for the common keys leaves free."""
    names = {f"{n:04}" + "x" * (width - 4) for n in range(config.MAX_GUARD_TOOLS)}
    session = guarded(tmp_path, frozenset(names))
    assert named(session) == sorted(names)
    lines = session.raw().splitlines(keepends=True)
    assert len(lines) == 3 and max(map(len, lines)) <= LIMIT
    assert session.recorder.dropped == 0


def test_a_line_is_filled_before_the_next_one_is_begun(tmp_path):
    names = {f"tool_{n:04}" + "x" * 191 for n in range(1000)}
    session = guarded(tmp_path, names)
    events = session.of_kind("guard")
    for event, after in zip(events, events[1:], strict=False):
        size = len(json.dumps(event, separators=(",", ":"))) + len(after["tools"][0]) + 3
        assert size > LIMIT - record.HEADER_ALLOWANCE
    assert len(events) == 4
