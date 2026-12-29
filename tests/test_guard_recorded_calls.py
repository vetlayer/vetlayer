"""What the guard lets through as a call is a call to the recorder.

Every single line with `method` exactly "tools/call" that the guard forwards, holds or confirms
should be recorded as a `request` event: otherwise the report shows a call that ran as one that
was not passed on, or never confirmed. The lines are every combination of the six keys of a
message and of `x` and `_meta` at the top, with several values for `jsonrpc`, the id, the method
and `params`, each decided by the guard and handed to a real `Recorder` as the stdio proxy hands
it a client's line, with the guard's word and cause.

One kind of line is not recorded as a request, and is held here as it is so that no other kind
joins it: a call of a tool that is not guarded, with no id or with an id that pairing does not
accept. The guard forwards it, since such a call needs no readable id (row 11 of the guard's
specification), and the recorder writes a `notification` event for it without an id, an `other`
event with one.
"""

import itertools
import json
from pathlib import Path

from recording import Session
from test_guard import ARGS, Tokens, hold, make

from vetlayer.record import id_kind, parse_message

KEYS = ("jsonrpc", "id", "method", "params", "result", "error", "x", "_meta")
UNGUARDED = {"name": "get_tickets", "arguments": {}}
GUARDED = {"name": "delete_ticket", "arguments": ARGS}
CONFIRMING = "confirming"
VALUES: dict[str, list[object]] = {
    "jsonrpc": ["2.0", "1.0", 2, None],
    "id": [1, "a", None, 1.5, True, 2**31, ""],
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
        "absent",
        "null",
        "1.5",
        "true",
        str(2**31),
        '""',
    }
    for message, kinds in wrong:
        assert kinds == (["other"] if "id" in message else ["notification"]), message
