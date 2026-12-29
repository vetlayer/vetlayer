"""Through the real stdio proxy: with the guard on, the closing `session_end` event ends with
`guard_passed_on`, the number of `tools/call` lines the guard passed on in the session; with the
guard off the event is what it always was.

The count is the guard's own: an unguarded call forwarded and a confirmed call rewritten each
count once, a held or a refused call does not. Taking the count never stops the recording: when
the guard cannot give it, the event is written without it.
"""

import json

from guard_proxy_support import Session, call, config, line, recorded, stub_line
from test_proxy_guard_queue import relay  # noqa: F401  (a fixture)

from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts

ARGS = {"ticket_id": 7}
FIELDS = ["t", "session", "seq", "kind", "reason", "requests", "responses", "dropped"]
FIELDS += ["pairing_stopped", "lost", "guard_unsaid"]


def session_end(session: Session) -> dict:
    events = recorded(session)
    assert [event["kind"] for event in events].count("session_end") == 1
    assert events[-1]["kind"] == "session_end"
    return events[-1]


def unguarded(session: Session, request_id: int) -> None:
    data = line(call("list_tickets", {"status": "open"}, request_id))
    session.passes(data, stub_line(request_id, "tools/call"))


def confirmed(session: Session, request_id: int) -> None:
    token = session.held(line(call("delete_ticket", ARGS, request_id)), request_id)
    confirming = line(call("delete_ticket", {**ARGS, "confirm_token": token}, request_id + 1))
    session.passes_rewritten(
        confirming,
        line(call("delete_ticket", ARGS, request_id + 1)),
        stub_line(request_id + 1, "tools/call"),
    )


# Failure paths first.


def test_the_close_is_written_while_another_thread_holds_deciding(relay):  # noqa: F811
    relay.deciding.acquire()
    try:
        relay.worker.start()
        relay.finish.set()
        relay.worker.join(5.0)
        assert not relay.worker.is_alive(), "the close waited for `deciding`"
        assert relay.recorder.calls[-1] == ("close", "close")
        assert relay.recorder.guard_passed_on == 0
    finally:
        relay.deciding.release()


def test_the_count_is_read_at_the_close_with_deciding_free(tmp_path, monkeypatch):
    relays, seen = [], []
    real_init = stdio._GuardedRelay.__init__
    real_count = Guard.forwarded_calls.fget

    def init(made, *args, **options):
        real_init(made, *args, **options)
        relays.append(made)

    def count(guard):
        seen.append(relays[-1].deciding.locked())
        return real_count(guard)

    monkeypatch.setattr(stdio._GuardedRelay, "__init__", init)
    monkeypatch.setattr(Guard, "forwarded_calls", property(count))
    with Session(tmp_path, config()) as session:
        unguarded(session, 1)
        outcome = session.finish()
    assert outcome.code == 0 and outcome.failures == 0
    assert session_end(session)["guard_passed_on"] == 1
    assert seen == [False]


def test_a_guard_that_cannot_give_its_count_leaves_the_field_out_and_the_session_whole(
    tmp_path, monkeypatch
):
    def broken(self):
        raise RuntimeError("no count")

    monkeypatch.setattr(Guard, "forwarded_calls", property(broken))
    with Session(tmp_path, config()) as session:
        unguarded(session, 1)
        session.works(2)
        outcome = session.finish()
    assert outcome.code == 0 and outcome.failures == 0
    end = session_end(session)
    assert list(end) == FIELDS
    assert end["reason"] == "close" and end["dropped"] == 0


def test_a_count_that_is_not_a_count_is_not_written_and_is_counted_as_dropped(
    tmp_path, monkeypatch
):
    for place, value in enumerate(["3", -1, True, 2.0, 2**53]):
        monkeypatch.setattr(Guard, "forwarded_calls", property(lambda self, value=value: value))
        (tmp_path / str(place)).mkdir()
        with Session(tmp_path / str(place), config()) as session:
            session.works(1)
            outcome = session.finish()
        assert outcome.code == 0 and outcome.failures == 0
        end = session_end(session)
        assert list(end) == FIELDS, value
        assert end["dropped"] == 1, value


def test_with_the_guard_off_the_closing_event_has_no_count(tmp_path):
    with Session(tmp_path, None) as session:
        unguarded(session, 1)
        session.passes(
            line(call("delete_ticket", ARGS, 2)), stub_line(2, "tools/call")
        )  # no guard: passed on as it came
        session.works(3)
        session.finish()
    end = session_end(session)
    assert list(end) == FIELDS[:-1]  # nor any other field of the guard
    assert "guard_passed_on" not in json.dumps(recorded(session))


# The count.


def test_a_session_with_no_call_ends_with_a_count_of_zero(tmp_path):
    with Session(tmp_path, config()) as session:
        session.works(1)
        session.finish()
    end = session_end(session)
    assert list(end) == [*FIELDS, "guard_passed_on"]
    assert end["guard_passed_on"] == 0


def test_the_count_is_of_the_calls_the_guard_passed_on_and_not_of_the_held_or_refused(tmp_path):
    with Session(tmp_path, config()) as session:
        unguarded(session, 1)
        unguarded(session, 2)
        confirmed(session, 3)
        session.held(line(call("delete_ticket", {"ticket_id": 8}, 5)), 5)
        session.refused(
            line(call("delete_ticket", {**ARGS, "confirm_token": "x" * 30}, 6)), 6, "unknown_token"
        )
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=2, confirmed=1, refused=1)
    end = session_end(session)
    assert list(end) == [*FIELDS, "guard_passed_on"]
    assert end["guard_passed_on"] == 3
    assert end["dropped"] == 0
