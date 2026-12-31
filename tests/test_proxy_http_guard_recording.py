"""With the guard on, the recording beside the HTTP proxy says what the guard decided about each
request of the client, and who can cause a recording stays as it was. Every test runs a layer with
a guard in front of the scripted bike shop and reads the files after the layer has ended."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from http_guard_support import (
    FORMS,
    JSON,
    OTHER,
    RIDER,
    SESSION,
    call,
    encoded,
    rig,
    rpc,
    tool,
    with_answer,
    with_token,
)
from http_proxy_support import TRAILS, ask, closed_by_peer, post, reply, sent
from http_trail_support import recordings

from vetlayer import record
from vetlayer.guard import Guard
from vetlayer.proxy import http_guard

FORM_CALL = call(_meta=FORMS)
NO = {"action": "decline"}


def written(directory: Path) -> list[dict]:
    """The events of every recording, file by file."""
    return [event for events in recordings(directory) for event in events]


def decisions(directory: Path) -> list[tuple]:
    """What the guard decided, in the order of the events: the word and the cause."""
    guarded = ("request", "other", "notification")
    return [
        (event["guard"], event.get("cause"))
        for event in sorted(written(directory), key=lambda event: event["t"])
        if "guard" in event and event["kind"] in guarded
    ]


def last_answer(directory: Path) -> str | None:
    """Who sent the event after the last decision, when that is a response."""
    events = sorted(written(directory), key=lambda event: event["t"])
    found = [
        i for i, event in enumerate(events) if "guard" in event and event["kind"] != "session_start"
    ]
    after = events[found[-1] + 1]
    return after.get("from") if after["kind"] == "response" else None


def known(shop) -> None:
    """The server accepts a caller, and the guard has a place for it."""
    shop.hold()


def listing(shop, *tools: dict) -> None:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"tools": list(tools)}}).encode()
    shop.shop.answers["tools/list"] = reply("200 OK", JSON, body=body)
    shop.send(rpc("tools/list"))


# The sentences of the layer


@dataclass
class Scene:
    """What a client does, and what is recorded of the last request: the word and the cause,
    and whether the layer answered it with a response that has an id."""

    run: Callable
    cause: str | None
    answered: bool = True
    word: str = "refused"
    options: dict = field(default_factory=dict)


def body_(shop) -> None:
    known(shop)
    shop.send(call(), "Content-Encoding: gzip")


def names(shop) -> None:
    known(shop)
    shop.send(rpc("ping", {"arguments": {f"{n:08d}": 0 for n in range(8200)}}))


def message(shop) -> None:
    known(shop)
    shop.send({"message": call()})


def keys(shop) -> None:
    known(shop)
    shop.send(rpc("ping", {"__proto__": {}}))


def lines(shop) -> None:
    known(shop)
    shop.send(b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":[\n{"method":1}\n]}}')


def query(shop) -> None:
    known(shop)
    target = "/mcp?method=tools/call&params[name]=delete_ticket"
    ask(shop.port, post(target, RIDER, JSON, body=encoded(rpc("ping"))))


def values(shop) -> None:
    known(shop)
    shop.send(rpc("ping", {"a": [0] * 200_100}))


def headers(shop) -> None:
    known(shop)
    shop.send(call(), "Mcp-Method: tools/list")


def two_callers(shop) -> None:
    shop.send(rpc("ping"), RIDER, RIDER, who=None)  # the server accepts the pair
    shop.send(call(), RIDER, RIDER, who=None)


def anonymous(shop) -> None:
    shop.send(call(), who=None)


def not_accepted(shop) -> None:
    shop.send(rpc("ping"))  # the server accepts the caller, the guard has not met it
    shop.shop.question = reply("500 Internal Server Error", body=b"zq")
    shop.send(call())


def full(shop) -> None:
    known(shop)  # takes the only place
    shop.send(rpc("ping"), who=OTHER)
    shop.send(call(), who=OTHER)


def kept(shop) -> None:
    shop.send(call(_meta=FORMS, requestState="s-1"))


def declined(shop) -> None:
    state = shop.ask()
    shop.send(with_answer(FORM_CALL, state, NO))


def state(shop) -> None:
    given = shop.ask()
    shop.send(with_answer(FORM_CALL, given))
    shop.send(with_answer(FORM_CALL, given))


def not_recorded(shop) -> None:
    """The queue of the recording does not take the call."""
    known(shop)
    trail = TRAILS[-1]
    trail.submit, real = (lambda job, always: False), trail.submit
    shop.send(call())
    trail.submit = real


def misplaced(shop) -> None:
    known(shop)
    shop.send(rpc("ping", {"requestState": "vetlayer-confirm:zq"}))


SENTENCES = {
    "body": Scene(body_, "unreadable", answered=False),
    "names": Scene(names, "unreadable", answered=False),
    "message": Scene(message, "not_a_message", answered=False),
    "keys": Scene(keys, "unsafe_key"),
    "lines": Scene(lines, "unreadable"),
    "query": Scene(query, "unreadable"),
    "values": Scene(values, "unreadable", answered=False),
    "headers": Scene(headers, "unreadable"),
    "two_callers": Scene(two_callers, "unknown_caller"),
    "anonymous": Scene(anonymous, "unknown_caller"),
    "not_accepted": Scene(not_accepted, "unknown_caller"),
    "full": Scene(full, None, options={"limits": {"callers": 1}}),
    "kept": Scene(kept, None, options={"limits": {"kept": 0}}),
    "declined": Scene(declined, "declined"),
    "state": Scene(state, "unknown_token"),
    "not_recorded": Scene(
        not_recorded, "not_recorded", answered=False, options={"require_recording": True}
    ),
    "misplaced": Scene(misplaced, None),
}


def test_every_sentence_of_the_layer_has_a_row():
    assert set(SENTENCES) == set(http_guard.SENTENCES)


@pytest.mark.parametrize("key", SENTENCES)
def test_each_sentence_of_the_layer_is_recorded_with_its_word_and_cause(tmp_path, key):
    scene = SENTENCES[key]
    with rig(tmp_path, **scene.options) as shop:
        scene.run(shop)
    assert decisions(tmp_path)[-1] == (scene.word, scene.cause), key
    assert last_answer(tmp_path) == ("proxy" if scene.answered else None)


# The causes of the guard


def expired(shop) -> None:
    token = shop.hold()
    shop.clock.now += 301
    shop.send(with_token(call(), token))


def used(shop) -> None:
    token = shop.hold()
    shop.send(with_token(call(), token))
    shop.send(with_token(call(), token))


def unknown_token(shop) -> None:
    known(shop)
    shop.send(with_token(call(), "zq-none"))


def other_tool(shop) -> None:
    token = shop.hold()
    shop.send(with_token(call(name="post_tickets"), token))


def other_arguments(shop) -> None:
    token = shop.hold()
    shop.send(with_token(call({"ticket_id": 8}), token))


def lookalike(shop) -> None:
    known(shop)
    shop.send(call(name="Delete_Ticket"))


def unreadable(shop) -> None:
    known(shop)
    shop.send(call([7], number=2**31))


def call_id_range(shop) -> None:
    known(shop)
    shop.send(call(number=2**31))


def call_id(shop) -> None:
    known(shop)
    shop.send(call(name="get_ticket", number=None))


def call_id_without_an_id(shop) -> None:
    known(shop)
    shop.send({key: value for key, value in call(name="get_ticket").items() if key != "id"})


def cap(shop) -> None:
    known(shop)
    shop.send(call(name="get_ticket"))
    shop.send(call(name="get_ticket"))


def token_param_taken(shop) -> None:
    listing(shop, tool("delete_ticket", confirm_token={}))
    shop.send(call())


def extra_key(shop) -> None:
    known(shop)
    shop.send(rpc("ping") | {"x": 1})


def jsonrpc_version(shop) -> None:
    known(shop)
    shop.send(rpc("ping") | {"jsonrpc": "1.0"})


CAUSES = {
    "expired": (expired, {}, True),
    "used": (used, {}, True),
    "unknown_token": (unknown_token, {}, True),
    "other_tool": (other_tool, {"tools": ("delete_ticket", "post_tickets")}, True),
    "other_arguments": (other_arguments, {}, True),
    "lookalike": (lookalike, {}, True),
    # As with `call_id_range` below: the proxy answers with the id 2**31 written back, and no
    # answer is recorded for such an id.
    "unreadable": (unreadable, {}, False),
    "not_a_message": (message, {}, False),
    "unsafe_key": (keys, {}, True),
    "extra_key": (extra_key, {}, True),
    "jsonrpc_version": (jsonrpc_version, {}, True),
    "call_id": (call_id, {}, False),
    # The proxy answers, with the id written back, but the recorder pairs no answer with an
    # id it does not accept, so the call is an `other` event and no response follows it.
    "call_id_range": (call_id_range, {}, False),
    "cap": (cap, {"config": {"max_calls": 1}}, True),
    "token_param_taken": (token_param_taken, {}, True),
}


def test_every_cause_of_the_guard_has_a_row():
    assert [*CAUSES, "internal"] == list(record.GUARD_CAUSES[:16])


@pytest.mark.parametrize("cause", CAUSES)
def test_each_cause_of_the_guard_is_recorded_on_the_call_with_the_answer_after_it(tmp_path, cause):
    run, options, answered = CAUSES[cause]
    with rig(tmp_path, **options) as shop:
        run(shop)
    assert decisions(tmp_path)[-1] == ("refused", cause)
    assert last_answer(tmp_path) == ("proxy" if answered else None)


CALL_IDS = {
    "with the id null": (call_id, "other"),
    "with no id": (call_id_without_an_id, "notification"),
}


@pytest.mark.parametrize("what", CALL_IDS)
def test_a_call_refused_for_its_id_is_recorded_with_its_cause(tmp_path, what):
    """With an id the recorder writes the call as an `other` event, without one as a
    `notification` event; either carries the cause, and the proxy answers nothing."""
    run, kind = CALL_IDS[what]
    with rig(tmp_path) as shop:
        run(shop)
        assert shop.shop.ran == shop.shop.others == []
    events = sorted(written(tmp_path), key=lambda event: event["t"])
    refused = [
        (event["kind"], event["cause"]) for event in events if event.get("guard") == "refused"
    ]
    assert refused == [(kind, "call_id")]
    assert last_answer(tmp_path) is None


EXTRA_KEYS = {
    "a request with a result": (rpc("ping") | {"result": {}}, "other", 200),
    "a notification with a key x": (
        {"jsonrpc": "2.0", "method": "notifications/initialized", "x": 1},
        "other",
        400,
    ),
    "an answer with params": (
        {"jsonrpc": "2.0", "id": "srv-1", "result": {}, "params": {}},
        "response",
        400,
    ),
}


@pytest.mark.parametrize("what", EXTRA_KEYS)
def test_a_line_refused_for_an_extra_key_is_recorded_with_its_cause(tmp_path, what):
    """A request is answered by the proxy; a notification or an answer is not, and gets a 400.
    An answer with `params` is plain to the recorder, so its event is a `response` event."""
    data, kind, status = EXTRA_KEYS[what]
    with rig(tmp_path) as shop:
        known(shop)
        assert shop.send(data).status == status
        assert shop.shop.ran == shop.shop.others == []
    events = sorted(written(tmp_path), key=lambda event: event["t"])
    refused = [i for i, event in enumerate(events) if event.get("guard") == "refused"]
    assert [(events[i]["kind"], events[i]["cause"]) for i in refused] == [(kind, "extra_key")]
    after = events[refused[0] + 1 :]
    answered = bool(after) and after[0]["kind"] == "response" and after[0].get("from") == "proxy"
    assert answered == (status == 200)


@pytest.mark.parametrize("answer", [{"result": {}}, {"error": {}}], ids=["result", "error"])
@pytest.mark.parametrize("form", [False, True], ids=["token", "form"])
def test_a_call_that_is_an_answer_too_does_not_run_with_a_good_confirmation(tmp_path, form, answer):
    """A call with a `result` beside its method is a call for one server and an answer for
    another. It is not held, and the confirmation of the plain call does not let it through."""
    with rig(tmp_path) as shop:
        assert "holding this call" not in shop.send(call() | answer).body.decode()
        plain = with_answer(FORM_CALL, shop.ask()) if form else with_token(call(), shop.hold())
        shop.send(plain | answer)
        assert shop.shop.ran == shop.shop.others == []
    said = decisions(tmp_path)
    assert [word for word, _ in said].count("held") == 1
    assert "confirmed" not in [word for word, _ in said]
    assert said[-1] == ("refused", "extra_key")


VERSIONS = {
    "a call with jsonrpc 1.0": (call(name="get_tickets") | {"jsonrpc": "1.0"}, 200),
    "a ping with the number 2": (rpc("ping") | {"jsonrpc": 2}, 200),
    "a notification without jsonrpc": ({"method": "notifications/initialized"}, 400),
    "an answer with jsonrpc null": ({"jsonrpc": None, "id": "srv-1", "result": {}}, 400),
    "a batch with an element of 2.0 as a number": (
        [rpc("ping"), rpc("ping", number=2) | {"jsonrpc": 2.0}],
        400,
    ),
}


@pytest.mark.parametrize("what", VERSIONS)
def test_a_line_refused_for_its_jsonrpc_is_recorded_as_another_event_with_its_cause(tmp_path, what):
    """A request is answered by the proxy; a notification, an answer or a batch is not, and
    gets a 400. No message without "2.0" is plain to the recorder, so its event is `other`."""
    data, status = VERSIONS[what]
    with rig(tmp_path) as shop:
        known(shop)
        assert shop.send(data).status == status
        assert shop.shop.ran == shop.shop.others == []
    events = sorted(written(tmp_path), key=lambda event: event["t"])
    refused = [i for i, event in enumerate(events) if event.get("guard") == "refused"]
    expected = "request" if what.startswith("a batch") else "other"
    assert [(events[i]["kind"], events[i]["cause"]) for i in refused] == [
        (expected, "jsonrpc_version")
    ]
    after = events[refused[0] + 1 :]
    answered = bool(after) and after[0]["kind"] == "response" and after[0].get("from") == "proxy"
    assert answered == (status == 200)


def test_a_fault_of_the_guard_is_recorded_as_internal(tmp_path, monkeypatch):
    def fail(guard, message):
        raise RuntimeError("zq-fault")

    with rig(tmp_path) as shop:
        known(shop)
        monkeypatch.setattr(Guard, "decide", fail)
        assert shop.send(call()).status == 500
    assert decisions(tmp_path) == [("held", None), ("refused", "internal")]
    assert b"zq-fault" not in b"".join(p.read_bytes() for p in (tmp_path / "sessions").iterdir())


def test_every_answer_of_the_layer_carries_a_word_or_the_refusal_of_the_server(
    tmp_path, monkeypatch
):
    """A guarded recording reads a call without a word as one that was let through. So nothing
    that the layer answers itself may come out of the guard without one."""
    decided = []
    real = http_guard.HttpGuard.decide

    async def spy(guard, *args, **options):
        found = await real(guard, *args, **options)
        decided.append(found)
        return found

    monkeypatch.setattr(http_guard.HttpGuard, "decide", spy)
    for number, key in enumerate([*SENTENCES, *CAUSES]):
        scene = SENTENCES.get(key)
        run, options = (scene.run, scene.options) if scene else CAUSES[key][:2]
        with rig(tmp_path / str(number), **options) as shop:
            run(shop)
    replies = [found for found in decided if type(found) is http_guard.Reply]
    forwards = [found for found in decided if type(found) is http_guard.Forward]
    assert len(replies) > 40
    assert all(found.verdict is not None for found in replies)
    assert all(found.verdict.word in ("held", "refused") for found in replies)
    assert {found.verdict for found in forwards if found.verdict} <= {
        http_guard.Verdict("confirmed", None, accepted) for accepted in (True, False)
    }


# The words


def test_a_call_that_was_held_and_confirmed_is_in_the_file_with_one_hash_by_token(tmp_path):
    with rig(tmp_path) as shop:
        message = call({"ticket_id": 7, "note": "zq-note"})
        shop.send(with_token(message, shop.hold(message)))
        assert shop.shop.ran == [message]
    (events,) = recordings(tmp_path)
    assert events[0]["guard"] is True and events[1] == {**events[1], "kind": "guard"}
    held, answer, confirmed, ran = [e for e in events if e["kind"] in ("request", "response")]
    assert (held["guard"], answer["from"], confirmed["guard"], ran["from"]) == (
        "held",
        "proxy",
        "confirmed",
        "server",
    )
    assert held["args_hash"] == confirmed["args_hash"] and held["tool"] == confirmed["tool"]
    # The token is one more key, counted and never written.
    assert confirmed["args"] == {"<redacted:key>": held["args"]["<redacted:key>"] + 1}
    assert "cause" not in held and "cause" not in confirmed


def test_a_call_that_was_held_and_confirmed_is_in_the_file_with_one_hash_by_form(tmp_path):
    with rig(tmp_path) as shop:
        state = shop.ask()
        answer = shop.send(with_answer(FORM_CALL, state))
        assert answer.status == 200 and shop.shop.ran == [FORM_CALL]
    (events,) = recordings(tmp_path)
    held, asked, confirmed, ran = [e for e in events if e["kind"] in ("request", "response")]
    assert (held["guard"], asked["from"], confirmed["guard"], ran["from"]) == (
        "held",
        "proxy",
        "confirmed",
        "server",
    )
    assert held["args_hash"] == confirmed["args_hash"] is not None
    assert held["args"] == confirmed["args"]  # the client's own call has no token to count


def test_the_report_has_no_held_and_never_confirmed_for_either_way(tmp_path):
    from vetlayer.report import make_report

    with rig(tmp_path) as shop:
        message = call({"ticket_id": 7})
        shop.send(with_token(message, shop.hold(message)))
        shop.send(with_answer(FORM_CALL, shop.ask()))
    guard = make_report(tmp_path).data["guard"]
    assert (guard["held"], guard["confirmed"], guard["refused"]) == (2, 2, 0)
    assert guard["never_confirmed"]["never_confirmed"] == 0


def test_a_call_that_is_no_guarded_tool_has_no_word_and_is_a_call_that_was_let_through(tmp_path):
    with rig(tmp_path) as shop:
        shop.send(call(name="get_ticket"))
    (events,) = recordings(tmp_path)
    assert events[0]["guard"] is True
    (request,) = [e for e in events if e["kind"] == "request"]
    assert "guard" not in request and "cause" not in request


def test_without_a_guard_the_files_are_those_of_a_relay(tmp_path):
    from http_proxy_support import layer, server

    def shop(seen, connection):
        number = json.loads(seen.body)["id"]
        body = json.dumps({"jsonrpc": "2.0", "id": number, "result": {"content": []}}).encode()
        connection.sendall(reply("200 OK", JSON, body=body))

    with server(shop) as upstream, layer(upstream.url, tmp_path) as port:
        ask(port, post("/mcp", JSON, RIDER, body=encoded(call())))
    (events,) = recordings(tmp_path)
    assert "guard" not in events[0]
    assert all(e["kind"] != "guard" and "guard" not in e and "cause" not in e for e in events)
    assert all(e.get("from") != "proxy" for e in events)


# Who can cause a recording


MINE = "Mcp-Session-Id: b-session"


def _session_of_b(directory: Path) -> list[dict]:
    """The recording that the server's accepting B opened."""
    (found,) = [
        events for events in recordings(directory) if any(e.get("method") == "ping" for e in events)
    ]
    return found


def test_a_known_caller_who_names_the_session_of_another_is_not_in_it(tmp_path):
    """Authorization A is known to the guard; the session is B's. Nothing of A is in B's
    recording, it does not get A as a caller, and no recording is made for it."""
    with rig(tmp_path) as shop:
        shop.send(rpc("ping"), MINE, who=OTHER)  # the server accepts B with its session
        known(shop)  # A is known, with a recording of its own
        shop.send(call(), MINE)  # a held call, in the session of B
        shop.send(call(name="Delete_Ticket"), MINE)
        shop.send(with_token(call(), "zq-none"), MINE)
        shop.send(call(), MINE)  # and again: A is still no caller of that session
    assert len(recordings(tmp_path)) == 2
    assert [
        (e["kind"], e["from"])
        for e in _session_of_b(tmp_path)
        if e["kind"] in ("request", "response")
    ] == [
        ("request", "client"),
        ("response", "server"),
    ]
    assert decisions(tmp_path) == [("held", None)]  # the one of A's own recording


def test_a_known_caller_is_a_caller_of_the_session_once_the_server_accepted_it_there(tmp_path):
    with rig(tmp_path) as shop:
        shop.send(rpc("ping"), MINE, who=OTHER)
        known(shop)
        shop.send(call(), MINE)  # not recorded in the session of B
        shop.send(rpc("ping", {"x": 1}), MINE)  # the server accepts A in that session
        shop.send(call(), MINE)
    in_b = [(e["kind"], e.get("guard")) for e in _session_of_b(tmp_path) if e["kind"] == "request"]
    assert in_b == [("request", None), ("request", None), ("request", "held")]


def test_a_caller_nobody_knows_makes_no_file_by_refused_requests_by_the_hundred(tmp_path):
    with rig(tmp_path) as shop:
        for number in range(100):
            who = f"Authorization: Bearer n{number}"
            shop.send(call(name="Delete_Ticket", number=number), who=who)
            shop.send(call(number=number), "Content-Encoding: gzip", who=who)
            shop.send(rpc("ping", {"__proto__": {}}), who=who)
            shop.send(rpc("ping", {"requestState": "vetlayer-confirm:zq"}), who=who)
            shop.send(call(), who, who=who)
        shop.shop.question = reply("500 Internal Server Error")
        for number in range(100):
            shop.send(call(), who=f"Authorization: Bearer m{number}")
    assert not (tmp_path / "sessions").exists() or not list((tmp_path / "sessions").iterdir())


def test_a_known_caller_without_a_session_is_in_its_own_recording(tmp_path):
    with rig(tmp_path) as shop:
        known(shop)
        shop.send(call(name="Delete_Ticket"))
    assert decisions(tmp_path) == [("held", None), ("refused", "lookalike")]


def test_a_caller_known_by_its_session_is_recorded_in_that_session(tmp_path):
    with rig(tmp_path) as shop:
        known_by_session = SESSION
        shop.hold(who=known_by_session)
        shop.send(call(name="Delete_Ticket"), who=known_by_session)
    assert decisions(tmp_path) == [("held", None), ("refused", "lookalike")]


# What came back for a confirmed call


STATUSES = [
    reply("200 OK", JSON, body=b'{"jsonrpc":"2.0","id":1,"result":{"content":[]}}'),
    reply("401 Unauthorized", body=b"zq-401"),
    reply("403 Forbidden", body=b"zq-403"),
    reply("404 Not Found", body=b"zq-404"),
    reply("500 Internal Server Error", body=b"zq-500"),
    reply("503 Service Unavailable", body=b"zq-503"),
    "silent",
    "broken",
]
WHOS = [[SESSION], [RIDER], [RIDER, SESSION]]


@pytest.mark.parametrize("who", WHOS, ids=["session", "authorization", "both"])
@pytest.mark.parametrize("outcome", range(len(STATUSES)))
def test_a_confirmed_call_is_recorded_whatever_comes_back(tmp_path, outcome, who):
    answer = STATUSES[outcome]
    named = [h for h in who if h != SESSION]
    headers = [h for h in who if h == SESSION]
    with rig(tmp_path, first_byte=1.0) as shop:
        sender = named[0] if named else None
        token = shop.hold(None, *headers, who=sender)
        if answer == "silent":
            shop.shop.answers["tools/call"] = lambda seen, connection: closed_by_peer(connection)
        elif answer == "broken":
            shop.shop.answers["tools/call"] = lambda seen, connection: connection.close()
        else:
            shop.shop.answers["tools/call"] = answer
        shop.send(with_token(call(), token), *headers, who=sender)
    words = [word for word, _ in decisions(tmp_path)]
    assert words == ["held", "confirmed"]
    text = b"".join(p.read_bytes() for p in (tmp_path / "sessions").iterdir())
    assert not any(f"zq-{status}".encode() in text for status in (401, 403))


@pytest.mark.parametrize("who", WHOS, ids=["session", "authorization", "both"])
def test_a_confirmed_call_is_recorded_when_the_client_leaves(tmp_path, who):
    named = [h for h in who if h != SESSION]
    headers = [h for h in who if h == SESSION]
    with rig(tmp_path) as shop:
        sender = named[0] if named else None
        token = shop.hold(None, *headers, who=sender)
        shop.shop.answers["tools/call"] = lambda seen, connection: closed_by_peer(connection)
        body = encoded(with_token(call(), token))
        data = post("/mcp", JSON, *named, *headers, body=body)
        with sent(shop.port, data) as connection:
            while not shop.shop.ran:
                pass
            connection.close()
    assert [word for word, _ in decisions(tmp_path)] == ["held", "confirmed"]


def test_the_body_of_a_401_or_403_to_a_confirmed_call_is_not_counted_with_those_not_recorded(
    tmp_path, capfd
):
    with rig(tmp_path) as shop:
        token = shop.hold()
        shop.shop.answers["tools/call"] = reply("401 Unauthorized", body=b"zq-401")
        shop.send(with_token(call(), token))
    assert "were not recorded" not in capfd.readouterr().err


def test_a_404_to_a_confirmed_call_ends_the_session(tmp_path):
    with rig(tmp_path) as shop:
        token = shop.hold(None, SESSION, who=None)
        shop.shop.answers["tools/call"] = reply("404 Not Found")
        shop.send(with_token(call(), token), SESSION, who=None)
    (events,) = recordings(tmp_path)
    assert events[-1]["kind"] == "session_end" and events[-1]["reason"] == "close"
    assert [e["guard"] for e in events if e["kind"] == "request"] == ["held", "confirmed"]
    assert sum(e["kind"] == "session_end" for e in events) == 1
    assert events[-2]["kind"] != "note"


# What the server said to the guard's question


@pytest.mark.parametrize("status", ["401 Unauthorized", "403 Forbidden"])
@pytest.mark.parametrize("recording", [True, False])
def test_a_401_or_403_to_the_question_is_counted_and_the_call_is_left_out(
    tmp_path, capfd, status, recording
):
    with rig(tmp_path) as shop:
        if recording:
            shop.send(rpc("ping"))
        shop.shop.question = reply(status, JSON, body=b'{"error":"zq-refused"}')
        assert shop.send(call()).status == int(status[:3])
    err = capfd.readouterr().err
    assert "1 request that the server refused with a 401 or 403 was not recorded" in err
    assert decisions(tmp_path) == []
    text = b"".join(p.read_bytes() for p in (tmp_path / "sessions").iterdir()) if recording else b""
    assert b"zq-refused" not in text and b"tools/call" not in text


@pytest.mark.parametrize("recording", [True, False])
def test_a_404_to_the_question_in_a_session_is_left_out_and_ends_the_session(tmp_path, recording):
    with rig(tmp_path) as shop:
        if recording:
            shop.send(rpc("ping"), SESSION, who=None)
        shop.shop.question = reply("404 Not Found", body=b"zq-404")
        assert shop.send(call(), SESSION, who=None).status == 404
    if not recording:
        assert not (tmp_path / "sessions").exists()
        return
    (events,) = recordings(tmp_path)
    assert events[-1]["kind"] == "session_end"
    assert decisions(tmp_path) == []
    assert not any(e["kind"] == "request" and e.get("method") == "tools/call" for e in events)


def test_a_404_to_the_question_of_a_caller_with_no_session_ends_nothing(tmp_path):
    with rig(tmp_path) as shop:
        shop.send(rpc("ping"))
        shop.shop.question = reply("404 Not Found")
        shop.send(call())
        shop.send(rpc("ping", {"x": 1}))
    (events,) = recordings(tmp_path)
    # The server did not refuse the call: it was not asked, and the caller has a recording.
    assert [e["kind"] for e in events].count("request") == 3 and events[-1]["kind"] == "session_end"
    assert decisions(tmp_path) == [("refused", "unknown_caller")]
