"""`vetlayer scan --resume`: what is skipped, what is refused, what a torn file does.

Every server is a stub on 127.0.0.1; nothing here leaves the machine.
"""

import csv
import json
from contextlib import ExitStack
from functools import partial
from pathlib import Path

import anyio
import pytest
from test_cli import invoke
from url_servers import stub_server

from vetlayer import scan as scan_module
from vetlayer.scan import CSV_COLUMNS, Entry, ScanOutputError, scan_servers

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

SUMMARY_COLUMNS = ",".join(CSV_COLUMNS)


@pytest.fixture(autouse=True)
def one_at_a_time(monkeypatch):
    """A run is interrupted after a known number of results when servers go one by one."""
    monkeypatch.setattr(scan_module, "CONCURRENCY", 1)


class Interrupted(Exception):
    pass


def tool(name):
    return {"name": name, "description": "", "inputSchema": {"type": "object"}}


def sessions(stub) -> int:
    return stub.methods.count("initialize")


@pytest.fixture
def shops():
    """Five answering stubs and the entries that name them, in list order."""
    with ExitStack() as stack:
        stubs = [stack.enter_context(stub_server("tools")) for _ in range(5)]
        for stub in stubs:
            stub.tools = [tool("list_tickets")]
        entries = [
            Entry(n, f"Shop {n}", f"{stub.origin}/mcp") for n, stub in enumerate(stubs, start=1)
        ]
        yield stubs, entries


def go(entries, out, **kwargs):
    defaults = {"environ": {}, "pause_s": 0}
    return anyio.run(partial(scan_servers, entries, Path(out), **(defaults | kwargs)))


def stop_after(count):
    seen = []

    def on_result(result):
        seen.append(result)
        if len(seen) == count:
            raise Interrupted

    return on_result


def interrupted_run(entries, out, count):
    with pytest.raises(BaseExceptionGroup) as caught:
        go(entries, out, on_result=stop_after(count))
    assert caught.group_contains(Interrupted)


def rows(out):
    with open(Path(out) / "summary.csv", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_servers(path: Path, entries) -> Path:
    lines = ["servers:"]
    for entry in entries:
        lines += [f"  - name: {json.dumps(entry.name)}", f"    url: {json.dumps(entry.url)}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --- resume ---------------------------------------------------------------------------------------


def test_a_resumed_run_contacts_each_server_once_over_both_runs(shops, tmp_path):
    stubs, entries = shops
    interrupted_run(entries, tmp_path, 2)
    assert [sessions(stub) for stub in stubs] == [1, 1, 0, 0, 0]
    results = go(entries, tmp_path, resume=True)
    assert [result.entry.index for result in results] == [3, 4, 5]
    assert [sessions(stub) for stub in stubs] == [1, 1, 1, 1, 1]
    assert [row["server"] for row in rows(tmp_path)] == [f"Shop {n}" for n in range(1, 6)]


def test_the_rows_of_the_first_run_are_kept_byte_for_byte(shops, tmp_path):
    _, entries = shops
    interrupted_run(entries, tmp_path, 2)
    before = (tmp_path / "summary.csv").read_bytes()
    go(entries, tmp_path, resume=True)
    assert (tmp_path / "summary.csv").read_bytes().startswith(before)


def test_a_resumed_run_with_nothing_left_contacts_nobody(shops, tmp_path):
    stubs, entries = shops
    go(entries, tmp_path)
    assert go(entries, tmp_path, resume=True) == []
    assert [sessions(stub) for stub in stubs] == [1] * 5
    assert len(rows(tmp_path)) == 5


@pytest.mark.parametrize("missing", [True, False])
def test_resume_with_a_missing_or_empty_directory_is_a_fresh_run(shops, tmp_path, missing):
    stubs, entries = shops
    out = tmp_path / "out"
    if not missing:
        out.mkdir()
    results = go(entries, out, resume=True)
    assert len(results) == 5
    assert [sessions(stub) for stub in stubs] == [1] * 5
    assert len(rows(out)) == 5


def test_resume_with_an_empty_summary_file_is_a_fresh_run(shops, tmp_path):
    stubs, entries = shops
    (tmp_path / "summary.csv").write_text("")
    go(entries, tmp_path, resume=True)
    assert [sessions(stub) for stub in stubs] == [1] * 5
    assert len(rows(tmp_path)) == 5


def test_an_entry_is_matched_by_its_url_as_the_summary_stores_it(tmp_path):
    entry = Entry(1, "Shop", "https://shop.example/mcp")
    row = dict.fromkeys(CSV_COLUMNS, "")
    row.update(server="Shop", url=scan_module.cell(entry.url), status="error")
    with open(tmp_path / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        writer.writerow([row[c] for c in CSV_COLUMNS])

    async def never(entry):
        raise AssertionError("contacted")

    assert go([entry], tmp_path, resume=True, lint_entry=never) == []


# --- the refusal ----------------------------------------------------------------------------------


def test_a_directory_with_results_is_refused_without_the_flag_and_nobody_is_contacted(
    shops, tmp_path
):
    stubs, entries = shops
    interrupted_run(entries, tmp_path, 2)
    before = (tmp_path / "summary.csv").read_bytes()
    counts = [sessions(stub) for stub in stubs]
    with pytest.raises(ScanOutputError) as refused:
        go(entries, tmp_path)
    assert "--resume" in str(refused.value)
    assert "a new --out directory" in str(refused.value)
    assert [sessions(stub) for stub in stubs] == counts
    assert (tmp_path / "summary.csv").read_bytes() == before


def test_the_cli_refuses_a_directory_with_results_in_one_line_and_exit_2(shops, tmp_path):
    stubs, entries = shops
    servers = write_servers(tmp_path / "servers.yaml", entries)
    out = tmp_path / "out"
    interrupted_run(entries, out, 1)
    counts = [stub.requests[:] for stub in stubs]
    result = invoke("scan", "--servers", str(servers), "--out", str(out))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.count("\n") == 1
    assert "--resume" in result.stderr and "a new --out directory" in result.stderr
    assert str(tmp_path) not in result.stderr
    assert [stub.requests for stub in stubs] == counts


@pytest.mark.parametrize("text", [SUMMARY_COLUMNS + "\n", SUMMARY_COLUMNS, ""])
@pytest.mark.parametrize("flag", [True, False])
def test_a_header_only_or_empty_summary_is_not_a_refusal(shops, tmp_path, text, flag):
    stubs, entries = shops
    (tmp_path / "summary.csv").write_text(text)
    go(entries, tmp_path, resume=flag)
    assert len(rows(tmp_path)) == 5
    assert [sessions(stub) for stub in stubs] == [1] * 5


@pytest.mark.parametrize("flag", [True, False])
def test_a_summary_with_other_columns_is_refused_with_or_without_the_flag(shops, tmp_path, flag):
    stubs, entries = shops
    (tmp_path / "summary.csv").write_text("a,b\n1,2\n")
    with pytest.raises(ScanOutputError, match="different columns"):
        go(entries, tmp_path, resume=flag)
    assert [sessions(stub) for stub in stubs] == [0] * 5
    assert (tmp_path / "summary.csv").read_text() == "a,b\n1,2\n"


# --- a torn last line -----------------------------------------------------------------------------


def torn(out: Path, how: str) -> bytes:
    """Damage the last row of a finished run; the bytes before it are returned."""
    data = (out / "summary.csv").read_bytes()
    body = data.rstrip(b"\n")
    start = body.rindex(b"\n") + 1
    if how == "cut":
        (out / "summary.csv").write_bytes(data[: start + 20])
    elif how == "short":
        (out / "summary.csv").write_bytes(
            data[:start] + b",".join(body[start:].split(b",")[:5]) + b"\n"
        )
    elif how == "quote":
        (out / "summary.csv").write_bytes(data[:start] + b'Shop 3,"https://x\n')
    return data[:start]


@pytest.mark.parametrize("how", ["cut", "short", "quote"])
def test_a_torn_last_line_is_dropped_and_its_server_is_scanned_again(shops, tmp_path, how):
    stubs, entries = shops
    go(entries[:3], tmp_path)
    kept = torn(tmp_path, how)
    results = go(entries, tmp_path, resume=True)
    assert [result.entry.index for result in results] == [3, 4, 5]
    assert [sessions(stub) for stub in stubs] == [1, 1, 2, 1, 1]
    data = (tmp_path / "summary.csv").read_bytes()
    assert data.startswith(kept)
    assert [row["server"] for row in rows(tmp_path)] == [f"Shop {n}" for n in range(1, 6)]
    assert b"https://x" not in data


def test_a_complete_last_row_is_never_taken_for_a_torn_one(shops, tmp_path):
    stubs, entries = shops
    go(entries[:3], tmp_path)
    before = (tmp_path / "summary.csv").read_bytes()
    go(entries, tmp_path, resume=True)
    assert (tmp_path / "summary.csv").read_bytes().startswith(before)
    assert [sessions(stub) for stub in stubs] == [1] * 5


def test_a_torn_last_line_without_the_flag_is_refused_and_left_alone(shops, tmp_path):
    stubs, entries = shops
    go(entries[:3], tmp_path)
    torn(tmp_path, "cut")
    damaged = (tmp_path / "summary.csv").read_bytes()
    with pytest.raises(ScanOutputError, match="--resume"):
        go(entries, tmp_path)
    assert (tmp_path / "summary.csv").read_bytes() == damaged


# --- directory names ------------------------------------------------------------------------------


def test_a_resumed_run_gives_each_server_the_directory_the_first_run_would_have(tmp_path):
    with stub_server("tools") as stub:
        stub.tools = [tool("list_tickets")]
        entries = [
            Entry(1, "A", f"{stub.origin}/a"),
            Entry(2, "B", f"{stub.origin}/b"),
            Entry(3, "C", f"{stub.origin}/c"),
        ]
        go(entries, tmp_path / "whole")
        interrupted_run(entries, tmp_path / "split", 1)
        go(entries, tmp_path / "split", resume=True)
    whole = [(row["server"], row["directory"]) for row in rows(tmp_path / "whole")]
    split = [(row["server"], row["directory"]) for row in rows(tmp_path / "split")]
    assert split == whole
    assert len({directory for _, directory in split}) == 3


def test_a_resumed_run_never_writes_into_a_directory_another_url_names(tmp_path):
    entry = Entry(1, "Shop", "https://shop.example/mcp")
    other = scan_module.cell("https://other.example/mcp")
    taken = scan_module.directory_names([entry.url])[0]
    marker = tmp_path / taken / "report.json"
    marker.parent.mkdir()
    marker.write_text("another server's report")
    row = dict.fromkeys(CSV_COLUMNS, "")
    row.update(server="Other", url=other, status="ok", directory=taken)
    with open(tmp_path / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        writer.writerow([row[c] for c in CSV_COLUMNS])

    async def answers(entry):
        return scan_module.Outcome("ok", report_text="{}", columns={"tools": "0"})

    go([entry], tmp_path, resume=True, lint_entry=answers)
    new = rows(tmp_path)[1]
    assert new["directory"] not in ("", taken)
    assert (tmp_path / new["directory"] / "report.json").read_text() == "{}"
    assert marker.read_text() == "another server's report"


# --- the command ----------------------------------------------------------------------------------


def test_the_tally_counts_every_row_and_says_how_many_this_run_added(shops, tmp_path):
    stubs, entries = shops
    servers = write_servers(tmp_path / "servers.yaml", entries)
    out = tmp_path / "out"
    interrupted_run(entries, out, 2)
    result = invoke("scan", "--servers", str(servers), "--out", str(out), "--resume")
    assert result.exit_code == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 4
    assert lines[-1] == (
        "5 servers: 5 ok, 0 auth_required, 0 unreachable, 0 compressed, 0 error (3 in this run)"
    )
    assert [sessions(stub) for stub in stubs] == [1] * 5


def test_a_resume_with_nothing_to_do_prints_the_tally_and_exits_0(shops, tmp_path):
    _, entries = shops
    servers = write_servers(tmp_path / "servers.yaml", entries)
    out = tmp_path / "out"
    go(entries, out)
    result = invoke("scan", "--servers", str(servers), "--out", str(out), "--resume")
    assert result.exit_code == 0
    assert result.stdout == (
        "5 servers: 5 ok, 0 auth_required, 0 unreachable, 0 compressed, 0 error (0 in this run)\n"
    )


def test_the_same_command_line_serves_the_first_start(shops, tmp_path):
    _, entries = shops
    servers = write_servers(tmp_path / "servers.yaml", entries)
    result = invoke("scan", "--servers", str(servers), "--out", str(tmp_path / "new"), "--resume")
    assert result.exit_code == 0
    assert result.stdout.splitlines()[-1].endswith("(5 in this run)")


def test_the_help_text_names_the_flag_and_the_refusal():
    result = invoke("scan", "--help")
    assert "--resume" in result.stdout
    assert "new" in result.stdout


# --- the same server under another spelling -------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("https://Shop.example/mcp", "https://shop.example/mcp"),
        ("https://shop.example:443/mcp", "https://shop.example/mcp"),
        ("https://shop.example", "https://shop.example/"),
        ("http://shop.example:80/mcp", "http://SHOP.example/mcp"),
    ],
)
def test_a_url_spelled_another_way_is_the_same_server_on_resume(first, second, tmp_path):
    calls = []

    async def reader(entry):
        calls.append(entry.url)
        return scan_module.Outcome("error", message="x", kind="error")

    go([Entry(1, "Shop", first)], tmp_path, lint_entry=reader)
    assert go([Entry(1, "Shop", second)], tmp_path, lint_entry=reader, resume=True) == []
    assert calls == [first]


def test_a_row_whose_url_cannot_be_parsed_does_not_stop_a_resume(tmp_path):
    with open(tmp_path / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for url in ("not a url", "https://shop.example:99999/mcp", "ftp://old.example/x", ""):
            row = dict.fromkeys(CSV_COLUMNS, "")
            row.update(server="Old", url=url, status="error")
            writer.writerow([row[c] for c in CSV_COLUMNS])
    calls = []

    async def reader(entry):
        calls.append(entry.url)
        return scan_module.Outcome("error", message="x", kind="error")

    go([Entry(1, "New", "https://new.example/mcp")], tmp_path, lint_entry=reader, resume=True)
    assert calls == ["https://new.example/mcp"]
    assert len(rows(tmp_path)) == 5


def test_a_directory_named_by_a_row_of_another_spelling_is_still_taken(tmp_path):
    entry = Entry(1, "Shop", "https://shop.example/mcp")
    taken = scan_module.directory_names([entry.url])[0]
    (tmp_path / taken).mkdir()
    (tmp_path / taken / "report.json").write_text("other")
    row = dict.fromkeys(CSV_COLUMNS, "")
    row.update(server="Other", url="https://other.example/mcp", status="ok", directory=taken)
    with open(tmp_path / "summary.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        writer.writerow([row[c] for c in CSV_COLUMNS])

    async def answers(entry):
        return scan_module.Outcome("ok", report_text="{}", columns={"tools": "0"})

    go([entry], tmp_path, resume=True, lint_entry=answers)
    assert rows(tmp_path)[1]["directory"] != taken
    assert (tmp_path / taken / "report.json").read_text() == "other"


# --- a last row cut inside a character ------------------------------------------------------------


def test_a_last_row_cut_inside_a_multi_byte_character_is_dropped_like_any_torn_row(tmp_path):
    entries = [Entry(n, f"Caf\u00e9 {n}", f"https://s{n}.example/mcp") for n in range(1, 4)]
    calls = []

    async def reader(entry):
        calls.append(entry.index)
        return scan_module.Outcome("error", message="x", kind="error")

    go(entries, tmp_path, lint_entry=reader)
    data = (tmp_path / "summary.csv").read_bytes()
    start = data.rstrip(b"\n").rindex(b"\n") + 1
    cut = data.index(b"\xc3", start) + 1
    (tmp_path / "summary.csv").write_bytes(data[:cut])
    kept = data[:start]
    go(entries, tmp_path, lint_entry=reader, resume=True)
    assert calls == [1, 2, 3, 3]
    assert (tmp_path / "summary.csv").read_bytes().startswith(kept)
    assert len(rows(tmp_path)) == 3


def test_a_header_cut_inside_a_character_is_a_summary_with_other_columns(tmp_path):
    (tmp_path / "summary.csv").write_bytes(b"server,url\xc3")
    with pytest.raises(ScanOutputError, match="different columns"):
        go([], tmp_path, resume=True, lint_entry=None)
