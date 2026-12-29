"""With the guard on, the recording says what the guard decided about each line of the client.

Every test runs a whole session through `relay_stdio` and reads the session file afterward: a
client's line carries `guard` and, when it was refused, `cause`; the proxy's own answer is a
response with `from` `proxy`, right after the line it answers; and no token is in any file.
"""

import json
import sys
from pathlib import Path

import pytest
from guard_proxy_support import (
    Session,
    call,
    config,
    held_token,
    line,
    ping,
    recorded,
    stub_line,
)
from proxy_support import BIKESHOP
from test_guard import MARK, Clock

import vetlayer.guard as guard_module
from vetlayer import record
from vetlayer.guard import Guard
from vetlayer.proxy import stdio
from vetlayer.proxy.stdio import GuardCounts
from vetlayer.record import Allowlist

WITH_PID = Path(__file__).resolve().parent / "fixtures" / "proxy" / "with_pid.py"
ARGS = {"ticket_id": 7}
# A keep list that names everything a token could stand under; the config file refuses the
# first three, so the relay is given the list directly.
KEEP = Allowlist.parse(
    [
        "*:args.confirm_token",
        "delete_ticket:args.confirm_token",
        "*:args.Confirm_Token",
        "*:error.message",
        "*:result.content",
        "*:result.text",
    ]
)


def entry(name: str, *properties: str) -> dict:
    schema = {"type": "object", "properties": {key: {"type": "string"} for key in properties}}
    return {"name": name, "description": "", "inputSchema": schema}


LISTED = json.dumps(
    {
        "jsonrpc": "2.0",
        "id": 9,
        "result": {
            "tools": [
                entry("delete_ticket", "ticket_id"),
                entry("post_tickets", "ticket_id"),
                entry("put_ticket_by_id", "ticket_id", "confirm_token"),
                entry("get_tickets", "status"),
            ]
        },
    }
)


def list_tools(session: Session) -> None:
    """A `tools/list` and its answer, which the guard extends for the client."""
    request = line({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
    session.send(request)
    session.forwarded.append(request)
    session.shown.append(session.read_line())


def confirming(name: str, arguments: dict, token: object, request_id: object) -> bytes:
    return line(call(name, {**arguments, "confirm_token": token}, request_id))


def said(event: dict) -> tuple:
    """What an event says about who sent what and what the guard decided."""
    words = [event["kind"], event.get("from"), event.get("guard"), event.get("cause")]
    return tuple(word for word in words if word is not None)


def after_the_list(session: Session) -> list[dict]:
    """The events of a session after its tool list, without the closing event."""
    events = recorded(session)
    kinds = [event["kind"] for event in events]
    assert kinds[-1] == "session_end"
    return events[kinds.index("tools") + 1 : -1]


def pieces(text: str, size: int = 8) -> list[bytes]:
    return [text[start : start + size].encode() for start in range(len(text) - size + 1)]


# Refusals first: each cause, as the recording says it


def test_the_token_causes_are_recorded_on_the_call_and_answered_by_the_proxy(tmp_path):
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.passes_rewritten(
            confirming("delete_ticket", ARGS, token, 2),
            line(call("delete_ticket", ARGS, 2)),
            stub_line(2, "tools/call"),
        )
        session.refused(confirming("delete_ticket", ARGS, token, 3), 3, "used")
        session.refused(confirming("delete_ticket", ARGS, "zq-none", 4), 4, "unknown_token")
        token = session.held(line(call("delete_ticket", ARGS, 5)), 5)
        session.refused(confirming("post_tickets", ARGS, token, 6), 6, "other_tool")
        token = session.held(line(call("delete_ticket", ARGS, 7)), 7)
        session.refused(
            confirming("delete_ticket", {"ticket_id": 8}, token, 8), 8, "other_arguments"
        )
        session.refused(line(call("put_ticket_by_id", ARGS, 10)), 10, "token_param_taken")
        session.refused(line(call("Delete_Ticket", ARGS, 11)), 11, "lookalike")
        session.refused(line(call("get_tickets", {"Confirm_Token": "zq"}, 12)), 12, "lookalike")
        outcome = session.finish()
    assert outcome.guard == GuardCounts(
        held=3, confirmed=1, refused=7, lists_extended=1, tools_left=1
    )
    assert outcome.dropped == 0 and outcome.failures == 0
    events = after_the_list(session)
    answer = ("response", "proxy")
    assert [said(event) for event in events] == [
        ("request", "client", "held"),
        answer,
        ("request", "client", "confirmed"),
        ("response", "server"),
        ("request", "client", "refused", "used"),
        answer,
        ("request", "client", "refused", "unknown_token"),
        answer,
        ("request", "client", "held"),
        answer,
        ("request", "client", "refused", "other_tool"),
        answer,
        ("request", "client", "held"),
        answer,
        ("request", "client", "refused", "other_arguments"),
        answer,
        ("request", "client", "refused", "token_param_taken"),
        answer,
        ("request", "client", "refused", "lookalike"),
        answer,
        ("request", "client", "refused", "lookalike"),
        answer,
    ]
    requests = [event for event in events if event["kind"] == "request"]
    assert [event["tool"] for event in requests] == [
        "delete_ticket",
        "delete_ticket",
        "delete_ticket",
        "delete_ticket",
        "delete_ticket",
        "post_tickets",
        "delete_ticket",
        "delete_ticket",
        "put_ticket_by_id",
        "<unlisted>",
        "get_tickets",
    ]
    for request, response in zip(events[0::2], events[1::2], strict=True):
        assert response["id"] == request["id"] and response["method"] == "tools/call"
        assert response["tool"] == request["tool"] and "unpaired" not in response
        if response["from"] == "proxy":
            assert response["ok"] is False
            assert response["error"] == {"code": None, "message": "<redacted:null>"}
            assert [block["type"] for block in response["content"]] == ["text"]
    # The call and the call that confirms it have one hash; the token is counted, not written.
    assert requests[0]["args_hash"] == requests[1]["args_hash"] == requests[2]["args_hash"]
    assert requests[0]["args"] == {"ticket_id": "<redacted:number>"}
    assert requests[1]["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}
    assert requests[7]["args_hash"] != requests[0]["args_hash"]


def test_cap_is_recorded_on_a_call_of_any_tool(tmp_path):
    with Session(tmp_path, config(max_calls=1), answers={"9": LISTED}) as session:
        list_tools(session)
        session.passes(line(call("get_tickets", {}, 1)), stub_line(1, "tools/call"))
        session.refused(line(call("delete_ticket", ARGS, 2)), 2, "cap")
        session.refused(line(call("get_tickets", {}, 3)), 3, "cap")
        session.finish()
    events = after_the_list(session)
    assert [said(event) for event in events] == [
        ("request", "client"),
        ("response", "server"),
        ("request", "client", "refused", "cap"),
        ("response", "proxy"),
        ("request", "client", "refused", "cap"),
        ("response", "proxy"),
    ]
    assert [event.get("tool") for event in events[2::2]] == ["delete_ticket", "get_tickets"]


def test_expired_is_recorded_with_the_injected_clock(tmp_path):
    clock = Clock()
    with Session(tmp_path, config(), answers={"9": LISTED}, clock=clock) as session:
        list_tools(session)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        clock.now += 300
        session.refused(confirming("delete_ticket", ARGS, token, 2), 2, "expired")
        session.finish()
    assert [said(event) for event in after_the_list(session)] == [
        ("request", "client", "held"),
        ("response", "proxy"),
        ("request", "client", "refused", "expired"),
        ("response", "proxy"),
    ]


def failing_clock() -> float:
    raise RuntimeError(MARK)


def test_internal_is_recorded_when_the_guard_fails_inside_and_answers(tmp_path):
    with Session(tmp_path, config(), answers={"9": LISTED}, clock=failing_clock) as session:
        list_tools(session)
        session.refused(line(call("delete_ticket", ARGS, 1)), 1, "internal")
        session.finish()
    assert [said(event) for event in after_the_list(session)] == [
        ("request", "client", "refused", "internal"),
        ("response", "proxy"),
    ]
    assert MARK.encode() not in b"".join(
        path.read_bytes() for path in session.directory.rglob("*") if path.is_file()
    )


def test_internal_is_recorded_when_the_decision_raises_and_nobody_answers(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError(MARK)

    monkeypatch.setattr(Guard, "decide_line", boom)
    with Session(tmp_path, config()) as session:
        session.dropped(line(ping(100)))
        session.dropped(line(call("delete_ticket", ARGS, 2)))
        session.dropped(b"not json\n")
        outcome = session.finish()
    assert session.upstream == b"" and session.out == b""
    assert outcome.guard == GuardCounts(dropped=3) and outcome.dropped == 0
    events = recorded(session)[1:-1]
    assert [said(event) for event in events] == [
        ("request", "client", "refused", "internal"),
        ("request", "client", "refused", "internal"),
        ("other", "client", "refused", "internal"),
    ]
    assert MARK.encode() not in b"".join(
        path.read_bytes() for path in session.directory.rglob("*") if path.is_file()
    )


def test_a_dropped_batch_with_a_call_is_recorded_as_refused_and_has_no_answer(tmp_path):
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        session.dropped(line([ping(1), call("delete_ticket", ARGS, 2)]))
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1, lists_extended=1, tools_left=1)
    events = after_the_list(session)
    assert [said(event) for event in events] == [
        ("request", "client"),
        ("request", "client", "refused", "unreadable"),
        ("request", "client"),
        ("response", "server"),
    ]
    assert events[1]["method"] == "tools/call" and events[1]["tool"] == "delete_ticket"
    assert all(event["from"] != "proxy" for event in recorded(session) if "from" in event)


UNREADABLE = {
    "a line that is not JSON": (b"not json at all\n", None),
    "a repeated key": (
        b'{"jsonrpc":"2.0","id":1,"id":2,"method":"tools/call",'
        b'"params":{"name":"delete_ticket","arguments":{"ticket_id":7}}}\n',
        None,
    ),
    "positional params": (
        line({**call("delete_ticket", ARGS, 1), "params": ["delete_ticket", ARGS]}),
        "unreadable",
    ),
    "a look-alike key of params": (
        line({**call("x", None, 1), "params": {"Name": "delete_ticket", "arguments": ARGS}}),
        "lookalike",
    ),
}


@pytest.mark.parametrize("what", UNREADABLE)
def test_a_line_the_recorder_does_not_read_as_plain_carries_the_cause_on_its_other_event(
    tmp_path, what
):
    """Such a line stops the pairing of the client's requests, so the proxy's answer to it,
    when it has one, is recorded as unpaired."""
    data, answered = UNREADABLE[what]
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        if answered is None:
            session.dropped(data)
        else:
            session.refused(data, 1, answered)
        session.finish()
    events = after_the_list(session)
    cause = "unreadable" if answered is None else answered
    assert said(events[0]) == ("other", "client", "refused", cause)
    assert set(events[0]) == {"t", "session", "seq", "kind", "from", "guard", "cause"}
    if answered is None:
        assert len(events) == 1
    else:
        assert [said(event) for event in events[1:]] == [("response", "proxy")]
        assert events[1]["unpaired"] == "gap" and "tool" not in events[1]


def test_a_line_over_the_cap_is_told_as_lost(tmp_path, monkeypatch):
    monkeypatch.setattr(stdio, "MAX_LINE", 4096)
    with Session(tmp_path, config()) as session:
        session.works(100)
        session.dropped(b"x" * 10_000 + b"\n")
        session.works(101)
        outcome = session.finish()
    assert outcome.guard == GuardCounts(dropped=1) and outcome.dropped == 1
    events = recorded(session)
    assert [said(event) for event in events[1:-1]] == [
        ("request", "client"),
        ("response", "server"),
        ("other", "client", "refused", "unreadable"),
        ("request", "client"),
        ("response", "server"),
    ]
    assert events[3]["reason"] == "lost" and events[-1]["lost"] == {"client": 1, "server": 0}


# What runs


def test_through_the_bike_shop_a_held_and_confirmed_call_is_recorded_in_order(tmp_path):
    """held, the proxy's answer, confirmed, the server's answer: each response after its
    request, and the proxy's answer right after the call it answers."""
    argv = [sys.executable, str(WITH_PID), str(tmp_path / "upstream.pid"), str(BIKESHOP)]
    with Session(tmp_path, config(), argv=argv, allowlist=KEEP) as session:

        def ask(message: dict) -> dict:
            session.send(line(message))
            return json.loads(session.read_line())

        hello = {"protocolVersion": "2025-06-18", "capabilities": {}}
        hello["clientInfo"] = {"name": "raw-client", "version": "0"}
        started = ask({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello})
        assert started["id"] == 1 and "result" in started
        session.send(line({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        listing = ask({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in listing["result"]["tools"]]
        assert "delete_ticket" in names
        session.send(line(call("delete_ticket", {"ticket_id": 1}, 3)))
        token = held_token(session.read_line(), 3)
        done = ask(call("delete_ticket", {"ticket_id": 1, "confirm_token": token}, 4))
        assert done["id"] == 4 and done["result"]["isError"] is False
        outcome = session.finish(compare_out=False)
    assert outcome.guard == GuardCounts(held=1, confirmed=1, lists_extended=1)
    assert outcome.dropped == 0 and outcome.failures == 0
    events = recorded(session)
    assert events[0]["kind"] == "session_start" and events[0]["guard"] is True
    assert [said(event) for event in events[1:-1]] == [
        ("request", "client"),
        ("response", "server"),
        ("notification", "client"),
        ("request", "client"),
        ("response", "server"),
        ("tools",),
        ("request", "client", "held"),
        ("response", "proxy"),
        ("request", "client", "confirmed"),
        ("response", "server"),
    ]
    held, answer, confirmed, ran = events[-5:-1]
    assert held["tool"] == confirmed["tool"] == "delete_ticket" and held["class"] == "write"
    assert held["args"] == {"ticket_id": "<redacted:number>"}
    assert confirmed["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}
    assert held["args_hash"] == confirmed["args_hash"]
    assert (answer["id"], answer["method"], answer["tool"]) == (3, "tools/call", "delete_ticket")
    assert answer["ok"] is False and set(answer) == {
        "t",
        "session",
        "seq",
        "kind",
        "from",
        "id",
        "method",
        "tool",
        "ok",
        "bytes",
        "ms",
        "error",
        "content",
    }
    assert (ran["id"], ran["tool"], ran["ok"]) == (4, "delete_ticket", True)
    # The recorded tool list is the server's own: the token parameter is not a property of it.
    assert "confirm_token" not in events[6]["params"]["delete_ticket"]
    files = [path for path in session.directory.rglob("*") if path.is_file()]
    assert len(files) == 2  # the salt and the session
    for path in files:
        data = path.read_bytes()
        assert not any(piece in data for piece in pieces(token)), path.name
        assert b"confirm_token" not in data and b"Proposal" not in data


def test_no_piece_of_a_token_is_in_a_file_whatever_the_keep_list_names(tmp_path, monkeypatch):
    made = iter(f"zqTokenMark{number:03d}Qx7_Kd-" + "n4Vw_Z" * 4 for number in range(9))
    monkeypatch.setattr(guard_module.secrets, "token_urlsafe", lambda nbytes=None: next(made))
    tokens = []
    with Session(tmp_path, config(), answers={"9": LISTED}, allowlist=KEEP) as session:
        list_tools(session)
        tokens.append(session.held(line(call("delete_ticket", ARGS, 1)), 1))
        session.passes_rewritten(
            confirming("delete_ticket", ARGS, tokens[0], 2),
            line(call("delete_ticket", ARGS, 2)),
            stub_line(2, "tools/call"),
        )
        session.refused(confirming("delete_ticket", ARGS, tokens[0], 3), 3, "used")
        tokens.append(session.held(line(call("delete_ticket", ARGS, 4)), 4))
        session.refused(confirming("post_tickets", ARGS, tokens[1], 5), 5, "other_tool")
        tokens.append(session.held(line(call("delete_ticket", ARGS, 6)), 6))
        deep = {"x": tokens[2], "y": [tokens[2]]}
        session.refused(confirming("delete_ticket", ARGS, deep, 7), 7, "unknown_token")
        both = {**ARGS, "confirm_token": tokens[2], "Confirm_Token": tokens[2]}
        session.refused(line(call("delete_ticket", both, 8)), 8, "lookalike")
        tokens.append(session.held(line(call("delete_ticket", ARGS, 10)), 10))
        session.passes(
            line(call("get_tickets", {"confirm_token": tokens[3]}, 11)),
            stub_line(11, "tools/call"),
        )
        session.dropped(line([call("delete_ticket", {**ARGS, "confirm_token": tokens[3]}, 12)]))
        session.works(101)
        session.finish()
    assert len(tokens) == 4
    files = [path for path in session.directory.rglob("*") if path.is_file()]
    assert {path.suffix for path in files} == {"", ".jsonl"}
    for path in files:
        data = path.read_bytes()
        for token in tokens:
            assert not any(piece in data for piece in pieces(token)), path.name
        assert b"confirm_token" not in data.replace(b'"confirm_token"]', b"")
    events = after_the_list(session)
    assert sum(event.get("from") == "proxy" for event in events) == 8
    assert events[-5]["args"] == {"<redacted:key>": 1}  # the unguarded call that carried one


def test_no_piece_of_a_token_is_in_a_file_when_the_client_says_it_is_its_name(tmp_path):
    with Session(tmp_path, config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        info = {"name": "a" + token, "version": "a" + token}  # a name starts with a letter
        meta = {"io.modelcontextprotocol/clientInfo": info}
        session.passes(line({**ping(2), "params": {"_meta": meta}}), stub_line(2, "ping"))
        session.finish()
    named = [event["client"] for event in recorded(session) if "client" in event]
    assert named == [{"name": "<redacted:44>", "version": "<redacted:44>"}]
    for path in session.directory.rglob("*"):
        if path.is_file():
            assert not any(piece in path.read_bytes() for piece in pieces(token)), path.name


@pytest.mark.parametrize("form", ["split between the two", "with a space inside"])
def test_a_limit_a_token_the_client_splits_or_rewrites_is_written_as_its_name(tmp_path, form):
    """The rule on names and versions knows a token by 43 characters in a row. Pieces of one are
    written, and what they are good for ends with the call and the session they were made in."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    with Session(tmp_path / "a", config()) as session:
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        halves = "a" + token[:20], "a" + token[20:]  # a name starts with a letter or a digit
        spaced = "a" + token[:20] + " " + token[20:], "1.0"
        name, version = halves if form == "split between the two" else spaced
        meta = {"io.modelcontextprotocol/clientInfo": {"name": name, "version": version}}
        session.passes(line({**ping(2), "params": {"_meta": meta}}), stub_line(2, "ping"))
        session.passes_rewritten(
            confirming("delete_ticket", ARGS, token, 3),
            line(call("delete_ticket", ARGS, 3)),
            stub_line(3, "tools/call"),
        )
        session.refused(confirming("delete_ticket", ARGS, token, 4), 4, "used")
        session.finish()
    (who,) = [event["client"] for event in recorded(session) if "client" in event]
    written = who["name"] == name and who["version"] == version
    assert written  # a comparison of the two would show the token when it fails
    with Session(tmp_path / "b", config()) as other:
        other.refused(confirming("delete_ticket", ARGS, token, 1), 1, "unknown_token")
        other.finish()
    text = " ".join(record.__doc__.split())
    assert "a client that splits its token between the name and the version" in text


def test_the_names_of_the_guarded_tools_are_written_before_anything_of_the_session(tmp_path):
    """The names and nothing else of the config, though no tool list has been recorded."""
    guard = config(
        tools=frozenset({"delete_ticket", "retired tool"}),
        token_param="zq_param",
        proposals={"delete_ticket": "zq-template {ticket_id}"},
        idempotency={"delete_ticket": "zq_idempotency"},
    )
    with Session(tmp_path, guard) as session:
        session.works(100)
        outcome = session.finish()
    assert outcome.dropped == 0
    (path,) = (session.directory / "sessions").glob("*.jsonl")
    start, names, *_ = [json.loads(text) for text in path.read_text().splitlines()]
    assert start["kind"] == "session_start" and start["seq"] == 0
    assert names["kind"] == "guard" and names["seq"] == 1
    assert names["tools"] == ["delete_ticket", "retired tool"]
    assert set(names) == {"t", "session", "seq", "kind", "tools"}
    assert b"zq" not in path.read_bytes()


def test_a_fault_while_the_names_are_written_leaves_the_guard_as_it_is(tmp_path, monkeypatch):
    def broken(names):
        raise RuntimeError("zq-fault")

    monkeypatch.setattr(record, "_name_lists", broken)
    with Session(tmp_path, config()) as session:
        session.works(100)
        token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
        session.passes_rewritten(
            confirming("delete_ticket", ARGS, token, 2),
            line(call("delete_ticket", ARGS, 2)),
            stub_line(2, "tools/call"),
        )
        outcome = session.finish()
    assert outcome.guard == GuardCounts(held=1, confirmed=1)


def test_the_session_file_of_a_guarded_session_starts_with_guard_true(tmp_path):
    with Session(tmp_path, config(tools=frozenset())) as session:
        session.works(100)
        outcome = session.finish()
    assert outcome.guard == GuardCounts() and outcome.dropped == 0
    events = recorded(session)
    assert events[0]["guard"] is True
    assert [said(event) for event in events[1:-1]] == [
        ("request", "client"),
        ("response", "server"),
    ]


def script(session: Session) -> None:
    """A session with every kind of decision; the tokens are the test's own."""
    list_tools(session)
    token = session.held(line(call("delete_ticket", ARGS, 1)), 1)
    session.passes_rewritten(
        confirming("delete_ticket", ARGS, token, 2),
        line(call("delete_ticket", ARGS, 2)),
        stub_line(2, "tools/call"),
    )
    session.refused(confirming("delete_ticket", ARGS, token, 3), 3, "used")
    session.dropped(line([call("delete_ticket", ARGS, 4)]))
    session.dropped(b"not json\n")
    session.works(101)


def test_recording_off_changes_nothing_the_client_or_the_server_sees(tmp_path, monkeypatch, capfd):
    seen = {}
    for name in ("recorded", "off"):
        made = iter(f"zqTokenMark{number:03d}Qx7_Kd-" + "n4Vw_Z" * 4 for number in range(9))
        monkeypatch.setattr(
            guard_module.secrets, "token_urlsafe", lambda nbytes=None, made=made: next(made)
        )
        home = tmp_path / name
        home.mkdir()
        options = {}
        if name == "off":
            (home / "blocker").write_text("a file")
            options["directory"] = home / "blocker"
        with Session(home, config(), answers={"9": LISTED}, **options) as session:
            script(session)
            outcome = session.finish()
        seen[name] = (session.out, session.upstream, outcome.guard, outcome.code)
    assert seen["recorded"] == seen["off"]
    assert seen["off"][2] == GuardCounts(
        held=1, confirmed=1, refused=1, dropped=2, lists_extended=1, tools_left=1
    )
    assert not (tmp_path / "off" / "blocker").is_dir()
    assert len(list((tmp_path / "recorded" / "recording" / "sessions").glob("*.jsonl"))) == 1


# Without a guard


def test_without_a_guard_the_session_file_has_no_word_of_the_guard(tmp_path):
    with Session(tmp_path, None, answers={"9": LISTED}) as session:
        request = line({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
        session.passes(request, LISTED.encode() + b"\n")
        data = confirming("delete_ticket", ARGS, "zq-kept-as-any-argument", 1)
        session.passes(data, stub_line(1, "tools/call"))
        outcome = session.finish()
    assert outcome.guard is None and outcome.dropped == 0
    events = recorded(session)
    assert list(events[0]) == ["t", "session", "seq", "kind", "v", "vetlayer", "transport"]
    assert all("guard" not in event and "cause" not in event for event in events)
    assert all(event.get("from") != "proxy" for event in events)
    call_event = events[-3]
    assert call_event["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}
