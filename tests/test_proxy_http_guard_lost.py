"""The condition of the decision: with the waiting limit full, so that the queue to the recorder
takes nothing more, N confirmed calls lose their messages, and the recording has each one's word,
and the report counts N. Through the real layer, in front of the scripted bike shop."""

import threading

import pytest
from http_guard_support import call, rig, with_token
from http_trail_support import recordings
from test_proxy_http_recording import Slow

from vetlayer.proxy import http_trail
from vetlayer.record import LOST_WORD_ROOM
from vetlayer.report import make_report

N = 6


@pytest.fixture
def full(monkeypatch):
    """A recorder whose worker waits, and a queue that takes one job at a time."""
    monkeypatch.setattr(http_trail, "Recorder", Slow)
    monkeypatch.setattr(Slow, "gate", threading.Event())
    yield Slow.gate
    Slow.gate.set()


def run(directory, gate, rounds: int) -> None:
    with rig(directory, trail={"jobs": 1, "finish": 20}) as shop:
        shop.hold()  # takes the queue's one place: the worker waits in it
        for number in range(rounds):
            token = shop.hold(call(number=number + 10))
            shop.send(with_token(call(number=number + 10), token))
        assert len(shop.shop.ran) == rounds
        gate.set()


def words(directory) -> list[str]:
    return [
        e["guard"]
        for events in recordings(directory)
        for e in events
        if e["kind"] == "other" and e.get("reason") == "lost" and "guard" in e
    ]


def test_with_the_waiting_limit_full_n_confirmed_calls_have_n_words_and_the_report_counts_n(
    tmp_path, full
):
    run(tmp_path, full, N)
    found = words(tmp_path)
    assert found.count("confirmed") == N
    assert found.count("held") == N  # the tokens that were asked for were lost too
    guard = make_report(tmp_path).data["guard"]
    assert guard["lost"]["confirmed"] == N
    assert guard["confirmed"] >= N and guard["lost"]["held"] == N


def test_a_flood_is_bounded_and_the_recording_says_it_is_not_complete(tmp_path, full):
    rounds = LOST_WORD_ROOM // 2 + 5
    run(tmp_path, full, rounds)
    assert len(words(tmp_path)) <= LOST_WORD_ROOM
    guard = make_report(tmp_path).data["guard"]
    assert guard["incomplete_sessions"] >= 1


def test_nothing_of_a_lost_call_is_in_a_file(tmp_path, full):
    who = "Authorization: Bearer zq-canary-caller"
    with rig(tmp_path, trail={"jobs": 1, "finish": 20}) as shop:
        shop.hold(who=who)
        for number in range(3):
            message = call({"ticket_id": 7, "note": "zq-canary-arg"}, number=number + 70)
            token = shop.hold(message, who=who)
            shop.send(with_token(message, token), who=who)
        tokens = list(shop.secrets.made)
        full.set()
    raw = b"".join(path.read_bytes() for path in (tmp_path / "sessions").glob("*.jsonl"))
    assert words(tmp_path)
    for canary in ("zq-canary-arg", "zq-canary-caller", *tokens):
        assert canary.encode() not in raw
    for number in (70, 71, 72):
        assert b'"id":%d' % number not in raw
