"""Calls the guard lets through, the events the recorder writes for them, and what the report
counts of them.

The first two tests try the keys at the top of one line. The lines are every combination of the
six keys of a message and of `x` and `_meta` at the top, with several values for `jsonrpc`, the
id, the method and `params`: 11,520 lines. Both tests decide only the 2,880 with `method`
exactly "tools/call", each by a fresh guard: 2,871 are refused, 5 forwarded, 2 held and 2
confirmed. In the second, only the 9 the guard does not refuse reach a recorder, each a fresh
`Recorder` handed the line with the guard's word and cause, as the stdio proxy hands it a
client's line. Of these 9, every call is recorded as a `request` event, but for one kind, held
here as it is so that no other kind joins it: a call of a tool that is not guarded, with an id
that is an int or a str and that pairing does not accept (2**31, -1, ""). The guard forwards it,
since a call of a tool that is not guarded needs an id that is a str or an int, not one that
pairing accepts (row 11 of the guard's specification), and the recorder writes an `other` event
for it. Three of the 5 forwarded calls are of this kind. A call with no id, or with an id that
is neither a str nor an int, is refused (`call_id`) and reaches no recorder. The recorder still
writes such a call as an `other` event; the report counts it through the guard's own count of
calls passed on, which the session ends with, and states it as a call passed on and not recorded
as one.

One line and a fresh recorder do not reach everything the recorder reads. The tests after them
take, in a whole session with one recorder of a proxy with the guard on, each route by which the
recorder writes a call the guard held, confirmed or forwarded as an `other` event: the event
carries the guard's word and no tool. A call held and confirmed is counted by the report as
passed on once, held once and confirmed once, whether both of its lines took the route or, for a
route by its id, only the first or only the confirmation: a route by params is taken by both
lines or by neither, for the guard refuses a confirmation whose params differ from the held
call's. On every route the call is one with no recorded response, even where the server
answered it: the recorder stops pairing the client's requests at the first line it writes as an
`other` event, and the index pairs a response only with a request. A call forwarded is counted
through the guard's count. The last tests run each route through the real stdio proxy: the
server runs the call once, and the report agrees.
"""

import itertools
import json
from pathlib import Path

import pytest
from guard_proxy_support import Session as ProxySession
from guard_proxy_support import config, line, stub_line
from guard_proxy_support import ping as proxy_ping
from recording import Session
from test_guard import ARGS, Tokens, hold, make
from test_proxy_guard_message_kinds import calls_upstream, report_of

from vetlayer.record import id_kind, parse_message

KEYS = ("jsonrpc", "id", "method", "params", "result", "error", "x", "_meta")
UNGUARDED = {"name": "get_tickets", "arguments": {}}
GUARDED = {"name": "delete_ticket", "arguments": ARGS}
CONFIRMING = "confirming"
VALUES: dict[str, list[object]] = {
    "jsonrpc": ["2.0", "1.0", 2, None],
    "id": [1, "a", None, 1.5, True, 2**31, -1, ""],
    "method": ["tools/call", "ping", None],
    "params": [UNGUARDED, GUARDED, CONFIRMING],
    "result": [{}],
    "error": [{"code": 1, "message": "no"}],
    "x": [1],
    "_meta": [{}],
}


def lines() -> list[dict]:
    found = []
    for size in range(len(KEYS) + 1):
        for keys in itertools.combinations(KEYS, size):
            for values in itertools.product(*(VALUES[key] for key in keys)):
                found.append(dict(zip(keys, values, strict=True)))
    return found


def decided(message: dict) -> tuple[bytes, object]:
    """The line as the client sent it, and the guard's decision. A confirmation carries the
    token of a call the guard held just before."""
    tokens = Tokens()
    made = make(tokens=tokens)
    if message.get("params") == CONFIRMING:
        hold(made, "delete_ticket", ARGS, request_id=99)
        arguments = {**ARGS, "confirm_token": tokens.token(0)}
        message = {**message, "params": {**GUARDED, "arguments": arguments}}
    data = json.dumps(message).encode() + b"\n"
    return data, made.decide_line(data, 1 << 20)


def recorded_kinds(directory: Path, data: bytes, decision: object) -> list[str]:
    session = Session(directory)
    told = {} if decision.guard is None else {"guard": decision.guard, "cause": decision.cause}
    session.recorder.message("client", parse_message(data), **told)
    session.close()
    skipped = ("session_start", "session_end", "guard")
    return [event["kind"] for event in session.events() if event["kind"] not in skipped]


def unguarded_without_a_readable_id(message: dict) -> bool:
    return message.get("params") == UNGUARDED and id_kind(message.get("id")) is None


def test_the_lines_reach_every_decision_of_a_call():
    found = lines()
    assert len(found) > 10_000
    calls = [message for message in found if message.get("method") == "tools/call"]
    assert {decided(message)[1].guard for message in calls} == {
        None,
        "held",
        "confirmed",
        "refused",
    }


def test_every_call_the_guard_lets_through_is_recorded_as_a_request(tmp_path: Path):
    through = []
    wrong = []
    for number, message in enumerate(lines()):
        if message.get("method") != "tools/call":
            continue
        data, decision = decided(message)
        if decision.guard == "refused":
            continue
        through.append(decision.guard)
        kinds = recorded_kinds(tmp_path / str(number), data, decision)
        if kinds != ["request"]:
            wrong.append((message, kinds))
    assert set(through) == {None, "held", "confirmed"}
    assert [message for message, _ in wrong if not unguarded_without_a_readable_id(message)] == []
    assert {json.dumps(message["id"]) if "id" in message else "absent" for message, _ in wrong} == {
        "-1",
        str(2**31),
        '""',
    }
    for message, kinds in wrong:
        assert kinds == ["other"], message


# The routes by which the recorder writes a call the guard let through as an `other` event

GAP_KIND = "other"
ROUTE_CLOSED = (
    "The recorder now writes this call as a request: the route {gap!r} is closed. Take it out of "
    "GAPS, or keep it as a call recorded as a request, and say so in this file's docstring."
)
LONG_KEYS = {f"k{number:03d}" + "x" * 246: number for number in range(300)}
# Per route: the id of the ping that opens the session, the ids of the two lines of a call when
# they take the route and when they do not, and the keys the route adds to params.
GAPS = {
    "an id of a str after an id of an int": {"routed": ("a", "b")},
    "an id of an int after an id of a str": {"ping": "p", "plain": ("q", "r")},
    "a look-alike of _meta in params: _Meta": {"params": {"_Meta": {}}},
    "a look-alike of _meta in params: _META": {"params": {"_META": {}}},
    "a look-alike of _meta in params: _me ta": {"params": {"_me ta": {}}},
    "a look-alike of _meta in params: _me-ta": {"params": {"_me-ta": {}}},
    "keys of params of more than 65,536 characters": {"params": LONG_KEYS},
}
FORMS = {"both": (True, True), "first": (True, False), "confirmation": (False, True)}
# A route by params is taken by both lines of a call or by neither: the guard refuses a
# confirmation whose params differ from the held call's (`other_arguments`).
BY_ID = [gap for gap in GAPS if "params" not in GAPS[gap]]
ROUTED_CALLS = [(gap, form) for gap in GAPS for form in (FORMS if gap in BY_ID else ["both"])]
# What the report says of a session whose one call the guard passed on is not recorded as one.
NOT_RECORDED = {
    "sessions_with_count": 1,
    "sessions_without_count": 0,
    "passed_on_by_guard": 1,
    "passed_on_recorded": 0,
    "not_recorded": 1,
    "recorded_beyond": 0,
}


def tools_call(name: str, arguments: dict, request_id: object, params: dict) -> dict:
    inner = {"name": name, "arguments": arguments, **params}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": inner}


def shaped(gap: str, place: int, routed: bool) -> tuple[object, dict]:
    """The id and the keys added to params of the first (0) or second (1) line of a call."""
    shape = GAPS[gap]
    if routed:
        return shape.get("routed", (2, 3))[place], shape.get("params", {})
    return shape.get("plain", (2, 3))[place], {}


def told(decision: object) -> dict:
    return {} if decision.guard is None else {"guard": decision.guard, "cause": decision.cause}


def client_events(session: Session) -> list[tuple[str, str | None]]:
    return [
        (event["kind"], event.get("guard"))
        for event in session.events()
        if event.get("from") == "client"
    ]


def a_session(directory: Path, gap: str, form: str | None) -> Session:
    """A ping, then a call: with a `form`, a guarded call held and confirmed, whose lines take
    the route as the form says; without one, an unguarded call that takes it. Each line is
    decided by the guard and handed to one recorder, one of a proxy with the guard on, and the
    session ends with the guard's count, as the stdio proxy writes it."""
    tokens = Tokens()
    made = make(tokens=tokens)
    session = Session(directory, token_param="confirm_token", guarded_tools=["delete_ticket"])
    ping_id = GAPS[gap].get("ping", 1)
    ping = {"jsonrpc": "2.0", "id": ping_id, "method": "ping"}
    assert made.decide(ping).kind == "forward"
    session.recorder.message("client", ping)
    session.recorder.message("server", {"jsonrpc": "2.0", "id": ping_id, "result": {}})
    if form is None:
        request_id, params = shaped(gap, 0, True)
        unguarded = tools_call("get_tickets", {}, request_id, params)
        decision = made.decide(unguarded)
        assert decision.kind == "forward"
        session.recorder.message("client", unguarded, **told(decision))
    else:
        first_routed, second_routed = FORMS[form]
        request_id, params = shaped(gap, 0, first_routed)
        first = tools_call("delete_ticket", ARGS, request_id, params)
        decision = made.decide(first)
        assert decision.guard == "held"
        session.recorder.message("client", first, **told(decision))
        request_id, params = shaped(gap, 1, second_routed)
        arguments = {**ARGS, "confirm_token": tokens.token(0)}
        second = tools_call("delete_ticket", arguments, request_id, params)
        decision = made.decide(second)
        assert decision.guard == "confirmed"
        session.recorder.message("client", second, **told(decision))
    session.close(guard_passed_on=made.forwarded_calls)
    return session


def counted(data: dict) -> dict:
    """What the report counts of the guard's calls."""
    found = data["guard"]
    return {
        "passed on": data["totals"]["tool_calls"],
        "no response": data["totals"]["no_response"],
        "held": found["held"],
        "confirmed": found["confirmed"],
        "refused": found["refused"],
        "outside": found.get("outside_requests"),
        "guard count": found.get("guard_count"),
    }


@pytest.mark.parametrize(("gap", "form"), ROUTED_CALLS)
def test_a_call_held_and_confirmed_by_any_route_is_passed_on_held_and_confirmed_once(
    tmp_path, gap, form
):
    session = a_session(tmp_path, gap, form)
    kinds = [GAP_KIND if routed else "request" for routed in FORMS[form]]
    expected = [("request", None), (kinds[0], "held"), (kinds[1], "confirmed")]
    assert client_events(session) == expected, ROUTE_CLOSED.format(gap=gap)
    first_routed, second_routed = FORMS[form]
    assert counted(report_of(tmp_path)) == {
        "passed on": 1,
        "no response": 1,
        "held": 1,
        "confirmed": 1,
        "refused": 0,
        "outside": {"held": int(first_routed), "confirmed": int(second_routed)},
        "guard count": None,
    }


@pytest.mark.parametrize("gap", [gap for gap in GAPS if gap not in BY_ID])
@pytest.mark.parametrize("routed", [0, 1])
def test_a_route_by_params_on_one_line_of_a_call_only_is_refused_by_the_guard(gap, routed):
    tokens = Tokens()
    made = make(tokens=tokens)
    params = GAPS[gap]["params"]
    first = tools_call("delete_ticket", ARGS, 2, params if routed == 0 else {})
    assert made.decide(first).guard == "held"
    arguments = {**ARGS, "confirm_token": tokens.token(0)}
    decision = made.decide(tools_call("delete_ticket", arguments, 3, params if routed else {}))
    assert (decision.guard, decision.cause) == ("refused", "other_arguments")


@pytest.mark.parametrize("gap", GAPS)
def test_an_unguarded_call_by_any_route_is_stated_as_passed_on_and_not_recorded(tmp_path, gap):
    session = a_session(tmp_path, gap, None)
    assert client_events(session) == [("request", None), (GAP_KIND, None)]
    assert counted(report_of(tmp_path)) == {
        "passed on": 0,
        "no response": 0,
        "held": 0,
        "confirmed": 0,
        "refused": 0,
        "outside": None,
        "guard count": NOT_RECORDED,
    }


@pytest.mark.parametrize("request_id", [2**31, -1, ""])
def test_an_unguarded_call_whose_id_pairing_does_not_accept_is_stated_as_not_recorded(
    tmp_path, request_id
):
    made = make()
    session = Session(tmp_path, token_param="confirm_token", guarded_tools=["delete_ticket"])
    message = tools_call("get_tickets", {}, request_id, {})
    decision = made.decide(message)
    assert decision.kind == "forward"
    session.recorder.message("client", message, **told(decision))
    session.close(guard_passed_on=made.forwarded_calls)
    assert client_events(session) == [(GAP_KIND, None)]
    assert counted(report_of(tmp_path))["guard count"] == NOT_RECORDED


# Through the real stdio proxy


def proxied(tmp_path: Path, gap: str, form: str | None) -> tuple[ProxySession, dict]:
    """The session of `a_session` through the real stdio proxy; the proxy's session and what
    the report says of it."""
    ping_id = GAPS[gap].get("ping", 1)
    with ProxySession(tmp_path, config()) as session:
        session.passes(line(proxy_ping(ping_id)), stub_line(ping_id, "ping"))
        if form is None:
            request_id, params = shaped(gap, 0, True)
            data = line(tools_call("get_tickets", {}, request_id, params))
            session.passes(data, stub_line(request_id, "tools/call"))
        else:
            first_routed, second_routed = FORMS[form]
            request_id, params = shaped(gap, 0, first_routed)
            token = session.held(
                line(tools_call("delete_ticket", ARGS, request_id, params)), (request_id)
            )
            request_id, params = shaped(gap, 1, second_routed)
            arguments = {**ARGS, "confirm_token": token}
            session.passes_rewritten(
                line(tools_call("delete_ticket", arguments, request_id, params)),
                line(tools_call("delete_ticket", ARGS, request_id, params)),
                stub_line(request_id, "tools/call"),
            )
        session.finish()
    return session, report_of(session.directory)


@pytest.mark.parametrize(("gap", "form"), ROUTED_CALLS)
def test_through_the_proxy_the_server_runs_the_call_once_and_the_report_agrees(tmp_path, gap, form):
    session, data = proxied(tmp_path, gap, form)
    ran = [
        message
        for message in calls_upstream(session)
        if message["params"]["name"] == ("delete_ticket")
    ]
    assert len(ran) == 1 and "confirm_token" not in json.dumps(ran)
    first_routed, second_routed = FORMS[form]
    assert counted(data) == {
        "passed on": 1,
        "no response": 1,
        "held": 1,
        "confirmed": 1,
        "refused": 0,
        "outside": {"held": int(first_routed), "confirmed": int(second_routed)},
        "guard count": None,
    }


@pytest.mark.parametrize("gap", GAPS)
def test_through_the_proxy_an_unguarded_call_runs_once_and_is_stated_as_not_recorded(tmp_path, gap):
    session, data = proxied(tmp_path, gap, None)
    assert len(calls_upstream(session)) == 1
    assert counted(data)["guard count"] == NOT_RECORDED
