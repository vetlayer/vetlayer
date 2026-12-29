"""What the second attack found of the guard's decisions in the recordings beside the HTTP proxy:
a budget that runs out in the second write, a call that fills a file and ends its session, a
confirmed call that is kept and woken late, what kept calls may hold, and who is added when. The
trail alone, with its worker done in the calling thread so that each test says which job comes
before which."""

import json

import pytest
from http_trail_support import NOTICE, Sync, answer, event, failure, message, told

from vetlayer.proxy.http_trail import TrailLimits
from vetlayer.record import Recorder

HELD = json.dumps(
    {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "zq-proposal"}]}}
).encode()
OPEN = {"session": "s-1", "caller": "a"}


def call(number: int = 1, **arguments) -> bytes:
    arguments = {"ticket_id": 7, **arguments}
    return message(number, "tools/call", name="delete_ticket", arguments=arguments)


@pytest.fixture
def sync(tmp_path, monkeypatch):
    def make(guard: bool = True, **limits) -> Sync:
        return Sync(tmp_path, monkeypatch, guard=guard, **limits)

    return make


def about_to_fill(at, session: str = "s-1") -> None:
    """The recording of the session is full for the next event."""
    group = at.trail._groups[at.key("session", session)]
    group.recorder._max_file_bytes = group.recorder.written + 520


def kept(at, number: int = 2, **who):
    """A confirmed call that has no place in any recording yet."""
    exchange = at.begin(call(number), withheld=True, **who)
    exchange.decided("confirmed", accepted=False)
    return exchange


def requests(files: list[list[dict]]) -> list[tuple]:
    return [(e["id"], e.get("guard")) for events in files for e in events if e["kind"] == "request"]


# 1: the budget runs out in the second write


def _budget_run(monkeypatch, tmp_path, cap: int, budget: int):
    at = Sync(tmp_path, monkeypatch, options={"max_file_bytes": cap, "max_total_bytes": budget})
    at.trail.guarded("confirm_token", [f"delete_ticket_{n:03d}" for n in range(70)])
    for number in range(3):
        at.ask(message(100 + number), answer(100 + number), **OPEN)
    for number in (1, 2, 3):
        at.decide(call(number), "held", accepted=True, answer=HELD, **OPEN)
    stop = at.trail._stop
    files = at.close()
    absent = [n for n in (1, 2, 3) if n not in {i for i, _ in requests(files)}]
    return at, stop, absent


def test_a_request_that_the_budget_refuses_in_the_second_write_is_missed(tmp_path, monkeypatch):
    """And nobody is told that recording started again."""
    seen = 0
    for cap in range(3300, 4300, 100):
        for budget in range(5000, 9000, 100):
            at, stop, absent = _budget_run(monkeypatch, tmp_path, cap, budget)
            if absent:
                assert stop is not None and stop.missed >= len(absent), (cap, budget, absent)
                assert "recording_on" not in at.told[at.told.index("budget_spent") :], (cap, budget)
                seen += 1
    assert seen


def _tail(at) -> list:
    return at.told


def test_a_call_that_fills_a_file_is_lost_when_the_second_file_cannot_take_it_either(
    tmp_path, monkeypatch
):
    """Whatever a recorder says of the second write, the call and its answer are in no file, and
    the first is `lost` to the report."""
    for what in ("full", "failed", "no_room"):
        at = Sync(tmp_path / what, monkeypatch)
        at.ask(message(100), answer(100), **OPEN)
        about_to_fill(at)
        real = Recorder.message
        first = at.made[0]

        done = []

        def second(self, *args, what=what, real=real, first=first, done=done, **options):
            if self is not first and not done:
                done.append(self)  # the second write of the call, and no other
                setattr(self, "_" + {"full": "truncated"}.get(what, what), True)
                self._dropped += 1
                return
            return real(self, *args, **options)

        monkeypatch.setattr(Recorder, "message", second)
        at.ask(message(1), answer(1), **OPEN)
        monkeypatch.setattr(Recorder, "message", real)
        files = at.close()
        every = [(e["kind"], e["id"]) for events in files for e in events if "id" in e]
        assert ("request", 1) not in every and ("response", 1) not in every, what
        assert "recording_on" not in at.told, what


def test_a_call_that_fills_a_file_is_lost_when_no_second_recording_opens(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    at.ask(message(100), answer(100), **OPEN)
    about_to_fill(at)
    real = at.trail._open
    at.trail._open = lambda key: None
    at.ask(message(1), answer(1), **OPEN)
    at.trail._open = real
    files = at.close()
    assert [(e["kind"], e["id"]) for events in files for e in events if "id" in e] == [
        ("request", 100),
        ("response", 100),
    ]


# 2: a request that fills the file, and is answered with a 404 or a 500


@pytest.mark.parametrize("guard", [True, False])
def test_a_request_that_fills_the_file_and_gets_a_404_ends_the_session_in_the_next_recording(
    tmp_path, monkeypatch, guard
):
    at = Sync(tmp_path, monkeypatch, guard=guard)
    at.ask(message(100), answer(100), **OPEN)
    about_to_fill(at)
    at.ask(message(1), status=404, form=None, **OPEN)
    assert not at.trail._groups and not at.trail._left
    files = at.close()
    assert [e["kind"] for e in files[1]][-1] == "session_end"
    assert (1, None) in requests(files[1:])


@pytest.mark.parametrize("guard", [True, False])
def test_a_request_that_fills_the_file_and_gets_a_500_goes_on_with_the_callers_of_its_session(
    tmp_path, monkeypatch, guard
):
    at = Sync(tmp_path, monkeypatch, guard=guard)
    at.ask(message(100), answer(100), **OPEN)
    about_to_fill(at)
    at.ask(message(1), status=500, form=None, **OPEN)
    (group,) = at.trail._groups.values()
    assert group.callers == {at.key("caller", "a"): None}


# 3: a confirmed call that ran, and its session ended


def _after_the_end_of_the_session(at):
    at.ask(message(1), answer(1), session="s-2", caller="z")
    waiting = kept(at, 2, session="s-2", caller="a")
    at.ask(b"", method="DELETE", session="s-2", caller="z")
    return waiting


@pytest.mark.parametrize(
    "how",
    ["part", "nothing", "other type", "break"],
)
def test_a_kept_call_is_recorded_at_the_status_line_whatever_comes_after_it(
    tmp_path, monkeypatch, how
):
    at = Sync(tmp_path, monkeypatch)
    waiting = kept(at, session="s-2", caller="a")
    assert at.made == []
    waiting.answered(200, None if how in ("nothing", "other type") else "json")
    assert requests(at.files()) == [(2, "confirmed")]  # before anything else is said
    if how == "part":
        waiting.part(answer(2))
    waiting.ended(whole=how != "break")
    files = at.close()
    assert requests(files) == [(2, "confirmed")]


@pytest.mark.parametrize("form", ["json", "events", None])
def test_a_kept_call_whose_session_ended_meanwhile_is_recorded_for_its_own_exchange(
    tmp_path, monkeypatch, form
):
    at = Sync(tmp_path, monkeypatch)
    waiting = _after_the_end_of_the_session(at)
    waiting.answered(200, form)
    if form == "events":
        waiting.part(event(answer(2)))
    elif form == "json":
        waiting.part(answer(2))
    assert not at.trail._left
    waiting.ended(whole=form is not None)
    assert not at.trail._groups and not at.trail._left
    files = at.close()
    assert requests(files) == [(1, None), (2, "confirmed")]
    assert files[1][-1]["kind"] == "session_end"


def test_a_kept_call_stands_at_the_moment_it_came_and_not_at_that_of_its_answer(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    waiting = kept(at, session="s-2", caller="a")
    for _ in range(5):
        at.clock()
    waiting.answered(200, "json")
    waiting.part(answer(2))
    waiting.ended(whole=True)
    (events,) = at.close()
    request, response = [e for e in events if e["kind"] in ("request", "response")]
    assert response["t"] > request["t"] and request["t"] < events[-1]["t"]
    assert told(events)[0][0] == "request"


# 4: kept calls take at most half of what is held


def test_kept_calls_take_at_most_half_of_what_may_be_held_and_the_answers_of_others_have_the_rest(
    tmp_path, monkeypatch
):
    size = len(call(1, pad="x" * 40))
    at = Sync(tmp_path, monkeypatch, held=size * 10)
    at.ask(message(1), answer(1), session="s-9", caller="other")
    waiting = [_kept_big(at, number, session="s-2", caller="a") for number in range(2, 10)]
    assert at.trail._held <= size * 5
    stream = at.begin(message(20), session="s-9", caller="other")
    stream.answered(200, "events")
    unfinished = b"data: " + answer(20)[: size * 4]
    stream.part(unfinished)
    stream.part(answer(20)[size * 4 :] + b"\n\n")
    stream.ended(whole=True)
    for exchange in waiting:
        exchange.answered(200, "json")
        exchange.ended(whole=True)
    files = at.close()
    other = [e for e in files[0] if e["kind"] == "response" and e["id"] == 20]
    assert len(other) == 1
    losses = [e for events in files[1:] for e in events if e.get("reason") == "lost"]
    assert len(losses) >= 1


def _kept_big(at, number, **who):
    exchange = at.begin(call(number, pad="x" * 40), withheld=True, **who)
    exchange.decided("confirmed", accepted=False)
    at.settle()
    return exchange


# 5: a part the queue refused while the call is kept


def test_a_part_that_the_queue_refused_while_the_call_is_kept_is_told_as_lost_with_the_call(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    waiting = kept(at, session="s-2", caller="a")
    at.refuse = {"accepted", "part"}
    waiting.answered(200, "json")
    waiting.part(answer(2))
    at.refuse = set()
    waiting.ended(whole=False)
    at.ask(message(3), answer(3), session="s-2", caller="a")
    (events,) = at.close()
    assert [
        (e["kind"], e.get("from"), e.get("reason")) for e in events if e["kind"] == "other"
    ] == [("other", "server", "lost")]
    assert (2, "confirmed") in requests([events])


# 6: a caller is added once for each exchange


def test_an_old_stream_does_not_push_out_a_caller_that_the_server_accepted_later(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, callers=3)
    stream = at.begin(method="GET", session="s-1", caller="a")
    stream.answered(200, "events")
    stream.part(event(NOTICE))
    for who in "bcd":
        at.ask(message(5), answer(5), session="s-1", caller=who)
    stream.part(event(NOTICE))  # says something again
    (group,) = at.trail._groups.values()
    assert list(group.callers) == [at.key("caller", who) for who in "bcd"]
    stream.ended(whole=False)
    assert list(group.callers) == [at.key("caller", who) for who in "bcd"]


# 7: a kept call that the server refuses with a 401 or a 403 counts as refused


@pytest.mark.parametrize("status", [401, 403])
def test_a_kept_call_that_the_server_refuses_is_in_no_file_and_counts_as_a_refused_request(
    tmp_path, monkeypatch, status
):
    at = Sync(tmp_path, monkeypatch)
    waiting = kept(at, session="s-2", caller="a")
    waiting.answered(status, "json")
    waiting.part(b"{}")
    waiting.ended(whole=True)
    assert at.close() == []
    assert at.told == ["refused_one"]


@pytest.mark.parametrize("status", [401, 403])
def test_a_confirmed_call_that_has_its_place_is_recorded_and_not_counted_when_refused(
    tmp_path, monkeypatch, status
):
    at = Sync(tmp_path, monkeypatch)
    exchange = at.begin(call(2), withheld=True, **OPEN)
    exchange.decided("confirmed", accepted=True)
    exchange.answered(status, "json")
    exchange.ended(whole=True)
    files = at.close()
    assert requests(files) == [(2, "confirmed")]
    assert at.told == []


def test_the_text_says_where_a_kept_call_stands_and_which_requests_open_a_recording():
    from vetlayer.proxy import http_trail

    text = " ".join(http_trail.__doc__.split())
    for sentence in (
        "but a confirmed call that was kept stands where its answer began",
        "The answer of the layer itself that fills a file is lost, as one of the server is",
        "a kept call that the server refuses with a 401 or a 403 counts as a refused request",
        "and so does one that filled a file, which goes on in the next with the callers",
    ):
        assert sentence in text, sentence
    assert TrailLimits().held == 4 * 16 * 1024 * 1024


# N1: a stream that goes on in a new file brings its caller there


def _a_stream_that_fills_files(at, **who):
    stream = at.begin(message(1, "ping"), **who)
    stream.answered(200, "events")
    for _ in range(14):
        stream.part(event(NOTICE))
        at.settle()
    stream.part(event(answer(1)))
    stream.ended(whole=True)
    at.settle()


@pytest.mark.parametrize("guard", [True, False])
def test_a_stream_that_goes_on_in_a_new_file_makes_its_caller_one_of_that_file(
    tmp_path, monkeypatch, guard
):
    at = Sync(tmp_path, monkeypatch, guard=guard, options={"max_file_bytes": 1500})
    _a_stream_that_fills_files(at, **OPEN)
    (group,) = at.trail._groups.values()
    assert list(group.callers) == [at.key("caller", "a")]
    at.ask(message(2), status=500, form=None, **OPEN)  # a caller of the session, not accepted now
    at.ask(message(3), status=404, form=None, **OPEN)
    assert not at.trail._groups
    files = at.close()
    assert {2, 3} <= {e["id"] for events in files for e in events if e["kind"] == "request"}


def test_without_a_guard_a_session_whose_files_fill_up_is_recorded_as_before_the_guard(
    tmp_path, monkeypatch
):
    """The files of `http/guard`, for a script in which the files fill up with what the server
    says: the fixed expected output."""
    at = Sync(tmp_path, monkeypatch, guard=False, options={"max_file_bytes": 1500})
    _a_stream_that_fills_files(at, **OPEN)
    at.ask(message(2), failure(2, -1), status=500, **OPEN)
    at.ask(message(3), answer(3), session="s-1", caller="b")
    at.ask(message(4), status=404, form=None, **OPEN)
    at.ask(message(5), answer(5), session="s-1", caller="a")
    files = at.close()
    shown = [[(e["kind"], e.get("from"), e.get("id")) for e in events[1:]] for events in files]
    note = ("notification", "server", None)
    cut = [("truncated", None, None), ("session_end", None, None)]
    assert shown[0][:1] == [("request", "client", 1)]
    assert shown[2][-4:] == [("response", "server", 1), ("request", "client", 2)] + cut
    assert shown[3] == [
        ("request", "client", 3),
        ("response", "server", 3),
        ("request", "client", 5),
        ("response", "server", 5),
        ("session_end", None, None),
    ]
    assert note in shown[1] and len(files) == 4


# N2: the recording that a kept call needs after its session ended


def _two_late_calls(at):
    first, second = (kept(at, number, session="s-2", caller="a") for number in (2, 3))
    at.ask(b"", method="DELETE", session="s-2", caller="b")
    return first, second


def _open_for(at):
    return {key: len(group.callers) for key, group in at.trail._groups.items()}


def test_a_recording_for_late_calls_stays_open_until_the_last_of_them_ends(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    first, second = _two_late_calls(at)
    for exchange in (first, second):
        exchange.answered(200, "json")
    first.part(answer(2))
    first.ended(whole=True)
    assert len(at.trail._groups) == 1  # the other call is still to come
    second.part(answer(3))
    second.ended(whole=True)
    assert not at.trail._groups and not at.trail._left
    files = at.close()
    assert requests(files) == [(2, "confirmed"), (3, "confirmed")]
    assert not [e for events in files for e in events if e.get("reason") == "lost"]


def test_a_recording_that_someone_uses_meanwhile_is_not_closed_by_a_late_call(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch)
    late = kept(at, 2, session="s-2", caller="a")
    at.ask(b"", method="DELETE", session="s-2", caller="b")
    late.answered(200, "events")
    at.ask(message(10), answer(10), session="s-2", caller="b")  # the session id is used again
    late.part(event(answer(2)))
    late.ended(whole=True)
    (group,) = at.trail._groups.values()
    assert list(group.callers) == [at.key("caller", "b")]
    at.decide(call(12), "held", accepted=False, answer=HELD, session="s-2", caller="b")
    files = at.close()
    assert (12, "held") in requests(files)


def test_a_late_call_that_found_no_place_does_not_close_a_recording_that_another_opened(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    late = kept(at, 2, session="s-2", caller="a")
    at.ask(b"", method="DELETE", session="s-2", caller="b")
    at.ask(message(1), answer(1), session="s-7", caller="q")  # takes the only place
    late.answered(200, "events")  # no recording can be opened for it
    at.mono.value += 61
    at.ask(message(10), answer(10), session="s-2", caller="b")
    late.ended(whole=False)
    assert list(_open_for(at).values()) == [1]  # the recording of b is open
    at.decide(call(12), "held", accepted=False, answer=HELD, session="s-2", caller="b")
    assert (12, "held") in requests(at.close())


def test_a_late_call_that_found_no_place_does_not_keep_the_recording_of_the_next_open(
    tmp_path, monkeypatch
):
    at = Sync(tmp_path, monkeypatch, recordings=1)
    first, second = _two_late_calls(at)
    at.ask(message(1), answer(1), session="s-7", caller="q")  # takes the only place
    first.answered(200, "json")  # no recording can be opened for it
    first.ended(whole=False)
    at.settle()
    at.mono.value += 61  # now the place can be had
    second.answered(200, "json")
    second.part(answer(3))
    assert list(_open_for(at).values()) == [0]
    second.ended(whole=True)
    assert not at.trail._groups and at.trail.failures == 0
    assert (3, "confirmed") in requests(at.close())


def test_a_caller_who_comes_back_between_two_late_calls_keeps_the_recording(tmp_path, monkeypatch):
    at = Sync(tmp_path, monkeypatch)
    first, second = _two_late_calls(at)
    first.answered(200, "json")
    first.part(answer(2))
    first.ended(whole=True)
    at.ask(message(10), answer(10), session="s-2", caller="b")  # a caller comes back
    second.answered(200, "json")
    second.part(answer(3))
    second.ended(whole=True)
    (group,) = at.trail._groups.values()
    assert list(group.callers) == [at.key("caller", "b")]
    files = at.close()
    assert [(i, g) for i, g in requests(files)] == [(2, "confirmed"), (10, None), (3, "confirmed")]


def test_the_text_says_what_a_withdrawn_caller_can_do_and_that_a_lost_call_is_not_counted():
    from vetlayer import report
    from vetlayer.proxy import http_trail

    text = " ".join(http_trail.__doc__.split())
    assert "A caller whose access was withdrawn" in text and "It runs nothing by it" in text
    assert "A confirmed call that was lost" in text and "told as `lost` with its word" in text
    said = " ".join(report.__doc__.split())
    assert "that was lost, for it did not fit in a recording" in said
    assert "A call that was lost with no word is not counted" in said
