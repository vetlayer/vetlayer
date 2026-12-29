"""What the guard decided, in the recordings beside the HTTP proxy: the trail alone, handed what
the relay hands it. Who may cause a recording comes first, then what the guard said of a call."""

import json

import pytest
from http_trail_support import NOTICE, answer, desk, event, message, ping, pong, told

from vetlayer import record
from vetlayer.proxy import http_trail
from vetlayer.record import Recorder

CALL = message(1, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})
HELD = json.dumps(
    {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "zq-proposal"}]}}
).encode()
NO_ID = b'{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"zq-no-id"}}'
OPEN = {"session": "s-1", "caller": "a"}  # whom the server accepted, with the session


def call(number: int = 1) -> bytes:
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def shown(at) -> list[list[tuple]]:
    """End the trail; what each recording says, but for the names of the guarded tools."""
    return [[row for row in rows if row != ("guard",)] for rows in at.said()]


def decisions(at) -> list[tuple]:
    """The decisions of all recordings together, in the order of the files."""
    at.settle()
    at.trail.close()
    return [row for events in at.files() for row in told(events) if row[2] is not None]


def ended(events: list[dict]) -> bool:
    return events[-1]["kind"] == "session_end"


# Who can cause a recording


def test_a_refusal_for_a_caller_nobody_accepted_leaves_no_file(tmp_path):
    with desk(tmp_path, guard=True) as at:
        for number in range(300):
            at.decide(
                call(number), "refused", "unknown_caller", answer=HELD, caller=f"c{number % 7}"
            )
            at.decide(call(number), "held", answer=HELD, session=f"s{number % 5}")
        assert at.said_nothing()


def test_a_refusal_in_a_session_is_in_its_recording_only_for_who_has_the_session(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        at.decide(call(2), "refused", "unreadable", answer=HELD, session="s-1", caller="b")
        at.decide(call(3), "held", answer=HELD, session="s-1", caller="a")
        at.decide(call(4), "held", answer=HELD, session="s-1", caller="b")
        at.decide(call(5), "held", answer=HELD, session="s-1")
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert told(events) == [
        ("request", "client", None, None),
        ("response", "server", None, None),
        ("request", "client", "held", None),
        ("response", "proxy", None, None),
    ]


def test_a_caller_the_server_accepted_for_a_refusal_has_a_recording_and_the_session_after_it(
    tmp_path,
):
    with desk(tmp_path, guard=True) as at:
        at.decide(call(1), "held", answer=HELD, accepted=True, **OPEN)
        at.decide(call(2), "refused", "used", answer=HELD, **OPEN)
        at.decide(call(3), "refused", "used", answer=HELD, session="s-1", caller="b")
        assert decisions(at) == [
            ("request", "client", "held", None),
            ("request", "client", "refused", "used"),
        ]
        assert len(at.files()) == 1


def test_a_stranger_the_layer_refused_does_not_have_the_session_after_it(tmp_path):
    """Whoever has the session writes to its recording. Being refused by the layer gives that to
    nobody: only the server's answer does."""
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        for number in range(2, 6):
            at.decide(
                call(number), "refused", "unknown_caller", answer=HELD, session="s-1", caller="b"
            )
        at.ask(message(6), answer(6), session="s-1", caller="b")
        at.decide(call(7), "refused", "unknown_caller", answer=HELD, session="s-1", caller="b")
        assert decisions(at) == [("request", "client", "refused", "unknown_caller")]


# What the server said to the guard's own question


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("recording", [True, False])
def test_a_401_or_403_to_the_question_is_counted_and_nothing_is_recorded(
    tmp_path, status, recording
):
    with desk(tmp_path, guard=True) as at:
        if recording:
            at.ask(message(1), answer(1), **OPEN)
        asked = at.begin(CALL, withheld=True, **OPEN)
        asked.refused_by_server(status)
        asked.ended(whole=True)
        assert shown(at) == ([[ping(1), pong(1)]] if recording else [])
    assert at.told == ["refused_one"]


@pytest.mark.parametrize("who", [{"session": "s-1", "caller": "a"}, {"session": "s-1"}])
def test_a_404_to_the_question_ends_the_session_of_a_caller_who_has_it(tmp_path, who):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), session="s-1", caller="a")
        at.ask(message(2), answer(2), session="s-1")
        asked = at.begin(CALL, withheld=True, **who)
        asked.refused_by_server(404)
        asked.ended(whole=True)
        at.settle()
        assert ended(at.files()[0])
        assert shown(at) == [[ping(1), pong(1), ping(2), pong(2)]]
    assert at.told == []


def test_a_404_to_the_question_of_a_stranger_ends_nothing(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        asked = at.begin(CALL, withheld=True, session="s-1", caller="b")
        asked.refused_by_server(404)
        asked.ended(whole=True)
        at.settle()
        assert not ended(at.files()[0])
        assert shown(at) == [[ping(1), pong(1)]]


def test_a_request_that_the_server_refused_stays_out_whatever_is_said_after_it(tmp_path):
    with desk(tmp_path, guard=True) as at:
        asked = at.begin(CALL, withheld=True, **OPEN)
        asked.refused_by_server(401)
        asked.decided("refused", "unknown_caller", accepted=True)
        asked.replied(HELD)
        asked.ended(whole=True)
        assert at.said_nothing()


# A confirmed call


WHO = [{"session": "s-1"}, {"caller": "a"}, {"session": "s-1", "caller": "a"}]
ANSWERED = [200, 201, 401, 403, 404, 500, 503, None]


@pytest.mark.parametrize("who", WHO, ids=["session", "authorization", "both"])
@pytest.mark.parametrize("status", ANSWERED)
def test_a_confirmed_call_is_recorded_whatever_comes_back(tmp_path, who, status):
    """Its token is spent and it may have run. It is handed over before the request goes on."""
    with desk(tmp_path, guard=True) as at:
        confirmed = at.begin(CALL, withheld=True, **who)
        confirmed.decided("confirmed", accepted=True)
        if status is not None:
            confirmed.answered(status, "json")
            confirmed.part(answer(1))
        confirmed.ended(whole=status is not None)
        at.settle()
        sessions = "session" in who
        assert ended(at.files()[0]) == (sessions and status == 404)
        (rows,) = shown(at)
    expected = [("request", "client", "tools/call", 1)]
    if status not in (None, 401, 403):
        expected.append(("response", "server", "tools/call", 1))
    assert [(row[0], row[1], row[2], row[3]) for row in rows] == expected
    assert at.told == []  # a 401 or 403 to a confirmed call is not one of those counted


def test_a_confirmed_call_is_handed_over_before_the_server_is_asked(tmp_path):
    with desk(tmp_path, guard=True) as at:
        confirmed = at.begin(CALL, withheld=True, **OPEN)
        confirmed.decided("confirmed", accepted=True)
        at.settle()  # nothing has come from the server, and the client has not left
        assert [told(events) for events in at.files()] == [
            [("request", "client", "confirmed", None)]
        ]
        confirmed.ended(whole=False)


def test_a_confirmed_call_of_a_stranger_is_not_recorded_and_that_of_a_caller_is(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        for number, who in ((2, "b"), (3, "a")):
            confirmed = at.begin(call(number), withheld=True, session="s-1", caller=who)
            confirmed.decided("confirmed", accepted=False)
            confirmed.answered(500, "json")
            confirmed.part(answer(number))
            confirmed.ended(whole=True)
        (rows,) = shown(at)
    assert [(row[0], row[1], row[3]) for row in rows] == [
        ("request", "client", 1),
        ("response", "server", 1),
        ("request", "client", 3),
        ("response", "server", 3),
    ]


def test_an_exchange_that_was_handed_over_keeps_the_recording_it_is_in(tmp_path):
    with desk(tmp_path, guard=True) as at:
        confirmed = at.begin(CALL, withheld=True, caller="a")
        confirmed.decided("confirmed", accepted=True)
        before = confirmed.key
        confirmed.answered(200, "json", session=at.key("session", "s-new"))
        assert confirmed.key == before == at.key("caller", "a")
        confirmed.part(answer(1))
        confirmed.ended(whole=True)
        at.ask(message(2), answer(2), session="s-new")
        first, second = shown(at)
        assert [row[:4] for row in first] == [
            ("request", "client", "tools/call", 1),
            ("response", "server", "tools/call", 1),
        ]
        assert second == [ping(2), pong(2)]


def test_an_exchange_that_was_not_handed_over_moves_to_the_session_the_server_named(tmp_path):
    with desk(tmp_path, guard=True) as at:
        passed = at.begin(message(1), withheld=True, caller="a")
        passed.decided(None)
        passed.answered(200, "json", session=at.key("session", "s-new"))
        assert passed.key == at.key("session", "s-new")
        passed.part(answer(1))
        passed.ended(whole=True)
        assert shown(at) == [[ping(1), pong(1)]]


# A session's callers outlive its recording


def _fill(at) -> None:
    """Notifications of the server in a session until its recording is full and closed. Only a
    message of a client that fills a file is told again in the next, so this one is not."""
    at.ask(message(0), answer(0), session="s-1", caller="a")
    for _ in range(100):
        at.ask(b"", event(NOTICE), method="GET", form="events", session="s-1", caller="a")
        at.settle()
        if ended(at.files()[-1]):
            return
    raise AssertionError("the recording did not fill")


def _held(at, number, **who):
    at.decide(call(number), "held", answer=HELD, **who)


def test_a_caller_whose_recording_was_full_has_the_next_held_call_in_a_new_one(tmp_path):
    with desk(tmp_path, {"max_file_bytes": 3000}, guard=True) as at:
        _fill(at)
        before = len(at.files())
        _held(at, 100, session="s-1", caller="b")
        _held(at, 101, session="s-1", caller="a")
        _held(at, 102, session="s-1")
        _held(at, 103, session="s-1", caller="a")  # the new recording has the callers of the old
        at.settle()
        assert len(at.files()) == before + 1
        assert decisions(at) == [("request", "client", "held", None)] * 2


def test_a_caller_stays_one_when_the_next_recording_is_closed_too(tmp_path):
    """Held calls never come back from the server, so nothing but the first request of a caller
    makes it one again."""
    with desk(tmp_path, {"max_file_bytes": 3000}, guard=True) as at:
        _fill(at)
        first = len(at.files())
        for number in range(100, 160):
            _held(at, number, session="s-1", caller="a")
            _held(at, number, session="s-1", caller="b")
            at.settle()
        found = decisions(at)
        closed = len(at.files()) - first
        assert closed > 3 and set(found) == {("request", "client", "held", None)}
        # The event that makes a file full is not written, as ever: one for each file.
        assert len(found) >= 60 - closed


def test_a_caller_whose_recording_gave_its_place_has_the_next_held_call_in_a_new_one(tmp_path):
    with desk(tmp_path, recordings=1, guard=True) as at:
        at.ask(message(1), answer(1), gives="s-1", caller="a")
        at.mono.value += 61
        at.ask(message(2), answer(2), gives="s-2")  # takes the place of the first
        at.mono.value += 61
        _held(at, 3, session="s-1", caller="b")  # nobody who has the session
        _held(at, 4, session="s-1", caller="a")
        at.settle()
        assert [ended(events) for events in at.files()] == [True, True, False]
        assert decisions(at) == [("request", "client", "held", None)]


@pytest.mark.parametrize("ending", ["delete", "404"])
def test_a_session_that_ended_is_forgotten(tmp_path, ending):
    with desk(tmp_path, {"max_file_bytes": 3000}, guard=True) as at:
        _fill(at)
        if ending == "delete":
            at.ask(b"", method="DELETE", session="s-1", caller="a")
        else:
            at.ask(message(50), status=404, form=None, session="s-1", caller="a")
        at.settle()
        before = len(at.files())
        _held(at, 100, session="s-1", caller="a")
        at.settle()
        assert len(at.files()) == before
        assert decisions(at) == []


def test_the_callers_of_closed_sessions_are_remembered_for_a_fixed_number_of_sessions(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(http_trail, "LEFT_SESSIONS", 50)
    with desk(tmp_path, recordings=1, guard=True) as at:
        for number in range(60):
            at.ask(message(1), answer(1), gives=f"s-{number}", caller="a")
            at.mono.value += 61
            at.settle()
        assert len(at.trail._left) == 50
        _held(at, 5, session="s-0", caller="a")  # the oldest are gone
        _held(at, 6, session="s-58", caller="a")
        at.settle()
        assert decisions(at) == [("request", "client", "held", None)]


# What is said, and what is not written


@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_the_word_of_a_call_is_on_the_call_and_the_answer_of_the_layer_follows(tmp_path, word):
    with desk(tmp_path, guard=True) as at:
        at.decide(call(1), word, accepted=True, answer=HELD, **OPEN)
        assert decisions(at) == [("request", "client", word, None)]
        (events,) = at.files()
    assert [(row[0], row[1]) for row in told(events)] == [
        ("request", "client"),
        ("response", "proxy"),
    ]


@pytest.mark.parametrize("cause", [*record.GUARD_CAUSES, None])
def test_a_refusal_has_its_cause_and_the_answer_of_the_layer_follows(tmp_path, cause):
    with desk(tmp_path, guard=True) as at:
        at.decide(call(1), "refused", cause, accepted=True, answer=HELD, **OPEN)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert told(events) == [
        ("request", "client", "refused", cause),
        ("response", "proxy", None, None),
    ]
    assert ("cause" in events[-3]) == (cause is not None)


def test_an_answer_that_answers_no_request_is_not_recorded(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.decide(call(1), "refused", "unreadable", accepted=True, answer=NO_ID, **OPEN)
        assert decisions(at) == [("request", "client", "refused", "unreadable")]
        (events,) = at.files()
    assert len(told(events)) == 1 and b"zq-no-id" not in json.dumps(events).encode()


def test_the_text_of_the_answer_of_the_layer_is_not_in_the_file(tmp_path):
    keep = record.Allowlist.parse(["*:result.content", "*:result.text"])
    with desk(tmp_path, {"allowlist": keep}, guard=True) as at:
        at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)
        at.settle()
        at.trail.close()
    assert b"zq-proposal" not in b"".join(p.read_bytes() for p in (tmp_path / "sessions").iterdir())


def test_without_a_guard_the_recording_has_no_word_of_it(tmp_path):
    with desk(tmp_path) as at:
        at.ask(call(1), answer(1), **OPEN)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert "guard" not in events[0]
    assert all(e["kind"] != "guard" and "guard" not in e and "cause" not in e for e in events)


def test_with_a_guard_the_recording_says_so_and_names_the_guarded_tools(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert events[0]["guard"] is True and events[0]["transport"] == "http"
    assert events[1]["kind"] == "guard" and events[1]["tools"] == ["delete_ticket", "post_ticket"]


def test_an_exchange_that_was_not_decided_is_recorded_as_without_a_guard_when_passed(tmp_path):
    with desk(tmp_path, guard=True) as at:
        passed = at.begin(call(1), withheld=True, **OPEN)
        passed.decided(None)
        passed.answered(200, "json")
        passed.part(answer(1))
        passed.ended(whole=True)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert told(events) == [("request", "client", None, None), ("response", "server", None, None)]


# What a lost job says


def test_a_request_that_the_queue_did_not_take_is_told_as_lost_and_has_no_call_without_its_word(
    tmp_path,
):
    with desk(tmp_path, guard=True) as at:
        taken = at.trail.submit
        at.trail.submit = lambda job, always: job[0] != "request" and taken(job, always)
        at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)
        at.decide(call(2), "refused", "used", accepted=True, answer=HELD, **OPEN)
        at.trail.submit = taken
        at.ask(message(3), answer(3), **OPEN)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert not [e for e in events if e["kind"] == "request" and e.get("method") == "tools/call"]
    # What the queue lost of the client is told with the words of the guard, each for itself.
    assert sorted(
        (e["from"], e.get("guard"), e.get("cause")) for e in events if e["kind"] == "other"
    ) == [("client", "held", None), ("client", "refused", "used"), ("server", None, None)]


def test_an_answer_that_the_queue_did_not_take_is_told_as_lost_after_its_call(tmp_path):
    with desk(tmp_path, guard=True) as at:
        taken = at.trail.submit
        at.trail.submit = lambda job, always: job[0] != "own" and taken(job, always)
        at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)
        at.trail.submit = taken
        at.ask(message(3), answer(3), **OPEN)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert [(row[0], row[1], row[2]) for row in told(events)][:2] == [
        ("request", "client", "held"),
        ("other", "server", None),
    ]


def test_a_recorder_that_raises_costs_the_trail_nothing_it_cannot_bear(tmp_path, monkeypatch):
    def boom(*args, **options):
        raise RuntimeError("zq-boom")

    monkeypatch.setattr(Recorder, "message", boom)
    with desk(tmp_path, guard=True) as at:
        at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)
        at.decide(call(2), "confirmed", accepted=True, **OPEN)
        at.settle()
        assert at.trail.failures >= 2


def test_the_docstring_says_what_is_recorded_of_the_guard_and_the_one_exception():
    from vetlayer.proxy import http_guard

    text = " ".join(http_trail.__doc__.split())
    assert "A decision and its call go in one job" in text
    assert "One exception: a call that the guard confirmed is handed over before it goes" in text
    assert "A session that ends, with a DELETE or a 404, is forgotten." in text
    assert "nor is there a mark that it was asked" in text
    assert "A known caller that names another session is not accepted by that." in " ".join(
        http_guard.__doc__.split()
    )
