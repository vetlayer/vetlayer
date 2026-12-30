"""What the recorder writes about the guard: the `guard` and `cause` fields of a client's event.

The two fields come from the caller, the proxy, and only from two fixed sets. Whatever else is
given there is not written, the event is written all the same, and the recorder never raises.
"""

import json
import random

import pytest
from recording import Session, tool

from vetlayer import guard, record
from vetlayer.record import AMBIGUOUS, BLANK, Allowlist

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
    # The guard's causes, and then the three that only the HTTP layer writes.
    assert record.GUARD_CAUSES == (*guard.CAUSES, "declined", "unknown_caller", "not_recorded")
    assert "caller" not in record.GUARD_CAUSES  # the old word is a cause nowhere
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


def without_guard(events: list[dict]) -> list[dict]:
    """The events less the guard's fields and what differs from session to session."""
    left_out = {"t", "session", "guard", "cause"}
    return [{k: v for k, v in event.items() if k not in left_out} for event in events]


def asked_by_the_server(session, count: int) -> None:
    for number in range(count):
        session.server({"jsonrpc": "2.0", "id": number, "method": "ping"})


def test_a_call_of_a_refused_batch_at_the_pending_limit_carries_the_fields(tmp_path, monkeypatch):
    """No request fits any more, so the first one of the batch does not fix the kind of the
    ids, and the call with an id of the other kind is a call like any other."""
    monkeypatch.setattr(record, "MAX_PENDING", 2)
    session, plain = Session(tmp_path / "a"), Session(tmp_path / "b")
    items = [PING, {**CALL, "id": "a"}]
    asked_by_the_server(session, 2)
    events = batch_events(session, items, guard="refused", cause="unreadable")
    assert [event.get("method") for event in events] == ["ping", "tools/call"]
    assert decided(events) == [NOTHING, REFUSED]
    asked_by_the_server(plain, 2)
    assert without_guard(events) == without_guard(batch_events(plain, items))
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "limit"


def test_an_answer_in_a_refused_batch_that_makes_room_does_not_hide_the_call_after_it(
    tmp_path, monkeypatch
):
    """The answer takes one of the server's requests off the list, so the ping after it is
    tracked and fixes the kind of the ids after the shapes of the batch were decided."""
    monkeypatch.setattr(record, "MAX_PENDING", 2)
    session = Session(tmp_path)
    asked_by_the_server(session, 2)
    items = [{"jsonrpc": "2.0", "id": 0, "result": {}}, PING, {**CALL, "id": "a"}]
    events = batch_events(session, items, guard="refused", cause="unreadable")
    assert [event.get("method") for event in events] == ["ping", "ping", "tools/call"]
    assert decided(events) == [NOTHING, NOTHING, REFUSED]
    session.server({"jsonrpc": "2.0", "id": "a", "result": {}})
    assert session.last()["unpaired"] == "gap"
    session.close()
    assert session.last()["pairing_stopped"]["client"]["cause"] == "kind"


def test_a_call_past_the_batch_limit_is_not_a_call_of_the_batch(session, monkeypatch):
    """What stands past the limit is not recorded, so the first event carries the fields."""
    monkeypatch.setattr(record, "MAX_BATCH", 2)
    events = batch_events(session, [PING, 7, CALL], guard="refused", cause="unreadable")
    assert [event["kind"] for event in events] == ["request", "other"]
    assert decided(events) == [REFUSED, NOTHING]


@pytest.mark.parametrize("gap", ["before the batch", "in the batch"])
def test_after_a_gap_no_request_fixes_the_kind_of_the_ids_of_a_refused_batch(tmp_path, gap):
    """Nothing is tracked after a gap, so an id of another kind than the one before it is as
    good as any: the call is written as a call and carries the fields."""
    session, plain = Session(tmp_path / "a"), Session(tmp_path / "b")
    items = [PING, {**CALL, "id": "a"}]
    if gap == "in the batch":
        items.insert(0, 7)
    else:
        session.recorder.lost("client")
        plain.recorder.lost("client")
    events = batch_events(session, items, guard="refused", cause="unreadable")
    assert [event.get("method") for event in events][-2:] == ["ping", "tools/call"]
    assert decided(events)[-2:] == [NOTHING, REFUSED]
    assert without_guard(events) == without_guard(batch_events(plain, items))


def test_a_refused_batch_is_written_as_the_same_batch_without_the_guard(tmp_path, monkeypatch):
    """But for the two fields, whatever stands in the batch and whatever came before it; and
    the fields are on every call of it, or on its first event when it has none."""
    monkeypatch.setattr(record, "MAX_PENDING", 3)
    monkeypatch.setattr(record, "MAX_BATCH", 4)
    choice = random.Random(20260304)
    odd = {**CALL, "params": {"Name": "delete_ticket", "arguments": {}}}
    note = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "delete_ticket"}}
    pool = [CALL, {**CALL, "id": "a"}, PING, {**PING, "id": "b"}, {**PING, "id": 1.5}, odd, note, 7]
    pool += [{**CALL, "id": 5}, {**PING, "id": "b", "x": 1}, []]
    for number in range(400):
        session, plain = Session(tmp_path / f"a{number}"), Session(tmp_path / f"b{number}")
        waiting = choice.randrange(5)
        for made in (session, plain):
            asked_by_the_server(made, waiting)
        for _ in range(3):
            items = [choice.choice(pool) for _ in range(choice.randrange(1, 7))]
            events = batch_events(session, items, guard="refused", cause="unreadable")
            assert without_guard(events) == without_guard(batch_events(plain, items)), items
            calls = [
                event["kind"] == "request" and event["method"] == "tools/call" for event in events
            ]
            expected = calls if any(calls) else [True] + [False] * (len(events) - 1)
            assert [event.get("guard") == "refused" for event in events] == expected, items
        session.close()
        plain.close()
        assert without_guard(session.events()[-1:]) == without_guard(plain.events()[-1:])


def test_a_batch_of_one_call_carries_the_fields(session):
    events = batch_events(session, [CALL], guard="refused", cause="unreadable")
    assert decided(events) == [REFUSED]


def test_an_event_that_is_cut_to_fit_its_line_keeps_the_fields(tmp_path):
    names = [f"note_{number}" for number in range(50)]
    keep = Allowlist.parse([f"delete_ticket:args.{name}" for name in names])
    session = Session(tmp_path, keep, token_param="confirm_token")
    session.list_tools([tool("delete_ticket", names)])
    arguments = {name: "\u00e9" * 256 for name in names}  # six characters each in the file
    message = {**CALL, "params": {"name": "delete_ticket", "arguments": arguments}}
    session.recorder.message("client", message, guard="refused", cause="cap")
    event = session.last()
    assert event["args"] == "<redacted:too-large>" and event["tool"] == "delete_ticket"
    assert (event["guard"], event["cause"]) == ("refused", "cap")
    assert session.recorder.dropped == 0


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


def test_the_fields_of_a_refused_batch_with_a_call_end_with_the_batch(session):
    """They stand on every call of the batch, so no event of it takes them away."""
    before = len(session.events())
    session.recorder.message("client", [CALL], guard="refused", cause="unreadable")
    session.recorder.lost("client")
    session.recorder.note("upstream_stdin_closed")
    session.close()
    events = session.events()[before:]
    assert [event["kind"] for event in events] == ["request", "other", "note", "session_end"]
    assert decided(events) == [REFUSED, NOTHING, NOTHING, NOTHING]


def test_a_line_after_a_refused_batch_with_a_call_carries_its_own_fields(session):
    session.recorder.message("client", [CALL], guard="refused", cause="unreadable")
    session.recorder.message("client", 7, guard="refused", cause="cap")
    event = session.last()
    assert (event["kind"], event["guard"], event["cause"]) == ("other", "refused", "cap")
