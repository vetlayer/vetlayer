"""The settle step of the outage guard, with fake readers: held results, pacing and slots."""

import csv
import time
from functools import partial
from pathlib import Path

import anyio
import pytest

from vetlayer import scan as scan_module
from vetlayer.scan import ConnectionDownError, Entry, Outcome, scan_servers

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

U = Outcome("unreachable", message="No connection.", kind="unreachable")
OK = Outcome("ok", report_text="{}", columns={"tools": "0"})
ERR = Outcome("error", message="x", kind="error")


def rows(out):
    with open(Path(out) / "summary.csv", encoding="utf-8", newline="") as h:
        return list(csv.DictReader(h))


def run(entries, out, lint, check, **kw):
    kw.setdefault("domain_pause_s", 0)
    return anyio.run(
        partial(
            scan_servers,
            entries,
            Path(out),
            environ={},
            lint_entry=lint,
            check_connection=check,
            **kw,
        )
    )


def ents(n, dom=lambda i: f"d{i}"):
    return [Entry(i, f"S{i}", f"https://h.{dom(i)}.example/m") for i in range(1, n + 1)]


class Gate:
    """Entries that wait on it are in flight until the connection check has been started."""

    def __init__(self):
        self.open = False

    async def wait(self):
        while not self.open:
            await anyio.sleep(0)


class Check:
    def __init__(self, answers, delay=0.0, gate=None):
        self.answers, self.delay, self.calls, self.gate = list(answers), delay, 0, gate

    async def __call__(self):
        self.calls += 1
        if self.gate is not None:
            self.gate.open = True
        await anyio.sleep(self.delay)
        return self.answers.pop(0)


def test_retry_pause_entry_reached_after_check_overturns(tmp_path):
    gate = Gate()

    # entry 1: fails to connect, pauses, then answers (its retry), finishing well after check
    async def lint(e):
        if e.index == 1:
            await gate.wait()
            return OK
        await anyio.sleep(0.001)
        return U

    check = Check([False], delay=0.05, gate=gate)
    run(ents(30), tmp_path, lint, check)
    r = rows(tmp_path)
    assert len(r) == 30 and len({x["url"] for x in r}) == 30
    assert (tmp_path / "h.d1.example" / "report.json").is_file()


def test_second_streak_after_overturn_takes_back_only_the_tail(tmp_path):
    gate = Gate()
    # Held at the first stop: [reached 2, unreachable 3,4]. Then everything is unreachable.
    snap = {}

    async def lint(e):
        if e.index == 1:
            await gate.wait()
            return OK
        if e.index in (2, 3):
            await gate.wait()
            return U
        await anyio.sleep(0.001)
        return U

    def on_result(res):
        if res.entry.index == 1:
            snap["after_ok"] = (tmp_path / "summary.csv").read_bytes()

    check = Check([False, False], delay=0.01, gate=gate)
    with pytest.raises(ConnectionDownError):
        run(ents(60), tmp_path, lint, check, on_result=on_result)
    assert check.calls == 2
    assert (tmp_path / "summary.csv").read_bytes() == snap["after_ok"]


def test_list_exhausted_while_held(tmp_path):
    gate = Gate()

    async def lint(e):
        if e.index == 21:
            await gate.wait()
            return ERR
        await anyio.sleep(0.001)
        return U

    # 21 entries: 20 unreachable finish first, 21 held, reached -> overturn and end.
    run(ents(21, dom=lambda i: f"d{i}"), tmp_path, lint, Check([False], gate=gate))
    assert len(rows(tmp_path)) == 21


def test_write_error_on_held_row(tmp_path, monkeypatch):
    gate = Gate()

    async def lint(e):
        if e.index in (1, 2):
            await gate.wait()
            return OK
        await anyio.sleep(0.001)
        return U

    real = scan_module._store

    def store(outcome, directory):
        if directory.name == "h.d1.example":
            raise scan_module._write_failure()
        return real(outcome, directory)

    monkeypatch.setattr(scan_module, "_store", store)
    with pytest.raises(scan_module.ScanOutputError):
        run(ents(30), tmp_path, lint, Check([False], gate=gate))
    assert rows(tmp_path) is not None


def test_pacing_of_held_entry(tmp_path):
    gate = Gate()
    # Entry 1 and entry 30 share a domain; entry 1 is held; 30 must start >= end(1)+pause.
    times = {}

    async def lint(e):
        times.setdefault(e.index, [time.monotonic()])
        if e.index == 1:
            await gate.wait()
            times[1].append(time.monotonic())
            return OK
        await anyio.sleep(0.001)
        times[e.index].append(time.monotonic())
        return U

    run(
        ents(30, dom=lambda i: "same" if i in (1, 30) else f"d{i}"),
        tmp_path,
        lint,
        Check([False], delay=0.05, gate=gate),
        domain_pause_s=0.3,
    )
    assert times[30][0] >= times[1][1] + 0.3 - 0.01


def test_max_in_flight(tmp_path):
    live = {"n": 0, "max": 0}

    async def lint(e):
        live["n"] += 1
        live["max"] = max(live["max"], live["n"])
        await anyio.sleep(0.01 if e.index % 7 else 0.15)
        live["n"] -= 1
        return OK if e.index % 7 == 0 else U

    run(ents(200), tmp_path, lint, Check([False] * 50, delay=0.02))
    assert live["max"] <= 4
    assert len(rows(tmp_path)) == 200
