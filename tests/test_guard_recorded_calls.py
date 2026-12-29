"""Calls the guard lets through, and the events the recorder writes for them.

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
is neither a str nor an int, is refused (`call_id`) and reaches no recorder.

One line and a fresh recorder do not reach everything the recorder reads. The tests after them
pin known gaps in a whole session with one recorder of a proxy with the guard on: calls that the
guard holds and confirms, or forwards, and that the recorder writes as `other` events, so that
the report counts them as neither passed on, held nor confirmed. Each pin asserts what is
recorded today, which is no wanted behavior: the kind and the guard's word of each event of the
client, the calls the report counts as passed on, and the whole of the report's guard section.
So a pin fails when the recorder writes such a call as another kind, when the report counts it
as a call passed on, held or confirmed, and when the report counts the guard's `held` or
`confirmed` on these events in any number of its guard section, among the lines refused outside
calls or as a number of its own.
"""

import itertools
import json
from pathlib import Path

import pytest
from recording import Session
from test_guard import ARGS, Tokens, hold, make
from test_proxy_guard_message_kinds import report_of

from vetlayer.record import id_kind, parse_message

GAP_KIND = "other"  # what the recorder writes for each call of a known gap below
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


# Known gaps in a whole session: what the guard lets through and the recorder writes as `other`

GAP_FIXED = (
    "The recorder now writes this call as a request: the known gap {gap!r} is closed. Rewrite "
    "this test as one of a call recorded as a request and counted in the report, and take the "
    "gap out of this file's docstring."
)
REPORT_CHANGED = (
    "The report's count of calls passed on, or its guard section, changed for the known gap "
    "{gap!r}. If the report now counts this call as passed on, held or confirmed, the gap is "
    "closed: rewrite this test as one of a call recorded as a request and counted in the report, "
    "and take the gap out of this file's docstring. Otherwise update NOTHING_COUNTED to what the "
    "report now says of a session where no call is counted."
)
NOTHING_COUNTED = {
    "passed on": 0,
    "guard": {
        "sessions": 1,
        "held": 0,
        "confirmed": 0,
        "refused": 0,
        "tools": [],
        "refused_by_cause": [],
        "refused_outside_calls": [],
        "never_confirmed": {"held": 0, "never_confirmed": 0, "without_hash": 0, "tools": []},
        "writes_not_guarded": {"guard_on": [], "guard_off": []},
        "guarded_not_listed": {
            "sessions": 0,
            "sessions_without_tool_list": 1,
            "tools": [],
            "more_tools": 0,
        },
    },
}
LONG_KEYS = {f"k{number:03d}" + "x" * 246: number for number in range(300)}
GAPS = {
    "an id of a str after an id of an int": {"ids": ("a", "b")},
    "an id of an int after an id of a str": {"ping": "p"},
    "a look-alike of _meta in params: _Meta": {"params": {"_Meta": {}}},
    "a look-alike of _meta in params: _META": {"params": {"_META": {}}},
    "a look-alike of _meta in params: _me ta": {"params": {"_me ta": {}}},
    "a look-alike of _meta in params: _me-ta": {"params": {"_me-ta": {}}},
    "keys of params of more than 65,536 characters": {"params": LONG_KEYS},
}


def tools_call(name: str, arguments: dict, request_id: object, params: dict) -> dict:
    inner = {"name": name, "arguments": arguments, **params}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": inner}


def told(decision: object) -> dict:
    return {} if decision.guard is None else {"guard": decision.guard, "cause": decision.cause}


def client_events(session: Session) -> list[tuple[str, str | None]]:
    return [
        (event["kind"], event.get("guard"))
        for event in session.events()
        if event.get("from") == "client"
    ]


def report_numbers(directory: Path) -> dict[str, object]:
    """What the report says of the session: the calls passed on, and the whole of its guard
    section, so that a number of the guard that changes, or a number the section gains, shows."""
    data = report_of(directory)
    return {"passed on": data["totals"]["tool_calls"], "guard": data["guard"]}


def a_session(directory: Path, gap: str, guarded: bool) -> Session:
    """A ping, with the id 1 unless the gap names another, then the call: held and confirmed
    when its tool is guarded, forwarded when it is not. Each line is decided by the guard and
    handed to one recorder, one of a proxy with the guard on."""
    shape = GAPS[gap]
    first_id, second_id = shape.get("ids", (2, 3))
    params = shape.get("params", {})
    tokens = Tokens()
    made = make(tokens=tokens)
    session = Session(directory, token_param="confirm_token", guarded_tools=["delete_ticket"])
    ping_id = shape.get("ping", 1)
    ping = {"jsonrpc": "2.0", "id": ping_id, "method": "ping"}
    assert made.decide(ping).kind == "forward"
    session.recorder.message("client", ping)
    session.recorder.message("server", {"jsonrpc": "2.0", "id": ping_id, "result": {}})
    if guarded:
        first = tools_call("delete_ticket", ARGS, first_id, params)
        decision = made.decide(first)
        assert decision.guard == "held"
        session.recorder.message("client", first, **told(decision))
        arguments = {**ARGS, "confirm_token": tokens.token(0)}
        second = tools_call("delete_ticket", arguments, second_id, params)
        decision = made.decide(second)
        assert decision.guard == "confirmed"
        session.recorder.message("client", second, **told(decision))
    else:
        unguarded = tools_call("get_tickets", {}, first_id, params)
        decision = made.decide(unguarded)
        assert decision.kind == "forward"
        session.recorder.message("client", unguarded, **told(decision))
    session.close()
    return session


@pytest.mark.parametrize("gap", GAPS)
def test_known_gap_a_held_and_confirmed_call_is_recorded_as_other_events(tmp_path, gap):
    session = a_session(tmp_path, gap, guarded=True)
    expected = [("request", None), (GAP_KIND, "held"), (GAP_KIND, "confirmed")]
    assert client_events(session) == expected, GAP_FIXED.format(gap=gap)
    assert report_numbers(tmp_path) == NOTHING_COUNTED, REPORT_CHANGED.format(gap=gap)


@pytest.mark.parametrize("gap", GAPS)
def test_known_gap_a_forwarded_unguarded_call_is_recorded_as_an_other_event(tmp_path, gap):
    session = a_session(tmp_path, gap, guarded=False)
    expected = [("request", None), (GAP_KIND, None)]
    assert client_events(session) == expected, GAP_FIXED.format(gap=gap)
    assert report_numbers(tmp_path) == NOTHING_COUNTED, REPORT_CHANGED.format(gap=gap)
