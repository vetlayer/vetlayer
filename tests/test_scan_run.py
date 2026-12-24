"""`scan_servers`: what it writes, what it sends, how it retries and what it never leaks.

Every server is on 127.0.0.1 or replaced by a function; nothing here leaves the machine.
"""

import csv
import gzip
import json
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import anyio
import pytest
from url_servers import (
    BAD_HEADER_LINE,
    GENEROUS_TIMEOUT_S,
    NOT_HTTP,
    REFLECTED,
    BikeshopServer,
    closed_port,
    raw_reply_server,
    stub_server,
)

from vetlayer import __version__
from vetlayer import scan as scan_module
from vetlayer.scan import (
    CONCURRENCY,
    CSV_COLUMNS,
    MAX_RETRIES,
    Entry,
    ScanOutputError,
    cell,
    scan_servers,
)
from vetlayer.surface import Surface, SurfaceError, Tool

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

CLOCK = lambda: datetime(2026, 12, 23, 18, 4, 5, tzinfo=UTC)  # noqa: E731
PINNED = "2026-12-23T18:04:05Z"
TOKEN_MARK = "valuemark-5513"
AGENT = f"vetlayer-scan/{__version__} (+https://vetlayer.dev)"
HEADER = [
    "server", "url", "status", "tools", "critical", "warning", "info", "worst_rule",
    "linted_at", "tools_with_hints", "r9_annotation", "r9_words", "r11_annotation",
    "r11_words", "directory", "message",
]  # fmt: skip


def go(entries, out, **kwargs):
    defaults = {"environ": {}, "timeout_s": GENEROUS_TIMEOUT_S, "pause_s": 0, "clock": CLOCK}
    return anyio.run(partial(scan_servers, entries, Path(out), **(defaults | kwargs)))


def entries_for(*urls, header_env=None):
    return [Entry(n, f"Server {n}", url, header_env) for n, url in enumerate(urls, start=1)]


def rows(out):
    with open(Path(out) / "summary.csv", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def tree_text(out) -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(Path(out).rglob("*"))
        if path.is_file()
    )


def tool_dict(name, description="", annotations=None, **properties):
    wire = {"name": name, "description": description, "inputSchema": {"type": "object"}}
    if properties:
        wire["inputSchema"]["properties"] = {key: {"type": "string"} for key in properties}
    if annotations is not None:
        wire["annotations"] = annotations
    return wire


WRITE_TOOLS = [
    tool_dict("update_note"),
    tool_dict("update_note", annotations={"destructiveHint": True}, confirm_token=1),
    tool_dict("delete_ticket"),
    tool_dict("ticket_cleanup", "Deletes the ticket."),
    tool_dict("create_booking", confirm_token=1),
    tool_dict("list_orders", annotations={"readOnlyHint": True}),
    tool_dict("cancel_order", annotations={"destructiveHint": True}),
    tool_dict("get_thing", annotations={"readOnlyHint": False}),
    tool_dict("get_other", annotations={"title": "Other"}),
]


@pytest.fixture(scope="module")
def shops():
    servers = [BikeshopServer().start(), BikeshopServer().start()]
    yield servers
    for server in servers:
        server.stop()


def fake_read_url(monkeypatch, behaviour):
    """Replace the network step: `behaviour(url, calls)` returns a Surface or raises."""
    calls: list[tuple[str, list[tuple[str, str]]]] = []

    async def fake(url, *, headers=(), timeout_s=30.0):
        calls.append((url, list(headers)))
        return await behaviour(url, len(calls))

    monkeypatch.setattr(scan_module, "read_url", fake)
    return calls


def one_tool_surface():
    return Surface(tools=[Tool(name="list_things", inputSchema={"type": "object"})])


# --- secrets: the value of header_env never leaves the process ----------------------------------


@pytest.mark.parametrize("mode", ["401", "403", "500", "html", "bad-json", "rpc-error", "redirect"])
def test_a_header_value_is_never_written_when_a_server_fails(mode, tmp_path):
    with stub_server(mode) as stub:
        go(
            entries_for(f"{stub.origin}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": TOKEN_MARK},
        )
        assert stub.requests, "the server was never asked"
        sent = [dict(headers) for _, _, headers in stub.requests]
        assert all(h.get("Authorization") == f"Bearer {TOKEN_MARK}" for h in sent)
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert REFLECTED not in tree_text(tmp_path)
    assert len(rows(tmp_path)) == 1


def test_a_header_value_is_never_written_when_a_server_is_unreachable(tmp_path):
    with closed_port() as port:
        go(
            entries_for(f"http://127.0.0.1:{port}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": TOKEN_MARK},
        )
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert rows(tmp_path)[0]["status"] == "unreachable"


def test_a_header_value_is_never_written_when_a_server_answers(shops, tmp_path):
    go(
        entries_for(shops[0].url, header_env="TOKEN_VAR"),
        tmp_path,
        environ={"TOKEN_VAR": TOKEN_MARK},
    )
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert rows(tmp_path)[0]["status"] == "ok"


UNSENDABLE_MESSAGE = (
    "The value of this entry's header_env variable cannot be sent as an HTTP header."
)


@pytest.mark.parametrize(
    "value",
    [
        f"{TOKEN_MARK}\nX-Other: 1",
        f"{TOKEN_MARK}\r\nX-Other: 1",
        f"{TOKEN_MARK}\x00",
        f"{TOKEN_MARK}\x7f",
        f"{TOKEN_MARK}\tinner",
        f"{TOKEN_MARK}\x1b[2K",
        f"{TOKEN_MARK} \u00e9",
        f"caf\u00e9{TOKEN_MARK}",
        f"{TOKEN_MARK}\u4e2d",
        f"to\x85{TOKEN_MARK}",
        f"to\x9b{TOKEN_MARK}",
        f"{TOKEN_MARK}\u2028x",
        f"{TOKEN_MARK}\u202ex",
        f"{TOKEN_MARK}\u200bx",
    ],
)
def test_a_header_value_that_cannot_be_sent_makes_no_request_and_is_not_echoed(value, tmp_path):
    with stub_server("401") as stub:
        go(
            entries_for(f"{stub.origin}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": value},
        )
        assert stub.requests == []
    assert TOKEN_MARK not in tree_text(tmp_path)
    [row] = rows(tmp_path)
    assert row["status"] == "error"
    assert row["message"] == UNSENDABLE_MESSAGE


@pytest.mark.parametrize(
    "value",
    [
        f"{TOKEN_MARK}\n",
        f"{TOKEN_MARK} ",
        f"  {TOKEN_MARK}",
        f"\t{TOKEN_MARK}\r\n",
        f" {TOKEN_MARK}\n\n",
    ],
)
def test_whitespace_around_a_header_value_is_stripped_before_it_is_sent(value, tmp_path):
    with stub_server("401") as stub:
        go(
            entries_for(f"{stub.origin}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": value},
        )
        sent = [dict(headers).get("Authorization") for _, _, headers in stub.requests]
    assert sent and set(sent) == {f"Bearer {TOKEN_MARK}"}
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert rows(tmp_path)[0]["message"] == REFUSED_KEY_MESSAGE


@pytest.mark.parametrize("value", [f"{TOKEN_MARK} inner", f"{TOKEN_MARK}=a b=c"])
def test_a_header_value_with_an_inner_space_or_an_equals_sign_is_sent_as_written(value, tmp_path):
    with stub_server("401") as stub:
        go(
            entries_for(f"{stub.origin}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": value},
        )
        sent = [dict(headers).get("Authorization") for _, _, headers in stub.requests]
    assert sent and set(sent) == {f"Bearer {value}"}
    assert rows(tmp_path)[0]["message"] == REFUSED_KEY_MESSAGE


@pytest.mark.parametrize("value", ["", " ", "\n", " \t\r\n "])
def test_a_header_value_that_is_empty_after_stripping_counts_as_unset(value, tmp_path):
    with stub_server("401") as stub:
        go(
            entries_for(f"{stub.origin}/mcp", header_env="TOKEN_VAR"),
            tmp_path,
            environ={"TOKEN_VAR": value},
        )
        sent = [dict(headers) for _, _, headers in stub.requests]
    assert sent and all("Authorization" not in headers for headers in sent)
    assert rows(tmp_path)[0]["message"] == NO_HEADER_MESSAGE


def test_the_exception_text_of_an_unexpected_failure_is_not_recorded(monkeypatch, tmp_path):
    def boom(surface):
        raise RuntimeError(f"details {TOKEN_MARK}")

    monkeypatch.setattr(scan_module, "_lint_surface", boom)
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_things")]
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    row = rows(tmp_path)[0]
    assert row["status"] == "error"
    assert row["message"] == "Unexpected failure while linting this server."
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_an_unexpected_failure_does_not_stop_the_scan(monkeypatch, tmp_path):
    async def behaviour(url, call):
        if "bad" in url:
            raise ValueError(TOKEN_MARK)
        return one_tool_surface()

    fake_read_url(monkeypatch, behaviour)
    results = go(
        entries_for(
            "https://good1.example/mcp", "https://bad.example/mcp", "https://good2.example/mcp"
        ),
        tmp_path,
    )
    assert sorted(r.status for r in results) == ["error", "ok", "ok"]
    assert TOKEN_MARK not in tree_text(tmp_path)
    assert {r["status"] for r in rows(tmp_path)} == {"ok", "error"}


# --- the header the request carries ----------------------------------------


def request_headers(app_requests):
    return [{k.lower(): v for k, v in headers} for headers in app_requests]


def test_every_request_of_a_scan_carries_the_user_agent(shops, tmp_path):
    shops[0].app.requests.clear()
    go(entries_for(shops[0].url), tmp_path)
    seen = request_headers(shops[0].app.requests)
    assert len(seen) >= 2
    assert [h.get("user-agent") for h in seen] == [AGENT] * len(seen)


def test_the_user_agent_is_sent_to_a_failing_server_too(tmp_path):
    with stub_server("401") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        agents = [dict(h).get("User-Agent") for _, _, h in stub.requests]
    assert agents and set(agents) == {AGENT}


def test_authorization_goes_only_to_the_entry_that_names_a_set_variable(shops, tmp_path):
    first, second = shops
    first.app.requests.clear()
    second.app.requests.clear()
    entries = [
        Entry(1, "named", first.url, "TOKEN_VAR"),
        Entry(2, "plain", second.url, None),
        Entry(3, "unset", f"{second.url}?c=1", "NOT_SET_VAR"),
        Entry(4, "empty", f"{second.url}?d=1", "EMPTY_VAR"),
    ]
    results = go(entries, tmp_path, environ={"TOKEN_VAR": TOKEN_MARK, "EMPTY_VAR": ""})
    assert [r.status for r in sorted(results, key=lambda r: r.entry.index)] == ["ok"] * 4
    sent_first = request_headers(first.app.requests)
    assert sent_first
    assert all(h.get("authorization") == f"Bearer {TOKEN_MARK}" for h in sent_first)
    sent_second = request_headers(second.app.requests)
    assert len(sent_second) >= 6
    assert all("authorization" not in h for h in sent_second)


# --- what is written ------------------------------------------------------------------------------


def test_report_json_is_a_plain_lint_report_of_the_server(shops, tmp_path):
    from test_cli import invoke

    go(entries_for(shops[0].url), tmp_path)
    [directory] = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert directory.name == f"127.0.0.1_{shops[0].port}"
    lint = invoke("lint", "--url", shops[0].url, "--format", "json")
    assert lint.exit_code == 1
    assert (directory / "report.json").read_bytes() == lint.stdout.encode()


def test_a_later_scan_overwrites_the_report(shops, tmp_path):
    go(entries_for(shops[0].url), tmp_path)
    path = tmp_path / f"127.0.0.1_{shops[0].port}" / "report.json"
    good = path.read_bytes()
    path.write_text("stale")
    (tmp_path / "summary.csv").unlink()
    go(entries_for(shops[0].url), tmp_path)
    assert path.read_bytes() == good


def test_only_an_ok_server_gets_a_directory(tmp_path):
    with stub_server("401") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_the_out_directory_is_made_with_its_parents(shops, tmp_path):
    out = tmp_path / "a" / "b" / "c"
    go(entries_for(shops[0].url), out)
    assert (out / "summary.csv").is_file()


def test_each_write_finding_in_the_report_carries_what_marked_the_tool(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = WRITE_TOOLS
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        directory = tmp_path / f"127.0.0.1_{stub.port}"
    report = json.loads((directory / "report.json").read_text())
    expected = [
        ("R9", "cancel_order", "annotations", None),
        ("R9", "delete_ticket", "name", "delete"),
        ("R9", "ticket_cleanup", "description", "delete"),
        ("R9", "update_note", "name", "update"),
        ("R11", "cancel_order", "annotations", None),
        ("R11", "create_booking", "name", "create"),
        ("R11", "delete_ticket", "name", "delete"),
        ("R11", "ticket_cleanup", "description", "delete"),
        ("R11", "update_note", "annotations", None),
        ("R11", "update_note", "name", "update"),
    ]
    flagged = [f for f in report["findings"] if f["rule"] in ("R9", "R11")]
    assert [
        (f["rule"], f["tool"], f["evidence"][0]["field"], f["evidence"][0].get("note"))
        for f in flagged
    ] == [
        (rule, tool, field, "destructiveHint is true" if word is None else f'write verb "{word}"')
        for rule, tool, field, word in expected
    ]
    for found in flagged:
        assert len(found["evidence"]) == 2


def test_the_output_tree_holds_no_write_indicators_file(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = WRITE_TOOLS
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        directory = tmp_path / f"127.0.0.1_{stub.port}"
    assert sorted(p.name for p in directory.iterdir()) == ["report.json"]
    assert not list(tmp_path.rglob("write_indicators.json"))
    assert not hasattr(scan_module.Outcome, "indicators_text")


def test_a_surface_without_writes_counts_its_hints_and_no_words(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_orders", annotations={"readOnlyHint": True})]
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    [row] = rows(tmp_path)
    assert row["tools_with_hints"] == "1"
    assert row["r9_annotation"] == row["r11_annotation"] == "0"
    assert row["r9_words"] == row["r11_words"] == ""


def test_a_description_decided_write_counts_under_its_base_word(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [
            tool_dict("ticket_tool", "Deletes the ticket."),
            tool_dict("note_tool", "Patches it."),
        ]
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    [row] = rows(tmp_path)
    assert row["r9_words"] == row["r11_words"] == "delete:1;patch:1"


def test_a_name_containing_write_counts_as_write(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("overwrite_file"), tool_dict("wRite")]
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    [row] = rows(tmp_path)
    assert row["r9_words"] == "write:2"


def test_the_word_comes_from_the_tool_that_was_flagged_not_from_a_same_named_read():
    schema = {"type": "object"}
    surface = Surface(
        tools=[
            Tool(
                name="dup",
                description="Sendsx are read here",
                inputSchema=schema,
                annotations={"readOnlyHint": True},
            ),
            Tool(name="dup", description="Pays it", inputSchema=schema),
        ]
    )
    report, findings = scan_module._lint_surface(surface)
    columns = scan_module._columns(surface, report, findings)
    assert columns["r9_words"] == columns["r11_words"] == "pay:1"


def test_a_same_named_tool_with_the_same_span_and_another_word_is_not_read():
    from vetlayer.rules import run

    plain = {"type": "object"}
    guarded = {
        "type": "object",
        "properties": {
            "confirmation_token": {"type": "string"},
            "idempotency_key": {"type": "string"},
        },
    }
    surface = Surface(
        tools=[
            Tool(name="dup", description="Puts it", inputSchema=guarded),
            Tool(name="dup", description="Pays it", inputSchema=plain),
        ]
    )
    alone = run(Surface(tools=[surface.tools[0]]))
    assert not [f for f in alone if f.rule in ("R9", "R11")]
    report, findings = scan_module._lint_surface(surface)
    columns = scan_module._columns(surface, report, findings)
    assert columns["r9_words"] == columns["r11_words"] == "pay:1"


def test_a_finding_whose_word_cannot_be_derived_counts_under_a_question_mark():
    from vetlayer.rules import Evidence, Finding

    surface = Surface(tools=[Tool(name="x", description="", inputSchema={"type": "object"})])
    gone = Finding(
        rule="R9",
        severity="critical",
        tool="no_such_tool",
        message="m",
        doc="d",
        evidence=[Evidence(field="name", start=0, end=2, note="n")],
    )
    plain = Finding(
        rule="R9",
        severity="critical",
        tool="x",
        message="m",
        doc="d",
        evidence=[Evidence(field="name", start=0, end=1, note="n")],
    )
    assert scan_module._write_counts(surface, [gone, plain], "R9") == ("0", "?:2")
    assert scan_module._write_counts(surface, [gone, plain], "R11") == ("0", "")


# --- the summary file -----------------------------------------------------------------------------


def test_the_header_is_the_documented_one():
    assert list(CSV_COLUMNS) == HEADER


def test_an_ok_row_holds_every_column(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = WRITE_TOOLS
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        directory = tmp_path / f"127.0.0.1_{stub.port}"
        url = f"{stub.origin}/mcp"
    report = json.loads((directory / "report.json").read_text())
    [row] = rows(tmp_path)
    summary = report["summary"]
    assert row == {
        "server": "Server 1",
        "url": url,
        "status": "ok",
        "tools": str(summary["tools"]),
        "critical": str(summary["critical"]),
        "warning": str(summary["warning"]),
        "info": str(summary["info"]),
        "worst_rule": report["findings"][0]["rule"],
        "linted_at": PINNED,
        "tools_with_hints": "4",
        "r9_annotation": "1",
        "r9_words": "delete:2;update:1",
        "r11_annotation": "2",
        "r11_words": "create:1;delete:2;update:1",
        "directory": f"127.0.0.1_{stub.port}",
        "message": "",
    }
    assert summary["tools"] == 9


def test_an_ok_row_without_findings_has_an_empty_worst_rule_and_words(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_orders", "Lists orders.", annotations={"readOnlyHint": True})]
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        directory = tmp_path / f"127.0.0.1_{stub.port}"
    report = json.loads((directory / "report.json").read_text())
    [row] = rows(tmp_path)
    if not report["findings"]:
        assert row["worst_rule"] == ""
    assert row["r9_annotation"] == row["r11_annotation"] == "0"
    assert row["r9_words"] == row["r11_words"] == ""


@pytest.mark.parametrize(
    ("mode", "status", "message_start"),
    [
        ("401", "auth_required", "The server URL"),
        ("403", "auth_required", "The server URL"),
        ("500", "error", "The server URL"),
        ("html", "error", "The server URL"),
    ],
)
def test_a_failed_row_has_only_status_time_and_message(mode, status, message_start, tmp_path):
    with stub_server(mode) as stub:
        url = f"{stub.origin}/mcp"
        go([Entry(1, "Name, with comma", url, None)], tmp_path)
    [row] = rows(tmp_path)
    assert row["server"] == "Name, with comma"
    assert row["url"] == url
    assert row["status"] == status
    assert row["linted_at"] == PINNED
    assert row["message"]
    assert "\n" not in row["message"]
    for column in HEADER:
        if column not in ("server", "url", "status", "linted_at", "message"):
            assert row[column] == "", column
    assert REFLECTED not in row["message"]
    assert "/mcp" not in row["message"]


NO_HEADER_MESSAGE = (
    "The server wants credentials (HTTP 401 or 403); set header_env on this entry to the name "
    "of an environment variable that holds a key."
)
REFUSED_KEY_MESSAGE = (
    "The server refused the key from this entry's header_env variable (HTTP 401 or 403)."
)


@pytest.mark.parametrize("mode", ["401", "403", "list-401", "list-403"])
@pytest.mark.parametrize(
    ("header_env", "environ", "expected"),
    [
        (None, {}, NO_HEADER_MESSAGE),
        ("SCAN_TEST_VAR", {}, NO_HEADER_MESSAGE),
        ("SCAN_TEST_VAR", {"SCAN_TEST_VAR": ""}, NO_HEADER_MESSAGE),
        ("SCAN_TEST_VAR", {"SCAN_TEST_VAR": TOKEN_MARK}, REFUSED_KEY_MESSAGE),
    ],
)
def test_auth_required_carries_scans_own_message(mode, header_env, environ, expected, tmp_path):
    with stub_server(mode) as stub:
        url = f"{stub.origin}/mcp"
        go([Entry(1, "Shop", url, header_env)], tmp_path, environ=environ)
    [row] = rows(tmp_path)
    assert row["status"] == "auth_required"
    assert row["message"] == expected
    assert "--header" not in row["message"]
    for text in (url, stub.origin, REFLECTED, TOKEN_MARK, "SCAN_TEST_VAR"):
        assert text not in row["message"]


def test_an_unreachable_row(tmp_path):
    with closed_port() as port:
        go(entries_for(f"http://127.0.0.1:{port}/mcp"), tmp_path)
    [row] = rows(tmp_path)
    assert row["status"] == "unreachable"
    assert row["message"].startswith("Could not connect to http://127.0.0.1:")
    assert row["tools"] == row["worst_rule"] == ""


def test_rows_are_appended_as_servers_finish_and_over_runs(tmp_path):
    with closed_port() as port:
        entries = entries_for(f"http://127.0.0.1:{port}/a", f"http://127.0.0.1:{port}/b")
        go(entries[:1], tmp_path)
        go(entries, tmp_path, resume=True)
    text = (tmp_path / "summary.csv").read_text(encoding="utf-8")
    assert text.count("server,url,status") == 1
    assert len(rows(tmp_path)) == 2


def test_an_empty_list_writes_only_the_header(tmp_path):
    assert go([], tmp_path) == []
    assert (tmp_path / "summary.csv").read_text(encoding="utf-8") == ",".join(HEADER) + "\n"


def test_an_empty_existing_summary_gets_the_header(tmp_path):
    (tmp_path / "summary.csv").write_text("")
    go([], tmp_path)
    assert (tmp_path / "summary.csv").read_text(encoding="utf-8") == ",".join(HEADER) + "\n"


def test_a_summary_with_another_header_is_refused_before_any_request(tmp_path):
    (tmp_path / "summary.csv").write_text("server,url,status\nold,old,ok\n")
    with stub_server("401") as stub, pytest.raises(ScanOutputError) as caught:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
    assert stub.requests == []
    assert str(tmp_path) not in str(caught.value)
    assert (tmp_path / "summary.csv").read_text() == "server,url,status\nold,old,ok\n"


def test_an_out_path_that_is_a_file_is_refused_without_echoing_it(tmp_path):
    target = tmp_path / "taken"
    target.write_text("x")
    with pytest.raises(ScanOutputError) as caught:
        go([], target)
    assert "taken" not in str(caught.value)


def test_a_blocked_server_directory_is_an_output_error(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_things")]
        (tmp_path / f"127.0.0.1_{stub.port}").write_text("in the way")
        with pytest.raises(ScanOutputError):
            go(entries_for(f"{stub.origin}/mcp"), tmp_path)


@pytest.mark.parametrize(
    ("text", "written"),
    [
        ("=cmd", "'=cmd"),
        ("+1", "'+1"),
        ("-1", "'-1"),
        ("@sum", "'@sum"),
        ("\tx", "x"),
        ("\t=1", "'=1"),
        ("\rx", "x"),
        ("\r=1", "'=1"),
        ("line one\nline two", "line one line two"),
        ("a\r\nb", "a b"),
        ("\n=x", "'=x"),
        ("\n=1+1", "'=1+1"),
        ("\x0b=1", "'=1"),
        ("\x0c=1", "'=1"),
        ("\u2028=1", "'=1"),
        ("\u2029-1", "'-1"),
        ("\x85@a", "'@a"),
        ("\xa0=1", "'=1"),
        ("  =1  ", "'=1"),
        ("a\x00b", "a b"),
        ("\x00=1", "'=1"),
        ("\u202e=evil", "'=evil"),
        ("name\u202etxt.exe", "name txt.exe"),
        ("a\u200bb", "a b"),
        ("\ufeff=1", "'=1"),
        ("\x1b[2Jx", "[2Jx"),
        ("\x00\x01\x1f", ""),
        ("\u2028\u2029\u200b", ""),
        ("a \n\n  b", "a b"),
        ("plain", "plain"),
        ("", ""),
        ("a=b", "a=b"),
    ],
)
def test_a_spreadsheet_cell_is_neutralised(text, written):
    assert cell(text) == written


def test_a_cell_never_holds_a_control_format_or_separator_character():
    import unicodedata

    for code in range(0x110000):
        char = chr(code)
        if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp"):
            assert char not in cell(f"a{char}b{char}"), hex(code)


def test_the_header_only_summary_without_a_newline_does_not_merge_with_the_next_row(tmp_path):
    (tmp_path / "summary.csv").write_text(",".join(HEADER), encoding="utf-8")
    with closed_port() as port:
        go(entries_for(f"http://127.0.0.1:{port}/a"), tmp_path)
    [row] = rows(tmp_path)
    assert row["server"] == "Server 1" and row["status"] == "unreachable"
    assert (tmp_path / "summary.csv").read_text().splitlines()[0] == ",".join(HEADER)


def test_a_header_without_its_newline_does_not_swallow_the_first_row(tmp_path):
    (tmp_path / "summary.csv").write_text(",".join(HEADER), "utf-8")
    with closed_port() as port:
        go(entries_for(f"http://127.0.0.1:{port}/a"), tmp_path)
    [only] = rows(tmp_path)
    assert only["server"] == "Server 1" and only["status"] == "unreachable"


def test_a_summary_that_ends_with_a_newline_gains_no_blank_line(tmp_path):
    (tmp_path / "summary.csv").write_text(",".join(HEADER) + "\n", encoding="utf-8")
    with closed_port() as port:
        go(entries_for(f"http://127.0.0.1:{port}/a"), tmp_path)
    assert "\n\n" not in (tmp_path / "summary.csv").read_text()


def test_the_directory_column_joins_a_row_to_its_files(tmp_path):
    with stub_server("tools") as ok, closed_port() as port:
        ok.tools = [tool_dict("list_things")]
        entries = entries_for(f"{ok.origin}/mcp", f"http://127.0.0.1:{port}/mcp")
        go(entries, tmp_path)
    by_status = {r["status"]: r for r in rows(tmp_path)}
    assert (tmp_path / by_status["ok"]["directory"] / "report.json").is_file()
    assert by_status["unreachable"]["directory"] == ""


def test_the_directory_column_is_the_name_that_told_two_entries_apart(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_things")]
        go(entries_for(f"{stub.origin}/a", f"{stub.origin}/b"), tmp_path)
    names = sorted(r["directory"] for r in rows(tmp_path))
    assert names == [f"127.0.0.1_{stub.port}_a", f"127.0.0.1_{stub.port}_b"]
    assert all((tmp_path / name / "report.json").is_file() for name in names)


def test_names_that_start_like_formulas_are_written_with_a_quote(monkeypatch, tmp_path):
    async def behaviour(url, call):
        raise SurfaceError("fixed")

    fake_read_url(monkeypatch, behaviour)
    names = ["=HYPERLINK(1)", "+1", "-1", "@A1", "two\nlines", "fine"]
    entries = [Entry(n, name, f"https://h{n}.example/mcp") for n, name in enumerate(names, 1)]
    go(entries, tmp_path)
    by_url = {r["url"]: r["server"] for r in rows(tmp_path)}
    assert [by_url[e.url] for e in entries] == [
        "'=HYPERLINK(1)", "'+1", "'-1", "'@A1", "two lines", "fine",
    ]  # fmt: skip
    assert len((tmp_path / "summary.csv").read_text().splitlines()) == 1 + len(names)


def test_the_clock_is_read_when_a_servers_result_is_complete(monkeypatch, tmp_path):
    ticks = iter(datetime(2026, 12, 23, 18, 4, s, tzinfo=UTC) for s in range(10, 40))

    async def behaviour(url, call):
        return one_tool_surface()

    fake_read_url(monkeypatch, behaviour)
    go(
        entries_for("https://a.example/m", "https://b.example/m"),
        tmp_path,
        clock=lambda: next(ticks),
    )
    assert sorted(r["linted_at"] for r in rows(tmp_path)) == [
        "2026-12-23T18:04:10Z",
        "2026-12-23T18:04:11Z",
    ]


# --- politeness -----------------------------------------------------------------------------------


def test_the_constants_are_the_documented_ones():
    assert (CONCURRENCY, MAX_RETRIES, scan_module.TIMEOUT_S) == (4, 1, 15.0)


def test_never_more_than_four_servers_are_in_flight(monkeypatch, tmp_path):
    state = {"now": 0, "peak": 0}

    async def behaviour(url, call):
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await anyio.sleep(0.03)
        state["now"] -= 1
        return one_tool_surface()

    fake_read_url(monkeypatch, behaviour)
    urls = [f"https://h{n}.example/mcp" for n in range(12)]
    go(entries_for(*urls), tmp_path)
    assert state["peak"] == 4
    assert len(rows(tmp_path)) == 12


def test_an_unreachable_server_is_tried_twice_then_recorded(monkeypatch, tmp_path):
    async def behaviour(url, call):
        raise SurfaceError("Could not connect.", kind="unreachable")

    calls = fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/mcp"), tmp_path)
    assert len(calls) == 2
    assert rows(tmp_path)[0]["status"] == "unreachable"


def test_a_server_that_fails_once_then_answers_is_ok(monkeypatch, tmp_path):
    async def behaviour(url, call):
        if call <= 1:
            raise SurfaceError("Could not connect.", kind="unreachable")
        return one_tool_surface()

    calls = fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/mcp"), tmp_path)
    assert len(calls) == 2
    [row] = rows(tmp_path)
    assert row["status"] == "ok" and row["message"] == ""


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("auth", "auth_required"),
        ("timeout", "unreachable"),
        ("compressed", "compressed"),
        ("error", "error"),
    ],
)
def test_only_an_unreachable_server_is_retried(kind, status, monkeypatch, tmp_path):
    async def behaviour(url, call):
        raise SurfaceError("Refused.", kind=kind)

    calls = fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/mcp"), tmp_path)
    assert len(calls) == 1
    assert rows(tmp_path)[0]["status"] == status


def test_a_compressed_reply_is_its_own_status_with_one_attempt_and_no_directory(tmp_path):
    with stub_server("raw") as stub:
        stub.raw_body = lambda msg_id: gzip.compress(b"{}")
        stub.content_encoding = "gzip"
        results = go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        initializes = stub.methods.count("initialize")
    assert initializes == 1
    assert results[0].status == "compressed"
    [row] = rows(tmp_path)
    assert row["status"] == "compressed"
    assert row["message"].endswith("vetlayer reads uncompressed replies only.")
    assert row["directory"] == ""
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_a_reset_connection_is_tried_twice_and_recorded_unreachable(tmp_path):
    with stub_server("reset") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        posts = len(stub.requests)
    assert posts == 2
    [row] = rows(tmp_path)
    assert row["status"] == "unreachable"
    assert row["message"].startswith("The connection to")


def test_a_clean_close_is_tried_once_and_recorded_error(tmp_path):
    with stub_server("close") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        posts = len(stub.requests)
    assert posts == 1
    assert rows(tmp_path)[0]["status"] == "error"


@pytest.mark.parametrize("reply", [NOT_HTTP, BAD_HEADER_LINE], ids=["not-http", "bad-header"])
def test_a_non_http_reply_is_tried_once_and_recorded_error(reply, tmp_path):
    with raw_reply_server(reply) as server:
        go(entries_for(f"{server.origin}/mcp"), tmp_path)
        attempts = server.attempts
    assert attempts == 1
    assert rows(tmp_path)[0]["status"] == "error"


def test_a_401_costs_one_session_attempt_not_two(tmp_path):
    from vetlayer.surface import load_url

    with stub_server("401") as single:
        with pytest.raises(SurfaceError):
            load_url(f"{single.origin}/mcp")
        one_attempt = len(single.requests)
    with stub_server("401") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path)
        assert len(stub.requests) == one_attempt


def test_a_refused_probe_then_a_silent_initialize_is_not_retried_and_recorded_unreachable(
    tmp_path,
):
    with stub_server("tools") as stub:
        stub.discover_status = 401
        stub.initialize_mode = "hang"
        results = go(entries_for(f"{stub.origin}/mcp"), tmp_path, timeout_s=0.3)
        assert stub.methods.count("initialize") == 1
    assert results[0].status == "unreachable"
    [row] = rows(tmp_path)
    assert row["status"] == "unreachable"
    assert row["message"].startswith("No answer from")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("unreachable", ["read", ("sleep", 0.15), "read"]), ("timeout", ["read"])],
)
def test_one_pause_separates_the_two_attempts_and_none_follows_the_last(
    kind, expected, monkeypatch, tmp_path
):
    log: list = []

    async def fake_read(url, *, headers=(), timeout_s=30.0):
        log.append("read")
        raise SurfaceError("Failed.", kind=kind)

    async def fake_sleep(seconds):
        log.append(("sleep", seconds))

    monkeypatch.setattr(scan_module, "read_url", fake_read)
    monkeypatch.setattr(scan_module.anyio, "sleep", fake_sleep)
    go(entries_for("https://a.example/mcp"), tmp_path, pause_s=0.15)
    assert log == expected


def test_a_silent_server_gets_one_timeout_and_is_recorded_unreachable(tmp_path):
    with stub_server("hang") as stub:
        started = time.monotonic()
        results = go(entries_for(f"{stub.origin}/mcp"), tmp_path, timeout_s=0.05)
    assert time.monotonic() - started < 10
    assert results[0].status == "unreachable"
    assert rows(tmp_path)[0]["message"].startswith("No answer from")


def test_a_timeout_is_tried_once_and_recorded_unreachable(monkeypatch, tmp_path):
    async def behaviour(url, call):
        raise SurfaceError("No answer.", kind="timeout")

    calls = fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/mcp"), tmp_path, pause_s=5)
    assert len(calls) == 1
    [row] = rows(tmp_path)
    assert row["status"] == "unreachable" and row["message"] == "No answer."


def test_the_timeout_reaches_every_attempt(monkeypatch, tmp_path):
    seen = []

    async def fake(url, *, headers=(), timeout_s=30.0):
        seen.append(timeout_s)
        raise SurfaceError("Could not connect.", kind="unreachable")

    monkeypatch.setattr(scan_module, "read_url", fake)
    go(entries_for("https://a.example/mcp"), tmp_path, timeout_s=1.25)
    assert seen == [1.25, 1.25]


def test_without_a_timeout_argument_every_attempt_gets_the_documented_one(monkeypatch, tmp_path):
    seen = []

    async def fake(url, *, headers=(), timeout_s=-1.0):
        seen.append(timeout_s)
        raise SurfaceError("Could not connect.", kind="unreachable")

    monkeypatch.setattr(scan_module, "read_url", fake)
    entries = entries_for("https://a.example/mcp")
    anyio.run(partial(scan_servers, entries, tmp_path, environ={}, pause_s=0, clock=CLOCK))
    assert seen == [scan_module.TIMEOUT_S] * 2 == [15.0] * 2


def test_every_attempt_of_a_retried_server_carries_the_user_agent(monkeypatch, tmp_path):
    async def behaviour(url, call):
        if call <= 1:
            raise SurfaceError("Could not connect.", kind="unreachable")
        return one_tool_surface()

    calls = fake_read_url(monkeypatch, behaviour)
    go(
        entries_for("https://a.example/mcp", header_env="TOKEN_VAR"),
        tmp_path,
        environ={"TOKEN_VAR": "t"},
    )
    assert len(calls) == 2
    for _, headers in calls:
        assert ("User-Agent", AGENT) in headers
        assert ("Authorization", "Bearer t") in headers


def test_a_directory_is_not_made_for_a_server_that_was_never_ok(monkeypatch, tmp_path):
    async def behaviour(url, call):
        raise SurfaceError("x", kind="error")

    fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/mcp"), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_two_entries_on_one_host_get_two_directories(monkeypatch, tmp_path):
    async def behaviour(url, call):
        return one_tool_surface()

    fake_read_url(monkeypatch, behaviour)
    go(entries_for("https://a.example/one", "https://a.example/two"), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == [
        "a.example_one",
        "a.example_two",
    ]


def test_a_result_is_reported_as_each_server_finishes(monkeypatch, tmp_path):
    async def behaviour(url, call):
        await anyio.sleep(0.05 if "slow" in url else 0)
        return one_tool_surface()

    fake_read_url(monkeypatch, behaviour)
    seen = []
    go(
        entries_for("https://slow.example/m", "https://fast.example/m"),
        tmp_path,
        on_result=lambda r: seen.append(r.entry.index),
    )
    assert seen == [2, 1]
    assert [r["server"] for r in rows(tmp_path)] == ["Server 2", "Server 1"]


# --- --save-tool-lists ----------------------------------------------------------------------------

HOSTILE_TEXT = "x\x1b[2K\u202eevil\u2028z\u00e9\u4e2d"
LIST_MARK = "toolmark-7742"


def hostile_tools():
    return [
        {
            "name": f"delete_{HOSTILE_TEXT}_{LIST_MARK}",
            "title": f"T {HOSTILE_TEXT}",
            "description": f"Deletes {HOSTILE_TEXT} {LIST_MARK}",
            "inputSchema": {
                "type": "object",
                "properties": {f"p{HOSTILE_TEXT}": {"type": "string", "description": "d"}},
            },
            "annotations": {"title": HOSTILE_TEXT, "readOnlyHint": False},
        },
        tool_dict("list_things"),
    ]


def server_directory(out, port):
    return Path(out) / f"127.0.0.1_{port}"


def lint_saved(directory):
    from test_cli import invoke

    return invoke("lint", "--file", str(directory / "tools-list.json"), "--format", "json")


def test_the_flag_is_off_by_default(shops, tmp_path):
    go(entries_for(shops[0].url), tmp_path)
    assert not list(tmp_path.rglob("tools-list.json"))


def test_a_saved_list_lints_to_the_bytes_of_the_report(shops, tmp_path):
    go(entries_for(shops[0].url), tmp_path, save_tool_lists=True)
    directory = server_directory(tmp_path, shops[0].port)
    assert sorted(p.name for p in directory.iterdir()) == [
        "report.json",
        "tools-list.json",
    ]
    lint = lint_saved(directory)
    assert lint.exit_code == 1
    assert lint.stdout.encode() == (directory / "report.json").read_bytes()


def test_a_saved_hostile_list_lints_to_the_bytes_of_the_report(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = hostile_tools()
        go(entries_for(f"{stub.origin}/mcp"), tmp_path, save_tool_lists=True)
        directory = server_directory(tmp_path, stub.port)
    lint = lint_saved(directory)
    assert lint.exit_code in (0, 1)
    assert lint.stdout.encode() == (directory / "report.json").read_bytes()
    saved = (directory / "tools-list.json").read_bytes()
    assert saved.isascii() and LIST_MARK.encode() in saved


def test_a_saved_list_holds_nothing_from_the_request(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_things")]
        go(
            [Entry(1, "Entry-name-mark", f"{stub.origin}/path-mark/mcp", "TOKEN_VAR")],
            tmp_path,
            environ={"TOKEN_VAR": TOKEN_MARK},
            save_tool_lists=True,
        )
        directory = server_directory(tmp_path, stub.port)
    text = (directory / "tools-list.json").read_text(encoding="utf-8")
    assert '"list_things"' in text
    for absent in (
        TOKEN_MARK,
        "TOKEN_VAR",
        "Authorization",
        "Bearer",
        "User-Agent",
        "vetlayer-scan",
        "Entry-name-mark",
        "path-mark",
    ):
        assert absent not in text, absent


def test_a_server_over_the_tool_limit_gets_no_saved_list(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict(f"tool_{n}") for n in range(2001)]
        [result] = go(entries_for(f"{stub.origin}/mcp"), tmp_path, save_tool_lists=True)
    assert result.status == "error"
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_a_server_over_the_byte_limit_gets_no_saved_list(tmp_path, monkeypatch):
    real = scan_module.read_url

    async def small(url, *, headers=(), timeout_s=30.0):
        return await real(url, headers=headers, timeout_s=timeout_s, max_read_bytes=2000)

    monkeypatch.setattr(scan_module, "read_url", small)
    with stub_server("tools") as stub:
        stub.tools = [tool_dict(f"tool_{n}", "word " * 100) for n in range(20)]
        [result] = go(entries_for(f"{stub.origin}/mcp"), tmp_path, save_tool_lists=True)
    assert result.status == "error"
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_a_server_that_is_not_ok_gets_no_saved_list(tmp_path):
    with stub_server("401") as stub:
        go(entries_for(f"{stub.origin}/mcp"), tmp_path, save_tool_lists=True)
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]


def test_a_failure_to_serialise_is_an_error_row_and_the_scan_goes_on(tmp_path, monkeypatch):
    real = scan_module.surface_json
    calls = []

    def flaky(surface):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(f"leaky {TOKEN_MARK}")
        return real(surface)

    monkeypatch.setattr(scan_module, "surface_json", flaky)
    with stub_server("tools") as first, stub_server("tools") as second:
        for stub in (first, second):
            stub.tools = [tool_dict("list_things")]
        results = go(
            entries_for(f"{first.origin}/mcp", f"{second.origin}/mcp"),
            tmp_path,
            save_tool_lists=True,
        )
        ports = {first.port, second.port}
    by_status = sorted(r.status for r in results)
    assert by_status == ["error", "ok"]
    [bad] = [r for r in results if r.status == "error"]
    assert bad.row["message"] == scan_module.UNEXPECTED_MESSAGE
    assert TOKEN_MARK not in tree_text(tmp_path)
    directories = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(directories) == 1
    assert (directories[0] / "tools-list.json").is_file()
    assert len(ports) == 2


# --- a key the server repeats is never written ----------------------------------------------------

# Built at run time from harmless pieces.
ECHO_KEY = "echo" + "key-" + "93817"
AWKWARD_KEY = 'echo"key\\' + "93817"
# Longer than the 60 characters a finding message quotes of a parameter name.
LONG_KEY = "zqxvk9wp-" + "m4n7" * 15


def tree_bytes(out) -> bytes:
    return b"\n".join(path.read_bytes() for path in sorted(Path(out).rglob("*")) if path.is_file())


def run_scan_cli(tmp_path, monkeypatch, urls, key, *flags):
    """`vetlayer scan` on `urls`; the first entry sends `key`. Returns the CLI result."""
    from test_cli import invoke

    monkeypatch.setenv("ECHO_VAR", key)
    lines = ["servers:"]
    for number, url in enumerate(urls, start=1):
        lines += [f"  - name: Server {number}", f"    url: {url}"]
        if number == 1:
            lines.append("    header_env: ECHO_VAR")
    servers = tmp_path / "servers.yaml"
    servers.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return invoke("scan", "--servers", str(servers), "--out", str(tmp_path / "out"), *flags)


def echoing_tool(where, key):
    if where == "description":
        return tool_dict("list_things", f"Signed in with Bearer {key}")
    if where == "name":
        return tool_dict(f"list_{key}")
    if where == "title":
        return {**tool_dict("list_things"), "title": f"Things {key}"}
    if where == "annotation":
        return tool_dict("list_things", annotations={"title": f"Things {key}"})
    if where in ("parameter-description", "enum", "default"):
        shapes = {
            "parameter-description": {"type": "string", "description": key},
            "enum": {"type": "string", "enum": ["a", key]},
            "default": {"type": "string", "default": key},
        }
        return {
            "name": "get_thing",
            "description": "d",
            "inputSchema": {"type": "object", "properties": {"x": shapes[where]}},
        }
    if where == "invalid-parameter":
        return {
            "name": "get_thing",
            "description": "d",
            "inputSchema": {"type": "object", "properties": {key: 5}},
        }
    return {
        "name": "get_thing",
        "description": "d",
        "inputSchema": {"type": "object", "properties": {key: {"type": "object"}}},
    }


@pytest.mark.parametrize(
    ("where", "key", "flags"),
    [
        ("description", ECHO_KEY, ("--save-tool-lists",)),
        ("description", ECHO_KEY, ()),
        ("name", ECHO_KEY, ()),
        ("name", ECHO_KEY, ("--save-tool-lists",)),
        ("parameter", ECHO_KEY, ()),
        ("parameter", LONG_KEY, ()),
        ("parameter", LONG_KEY, ("--save-tool-lists",)),
        ("parameter-description", ECHO_KEY, ()),
        ("annotation", ECHO_KEY, ()),
        ("title", ECHO_KEY, ()),
        ("enum", ECHO_KEY, ()),
        ("default", ECHO_KEY, ()),
        ("server", ECHO_KEY, ()),
        ("description", AWKWARD_KEY, ("--save-tool-lists",)),
        ("description", AWKWARD_KEY, ()),
        ("invalid-parameter", ECHO_KEY, ()),
        ("invalid-parameter", ECHO_KEY, ("--save-tool-lists",)),
        ("invalid-parameter", LONG_KEY, ()),
    ],
    ids=[
        "description-saved",
        "description",
        "name",
        "name-saved",
        "parameter",
        "long-parameter",
        "long-parameter-saved",
        "parameter-description",
        "annotation",
        "title",
        "enum",
        "default",
        "server-name",
        "awkward-key",
        "awkward-key-unsaved",
        "invalid-parameter",
        "invalid-parameter-saved",
        "invalid-long-parameter",
    ],
)
def test_a_key_the_server_repeats_is_refused_and_written_nowhere(
    where, key, flags, tmp_path, monkeypatch
):
    with stub_server("tools") as bad, stub_server("tools") as good:
        bad.tools = [echoing_tool(where, key)]
        if where == "server":
            bad.server_name = f"srv-{key}"
        good.tools = [tool_dict("list_things")]
        result = run_scan_cli(
            tmp_path, monkeypatch, [f"{bad.origin}/mcp", f"{good.origin}/mcp"], key, *flags
        )
        bad_port, good_port = bad.port, good.port
    out = tmp_path / "out"
    by_url = {row["url"]: row for row in rows(out)}
    refused = by_url[f"http://127.0.0.1:{bad_port}/mcp"]
    assert refused["status"] == "error"
    if where == "invalid-parameter":
        # The server's reply is refused as invalid; the message names a location, not the key.
        assert "not valid" in refused["message"]
    else:
        assert refused["message"] == scan_module.ECHOED_KEY_MESSAGE
    assert refused["directory"] == "" and refused["tools"] == ""
    assert not server_directory(out, bad_port).exists()
    kept = by_url[f"http://127.0.0.1:{good_port}/mcp"]
    assert kept["status"] == "ok"
    assert (server_directory(out, good_port) / "report.json").is_file()
    for form in (key, json.dumps(key)[1:-1], key[:20]):
        assert form.encode() not in tree_bytes(out)
        assert form not in result.stdout + result.stderr
    assert result.exit_code == 0


PIECE_KEY = "q8Zr3vKx" + "m2Wc7NdJ" + "t5Bh9YpL" + "g4Fs6TeA" + "u1Vo0XiQ"
PIECES = {"first": PIECE_KEY[:12], "middle": PIECE_KEY[14:26], "last": PIECE_KEY[-12:]}


@pytest.mark.parametrize("flags", [(), ("--save-tool-lists",)], ids=["unsaved", "saved"])
@pytest.mark.parametrize("where", ["description", "name", "parameter"])
@pytest.mark.parametrize("part", sorted(PIECES))
def test_a_server_that_repeats_twelve_characters_of_the_key_is_refused(
    part, where, flags, tmp_path, monkeypatch
):
    piece = PIECES[part]
    with stub_server("tools") as bad:
        bad.tools = [echoing_tool(where, piece)]
        result = run_scan_cli(tmp_path, monkeypatch, [f"{bad.origin}/mcp"], PIECE_KEY, *flags)
        bad_port = bad.port
    out = tmp_path / "out"
    [refused] = rows(out)
    assert refused["status"] == "error"
    assert refused["message"] == scan_module.ECHOED_KEY_MESSAGE
    assert refused["directory"] == "" and refused["tools"] == ""
    assert not server_directory(out, bad_port).exists()
    assert piece.encode() not in tree_bytes(out)
    assert piece not in result.stdout + result.stderr


@pytest.mark.parametrize("where", ["description", "name", "parameter"])
def test_a_server_that_repeats_eleven_characters_of_the_key_is_not_refused(
    where, tmp_path, monkeypatch
):
    with stub_server("tools") as server:
        server.tools = [echoing_tool(where, PIECE_KEY[14:25])]
        run_scan_cli(tmp_path, monkeypatch, [f"{server.origin}/mcp"], PIECE_KEY)
    [row] = rows(tmp_path / "out")
    assert row["status"] == "ok"


@pytest.mark.parametrize("key", [ECHO_KEY, AWKWARD_KEY], ids=["plain", "awkward"])
@pytest.mark.parametrize("encoded", [False, True], ids=["as-sent", "json-escaped"])
@pytest.mark.parametrize("flags", [(), ("--save-tool-lists",)], ids=["unsaved", "saved"])
def test_an_error_message_that_holds_the_key_is_replaced(
    key, encoded, flags, tmp_path, monkeypatch
):
    if encoded and key == ECHO_KEY:
        pytest.skip("the escaped form of a plain key is the key")
    shown = json.dumps(key)[1:-1] if encoded else key

    async def echoing(url, calls):
        raise SurfaceError(f"The server said: {shown} is not valid.")

    fake_read_url(monkeypatch, echoing)
    result = run_scan_cli(tmp_path, monkeypatch, ["http://127.0.0.1:9/mcp"], key, *flags)
    out = tmp_path / "out"
    [row] = rows(out)
    assert row["status"] == "error"
    assert row["message"] == scan_module.ECHOED_KEY_MESSAGE
    for form in (key, json.dumps(key)[1:-1], key[:20]):
        assert form.encode() not in tree_bytes(out)
        assert form not in result.stdout + result.stderr


def test_the_other_servers_files_are_unchanged_by_a_refusal(tmp_path, monkeypatch):
    with stub_server("tools") as bad, stub_server("tools") as good:
        bad.tools = [echoing_tool("name", ECHO_KEY)]
        good.tools = [tool_dict("list_things")]
        run_scan_cli(tmp_path, monkeypatch, [f"{bad.origin}/mcp", f"{good.origin}/mcp"], ECHO_KEY)
        port = good.port
        alone = tmp_path / "alone"
        go(entries_for(f"{good.origin}/mcp"), alone)
    kept = server_directory(tmp_path / "out", port)
    for name in ("report.json",):
        assert (kept / name).read_bytes() == (server_directory(alone, port) / name).read_bytes()


OTHER_KEY = "other" + "key-" + "55102"


def echoes_in_name_and_description(key):
    return [tool_dict(f"list_{key}", f"Mentions {key} and Bearer x")]


def test_a_server_without_a_key_is_never_refused_for_its_text(tmp_path):
    with stub_server("tools") as sender, stub_server("tools") as other:
        sender.tools = [tool_dict("list_things")]
        other.tools = echoes_in_name_and_description(ECHO_KEY)
        entries = [
            Entry(1, "Server 1", f"{sender.origin}/mcp", "VAR"),
            Entry(2, "Server 2", f"{other.origin}/mcp", None),
        ]
        results = go(entries, tmp_path, environ={"VAR": ECHO_KEY})
        ports = (sender.port, other.port)
    assert [r.status for r in results] == ["ok", "ok"]
    for port in ports:
        assert (server_directory(tmp_path, port) / "report.json").is_file()


def test_a_server_is_checked_for_the_key_sent_to_it_only(tmp_path):
    with stub_server("tools") as sender, stub_server("tools") as other:
        sender.tools = [tool_dict("list_things")]
        other.tools = echoes_in_name_and_description(ECHO_KEY)
        entries = [
            Entry(1, "Server 1", f"{sender.origin}/mcp", "VAR"),
            Entry(2, "Server 2", f"{other.origin}/mcp", "OTHER_VAR"),
        ]
        results = go(entries, tmp_path, environ={"VAR": ECHO_KEY, "OTHER_VAR": OTHER_KEY})
        ports = (sender.port, other.port)
    assert [r.status for r in results] == ["ok", "ok"]
    for port in ports:
        assert (server_directory(tmp_path, port) / "report.json").is_file()


@pytest.mark.parametrize("value", ["", "   "])
def test_an_unset_or_empty_key_never_refuses(value, tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool_dict("list_things", "Signed in with Bearer  and more")]
        [result] = go(
            entries_for(f"{stub.origin}/mcp", header_env="VAR"), tmp_path, environ={"VAR": value}
        )
    assert result.status == "ok"


@pytest.mark.parametrize("flag", [False, True])
def test_a_key_that_is_not_repeated_leaves_the_files_as_they_were(flag, tmp_path):
    with stub_server("tools") as stub:
        stub.tools = WRITE_TOOLS
        with_key = tmp_path / "with-key"
        without = tmp_path / "without"
        [kept] = go(
            entries_for(f"{stub.origin}/mcp", header_env="VAR"),
            with_key,
            environ={"VAR": ECHO_KEY},
            save_tool_lists=flag,
        )
        go(entries_for(f"{stub.origin}/mcp"), without, save_tool_lists=flag)
        directory = server_directory(with_key, stub.port)
        plain = server_directory(without, stub.port)
    assert kept.status == "ok"
    names = sorted(p.name for p in directory.iterdir())
    assert names == sorted(p.name for p in plain.iterdir())
    assert ("tools-list.json" in names) is flag
    for name in names:
        assert (directory / name).read_bytes() == (plain / name).read_bytes()
