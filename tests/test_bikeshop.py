"""Drives examples/bikeshop/server.py over stdio with the SDK client."""

import json
import sys
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters

SERVER = Path(__file__).resolve().parent.parent / "examples" / "bikeshop" / "server.py"
TIMEOUT_SECONDS = 30

TICKET_FIELDS = {
    "customer_name",
    "customer_phone",
    "bike_type",
    "problem",
    "priority",
    "due_date",
    "assignee",
}

MAX_DESCRIPTION_LENGTH = 20

EXPECTED_TOOLS = {
    "get_tickets",
    "list_tickets",
    "get_ticket_by_id",
    "post_tickets",
    "put_ticket_by_id",
    "delete_ticket",
    "get_customers",
    "get_customer_by_id",
    "post_ticket_comments",
}


def drive(scenario):
    """Run `scenario(client)` against a fresh server subprocess and return its result."""

    async def main():
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
        with anyio.fail_after(TIMEOUT_SECONDS):
            async with Client(params, mode="legacy") as client:
                return await scenario(client)

    return anyio.run(main)


def list_tools():
    async def scenario(client):
        return (await client.list_tools()).tools

    return {tool.name: tool for tool in drive(scenario)}


@pytest.fixture(scope="module")
def tools():
    """The listing of one server, read once, for the tests that only inspect schemas."""
    return list_tools()


def payload(result):
    return json.loads(result.content[0].text)


def test_tools_list_is_exactly_the_nine_tools(tools):
    assert len(tools) == 9
    assert set(tools) == EXPECTED_TOOLS


def test_delete_ticket_has_no_confirmation_of_any_kind(tools):
    assert set(tools["delete_ticket"].input_schema["properties"]) == {"ticket_id"}
    assert not any("confirm" in name for name in tools)

    async def scenario(client):
        deleted = await client.call_tool("delete_ticket", {"ticket_id": 1})
        after = await client.call_tool("get_ticket_by_id", {"ticket_id": 1})
        return deleted, after

    deleted, after = drive(scenario)
    assert not deleted.is_error
    assert after.is_error


def test_get_tickets_has_loose_status_and_freeform_options(tools):
    schema = tools["get_tickets"].input_schema
    options = schema["properties"]["options"]
    assert options["type"] == "object"
    assert not options.get("properties")
    status = schema["properties"]["status"]
    assert status["type"] == "string"
    assert "enum" not in status
    assert "open, in_progress, done" in status["description"]


def test_get_tickets_and_list_tickets_are_identical_but_for_the_name(tools):
    assert tools["get_tickets"].description == tools["list_tickets"].description
    assert tools["get_tickets"].input_schema == tools["list_tickets"].input_schema


def test_post_tickets_has_exactly_seven_required_parameters(tools):
    schema = tools["post_tickets"].input_schema
    assert set(schema["properties"]) == TICKET_FIELDS
    assert set(schema["required"]) == TICKET_FIELDS
    assert set(schema["properties"]) == set(schema["required"])
    assert len(schema["required"]) == 7


def test_put_ticket_by_id_takes_exactly_the_id_the_ticket_fields_and_status(tools):
    schema = tools["put_ticket_by_id"].input_schema
    assert set(schema["properties"]) == {"ticket_id", "status"} | TICKET_FIELDS


def test_put_ticket_by_id_status_is_a_required_free_string_listing_its_values(tools):
    schema = tools["put_ticket_by_id"].input_schema
    status = schema["properties"]["status"]
    assert "status" in schema["required"]
    assert status["type"] == "string"
    assert "enum" not in status
    assert "open, in_progress, done" in status["description"]


def test_post_ticket_comments_takes_exactly_ticket_id_and_comment(tools):
    schema = tools["post_ticket_comments"].input_schema
    assert set(schema["properties"]) == {"ticket_id", "comment"}


def test_every_description_is_terse(tools):
    for name, tool in tools.items():
        assert tool.description, name
        assert len(tool.description) <= MAX_DESCRIPTION_LENGTH, name


def test_status_filter_returns_only_open_seed_tickets():
    async def scenario(client):
        everything = payload(await client.call_tool("get_tickets", {}))
        open_only = payload(await client.call_tool("get_tickets", {"status": "open"}))
        return everything, open_only

    everything, open_only = drive(scenario)
    assert open_only
    assert all(t["status"] == "open" for t in open_only)
    expected = [t["id"] for t in everything if t["status"] == "open"]
    assert [t["id"] for t in open_only] == expected
    assert len(open_only) < len(everything)


def test_created_ticket_round_trips():
    new = {
        "customer_name": "Test Rider",
        "customer_phone": "555-0199",
        "bike_type": "cargo bike",
        "problem": "Squeaky brakes",
        "priority": "high",
        "due_date": "2030-01-01",
        "assignee": "Sam",
    }

    async def scenario(client):
        created = payload(await client.call_tool("post_tickets", new))
        fetched = await client.call_tool("get_ticket_by_id", {"ticket_id": created["id"]})
        return created, fetched

    created, fetched = drive(scenario)
    assert not fetched.is_error
    assert payload(fetched) == created
    assert created["problem"] == "Squeaky brakes"


@pytest.mark.parametrize(
    "tool", ["get_ticket_by_id", "delete_ticket", "get_customer_by_id"]
)
def test_unknown_id_is_an_error_result(tool):
    async def scenario(client):
        return await client.call_tool(tool, {_id_name(tool): 9999})

    assert drive(scenario).is_error


def _id_name(tool):
    return "customer_id" if "customer" in tool else "ticket_id"
