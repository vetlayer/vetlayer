"""The form of the guard over HTTP: every way it can be answered but the one that confirms. None
runs the call, and the guard's own token is nowhere."""

import json
import threading

import pytest
from http_guard_support import (
    CAPABILITIES,
    FORMS,
    NEW,
    OTHER,
    SESSION,
    VERSION,
    YES,
    call,
    error_of,
    meta,
    rig,
    rpc,
    send,
    state_of,
    text_of,
    with_answer,
    with_token,
)
from http_proxy_support import forms
from test_proxy_http_guard_refusals import SENTENCES, internal, together

from vetlayer.guard import REFUSALS, Guard
from vetlayer.proxy import http_guard

PREFIX = "vetlayer-confirm:"
FORM_CALL = call(_meta=FORMS)
CONFIRM = {
    "type": "object",
    "properties": {
        "confirm": {"type": "boolean", "title": "Run this call", "default": False},
    },
    "required": ["confirm"],
}


def refused(shop, message: dict, *headers: str, **who) -> str:
    """The sentence a request gets that must not reach the server."""
    said = text_of(shop.send(message, *headers, **who))
    assert shop.shop.ran == []
    return said


def sentence(key: str) -> str:
    return SENTENCES[key]


# The two that are required


def test_the_state_of_a_form_is_no_confirmation_token():
    """The person never answers. An agent has the state, and the name of the token parameter
    from the refusals and the docs."""
    with rig() as shop:
        for present in (lambda state: state, lambda state: state.removeprefix(PREFIX)):
            state = shop.ask()
            for meta_ in (FORMS, NEW, None):
                message = call(_meta=meta_) if meta_ else call()
                refused(shop, with_token(message, present(state)))
        assert shop.shop.ran == []


def test_the_token_of_the_guard_is_in_no_byte_the_client_gets_with_a_form(monkeypatch):
    tokens = []
    real = Guard._issue
    monkeypatch.setattr(Guard, "_issue", lambda guard: tokens.append(made := real(guard)) or made)
    with rig() as shop:
        got = []
        for answer in (YES, {"action": "decline"}, {"action": "accept", "content": {}}):
            first = shop.send(FORM_CALL)
            got.append(first)
            got.append(shop.send(with_answer(FORM_CALL, state_of(first), answer)))
    assert len(tokens) == 4, "one for each form, and the one of the look before the question"
    for answer in got:
        told = answer.body + repr(answer.headers).encode()
        assert not any(form in told for token in tokens for form in forms(token))


# What the client is asked


def test_the_form_has_the_proposal_and_one_box():
    with rig() as shop:
        message = call({"ticket_id": 7, "note": "a\nTool: x"}, number="n-1", _meta=FORMS)
        answer = shop.send(message)
        assert answer.all("content-type") == ["application/json"]
        told = json.loads(answer.body)
        state = told["result"].pop("requestState")
        assert state.startswith(PREFIX) and len(state) == len(PREFIX) + 43
        text = (
            "VetLayer is holding this call until you confirm it.\n\nProposal:\n"
            '  Tool: delete_ticket\n  "ticket_id": 7\n  "note": "a\\nTool: x"'
        )
        params = {"mode": "form", "message": text, "requestedSchema": CONFIRM}
        asked = {"vetlayer-confirm": {"method": "elicitation/create", "params": params}}
        assert told == {
            "jsonrpc": "2.0",
            "id": "n-1",
            "result": {"resultType": "input_required", "inputRequests": asked},
        }
        assert shop.shop.ran == []


@pytest.mark.parametrize("declared", [{"form": {}}, {}, {"form": {}, "url": {}}])
def test_a_client_that_takes_forms_is_asked_with_one(declared):
    with rig() as shop:
        shop.ask(call(_meta=meta(declared)))


@pytest.mark.parametrize(
    "given",
    [
        NEW,
        meta({"url": {}}),
        meta({"form": None}),
        meta(True),
        {CAPABILITIES: FORMS[CAPABILITIES]},
        FORMS | {VERSION: None},
    ],
)
def test_any_other_client_gets_the_token(given):
    with rig() as shop:
        shop.hold(call(_meta=given))


# The answers that do not confirm


def yes(**content) -> dict:
    return {"action": "accept", "content": content}


@pytest.mark.parametrize(
    "answer",
    [
        {"action": "decline"},
        {"action": "cancel"},
        {"action": "decline", "content": {"confirm": True}},
        {"action": "cancel", "content": {"confirm": True}},
        {"action": "Accept", "content": {"confirm": True}},
        {"action": ["accept"], "content": {"confirm": True}},
        {"content": {"confirm": True}},
        {"action": "accept"},
        {"action": "accept", "content": None},
        {"action": "accept", "content": [True]},
        {"action": "accept", "content": True},
        yes(),
        yes(confirm=False),
        yes(confirm="true"),
        yes(confirm=1),
        yes(confirm=1.0),
        yes(confirm=[True]),
        yes(confirm=None),
        yes(Confirm=True),
        yes(confirm=True, other=True),
        None,
        True,
        [],
        [YES],
        "accept",
    ],
)
def test_an_answer_that_is_not_a_clear_yes_declines(answer):
    with rig() as shop:
        state = shop.ask()
        assert refused(shop, with_answer(FORM_CALL, state, answer)) == sentence("declined")
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


def test_a_yes_beside_another_answer_declines():
    with rig() as shop:
        state = shop.ask()
        message = with_answer(FORM_CALL, state, YES, another=YES)
        assert refused(shop, message) == sentence("declined")
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


@pytest.mark.parametrize("answers", [None, {}, [], {"another": YES}, "vetlayer-confirm"])
def test_a_state_without_its_answer_declines(answers):
    with rig() as shop:
        state = shop.ask()
        params = {**FORM_CALL["params"], "requestState": state, "inputResponses": answers}
        assert refused(shop, {**FORM_CALL, "params": params}) == sentence("declined")
        del params["inputResponses"]
        assert refused(shop, {**FORM_CALL, "params": params}) == sentence("state")


@pytest.mark.parametrize("token", ["x", None, "a token"])
def test_a_state_together_with_a_token_declines_both(token):
    with rig() as shop:
        state = shop.ask()
        real = shop.hold() if token == "a token" else None
        message = with_token(with_answer(FORM_CALL, state), real or token)
        assert refused(shop, message) == sentence("declined")
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")
        if real:
            assert refused(shop, with_token(call(), real)) == REFUSALS["used"]


def test_a_declined_proposal_is_spent_in_the_guard_too():
    with rig() as shop:
        state = shop.ask()
        (caller,) = shop.guard._callers.values()
        assert caller.guard.drop_expired() == 1
        shop.send(with_answer(FORM_CALL, state, {"action": "decline"}))
        assert caller.guard.drop_expired() == 0 and not caller.forms


@pytest.mark.parametrize(
    "changed",
    [
        call({"ticket_id": 8}, _meta=FORMS),
        call({"ticket_id": True}, _meta=FORMS),
        call({}, _meta=FORMS),
        call(_meta=FORMS, task={}),
        call(name="post_tickets", _meta=FORMS),
    ],
)
def test_a_yes_for_a_call_that_changed_runs_nothing(changed):
    with rig(tools=("delete_ticket", "post_tickets")) as shop:
        state = shop.ask()
        said = refused(shop, with_answer(changed, state))
        assert said in (REFUSALS["other_arguments"], REFUSALS["other_tool"])
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


@pytest.mark.parametrize("arguments", [[7], None, "x"])
def test_a_yes_for_a_call_whose_arguments_are_no_object_declines(arguments):
    with rig() as shop:
        state = shop.ask()
        message = with_answer(FORM_CALL, state)
        message["params"]["arguments"] = arguments
        assert refused(shop, message) == sentence("declined")


# A state that is not open


def test_a_state_works_once():
    with rig() as shop:
        state = shop.ask()
        shop.send(with_answer(call({"ticket_id": 8}, _meta=FORMS), state))
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


def test_the_state_of_another_caller_is_refused_and_stays_open_for_its_own():
    with rig() as shop:
        state = shop.ask()
        shop.ask(who=SESSION)
        for who in (OTHER, SESSION):
            assert refused(shop, with_answer(FORM_CALL, state), who=who) == sentence("state")
        said = refused(shop, with_answer(FORM_CALL, state), who=None)
        assert said == sentence("anonymous")
        changed = with_answer(call({}, _meta=FORMS), state)
        assert refused(shop, changed) == REFUSALS["other_arguments"], "another caller spent it"


def test_an_expired_state_is_refused():
    with rig() as shop:
        state = shop.ask()
        shop.clock.now += 300.0
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


def test_a_restart_forgets_every_state():
    with rig() as shop:
        state = shop.ask()
    with rig() as shop:
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")
        assert shop.shop.questions == []


@pytest.mark.parametrize("end", ["", "x", "A" * 43])
def test_a_state_that_was_never_given_is_refused(end):
    with rig() as shop:
        shop.ask()
        assert refused(shop, with_answer(FORM_CALL, PREFIX + end)) == sentence("state")


def test_the_oldest_of_33_states_is_gone():
    with rig() as shop:
        states = [shop.ask() for _ in range(33)]
        (caller,) = shop.guard._callers.values()
        assert len(caller.forms) == 32
        assert refused(shop, with_answer(FORM_CALL, states[0])) == sentence("state")
        said = refused(shop, with_answer(call({}, _meta=FORMS), states[1]))
        assert said == REFUSALS["other_arguments"]


def test_what_is_kept_for_a_caller_does_not_outlast_its_proposals():
    with rig() as shop:
        for _ in range(3):
            shop.ask(call(_meta=FORMS, requestState="s-1"))
        shop.clock.now += 300.0
        shop.ask()
        (caller,) = shop.guard._callers.values()
        assert len(caller.forms) == 1


def test_a_token_as_a_state_is_no_state():
    with rig() as shop:
        token = shop.hold()
        assert refused(shop, with_answer(call(), PREFIX + token)) == sentence("state")
        # Without the prefix it is a state of the server's, and the answer belongs nowhere.
        assert refused(shop, with_answer(call(), token)) == sentence("misplaced")


def test_one_state_on_two_connections_at_once_runs_the_call_at_most_once():
    with rig() as shop:
        for number in range(200):
            message = call({"ticket_id": number}, _meta=FORMS)
            confirmed = with_answer(message, shop.ask(message))
            together(2, lambda sent=confirmed: send(shop.port, sent).status)
            assert len(shop.shop.ran) <= number + 1
        ran = [message["params"]["arguments"]["ticket_id"] for message in shop.shop.ran]
        assert len(ran) == len(set(ran))


# What belongs to the layer never reaches the server


def carried(message: dict, **params) -> dict:
    return {**message, "params": {**message.get("params", {}), **params}}


ANSWERED = {"vetlayer-confirm": YES}


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize(
    "message",
    [
        rpc("resources/read", {"uri": "bike://1"}),
        rpc("prompts/get", {"name": "greet"}),
        rpc("ping"),
        call(name="get_ticket"),
    ],
)
def test_a_state_or_an_answer_on_anything_else_is_refused(message, known):
    with rig() as shop:
        state = shop.ask() if known else PREFIX + "x"
        for more in (
            {"requestState": state},
            {"requestState": state, "inputResponses": ANSWERED},
            {"inputResponses": ANSWERED},
            {"inputResponses": {**ANSWERED, "another": YES}},
            {"request_state": state},
            {"arguments": {"note": state}},
        ):
            answer = shop.send(carried(message, **more))
            if message["method"] == "tools/call":
                assert text_of(answer) == sentence("misplaced")
            else:
                assert error_of(answer, 200) == (1, -32600, sentence("misplaced"))
        for batch in (
            [carried(message, requestState=state)],
            [rpc("ping"), [carried(message, inputResponses=ANSWERED)]],
        ):
            assert error_of(shop.send(batch)) == (None, -32600, sentence("misplaced"))
        assert (shop.shop.ran, shop.shop.others) == ([], [])


def test_a_state_that_anything_else_carries_is_spent():
    with rig() as shop:
        for message, name in (
            (rpc("ping"), "requestState"),
            (call(name="get_ticket"), "requestState"),
            (FORM_CALL, "request_state"),
        ):
            state = shop.ask()
            shop.send(carried(message, **{name: state}))
            assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


def test_a_state_that_is_spent_like_that_leaves_no_proposal():
    with rig() as shop:
        state = shop.ask()
        (caller,) = shop.guard._callers.values()
        assert caller.guard.drop_expired() == 1
        shop.send(carried(rpc("ping"), requestState=state))
        assert caller.guard.drop_expired() == 0 and not caller.forms


@pytest.mark.parametrize("place", ["params", "arguments"])
def test_a_yes_with_a_second_state_beside_its_own_is_refused_and_spends_both(place):
    with rig() as shop:
        first, second = shop.ask(), shop.ask()
        message = with_answer(FORM_CALL, first)
        if place == "params":
            message = carried(message, another=second)
        else:
            arguments = {**message["params"]["arguments"], "note": second}
            message = carried(message, arguments=arguments)
        assert refused(shop, message) == sentence("misplaced")
        for state in (first, second):
            assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


@pytest.mark.parametrize("server_state", [{}, {"requestState": "s-1"}, {"requestState": None}])
def test_an_answer_of_the_layer_without_its_state_is_refused(server_state):
    with rig() as shop:
        shop.ask()
        for answers in (ANSWERED, {**ANSWERED, "another": YES}):
            message = carried(FORM_CALL, inputResponses=answers, **server_state)
            assert refused(shop, message) == sentence("misplaced")


def test_a_state_that_comes_with_headers_that_do_not_fit_is_spent():
    with rig() as shop:
        state = shop.ask()
        answer = shop.send(with_answer(FORM_CALL, state), "Mcp-Name: get_ticket")
        assert error_of(answer)[1] == -32020
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


# What the server had asked itself


def test_what_the_server_asked_is_part_of_the_proposal_and_bound():
    with rig() as shop:
        own = {"requestState": "s-1", "inputResponses": {"why": {"action": "accept"}}}
        message = carried(FORM_CALL, **own)
        answer = shop.send(message)
        text = json.loads(answer.body)["result"]["inputRequests"]["vetlayer-confirm"]["params"][
            "message"
        ]
        assert '  "requestState": "s-1"' in text and '"why"' in text
        # The client cannot send it another way: its `requestState` is now the layer's.
        said = refused(shop, with_answer(FORM_CALL, state_of(answer), YES, why={}))
        assert said == sentence("declined")


# Faults


def test_a_form_that_cannot_be_made_leaves_no_proposal(monkeypatch):
    def fail(*args, **options):
        raise RuntimeError("zq")

    with rig() as shop:
        shop.hold()
        monkeypatch.setattr(http_guard, "proposal", fail)
        assert internal(shop.send(FORM_CALL))
        (caller,) = shop.guard._callers.values()
        assert caller.guard.drop_expired() == 1 and not caller.forms


def test_a_fault_while_an_answer_is_read_is_a_refusal(monkeypatch):
    def fail(*args, **options):
        raise RuntimeError("zq")

    with rig() as shop:
        state = shop.ask()
        monkeypatch.setattr(http_guard, "_says_yes", fail)
        assert internal(shop.send(with_answer(FORM_CALL, state)))
        (caller,) = shop.guard._callers.values()
        assert caller.guard.drop_expired() == 0
        monkeypatch.undo()
        assert refused(shop, with_answer(FORM_CALL, state)) == sentence("state")


def test_many_callers_with_forms_at_once_get_a_state_each():
    with rig() as shop:
        lock, numbers = threading.Lock(), iter(range(100))

        def work() -> str:
            with lock:
                number = next(numbers)
            return shop.ask(who=f"Authorization: Bearer rider-{number}")

        assert len(set(together(40, work))) == 40
        assert len(shop.guard._callers) == 40
