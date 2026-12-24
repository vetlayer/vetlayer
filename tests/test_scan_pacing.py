"""Pacing: one connection at a time to a domain, a pause between them, four in flight overall.

Time is virtual and the servers are replaced by functions; nothing here touches a network.
"""

import csv
import heapq
import sys
from collections import defaultdict
from functools import partial
from pathlib import Path

import anyio
import pytest

from vetlayer import scan as scan_module
from vetlayer.scan import (
    CONCURRENCY,
    DOMAIN_PAUSE_S,
    Entry,
    Outcome,
    domain_of,
    scan_servers,
)
from vetlayer.surface import Surface, SurfaceError, Tool

PAUSE = DOMAIN_PAUSE_S
LINES_PER_ENTRY_BOUND = 220

pytestmark = pytest.mark.usefixtures("no_outside_lookup")


class VirtualTime:
    """A monotonic clock and a sleep whose time passes only when every task is waiting.

    The driver lets the other tasks run for a number of turns of the event loop before it moves
    time on; the tasks of these tests do no input or output, so they are all waiting by then.
    """

    def __init__(self) -> None:
        self.now = 0.0
        self._sleepers: list[tuple[float, int, anyio.Event]] = []
        self._count = 0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        await anyio.sleep(0)
        if seconds <= 0:
            return
        event = anyio.Event()
        self._count += 1
        heapq.heappush(self._sleepers, (self.now + seconds, self._count, event))
        await event.wait()

    async def drive(self) -> None:
        while True:
            for _ in range(25):
                await anyio.sleep(0)
            if self._sleepers:
                when, _, event = heapq.heappop(self._sleepers)
                self.now = max(self.now, when)
                event.set()


class Timeline:
    """A reader that takes `duration(entry)` seconds and records when it started and ended."""

    def __init__(self, virtual: VirtualTime, duration=lambda entry: 1.0) -> None:
        self.virtual = virtual
        self.duration = duration
        self.spans: list[tuple[str, float, float, Entry]] = []
        self.running = 0
        self.peak = 0

    async def __call__(self, entry: Entry) -> Outcome:
        start = self.virtual.now
        self.running += 1
        self.peak = max(self.peak, self.running)
        await self.virtual.sleep(self.duration(entry))
        self.running -= 1
        self.spans.append((domain_of(entry.url), start, self.virtual.now, entry))
        return Outcome("error", message="x")

    def by_domain(self) -> dict[str, list[tuple[float, float, Entry]]]:
        found = defaultdict(list)
        for domain, start, end, entry in sorted(self.spans, key=lambda s: s[1]):
            found[domain].append((start, end, entry))
        return found

    def start_of(self, index: int) -> float:
        return next(start for _, start, _, entry in self.spans if entry.index == index)


def entries_for(*urls):
    return [Entry(n, f"Server {n}", url) for n, url in enumerate(urls, start=1)]


def run_virtual(entries, out, duration=lambda entry: 1.0, **kwargs):
    virtual = VirtualTime()
    reader = Timeline(virtual, duration)

    async def main():
        async with anyio.create_task_group() as group:
            group.start_soon(virtual.drive)
            results = await scan_servers(
                entries,
                Path(out),
                environ={},
                pause_s=2.0,
                lint_entry=reader,
                monotonic=virtual.monotonic,
                sleep=virtual.sleep,
                **kwargs,
            )
            group.cancel_scope.cancel()
        return results

    return anyio.run(main), reader, virtual


# --- the domain -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "domain"),
    [
        ("https://api.shop.example.com/mcp", "example.com"),
        ("https://Shop.Example.COM:8443/mcp", "example.com"),
        ("https://example.com/mcp", "example.com"),
        ("https://example.com./mcp", "example.com"),
        ("https://a.b.shop.co.uk/mcp", "co.uk"),
        ("http://localhost:3000/mcp", "localhost"),
        ("http://LocalHost/mcp", "localhost"),
        ("http://127.0.0.1:8080/mcp", "127.0.0.1"),
        ("http://10.0.0.5/mcp", "10.0.0.5"),
        ("http://[::1]:8080/mcp", "::1"),
        ("http://[2001:DB8::7]/mcp", "2001:db8::7"),
        ("http://2130706433/mcp", "2130706433"),
        ("http://0x7f.1/mcp", "0x7f.1"),
        ("http://0177.0.0.1/mcp", "0177.0.0.1"),
        ("http://127.1/mcp", "127.1"),
        ("https://api\u3002shop\u3002example/mcp", "shop.example"),
        ("https://B\u00dcCHER.example/mcp", "b\u00fccher.example"),
        ("https://xn--bcher-kva.example/mcp", "b\u00fccher.example"),
        ("https://www.xn--bcher-kva.example/mcp", "b\u00fccher.example"),
    ],
)
def test_the_domain_is_the_last_two_labels_of_the_host_or_an_address_as_written(url, domain):
    assert domain_of(url) == domain


def test_hosts_spelled_alike_to_the_client_are_one_domain():
    spellings = [
        "https://B\u00dcCHER.example/a",
        "https://xn--bcher-kva.example/b",
        "https://shop.B\u00dcCHER.example/c",
    ]
    assert len({domain_of(url) for url in spellings}) == 1


def test_the_domain_function_says_what_it_groups():
    doc = " ".join((domain_of.__doc__ or "").split())
    assert "last two labels" in doc
    assert "co.uk" in doc
    assert "slower" in doc


# --- one at a time, with a pause ------------------------------------------------------------------


def test_never_two_connections_to_one_domain_and_a_pause_between_them(tmp_path):
    urls = [f"https://h{n % 4}.shop{n % 3}.example/m{n}" for n in range(30)]
    _, timeline, _ = run_virtual(
        entries_for(*urls),
        tmp_path,
        duration=lambda e: 0.5 + (e.index % 3) * 0.7,
    )
    spans = timeline.by_domain()
    assert len(spans) == 3
    assert sum(len(v) for v in spans.values()) == 30
    for domain_spans in spans.values():
        for (_, end, _), (start, _, _) in zip(domain_spans, domain_spans[1:], strict=False):
            assert start >= end + PAUSE


def test_the_pause_is_one_second():
    assert PAUSE == 1.0


def test_four_different_domains_run_at_once(tmp_path):
    entries = entries_for(*[f"https://s.d{n}.example/m" for n in range(6)])
    _, timeline, _ = run_virtual(entries, tmp_path, duration=lambda e: 5.0)
    assert CONCURRENCY == 4
    assert timeline.peak == 4
    assert [timeline.start_of(n) for n in (1, 2, 3, 4)] == [0.0] * 4
    assert [timeline.start_of(n) for n in (5, 6)] == [5.0, 5.0]


def test_an_entry_of_a_free_domain_overtakes_entries_of_a_busy_one(tmp_path):
    urls = [
        "https://a.busy.example/1",
        "https://a.busy.example/2",
        "https://a.busy.example/3",
        "https://b.free.example/1",
        "https://c.free2.example/1",
        "https://d.free3.example/1",
    ]
    _, timeline, _ = run_virtual(entries_for(*urls), tmp_path, duration=lambda e: 3.0)
    assert [timeline.start_of(n) for n in (1, 4, 5, 6)] == [0.0] * 4
    assert timeline.start_of(2) == 3.0 + PAUSE
    assert timeline.start_of(3) == 2 * (3.0 + PAUSE)


def test_an_entry_waiting_for_its_domain_holds_no_slot(tmp_path):
    urls = ["https://a.one.example/1", "https://a.one.example/2"] + [
        f"https://x.free{n}.example/1" for n in range(6)
    ]
    _, timeline, _ = run_virtual(entries_for(*urls), tmp_path, duration=lambda e: 10.0)
    assert [timeline.start_of(n) for n in (1, 3, 4, 5)] == [0.0] * 4
    assert timeline.start_of(2) == 11.0


def test_the_order_of_the_list_decides_among_entries_that_may_start(tmp_path):
    urls = [f"https://h.d{n}.example/m" for n in range(12)]
    _, timeline, _ = run_virtual(entries_for(*urls), tmp_path)
    starts = [timeline.start_of(n) for n in range(1, 13)]
    assert starts == sorted(starts)
    assert starts == [0.0] * 4 + [1.0] * 4 + [2.0] * 4


def test_a_domain_in_its_pause_is_passed_by_and_picked_up_when_the_pause_ends(tmp_path):
    urls = [
        "https://a.one.example/1",
        "https://a.two.example/1",
        "https://a.three.example/1",
        "https://a.four.example/1",
        "https://a.one.example/2",
        "https://a.five.example/1",
    ]
    _, timeline, _ = run_virtual(entries_for(*urls), tmp_path)
    assert timeline.start_of(6) == 1.0
    assert timeline.start_of(5) == 1.0 + PAUSE


# --- the retry belongs to the turn ----------------------------------------------------------------


def surface():
    return Surface(tools=[Tool(name="list_things", inputSchema={"type": "object"})])


def test_the_retry_after_a_failure_to_connect_stays_inside_its_domains_turn(monkeypatch, tmp_path):
    virtual = VirtualTime()
    calls: list[tuple[str, float]] = []
    failed: set[str] = set()

    async def fake_read(url, *, headers=(), timeout_s=30.0):
        calls.append((url, virtual.now))
        await virtual.sleep(0.5)
        if url.endswith("/one") and url not in failed:
            failed.add(url)
            raise SurfaceError("Failed.", kind="unreachable")
        return surface()

    monkeypatch.setattr(scan_module, "read_url", fake_read)
    entries = entries_for(
        "https://a.shop.example/one", "https://b.shop.example/two", "https://c.other.example/x"
    )

    async def main():
        async with anyio.create_task_group() as group:
            group.start_soon(virtual.drive)
            await scan_servers(
                entries,
                Path(tmp_path),
                environ={},
                pause_s=2.0,
                monotonic=virtual.monotonic,
                sleep=virtual.sleep,
            )
            group.cancel_scope.cancel()

    anyio.run(main)
    times = defaultdict(list)
    for url, at in calls:
        times[url].append(at)
    assert times["https://a.shop.example/one"] == [0.0, 2.5]
    assert times["https://c.other.example/x"] == [0.0]
    # the second entry of the domain waits for the retry and then for the pause
    assert times["https://b.shop.example/two"] == [2.5 + 0.5 + PAUSE]


# --- scale ----------------------------------------------------------------------------------------


class InstantTime:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0)
        await anyio.sleep(0)


SCAN_SOURCE = scan_module.__file__


def lines_run(count: int, domains: int, out: Path) -> int:
    """The number of source lines of `vetlayer/scan.py` that run to scan `count` entries.

    The count does not depend on the speed of the machine, so a scheduler whose work grows
    faster than the list shows as a ratio, not as a time.
    """
    entries = [Entry(n, "s", f"https://h{n}.d{n % domains}.example/mcp") for n in range(count)]
    instant = InstantTime()
    seen = [0]

    def trace_lines(frame, event, arg):
        if event == "line":
            seen[0] += 1
        return trace_lines

    def trace_calls(frame, event, arg):
        return trace_lines if frame.f_code.co_filename == SCAN_SOURCE else None

    async def reader(entry):
        return Outcome("error", message="x")

    previous = sys.gettrace()
    sys.settrace(trace_calls)
    try:
        anyio.run(
            partial(
                scan_servers,
                entries,
                out,
                environ={},
                lint_entry=reader,
                monotonic=instant.monotonic,
                sleep=instant.sleep,
            )
        )
    finally:
        sys.settrace(previous)
    return seen[0]


@pytest.mark.parametrize("domains", ["three", "one_per_entry"])
def test_the_work_of_scheduling_grows_in_step_with_the_list(domains, tmp_path):
    shape = (lambda n: 3) if domains == "three" else (lambda n: n)
    small = lines_run(5_000, shape(5_000), tmp_path / "small")
    large = lines_run(20_000, shape(20_000), tmp_path / "large")
    assert large <= 4.5 * small
    assert large <= LINES_PER_ENTRY_BOUND * 20_000


def test_sixty_thousand_entries_are_each_scanned_once_with_four_in_flight_at_most(tmp_path):
    entries = [Entry(n, "s", f"https://h{n}.d{n % 3}.example/mcp") for n in range(60_000)]
    instant = InstantTime()
    calls = []
    live = {"now": 0, "peak": 0}

    async def reader(entry):
        live["now"] += 1
        live["peak"] = max(live["peak"], live["now"])
        calls.append(entry.index)
        await anyio.sleep(0)
        live["now"] -= 1
        return Outcome("error", message="x")

    results = anyio.run(
        partial(
            scan_servers,
            entries,
            tmp_path,
            environ={},
            lint_entry=reader,
            monotonic=instant.monotonic,
            sleep=instant.sleep,
        )
    )
    assert sorted(calls) == list(range(60_000))
    assert len(results) == 60_000
    assert live["peak"] <= CONCURRENCY
    with open(tmp_path / "summary.csv", encoding="utf-8", newline="") as handle:
        assert sum(1 for _ in csv.reader(handle)) == 60_001
