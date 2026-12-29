"""What a server had asked for itself is kept while a form is open, and all that is kept together
has a bound. Bytes that were not given back would end in refusing everybody, so there is a test for
every way a form can end."""

import json
import random
import threading

import pytest
from http_guard_support import (
    FORMS,
    NEW,
    OTHER,
    RIDER,
    call,
    encoded,
    error_of,
    rig,
    rpc,
    state_of,
    text_of,
    with_answer,
    with_token,
)
from test_proxy_http_guard_refusals import SENTENCES, internal, together

from vetlayer.proxy import http_guard

PLAIN = call(_meta=FORMS)
ASKED = call(_meta=FORMS, requestState="s-1", inputResponses={"why": {"action": "accept"}})
SIZE = len(encoded(ASKED))
ONE = {"kept": SIZE}  # room for one such call
NO = {"action": "decline"}


def no_room(shop, message: dict = ASKED, who: str = OTHER) -> bool:
    return text_of(shop.send(message, who=who)) == SENTENCES["kept"]


def answered(state: str, answer: object = None) -> dict:
    """What a client sends after the person has answered: the call without what the server had."""
    return with_answer(PLAIN, state) if answer is None else with_answer(PLAIN, state, answer)


# The bound


def test_the_bound_is_64_mib():
    assert http_guard.GuardLimits().kept == 64 * 1024 * 1024


def test_a_call_over_the_bound_is_refused_and_nothing_of_it_is_kept():
    with rig(limits={"kept": 2 * SIZE - 1}) as shop:
        state = shop.ask(ASKED)
        for who in (RIDER, OTHER):  # the bound is one for all callers
            for _ in range(3):
                answer = shop.send(ASKED, who=who)
                assert text_of(answer) == SENTENCES["kept"]
                assert not any(made.encode() in answer.body for made in shop.secrets.made)
        first, second = shop.guard._callers.values()
        assert first.guard.drop_expired() == 1 and len(first.forms) == 1
        assert second.guard.drop_expired() == 0 and not second.forms
        assert shop.guard._kept.total == SIZE and shop.shop.ran == []
        shop.send(answered(state))
        assert shop.shop.ran == [ASKED]


def test_calls_that_fill_the_bound_exactly_are_asked_about():
    with rig(limits={"kept": 2 * SIZE}) as shop:
        shop.ask(ASKED)
        shop.ask(ASKED, who=OTHER)
        assert no_room(shop) and shop.guard._kept.total == 2 * SIZE


@pytest.mark.parametrize("own", [{"requestState": "s-1"}, {"inputResponses": {}}])
def test_either_of_the_two_counts(own):
    message = call(_meta=FORMS, **own)
    size = len(encoded(message))
    with rig(limits={"kept": size - 1}) as shop:
        assert no_room(shop, message)
    with rig(limits={"kept": size}) as shop:
        shop.ask(message)


def test_a_text_that_takes_more_room_here_than_in_the_request_counts_as_what_it_takes():
    message = call(_meta=FORMS, requestState="\u00e9" * 1000)
    body = json.dumps(message, ensure_ascii=False).encode()
    with rig(limits={"kept": 6000}) as shop:
        assert len(body) < 3000 and text_of(shop.send(body)) == SENTENCES["kept"]


def test_calls_with_nothing_of_the_server_need_no_room():
    with rig(limits={"kept": 0}) as shop:
        assert no_room(shop)
        shop.ask(PLAIN)
        shop.hold(call(_meta=NEW, requestState="s-1"))  # the client sends it again itself
        assert shop.guard._kept.total == 0


def test_many_at_once_do_not_get_the_same_room():
    with rig(limits={"kept": 3 * SIZE}) as shop:
        callers = iter([f"Authorization: Bearer rider-{number}" for number in range(12)])
        given = together(12, lambda: json.loads(shop.send(ASKED, who=next(callers)).body))
        held = [message["result"]["resultType"] == "input_required" for message in given]
        assert sum(held) == 3 and shop.guard._kept.total == 3 * SIZE


# The bytes are given back


def used(shop, state):
    shop.send(answered(state))
    assert shop.shop.ran == [ASKED]


def declined(shop, state):
    assert text_of(shop.send(answered(state, NO))) == SENTENCES["declined"]


def used_for_a_changed_call(shop, state):
    text_of(shop.send(with_answer(call({"ticket_id": 8}, _meta=FORMS), state)))


def sent_with_a_token(shop, state):
    assert text_of(shop.send(with_token(answered(state), "x"))) == SENTENCES["declined"]


def sent_with_another_message(shop, state):
    error_of(shop.send(rpc("ping", {"requestState": state})), 200)


def sent_with_headers_that_do_not_fit(shop, state):
    error_of(shop.send(answered(state), "Mcp-Method: ping"))


def pushed_out_by_forms(shop, state):
    for _ in range(31):
        shop.ask(PLAIN)
    assert no_room(shop)
    shop.ask(PLAIN)


def pushed_out_by_tokens(shop, state):
    for _ in range(31):
        shop.hold()
    assert no_room(shop)
    shop.hold()


def expired(shop, state):
    shop.clock.now += 299.5
    assert no_room(shop)
    shop.clock.now += 0.5


def answered_too_late(shop, state):
    shop.clock.now += 300.0
    assert text_of(shop.send(answered(state))) == SENTENCES["state"]
    assert shop.guard._kept.total == 0


@pytest.mark.parametrize(
    "end",
    [
        used,
        declined,
        used_for_a_changed_call,
        sent_with_a_token,
        sent_with_another_message,
        sent_with_headers_that_do_not_fit,
        pushed_out_by_forms,
        pushed_out_by_tokens,
        expired,
        answered_too_late,
    ],
)
def test_the_room_of_a_form_that_has_ended_is_free_again(end):
    with rig(limits=ONE) as shop:
        state = shop.ask(ASKED)
        assert no_room(shop)
        end(shop, state)
        shop.ask(ASKED, who=OTHER)
        assert shop.guard._kept.total == SIZE and no_room(shop)


def test_the_room_of_a_caller_that_is_dropped_is_free_again():
    with rig(limits=ONE | {"callers": 1}) as shop:
        shop.ask(ASKED)
        shop.clock.now += 300.0
        shop.hold(who=OTHER)  # it takes the place of the first
        assert len(shop.guard._callers) == 1 and shop.guard._kept.total == 0
        shop.ask(ASKED, who=OTHER)


def test_the_room_is_free_again_after_a_fault(monkeypatch):
    def fail(*args, **options):
        raise RuntimeError("zq")

    with rig(limits=ONE) as shop:
        for name in ("proposal", "_json_reply"):
            shop.hold()
            with monkeypatch.context() as patch:
                patch.setattr(http_guard, name, fail)
                shop.send(ASKED)
            assert shop.guard._kept.total == 0
        state = shop.ask(ASKED)
        with monkeypatch.context() as patch:
            patch.setattr(http_guard, "_says_yes", fail)
            assert internal(shop.send(answered(state)))
        assert shop.guard._kept.total == 0 and shop.shop.ran == []


def test_a_form_of_another_caller_keeps_its_room():
    with rig(limits=ONE) as shop:
        state = shop.ask(ASKED)
        assert text_of(shop.send(answered(state, NO), who=OTHER)) == SENTENCES["state"]
        assert no_room(shop)


def test_nothing_is_left_after_many_callers_with_every_end():
    with rig() as shop:

        def work() -> None:
            who = f"Authorization: Bearer rider-{threading.get_ident()}"
            chance = random.Random(who)
            for _ in range(25):
                state = shop.ask(ASKED, who=who)
                end = chance.randrange(3)
                if end:
                    shop.send(answered(state, None if end == 1 else NO), who=who)
                if chance.randrange(8) == 0:
                    shop.hold(who=who)

        together(8, work)
        forms = [form for caller in shop.guard._callers.values() for form in caller.forms]
        assert forms and shop.guard._kept.total == len(forms) * SIZE
        shop.clock.now += 300.0
        shop.ask(ASKED)
        assert shop.guard._kept.total == SIZE


# What is put back


def test_what_was_kept_is_put_back_to_the_letter():
    own = {
        "inputResponses": {
            "why": {"b": [1.0, 1, 1e22, -0.0, 10**30, None], "a": "\u00e9\U0001f6b2"}
        },
        "requestState": "s\u2028\\u0041",
    }
    with rig() as shop:
        shop.send(answered(shop.ask(call(_meta=FORMS, **own))))
        (ran,) = shop.shop.ran
        given = {name: ran["params"][name] for name in own}
        assert json.dumps(given) == json.dumps(own)


def test_a_yes_for_what_is_not_kept_any_more_runs_nothing():
    with rig() as shop:
        state = state_of(shop.send(ASKED))
        (caller,) = shop.guard._callers.values()
        (key,) = caller.forms
        assert shop.guard._kept.take(key) is not None
        assert text_of(shop.send(answered(state))) == SENTENCES["state"]
        assert caller.guard.drop_expired() == 0 and shop.shop.ran == []
