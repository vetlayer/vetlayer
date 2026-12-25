"""The SDK client in its default mode, through the real proxy, against the bike shop.

That client opens with `server/discover` and says who it is in the `_meta` of every request;
the bike shop answers with its own identity in the `_meta` of every answer. The session file
has both and the protocol, and `reindex` puts them in `sessions`.
"""

import json
import os
import shlex
import sys
from pathlib import Path

import anyio
from index_sessions import table
from mcp import Client, StdioServerParameters, types

from vetlayer.index import reindex

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "examples" / "bikeshop" / "server.py"
SALT = b"default mode test salt, 32 bytes!"[:32]


async def drive(out: Path) -> None:
    upstream = shlex.join([sys.executable, str(SERVER)])
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "vetlayer", "proxy", "--dir", str(out), "--stdio", upstream],
    )
    info = types.Implementation(name="default-mode-client", version="4.5")
    with anyio.fail_after(120):
        async with Client(parameters, client_info=info) as client:
            await client.list_tools()
            await client.call_tool("get_ticket_by_id", {"ticket_id": 1})


def test_a_default_mode_session_is_recorded_with_both_identities(tmp_path):
    out = tmp_path / "dir"
    out.mkdir(mode=0o700)
    descriptor = os.open(out / "salt", os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(SALT)
    anyio.run(drive, out)
    [path] = (out / "sessions").glob("*.jsonl")
    events = [json.loads(line) for line in path.read_text().splitlines()]
    requests = [event for event in events if event["kind"] == "request"]
    responses = [event for event in events if event["kind"] == "response"]
    assert requests[0]["method"] == "server/discover"
    assert requests[0]["client"] == {"name": "default-mode-client", "version": "4.5"}
    assert requests[0]["protocol"] == "2026-07-28"
    assert all("client" not in event for event in requests[1:])
    assert responses[0]["server"]["name"] == "bikeshop"
    assert all("server" not in event for event in responses[1:])
    assert not any(event["kind"] == "other" for event in events)
    assert events[-1]["pairing_stopped"] == {"client": None, "server": None}
    reindex(out)
    [row] = table(out / "index.db", "sessions")
    assert (row["client"], row["client_version"], row["protocol"]) == (
        "default-mode-client",
        "4.5",
        "2026-07-28",
    )
