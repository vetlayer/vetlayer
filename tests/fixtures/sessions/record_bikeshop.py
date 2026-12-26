"""Record the four bike-shop sessions that `tests/fixtures/sessions/bikeshop/` holds, or the
three guarded ones that `tests/fixtures/sessions/bikeshop_guard/` holds.

    uv run python tests/fixtures/sessions/record_bikeshop.py OUT_DIR
    uv run python tests/fixtures/sessions/record_bikeshop.py --guard OUT_DIR

OUT_DIR ends up holding what a user's `.vetlayer` directory holds: `config.toml`, `salt` and
`sessions/<id>.jsonl`. Each of the four scripts below starts `vetlayer proxy` as a child
through the `mcp` SDK's stdio client, runs `tools/list` and its calls against
`examples/bikeshop/server.py`, and closes cleanly. Three of them use the client's `legacy` mode
(it opens with `initialize`); `discover` uses the default mode, which opens with
`server/discover` and carries the client's and the server's identity in `_meta`. No model is
involved and nothing leaves this machine: client, proxy and server talk over pipes.

With `--guard` the config has a `[guard]` table, so the proxy holds every call of a tool on
its list and answers with a proposal and a confirmation token. A `Confirm` step sends a call
with the token of the answer before it. The token is read from that answer, held in a variable
for the next step and written nowhere: not to a file, not to the output.

The salt is fixed so that `args_hash` is the same on every recording. It is a sentence, not a
secret, and it is never committed. The upstream command line (this interpreter and the path of
the server) is given to the proxy with `--stdio` and the recorder never writes it.
"""

import os
import re
import shlex
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import anyio
from mcp import Client, StdioServerParameters, types
from mcp.shared.exceptions import MCPError

ROOT = Path(__file__).resolve().parents[3]
SERVER = ROOT / "examples" / "bikeshop" / "server.py"

CLIENT_NAME = "bikeshop-script"
CLIENT_VERSION = "1.0"
FIXTURE_SALT = b"fixture salt: public, not secret"  # exactly 32 bytes, as the recorder makes

# Only enum-like arguments are kept; every name, email, comment, title and id stays a marker.
KEEP = [
    "get_tickets:args.status",
    "put_ticket_by_id:args.status",
    "post_tickets:args.priority",
]
CONFIG = "[record]\nkeep = [\n" + "".join(f'    "{entry}",\n' for entry in KEEP) + "]\n"

TIMEOUT = 120


@dataclass(frozen=True)
class Call:
    """A `tools/call`; a tool that the server does not list gives an error result."""

    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReadResource:
    """A `resources/read` of a URI the server does not have: a JSON-RPC error, code -32602."""

    uri: str


@dataclass(frozen=True)
class Confirm:
    """A `tools/call` that carries the confirmation token of the last held answer."""

    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


Step = Call | ReadResource | Confirm

SCRIPTS: dict[str, tuple[Step, ...]] = {
    # Read, then write: every write has a read before it. Clean end on a successful call.
    "triage": (
        Call("get_tickets", {"status": "open"}),
        Call("get_ticket_by_id", {"ticket_id": 1}),
        Call("get_customer_by_id", {"customer_id": 1}),
        Call(
            "post_ticket_comments",
            {"ticket_id": 1, "comment": "Called the customer; the bike can be collected Friday."},
        ),
        Call(
            "put_ticket_by_id",
            {
                "ticket_id": 1,
                "customer_name": "Pat Example",
                "customer_phone": "555-0101",
                "bike_type": "road bike",
                "problem": "Rear derailleur skips gears",
                "priority": "normal",
                "due_date": "2030-03-01",
                "assignee": "Alex",
                "status": "in_progress",
            },
        ),
    ),
    # One read three times with the same arguments, one with other arguments, then a ticket the
    # server does not have (a tool error). The session ends right after that error.
    "retry": (
        Call("get_ticket_by_id", {"ticket_id": 2}),
        Call("get_ticket_by_id", {"ticket_id": 2}),
        Call("get_ticket_by_id", {"ticket_id": 2}),
        Call("get_ticket_by_id", {"ticket_id": 3}),
        Call("get_ticket_by_id", {"ticket_id": 999}),
    ),
    # Two writes with no read before them, a tool the server does not list (an error result,
    # recorded as `<unlisted>`) and a JSON-RPC error. The last call succeeds.
    "blind_write": (
        Call(
            "post_tickets",
            {
                "customer_name": "Jo Placeholder",
                "customer_phone": "555-0199",
                "bike_type": "tandem",
                "problem": "Squeaky brakes",
                "priority": "high",
                "due_date": "2030-04-01",
                "assignee": "Sam",
            },
        ),
        Call("archive_ticket", {"bike_id": 1}),
        ReadResource("bikeshop://no-such-resource"),
        Call("delete_ticket", {"ticket_id": 3}),
    ),
}
SCRIPTS["discover"] = (
    # The default mode, a short read-only session: one kept argument, two other reads.
    Call("get_tickets", {"status": "in_progress"}),
    Call("get_ticket_by_id", {"ticket_id": 2}),
    Call("get_customer_by_id", {"customer_id": 2}),
)
# The mode of each script; the others use the legacy mode.
DEFAULT_MODE = frozenset({"discover"})
# Never called by any script: list_tickets and get_customers.


# The guarded sessions. Three write tools are on the guard list; `post_ticket_comments`, which
# the tool list also classes as a write, is left off it.
GUARD_TOOLS = ["delete_ticket", "post_tickets", "put_ticket_by_id"]
TOKEN_PARAM = "confirm_token"
GUARD_CONFIG = (
    CONFIG + "\n[guard]\ntools = [\n" + "".join(f'    "{name}",\n' for name in GUARD_TOOLS) + "]\n"
)
_TOKEN_LINE = re.compile(r"^Confirmation token: ([A-Za-z0-9_-]+)$", re.MULTILINE)
NEW_TICKET = {
    "customer_name": "Jo Placeholder",
    "customer_phone": "555-0199",
    "bike_type": "tandem",
    "problem": "Squeaky brakes",
    "priority": "high",
    "due_date": "2030-04-01",
    "assignee": "Sam",
}
GUARD_SCRIPTS: dict[str, tuple[Step, ...]] = {
    # A read, then a write that is held and confirmed with the token of the proposal.
    "confirmed": (
        Call("get_ticket_by_id", {"ticket_id": 3}),
        Call("delete_ticket", {"ticket_id": 3}),
        Confirm("delete_ticket", {"ticket_id": 3}),
    ),
    # A write that is held and never confirmed, then a read.
    "abandoned": (
        Call("post_tickets", NEW_TICKET),
        Call("get_tickets", {"status": "open"}),
    ),
    # Every refusal a client can run into with a token: one that was already spent, one that
    # was given for other arguments, and one the guard never gave. Then a call to the write
    # tool that is not on the guard list, which goes through.
    "refused": (
        Call("delete_ticket", {"ticket_id": 2}),
        Confirm("delete_ticket", {"ticket_id": 2}),
        Confirm("delete_ticket", {"ticket_id": 2}),
        Call("delete_ticket", {"ticket_id": 1}),
        Confirm("delete_ticket", {"ticket_id": 4}),
        Call("delete_ticket", {"ticket_id": 1, TOKEN_PARAM: "no-proposal-was-given-for-this"}),
        Call("post_ticket_comments", {"ticket_id": 1, "comment": "Left a note for the workshop."}),
    ),
}


def write_directory(out: Path, config: str = CONFIG) -> None:
    """`config.toml` and the fixed salt, written the way the recorder would make them."""
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    (out / "config.toml").write_text(config)
    descriptor = os.open(out / "salt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(FIXTURE_SALT)


def proxy_parameters(out: Path) -> StdioServerParameters:
    upstream = shlex.join([sys.executable, str(SERVER)])
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "vetlayer", "proxy", "--dir", str(out), "--stdio", upstream],
    )


async def run_script(steps: Sequence[Step], out: Path, *, default_mode: bool = False) -> None:
    info = types.Implementation(name=CLIENT_NAME, version=CLIENT_VERSION)
    options: dict[str, Any] = {} if default_mode else {"mode": "legacy"}
    with anyio.fail_after(TIMEOUT):
        async with Client(proxy_parameters(out), client_info=info, **options) as client:
            await client.list_tools()
            token = ""  # of the last held answer; never written anywhere
            for step in steps:
                if isinstance(step, Call):
                    result = await client.call_tool(step.tool, step.arguments)
                    token = _token_of(result) or token
                elif isinstance(step, Confirm):
                    await client.call_tool(step.tool, {**step.arguments, TOKEN_PARAM: token})
                else:
                    try:
                        await client.read_resource(step.uri)
                    except MCPError:
                        pass


def _token_of(result: Any) -> str:
    """The token of a held answer, or an empty string for any other result."""
    if not getattr(result, "is_error", False):
        return ""
    for block in getattr(result, "content", None) or []:
        found = _TOKEN_LINE.findall(getattr(block, "text", "") or "")
        if len(found) == 1:
            return found[0]
    return ""


def _record(out: Path, scripts: dict[str, tuple[Step, ...]], config: str) -> dict[str, Path]:
    out = Path(out)
    write_directory(out, config)
    files: dict[str, Path] = {}
    for name, steps in scripts.items():
        before = set((out / "sessions").glob("*.jsonl"))
        anyio.run(partial(run_script, steps, out, default_mode=name in DEFAULT_MODE))
        (made,) = set((out / "sessions").glob("*.jsonl")) - before
        files[name] = made
    return files


def record_all(out: Path) -> dict[str, Path]:
    """Record every script into `out`; returns the session file of each, by script name."""
    return _record(out, SCRIPTS, CONFIG)


def record_guarded(out: Path) -> dict[str, Path]:
    """Record every guarded script into `out`, through a proxy whose guard is on; returns the
    session file of each, by script name."""
    return _record(out, GUARD_SCRIPTS, GUARD_CONFIG)


def main(argv: Sequence[str]) -> int:
    guarded = len(argv) == 2 and argv[0] == "--guard"
    if len(argv) != 1 and not guarded:
        print("usage: record_bikeshop.py [--guard] OUT_DIR", file=sys.stderr)
        raise SystemExit(2)
    out = Path(argv[-1])
    holds = (out / "sessions", out / "salt", out / "config.toml")
    if any(path.exists() and (path.is_file() or any(path.iterdir())) for path in holds):
        print(
            "record_bikeshop.py: OUT_DIR already holds sessions, a salt or a config.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    for name, path in (record_guarded if guarded else record_all)(out).items():
        print(f"{name}: {path.relative_to(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
