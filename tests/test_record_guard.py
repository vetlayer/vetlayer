"""What the recorder writes about the guard: the `guard` and `cause` fields of a client's event.

The two fields come from the caller, the proxy, and only from two fixed sets. Whatever else is
given there is not written, the event is written all the same, and the recorder never raises.
"""

import json

import pytest
from recording import Session

from vetlayer import guard, record
from vetlayer.record import AMBIGUOUS, BLANK

CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
}
PING = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
ANSWER = {"jsonrpc": "2.0", "id": 1, "result": {"content": []}}


@pytest.fixture
def session(tmp_path):
    made = Session(tmp_path)
    made.list_tools()
    return made


def test_the_words_and_the_causes_are_fixed_sets():
    assert record.GUARD_WORDS == ("held", "confirmed", "refused")
    assert record.GUARD_CAUSES == guard.CAUSES
    assert type(record.GUARD_CAUSES) is tuple


# Refusals first: what is not written


@pytest.mark.parametrize(
    "word",
    ["Held", "held ", "forward", "drop", "", "<redacted:4>", True, 1, b"held", ["held"], {"a": 1}],
)
def test_a_guard_word_outside_the_set_is_not_written_and_the_event_is(session, word):
    before = session.recorder.dropped
    session.recorder.message("client", CALL, guard=word)
    event = session.last()
    assert event["kind"] == "request" and event["tool"] == "delete_ticket"
    assert "guard" not in event and "cause" not in event
    assert session.recorder.dropped == before + 1


@pytest.mark.parametrize(
    "cause", ["Used", "used ", "parse", "", "zq-cause-text", True, 0, b"used", ["used"], {"a": 1}]
)
def test_a_cause_outside_the_set_is_not_written_and_the_guard_word_is(session, cause):
    before = session.recorder.dropped
    session.recorder.message("client", CALL, guard="refused", cause=cause)
    event = session.last()
    assert event["kind"] == "request" and event["guard"] == "refused"
    assert "cause" not in event
    assert session.recorder.dropped == before + 1
    assert b"zq-cause-text" not in session.raw()


@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_a_cause_is_not_written_beside_a_word_that_is_not_refused(session, word):
    before = session.recorder.dropped
    session.recorder.message("client", CALL, guard=word, cause="used")
    event = session.last()
    assert event["guard"] == word and "cause" not in event
    assert session.recorder.dropped == before + 1


def test_a_cause_without_a_guard_word_is_not_written(session):
    before = session.recorder.dropped
    session.recorder.message("client", CALL, cause="used")
    event = session.last()
    assert event["kind"] == "request" and "guard" not in event and "cause" not in event
    assert session.recorder.dropped == before + 1


@pytest.mark.parametrize("sender", ["server", "upstream", "Client"])
def test_a_guard_word_on_a_message_that_is_not_the_clients_is_not_written(session, sender):
    session.client(CALL)
    before = session.recorder.dropped
    count = len(session.events())
    session.recorder.message(sender, ANSWER, guard="refused", cause="used")
    assert len(session.events()) == count + 1
    event = session.last()
    assert "guard" not in event and "cause" not in event
    assert session.recorder.dropped == before + 1


def test_a_closed_recorder_writes_nothing_for_an_annotated_message_and_does_not_raise(session):
    session.close()
    before = session.raw()
    dropped = session.recorder.dropped
    session.recorder.message("client", CALL, guard="refused", cause="used")
    session.recorder.message("client", CALL, guard="bogus", cause="bogus")
    assert session.raw() == before
    assert session.recorder.dropped == dropped + 2


def test_a_blank_line_writes_nothing_whatever_is_said_about_it(session):
    before = session.raw()
    dropped = session.recorder.dropped
    session.recorder.message("client", BLANK, guard="refused", cause="unreadable")
    assert session.raw() == before and session.recorder.dropped == dropped


# What is written


@pytest.mark.parametrize("word", ["held", "confirmed", "refused"])
def test_a_request_event_carries_the_guard_word_last(session, word):
    without = Session(session.recorder.path.parent.parent / "other")
    without.list_tools()
    without.client(CALL)
    session.recorder.message("client", CALL, guard=word)
    event = session.last()
    assert event["guard"] == word and "cause" not in event
    assert list(event) == [*without.last(), "guard"]
    assert session.recorder.dropped == 0


@pytest.mark.parametrize("cause", guard.CAUSES)
def test_a_refused_request_carries_its_cause_after_the_guard_word(session, cause):
    session.recorder.message("client", CALL, guard="refused", cause=cause)
    event = session.last()
    assert (event["guard"], event["cause"]) == ("refused", cause)
    assert list(event)[-2:] == ["guard", "cause"]
    assert session.recorder.dropped == 0


def test_a_refused_request_may_have_no_cause(session):
    session.recorder.message("client", CALL, guard="refused")
    event = session.last()
    assert event["guard"] == "refused" and "cause" not in event
    assert session.recorder.dropped == 0


def test_the_line_of_a_refused_call_is_exact(session):
    session.recorder.message("client", CALL, guard="refused", cause="other_arguments")
    line = session.raw().decode().splitlines()[-1]
    event = json.loads(line)
    assert line.endswith(',"guard":"refused","cause":"other_arguments"}')
    assert set(event) == {
        "t",
        "session",
        "seq",
        "kind",
        "from",
        "method",
        "id",
        "tool",
        "class",
        "args",
        "args_hash",
        "guard",
        "cause",
    }


def test_a_message_without_a_word_is_written_as_it_is_without_the_parameters(tmp_path):
    plain, named = Session(tmp_path / "a"), Session(tmp_path / "b")
    for made in (plain, named):
        made.list_tools()
    plain.recorder.message("client", CALL)
    named.recorder.message("client", CALL, guard=None, cause=None)
    assert list(plain.last()) == list(named.last())
    assert "guard" not in named.last() and named.recorder.dropped == 0


def test_a_line_no_strict_reader_read_carries_the_fields_on_its_other_event(session):
    session.recorder.message("client", AMBIGUOUS, guard="refused", cause="unreadable")
    event = session.last()
    assert event["kind"] == "other" and event["from"] == "client"
    assert list(event)[-3:] == ["from", "guard", "cause"]
    assert (event["guard"], event["cause"]) == ("refused", "unreadable")


def test_a_call_with_a_look_alike_key_carries_the_fields_on_its_other_event(session):
    message = {**CALL, "params": {"Name": "delete_ticket", "arguments": {"ticket_id": 7}}}
    session.recorder.message("client", message, guard="refused", cause="lookalike")
    event = session.last()
    assert event["kind"] == "other"
    assert (event["guard"], event["cause"]) == ("refused", "lookalike")
    assert "tool" not in event


def test_a_request_of_another_method_carries_the_fields(session):
    message = {**CALL, "method": "Tools/Call"}
    session.recorder.message("client", message, guard="refused", cause="lookalike")
    event = session.last()
    assert event["kind"] == "request" and event["method"] == "other"
    assert (event["guard"], event["cause"]) == ("refused", "lookalike")


def batch_events(session, items: list, **decided) -> list[dict]:
    count = len(session.events())
    session.recorder.message("client", items, **decided)
    return session.events()[count:]


def decided(events: list[dict]) -> list[tuple]:
    return [(event.get("guard"), event.get("cause")) for event in events]


REFUSED = ("refused", "unreadable")
NOTHING = (None, None)


def test_in_a_batch_with_a_call_the_event_of_the_call_carries_the_fields_and_no_other(session):
    """The guard refuses a batch as a whole, so the call inside it is recorded as refused; the
    line is in the file as refused once for each call it holds and not once more."""
    events = batch_events(session, [PING, CALL, 7], guard="refused", cause="unreadable")
    assert [event["kind"] for event in events] == ["request", "request", "other"]
    assert events[1]["tool"] == "delete_ticket"
    assert decided(events) == [NOTHING, REFUSED, NOTHING]
    assert list(events[1])[-2:] == ["guard", "cause"]


def test_every_call_of_a_batch_carries_the_fields(session):
    items = [CALL, PING, {**CALL, "id": 3}, {"jsonrpc": "2.0", "method": "notifications/x"}]
    events = batch_events(session, items, guard="refused", cause="unreadable")
    assert [event["kind"] for event in events] == ["request"] * 3 + ["notification"]
    assert decided(events) == [REFUSED, NOTHING, REFUSED, NOTHING]


def test_a_batch_without_a_call_carries_the_fields_on_its_first_event_only(session):
    events = batch_events(session, [7, PING, 8], guard="refused", cause="unreadable")
    assert [event["kind"] for event in events] == ["other", "request", "other"]
    assert decided(events) == [REFUSED, NOTHING, NOTHING]


def test_a_call_the_recorder_does_not_write_as_a_request_is_not_a_call_of_the_batch(
    session, tmp_path
):
    """A call with a look-alike key and one whose id is of another kind than the ids before it
    are `other` events, so the batch has no call and its first event carries the fields."""
    odd = {**CALL, "params": {"Name": "delete_ticket", "arguments": {}}}
    events = batch_events(session, [PING, odd], guard="refused", cause="lookalike")
    assert [event["kind"] for event in events] == ["request", "other"]
    assert decided(events) == [("refused", "lookalike"), NOTHING]
    fresh = Session(tmp_path / "fresh")
    events = batch_events(fresh, [PING, {**CALL, "id": "a"}], guard="refused", cause="unreadable")
    assert [event["kind"] for event in events] == ["request", "other"]
    assert decided(events) == [REFUSED, NOTHING]


def test_a_batch_of_one_call_carries_the_fields(session):
    events = batch_events(session, [CALL], guard="refused", cause="unreadable")
    assert decided(events) == [REFUSED]


def test_the_fields_of_one_message_never_reach_the_event_of_the_next(session):
    session.recorder.message("client", BLANK, guard="refused", cause="unreadable")
    session.recorder.message("client", CALL, guard="held")
    session.client(PING)
    session.server(ANSWER)
    events = session.events()[-3:]
    assert events[0]["guard"] == "held"
    assert all("guard" not in event for event in events[1:])


def test_the_events_the_recorder_writes_for_itself_never_carry_the_fields(tmp_path):
    session = Session(tmp_path, max_file_bytes=1200)
    for number in range(40):
        session.recorder.message("client", {**PING, "id": number}, guard="held")
    kinds = [event["kind"] for event in session.events()]
    assert kinds[-1] == "truncated" and "guard" not in session.last()
    session.recorder.lost("client")
    session.recorder.note("upstream_stdin_closed")
    session.close()
    assert "guard" not in session.last() and session.last()["kind"] == "session_end"
    plain = Session(tmp_path / "plain")
    plain.recorder.message("client", {**PING, "id": 1}, guard="held")
    plain.recorder.lost("client")
    plain.recorder.note("upstream_stdin_closed")
    plain.close()
    assert ["guard" in event for event in plain.events()] == [False, True, False, False, False]
