"""The same script, over stdio and over HTTP, gives the same recording but for the transport and the
time, and the same report, so that `report` does not care which one made it."""

import json
from collections.abc import Sequence
from pathlib import Path

from guard_proxy_support import GUARDED, Session, call, config, held_token, line, ping, stub_line
from http_guard_support import JSON, rig, with_token
from http_proxy_support import reply
from test_guard import Clock
from test_proxy_guard_recording import LISTED, confirming

from vetlayer.report import make_report, render_json

LIST = {"jsonrpc": "2.0", "id": 9, "method": "tools/list"}
ARGS = {"ticket_id": 7}
TIME = {"t", "session", "seq", "bytes", "ms", "transport"}


def script() -> list[tuple[str, dict | list, str | None]]:
    """What a client does: a message, and what it does with the token of the answer before it.
    `token` is the name of a token it was given by a step whose `keep` is that name."""
    return [
        ("list", LIST, None),
        ("hold", call("delete_ticket", ARGS, 1), "first"),
        ("confirm", call("delete_ticket", ARGS, 2), "first"),
        ("confirm", call("delete_ticket", ARGS, 3), "first"),  # used
        ("hold", call("delete_ticket", ARGS, 4), "second"),
        ("confirm", call("delete_ticket", {"ticket_id": 8}, 5), "second"),  # other arguments
        ("hold", call("delete_ticket", ARGS, 6), "third"),
        ("late", call("delete_ticket", ARGS, 7), "third"),  # expired
        ("plain", call("mystery_tool", ARGS, 10), None),  # a tool nobody listed
        ("plain", call("Delete_Ticket", ARGS, 11), None),  # a look-alike
        ("plain", [call("delete_ticket", ARGS, 12), ping(13)], None),  # a guarded call in a batch
        ("plain", call("get_tickets", {"status": "open"}, 14), None),  # a call nobody guards
        ("plain", ping(15), None),
    ]


# Calls with an id that pairing does not accept: the guard answers them, and no answer is paired.
# Over stdio that stops the pairing of the session and over HTTP that of its exchange, so the
# report says it of the one only, and the two are compared by their events.
ODD = [("plain", call("delete_ticket", ARGS, number), None) for number in (2**31, "caf\u00e9")]


def over_stdio(tmp_path: Path, more: Sequence[tuple] = ()) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    clock = Clock()
    tokens: dict[str, str] = {}
    with Session(tmp_path, config(), answers={"9": LISTED}, clock=clock) as session:
        for step, message, keep in [*script(), *more]:
            if step == "list":
                session.send(line(message))
                session.forwarded.append(line(message))
                session.shown.append(session.read_line())
            elif step == "hold":
                session.send(line(message))
                answer = session.read_line()
                session.shown.append(answer)
                tokens[keep] = held_token(answer, message["id"])
            elif step in ("confirm", "late"):
                if step == "late":
                    clock.now += 301
                session.send(
                    confirming(
                        "delete_ticket", message["params"]["arguments"], tokens[keep], message["id"]
                    )
                )
                answer = session.read_line()
                session.shown.append(answer)
                if json.loads(answer)["result"].get("stub"):
                    session.forwarded.append(line(message))
            elif isinstance(message, list):
                session.send(line(message))
            else:
                session.send(line(message))
                if message["method"] == "ping" or message["params"]["name"] in (
                    "mystery_tool",
                    "get_tickets",
                ):
                    session.forwarded.append(line(message))
                    session.shown.append(stub_line(message["id"], message["method"]))
                    assert session.read_line() == session.shown[-1]
                else:
                    session.shown.append(session.read_line())
        session.finish(compare_out=False)
    return session.directory


def stubbed(seen, connection) -> None:
    message = json.loads(seen.body)
    result = {"stub": message["method"]}
    body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
    connection.sendall(reply("200 OK", JSON, body=body))


def over_http(tmp_path: Path, more: Sequence[tuple] = ()) -> Path:
    tokens: dict[str, str] = {}
    listing = json.dumps(json.loads(LISTED)).encode()
    with rig(tmp_path / "recording", tools=tuple(sorted(GUARDED))) as shop:
        shop.shop.answers["tools/list"] = reply("200 OK", JSON, body=listing)
        for method in ("tools/call", "ping"):
            shop.shop.answers[method] = stubbed
        for step, message, keep in [*script(), *more]:
            if step == "hold":
                tokens[keep] = shop.hold(message)
            elif step in ("confirm", "late"):
                if step == "late":
                    shop.clock.now += 301
                shop.send(with_token(message, tokens[keep]))
            else:
                shop.send(message)
    return tmp_path / "recording"


def events_of(directory: Path) -> list[dict]:
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    hashes: dict[str, int] = {}
    found = []
    for event in events:
        event = {key: value for key, value in event.items() if key not in TIME}
        if "args_hash" in event:
            event["args_hash"] = hashes.setdefault(event["args_hash"], len(hashes))
        if event["kind"] == "session_end":
            event = {key: event[key] for key in ("kind", "requests", "responses", "dropped")}
        found.append(event)
    return found


def test_the_same_script_gives_the_same_events_over_both(tmp_path):
    stdio = events_of(over_stdio(tmp_path / "stdio", ODD))
    http = events_of(over_http(tmp_path / "http", ODD))
    assert [event["kind"] for event in stdio] == [event["kind"] for event in http]
    for ours, theirs in zip(stdio, http, strict=True):
        assert ours == theirs
    assert [e.get("guard") for e in http if e["kind"] == "request"][:8] == [
        None,
        "held",
        "confirmed",
        "refused",
        "held",
        "refused",
        "held",
        "refused",
    ]


def report_of(directory: Path) -> dict:
    """The data of `report --json`, without where the recordings are and when they began."""
    data = json.loads(render_json(make_report(directory).data))
    data.pop("directory")
    data["totals"].pop("first_session_start")
    data["totals"].pop("last_session_start")
    return data


def test_the_report_of_both_is_the_same(tmp_path):
    over_stdio(tmp_path / "stdio")
    over_http(tmp_path / "http")
    one = report_of(tmp_path / "stdio" / "recording")
    two = report_of(tmp_path / "http" / "recording")
    assert "guard_count" not in one["guard"], "the guard's count is there and shows no difference"
    assert one == two
    assert one["guard"]["held"] == 3 and one["guard"]["confirmed"] == 1
    assert one["guard"]["refused"] == 5 and one["totals"]["calls_answered_by_guard"] == 8
