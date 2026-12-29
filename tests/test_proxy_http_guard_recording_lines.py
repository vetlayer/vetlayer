"""The lines the guard refuses for their form or for a key that changes objects, and the
spellings of a method that look like another: over stdio and over HTTP the same line is recorded
with the same word and the same cause. The five lines of `test_guard_clear_lines`, some that are
no message, and the spellings of `test_guard_method_fold`."""

import json
from pathlib import Path

import pytest
from guard_proxy_support import Session, config
from http_guard_support import rig, rpc
from test_guard_clear_lines import FIVE, as_line
from test_guard_method_fold import DELETE, SPELLINGS

from vetlayer.proxy import http_guard

TIME = {"t", "session", "seq", "bytes", "ms", "transport"}


def lines() -> dict[str, tuple[bytes, str]]:
    found = {name: (data, cause) for name, (data, cause) in FIVE.items()}
    for number, spelling in enumerate(SPELLINGS, 40):
        message = {"jsonrpc": "2.0", "id": number, "method": spelling, "params": DELETE}
        found[f"the method {spelling}"] = (as_line(json.dumps(message)), "lookalike")
    notice = {"jsonrpc": "2.0", "method": None}
    found["a method that is null"] = (as_line(json.dumps(notice)), "not_a_message")
    found["a result without an id"] = (b'{"jsonrpc":"2.0","result":{}}\n', "not_a_message")
    return found


LINES = lines()


def events_of(directory: Path) -> list[dict]:
    (path,) = (directory / "sessions").glob("*.jsonl")
    events = [json.loads(text) for text in path.read_text().splitlines() if text]
    return [
        {key: value for key, value in event.items() if key not in TIME}
        for event in events
        if event["kind"] not in ("session_start", "session_end", "guard")
    ]


def over_stdio(tmp_path: Path, data: bytes) -> list[dict]:
    tmp_path.mkdir(parents=True)
    with Session(tmp_path, config()) as session:
        session.send(data)
        session.finish(compare_out=False)
    return events_of(session.directory)


def over_http(tmp_path: Path, data: bytes) -> list[dict]:
    with rig(tmp_path / "recording") as shop:
        shop.send(rpc("ping", number=1))  # the server accepts the caller
        shop.send(data.strip())
    return events_of(tmp_path / "recording")[2:]


def shape(event: dict) -> tuple:
    return (
        event["kind"],
        event["from"],
        event.get("method"),
        event.get("guard"),
        event.get("cause"),
    )


@pytest.mark.parametrize("what", LINES)
def test_the_same_line_has_the_same_word_and_cause_over_both(tmp_path, what):
    """The event of the line is the same. Over HTTP a line with an id is answered with a 400, and
    that answer is an event of the sender `proxy` that stdio, which drops such a line, has not."""
    data, cause = LINES[what]
    stdio = over_stdio(tmp_path / "stdio", data)
    http = over_http(tmp_path / "http", data)
    assert [shape(e) for e in stdio[:1]] == [shape(e) for e in http[:1]], (stdio, http)
    assert stdio[0]["guard"] == "refused" and stdio[0]["cause"] == cause
    assert (
        [shape(e) for e in stdio[1:]] == [shape(e) for e in http[1:]]
        or [e["from"] for e in stdio[1:]] == []
        and [e["from"] for e in http[1:]] == ["proxy"]
    )


def test_a_blank_body_is_refused_as_no_message_and_leaves_no_event(tmp_path, monkeypatch):
    """The cause of the answer is `not_a_message`. The recorder skips a blank message, as it skips
    a blank line over stdio, so there is no event for it."""
    found = []
    real = http_guard.HttpGuard.decide

    async def spy(guard, *args, **options):
        decided = await real(guard, *args, **options)
        found.append(decided.verdict)
        return decided

    monkeypatch.setattr(http_guard.HttpGuard, "decide", spy)
    with rig(tmp_path / "recording") as shop:
        shop.send(rpc("ping", number=1))  # the server accepts the caller
        shop.send(b"")
    assert (found[-1].word, found[-1].cause) == ("refused", "not_a_message")
    client = [e for e in events_of(tmp_path / "recording") if e["from"] == "client"]
    assert [e["method"] for e in client] == ["ping"]
