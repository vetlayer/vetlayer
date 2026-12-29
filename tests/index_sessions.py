"""Helpers for the index tests: recorded sessions made by the real recorder, and a way to read
the database back."""

import sqlite3
from pathlib import Path
from typing import Any

from recording import Session, tool

from vetlayer.index import reindex

TABLES = {
    "sessions": "id",
    "calls": "session, seq",
    "tools_seen": "name",
    "session_tools": "session, name",
    "guard_other": "session, cause",
    "guarded_tools": "session, name",
    "built_from": "files, digest",
}


def initialize(session: Session, client: Any = None, protocol: str = "2025-06-18") -> None:
    request_id = next(session.ids)
    info = {"name": "bike-client", "version": "1.2"} if client is None else client
    session.client(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "initialize",
            "params": {"protocolVersion": protocol, "clientInfo": info, "capabilities": {}},
        }
    )
    session.server(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": protocol,
                "serverInfo": {"name": "bike-server", "version": "3"},
                "capabilities": {},
            },
        }
    )


FIRST_LIST = [
    tool("search_tickets", ["status"]),
    tool("delete_ticket", ["ticket_id"]),
    tool("get_bike", ["bike_id"]),
    tool("get_invoice", ["invoice_id"]),
    tool("frobnicate", []),
    tool("list_parts", []),
]
SECOND_LIST = [
    tool("search_tickets", ["status"]),
    tool("delete_ticket", ["ticket_id"]),
    tool("get_bike", ["bike_id"], annotations={"destructiveHint": True}),
    tool("frobnicate", []),
    tool("list_parts", []),
]
OK = {"content": [{"type": "text", "text": "fine"}]}


def main_session(directory: Path) -> Session:
    """A closed session with every shape the index has to handle."""
    session = Session(directory)
    initialize(session)
    session.list_tools(FIRST_LIST)
    read = session.call("search_tickets", {"status": "open"})
    session.mono.value += 0.123
    session.result(read, OK)
    write = session.call("delete_ticket", {"ticket_id": "t1"})
    session.mono.value += 0.05
    session.result(write, error={"code": -32000, "message": "refused"})
    unlisted = session.call("mystery_tool")
    session.result(unlisted, OK)
    flagged = session.call("frobnicate", {})
    session.result(flagged, {"isError": True, "content": []})
    session.call("get_bike", {"bike_id": "b1"})
    session.list_tools(SECOND_LIST)
    flipped = session.call("get_bike", {"bike_id": "b1"})
    session.result(flipped, OK)
    gone = session.call("get_invoice", {"invoice_id": "i1"})
    session.result(gone, OK)
    session.close("close")
    return session


def event_of(session: Session, kind: str, tool_name: str | None = None, nth: int = 0) -> dict:
    found = [
        event
        for event in session.events()
        if event["kind"] == kind and (tool_name is None or event.get("tool") == tool_name)
    ]
    return found[nth]


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def table(path: Path, name: str) -> list[dict[str, Any]]:
    """Every row of a table, ordered by its primary key, as dictionaries."""
    connection = connect(path)
    try:
        connection.row_factory = sqlite3.Row
        cursor = connection.execute(f"SELECT * FROM {name} ORDER BY {TABLES[name]}")
        return [dict(row) for row in cursor]
    finally:
        connection.close()


def dump(path: Path) -> dict[str, list[dict[str, Any]]]:
    return {name: table(path, name) for name in TABLES}


def make_session_rows_unusable(directory: Path) -> int:
    """Index the sessions of `directory`, then give every session row a count of calls that is
    not a number, so that the rows are there and no rule can use one. The number of rows."""
    reindex(directory)
    connection = sqlite3.connect(directory / "index.db")
    changed = connection.execute("UPDATE sessions SET tool_calls = 'many'").rowcount
    connection.commit()
    connection.close()
    return changed
