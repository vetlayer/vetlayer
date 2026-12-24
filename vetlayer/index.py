"""The SQLite index over recorded sessions."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

SCHEMA = (
    "CREATE TABLE sessions (id TEXT PRIMARY KEY, started TEXT, ended TEXT, client TEXT,"
    " client_version TEXT, protocol TEXT, tool_calls INTEGER NOT NULL, errors INTEGER NOT NULL,"
    " end_reason TEXT)",
    "CREATE TABLE calls (session TEXT NOT NULL, seq INTEGER NOT NULL, tool TEXT NOT NULL,"
    " ok INTEGER, ms INTEGER, bytes INTEGER, error_code INTEGER, is_write INTEGER,"
    " guarded INTEGER, confirmed INTEGER, args_hash TEXT, t TEXT, PRIMARY KEY (session, seq))",
    "CREATE TABLE tools_seen (name TEXT PRIMARY KEY, first_seen TEXT, last_seen TEXT,"
    " calls INTEGER NOT NULL, errors INTEGER NOT NULL, listed INTEGER NOT NULL, is_write INTEGER)",
)


@dataclass
class ReindexResult:
    sessions: int = 0
    files_skipped: int = 0
    lines_skipped: int = 0
    calls: int = 0
    tools: int = 0


def _stat() -> dict:
    return {"first": None, "last": None, "calls": 0, "errors": 0, "listed": 0, "write": None}


def _touch(stat: dict, moment: str) -> None:
    stat["first"] = min(stat["first"] or moment, moment)
    stat["last"] = max(stat["last"] or moment, moment)


def _label(value: object, *markers: str) -> str | None:
    """A name or version as recorded; a marker stands for text the recorder withheld."""
    if isinstance(value, str) and not value.startswith("<redacted") and value not in markers:
        return value
    return None


def reindex(directory: Path) -> ReindexResult:
    directory = Path(directory)
    result = ReindexResult()
    connection = sqlite3.connect(directory / "index.db")
    for statement in SCHEMA:
        connection.execute(statement)
    tools: dict[str, dict] = {}
    for path in sorted((directory / "sessions").glob("*.jsonl")):
        events = [json.loads(line) for line in path.read_text().splitlines() if line]
        session = events[0]["session"]
        classes: dict[str, int | None] = {}
        open_calls: dict[object, list] = {}
        calls = []
        info = {"client": None, "client_version": None, "protocol": None}
        ended = reason = None
        for event in events:
            kind = event["kind"]
            if kind == "tools":
                classes = {}
                for entry in event["tools"]:
                    write = {"write": 1, "read": 0}.get(entry["class"])
                    classes[entry["name"]] = write
                    stat = tools.setdefault(entry["name"], _stat())
                    stat["listed"] = 1
                    _touch(stat, event["t"])
                    stat["write"] = write
            elif kind == "request" and event["method"] == "tools/call":
                name = event["tool"]
                call = [session, event["seq"], name, None, None, None, None, classes.get(name)]
                call += [None, None, event.get("args_hash"), event["t"]]
                calls.append(call)
                open_calls[event["id"]] = call
                stat = tools.setdefault(name, _stat())
                stat["calls"] += 1
                _touch(stat, event["t"])
            elif kind == "request" and event["method"] == "initialize":
                info["client"] = _label(event["client"]["name"])
                info["client_version"] = _label(event["client"]["version"])
                info["protocol"] = _label(event["protocol"], "other")
            elif (
                kind == "response"
                and event.get("method") == "tools/call"
                and event["id"] in open_calls
                and open_calls[event["id"]][2] == event.get("tool")
            ):
                call = open_calls.pop(event["id"])
                call[3] = int(event["ok"])
                call[4] = event.get("ms")
                call[5] = event["bytes"]
                if not event["ok"]:
                    call[6] = event["error"]["code"]
                    tools[call[2]]["errors"] += 1
            elif kind == "session_end":
                ended, reason = event["t"], event["reason"]
        errors = sum(1 for call in calls if call[3] == 0)
        connection.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",
            (session, events[0]["t"], ended, *info.values(), len(calls), errors, reason),
        )
        connection.executemany("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", calls)
        result.sessions += 1
        result.calls += len(calls)
    for name, stat in sorted(tools.items()):
        values = (stat["first"], stat["last"], stat["calls"], stat["errors"], stat["listed"])
        connection.execute(
            "INSERT INTO tools_seen VALUES (?,?,?,?,?,?,?)", (name, *values, stat["write"])
        )
    result.tools = len(tools)
    connection.commit()
    connection.close()
    return result
