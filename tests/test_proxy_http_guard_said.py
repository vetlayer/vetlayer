"""Over HTTP, through the real layer and the real trail, the section "The guard" speaks of lost
calls only when a session gives a reason: a clean guarded session has no word of any of it, and
each reason has the sentence of its own."""

import pytest
from http_guard_support import call, rig, with_token
from http_trail_support import desk
from test_proxy_guard_lost_end import said_in
from test_proxy_http_guard_lost import full, run  # noqa: F401
from test_proxy_http_room import ask, mend, stop

from vetlayer.record import LOST_WORD_ROOM
from vetlayer.report import make_report, render_text


def sentences(directory) -> dict[str, bool]:
    return said_in(render_text(make_report(directory).data))


NONE = dict.fromkeys(("guard_lost", "guard_unsaid", "guard_incomplete", "guard_open"), False)


def test_a_clean_guarded_session_over_http_has_no_word_of_lost_calls(tmp_path):
    with rig(tmp_path) as shop:
        token = shop.hold(call(number=10))
        shop.send(with_token(call(number=10), token))
    assert sentences(tmp_path) == NONE
    assert "<lost>" not in render_text(make_report(tmp_path).data)


def test_calls_lost_and_told_by_their_word_say_their_sentence_only(tmp_path, full):  # noqa: F811
    run(tmp_path, full, 3)
    assert sentences(tmp_path) == {**NONE, "guard_lost": True}


def test_a_flood_that_the_room_for_words_cannot_hold_says_the_counts_are_not_complete(
    tmp_path,
    full,  # noqa: F811
):
    run(tmp_path, full, LOST_WORD_ROOM // 2 + 5)
    found = sentences(tmp_path)
    assert found["guard_incomplete"] is True and found["guard_unsaid"] is False


@pytest.mark.parametrize("cause", ["disk_low", "budget_spent", "write_failed"])
def test_requests_missed_while_recording_stopped_say_that_a_call_may_be_missing(tmp_path, cause):
    with desk(tmp_path, guard=True) as at:
        ask(at, 1, caller="a")
        stop(at, cause, caller="a")
        ask(at, 2, 3, caller="a")
        mend(at)
        at.mono.value += 600
        ask(at, 4, caller="a")
        at.trail.close()
    found = sentences(tmp_path)
    assert found["guard_unsaid"] is True and found["guard_lost"] is False
