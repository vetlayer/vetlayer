"""The progress line: one every PROGRESS_EVERY results of a run and one at the end."""

import random
import re
from functools import partial
from pathlib import Path

import anyio
import pytest
from test_cli import invoke
from url_servers import stub_server

from vetlayer import scan as scan_module
from vetlayer.scan import PROGRESS_EVERY, Entry, Outcome, scan_servers

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

ELAPSED = r"\d+:\d\d:\d\d elapsed"


class Ticking:
    """A clock that moves `step` seconds for every server read."""

    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def monotonic(self) -> float:
        return self.now


class Check:
    async def __call__(self) -> bool:
        return True


def entries_for(count: int) -> list[Entry]:
    return [Entry(n, f"Server {n}", f"https://h{n}.d{n}.example/mcp") for n in range(1, count + 1)]


def outcome(word: str) -> Outcome:
    if word == "ok":
        return Outcome("ok", report_text="{}", columns={"tools": "0"})
    kinds = {"unreachable": "unreachable", "error": "error", "auth_required": "auth"}
    return Outcome(word, message="x", kind=kinds.get(word, word))


def run(count, words, out, step=0.0, **kwargs):
    clock = Ticking(step)
    lines: list[str] = []

    async def reader(entry):
        clock.now += clock.step
        await anyio.sleep(0)
        return outcome(words[entry.index - 1])

    results = anyio.run(
        partial(
            scan_servers,
            entries_for(count),
            Path(out),
            environ={},
            lint_entry=reader,
            check_connection=Check(),
            monotonic=clock.monotonic,
            on_progress=lines.append,
            **kwargs,
        )
    )
    return results, lines


@pytest.fixture(autouse=True)
def one_at_a_time(monkeypatch):
    monkeypatch.setattr(scan_module, "CONCURRENCY", 1)


def test_the_interval_is_500():
    assert PROGRESS_EVERY == 500


def test_a_line_every_500_results_and_one_at_the_end(tmp_path):
    words = (
        ["ok"] * 280
        + ["auth_required"] * 170
        + ["unreachable"] * 30
        + ["compressed"]
        + ["error"] * 19
    )
    random.Random(7).shuffle(words)
    words = words + ["ok"] * 700
    _, lines = run(1200, words, tmp_path, step=0.25)
    assert len(lines) == 3
    assert lines[0] == (
        "500 of 1200 done in this run: 280 ok, 170 auth_required, 30 unreachable, "
        "1 compressed, 19 error; 0:02:05 elapsed"
    )
    assert re.fullmatch(
        r"1000 of 1200 done in this run: 780 ok, 170 auth_required, 30 unreachable, "
        r"1 compressed, 19 error; 0:04:10 elapsed",
        lines[1],
    )
    assert lines[2].startswith("1200 of 1200 done in this run: 980 ok, ")


def test_a_count_that_is_a_multiple_of_500_gets_no_extra_line(tmp_path):
    _, lines = run(1000, ["ok"] * 1000, tmp_path)
    assert [line.split(" done")[0] for line in lines] == ["500 of 1000", "1000 of 1000"]


def test_fewer_than_500_get_one_line_at_the_end(tmp_path):
    _, lines = run(7, ["ok"] * 7, tmp_path)
    assert lines == [
        "7 of 7 done in this run: 7 ok, 0 auth_required, 0 unreachable, 0 compressed, "
        "0 error; 0:00:00 elapsed"
    ]


def test_nothing_to_do_prints_no_line(tmp_path):
    _, lines = run(0, [], tmp_path)
    assert lines == []


def test_the_total_is_what_this_run_set_out_to_scan_after_resume_skipped_the_rest(tmp_path):
    run(3, ["ok"] * 3, tmp_path)
    clock = Ticking(0.0)
    lines: list[str] = []

    async def reader(entry):
        return outcome("ok")

    anyio.run(
        partial(
            scan_servers,
            entries_for(10),
            tmp_path,
            environ={},
            lint_entry=reader,
            monotonic=clock.monotonic,
            on_progress=lines.append,
            resume=True,
        )
    )
    assert [line.split(" done")[0] for line in lines] == ["7 of 7"]


@pytest.mark.parametrize(
    ("seconds", "text"), [(0, "0:00:00"), (59.9, "0:00:59"), (3725, "1:02:05"), (36000, "10:00:00")]
)
def test_the_elapsed_time_is_hours_minutes_seconds(seconds, text, tmp_path):
    _, lines = run(1, ["ok"], tmp_path, step=seconds)
    assert lines[0].endswith(f"; {text} elapsed")


def test_the_command_prints_progress_on_stderr_and_leaves_stdout_alone(tmp_path):
    with stub_server("tools") as good, stub_server("401") as locked:
        good.tools = [
            {"name": "list_tickets", "description": "", "inputSchema": {"type": "object"}}
        ]
        servers = tmp_path / "servers.yaml"
        servers.write_text(
            "servers:\n"
            f"  - name: Good\n    url: {good.origin}/mcp\n"
            f"  - name: Locked\n    url: {locked.origin}/mcp\n",
            encoding="utf-8",
        )
        result = invoke("scan", "--servers", str(servers), "--out", str(tmp_path / "out"))
    assert result.exit_code == 0
    assert len(result.stdout.splitlines()) == 3
    assert result.stdout.splitlines()[-1].startswith("2 servers: 1 ok, 1 auth_required, ")
    [line] = result.stderr.splitlines()
    assert re.fullmatch(
        rf"2 of 2 done in this run: 1 ok, 1 auth_required, 0 unreachable, 0 compressed, "
        rf"0 error; {ELAPSED}",
        line,
    )
