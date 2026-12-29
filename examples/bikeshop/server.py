"""An invented bike-shop repair-ticketing server, speaking MCP over stdio or HTTP.

The tool surface is deliberately poor: it is the lint target for VetLayer, and
it is not an example of how to design a server. Endpoint-mirrored names,
duplicate tools, loose parameter schemas, a long list of required parameters
and an unconfirmed delete are all here on purpose. All data is made up.

Run it with `python examples/bikeshop/server.py`. With `--http PORT` it listens at
`http://127.0.0.1:PORT/mcp` instead.
"""

import argparse
import contextlib
import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

mcp = MCPServer("bikeshop")

CUSTOMERS: dict[int, dict[str, Any]] = {
    1: {"id": 1, "name": "Pat Example", "phone": "555-0101", "email": "pat@example.com"},
    2: {"id": 2, "name": "Robin Sample", "phone": "555-0102", "email": "robin@example.com"},
    3: {"id": 3, "name": "Casey Placeholder", "phone": "555-0103", "email": "casey@example.com"},
}

TICKETS: dict[int, dict[str, Any]] = {
    1: {
        "id": 1,
        "customer_name": "Pat Example",
        "customer_phone": "555-0101",
        "bike_type": "road bike",
        "problem": "Rear derailleur skips gears",
        "priority": "normal",
        "due_date": "2030-03-01",
        "assignee": "Alex",
        "status": "open",
        "comments": [],
    },
    2: {
        "id": 2,
        "customer_name": "Robin Sample",
        "customer_phone": "555-0102",
        "bike_type": "cargo bike",
        "problem": "Flat front tire",
        "priority": "high",
        "due_date": "2030-03-02",
        "assignee": "Sam",
        "status": "in_progress",
        "comments": ["Tube ordered."],
    },
    3: {
        "id": 3,
        "customer_name": "Casey Placeholder",
        "customer_phone": "555-0103",
        "bike_type": "kids bike",
        "problem": "Loose handlebars",
        "priority": "low",
        "due_date": "2030-02-20",
        "assignee": "Alex",
        "status": "done",
        "comments": [],
    },
    4: {
        "id": 4,
        "customer_name": "Pat Example",
        "customer_phone": "555-0101",
        "bike_type": "road bike",
        "problem": "Annual tune-up",
        "priority": "low",
        "due_date": "2030-03-15",
        "assignee": "Sam",
        "status": "open",
        "comments": [],
    },
}

_next_ticket_id = max(TICKETS) + 1


def _dump(value: Any) -> str:
    return json.dumps(value)


def _ticket(ticket_id: int) -> dict[str, Any]:
    if ticket_id not in TICKETS:
        raise ToolError(f"Ticket {ticket_id} not found")
    return TICKETS[ticket_id]


def _list_tickets(status: str) -> str:
    return _dump([t for t in TICKETS.values() if not status or t["status"] == status])


STATUS_FIELD = Field(default="", description="Status filter: open, in_progress, done")
OPTIONS_FIELD = Field(default_factory=dict, description="Options.")
STATUS_REQUIRED_FIELD = Field(description="Status: open, in_progress, done")


@mcp.tool(description="Get tickets.")
def get_tickets(status: str = STATUS_FIELD, options: dict[str, Any] = OPTIONS_FIELD) -> str:
    return _list_tickets(status)


@mcp.tool(description="Get tickets.")
def list_tickets(status: str = STATUS_FIELD, options: dict[str, Any] = OPTIONS_FIELD) -> str:
    return _list_tickets(status)


@mcp.tool(description="Get ticket.")
def get_ticket_by_id(ticket_id: int) -> str:
    return _dump(_ticket(ticket_id))


@mcp.tool(description="Create ticket.")
def post_tickets(
    customer_name: str,
    customer_phone: str,
    bike_type: str,
    problem: str,
    priority: str,
    due_date: str,
    assignee: str,
) -> str:
    global _next_ticket_id
    ticket = {
        "id": _next_ticket_id,
        "customer_name": customer_name,
        "customer_phone": customer_phone,
        "bike_type": bike_type,
        "problem": problem,
        "priority": priority,
        "due_date": due_date,
        "assignee": assignee,
        "status": "open",
        "comments": [],
    }
    TICKETS[_next_ticket_id] = ticket
    _next_ticket_id += 1
    return _dump(ticket)


@mcp.tool(description="Update ticket.")
def put_ticket_by_id(
    ticket_id: int,
    customer_name: str,
    customer_phone: str,
    bike_type: str,
    problem: str,
    priority: str,
    due_date: str,
    assignee: str,
    status: str = STATUS_REQUIRED_FIELD,
) -> str:
    ticket = _ticket(ticket_id)
    ticket.update(
        customer_name=customer_name,
        customer_phone=customer_phone,
        bike_type=bike_type,
        problem=problem,
        priority=priority,
        due_date=due_date,
        assignee=assignee,
        status=status,
    )
    return _dump(ticket)


@mcp.tool(description="Delete ticket.")
def delete_ticket(ticket_id: int) -> str:
    _ticket(ticket_id)
    del TICKETS[ticket_id]
    return _dump({"deleted": ticket_id})


@mcp.tool(description="Get customers.")
def get_customers() -> str:
    return _dump(list(CUSTOMERS.values()))


@mcp.tool(description="Get customer.")
def get_customer_by_id(customer_id: int) -> str:
    if customer_id not in CUSTOMERS:
        raise ToolError(f"Customer {customer_id} not found")
    return _dump(CUSTOMERS[customer_id])


@mcp.tool(description="Add comment.")
def post_ticket_comments(ticket_id: int, comment: str) -> str:
    ticket = _ticket(ticket_id)
    ticket["comments"].append(comment)
    return _dump(ticket)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="An invented bike shop, over stdio.")
    parser.add_argument("--http", type=int, metavar="PORT", help="listen on 127.0.0.1:PORT instead")
    port = parser.parse_args().http
    if port is None:
        mcp.run()
    else:
        with contextlib.suppress(KeyboardInterrupt):  # a Ctrl-C ends it, without a traceback
            mcp.run("streamable-http", host="127.0.0.1", port=port)
