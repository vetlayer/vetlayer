"""Helpers for the report tests: bike shop sessions made by the real recorder, and an index
written by hand for the cases a recorder cannot produce."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import recording
from index_sessions import OK, initialize
from recording import Session, tool

from vetlayer.index import SCHEMA, SCHEMA_VERSION

SHOP_TOOLS = [
    tool("list_tickets", ["status"], description="List tickets."),
    tool("get_tickets", ["status"], description="Get tickets."),
    tool("get_ticket_by_id", ["ticket_id"], description="Get a ticket."),
    tool("post_tickets", ["subject"], description="Create a ticket."),
    tool("put_ticket_by_id", ["ticket_id"], description="Update a ticket."),
    tool("delete_ticket", ["ticket_id"], description="Delete a ticket."),
    tool("get_customers", [], description="Get customers."),
    tool("get_customer_by_id", ["customer_id"], description="Get a customer."),
    tool("post_ticket_comments", ["ticket_id"], description="Add a comment."),
]
ERROR = {"code": -32000, "message": "refused"}
FAILED = {"isError": True, "content": []}


def started(directory: Path, moment: datetime, listed: bool = True, client: Any = None) -> Session:
    """A session whose first event is stamped `moment`, with the shop's tool list.

    `client` is the `clientInfo` the session opens with (the default bike client when None);
    `False` opens no `initialize`, so the session records no client."""
    saved = recording.START
    recording.START = moment - timedelta(milliseconds=1)
    try:
        session = Session(directory)
    finally:
        recording.START = saved
    if client is not False:
        initialize(session, client)
    if listed:
        session.list_tools(SHOP_TOOLS)
    return session


def run(session: Session, name: str, arguments: Any = None, *, answer: Any = OK, **error: Any):
    """One call and its answer; `answer=None` leaves the call without a response."""
    request = session.call(name, arguments)
    if error:
        session.result(request, error=error)
    elif answer is not None:
        session.result(request, answer)
    return request


def day(number: int) -> datetime:
    return datetime(2026, 3, number, 9, 30, tzinfo=UTC)


def shop_sessions(directory: Path) -> None:
    """Six sessions that between them exercise every section of the report."""
    one = started(directory, day(1))
    run(one, "list_tickets", {"status": "open"})
    for _ in range(3):
        run(one, "get_ticket_by_id", {"ticket_id": 1})
    run(one, "put_ticket_by_id", {"ticket_id": 1})
    run(one, "delete_ticket", {"ticket_id": 1}, **ERROR)
    one.close("close")

    two = started(directory, day(2))
    run(two, "delete_ticket", {"ticket_id": 2})
    run(two, "list_tickets", {"status": "open"})
    run(two, "post_tickets", {"subject": "flat tire"})
    two.close("close")

    three = started(directory, day(3))
    run(three, "list_tickets", {"status": "open"})
    run(three, "get_ticket_by_id", {"ticket_id": 1})
    run(three, "list_tickets", {"status": "open"})
    run(three, "post_ticket_comments", {"ticket_id": 1})
    run(three, "get_ticket_by_id", {"ticket_id": 2}, answer=None)
    three.close("close")

    four = started(directory, day(4))
    run(four, "list_orders", {})
    run(four, "list_tickets", {"status": "open"})
    run(four, "get_ticket_by_id", {"ticket_id": 1}, answer=FAILED)
    four.close("close")

    five = started(directory, day(5))
    run(five, "put_ticket_by_id", {"ticket_id": 5})
    five.close("close")

    six = started(directory, day(6))
    run(six, "get_customer_by_id", {"customer_id": 3})
    run(six, "get_customer_by_id", {"customer_id": 4})
    run(six, "post_tickets", {"subject": "bell"})
    run(six, "delete_ticket", {"ticket_id": 3})
    run(six, "delete_ticket", {"ticket_id": 3})
    six.close("close")
    stopped_sessions(directory)


def stopped_sessions(directory: Path) -> None:
    """Four sessions on days 7 to 10: pairing stopped for the client, for the server, for both,
    and a response that pairs with nothing while pairing runs."""
    client = started(directory, day(7))
    run(client, "get_customers", {})
    client.client({"jsonrpc": "2.0", "id": 90, "method": "tools/list", "extra": 1})
    run(client, "list_tickets", {"status": "open"})
    run(client, "get_ticket_by_id", {"ticket_id": 7})
    client.close("close")

    server = started(directory, day(8))
    run(server, "list_tickets", {"status": "open"})
    server.server([1, 2])
    run(server, "get_ticket_by_id", {"ticket_id": 8})
    server.close("close")

    both = started(directory, day(9))
    run(both, "get_customers", {})
    both.recorder.lost("client")
    both.recorder.lost("server")
    run(both, "get_customer_by_id", {"customer_id": 9})
    both.close("close")

    loose = started(directory, day(10))
    run(loose, "get_customers", {})
    loose.server({"jsonrpc": "2.0", "id": 77, "result": {}})
    run(loose, "list_tickets", {"status": "open"})
    loose.close("close")


def hand_index(
    path: Path,
    sessions: list[tuple] = (),
    calls: list[tuple] = (),
    tools: list[tuple] = (),
    listings: list[tuple] = (),
    pairing: dict[str, tuple] | None = None,
    version: int = SCHEMA_VERSION,
) -> Path:
    """An index written by hand.

    A session is `(id, started)` or `(id, started, last_event)` (the last event defaults to the
    start), a call `(session, seq, tool, ok, is_write, args_hash)` and a
    tool `(name, last_seen, calls, listed)`; a listing is `(session, name)`. `pairing` maps a
    session id to `(client cause, server cause, responses, unpaired)`.
    """
    connection = sqlite3.connect(path)
    try:
        for statement in SCHEMA:
            connection.execute(statement)
        if "last_event" not in [
            row[1] for row in connection.execute("PRAGMA table_info(sessions)")
        ]:
            connection.execute("ALTER TABLE sessions ADD COLUMN last_event TEXT")
        for sid, begun, *last in sessions:
            connection.execute(
                "INSERT INTO sessions"
                " (id, started, tool_calls, errors, last_event, responses, unpaired, guard,"
                " tool_lists, guard_unwritten, guard_unsaid, held_outside_calls,"
                " confirmed_outside_calls, guard_whole)"
                " VALUES (?, ?, 0, 0, ?, 0, 0, 0, 0, 0, 0, 0, 0, 0)",
                (sid, begun, last[0] if last else begun),
            )
        for sid, seq, name, ok, is_write, args in calls:
            connection.execute(
                "INSERT INTO calls (session, seq, tool, ok, is_write, guarded, args_hash)"
                " VALUES (?, ?, ?, ?, ?, 0, ?)",
                (sid, seq, name, ok, is_write, args),
            )
        for name, last_seen, count, listed in tools:
            connection.execute(
                "INSERT INTO tools_seen VALUES (?, NULL, ?, ?, 0, ?, NULL)",
                (name, last_seen, count, listed),
            )
        for sid, (client, server, responses, unpaired) in (pairing or {}).items():
            connection.execute(
                "UPDATE sessions SET pairing_stopped_client = ?, pairing_stopped_server = ?,"
                " responses = ?, unpaired = ? WHERE id = ?",
                (client, server, responses, unpaired, sid),
            )
        for sid, name in listings:
            connection.execute("INSERT INTO session_tools VALUES (?, ?)", (sid, name))
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
    finally:
        connection.close()
    return path
