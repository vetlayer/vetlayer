"""The edges of what the guard decided in the recordings beside the HTTP proxy, found when the first
version was attacked: a confirmed call that ran and is in no file, a caller pushed out of a
session, a decision that waits while its session ends, the event that fills a file, an answer
whose request the queue did not take, and what is remembered without a guard. The trail alone,
handed what the relay hands it."""

import json
import threading
from contextlib import contextmanager

import pytest
from http_trail_support import Sync, answer, desk, message, told

HELD = json.dumps(
    {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "zq-proposal"}]}}
).encode()
OPEN = {"session": "s-1", "caller": "a"}


def call(number: int = 1) -> bytes:
    return message(number, "tools/call", name="delete_ticket", arguments={"ticket_id": 7})


def ended(events: list[dict]) -> bool:
    return events[-1]["kind"] == "session_end"


def rows(events: list[dict]) -> list[tuple]:
    """Who sent what and what the guard said of it, without the names of the guarded tools."""
    return told(events)


@contextmanager
def held_back(at):
    """The worker waits until the test lets it go."""
    gate = threading.Event()
    real = at.trail._do

    def slow(*job):
        gate.wait(20)
        real(*job)

    at.trail._do = slow
    try:
        yield gate
    finally:
        gate.set()


# F1: a confirmed call that ran, of a caller the recording does not know


def _confirmed(at, number: int = 2, **who):
    exchange = at.begin(call(number), withheld=True, **who)
    exchange.decided("confirmed", accepted=False)
    return exchange


def _answered(exchange, number: int = 2, status: int = 200) -> None:
    exchange.answered(status, "json")
    exchange.part(answer(number))
    exchange.ended(whole=True)


def test_a_confirmed_call_that_ran_is_recorded_when_the_worker_saw_it_before_the_answer(tmp_path):
    with desk(tmp_path, guard=True) as at:
        exchange = _confirmed(at, session="s-2", caller="a")
        at.settle()
        assert at.files() == []
        _answered(exchange)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert rows(events) == [
        ("request", "client", "confirmed", None),
        ("response", "server", None, None),
    ]


def test_a_confirmed_call_that_ran_is_recorded_when_the_answer_came_before_the_worker(tmp_path):
    with desk(tmp_path, guard=True) as at, held_back(at) as gate:
        exchange = _confirmed(at, session="s-2", caller="a")
        _answered(exchange)
        gate.set()
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert rows(events) == [
        ("request", "client", "confirmed", None),
        ("response", "server", None, None),
    ]


@pytest.mark.parametrize("status", [401, 403, 404, 500, 503, None])
def test_a_confirmed_call_that_the_server_did_not_accept_is_in_no_file_and_holds_no_memory(
    tmp_path, status
):
    with desk(tmp_path, guard=True) as at:
        exchange = _confirmed(at, session="s-2", caller="a")
        at.settle()
        if status is None:
            exchange.ended(whole=False)
        else:
            _answered(exchange, status=status)
        at.settle()
        assert at.trail._held == 0
        assert at.said_nothing()


def test_the_body_that_waits_for_the_answer_counts_in_what_the_trail_holds(tmp_path):
    with desk(tmp_path, guard=True) as at:
        exchange = _confirmed(at, session="s-2", caller="a")
        at.settle()
        assert at.trail._held == len(call(2))
        _answered(exchange)
        at.settle()
        assert at.trail._held == 0


def test_a_confirmed_call_that_does_not_fit_in_what_is_held_is_told_as_lost_when_it_ran(tmp_path):
    with desk(tmp_path, held=len(call(2)) - 1, guard=True) as at:
        exchange = _confirmed(at, session="s-2", caller="a")
        at.settle()
        assert at.trail._held == 0
        _answered(exchange)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert [(e["kind"], e.get("from"), e.get("reason")) for e in events[2:-1]] == [
        ("other", "client", "lost"),
        ("response", "server", None),
    ]


def test_a_call_that_was_held_is_not_kept_for_an_answer(tmp_path):
    with desk(tmp_path, guard=True) as at:
        exchange = at.begin(call(2), withheld=True, session="s-2", caller="a")
        exchange.decided("held", accepted=False)
        exchange.replied(HELD)
        at.settle()
        assert at.trail._held == 0
        exchange.ended(whole=True)
        assert at.said_nothing()


# F1b: the last callers of a session, not the first


def test_a_session_has_its_last_callers_and_a_caller_who_was_pushed_out_comes_back(tmp_path):
    with desk(tmp_path, callers=3, guard=True) as at:
        for number, who in enumerate("abcd", 1):
            at.ask(message(number), answer(number), session="s-1", caller=who)
        at.decide(call(10), "held", answer=HELD, session="s-1", caller="d")
        at.decide(call(11), "held", answer=HELD, session="s-1", caller="a")  # pushed out
        at.ask(message(12), answer(12), session="s-1", caller="a")  # the server accepts it
        at.decide(call(13), "held", answer=HELD, session="s-1", caller="a")
        at.settle()
        at.trail.close()
        (events,) = at.files()
    found = [(e["id"], e.get("guard")) for e in events if e["kind"] == "request"]
    assert found == [
        (1, None),
        (2, None),
        (3, None),
        (4, None),
        (10, "held"),
        (12, None),
        (13, "held"),
    ]


def test_a_caller_who_asks_again_is_the_last_of_the_session(tmp_path):
    with desk(tmp_path, callers=3, guard=True) as at:
        for number, who in enumerate("abca", 1):
            at.ask(message(number), answer(number), session="s-1", caller=who)
        at.ask(message(5), answer(5), session="s-1", caller="d")  # pushes b out, not a
        at.decide(call(10), "held", answer=HELD, session="s-1", caller="a")
        at.decide(call(11), "held", answer=HELD, session="s-1", caller="b")
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert [e["id"] for e in events if e.get("guard") == "held"] == [10]


def test_the_callers_that_are_remembered_of_a_closed_session_are_the_last_ones(tmp_path):
    with desk(tmp_path, callers=3, recordings=1, guard=True) as at:
        for number, who in enumerate("abcd", 1):
            at.ask(message(number), answer(number), session="s-1", caller=who)
        at.mono.value += 61
        at.ask(message(9), answer(9), gives="s-2", caller="z")  # takes the place of the first
        at.settle()
        assert len(at.trail._left[at.key("session", "s-1")]) == 3
        at.mono.value += 61
        at.decide(call(10), "held", answer=HELD, session="s-1", caller="a")  # is out
        at.decide(call(11), "held", answer=HELD, session="s-1", caller="d")
        at.settle()
        assert [e["id"] for events in at.files() for e in events if e.get("guard") == "held"] == [
            11
        ]


# F2: a session that ends while a decision waits


def test_a_request_counts_from_its_decision_so_a_session_that_ended_meanwhile_is_not_its(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        waiting = at.begin(call(2), withheld=True, **OPEN)  # the guard is still deciding
        at.ask(b"", method="DELETE", **OPEN)  # the session ends
        at.settle()
        waiting.decided("confirmed", accepted=True)  # and the call goes on, and runs
        _answered(waiting)
        at.settle()
        at.trail.close()
        first, second = at.files()
    assert ended(first)
    assert rows(second) == [
        ("request", "client", "confirmed", None),
        ("response", "server", None, None),
    ]


def test_a_request_that_began_before_the_end_of_its_session_and_was_not_decided_stays_out(tmp_path):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(1), answer(1), **OPEN)
        running = at.begin(message(2), **OPEN)
        at.ask(b"", method="DELETE", **OPEN)
        at.settle()
        running.answered(200, "json")
        running.part(answer(2))
        running.ended(whole=True)
        at.settle()
        at.trail.close()
        (events,) = at.files()
    assert [e["id"] for e in events if e["kind"] == "request"] == [1]


# F3: the event that fills a file

CAPS = range(1500, 4400, 12)  # the cap of a file, so that it turns at each event in turn


def _turn(at, then) -> None:
    for number in range(4):
        at.ask(message(100 + number), answer(100 + number), **OPEN)
    then(at)
    at.ask(message(9), answer(9), **OPEN)
    at.ask(message(8), answer(8), **OPEN)


def _the_one(at, number: int = 1):
    return at.begin(call(number), withheld=True, **OPEN)


def _held(at) -> None:
    at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)


def _refused(at) -> None:
    at.decide(call(1), "refused", "used", accepted=True, answer=HELD, **OPEN)


def _confirmed_and_ran(at) -> None:
    exchange = _the_one(at)
    exchange.decided("confirmed", accepted=True)
    _answered(exchange, 1)


def _plain(at) -> None:
    at.ask(call(1), answer(1), **OPEN)


WORDS = {
    "held": (_held, True),
    "refused": (_refused, True),
    "confirmed": (_confirmed_and_ran, True),
    "plain": (_plain, False),
}


def sweep(tmp_path, monkeypatch, word: str, then=None):
    """The recordings of one script, for each cap of a file: the file turns at each event of it
    for some cap. The worker is the caller and the files are in memory, so it takes a moment."""
    act, guard = WORDS[word]
    for cap in CAPS:
        at = Sync(tmp_path, monkeypatch, guard=guard, options={"max_file_bytes": cap})
        _turn(at, then or act)
        yield cap, at.close()


def fillers(tmp_path, monkeypatch, word: str, then=None) -> set[tuple]:
    """The events of the script that fill a file for some cap, found by comparing each run with
    one that has room for all."""
    act, guard = WORDS[word]
    whole = Sync(tmp_path, monkeypatch, guard=guard, options={"max_file_bytes": 2**20})
    _turn(whole, then or act)
    every = events_of(whole.close())
    found = set()
    for _cap, files in sweep(tmp_path, monkeypatch, word, then):
        if len(files) > 1:
            first = every[len(events_of(files[:1]))]
            found.add((first["kind"], first["from"], first["id"]))
    return found


def events_of(files: list[list[dict]]) -> list[dict]:
    return [e for events in files for e in events if e["kind"] in ("request", "response")]


@pytest.mark.parametrize("word", WORDS)
def test_each_event_is_in_one_file_whatever_event_fills_the_file(tmp_path, monkeypatch, word):
    turned = 0
    for cap, files in sweep(tmp_path, monkeypatch, word):
        every = [(e["kind"], e["from"], e["id"]) for e in events_of(files)]
        assert len(every) == len(set(every)), (cap, every)
        # A single message of the client is somewhere, and its answer is with it, or lost.
        assert ("request", "client", 1) in every, (cap, every)
        for events in files:
            places = {
                (e["kind"], e["id"]): e for e in events if e["kind"] in ("request", "response")
            }
            if ("response", 1) in places:
                assert ("request", 1) in places, (cap, files)
                assert not places[("response", 1)].get("unpaired"), cap
        turned += len(files) > 1
    assert 0 < turned < len(CAPS)


@pytest.mark.parametrize("word", WORDS)
def test_the_sweep_makes_each_event_of_the_call_the_one_that_fills_a_file(
    tmp_path, monkeypatch, word
):
    """So that a change of sizes cannot make the other tests of the sweep empty."""
    found = fillers(tmp_path, monkeypatch, word)
    assert ("request", "client", 1) in found
    assert any(kind == "response" and number == 1 for kind, _, number in found), found
    assert ("request", "client", 9) in found


@pytest.mark.parametrize("word", WORDS)
def test_a_call_that_fills_a_file_is_the_first_of_the_next_with_its_answer(
    tmp_path, monkeypatch, word
):
    found = 0
    for _cap, files in sweep(tmp_path, monkeypatch, word):
        if len(files) < 2:
            continue
        before, after = events_of(files[:1]), events_of(files[1:])
        # The call itself did not fit: the first file ends with the answer to a ping.
        if (after[0]["kind"], after[0]["id"]) == ("request", 1) and before[-1][
            "kind"
        ] == "response":
            assert not any(e["id"] == 1 for e in before)
            assert [(e["kind"], e["id"]) for e in after][:2] == [("request", 1), ("response", 1)]
            assert not after[1].get("unpaired")
            found += 1
    assert found


def test_a_call_that_does_not_fit_in_an_empty_file_either_is_lost_and_is_in_no_second_file(
    tmp_path,
):
    """A cap so small that a new file has room for little: the call is told once, and then lost."""
    for cap in range(700, 1300, 8):
        with desk(tmp_path / str(cap), {"max_file_bytes": cap}, guard=True) as at:
            at.ask(message(5), answer(5), **OPEN)
            at.decide(call(1), "held", accepted=True, answer=HELD, **OPEN)
            at.ask(message(6), answer(6), **OPEN)
            at.settle()
            at.trail.close()
            files = at.files()
        every = [(e["kind"], e["from"], e["id"]) for e in events_of(files)]
        assert len(every) == len(set(every)), (cap, every)


def test_a_batch_that_fills_a_file_is_not_told_again(tmp_path, monkeypatch):
    batch = json.dumps([json.loads(message(1 + n)) for n in range(3)]).encode()
    for cap, files in sweep(tmp_path, monkeypatch, "plain", then=lambda at: at.ask(batch, **OPEN)):
        every = [
            (e["kind"], e["id"])
            for e in events_of(files)
            if e["kind"] == "request" and e["id"] in (1, 2, 3)
        ]
        assert len(every) == len(set(every)), (cap, every)


def test_an_answer_of_the_server_that_fills_a_file_stays_lost(tmp_path, monkeypatch):
    for cap, files in sweep(
        tmp_path, monkeypatch, "plain", then=lambda at: at.ask(message(1), answer(1), **OPEN)
    ):
        every = [(e["kind"], e["from"], e["id"]) for e in events_of(files)]
        assert len(every) == len(set(every)), (cap, every)


# F5: an answer without its request, after a queue that did not take the request


def _not_the_request(at):
    taken = at.trail.submit
    at.trail.submit = lambda job, always: job[0] != "request" and taken(job, always)
    return taken


def _lost_request(at, act) -> list[dict]:
    taken = _not_the_request(at)
    act(at)
    at.trail.submit = taken
    at.ask(message(3), answer(3), **OPEN)
    at.settle()
    at.trail.close()
    (events,) = at.files()
    return events


def _confirmed_by_the_server(at) -> None:
    exchange = _the_one(at)
    exchange.decided("confirmed", accepted=True)
    _answered(exchange, 1)


@pytest.mark.parametrize(
    "act",
    [_held, _refused, _confirmed_by_the_server],
    ids=["held", "refused", "confirmed"],
)
def test_nothing_of_the_answer_is_recorded_when_the_queue_did_not_take_the_request(tmp_path, act):
    with desk(tmp_path, guard=True) as at:
        at.ask(message(2), answer(2), **OPEN)
        events = _lost_request(at, act)
    assert not [e for e in events if e["kind"] == "response" and e["id"] == 1]
    assert [e["from"] for e in events if e["kind"] == "other"] == ["client", "server"]


# F7: what is remembered without a guard


def _give_up_the_place(at, **who) -> int:
    """A recording of a session is closed to make room for another; how many files there are."""
    at.ask(message(1), answer(1), **who)
    at.mono.value += 61
    at.ask(message(2), answer(2), gives="s-2", caller="z")  # takes the place of the first
    at.mono.value += 61
    at.settle()
    return len(at.files())


def test_without_a_guard_a_request_the_server_did_not_accept_opens_nothing_after_a_full_file(
    tmp_path,
):
    with desk(tmp_path, recordings=1) as at:
        before = _give_up_the_place(at, session="s-1", caller="a")
        at.ask(message(200), status=500, form=None, session="s-1", caller="a")
        at.settle()
        assert len(at.files()) == before
        assert not at.trail._left


@pytest.mark.parametrize("status", [200, 500, 404, 302])
def test_with_a_guard_a_caller_who_was_remembered_opens_a_recording_whatever_the_server_says(
    tmp_path, status
):
    with desk(tmp_path, recordings=1, guard=True) as at:
        before = _give_up_the_place(at, session="s-1", caller="a")
        at.ask(message(200), status=status, form=None, session="s-1", caller="a")
        at.settle()
        assert len(at.files()) == before + 1


def test_with_a_guard_a_caller_who_was_remembered_opens_nothing_for_a_401_or_a_403(tmp_path):
    with desk(tmp_path, recordings=1, guard=True) as at:
        before = _give_up_the_place(at, session="s-1", caller="a")
        for status in (401, 403):
            at.ask(message(200), status=status, form=None, session="s-1", caller="a")
        at.settle()
        assert len(at.files()) == before


def test_what_is_closed_for_a_caller_without_a_session_leaves_no_caller_behind(tmp_path):
    """A recording that is no session's has no callers to remember."""
    with desk(tmp_path, recordings=1, guard=True) as at:
        before = _give_up_the_place(at, caller="a")
        assert not at.trail._left
        at.ask(message(200), status=500, form=None, caller="a")
        at.settle()
        assert len(at.files()) == before


# The text


def test_the_docstrings_say_what_the_fixes_made_true():
    from vetlayer import report
    from vetlayer.proxy import http_trail

    text = " ".join(http_trail.__doc__.split())
    for sentence in (
        "With a guard they are the last 16",
        "whatever the server answers it, but for a 401 or a 403",
        "by its session id alone can still have calls held after the session has ended",
        "is kept by the worker, with its moment, until the server accepts it with a 2xx",
        "A single message of a client that filled a file is told again, once",
        "An answer of the server that does not fit stays lost, and so does a batch",
        "when the queue did not take the request: nothing of its answer is told",
        "a token or a state that a client puts in another place is text like the rest",
        "those that it held, confirmed or refused stand in the order of the decisions",
    ):
        assert sentence in text, sentence
    assert "whatever the allowlist names" not in text
    said = " ".join(report.__doc__.split())
    assert "Over HTTP a session can have more: each confirmed call whose connection" in said
    assert "held in one session and confirmed in another" in said
