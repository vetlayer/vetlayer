"""The guard through the real command, with the SDK's client and the bike shop behind it.

Four tools of the shop are guarded. Each session runs `vetlayer proxy` as a client would start
it; what the shop holds is read back through the same session, and at the end the shop's process
is gone.

The SDK's client speaks the protocol it picks by itself against this server, the one in which
every result must carry `resultType`. One session runs in its `legacy` mode, which starts with
the `initialize` handshake: a call is held, confirmed and run once there too.
"""

import json
import shlex
import sys
from pathlib import Path

import anyio
import pytest
from guard_proxy_support import GUARDED, HELD_FIRST_LINE, held_token
from mcp import Client, StdioServerParameters
from proxy_support import (
    BIKESHOP,
    WAIT,
    assert_dead,
    kill_pid_file,
    proxy_argv,
    read_line,
    read_pid,
    running_proxy,
)
from test_guard_tool_list import A, B
from test_proxy_stdio import bikeshop_params

from vetlayer.guard import REFUSALS
from vetlayer.proxy.stdio import DIAGNOSTICS

WITH_PID = Path(__file__).resolve().parent / "fixtures" / "proxy" / "with_pid.py"
TEE_STDIN = Path(__file__).resolve().parent / "fixtures" / "proxy" / "tee_stdin.py"
TOOLS = ", ".join(json.dumps(name) for name in sorted(GUARDED))
CONFIG = f"[guard]\ntools = [{TOOLS}]\n"
COMMENT = "zq-comment-7741"
PROBLEM = "zq-problem-2218"
RESULT_TYPE_SINCE = "2026-07-28"  # the first protocol version that requires `resultType`
NEW_TICKET = {
    "customer_name": "Robin Sample",
    "customer_phone": "555-0102",
    "bike_type": "cargo bike",
    "problem": PROBLEM,
    "priority": "low",
    "due_date": "2030-04-01",
    "assignee": "Sam",
}


def shop_command(pid_file: Path) -> str:
    return shlex.join([sys.executable, str(WITH_PID), str(pid_file), str(BIKESHOP)])


def guarded_params(
    directory: Path, pid_file: Path, config: str = CONFIG, command: str | None = None
) -> StdioServerParameters:
    import os

    directory.mkdir(exist_ok=True)
    (directory / "config.toml").write_text(config)
    command = shop_command(pid_file) if command is None else command
    return StdioServerParameters(
        command=sys.executable,
        args=proxy_argv(command, directory)[1:],
        env=dict(os.environ),
    )


class Shop:
    """One client session; `run` calls a tool and keeps what came back under a label."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self.out: dict = {}

    async def run(self, label: str, name: str, arguments: dict) -> tuple[str, bool]:
        result = await self.client.call_tool(name, arguments)
        text = "".join(block.text for block in result.content if block.type == "text")
        self.out[label] = (text, result.is_error)
        return self.out[label]

    async def hold(self, label: str, name: str, arguments: dict) -> str:
        """A first call of a guarded tool; the token of the proposal."""
        text, is_error = await self.run(label, name, arguments)
        assert is_error and text.startswith(HELD_FIRST_LINE + "\n")
        answer = {"jsonrpc": "2.0", "id": 0, "result": {"isError": True}}
        answer["result"]["content"] = [{"type": "text", "text": text}]
        return held_token(json.dumps(answer).encode() + b"\n", 0)

    async def tickets(self, label: str) -> list[dict]:
        text, is_error = await self.run(label, "get_tickets", {})
        assert not is_error
        self.out[label] = json.loads(text)
        return self.out[label]


async def session(params: StdioServerParameters, script, mode: str | None = None) -> dict:
    """One session of the SDK's client: in the mode it picks by itself, or in `mode`."""
    options = {} if mode is None else {"mode": mode}
    with anyio.fail_after(WAIT):
        async with Client(params, **options) as client:
            shop = Shop(client)
            shop.out["protocol"] = client.protocol_version
            listing = await client.list_tools()
            shop.out["tools"] = [t.model_dump(mode="json", by_alias=True) for t in listing.tools]
            await script(shop)
    return shop.out


def run_guarded(
    tmp_path: Path,
    script,
    config: str = CONFIG,
    mode: str | None = None,
    command: str | None = None,
) -> dict:
    """One guarded session through the command; `command` is the upstream when it is not the
    shop itself, and writes its pid to `tmp_path / "shop.pid"` as the shop does."""
    pid_file = tmp_path / "shop.pid"
    params = guarded_params(tmp_path / "d", pid_file, config, command)
    try:
        out = anyio.run(session, params, script, mode)
        assert_dead(read_pid(pid_file, "server.py"))
    finally:
        kill_pid_file(pid_file, "server.py")
    return out


async def reads(shop: Shop, when: str = "") -> None:
    await shop.run("one ticket" + when, "get_ticket_by_id", {"ticket_id": 4})
    await shop.run("no ticket" + when, "get_ticket_by_id", {"ticket_id": 987654})
    await shop.run("customers" + when, "get_customers", {})
    await shop.tickets("tickets" + when)


async def whole_script(shop: Shop) -> None:
    await reads(shop)

    # delete_ticket: the first call changes nothing; the confirmed call runs; the token is spent.
    token = await shop.hold("delete held", "delete_ticket", {"ticket_id": 1})
    await shop.tickets("after delete held")
    confirmed = {"ticket_id": 1, "confirm_token": token}
    await shop.run("delete confirmed", "delete_ticket", confirmed)
    await shop.tickets("after delete confirmed")
    await shop.run("delete again", "delete_ticket", confirmed)
    await shop.tickets("after delete again")

    # post_ticket_comments: once, and a second use adds no second comment.
    comment = {"ticket_id": 2, "comment": COMMENT}
    token = await shop.hold("comment held", "post_ticket_comments", comment)
    await shop.tickets("after comment held")
    await shop.run("comment confirmed", "post_ticket_comments", {**comment, "confirm_token": token})
    await shop.run("comment again", "post_ticket_comments", {**comment, "confirm_token": token})
    await shop.tickets("after comment again")

    # post_tickets and put_ticket_by_id.
    token = await shop.hold("post held", "post_tickets", NEW_TICKET)
    await shop.tickets("after post held")
    await shop.run("post confirmed", "post_tickets", {"confirm_token": token, **NEW_TICKET})
    change = {"ticket_id": 3, **NEW_TICKET, "problem": "Loose handlebars", "status": "open"}
    token = await shop.hold("put held", "put_ticket_by_id", change)
    await shop.tickets("after put held")
    await shop.run("put confirmed", "put_ticket_by_id", {**change, "confirm_token": token})
    await shop.tickets("after writes")

    # Refusals: none of them changes the shop.
    await shop.run("unknown_token", "delete_ticket", {"ticket_id": 2, "confirm_token": "zq-none"})
    token = await shop.hold("held for another tool", "delete_ticket", {"ticket_id": 2})
    other = {"ticket_id": 2, "comment": COMMENT, "confirm_token": token}
    await shop.run("other_tool", "post_ticket_comments", other)
    await shop.run(
        "used after other_tool", "delete_ticket", {"ticket_id": 2, "confirm_token": token}
    )
    token = await shop.hold("held for other arguments", "delete_ticket", {"ticket_id": 2})
    await shop.run("other_arguments", "delete_ticket", {"ticket_id": 4, "confirm_token": token})
    await shop.run(
        "used after other_arguments", "delete_ticket", {"ticket_id": 2, "confirm_token": token}
    )
    await shop.run("lookalike name", "Delete_Ticket", {"ticket_id": 2})
    await shop.run("lookalike token key", "delete_ticket", {"ticket_id": 2, "Confirm_Token": "zq"})
    await shop.tickets("after refusals")
    await reads(shop, " at the end")


async def no_script(shop: Shop) -> None:
    await reads(shop)


@pytest.fixture(scope="module")
def direct():
    return anyio.run(session, bikeshop_params(), no_script)


@pytest.fixture(scope="module")
def guarded(tmp_path_factory):
    return run_guarded(tmp_path_factory.mktemp("guarded"), whole_script)


def by_id(tickets: list[dict]) -> dict[int, dict]:
    return {ticket["id"]: ticket for ticket in tickets}


# Refusals first


@pytest.mark.parametrize(
    ("label", "cause"),
    [
        ("delete again", "used"),
        ("comment again", "used"),
        ("unknown_token", "unknown_token"),
        ("other_tool", "other_tool"),
        ("used after other_tool", "used"),
        ("other_arguments", "other_arguments"),
        ("used after other_arguments", "used"),
        ("lookalike name", "lookalike"),
        ("lookalike token key", "lookalike"),
    ],
)
def test_a_refusal_is_the_fixed_sentence_and_an_error_result(guarded, label, cause):
    assert guarded[label] == (REFUSALS[cause], True)


def test_no_refusal_changes_anything_in_the_shop(guarded):
    assert guarded["after refusals"] == guarded["after writes"]
    assert guarded["after delete again"] == guarded["after delete confirmed"]


def test_the_first_call_of_each_guarded_tool_changes_nothing_in_the_shop(guarded):
    assert guarded["after delete held"] == guarded["tickets"]
    assert guarded["after comment held"] == guarded["after delete confirmed"]
    assert guarded["after post held"] == guarded["after comment again"]
    after_post = by_id(guarded["after put held"])
    assert after_post[3]["problem"] == "Loose handlebars" and after_post[3]["status"] == "done"
    assert after_post[3]["customer_name"] == "Casey Placeholder"


def test_a_cap_refuses_every_call_past_it_through_the_command(tmp_path):
    async def script(shop: Shop) -> None:
        await shop.run("first", "get_ticket_by_id", {"ticket_id": 1})
        await shop.run("second", "get_customers", {})
        await shop.run("read past the cap", "get_ticket_by_id", {"ticket_id": 1})
        await shop.run("write past the cap", "delete_ticket", {"ticket_id": 1})

    out = run_guarded(tmp_path, script, CONFIG + "max_calls = 2\n")
    assert out["first"][1] is False and out["second"][1] is False
    assert out["read past the cap"] == (REFUSALS["cap"], True)
    assert out["write past the cap"] == (REFUSALS["cap"], True)


def test_a_tool_whose_own_parameter_has_the_token_parameters_name_is_never_run(tmp_path):
    """With `ticket_id` as the token parameter, three of the four tools have it themselves."""

    async def script(shop: Shop) -> None:
        await shop.run("delete", "delete_ticket", {"ticket_id": 1})
        await shop.run("comment", "post_ticket_comments", {"ticket_id": 1, "comment": COMMENT})
        await shop.hold("post", "post_tickets", NEW_TICKET)
        await shop.tickets("after")

    out = run_guarded(tmp_path, script, CONFIG + 'token_param = "ticket_id"\n')
    assert out["delete"] == (REFUSALS["token_param_taken"], True)
    assert out["comment"] == (REFUSALS["token_param_taken"], True)
    assert sorted(by_id(out["after"])) == [1, 2, 3, 4]
    assert by_id(out["after"])[1]["comments"] == []
    tools = {tool["name"]: tool for tool in out["tools"]}
    assert "ticket_id" in tools["post_tickets"]["inputSchema"]["properties"]
    assert tools["post_tickets"]["description"] == "Create ticket. " + B
    assert tools["delete_ticket"]["description"] == "Delete ticket."


def raw(message: dict) -> bytes:
    return json.dumps(message, separators=(",", ":")).encode() + b"\n"


def call(name: object, arguments: object, request_id: int) -> dict:
    params = {"name": name, "arguments": arguments}
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params}


RAW_REFUSALS = [
    ("unreadable", {**call("delete_ticket", {}, 0), "params": ["delete_ticket", {"ticket_id": 2}]}),
    ("unreadable", call(["delete_ticket"], {"ticket_id": 2}, 0)),
    ("unreadable", call("delete_ticket", [2], 0)),
    ("lookalike", {**call("delete_ticket", {"ticket_id": 2}, 0), "method": "Tools/Call"}),
    ("lookalike", {**call("delete_ticket", {"ticket_id": 2}, 0), "Method": "ping"}),
    (
        "lookalike",
        {**call("x", {}, 0), "params": {"Name": "delete_ticket", "arguments": {"ticket_id": 2}}},
    ),
    (
        "lookalike",
        {**call("x", {}, 0), "params": {"name": "delete_ticket", "Arguments": {"ticket_id": 2}}},
    ),
]
RAW_DROPPED = [
    b'{"jsonrpc":"2.0","id":50,"id":51,"method":"tools/call",'
    b'"params":{"name":"delete_ticket","arguments":{"ticket_id":2}}}\n',
    raw([call("delete_ticket", {"ticket_id": 2}, 52)]),
    raw({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "delete_ticket"}}),
    b"not json at all\n",
]


def test_lines_the_sdk_client_never_writes_are_refused_or_dropped_through_the_command(tmp_path):
    """A client of its own making, after the handshake every server of the SDK accepts."""
    directory = tmp_path / "d"
    directory.mkdir()
    (directory / "config.toml").write_text(CONFIG)
    pid_file = tmp_path / "shop.pid"

    def ask(proc, message: dict) -> dict:
        proc.stdin.write(raw(message))
        proc.stdin.flush()
        return json.loads(read_line(proc.stdout))

    def ticket_two(proc, request_id: int) -> dict:
        answer = ask(proc, call("get_ticket_by_id", {"ticket_id": 2}, request_id))
        assert answer["id"] == request_id and answer["result"]["isError"] is False
        return json.loads(answer["result"]["content"][0]["text"])

    with running_proxy(shop_command(pid_file), directory, pid_file) as proc:
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}}
        hello["clientInfo"] = {"name": "raw-client", "version": "0"}
        started = ask(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello})
        assert started["id"] == 1 and "result" in started
        proc.stdin.write(raw({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        before = ticket_two(proc, 2)
        for number, (cause, message) in enumerate(RAW_REFUSALS):
            answer = ask(proc, {**message, "id": 10 + number})
            assert answer == {
                "jsonrpc": "2.0",
                "id": 10 + number,
                "result": {
                    "content": [{"type": "text", "text": REFUSALS[cause]}],
                    "isError": True,
                    "resultType": "complete",
                },
            }
        for data in RAW_DROPPED:
            proc.stdin.write(data)
        proc.stdin.flush()
        # The next line of the proxy's output is the answer to the next request: the dropped
        # lines were answered by nobody.
        assert ticket_two(proc, 90) == before
        proc.stdin.close()
        assert proc.wait(timeout=WAIT) == 0
        assert proc.stderr.read().count(DIAGNOSTICS["guard_dropped"].encode()) == 1
    assert_dead(read_pid(pid_file, "server.py"))


# What runs


def test_reads_pass_untouched(direct, guarded):
    for label in ("one ticket", "no ticket", "customers", "tickets"):
        assert guarded[label] == direct[label], label
    assert direct["no ticket"][1] is True and direct["one ticket"][1] is False
    assert len(direct["tickets"]) == 4


def test_the_tool_list_has_the_token_parameter_and_the_sentence_on_the_four_tools_only(
    direct, guarded
):
    assert [tool["name"] for tool in guarded["tools"]] == [tool["name"] for tool in direct["tools"]]
    changed = []
    for got, given in zip(guarded["tools"], direct["tools"], strict=True):
        if given["name"] not in GUARDED:
            assert got == given
            continue
        changed.append(given["name"])
        expected = json.loads(json.dumps(given))
        expected["inputSchema"]["properties"]["confirm_token"] = {
            "type": "string",
            "description": A,
        }
        expected["description"] = given["description"] + " " + B
        assert got == expected
        assert list(got["inputSchema"]["properties"])[-1] == "confirm_token"
        assert got["inputSchema"].get("required") == given["inputSchema"].get("required")
    assert sorted(changed) == sorted(GUARDED)


def test_a_confirmed_call_runs_once(guarded):
    assert guarded["delete confirmed"] == (json.dumps({"deleted": 1}), False)
    assert sorted(by_id(guarded["after delete confirmed"])) == [2, 3, 4]
    confirmed, is_error = guarded["comment confirmed"]
    assert not is_error and json.loads(confirmed)["comments"] == ["Tube ordered.", COMMENT]
    assert by_id(guarded["after comment again"])[2]["comments"] == ["Tube ordered.", COMMENT]
    posted, is_error = guarded["post confirmed"]
    assert not is_error and json.loads(posted) == {
        "id": 5,
        **NEW_TICKET,
        "status": "open",
        "comments": [],
    }
    final = by_id(guarded["after writes"])
    assert sorted(final) == [2, 3, 4, 5]
    assert [ticket["problem"] for ticket in final.values()].count(PROBLEM) == 1
    assert final[3]["customer_name"] == "Robin Sample" and final[3]["status"] == "open"
    assert "confirm_token" not in guarded["post confirmed"][0]


def test_reads_still_pass_at_the_end_of_the_session(direct, guarded):
    for label in ("one ticket", "no ticket", "customers"):
        assert guarded[label + " at the end"] == direct[label], label
    assert guarded["tickets at the end"] == guarded["after writes"]


def test_the_shop_receives_one_guarded_call_the_confirmed_one_without_its_token(tmp_path):
    """A copy in front of the shop writes down every byte the shop is sent."""
    received = tmp_path / "received.log"
    command = shlex.join(
        [sys.executable, str(TEE_STDIN), str(tmp_path / "shop.pid"), str(received), str(BIKESHOP)]
    )
    tokens: list[str] = []

    async def script(shop: Shop) -> None:
        tokens.append(await shop.hold("held", "delete_ticket", {"ticket_id": 1}))
        confirmed = {"ticket_id": 1, "confirm_token": tokens[0]}
        await shop.run("confirmed", "delete_ticket", confirmed)
        await shop.run("again", "delete_ticket", confirmed)
        await shop.run("unknown", "delete_ticket", {"ticket_id": 2, "confirm_token": "zq-none"})
        tokens.append(await shop.hold("held again", "delete_ticket", {"ticket_id": 2}))
        changed = {"ticket_id": 3, "confirm_token": tokens[1]}
        await shop.run("other arguments", "delete_ticket", changed)
        await shop.run("lookalike", "Delete_Ticket", {"ticket_id": 2})
        await shop.tickets("after")

    out = run_guarded(tmp_path, script, command=command)
    assert out["confirmed"] == (json.dumps({"deleted": 1}), False)
    assert out["again"] == (REFUSALS["used"], True)
    assert sorted(by_id(out["after"])) == [2, 3, 4]
    log = received.read_bytes()
    messages = [json.loads(text) for text in log.splitlines()]
    calls = [message["params"] for message in messages if message.get("method") == "tools/call"]
    assert [params["name"] for params in calls] == ["delete_ticket", "get_tickets"]
    assert calls[0]["arguments"] == {"ticket_id": 1}
    assert len(tokens) == 2 and all(token.encode() not in log for token in tokens)
    assert b"confirm_token" not in log and b"zq-none" not in log and b"Delete_Ticket" not in log


# The two protocols


def test_the_client_picked_the_protocol_that_requires_result_type(direct, guarded):
    assert type(guarded["protocol"]) is str and guarded["protocol"] >= RESULT_TYPE_SINCE
    assert direct["protocol"] == guarded["protocol"]


def test_under_the_handshake_protocol_a_call_is_held_confirmed_and_run_once_too(tmp_path):
    async def script(shop: Shop) -> None:
        await shop.tickets("before")
        token = await shop.hold("held", "delete_ticket", {"ticket_id": 1})
        await shop.tickets("after held")
        confirmed = {"ticket_id": 1, "confirm_token": token}
        await shop.run("confirmed", "delete_ticket", confirmed)
        await shop.tickets("after confirmed")
        await shop.run("again", "delete_ticket", confirmed)
        await shop.tickets("after again")

    out = run_guarded(tmp_path, script, mode="legacy")
    assert type(out["protocol"]) is str and out["protocol"] < RESULT_TYPE_SINCE
    assert out["after held"] == out["before"] and sorted(by_id(out["before"])) == [1, 2, 3, 4]
    assert out["confirmed"] == (json.dumps({"deleted": 1}), False)
    assert sorted(by_id(out["after confirmed"])) == [2, 3, 4]
    assert out["again"] == (REFUSALS["used"], True)
    assert out["after again"] == out["after confirmed"]
    tools = {tool["name"]: tool for tool in out["tools"]}
    assert tools["delete_ticket"]["description"] == "Delete ticket. " + B
    assert list(tools["delete_ticket"]["inputSchema"]["properties"])[-1] == "confirm_token"
