"""What is recorded of the requests over HTTP, and in which recording: the trail alone, handed
what the relay hands it."""

import json
import threading
from contextlib import closing
from types import SimpleNamespace

import pytest
from http_trail_support import (
    NOTED,
    NOTICE,
    answer,
    desk,
    event,
    failure,
    message,
    ping,
    pong,
    refusal,
    said,
)
from proxy_support import wait_until
from recording import Mono

from vetlayer.index import open_index, reindex
from vetlayer.proxy import http_trail
from vetlayer.record import Recorder

LOST = ("other", "server", "lost")
LOST_REQUEST = ("other", "client", "lost")


def test_the_limits():
    limits = http_trail.TrailLimits()
    assert (limits.recordings, limits.idle, limits.spare) == (100, 30 * 60, 60)
    assert (limits.message, limits.finish) == (16 * 1024 * 1024, 3)
    assert (limits.free, limits.retry, limits.quiet) == (512 * 1024 * 1024, 60, 3600)
    assert limits.look == 5


# Which recording


def test_a_session_id_the_server_gave_has_a_recording_of_its_own(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), gives="s-1", caller="a")
        at.ask(message(1), answer(1), gives="s-2", caller="a")
        at.ask(message(2), answer(2), session="s-1", caller="b")
        at.ask(message(3), answer(3), session="s-2")
        assert at.said() == [
            [ping(1), pong(1), ping(2), pong(2)],
            [ping(1), pong(1), ping(3), pong(3)],
        ]
    assert all("shared" not in events[0] for events in at.files())
    assert all(events[0]["transport"] == "http" for events in at.files())


def test_a_session_id_the_server_accepts_opens_a_recording(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(7), answer(7), session="s-1")
        assert at.said() == [[ping(7), pong(7)]]


def test_a_new_id_in_the_answer_counts_more_than_the_one_in_the_request(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), session="old", gives="new")
        at.ask(message(2), answer(2), session="new")
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


def test_two_callers_do_not_share_a_recording(tmp_path):
    with desk(tmp_path) as at:
        for number in (1, 2):
            for caller in ("Bearer a", "Bearer b"):
                at.ask(message(number), answer(number), caller=caller)
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]] * 2
    assert all("shared" not in events[0] for events in at.files())


def test_a_key_is_of_all_values_and_of_where_they_stood(tmp_path):
    with desk(tmp_path) as at, desk(tmp_path / "other") as other:
        keys = [
            at.key("caller", "ab"),
            at.key("caller", "a", "b"),
            at.key("caller", "b", "a"),
            at.key("session", "ab"),
            other.key("caller", "ab"),
        ]
        assert len(set(keys)) == len(keys)
        assert at.key("caller", "ab") == keys[0] and at.key("caller") is None


def test_a_header_without_a_value_is_none(tmp_path):
    with desk(tmp_path) as at:
        assert at.key("caller", "") is at.key("session", "", "") is None
        assert at.key("caller", "", "ab") == at.key("caller", "ab", "") == at.key("caller", "ab")


def test_requests_with_neither_share_one_recording_that_says_so(tmp_path):
    with desk(tmp_path) as at:
        for number in (1, 2):
            at.ask(message(number), answer(number))
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]
        assert at.files()[0][0]["shared"] is True


# Clients that share a recording


def test_an_id_that_two_use_at_once_is_paired_rightly_in_the_file_and_in_the_index(tmp_path):
    def call(name: str) -> bytes:
        return message(1, "tools/call", name=name, arguments={})

    with desk(tmp_path) as at:
        at.list_tools(0)
        tools = ("get_bike", "search_tickets", "get_bike")
        begun = [at.begin(call(name)) for name in tools]
        for exchange in begun:
            exchange.answered(200, "json")
        for number in (2, 0, 1):
            begun[number].part(failure(1, number))
            begun[number].ended(whole=True)
        at.trail.close()
        events = at.files()[0]
    answers = [e for e in events if e["kind"] == "response"][1:]
    told = [(e["id"], e["tool"], e["error"]["code"]) for e in answers]
    assert told == [("#1", "get_bike", 2), (1, "get_bike", 0), ("#0", "search_tickets", 1)]
    reindex(tmp_path)
    with closing(open_index(tmp_path / "index.db")) as connection:
        rows = connection.execute("SELECT tool, error_code FROM calls ORDER BY seq").fetchall()
        sessions = connection.execute("SELECT unpaired, pairing_stopped_client FROM sessions")
        assert [tuple(row) for row in sessions] == [(0, None)]
    assert [tuple(row) for row in rows] == list(zip(tools, range(3), strict=True))


@pytest.mark.parametrize("first", [0, "a"])
def test_two_clients_with_ids_of_two_kinds_are_both_paired(tmp_path, first):
    with desk(tmp_path) as at:
        at.ask(message(first), answer(first))
        for prefix in ("b-", ""):
            for number in (1, 2):
                name = f"{prefix}{number}" if prefix else number
                at.ask(message(name), answer(name))
        assert all(row[2] == "ping" for row in at.said()[0])
        assert at.files()[0][-1]["pairing_stopped"] == {"client": None, "server": None}


def test_a_body_that_is_no_message_stops_nobody_else(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1))
        at.ask(b"{", b"bad", status=400, form=None)
        at.ask(message(2), answer(2))
        assert at.said() == [[ping(1), pong(1), ("other", "client"), ping(2), pong(2)]]
        assert at.files()[0][-1]["pairing_stopped"] == {"client": None, "server": None}


def test_an_id_that_got_no_answer_can_be_used_again(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1))
        at.ask(message(2), b"oops", status=500, form=None)
        at.ask(message(2), answer(2))
        at.ask(message(1), answer(1))
        last = [ping("#0"), pong("#0"), ping(1), pong(1)]
        assert at.said() == [[ping(1), pong(1), ping(2), *last]]


def test_an_answer_on_a_standing_stream_answers_no_request(tmp_path):
    with desk(tmp_path) as at:
        waiting, listening = at.begin(message(1), session="s"), at.begin(method="GET", session="s")
        waiting.answered(200, "json")
        listening.answered(200, "events")
        listening.part(event(answer(1)))
        waiting.part(answer(1))
        waiting.ended(whole=True)
        assert at.said() == [[ping(1), ("response", "server", 1, "unknown"), pong(1)]]


def test_a_request_of_the_server_is_answered_in_a_request_of_its_own(tmp_path):
    with desk(tmp_path) as at:
        listening = at.begin(method="GET", session="s")
        listening.answered(200, "events")
        listening.part(event(message(7)))
        at.ask(answer(7), status=202, form=None, session="s")
        asked, answered = ("request", "server", "ping", 7), ("response", "client", "ping", 7)
        assert at.said() == [[asked, answered]]


def test_what_a_recorder_knows_of_an_exchange_ends_with_it(tmp_path):
    with desk(tmp_path) as at:
        for number in range(20):
            at.ask(message(number), status=[200, 500][number % 2], form=None)
        at.settle()
        ((_, group),) = at.trail._groups.items()
        assert group.recorder._exchanges == {} and group.recorder._requests == 20


# What opens a recording


@pytest.mark.parametrize("status", [None, 199, 300, 307, 400, 401, 403, 404, 429, 500, 502])
@pytest.mark.parametrize("who", [{"session": "s"}, {"caller": "a"}, {}, {"gives": "s"}])
def test_only_a_request_the_server_accepted_opens_a_recording(tmp_path, status, who):
    with desk(tmp_path) as at:
        at.ask(message(1), refusal(1), status=status, **who)
        at.settle()
        assert at.said() == []
        assert not (tmp_path / "sessions").exists()


@pytest.mark.parametrize("status", [200, 202, 299])
def test_every_2xx_opens_one(tmp_path, status):
    with desk(tmp_path) as at:
        at.ask(message(1), status=status, form=None)
        assert at.said() == [[ping(1)]]


@pytest.mark.parametrize("who", [{"session": "s"}, {"caller": "a"}, {}])
@pytest.mark.parametrize("status", [None, 307, 400, 429, 500])
def test_an_open_recording_has_the_requests_that_were_not_accepted_too(tmp_path, who, status):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **who)
        at.ask(message(2), refusal(2), status=status, **who)
        at.ask(message(3), answer(3), **who)
        middle = [ping(2)] if status is None else [ping(2), pong(2)]
        assert at.said() == [[ping(1), pong(1), *middle, ping(3), pong(3)]]


def test_a_message_on_a_standing_stream_opens_one_and_the_stream_alone_does_not(tmp_path):
    with desk(tmp_path) as at:
        listening = at.begin(method="GET", session="s")
        listening.answered(200, "events")
        listening.part(b": hello\n\n")
        at.settle()
        assert at.files() == []
        listening.part(event(NOTICE))
        assert at.said() == [[NOTED]]


def test_a_request_that_is_not_recorded_is_not_parsed(tmp_path, monkeypatch):
    """Who has no access could otherwise keep the machine busy with large bodies."""
    parsed = []
    real = http_trail.parse_message
    monkeypatch.setattr(
        http_trail, "parse_message", lambda text, **how: parsed.append(text) or real(text, **how)
    )
    with desk(tmp_path) as at:
        for status in (None, 400, 401, 403, 404, 500):
            at.ask(message(1), status=status, form=None, caller="a")
        for status in (401, 403, 500):
            at.ask(message(1), refusal(1), status=status, caller="a")
        assert at.said() == []
    assert parsed == []


def test_an_id_in_an_answer_that_is_no_2xx_names_no_recording(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2), refusal(2), status=500, gives="s", caller="a")
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


# Before the client has signed in


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize(
    "body",
    [
        b"",
        b'{"error":"invalid_token"}',
        b"not json",
        b"[]",
        b"5",
        NOTICE,
        message(1),
        b'{"id":1,"error":{}}',
        b'{"jsonrpc":"2.0","error":{"code":1}}',
        b'{"jsonrpc":"2.0","id":1,"error":{"code":1},"result":{}}',
        # A response, but none to this request
        refusal(None),
        refusal(1),
        refusal(2.0),
        refusal("2"),
        refusal(True),
        b"[" + refusal(2) + b"]",
    ],
)
def test_a_request_that_is_repeated_after_signing_in_is_recorded_once(tmp_path, status, body):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), session="s")
        for form in ("json", "events", None):
            data = event(body) if form == "events" else body
            at.ask(message(2), data, status=status, form=form, session="s")
        at.ask(message(2), answer(2), session="s")
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("form", ["json", "events"])
def test_a_refusal_in_the_protocol_is_an_answer(tmp_path, status, form):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        data = event(refusal(2)) if form == "events" else refusal(2)
        at.ask(message(2), data[:9], data[9:], status=status, form=form, caller="a")
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


@pytest.mark.parametrize("number", ["a", 0, 2**40, "caf\u00e9"])
def test_a_refusal_in_the_protocol_has_the_id_of_the_request_whatever_it_is(tmp_path, number):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(number), refusal(number), status=401, caller="a")
        assert [row[0] for row in at.said()[0][2:]][-1] == "response"


def test_a_refusal_to_a_batch_answers_one_of_its_requests(tmp_path):
    def batch(*bodies: bytes) -> bytes:
        return b"[" + b",".join(bodies) + b"]"

    asked = batch(message(2), b"5", b'{"id":4}', answer(5), message(3))
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        for other in (1, 4, 5, None):
            at.ask(asked, refusal(other), status=403, caller="a")
        at.ask(asked, refusal(3), status=403, caller="a")
        rows = at.said()[0]
    assert [row[0] for row in rows] == ["request", "response"] + (
        ["request", "other", "other", "response", "request", "response"]
    )
    assert rows[-1] == ("response", "server", 3, "gap")


@pytest.mark.parametrize("body", [b"{", b"", b"{}", b'{"id":2,"id":2,"method":"ping"}'])
def test_a_refusal_to_what_is_no_request_is_not_recorded(tmp_path, body):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(body, refusal(2), status=401, caller="a")
        assert at.said() == [[ping(1), pong(1)]]


def test_in_a_stream_the_first_answer_with_the_id_lets_the_request_in(tmp_path):
    data = event(NOTICE, refusal(None), refusal(9), refusal(2), NOTICE)
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2), data, status=403, form="events", caller="a")
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2), NOTED]]


def test_a_request_too_large_to_be_read_has_no_id_to_answer(tmp_path):
    with desk(tmp_path, message=300) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2, text="x" * 400), refusal(2), status=401, caller="a")
        assert at.said() == [[ping(1), pong(1)]]


@pytest.mark.parametrize("how", [{"encoded": True}, {"whole": False}])
def test_a_refusal_that_cannot_be_read_is_not_recorded(tmp_path, how):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2), refusal(2), status=403, caller="a", **how)
        assert at.said() == [[ping(1), pong(1)]]


# What is read


def test_a_body_is_one_message_whatever_its_line_breaks(tmp_path):
    spread = json.dumps(json.loads(answer(1)), indent=2).encode()
    with desk(tmp_path) as at:
        at.ask(message(1).replace(b",", b",\r\n"), spread[:7], spread[7:], b"\n")
        assert at.said() == [[ping(1), pong(1)]]


def test_the_events_of_an_answer_are_messages(tmp_path):
    data = event(NOTICE) + b": wait\n\n" + b"event: ping\ndata: {}\n\n" + event(answer(1))
    with desk(tmp_path) as at:
        at.ask(message(1), *(data[n : n + 5] for n in range(0, len(data), 5)), form="events")
        assert at.said() == [[ping(1), NOTED, pong(1)]]


def test_an_answer_that_broke_off_leaves_what_was_complete(tmp_path):
    with desk(tmp_path) as at:
        data = event(NOTICE) + event(answer(1))[:-1]
        at.ask(message(1), data, form="events", whole=False)
        at.ask(message(2), answer(2)[:-1], whole=False)
        at.ask(message(3), answer(3), whole=False)
        assert at.said() == [[ping(1), NOTED, ping(2), ping(3)]]


def test_an_answer_of_another_type_is_not_read(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), form=None)
        assert at.said() == [[ping(1)]]


def test_a_standing_stream_goes_to_the_recording_of_its_session(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), gives="s", caller="a")
        listening = at.begin(method="GET", session="s", caller="a")
        listening.answered(200, "events")
        listening.part(event(NOTICE)[:10])
        at.ask(message(2), answer(2), session="s", caller="a")
        listening.part(event(NOTICE)[10:])
        at.settle()
        assert said(at.files()[0])[-1] == NOTED
        listening.ended(whole=False)
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2), NOTED]]


@pytest.mark.parametrize(
    ("method", "form", "body"),
    [
        ("GET", "json", refusal(1)),
        ("DELETE", "json", refusal(1)),
        ("DELETE", "events", event(refusal(1))),
        ("HEAD", "json", refusal(1)),
        ("PUT", "json", refusal(1)),
        ("post", "json", refusal(1)),
    ],
)
def test_nothing_else_is_read(tmp_path, method, form, body):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2), body, method=method, form=form, caller="a")
        assert at.said() == [[ping(1), pong(1)]]


def test_a_get_the_server_refused_is_not_read(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(b"", event(NOTICE), method="GET", form="events", status=400, caller="a")
        assert at.said() == [[ping(1), pong(1)]]


def test_a_compressed_answer_is_told_as_lost(tmp_path):
    with desk(tmp_path) as at:
        for number, form in ((1, "json"), (2, "events")):
            at.ask(message(number), b"\x1f\x8b", b"\x08", form=form, encoded=True, caller="a")
        at.ask(message(3), encoded=True, caller="a")  # an answer without a byte is no message
        at.ask(message(4), b"\x1f", form=None, encoded=True, caller="a")
        at.ask(message(5), answer(5), caller="a")
        assert at.said() == [[ping(1), LOST, ping(2), ping(3), ping(4), ping(5), pong(5)]]
        assert at.files()[0][-1]["lost"] == {"client": 0, "server": 2}


def test_a_message_over_the_cap_is_told_as_lost_and_the_next_is_read(tmp_path):
    big = answer(1, text="x" * 500)
    with desk(tmp_path, message=400) as at:
        at.ask(message(1), big[:300], big[300:], b" ", caller="a")
        at.ask(message(2), event(big, NOTICE, answer(2)), form="events", caller="a")
        at.ask(message(3, text="x" * 500), answer(3), caller="a")
        at.ask(message(4), answer(4), caller="a")
        shown = at.said()[0]
        assert at.files()[0][-1]["lost"] == {"client": 1, "server": 2}
    assert shown == [
        ping(1),
        LOST,
        ping(2),
        NOTED,
        pong(2),
        LOST_REQUEST,
        ("response", "server", 3, "gap"),
        ping(4),
        pong(4),
    ]


def test_a_message_at_the_cap_is_read(tmp_path):
    data = answer(1, text="x" * 99)
    with desk(tmp_path, message=len(data)) as at:
        at.ask(message(1), data)
        assert at.said() == [[ping(1), pong(1)]]


def test_all_that_is_held_at_once_is_bounded(tmp_path):
    with desk(tmp_path, held=1000) as at:
        begun = [at.begin(message(n), caller="a") for n in range(5)]
        for exchange in begun:
            exchange.answered(200, "json")
        for n, exchange in enumerate(begun):
            exchange.part(answer(n, text="x" * 250)[:-1])
        at.settle()
        assert at.trail._held <= 1000
        for exchange in begun:
            exchange.part(b"}")
            exchange.ended(whole=True)
        at.settle()
        assert at.trail._held == 0
        shown = at.said()[0]
        assert at.files()[0][-1]["lost"]["server"] == 2
    assert [row[-1] for row in shown if row[0] == "response"] == [0, 1, 2]


# The times


def test_a_request_has_the_time_it_came_and_an_answer_the_time_it_was_sent(tmp_path):
    with desk(tmp_path) as at:
        exchange = at.begin(message(1), caller="a")
        came = at.clock.now
        at.clock()
        at.mono.value += 2.5
        exchange.answered(200, "json")
        exchange.part(answer(1))
        at.clock()
        exchange.ended(whole=True)
        at.trail.close()
        start, asked, answered, _ = at.files()[0]
    stamp = came.strftime("%Y-%m-%dT%H:%M:%S.") + f"{came.microsecond // 1000:03d}Z"
    assert start["t"] == asked["t"] == stamp
    assert answered["t"] > stamp and answered["ms"] == 2500


def test_a_refusal_that_was_waited_for_does_not_move_the_time_of_its_request(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        exchange = at.begin(message(2), caller="a")
        at.mono.value += 1
        exchange.answered(403, "json")
        exchange.part(refusal(2))
        exchange.ended(whole=True)
        at.trail.close()
        assert at.files()[0][-2]["ms"] == 1000


def test_a_recording_that_makes_room_does_not_move_the_time_of_the_request(tmp_path):
    with desk(tmp_path, recordings=1) as at:
        at.ask(message(1), answer(1), caller="a")
        at.settle()
        at.mono.value += 100
        exchange = at.begin(message(2), caller="b")
        came = at.clock.now
        at.mono.value += 3
        for _ in range(500):
            at.clock()
        exchange.answered(200, "json")
        exchange.part(answer(2))
        exchange.ended(whole=True)
        at.trail.close()
        start, asked, answered, _ = at.files()[1]
    assert start["t"] == asked["t"] < answered["t"]
    assert start["t"].endswith(f".{came.microsecond // 1000:03d}Z") and answered["ms"] == 3000


# When a recording ends


def ended(events) -> bool:
    return events[-1]["kind"] == "session_end"


@pytest.mark.parametrize(("method", "status"), [("DELETE", 200), ("DELETE", 204), ("POST", 404)])
def test_a_session_that_ended_ends_its_recording(tmp_path, method, status):
    with desk(tmp_path) as at:
        for session in ("s", "t"):
            at.ask(message(1), answer(1), gives=session, caller="a")
        listening = at.begin(method="GET", session="s")
        listening.answered(200, "events")
        at.ask(message(2), refusal(2), method=method, status=status, session="s", caller="a")
        at.settle()
        ends = [ended(events) for events in at.files()]
        assert ends == [True, False]
        # What a stream of the ended session still brings opens no other recording.
        listening.part(event(NOTICE))
        listening.ended(whole=True)
        at.ask(message(3), answer(3), session="t")
        last = [ping(2), pong(2)] if method == "POST" else []
        assert at.said() == [[ping(1), pong(1), *last], [ping(1), pong(1), ping(3), pong(3)]]


@pytest.mark.parametrize(
    ("method", "status", "who"),
    [
        ("DELETE", 405, {"session": "s"}),
        ("DELETE", None, {"session": "s"}),
        ("GET", 405, {"session": "s"}),
        ("DELETE", 200, {"caller": "a"}),
        ("POST", 404, {"caller": "a"}),
        ("POST", 404, {}),
    ],
)
def test_nothing_else_ends_a_recording(tmp_path, method, status, who):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **who)
        at.ask(message(2), method=method, status=status, **who)
        at.ask(message(3), answer(3), **who)
        (only,) = at.said()
        assert only[-2:] == [ping(3), pong(3)]


def test_every_recording_is_closed_at_the_end(tmp_path):
    with desk(tmp_path) as at:
        for who in ({"gives": "s"}, {"caller": "a"}, {}):
            at.ask(message(1), answer(1), **who)
        at.trail.close()
        files = at.files()
    assert [events[-1]["kind"] for events in files] == ["session_end"] * 3
    assert {events[-1]["reason"] for events in files} == {"close"}


def test_the_end_of_a_run_that_failed_is_an_error(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1))
        at.trail.close("error")
        assert at.files()[0][-1]["reason"] == "error"


@pytest.mark.parametrize("who", [{"caller": "a"}, {}])
def test_after_30_minutes_without_a_request_the_next_one_starts_another(tmp_path, who):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **who)
        at.ask(message(1), answer(1), gives="s")
        at.settle()
        at.mono.value += 1799
        at.ask(message(2), answer(2), **who)
        at.settle()
        at.mono.value += 1801
        wait_until(lambda: ended(at.files()[0]), what="the idle recording to end")
        assert [ended(events) for events in at.files()] == [True, False]
        at.ask(message(3), answer(3), **who)
        # The recording of a session has no such limit.
        at.ask(message(4), answer(4), session="s")
        assert at.said() == [
            [ping(1), pong(1), ping(2), pong(2)],
            [ping(1), pong(1), ping(4), pong(4)],
            [ping(3), pong(3)],
        ]


@pytest.mark.parametrize("waits", [True, False])
def test_a_recording_stays_while_an_exchange_of_its_caller_runs(tmp_path, waits):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(1), answer(1), caller="b")
        running = at.begin(message(2), caller="a")
        if not waits:
            running.answered(200, "events")
        at.settle()
        at.mono.value += 5000
        wait_until(lambda: ended(at.files()[1]), what="the other caller's recording to end")
        assert not ended(at.files()[0])
        if waits:
            running.answered(200, "events")
        running.part(event(answer(2)))
        running.ended(whole=True)
        at.settle()
        assert said(at.files()[0]) == [ping(1), pong(1), ping(2), pong(2)]
        at.mono.value += 1000
        at.ask(message(3), answer(3), caller="a")
        assert len(at.said()) == 2


def test_the_30_minutes_begin_when_the_last_exchange_has_ended(tmp_path):
    with desk(tmp_path) as at:
        for caller in ("a", "b"):
            at.ask(message(1), answer(1), caller=caller)
        running = at.begin(method="GET", caller="a")
        running.answered(200, "events")
        at.settle()
        at.mono.value += 3500
        at.ask(message(2), answer(2), caller="b")  # starts another, or is in the one before
        at.settle()
        at.mono.value += 1500
        running.part(b": wait\n\n")
        running.ended(whole=True)
        at.settle()
        at.mono.value += 400
        wait_until(lambda: all(ended(e) for e in at.files() if said(e)[-1] == pong(2)), what="b")
        assert not ended(at.files()[0])


def test_an_id_can_come_again_while_a_stream_of_the_ended_session_runs(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), gives="s")
        listening = at.begin(method="GET", session="s")
        listening.answered(200, "events")
        at.ask(b"", method="DELETE", session="s")
        at.ask(message(2), answer(2), gives="s")
        listening.part(event(NOTICE))
        at.ask(message(3), answer(3), session="s")
        assert at.said() == [[ping(1), pong(1)], [ping(2), pong(2), ping(3), pong(3)]]


def test_a_request_belongs_to_a_session_from_the_answer_that_named_it(tmp_path):
    """It came before the last session with that id had ended, and is of the next one."""
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), session="s")
        stream = at.begin(method="GET", session="s")
        stream.answered(200, "events")
        first = at.begin(message(2))
        at.ask(b"", method="DELETE", session="s")
        first.answered(200, "json", session=at.key("session", "s"))
        first.part(answer(2))
        first.ended(whole=True)
        stream.ended(whole=True)
        assert at.said() == [[ping(1), pong(1)], [ping(2), pong(2)]]


# Who has a session


OPEN = {"session": "s", "caller": "alice"}
STRANGERS = [{"session": "s", "caller": "mallory"}, {"session": "s"}]


@pytest.mark.parametrize("who", STRANGERS)
@pytest.mark.parametrize("status", [None, 400, 401, 403, 404, 500])
def test_what_a_stranger_is_refused_is_not_in_the_recording_of_the_session(tmp_path, who, status):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), gives="s", caller="alice")
        for form in ("json", "events", None):
            data = event(refusal(2)) if form == "events" else refusal(2)
            at.ask(message(2), data, status=status, form=form, **who)
            at.ask(b"{", data, status=status, form=form, **who)
        at.ask(b"", method="DELETE", status=status, **who)
        at.ask(message(3), refusal(3), status=500, **OPEN)
        assert at.said() == [[ping(1), pong(1), ping(3), pong(3)]]


@pytest.mark.parametrize("who", STRANGERS)
def test_a_404_to_a_stranger_ends_nothing(tmp_path, who):
    with desk(tmp_path, recordings=1) as at:
        at.ask(message(1), answer(1), **OPEN)
        running = at.begin(message(2), **OPEN)
        running.answered(200, "events")
        at.ask(message(7), b"no such session", status=404, form=None, **who)
        at.settle()
        at.mono.value += 100
        at.ask(message(8), answer(8), caller="bob")  # the exchange still holds the one place
        at.settle()
        running.part(event(answer(2)))
        running.ended(whole=True)
        at.ask(message(3), answer(3), **OPEN)
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2), ping(3), pong(3)]]
        assert at.files()[0][-1]["lost"] == {"client": 0, "server": 0}


def test_a_404_to_who_has_the_session_ends_what_began_before_a_strangers_404_too(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **OPEN)
        listening = at.begin(method="GET", **OPEN)
        listening.answered(200, "events")
        at.ask(message(7), status=404, form=None, **STRANGERS[0])
        at.ask(message(2), status=404, form=None, **OPEN)
        listening.part(event(NOTICE))
        listening.ended(whole=True)
        assert at.said() == [[ping(1), pong(1), ping(2)]]


def test_a_request_the_server_accepts_makes_a_stranger_one_who_has_the_session(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **OPEN)
        at.ask(message(2), refusal(2), status=500, **STRANGERS[0])
        at.ask(message(3), answer(3), **STRANGERS[0])
        at.ask(message(4), refusal(4), status=500, **STRANGERS[0])
        at.ask(message(5), status=404, form=None, **STRANGERS[0])
        at.settle()
        assert ended(at.files()[0])
        assert at.said() == [[ping(1), pong(1), ping(3), pong(3), ping(4), pong(4), ping(5)]]


@pytest.mark.parametrize("parts", [[], [b": hello\n\n"]])
def test_a_stream_the_server_accepts_does_so_too(tmp_path, parts):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **OPEN)
        at.ask(b"", *parts, method="GET", form="events", **STRANGERS[0])
        at.ask(message(2), refusal(2), status=500, **STRANGERS[0])
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]]


def test_a_delete_the_server_accepts_ends_the_session_whoever_sent_it(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), **OPEN)
        at.ask(b"", method="DELETE", **STRANGERS[0])
        at.settle()
        assert ended(at.files()[0])


def test_sixteen_callers_of_a_session_are_remembered(tmp_path):
    with desk(tmp_path) as at:
        for number in range(17):
            at.ask(message(number), answer(number), session="s", caller=f"c{number}")
        for number in range(17):
            other = 100 + number
            at.ask(message(other), refusal(other), status=500, session="s", caller=f"c{number}")
        (rows,) = at.said()
    assert rows[34:] == [row for n in range(100, 116) for row in (ping(n), pong(n))]
    assert http_trail.TrailLimits().callers == 16


def test_the_recording_of_a_caller_has_no_strangers(tmp_path):
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), caller="a")
        at.ask(message(2), refusal(2), status=404, caller="a")
        at.ask(message(1), answer(1))
        at.ask(message(2), refusal(2), status=404)
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]] * 2


# At most so many


def test_when_all_places_are_taken_the_one_idle_longest_goes(tmp_path):
    with desk(tmp_path, recordings=3) as at:
        for session in ("s1", "s2", "s3"):
            at.ask(message(1), answer(1), gives=session)
            at.mono.value += 10
        listening = at.begin(method="GET", session="s1")  # s1 is idle longest, but is in use
        listening.answered(200, "events")
        at.ask(message(2), answer(2), caller="too early")
        at.settle()
        assert len(at.files()) == 3
        assert at.told == ["recordings_full"]
        at.ask(message(2), answer(2), caller="too early")
        at.settle()
        at.mono.value += 41  # s2 has been idle for 61 seconds, s3 for 51
        at.ask(message(3), answer(3), caller="in time")
        at.settle()
        assert [ended(events) for events in at.files()] == [False, True, False, False]
        at.ask(message(4), answer(4), session="s1")
        at.ask(message(4), answer(4), session="s3")
        assert at.told == ["recordings_full"]
        listening.ended(whole=False)
        assert at.said() == [
            [ping(1), pong(1), ping(4), pong(4)],
            [ping(1), pong(1)],
            [ping(1), pong(1), ping(4), pong(4)],
            [ping(3), pong(3)],
        ]


def test_an_exchange_whose_request_was_not_recorded_has_no_answer_in_a_recording(tmp_path):
    with desk(tmp_path, recordings=1) as at:
        at.ask(message(1), answer(1), gives="s")
        late = at.begin(message(2), caller="a")
        late.answered(200, "events")
        at.settle()
        at.ask(b"", method="DELETE", session="s", status=200)
        at.settle()
        late.part(event(answer(2)))
        late.ended(whole=True)
        assert at.said() == [[ping(1), pong(1)]]


def test_a_full_recording_is_closed_and_the_next_message_opens_another(tmp_path):
    with desk(tmp_path, {"max_file_bytes": 3000}) as at:
        for number in range(40):
            at.ask(message(number), answer(number), session="s")
        at.trail.close()
        files = at.files()
    assert len(files) > 2
    kinds = [[event["kind"] for event in events] for events in files]
    for some in kinds[:-1]:
        assert some[0] == "session_start" and some[-2:] == ["truncated", "session_end"]
    assert sum(some.count("request") for some in kinds) > 30
    assert all((path.stat().st_size <= 3000) for path in (tmp_path / "sessions").iterdir())


def test_the_sentence_about_too_many_recordings_is_said_once_an_hour(tmp_path):
    with desk(tmp_path, recordings=1) as at:
        at.ask(message(1), answer(1), gives="s")
        listening = at.begin(method="GET", session="s")
        for later in (0, 3599, 1, 3599, 1):
            at.mono.value += later
            for number in range(3):
                at.ask(message(number), answer(number), caller=f"{number}")
            at.settle()
        listening.ended(whole=False)
        assert at.told == ["recordings_full"] * 3


# When the disk is almost full


@pytest.fixture
def disk(monkeypatch):
    """The disk of the folder: set `free`, or `error` to make it unreadable; `looked` counts."""

    class Disk:
        free, error, looked = 512 * 1024 * 1024, None, 0

        @staticmethod
        def usage(path):
            Disk.looked += 1
            if Disk.error is not None:
                raise Disk.error
            return SimpleNamespace(total=2**40, used=0, free=Disk.free)

    monkeypatch.setattr(http_trail, "shutil", SimpleNamespace(disk_usage=Disk.usage))
    return Disk


def test_with_too_little_room_nothing_is_written_until_there_is_more(tmp_path, disk):
    disk.free -= 1
    with desk(tmp_path) as at:
        for number in range(3):
            at.ask(message(number), answer(number), caller=f"{number}")
        at.settle()
        assert not (tmp_path / "sessions").exists() and at.told == ["disk_low"]
        disk.free += 1
        at.ask(message(4), answer(4), caller="a")
        assert at.said() == [[ping(4), pong(4)]]


def test_every_open_recording_is_closed_when_the_room_goes(tmp_path, disk):
    with desk(tmp_path) as at:
        for who in ({"caller": "a"}, {"session": "s"}, {}):
            at.ask(message(1), answer(1), **who)
        running = at.begin(message(2), caller="a")
        running.answered(200, "json")
        at.settle()
        disk.free = 0
        at.mono.value += 5
        running.part(answer(2))
        running.ended(whole=True)
        at.ask(message(3), answer(3), session="s")
        at.settle()
        files = at.files()
        assert all(ended(events) for events in files) and at.told == ["disk_low"]
        assert [said(events) for events in files] == [
            [ping(1), pong(1), ping(2)],
            [ping(1), pong(1)],
            [ping(1), pong(1)],
        ]
        assert {events[-1]["reason"] for events in files} == {"close"}
        disk.free = 2**40
        at.ask(message(4), answer(4), session="s")
        assert at.said()[3:] == [[ping(4), pong(4)]]


def test_the_room_is_looked_at_for_each_new_recording_and_every_few_seconds(tmp_path, disk):
    with desk(tmp_path) as at:
        for number in range(50):
            at.ask(message(number), answer(number), caller="a")
        at.settle()
        assert disk.looked == 1
        at.ask(message(1), answer(1), caller="b")
        at.settle()
        assert disk.looked == 2
        at.mono.value += 4.9
        at.ask(message(2), answer(2), caller="a")
        at.settle()
        assert disk.looked == 2
        at.mono.value += 0.2
        at.ask(message(3), answer(3), caller="a")
        at.settle()
        assert disk.looked == 3


def test_a_disk_that_cannot_be_read_counts_as_having_room(tmp_path, disk):
    disk.error = OSError("zq")
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1))
        at.settle()
        at.mono.value += 10
        at.ask(message(2), answer(2))
        assert at.said() == [[ping(1), pong(1), ping(2), pong(2)]] and at.told == []


def test_too_little_room_is_said_once_an_hour(tmp_path, disk):
    disk.free = 0
    with desk(tmp_path) as at:
        for later in (0, 1800, 1799, 1, 3600):
            at.mono.value += later
            at.ask(message(1), answer(1), caller=f"{later}")
            at.settle()
        assert at.told == ["disk_low"] * 3


# When a write fails


class NoRoom:
    """A file that takes nothing more."""

    def write(self, data) -> int:
        raise OSError(28, "No space left on device")

    def close(self) -> None:
        pass


def break_the_file(at, key: bytes) -> None:
    recorder = at.trail._groups[key].recorder
    recorder._file.close()
    recorder._file = NoRoom()


def test_a_failed_write_ends_that_recording_and_the_next_one_waits_60_seconds(tmp_path):
    with desk(tmp_path) as at:
        for caller in ("a", "b"):
            at.ask(message(1), answer(1), caller=caller)
        at.settle()
        break_the_file(at, at.key("caller", "a"))
        for later in (0, 59.9):
            at.mono.value += later
            for caller in ("a", "b", "c"):
                at.ask(message(2), answer(2), caller=caller)
            at.settle()
        assert at.told == ["write_failed"]
        assert list(at.trail._groups) == [at.key("caller", "b")]
        at.mono.value += 0.1
        at.ask(message(3), answer(3), caller="a")
        # The first file has what was written before; "b" went on.
        assert at.said() == [
            [ping(1), pong(1)],
            [ping(1), pong(1), ping(2), pong(2), ping(2), pong(2)],
            [ping(3), pong(3)],
        ]


def test_a_recording_that_cannot_be_made_is_not_tried_again_for_each_message(tmp_path, monkeypatch):
    made = []

    class Counted(Recorder):
        def __init__(self, *args, **options) -> None:
            made.append(1)
            super().__init__(*args, **options)

    monkeypatch.setattr(http_trail, "Recorder", Counted)
    with desk(tmp_path) as at:
        wait_until(lambda: (tmp_path / "salt").exists(), what="the salt")
        (tmp_path / "sessions").write_text("a file")
        for number in range(20):
            at.ask(message(number), answer(number), caller=f"{number}")
        at.settle()
        assert len(made) == 1 and at.told == ["write_failed"] and at.trail._groups == {}
        at.mono.value += 60
        at.ask(message(1), answer(1))
        at.settle()
        assert len(made) == 2 and at.told == ["write_failed"]
        (tmp_path / "sessions").unlink()
        at.mono.value += 3600
        at.ask(message(1), answer(1))
        assert at.said() == [[ping(1), pong(1)]]


def test_failed_writes_are_said_once_an_hour(tmp_path):
    with desk(tmp_path) as at:
        for later in (0, 1800, 1800):
            at.mono.value += later
            at.ask(message(1), answer(1), caller="a")
            at.settle()
            break_the_file(at, at.key("caller", "a"))
            at.ask(message(2), answer(2), caller="a")
            at.settle()
        assert at.told == ["write_failed"] * 2


# When something fails


class Fails(Recorder):
    """A recorder that raises from the call named in `at`."""

    at = "message"

    def __init__(self, *args, **options) -> None:
        if Fails.at == "make":
            raise RuntimeError("zq")
        super().__init__(*args, **options)


for name in ("message", "lost", "close"):

    def call(self, *args, _name=name, **options):
        if Fails.at == _name:
            raise RuntimeError("zq")
        return getattr(super(Fails, self), _name)(*args, **options)

    setattr(Fails, name, call)


@pytest.mark.parametrize("where", ["make", "message", "lost", "close"])
def test_a_recorder_that_raises_stops_nothing(tmp_path, monkeypatch, where):
    monkeypatch.setattr(http_trail, "Recorder", Fails)
    monkeypatch.setattr(Fails, "at", where)
    with desk(tmp_path) as at:
        at.ask(message(1), answer(1), gives="s")
        at.ask(message(2), b"x", session="s", encoded=True)
        at.ask(b"", method="DELETE", session="s")
        at.settle()
        assert at.trail.failures > 0
        monkeypatch.setattr(Fails, "at", "")
        at.ask(message(3), answer(3), gives="t")
        assert at.said()[-1] == [ping(3), pong(3)]
    assert at.told == []


def test_a_clock_that_fails_is_not_the_relays_trouble(tmp_path):
    def broken():
        raise RuntimeError("zq")

    with desk(tmp_path, {"clock": broken, "monotonic": broken}) as at:
        at.ask(message(1), answer(1), gives="s")
        at.ask(b"", method="DELETE", session="s")
        assert at.trail.exchange("POST", b"").ended(whole=True) is None


def test_a_fault_in_the_middle_of_an_exchange_does_not_reach_the_relay(tmp_path):
    good = Mono()

    def sometimes() -> float:
        if broken:
            raise RuntimeError("zq")
        return good()

    broken: list[bool] = []
    with desk(tmp_path, {"monotonic": sometimes}) as at:
        for steps in range(4):
            broken.clear()
            exchange = at.begin(message(1), session="s")
            calls = [
                lambda one=exchange: one.answered(200, "events"),
                lambda one=exchange: one.part(event(answer(1))),
                lambda one=exchange: one.ended(whole=True),
            ]
            for number, step in enumerate(calls):
                if number == steps:
                    broken.append(True)
                step()
        assert at.trail.failures >= 3
        assert at.trail.flying == {}


@pytest.mark.parametrize("key", ["recording_off", "salt_unusable"])
def test_a_folder_that_cannot_be_used_is_told_once_and_nothing_is_written(tmp_path, key):
    folder = tmp_path / "folder"
    if key == "recording_off":
        folder.write_text("a file")
    else:
        folder.mkdir()
        (folder / "salt").write_text("short")
    before = sorted(tmp_path.rglob("*"))
    with desk(folder) as at:
        wait_until(lambda: at.told, what="the sentence")
        for number in range(3):
            at.ask(message(number), answer(number))
        at.trail.close()
        assert at.told == [key]
        assert at.trail._put == 0, "jobs pile up although nobody takes them"
    assert sorted(tmp_path.rglob("*")) == before


# A worker that cannot keep up


class Held(Recorder):
    """A recorder that waits inside `message` while `gate` is closed."""

    gate = threading.Event()
    entered = threading.Event()
    calls = 0

    def message(self, *args, **options) -> None:
        Held.calls += 1
        Held.entered.set()
        assert Held.gate.wait(60)
        super().message(*args, **options)


@pytest.fixture
def held(monkeypatch):
    monkeypatch.setattr(http_trail, "Recorder", Held)
    monkeypatch.setattr(Held, "gate", threading.Event())
    monkeypatch.setattr(Held, "entered", threading.Event())
    monkeypatch.setattr(Held, "calls", 0)
    yield Held
    Held.gate.set()


def test_what_a_full_queue_does_not_take_is_told_as_lost_where_it_belongs(tmp_path, held):
    with desk(tmp_path, jobs=8) as at:
        at.ask(message(1), answer(1), caller="a")  # three jobs
        assert held.entered.wait(60)
        at.ask(message(1), answer(1), caller="b")  # three jobs
        open_answer = at.begin(message(2), caller="b")
        open_answer.answered(200, "events")
        open_answer.part(event(NOTICE) + event(answer(2))[:40])
        open_answer.part(event(answer(2))[40:])  # not taken: eight are waiting
        at.ask(message(3), answer(3), caller="b")  # not taken
        held.gate.set()
        at.settle()
        open_answer.part(b"the rest of a line\n\n" + event(NOTICE))
        open_answer.ended(whole=True)
        at.ask(message(4), answer(4), caller="a")
        at.ask(message(5), answer(5), caller="b")
        first, second = at.said()
    assert first == [ping(1), pong(1), ping(4), pong(4)]
    assert second[:4] == [ping(1), pong(1), ping(2), NOTED]
    assert sorted(second[4:6]) == [LOST_REQUEST, LOST]
    assert second[6:] == [NOTED, ping(5), pong(5)]


FIRST = [LOST_REQUEST, LOST]  # what a recording begins with after such a loss


@pytest.mark.parametrize("who", [{"caller": "bob"}, {"session": "s"}, {"gives": "s"}, {}])
def test_what_was_dropped_before_there_was_a_recording_is_told_when_it_opens(tmp_path, held, who):
    later = {"session": "s"} if "gives" in who else who
    with desk(tmp_path, jobs=2) as at:
        at.ask(message(1), answer(1), caller="mallory")
        assert held.entered.wait(60)
        at.ask(message(1, "tools/list"), answer(1), **who)  # not taken: two are waiting
        held.gate.set()
        at.settle()
        at.ask(message(2), answer(2), caller="somebody else")
        at.settle()
        for number in (3, 4):
            at.ask(message(number), answer(number), **later)
            at.settle()
        others = [[ping(1), pong(1)], [ping(2), pong(2)]]
        assert at.said() == [*others, [*FIRST, ping(3), pong(3), ping(4), pong(4)]]
        end = at.files()[-1][-1]
        assert end["lost"] == {"client": 1, "server": 1}
        assert end["pairing_stopped"]["client"] is None


def test_a_loss_is_told_in_one_recording_only(tmp_path, held):
    with desk(tmp_path, {"max_file_bytes": 3000}, jobs=2) as at:
        at.ask(message(1), answer(1), caller="mallory")
        assert held.entered.wait(60)
        at.ask(message(1), answer(1), caller="bob")
        held.gate.set()
        at.settle()
        for number in range(30):
            at.ask(message(number), answer(number), caller="bob")
            at.settle()
        told = [events[-1]["lost"]["client"] for events in at.files()[1:-1]]
        assert len(told) > 1 and told == [1] + [0] * (len(told) - 1)


@pytest.mark.parametrize("status", [None, 401, 404, 500])
def test_a_drop_that_would_not_have_been_recorded_is_not_told(tmp_path, held, status):
    with desk(tmp_path, jobs=2) as at:
        at.ask(message(1), answer(1), caller="mallory")
        assert held.entered.wait(60)
        at.ask(message(1), refusal(1), status=status, caller="bob")
        held.gate.set()
        at.settle()
        at.ask(message(2), answer(2), caller="bob")
        assert at.said()[1] == [ping(2), pong(2)]


def test_a_drop_of_a_stranger_is_not_told_to_the_session(tmp_path, held):
    with desk(tmp_path, jobs=6) as at:
        held.gate.set()
        at.ask(message(1), answer(1), **OPEN)
        at.settle()
        held.gate.clear()
        held.entered.clear()
        at.ask(message(2), answer(2), caller="mallory")
        assert held.entered.wait(60)
        at.ask(message(3), answer(3), caller="mallory")
        for who in STRANGERS:
            at.ask(message(3), refusal(3), status=404, **who)
        held.gate.set()
        at.settle()
        at.ask(message(4), answer(4), **OPEN)
        assert at.said()[0] == [ping(1), pong(1), ping(4), pong(4)]


def test_losses_that_wait_for_a_recording_are_bounded_and_past_that_every_new_one_is_told(
    tmp_path, held
):
    with desk(tmp_path, jobs=4) as at:
        at.ask(message(1), answer(1), caller="mallory")
        assert held.entered.wait(60)
        for number in range(500):
            at.ask(message(number), answer(number), caller=f"{number}")
        held.gate.set()
        wait_until(lambda: at.trail._untold, what="the losses to be kept")
        assert len(at.trail._untold) <= 5
        for caller in ("1", "499"):
            at.ask(message(1), answer(1), caller=caller)
            at.settle()
        assert at.said()[-2:] == [[*FIRST, ping(1), pong(1)]] * 2


def test_losses_of_many_times_that_wait_for_a_recording_are_bounded_too(tmp_path, held):
    with desk(tmp_path, jobs=4) as at:
        for time in range(5):
            held.gate.clear()
            held.entered.clear()
            at.ask(message(1), answer(1), caller="mallory")
            assert held.entered.wait(60)
            for number in range(3):
                at.ask(message(2), answer(2), caller=f"{time}-{number}")
            held.gate.set()
            at.settle()
            wait_until(lambda: not at.trail._dropped, what="the losses to be kept")
        assert len(at.trail._untold) <= 5
        at.ask(message(3), answer(3), caller="4-2")
        assert at.said()[-1] == [*FIRST, ping(3), pong(3)]


def test_many_refused_requests_that_were_dropped_say_nothing_of_later_recordings(tmp_path, held):
    with desk(tmp_path, jobs=4) as at:
        at.ask(message(1), answer(1), caller="mallory")
        assert held.entered.wait(60)
        at.ask(message(2), answer(2), caller="mallory")
        for number in range(500):
            at.ask(message(1), refusal(1), status=401, caller=f"{number}")
        held.gate.set()
        wait_until(lambda: not at.trail._dropped, what="the losses to be told")
        at.ask(message(1), answer(1), caller="bob")
        assert at.said()[1] == [ping(1), pong(1)]
        assert at.trail._untold == {}


def test_a_body_with_a_part_missing_is_not_put_together(tmp_path, held):
    """What is left of this one is a message again, and not the one the client got."""
    first, missing, last = b'{"jsonrpc":"2.0","id":1,', b'"result":1,"error"', b'"result":{}}'
    with desk(tmp_path, jobs=2) as at:
        exchange = at.begin(message(1))
        exchange.answered(200, "json")
        assert held.entered.wait(60)
        exchange.part(first)
        exchange.part(missing)  # not taken: two are waiting
        held.gate.set()
        at.settle()
        exchange.part(last)
        exchange.ended(whole=True)
        assert at.said() == [[ping(1), LOST]]


def test_the_end_of_an_exchange_the_worker_knows_is_always_taken(tmp_path, held):
    with desk(tmp_path, jobs=2) as at:
        at.ask(message(1), answer(1))
        held.gate.set()
        assert at.said() == [[ping(1), pong(1)]]
        assert at.files()[0][-1]["lost"] == {"client": 0, "server": 0}


def test_a_drop_is_told_when_nothing_more_comes(tmp_path, held):
    with desk(tmp_path, jobs=3) as at:
        at.ask(message(1), answer(1), caller="a")
        assert held.entered.wait(60)
        at.ask(message(2), answer(2), caller="a")
        held.gate.set()
        wait_until(lambda: said(at.files()[0])[-1:] in ([LOST], [LOST_REQUEST]), what="the loss")
        assert not ended(at.files()[0])


def test_the_bytes_that_wait_are_bounded_and_one_job_always_fits(tmp_path, held):
    big = answer(1, text="x" * 5000)
    with desk(tmp_path, bytes=2000) as at:
        begun = at.begin(message(1), caller="a")
        begun.answered(200, "events")
        assert held.entered.wait(60)
        for _ in range(100):
            begun.part(big)
        assert at.trail._put == 1
        held.gate.set()
        at.settle()
        begun.part(event(big))
        begun.part(event(big))
        begun.ended(whole=True)
        assert at.said()[0][:2] == [ping(1), LOST]


def test_the_room_of_what_was_done_can_be_used_again(tmp_path):
    with desk(tmp_path, bytes=2000) as at:
        for number in range(10):
            at.ask(message(number), answer(number, text="x" * 1000))
            at.settle()
        assert at.said() == [[row for n in range(10) for row in (ping(n), pong(n))]]


def test_drops_of_many_callers_do_not_pile_up(tmp_path, held):
    with desk(tmp_path, jobs=4) as at:
        at.ask(message(1), answer(1), caller="a")
        assert held.entered.wait(60)
        for number in range(500):
            at.ask(message(number), answer(number), caller=f"{number}")
        at.ask(message(2), answer(2), caller="a")
        assert len(at.trail._dropped) <= 6
        held.gate.set()
        assert {LOST, LOST_REQUEST} <= set(at.said()[0]), "a loss was not told"


def test_a_worker_that_hangs_is_left_behind_and_calls_nothing_more(tmp_path, held):
    with desk(tmp_path, finish=0.1) as at:
        for number in range(5):
            at.ask(message(number), answer(number), caller="a")
        assert held.entered.wait(60)
        at.trail.close()
        assert held.calls == 1
        held.gate.set()
        at.trail._worker.join(60)
        assert not at.trail._worker.is_alive()
        assert held.calls == 1
    assert not ended(at.files()[0])


def test_a_worker_left_behind_among_the_events_of_a_part_stops_there(tmp_path, held):
    with desk(tmp_path, finish=0.1) as at:
        held.gate.set()
        exchange = at.begin(message(1))
        exchange.answered(200, "events")
        at.settle()
        held.gate.clear()
        exchange.part(event(NOTICE) * 5)
        wait_until(lambda: held.calls == 2, what="the first event")
        at.trail.close()
        held.gate.set()
        at.trail._worker.join(60)
        assert held.calls == 2


def test_what_waits_when_the_run_ends_is_still_written(tmp_path, held):
    with desk(tmp_path) as at:
        for number in range(50):
            at.ask(message(number), answer(number), caller="a")
        threading.Timer(0.2, held.gate.set).start()
        assert len(at.said()[0]) == 100
        assert ended(at.files()[0])


# What is never written


def test_no_value_and_no_key_of_a_caller_is_in_a_file(tmp_path):
    with desk(tmp_path) as at:
        for who in ({"gives": "zqSession"}, {"session": "zqSession"}, {"caller": "zqBearer"}):
            at.ask(message(1), answer(1), **who)
        keys = [at.key("session", "zqSession"), at.key("caller", "zqBearer")]
        secret = at.trail._key
        at.trail.close()
    written = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert len(at.files()) == 2 and b"zq" not in written
    for key in [*keys, secret]:
        tail = key[-32:]
        assert tail not in written
        assert tail.hex()[:16].encode() not in written.lower()
