"""A whole recording, and the report of it, for the client of the SDK in both styles with the
guard on in front of the invented bike shop."""

import asyncio
import json

import pytest
from http_guard_support import _TOKEN
from http_proxy_support import layer
from http_trail_support import recordings
from mcp_types import ElicitResult
from test_proxy_http_clients import fresh_shop
from test_proxy_http_guard_clients import client_of, guard_of, text

from vetlayer.report import make_report, render_json, render_text

DECLINED = "a person was asked and did not agree to the call"


def requests_of(directory) -> list[dict]:
    (events,) = recordings(directory)
    return [event for event in events if event["kind"] == "request"]


@pytest.mark.parametrize("who", ["rider-1", None], ids=["authorization", "session only"])
def test_the_old_style_with_the_token_leaves_a_whole_recording(tmp_path, who):
    tokens: list[str] = []

    async def run(port: int) -> None:
        async with client_of(port, "legacy", who=who) as client:
            await client.list_tools()
            held = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert held.is_error
            await client.call_tool("get_ticket_by_id", {"ticket_id": 1})
            token = _TOKEN.findall(text(held))[0]
            tokens.append(token)
            confirmed = {"ticket_id": 1, "confirm_token": token}
            assert not (await client.call_tool("delete_ticket", confirmed)).is_error
            assert (await client.call_tool("delete_ticket", confirmed)).is_error

    with fresh_shop() as shop, layer(shop.url, tmp_path, guard=guard_of()) as port:
        asyncio.run(run(port))
    (events,) = recordings(tmp_path)
    assert events[0]["guard"] is True and events[1]["tools"] == ["delete_ticket"]
    assert events[-1]["kind"] == "session_end" and events[-1]["dropped"] == 0
    calls = [e for e in events if e["kind"] == "request" and e.get("method") == "tools/call"]
    assert [(e["tool"], e.get("guard"), e.get("cause")) for e in calls] == [
        ("delete_ticket", "held", None),
        ("get_ticket_by_id", None, None),
        ("delete_ticket", "confirmed", None),
        ("delete_ticket", "refused", "used"),
    ]
    assert calls[0]["args_hash"] == calls[2]["args_hash"] == calls[3]["args_hash"]
    answers = [e for e in events if e["kind"] == "response" and e.get("method") == "tools/call"]
    assert [e["from"] for e in answers] == ["proxy", "server", "server", "proxy"]
    data = make_report(tmp_path).data["guard"]
    assert (data["held"], data["confirmed"], data["refused"]) == (1, 1, 1)
    assert data["never_confirmed"]["never_confirmed"] == 0
    assert json.loads(render_json(make_report(tmp_path).data))["guard"]["refused_by_cause"] == [
        {"cause": "used", "calls": 1}
    ]
    assert len(tokens) == 1
    for path in tmp_path.rglob("*.jsonl"):
        assert tokens[0].encode() not in path.read_bytes()


@pytest.mark.parametrize(
    ("answer", "runs"),
    [
        (ElicitResult(action="accept", content={"confirm": True}), True),
        (ElicitResult(action="decline"), False),
    ],
    ids=["accepted", "declined"],
)
def test_the_new_style_with_a_form_leaves_a_whole_recording(tmp_path, answer, runs):
    async def person(context, params) -> ElicitResult:
        return answer

    async def run(port: int) -> None:
        async with client_of(port, "auto", person) as client:
            await client.list_tools()
            await client.call_tool("delete_ticket", {"ticket_id": 1})
            await client.call_tool("get_ticket_by_id", {"ticket_id": 1})

    with fresh_shop() as shop, layer(shop.url, tmp_path, guard=guard_of()) as port:
        asyncio.run(run(port))
    calls = [e for e in requests_of(tmp_path) if e.get("method") == "tools/call"]
    words = [(e["tool"], e.get("guard"), e.get("cause")) for e in calls]
    if runs:
        assert words == [
            ("delete_ticket", "held", None),
            ("delete_ticket", "confirmed", None),
            ("get_ticket_by_id", None, None),
        ]
        assert calls[0]["args_hash"] == calls[1]["args_hash"] is not None
    else:
        assert words == [
            ("delete_ticket", "held", None),
            ("delete_ticket", "refused", "declined"),
            ("get_ticket_by_id", None, None),
        ]
    data = make_report(tmp_path).data
    guard = data["guard"]
    assert (guard["held"], guard["confirmed"], guard["refused"]) == (1, int(runs), int(not runs))
    assert guard["never_confirmed"]["never_confirmed"] == (0 if runs else 1)
    assert (f"    declined: {DECLINED}" in render_text(data)) == (not runs)
    for path in tmp_path.rglob("*.jsonl"):
        assert b"requestState" not in path.read_bytes()
        assert b"vetlayer-confirm" not in path.read_bytes()
