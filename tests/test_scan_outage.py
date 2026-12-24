"""The outage guard: a run of connection failures makes the scan check the machine's own link.

The servers are replaced by functions and the check by a fake; the real check is tried only
against sockets on 127.0.0.1.
"""

import csv
import os
import socket
import tempfile
from functools import partial
from pathlib import Path

import anyio
import pytest
from conftest import PROXY_VARIABLES
from test_cli import invoke
from url_servers import closed_port, stub_server

from vetlayer import scan as scan_module
from vetlayer.scan import (
    CHECK_HOSTS,
    OUTAGE_STREAK,
    ConnectionDownError,
    Entry,
    Outcome,
    connection_is_up,
    scan_servers,
)
from vetlayer.surface import SurfaceError

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

FAILS = {"unreachable": ("unreachable", "unreachable"), "timeout": ("unreachable", "timeout")}


def outcome(word: str) -> Outcome:
    if word in FAILS:
        status, kind = FAILS[word]
        return Outcome(status, message="No connection.", kind=kind)
    if word in ("error", "auth_required", "compressed"):
        kinds = {"error": "error", "auth_required": "auth", "compressed": "compressed"}
        return Outcome(word, message="Answered.", kind=kinds[word])
    return Outcome("ok", report_text="{}", columns={"tools": "0"})


class Reader:
    """A reader that answers each entry with the word its script gives (`ok` by default)."""

    def __init__(self, script: dict[int, str], default: str = "ok") -> None:
        self.script, self.default = script, default
        self.calls: list[int] = []

    async def __call__(self, entry: Entry) -> Outcome:
        self.calls.append(entry.index)
        await anyio.sleep(0)
        return outcome(self.script.get(entry.index, self.default))


class Check:
    def __init__(self, up: bool) -> None:
        self.up, self.calls = up, 0

    async def __call__(self) -> bool:
        self.calls += 1
        return self.up


def entries_for(count: int) -> list[Entry]:
    return [Entry(n, f"Server {n}", f"https://h{n}.d{n}.example/mcp") for n in range(1, count + 1)]


def go(entries, out, reader, check, **kwargs):
    return anyio.run(
        partial(
            scan_servers,
            entries,
            Path(out),
            **({"environ": {}} | kwargs),
            lint_entry=reader,
            check_connection=check,
        )
    )


def rows(out):
    with open(Path(out) / "summary.csv", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def fails(first: int, last: int, word: str = "unreachable") -> dict[int, str]:
    return {n: word for n in range(first, last + 1)}


@pytest.fixture
def one_at_a_time(monkeypatch):
    monkeypatch.setattr(scan_module, "CONCURRENCY", 1)


# --- the constants and the kind -------------------------------------------------------------------


def test_the_streak_and_the_hosts_are_the_documented_ones():
    assert OUTAGE_STREAK == 20
    assert CHECK_HOSTS == ("one.one.one.one", "dns.google")


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("unreachable", "unreachable"),
        ("timeout", "unreachable"),
        ("auth", "auth_required"),
        ("compressed", "compressed"),
        ("error", "error"),
    ],
)
def test_an_outcome_keeps_the_kind_of_the_failure(kind, status, monkeypatch):
    async def fake_read(url, *, headers=(), timeout_s=30.0):
        raise SurfaceError("Failed.", kind=kind)

    monkeypatch.setattr(scan_module, "read_url", fake_read)
    found = anyio.run(
        partial(
            scan_module._lint_entry,
            Entry(1, "s", "https://a.example/m"),
            {},
            1.0,
            0,
            0,
            False,
        )
    )
    assert (found.status, found.kind) == (status, kind)


# --- the guard ------------------------------------------------------------------------------------


def test_a_streak_with_the_link_down_stops_the_run_and_takes_back_exactly_those_rows(
    one_at_a_time, tmp_path
):
    snapshots: list[bytes] = []
    reader = Reader({**fails(6, 40)})
    check = Check(up=False)

    def on_result(result):
        if result.entry.index == 5:
            snapshots.append((tmp_path / "summary.csv").read_bytes())

    with pytest.raises(ConnectionDownError) as stopped:
        go(entries_for(60), tmp_path, reader, check, on_result=on_result)
    assert (stopped.value.added, stopped.value.taken_back) == (5, 20)
    assert check.calls == 1
    assert reader.calls == list(range(1, 26))
    assert (tmp_path / "summary.csv").read_bytes() == snapshots[0]
    assert [row["server"] for row in rows(tmp_path)] == [f"Server {n}" for n in range(1, 6)]
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == ["summary.csv"]


def test_the_rows_are_taken_back_by_replacing_the_file(one_at_a_time, tmp_path, monkeypatch):
    replaced = []
    real = scan_module.os.replace
    monkeypatch.setattr(
        scan_module.os, "replace", lambda a, b: (replaced.append((Path(a), Path(b))), real(a, b))
    )
    with pytest.raises(ConnectionDownError):
        go(entries_for(25), tmp_path, Reader({}, default="unreachable"), Check(up=False))
    [(temp, target)] = replaced
    assert temp.parent == target.parent == tmp_path
    assert target.name == "summary.csv"


def test_a_resume_after_a_stop_scans_the_taken_back_entries_and_the_rest_once_each(
    one_at_a_time, tmp_path
):
    entries = entries_for(50)
    script = fails(6, 40)
    first, second = Reader(script), Reader({})
    with pytest.raises(ConnectionDownError):
        go(entries, tmp_path, first, Check(up=False))
    results = go(entries, tmp_path, second, Check(up=True), resume=True)
    assert second.calls == list(range(6, 51))
    assert len(results) == 45
    assert [row["server"] for row in rows(tmp_path)] == [f"Server {n}" for n in range(1, 51)]
    assert sorted(first.calls[:5] + second.calls) == list(range(1, 51))


def test_a_streak_with_the_link_up_goes_on_and_keeps_every_row(one_at_a_time, tmp_path):
    reader = Reader(fails(1, 20))
    check = Check(up=True)
    results = go(entries_for(30), tmp_path, reader, check)
    assert check.calls == 1
    assert len(results) == len(rows(tmp_path)) == 30
    assert reader.calls == list(range(1, 31))


def test_the_next_check_comes_after_another_full_streak(one_at_a_time, tmp_path):
    check = Check(up=True)
    go(entries_for(45), tmp_path, Reader(fails(1, 40)), check)
    assert check.calls == 2
    check = Check(up=True)
    go(entries_for(45), tmp_path / "other", Reader(fails(1, 39)), check)
    assert check.calls == 1
    assert len(rows(tmp_path / "other")) == 45


def test_nineteen_failures_an_answer_and_nineteen_more_never_call_the_check(
    one_at_a_time, tmp_path
):
    check = Check(up=False)
    script = {**fails(1, 19), **fails(21, 39)}
    results = go(entries_for(39), tmp_path, Reader(script), check)
    assert check.calls == 0
    assert len(results) == 39


def test_an_answer_that_reached_the_server_breaks_the_streak_whatever_it_said(
    one_at_a_time, tmp_path
):
    for index, word in enumerate(["error", "ok"]):
        check = Check(up=False)
        script = {**fails(1, 19), 20: word, **fails(21, 39)}
        go(entries_for(39), tmp_path / str(index), Reader(script), check)
        assert check.calls == 0


def test_an_error_does_not_count_and_a_timeout_does(one_at_a_time, tmp_path):
    check = Check(up=False)
    script = {**fails(1, 10, "timeout"), **fails(11, 19), 20: "error"}
    go(entries_for(25), tmp_path / "a", Reader(script, default="ok"), check)
    assert check.calls == 0
    mixed = {n: ("timeout" if n % 2 else "unreachable") for n in range(1, 21)}
    with pytest.raises(ConnectionDownError):
        go(entries_for(25), tmp_path / "b", Reader(mixed), check)
    assert check.calls == 1


def test_a_stop_starts_no_further_entry_and_leaves_none_in_flight_with_a_row(tmp_path):
    reader = Reader({}, default="unreachable")
    with pytest.raises(ConnectionDownError) as stopped:
        go(entries_for(200), tmp_path, reader, Check(up=False))
    assert (stopped.value.added, stopped.value.taken_back) == (0, 20)
    assert len(reader.calls) <= OUTAGE_STREAK + scan_module.CONCURRENCY
    assert rows(tmp_path) == []


# --- the command ----------------------------------------------------------------------------------


def servers_file(path: Path, urls) -> Path:
    lines = ["servers:"]
    for number, url in enumerate(urls, start=1):
        lines += [f"  - name: Shop {number}", f"    url: {url}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_the_command_stops_with_exit_3_and_one_line_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_module, "RETRY_PAUSE_S", 0)
    monkeypatch.setattr(scan_module, "CONCURRENCY", 1)
    state = {"up": False, "calls": 0}

    async def fake_check():
        state["calls"] += 1
        return state["up"]

    monkeypatch.setattr(scan_module, "connection_is_up", fake_check)
    with stub_server("tools") as good, closed_port() as port:
        good.tools = [
            {"name": "list_tickets", "description": "", "inputSchema": {"type": "object"}}
        ]
        urls = [f"{good.origin}/mcp"] + [f"http://127.0.0.1:{port}/m{n}" for n in range(24)]
        servers = servers_file(tmp_path / "servers.yaml", urls)
        out = tmp_path / "out"
        stopped = invoke("scan", "--servers", str(servers), "--out", str(out))
        assert stopped.exit_code == 3
        assert stopped.stderr.splitlines()[-1] == (
            "vetlayer: the connection of this machine looks down: stopped after 1 results; "
            "the last 20 were taken back. Run the same command with --resume."
        )
        assert "Traceback" not in stopped.stderr
        assert [row["server"] for row in rows(out)] == ["Shop 1"]
        state["up"] = True
        again = invoke("scan", "--servers", str(servers), "--out", str(out), "--resume")
        assert again.exit_code == 0, again.stderr
        assert again.stdout.splitlines()[-1].startswith(
            "25 servers: 1 ok, 0 auth_required, 24 unre"
        )
        assert again.stdout.splitlines()[-1].endswith("(24 in this run)")
        assert good.methods.count("initialize") == 1
    assert state["calls"] == 2


def test_the_help_text_documents_exit_code_3():
    result = invoke("scan", "--help")
    text = " ".join(result.stdout.split())
    assert "and 3 when the connection of this machine is down" in text


# --- the real check, against this machine only ----------------------------------------------------


def up(*hosts, port, timeout_s=2.0) -> bool:
    return anyio.run(partial(connection_is_up, hosts, port, timeout_s))


def test_the_check_is_up_when_a_host_accepts_a_connection():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        assert up("127.0.0.1", port=listener.getsockname()[1]) is True


def test_the_check_sends_nothing_after_the_handshake():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(5)
        assert up("127.0.0.1", port=listener.getsockname()[1]) is True
        connection, _ = listener.accept()
        with connection:
            connection.settimeout(5)
            assert connection.recv(1024) == b""


def test_the_check_is_down_when_nothing_listens_or_the_name_does_not_resolve():
    with closed_port() as port:
        assert up("127.0.0.1", port=port) is False
        assert up("no-such-host.invalid", port=port) is False
        assert up(port=port) is False


def test_the_check_is_up_when_one_of_two_hosts_connects():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert up("no-such-host.invalid", "127.0.0.1", port=port) is True
        assert up("127.0.0.1", "no-such-host.invalid", port=port) is True


def test_the_check_gives_each_host_a_bounded_time(monkeypatch):
    seen = []

    async def slow(host, port):
        seen.append(host)
        await anyio.sleep(30)

    monkeypatch.setattr(scan_module.anyio, "connect_tcp", slow)
    assert up("a.invalid", "b.invalid", port=1, timeout_s=0.05) is False
    assert seen == ["a.invalid", "b.invalid"]


# --- answers that arrive while the check runs -----------------------------------------------------


class SlowReader:
    """Entry `slow` answers with `word` once the check has started; the others get `rest`."""

    def __init__(self, slow=1, word="ok", rest="unreachable") -> None:
        self.slow, self.word, self.rest = slow, word, rest
        self.released = False
        self.calls: list[int] = []

    async def __call__(self, entry: Entry) -> Outcome:
        self.calls.append(entry.index)
        if entry.index == self.slow:
            while not self.released:
                await anyio.sleep(0)
            return outcome(self.word)
        await anyio.sleep(0)
        return outcome(self.rest)


class SlowCheck:
    def __init__(self, up: bool, delay: float = 0.05, reader=None) -> None:
        self.up, self.delay, self.reader = up, delay, reader
        self.calls = 0
        self.started_before = self.started_after = None

    async def __call__(self) -> bool:
        self.calls += 1
        self.started_before = len(self.reader.calls) if self.reader else None
        if self.reader:
            self.reader.released = True
        await anyio.sleep(self.delay)
        self.started_after = len(self.reader.calls) if self.reader else None
        return self.up


def long_entries():
    return [Entry(n, f"S{n}", f"https://h.d{n}.example/m") for n in range(1, 40)]


@pytest.mark.parametrize("word", ["ok", "auth_required", "error", "compressed"])
def test_a_server_that_answers_during_the_check_keeps_its_row_and_overturns_the_stop(
    word, tmp_path
):
    reader = SlowReader(word=word)
    check = SlowCheck(up=False, reader=reader)
    results = go(long_entries(), tmp_path, reader, check)
    assert check.calls == 1
    assert len(results) == len(rows(tmp_path)) == 39
    assert {row["server"]: row["status"] for row in rows(tmp_path)}["S1"] == word
    if word == "ok":
        assert (tmp_path / "h.d1.example" / "report.json").is_file()
    again = SlowReader()
    assert go(long_entries(), tmp_path, again, Check(up=True), resume=True) == []
    assert reader.calls.count(1) == 1 and again.calls == []


def test_an_answer_that_was_in_flight_is_not_contacted_again_after_a_stop_that_stands(tmp_path):
    reader = SlowReader(word="ok")
    go(long_entries(), tmp_path, reader, SlowCheck(up=False, reader=reader))
    after = SlowReader(slow=0, rest="ok")
    go(long_entries(), tmp_path, after, Check(up=True), resume=True)
    assert reader.calls.count(1) == 1
    assert 1 not in after.calls


def test_a_stop_with_everything_in_flight_also_failing_leaves_those_without_a_row(tmp_path):
    reader = SlowReader(word="unreachable")
    check = SlowCheck(up=False, reader=reader)
    with pytest.raises(ConnectionDownError) as stopped:
        go(long_entries(), tmp_path, reader, check)
    assert stopped.value.added == 0
    assert rows(tmp_path) == []
    assert [p.name for p in tmp_path.iterdir()] == ["summary.csv"]
    started = list(reader.calls)
    again = Reader({}, default="ok")
    go(long_entries(), tmp_path, again, Check(up=True), resume=True)
    assert sorted(again.calls) == list(range(1, 40))
    assert len(rows(tmp_path)) == 39
    assert set(started) <= set(again.calls)


def test_nothing_new_starts_between_the_streak_and_the_verdict(tmp_path):
    reader = SlowReader(word="unreachable")
    check = SlowCheck(up=False, reader=reader)
    with pytest.raises(ConnectionDownError):
        go(long_entries(), tmp_path, reader, check)
    assert check.started_before == check.started_after
    check = SlowCheck(up=True, reader=reader)
    reader.calls.clear()
    go(long_entries(), tmp_path / "up", reader, check)
    assert check.started_before == check.started_after


def test_the_take_back_offset_is_exact_when_rows_finish_during_the_check(tmp_path):
    seen: list[bytes] = []
    counts: list[int] = []
    reader = Reader({n: "unreachable" for n in range(6, 60)})

    def on_result(result):
        if result.entry.index == 5:
            seen.append((tmp_path / "summary.csv").read_bytes())

    class Counting(SlowCheck):
        async def __call__(self):
            counts.append(len(rows(tmp_path)))
            found = await super().__call__()
            counts.append(len(rows(tmp_path)))
            return found

    check = Counting(up=False, delay=0.1)
    with pytest.raises(ConnectionDownError) as stopped:
        go(entries_for(60), tmp_path, reader, check, on_result=on_result)
    assert counts[0] == counts[1] == 5 + 20
    assert stopped.value.added == 5
    assert (tmp_path / "summary.csv").read_bytes() == seen[0]
    assert len(rows(tmp_path)) == 5


# --- behind a proxy -------------------------------------------------------------------------------


def test_no_proxy_variable_of_the_shell_is_visible_to_a_test():
    assert [k for k in os.environ if k.upper() in PROXY_VARIABLES] == []


@pytest.mark.parametrize(
    "name", ["HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "Https_Proxy", "All_proxy"]
)
def test_behind_a_proxy_the_guard_does_not_check_and_goes_on(name, tmp_path):
    check = Check(up=False)
    reader = Reader({}, default="unreachable")
    results = go(
        entries_for(25), tmp_path, reader, check, environ={name: "http://proxy.example:3128"}
    )
    assert check.calls == 0
    assert len(results) == len(rows(tmp_path)) == 25


@pytest.mark.parametrize("environ", [{}, {"HTTPS_PROXY": ""}, {"HTTP_PROXY": "http://p.example"}])
def test_without_a_proxy_for_https_the_guard_checks(environ, tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    check = Check(up=False)
    with pytest.raises(ConnectionDownError):
        go(entries_for(25), tmp_path, Reader({}, default="unreachable"), check, environ=environ)
    assert check.calls == 1


# --- the replacement of the file and the check's own cleanup --------------------------------------


def test_the_new_summary_is_synced_before_it_replaces_the_old_one(
    one_at_a_time, tmp_path, monkeypatch
):
    events = []
    real_fsync, real_replace = scan_module.os.fsync, scan_module.os.replace
    monkeypatch.setattr(
        scan_module.os, "fsync", lambda fd: (events.append("fsync"), real_fsync(fd))
    )
    monkeypatch.setattr(
        scan_module.os, "replace", lambda a, b: (events.append("replace"), real_replace(a, b))
    )
    with pytest.raises(ConnectionDownError):
        go(entries_for(25), tmp_path, Reader({}, default="unreachable"), Check(up=False))
    assert "fsync" in events and "replace" in events
    assert events.index("fsync") < events.index("replace")


def test_an_error_while_closing_the_connection_counts_as_no_answer(monkeypatch):
    class Stream:
        async def aclose(self):
            raise OSError("closing failed")

    async def connect(host, port):
        return Stream()

    monkeypatch.setattr(scan_module.anyio, "connect_tcp", connect)
    assert up("a.invalid", port=1) is False


def test_the_lookup_guard_records_a_name_outside_this_machine(no_outside_lookup):
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("outside-host.example", 443)
    assert no_outside_lookup.offenders == ["outside-host.example"]
    no_outside_lookup.offenders.clear()


def test_the_lookup_guard_records_a_connection_to_an_address_outside_this_machine(
    no_outside_lookup,
):
    with socket.socket() as outside:
        assert outside.connect_ex(("192.0.2.1", 9)) != 0
        with pytest.raises(OSError):
            outside.connect(("192.0.2.2", 9))
    assert no_outside_lookup.connections == ["192.0.2.1", "192.0.2.2"]
    no_outside_lookup.connections.clear()


def test_the_lookup_guard_lets_loopback_and_unix_sockets_through(no_outside_lookup):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with socket.socket() as client:
            client.connect(listener.getsockname())
    with tempfile.TemporaryDirectory() as short, socket.socket(socket.AF_UNIX) as unix:
        unix.bind(f"{short}/s")
        unix.listen()
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(f"{short}/s")
    assert no_outside_lookup.connections == []
