"""The README section on scanning many servers states what `vetlayer scan` does and enforces."""

import json
import re
from pathlib import Path

from test_cli import invoke

from vetlayer import scan
from vetlayer.cli import STATUSES

ROOT = Path(__file__).resolve().parent.parent
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def section() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"^## Scanning many servers\n(.*?)(?=^## |^Status:|\Z)", text, re.M | re.S)
    assert match, "README.md has no '## Scanning many servers' section"
    return match.group(1)


def test_the_section_sits_between_the_reports_and_the_status_line():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    order = [
        text.index(m) for m in ("## Three real reports", "## Scanning many servers", "Status:")
    ]
    assert order == sorted(order)


def test_it_lists_exactly_the_columns_of_the_csv_header():
    [line] = [x for x in section().splitlines() if x.startswith("The columns of `summary.csv`")]
    assert tuple(re.findall(r"`([a-z0-9_]+)`", line.split(":", 1)[1])) == scan.CSV_COLUMNS


def test_it_names_every_status_one_per_line():
    lines = section().splitlines()
    for status in STATUSES:
        assert [x for x in lines if x.startswith(f"- `{status}`")], status


def test_it_states_the_limits_the_module_enforces():
    text = " ".join(section().split())
    assert f"{NUMBER_WORDS[scan.CONCURRENCY]} servers at a time" in text
    assert f"gives each attempt {scan.TIMEOUT_S:g} seconds" in text
    assert f"closing the session can add up to {_close_grace()} more" in text
    assert scan.MAX_RETRIES == 1
    assert (
        f"a server that cannot be connected to is tried once more after a "
        f"{scan.RETRY_PAUSE_S:g} second pause"
    ) in text.lower()
    assert "a server that does not answer in time is not tried again" in text.lower()
    assert "vetlayer-scan/<version>" in text


def test_it_gives_the_command_and_points_to_the_starting_list():
    text = section()
    assert "vetlayer scan --servers servers.yaml --out scan-out" in text
    assert "`servers.yaml`" in text
    assert "vetlayer scan --servers servers.yaml --out scan-out --save-tool-lists" in text
    for name in ("report.json", "tools-list.json", "summary.csv"):
        assert re.search(rf"`[^`]*{re.escape(name)}`", text), name


def _close_grace() -> str:
    from mcp.client import streamable_http

    return f"{streamable_http._TERMINATION_GRACE_SECONDS:g}"


def test_it_states_the_size_limits_the_code_enforces():
    from vetlayer import surface

    text = " ".join(section().split())
    assert f"at most {surface.MAX_TOOLS} tools" in text
    assert f"{surface.MAX_READ_BYTES // 2**20} MiB in all" in text
    assert surface.MAX_READ_BYTES % 2**20 == 0


def test_it_says_what_a_scan_sends_and_stores():
    text = " ".join(section().split())
    assert (
        "A scan opens an MCP session with each server, reads its tool list and closes the "
        "session, the same requests `vetlayer lint --url` makes. It calls no tool."
    ) in text
    assert (
        "Without `--save-tool-lists` it stores the server's name and version, its tool names, "
        "each tool's description and parameters (name, type, description and enum values, cut "
        "to fixed limits), the three annotation hints and the findings; no raw schemas. "
        "With it, each answering server's tool list is also saved as served, with descriptions, "
        "schemas and annotations."
    ) in text


def test_what_it_says_is_stored_is_all_a_scan_stores(tmp_path):
    from functools import partial

    import anyio
    from url_servers import stub_server

    description, schema_text = "descriptionmark-4471", "schemamark-4472"
    parameter_text = "parametermark-4473"
    tool = {
        "name": "delete_thing",
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": {
                "thing_id": {
                    "type": "string",
                    "description": parameter_text,
                    "default": schema_text,
                }
            },
        },
    }
    with stub_server("tools") as stub:
        stub.tools = [tool]
        entry = scan.Entry(1, "Bike shop", f"{stub.origin}/mcp")
        anyio.run(partial(scan.scan_servers, [entry], tmp_path, environ={}, pause_s=0))
    report_file = next(tmp_path.rglob("report.json"))
    others = [p for p in tmp_path.rglob("*") if p.is_file() and p != report_file]
    stored = " ".join(p.read_text() for p in others)
    assert description not in stored and parameter_text not in stored
    assert schema_text not in stored + report_file.read_text()
    report = json.loads(report_file.read_text())
    held = report["tools"][0]
    assert held["description"] == description
    assert held["parameters"][0]["description"] == parameter_text
    assert (report["server"], report["server_version"]) == ("stub", "1")
    assert [t["name"] for t in report["tools"]] == ["delete_thing"]


def test_what_it_says_the_flag_saves_is_what_the_flag_saves(tmp_path):
    from functools import partial

    import anyio
    from url_servers import stub_server

    description = "descriptionmark-4481"
    tool = {
        "name": "delete_thing",
        "description": description,
        "inputSchema": {"type": "object"},
        "annotations": {"destructiveHint": True},
    }
    with stub_server("tools") as stub:
        stub.tools = [tool]
        entry = scan.Entry(1, "Bike shop", f"{stub.origin}/mcp")
        anyio.run(
            partial(
                scan.scan_servers, [entry], tmp_path, environ={}, pause_s=0, save_tool_lists=True
            )
        )
    saved = json.loads(next(tmp_path.rglob("tools-list.json")).read_text())
    assert saved["server_name"] == "stub"
    assert saved["tools"][0]["description"] == description
    assert saved["tools"][0]["annotations"] == {"destructiveHint": True}
    assert "inputSchema" in saved["tools"][0]


def test_it_describes_the_saved_tool_lists():
    text = " ".join(section().split())
    assert (
        "`<host>/tools-list.json`, only with `--save-tool-lists`: the server's name, version and "
        "tool list as served, with descriptions, schemas and annotations, in the shape "
        "`vetlayer lint --file` reads. Nothing from the request is in it."
    ) in text


def test_it_says_what_the_write_findings_carry_and_names_no_indicators_file():
    text = " ".join(section().split())
    assert "write_indicators" not in text
    assert (
        "Each R9 and R11 finding in `report.json` carries, as its first evidence item, "
        "what marked the tool as a write."
    ) in text


def test_it_says_where_a_report_goes_and_how_to_find_it():
    text = " ".join(section().split())
    assert "`<host>/report.json` for each server whose status is `ok`" in text
    assert (
        "The directory is named after the host, with the port, and with the path when two "
        "entries share a host; the `directory` column of `summary.csv` gives it."
    ) in text
    assert (
        "`summary.csv`, with one row per server, with a `message` for every status other than `ok`."
    ) in text


STATUS_MEANINGS = {
    "ok": "the tool list was read and the report written.",
    "auth_required": "the server answered HTTP 401 or 403.",
    "unreachable": "no connection, or no answer in time.",
    "compressed": (
        "the server sent a compressed reply although the request asked for none; "
        "vetlayer reads uncompressed replies only."
    ),
    "error": (
        "anything else, for example another HTTP status, a redirect to a different address, "
        "or a reply that is not a valid tool list."
    ),
}


def test_it_defines_each_status_the_way_the_scan_assigns_it():
    assert tuple(STATUS_MEANINGS) == STATUSES
    text = " ".join(section().split())
    for status, meaning in STATUS_MEANINGS.items():
        assert f"- `{status}`: {meaning}" in text


def test_its_example_file_loads_and_uses_invented_hosts(tmp_path):
    [block] = re.findall(r"```yaml\n(.*?)```", section(), re.S)
    path = tmp_path / "servers.yaml"
    path.write_text(block, encoding="utf-8")
    entries = scan.load_servers(path)
    assert any(entry.header_env for entry in entries)
    assert any(entry.header_env is None for entry in entries)
    assert all(entry.url.split("/")[2].endswith(".example") for entry in entries)


def test_the_help_mentions_the_options():
    result = invoke("scan", "--help")
    for option in ("--servers", "--out", "--save-tool-lists"):
        assert option in result.stdout


def test_it_says_why_the_file_never_holds_a_key():
    text = " ".join(section().split())
    assert (
        "The file never holds a key: the format has no place for one, and a URL with userinfo "
        "or a query is refused."
    ) in text


def test_it_says_what_happens_when_a_reply_repeats_the_key():
    text = " ".join(section().split())
    assert (
        "If a server's reply repeats the key sent to it, or any 12 characters in a row of it, "
        "nothing is written for that server and its row is `error`."
    ) in text
