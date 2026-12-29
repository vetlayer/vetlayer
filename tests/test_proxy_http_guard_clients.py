"""The SDK's own client and server with the guarded HTTP layer between them, in both styles of the
protocol and with both ways to ask."""

import asyncio
import contextlib
import json

import httpx2
import pytest
from guard_proxy_support import HELD_FIRST_LINE
from http_guard_support import _TOKEN, Secrets
from http_proxy_support import WAIT, layer
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import Context, MCPServer
from mcp_types import (
    ElicitRequest,
    ElicitRequestFormParams,
    ElicitResult,
    InputRequiredResult,
)
from pydantic import Field
from test_proxy_http_clients import OPEN, fresh_shop, served, visit
from test_proxy_http_guard_refusals import SENTENCES

from vetlayer.guard import GUARDED_TOOL_SENTENCE, GuardConfig
from vetlayer.proxy.http_guard import HttpGuard


def guard_of(*tools: str, **settings) -> HttpGuard:
    config = GuardConfig(tools=frozenset(tools or ("delete_ticket",)), **settings)
    return HttpGuard(config, say=lambda key: True, new_secret=Secrets())


@contextlib.asynccontextmanager
async def client_of(port: int, mode: str, answer=None, who: str | None = "rider-1"):
    headers = {} if who is None else {"Authorization": f"Bearer {who}"}
    url = f"http://127.0.0.1:{port}/mcp"
    async with asyncio.timeout(WAIT):
        async with (
            httpx2.AsyncClient(timeout=WAIT, headers=headers) as http,
            Client(
                streamable_http_client(url, http_client=http),
                mode=mode,
                elicitation_callback=answer,
            ) as client,
        ):
            yield client


def text(result) -> str:
    return result.content[0].text


# Without a guarded call, nothing is different


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_sdk_client_gets_the_same_when_no_guarded_tool_is_called(mode):
    with fresh_shop() as shop:
        direct = asyncio.run(visit(shop.url, mode))
    with fresh_shop() as shop, layer(shop.url, guard=guard_of("no_such_name")) as port:
        relayed = asyncio.run(visit(f"http://127.0.0.1:{port}/mcp", mode))
    assert relayed == direct


# With the token


@pytest.mark.parametrize(
    ("mode", "who"), [("auto", "rider-1"), ("legacy", "rider-1"), ("legacy", None)]
)
def test_a_call_is_confirmed_with_the_token(mode, who):
    """In the old style the session id tells the caller when there is no credential."""

    async def run(port: int) -> None:
        async with client_of(port, mode, who=who) as client:
            (entry,) = [t for t in (await client.list_tools()).tools if t.name == "delete_ticket"]
            assert entry.description.endswith(GUARDED_TOOL_SENTENCE)
            held = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert held.is_error and text(held).startswith(HELD_FIRST_LINE)
            assert not (await client.call_tool("get_ticket_by_id", {"ticket_id": 1})).is_error
            confirmed = {"ticket_id": 1, "confirm_token": _TOKEN.findall(text(held))[0]}
            done = await client.call_tool("delete_ticket", confirmed)
            assert not done.is_error and json.loads(text(done)) == {"deleted": 1}
            assert (await client.call_tool("get_ticket_by_id", {"ticket_id": 1})).is_error
            assert (await client.call_tool("delete_ticket", confirmed)).is_error

    with fresh_shop() as shop, layer(shop.url, guard=guard_of()) as port:
        asyncio.run(run(port))


def test_a_new_client_without_a_credential_is_refused():
    async def run(port: int) -> None:
        async with client_of(port, "auto", who=None) as client:
            refused = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert refused.is_error and text(refused) == SENTENCES["anonymous"]
            assert not (await client.call_tool("get_ticket_by_id", {"ticket_id": 1})).is_error

    with fresh_shop() as shop, layer(shop.url, guard=guard_of()) as port:
        asyncio.run(run(port))


# With the form


@pytest.mark.parametrize(
    ("answer", "runs"),
    [
        (ElicitResult(action="accept", content={"confirm": True}), True),
        (ElicitResult(action="accept", content={"confirm": False}), False),
        (ElicitResult(action="decline"), False),
        (ElicitResult(action="cancel"), False),
    ],
)
def test_a_person_is_asked_with_a_form(answer, runs):
    asked = []

    async def person(context, params) -> ElicitResult:
        asked.append(params)
        return answer

    async def run(port: int) -> None:
        async with client_of(port, "auto", person) as client:
            result = await client.call_tool("delete_ticket", {"ticket_id": 1})
            if runs:
                assert json.loads(text(result)) == {"deleted": 1}
            else:
                assert result.is_error and text(result) == SENTENCES["declined"]
            gone = await client.call_tool("get_ticket_by_id", {"ticket_id": 1})
            assert gone.is_error == runs

    with fresh_shop() as shop, layer(shop.url, guard=guard_of()) as port:
        asyncio.run(run(port))
    ((params),) = asked
    assert 'Tool: delete_ticket\n  "ticket_id": 1' in params.message
    assert set(params.requested_schema["properties"]) == {"confirm"}


def test_an_old_client_that_takes_forms_gets_the_token():
    async def person(context, params) -> ElicitResult:
        raise AssertionError("the old style has no form of the layer")

    async def run(port: int) -> None:
        async with client_of(port, "legacy", person) as client:
            held = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert text(held).startswith(HELD_FIRST_LINE)

    with fresh_shop() as shop, layer(shop.url, guard=guard_of()) as port:
        asyncio.run(run(port))


# A server that checks the parameter headers


def shop_with_headers(ran: list):
    made = MCPServer("bikeshop")

    @made.tool()
    def delete_ticket(
        ticket_id: int = Field(json_schema_extra={"x-mcp-header": "Ticket"}),
        key: str = Field(default="", json_schema_extra={"x-mcp-header": "Key"}),
    ) -> str:
        """Delete one repair ticket."""
        ran.append((ticket_id, key))
        return "deleted"

    return made.streamable_http_app(transport_security=OPEN)


async def yes(context, params) -> ElicitResult:
    return ElicitResult(action="accept", content={"confirm": True})


def test_the_header_of_an_added_argument_is_there_for_a_server_that_checks_it():
    ran = []

    async def run(port: int) -> None:
        async with client_of(port, "auto", yes) as client:
            await client.list_tools()
            result = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert text(result) == "deleted"

    guard = guard_of(idempotency={"delete_ticket": "key"})
    with (
        served(shop_with_headers(ran)) as shop,
        layer(f"http://127.0.0.1:{shop}/mcp", guard=guard) as port,
    ):
        asyncio.run(run(port))
    ((number, key),) = ran
    assert number == 1 and len(key) == 32


def test_after_a_restart_the_client_lists_the_tools_again_and_repeats_the_call():
    """The client knows the schema and sends the header, and the layer has not seen a list."""
    ran, refused = [], []

    async def run(port: int, guard: HttpGuard) -> None:
        async with client_of(port, "auto", yes) as client:
            await client.list_tools()
            guard._param_headers.clear()
            result = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert text(result) == "deleted"

    guard = guard_of()
    real = guard._mismatch
    guard._mismatch = lambda *args: refused.append(1) or real(*args)
    with (
        served(shop_with_headers(ran)) as shop,
        layer(f"http://127.0.0.1:{shop}/mcp", guard=guard) as port,
    ):
        asyncio.run(run(port, guard))
    assert refused == [1] and ran == [(1, "")]


# A server that asks its own question


def asking_shop(ran: list):
    made = MCPServer("bikeshop")

    @made.tool()
    def delete_ticket(ticket_id: int, context: Context) -> str | InputRequiredResult:
        """Delete one repair ticket, after asking why."""
        given = context.input_responses
        if not given:
            schema = {"type": "object", "properties": {"why": {"type": "string"}}}
            question = ElicitRequestFormParams(message="Why?", requested_schema=schema)
            return InputRequiredResult(
                input_requests={"why": ElicitRequest(params=question)}, request_state="s-1"
            )
        ran.append((ticket_id, context.request_state, given["why"].content))
        return "deleted"

    return made.streamable_http_app(transport_security=OPEN)


def test_a_guarded_tool_that_asks_itself_needs_a_second_confirmation():
    ran, asked = [], []

    async def person(context, params) -> ElicitResult:
        asked.append(params.message)
        mine = params.message.startswith("VetLayer")
        return ElicitResult(action="accept", content={"confirm": True} if mine else {"why": "old"})

    async def run(port: int) -> None:
        async with client_of(port, "auto", person) as client:
            result = await client.call_tool("delete_ticket", {"ticket_id": 1})
            assert text(result) == "deleted"

    with (
        served(asking_shop(ran)) as shop,
        layer(f"http://127.0.0.1:{shop}/mcp", guard=guard_of()) as port,
    ):
        asyncio.run(run(port))
    assert len(asked) == 3 and asked[1] == "Why?"
    assert "why" not in asked[0] and '"why":"old"' in asked[2]
    ((ticket_id, state, content),) = ran
    assert (ticket_id, content) == (1, {"why": "old"}) and state
