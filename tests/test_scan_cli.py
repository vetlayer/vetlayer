"""`vetlayer scan`: arguments, output lines, exit codes and one real process."""

import csv
import gzip
import json
import time
from pathlib import Path

import pytest
from test_cli import invoke, plain_env, run, script
from url_servers import GENEROUS_TIMEOUT_S, REFLECTED, closed_port, stub_server

import vetlayer.scan as scan_module

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

TOKEN_MARK = "valuemark-6631"


def servers_file(tmp_path: Path, *entries: tuple[str, str] | tuple[str, str, str]) -> Path:
    lines = ["servers:" if entries else "servers: []"]
    for entry in entries:
        lines += [f"  - name: {json.dumps(entry[0])}", f"    url: {json.dumps(entry[1])}"]
        if len(entry) == 3:
            lines.append(f"    header_env: {entry[2]}")
    path = tmp_path / "servers.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def scan(tmp_path: Path, *entries, env: dict[str, str] | None = None, out: str = "out"):
    return invoke(
        "scan", "--servers", str(servers_file(tmp_path, *entries)), "--out", str(tmp_path / out)
    )


def assert_only_progress(stderr: str) -> None:
    """The one line a scan prints on stderr when it ran: how many of this run's servers are done."""
    [line] = stderr.splitlines()
    assert " done in this run: " in line and line.endswith(" elapsed")


def tool(name):
    return {"name": name, "description": "", "inputSchema": {"type": "object"}}


# --- usage ----------------------------------------------------------


def test_scan_is_listed_in_the_help():
    result = invoke("--help")
    assert result.exit_code == 0
    assert "scan" in result.stdout


def test_scan_help_names_both_options():
    result = invoke("scan", "--help")
    assert result.exit_code == 0
    assert "--servers" in result.stdout and "--out" in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--servers", "x.yaml"],
        ["--out", "out"],
        ["--servers", "x.yaml", "--out", "out", "extra"],
        ["--servers", "x.yaml", "--out", "out", "--unknown", "1"],
    ],
)
def test_wrong_usage_is_a_usage_error_that_echoes_nothing(args):
    result = invoke("scan", *args)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "extra" not in result.stderr.replace("extra arguments", "")
    assert "--unknown" not in result.stderr


@pytest.mark.parametrize("extra", [["extra"], ["--unknown", "1"]])
def test_extra_arguments_are_refused_even_when_the_file_is_good(tmp_path, extra):
    path = servers_file(tmp_path)
    out = tmp_path / "out"
    result = invoke("scan", "--servers", str(path), "--out", str(out), *extra)
    assert result.exit_code == 2
    assert "unexpected extra arguments or an unknown option" in result.stderr
    assert result.stdout == ""
    assert not out.exists()
    for word in extra:
        assert word not in result.stderr.replace("extra arguments", "")


def test_the_command_gives_each_attempt_the_documented_timeout(tmp_path, monkeypatch):
    seen = []

    async def fake(url, *, headers=(), timeout_s=-1.0):
        seen.append(timeout_s)
        raise scan_module.SurfaceError("Could not connect.", kind="unreachable")

    monkeypatch.setattr(scan_module, "read_url", fake)
    monkeypatch.setattr(scan_module, "RETRY_PAUSE_S", 0)
    result = scan(tmp_path, ("a", "https://a.example/mcp"))
    assert result.exit_code == 0
    assert seen == [scan_module.TIMEOUT_S] * 2 == [15.0] * 2


# --- --timeout ------------------------------------------------------


def test_scan_help_names_timeout():
    result = invoke("scan", "--help")
    assert result.exit_code == 0
    assert "--timeout" in result.stdout


def test_the_default_timeout_is_the_one_constant():
    from typer.main import get_command

    from vetlayer.cli import app

    command = get_command(app).commands["scan"]
    [option] = [p for p in command.params if p.name == "timeout"]
    assert option.default == scan_module.TIMEOUT_S == 15.0


NOT_FINITE = ["inf", "+inf", "infinity", "Infinity", "1e999"]


@pytest.mark.parametrize("value", ["0", "-1", "-0.5", "nan", "-inf", "abc", ""] + NOT_FINITE)
@pytest.mark.parametrize("resume", [False, True])
def test_a_bad_timeout_is_refused_before_any_contact_or_file(tmp_path, value, resume):
    out = tmp_path / "out"
    with stub_server("tools") as stub:
        path = servers_file(tmp_path, ("Shop", f"{stub.origin}/mcp"))
        args = ["scan", "--servers", str(path), "--out", str(out), "--timeout", value]
        if resume:
            out.mkdir()
            (out / "summary.csv").write_text("kept\n")
            args.append("--resume")
        result = invoke(*args)
        assert stub.requests == []
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Invalid value for '--timeout'" in result.stderr
    assert "Traceback" not in result.stderr
    if resume:
        assert sorted(p.name for p in out.iterdir()) == ["summary.csv"]
        assert (out / "summary.csv").read_text() == "kept\n"
    else:
        assert not out.exists()


def test_the_refusal_says_what_lint_says():
    lint_result = invoke("lint", "--stdio", "x", "--timeout", "0")
    scan_result = invoke("scan", "--servers", "x.yaml", "--out", "out", "--timeout", "0")
    wording = "Invalid value for '--timeout': must be greater than zero."
    assert wording in lint_result.stderr and wording in scan_result.stderr


def test_the_given_timeout_reaches_each_attempt(tmp_path, monkeypatch):
    seen = []

    async def fake(url, *, headers=(), timeout_s=-1.0):
        seen.append(timeout_s)
        raise scan_module.SurfaceError("Could not connect.", kind="unreachable")

    monkeypatch.setattr(scan_module, "read_url", fake)
    monkeypatch.setattr(scan_module, "RETRY_PAUSE_S", 0)
    result = invoke(
        "scan",
        "--servers",
        str(servers_file(tmp_path, ("a", "https://a.example/mcp"))),
        "--out",
        str(tmp_path / "out"),
        "--timeout",
        "3.5",
    )
    assert result.exit_code == 0
    assert seen == [3.5, 3.5]


def test_a_short_timeout_gives_the_timeout_row_in_bounded_time(tmp_path):
    with stub_server("hang") as stub:
        started = time.monotonic()
        result = invoke(
            "scan",
            "--servers",
            str(servers_file(tmp_path, ("Slow", f"{stub.origin}/mcp"))),
            "--out",
            str(tmp_path / "out"),
            "--timeout",
            "0.5",
        )
        elapsed = time.monotonic() - started
        stub._release.set()
    assert result.exit_code == 0
    assert elapsed < 60
    assert result.stdout.splitlines()[0] == "unreachable  Slow"
    with open(tmp_path / "out" / "summary.csv", newline="") as handle:
        [row] = list(csv.DictReader(handle))
    assert row["status"] == "unreachable"
    assert "No answer" in row["message"] and "0.5s" in row["message"]


def test_resume_with_another_timeout_does_not_redo_a_row(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool("list_tickets")]
        path = servers_file(tmp_path, ("Shop", f"{stub.origin}/mcp"))
        common = ["--servers", str(path), "--out", str(tmp_path / "out")]
        first = invoke("scan", *common, "--timeout", "40")
        sessions = stub.methods.count("initialize")
        second = invoke("scan", *common, "--resume", "--timeout", "2")
        assert stub.methods.count("initialize") == sessions
    assert first.exit_code == second.exit_code == 0
    assert "(0 in this run)" in second.stdout


def test_a_name_with_nothing_printable_is_shown_as_a_dash(tmp_path):
    with stub_server("401") as stub:
        result = scan(tmp_path, ("\u200b\u2028", f"{stub.origin}/mcp"))
    assert result.stdout.splitlines()[0] == "auth_required  -"


# --- the file and the directory -------------------------------------


def test_a_bad_file_is_one_line_exit_2_and_no_request(tmp_path):
    with stub_server("401") as stub:
        path = tmp_path / "servers.yaml"
        path.write_text(
            f"servers:\n  - name: a\n    url: {stub.origin}/mcp\n"
            f"  - name: {TOKEN_MARK}\n    url: {TOKEN_MARK}\n",
            encoding="utf-8",
        )
        result = invoke("scan", "--servers", str(path), "--out", str(tmp_path / "out"))
        assert stub.requests == []
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert "Entry 2" in result.stderr and "`url`" in result.stderr
    assert TOKEN_MARK not in result.stderr
    assert not (tmp_path / "out").exists()


def test_a_missing_file_is_exit_2_without_the_path(tmp_path):
    result = invoke(
        "scan", "--servers", str(tmp_path / "nowhere-4412.yaml"), "--out", str(tmp_path)
    )
    assert result.exit_code == 2
    assert result.stderr.startswith("vetlayer: ")
    assert "nowhere-4412" not in result.stderr


def test_an_out_path_that_cannot_be_made_is_exit_2_without_the_path(tmp_path):
    blocker = tmp_path / "blocker-7710"
    blocker.write_text("x")
    path = servers_file(tmp_path)
    result = invoke("scan", "--servers", str(path), "--out", str(blocker / "inside"))
    assert result.exit_code == 2
    assert result.stderr.startswith("vetlayer: ")
    assert "blocker-7710" not in result.stderr
    assert result.stdout == ""


def test_a_summary_with_another_header_is_exit_2(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "summary.csv").write_text("a,b\n")
    result = invoke("scan", "--servers", str(servers_file(tmp_path)), "--out", str(out))
    assert result.exit_code == 2
    assert "summary.csv" in result.stderr
    assert str(tmp_path) not in result.stderr


def test_an_empty_list_prints_only_the_total(tmp_path):
    result = invoke("scan", "--servers", str(servers_file(tmp_path)), "--out", str(tmp_path / "o"))
    assert result.exit_code == 0
    assert result.stdout == (
        "0 servers: 0 ok, 0 auth_required, 0 unreachable, 0 compressed, 0 error (0 in this run)\n"
    )
    assert result.stderr == ""
    with open(tmp_path / "o" / "summary.csv", newline="") as handle:
        assert list(csv.reader(handle)) == [list(scan_module.CSV_COLUMNS)]


# --- a scan ---------------------------------------------------------


def test_one_line_per_server_and_a_total_with_exit_0_whatever_was_found(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_module, "RETRY_PAUSE_S", 0)
    with stub_server("tools") as good, stub_server("401") as locked, stub_server("500") as broken:
        good.tools = [tool("delete_ticket"), tool("list_tickets")]
        with closed_port() as port:
            result = scan(
                tmp_path,
                ("Good shop", f"{good.origin}/mcp"),
                ("Locked shop", f"{locked.origin}/mcp"),
                ("Gone shop", f"http://127.0.0.1:{port}/mcp"),
                ("Broken shop", f"{broken.origin}/mcp"),
            )
    assert result.exit_code == 0, result.stderr
    assert_only_progress(result.stderr)
    lines = result.stdout.splitlines()
    assert len(lines) == 5
    by_status = {line.split("  ")[0]: line for line in lines[:4]}
    assert set(by_status) == {"ok", "auth_required", "unreachable", "error"}
    assert by_status["ok"].startswith("ok  Good shop  2 tools, ")
    assert by_status["ok"].endswith(" info")
    assert "critical" in by_status["ok"] and "warning" in by_status["ok"]
    assert by_status["auth_required"] == "auth_required  Locked shop"
    assert by_status["unreachable"] == "unreachable  Gone shop"
    assert by_status["error"] == "error  Broken shop"
    assert (
        lines[4]
        == "4 servers: 1 ok, 1 auth_required, 1 unreachable, 0 compressed, 1 error (4 in this run)"
    )


def test_a_compressed_reply_is_one_line_and_is_counted_in_the_tally(tmp_path):
    with stub_server("raw") as stub:
        stub.raw_body = lambda msg_id: gzip.compress(b"{}")
        stub.content_encoding = "gzip"
        result = scan(tmp_path, ("Squeezed shop", f"{stub.origin}/mcp"))
        lint = invoke("lint", "--url", f"{stub.origin}/mcp")
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines() == [
        "compressed  Squeezed shop",
        "1 servers: 0 ok, 0 auth_required, 0 unreachable, 1 compressed, 0 error (1 in this run)",
    ]
    assert lint.exit_code == 2
    assert "sent a compressed reply although vetlayer asks for none" in lint.stderr


def test_the_command_waits_for_the_pause_the_module_holds_when_it_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_module, "RETRY_PAUSE_S", 0.3)
    with closed_port() as port:
        started = time.monotonic()
        result = scan(tmp_path, ("Gone shop", f"http://127.0.0.1:{port}/mcp"))
        elapsed = time.monotonic() - started
    assert result.exit_code == 0
    # The count and placement of the pauses are asserted in tests/test_scan_run.py.
    assert elapsed >= 0.3


def test_the_ok_line_agrees_with_the_report(tmp_path):
    with stub_server("tools") as good:
        good.tools = [tool("delete_ticket"), tool("list_tickets")]
        result = scan(tmp_path, ("Good shop", f"{good.origin}/mcp"))
        directory = tmp_path / "out" / f"127.0.0.1_{good.port}"
    summary = json.loads((directory / "report.json").read_text())["summary"]
    expected = (
        f"ok  Good shop  {summary['tools']} tools, {summary['critical']} critical, "
        f"{summary['warning']} warning, {summary['info']} info"
    )
    assert result.stdout.splitlines()[0] == expected


def test_names_are_made_printable_before_they_are_shown(tmp_path):
    with stub_server("401") as locked:
        result = scan(tmp_path, ("first line\nsecond \x1b[31mline", f"{locked.origin}/mcp"))
    assert "\x1b" not in result.stdout
    assert result.stdout.splitlines()[0] == "auth_required  first line"


def test_a_header_value_reaches_neither_the_screen_nor_the_files(tmp_path, monkeypatch):
    monkeypatch.setenv("SCAN_TEST_TOKEN", TOKEN_MARK)
    with stub_server("401") as locked:
        result = scan(tmp_path, ("Locked", f"{locked.origin}/mcp", "SCAN_TEST_TOKEN"))
        sent = [dict(h).get("Authorization") for _, _, h in locked.requests]
    assert sent and set(sent) == {f"Bearer {TOKEN_MARK}"}
    assert result.exit_code == 0
    assert TOKEN_MARK not in result.stdout + result.stderr
    assert REFLECTED not in result.stdout + result.stderr
    for path in (tmp_path / "out").rglob("*"):
        if path.is_file():
            assert TOKEN_MARK not in path.read_text()


def test_an_unexpected_failure_is_recorded_without_text_or_traceback(tmp_path, monkeypatch):
    def boom(surface):
        raise RuntimeError(f"leaky {TOKEN_MARK}")

    monkeypatch.setattr(scan_module, "_lint_surface", boom)
    with stub_server("tools") as good:
        good.tools = [tool("list_tickets")]
        result = scan(tmp_path, ("A", f"{good.origin}/mcp"), ("B", f"{good.origin}/other"))
    assert result.exit_code == 0
    assert_only_progress(result.stderr)
    assert "Traceback" not in result.stdout
    assert TOKEN_MARK not in result.stdout
    assert (
        result.stdout.splitlines()[-1]
        == "2 servers: 0 ok, 0 auth_required, 0 unreachable, 0 compressed, 2 error (2 in this run)"
    )
    with open(tmp_path / "out" / "summary.csv", newline="") as handle:
        messages = {row["message"] for row in csv.DictReader(handle)}
    assert messages == {scan_module.UNEXPECTED_MESSAGE}


def test_a_second_scan_into_the_same_directory_is_refused(tmp_path):
    with stub_server("401") as locked:
        entries = [("Locked", f"{locked.origin}/mcp")]
        scan(tmp_path, *entries)
        requests = len(locked.requests)
        second = scan(tmp_path, *entries)
        assert len(locked.requests) == requests
    assert second.exit_code == 2
    text = (tmp_path / "out" / "summary.csv").read_text()
    assert text.count("server,url,status") == 1
    assert len(text.splitlines()) == 2


# --- a real process -------------------------------------------------


def test_the_console_script_scans_a_loopback_server(tmp_path):
    with stub_server("tools") as good:
        good.tools = [tool("delete_ticket"), tool("list_tickets")]
        path = servers_file(tmp_path, ("Good shop", f"{good.origin}/mcp"))
        result = run(
            script(),
            "scan",
            "--servers",
            str(path),
            "--out",
            str(tmp_path / "out"),
            "--timeout",
            str(GENEROUS_TIMEOUT_S),
            env=plain_env(),
        )
        agents = {dict(h).get("User-Agent") for _, _, h in good.requests}
    assert result.returncode == 0, result.stderr
    assert_only_progress(result.stderr)
    assert result.stdout.splitlines()[0].startswith("ok  Good shop  2 tools, ")
    assert (
        result.stdout.splitlines()[-1]
        == "1 servers: 1 ok, 0 auth_required, 0 unreachable, 0 compressed, 0 error (1 in this run)"
    )
    directory = tmp_path / "out" / f"127.0.0.1_{good.port}"
    assert json.loads((directory / "report.json").read_text())["summary"]["tools"] == 2
    assert not (directory / "write_indicators.json").exists()
    findings = json.loads((directory / "report.json").read_text())["findings"]
    assert any(f["rule"] == "R9" and f["evidence"][0]["field"] == "name" for f in findings)
    assert len(agents) == 1 and agents.pop().startswith("vetlayer-scan/")


# --- --save-tool-lists ----------------------------------------------


def test_scan_help_names_save_tool_lists():
    result = invoke("scan", "--help")
    assert "--save-tool-lists" in result.stdout
    assert "tools-list.json" in result.stdout


def test_the_flag_changes_what_is_written_and_nothing_that_is_printed(tmp_path):
    marked = {
        "name": "delete_servedmark-3391",
        "description": "Deletes servedmark-3391",
        "inputSchema": {"type": "object"},
    }
    with stub_server("tools") as good:
        good.tools = [marked, tool("list_tickets")]
        entry = ("Good shop", f"{good.origin}/mcp")
        plain = scan(tmp_path, entry, out="plain")
        saved = invoke(
            "scan",
            "--servers",
            str(tmp_path / "servers.yaml"),
            "--out",
            str(tmp_path / "saved"),
            "--save-tool-lists",
        )
        directory = tmp_path / "saved" / f"127.0.0.1_{good.port}"
    assert saved.exit_code == 0
    assert (saved.stdout, saved.stderr) == (plain.stdout, plain.stderr)
    assert "servedmark-3391" not in saved.stdout + saved.stderr
    assert "servedmark-3391" in (directory / "tools-list.json").read_text()
    assert not list((tmp_path / "plain").rglob("tools-list.json"))
