"""`Guard.decline` and `Guard.drop_expired`: what a caller that serves many sessions does with the
proposals that are open, beside deciding messages."""

import pytest
from test_guard import Clock, Tokens, assert_refused, call, make

from vetlayer.guard import MAX_OUTSTANDING

DELETE = ("delete_ticket", {"ticket_id": 7})


def confirm_with(guard, token: str):
    return guard.decide(call("delete_ticket", {"ticket_id": 7, "confirm_token": token}))


def test_a_declined_proposal_confirms_nothing_and_its_token_is_used():
    guard = make()
    assert guard.decide(call(*DELETE)).guard == "held"
    guard.decline(Tokens.token(0))
    assert_refused(confirm_with(guard, Tokens.token(0)), "used")


def test_declining_one_proposal_leaves_the_others():
    guard = make()
    for _ in range(3):
        guard.decide(call(*DELETE))
    guard.decline(Tokens.token(1))
    assert guard.drop_expired() == 2
    assert confirm_with(guard, Tokens.token(0)).guard == "confirmed"
    assert confirm_with(guard, Tokens.token(2)).guard == "confirmed"


@pytest.mark.parametrize("token", ["", "never-issued", Tokens.token(1), None, 7, b"tok"])
def test_declining_what_is_no_open_proposal_changes_nothing(token):
    guard = make()
    guard.decide(call(*DELETE))
    guard.decline(token)
    assert guard.drop_expired() == 1
    assert confirm_with(guard, Tokens.token(0)).guard == "confirmed"


def test_declining_twice_is_declining_once():
    guard = make()
    guard.decide(call(*DELETE))
    guard.decline(Tokens.token(0))
    guard.decline(Tokens.token(0))
    assert guard.drop_expired() == 0


def test_only_expired_proposals_are_dropped_and_their_tokens_are_unknown():
    clock = Clock()
    guard = make(clock)
    guard.decide(call(*DELETE))
    clock.now += 299.0
    guard.decide(call(*DELETE))
    assert guard.drop_expired() == 2
    clock.now += 1.0
    assert guard.drop_expired() == 1
    assert_refused(confirm_with(guard, Tokens.token(0)), "unknown_token")
    assert confirm_with(guard, Tokens.token(1)).guard == "confirmed"
    assert guard.drop_expired() == 0


def test_a_clock_that_ran_backwards_keeps_no_proposal():
    clock = Clock()
    guard = make(clock)
    guard.decide(call(*DELETE))
    clock.now -= 1.0
    assert guard.drop_expired() == 0


def test_a_dropped_proposal_makes_room_for_another():
    clock = Clock()
    guard = make(clock)
    for _ in range(MAX_OUTSTANDING):
        guard.decide(call(*DELETE))
    clock.now += 300.0
    assert guard.drop_expired() == 0
    guard.decide(call(*DELETE))
    assert guard.drop_expired() == 1
