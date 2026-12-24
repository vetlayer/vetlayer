"""A server that answered and then stalled has been reached: it keeps its row and is not retried.

The stubs are on 127.0.0.1; nothing here leaves the machine.
"""

import csv
from functools import partial
from pathlib import Path

import anyio
import pytest
from test_cli import invoke
from url_servers import stub_server

from vetlayer import scan as scan_module
from vetlayer.scan import (
    CONNECTION_KINDS,
    ConnectionDownError,
    Entry,
    Outcome,
    scan_servers,
)
from vetlayer.surface import SurfaceError, read_url

pytestmark = pytest.mark.usefixtures("no_domain_pause", "no_outside_lookup")

NO_CONNECTION = Outcome("unreachable", message="No connection.", kind="unreachable")


async def down():
    return False


async def up():
    return True


def rows(out):
    with open(Path(out) / "summary.csv", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def run(entries, out, lint, check, **kwargs):
    return anyio.run(
        partial(
            scan_servers,
            entries,
            Path(out),
            environ={},
            lint_entry=lint,
            check_connection=check,
            domain_pause_s=0,
            **kwargs,
        )
    )


def stalled_stub(stub, how):
    stub.hang_list = how == "timeout"
    stub.reset_list = how == "reset"


def entries_with(stub):
    return [Entry(1, "Answered", f"{stub.origin}/mcp")] + [
        Entry(n, f"S{n}", f"https://h.d{n}.invalid/m") for n in range(2, 30)
    ]


@pytest.mark.parametrize("how", ["timeout", "reset"])
def test_a_server_that_answered_then_stalled_is_not_contacted_again(how, tmp_path):
    with stub_server("tools") as stub:
        stalled_stub(stub, how)
        entries = entries_with(stub)

        async def lint(entry):
            if entry.index == 1:
                return await scan_module._lint_entry(
                    entry, {}, timeout_s=1.0, max_retries=1, pause_s=0, save_tool_lists=False
                )
            await anyio.sleep(0)
            return NO_CONNECTION

        results = run(entries, tmp_path, lint, down)
        stub._release.set()
        assert len(results) == 29
        assert stub.methods.count("initialize") == 1
        again = run(entries, tmp_path, lint, up, resume=True)
        assert again == []
        assert stub.methods.count("initialize") == 1


@pytest.mark.parametrize("how", ["timeout", "reset"])
def test_the_row_of_a_server_that_stalled_after_an_answer_reads_as_before(how, tmp_path):
    with stub_server("tools") as stub:
        stalled_stub(stub, how)

        async def lint(entry):
            return await scan_module._lint_entry(
                entry, {}, timeout_s=1.0, max_retries=0, pause_s=0, save_tool_lists=False
            )

        found = run([Entry(1, "A", f"{stub.origin}/mcp")], tmp_path, lint, up)
        stub._release.set()
    [row] = rows(tmp_path)
    assert row["status"] == "unreachable"
    expected = {
        "timeout": "No answer from http://127.0.0.1:",
        "reset": "The connection to http://127.0.0.1:",
    }[how]
    assert row["message"].startswith(expected)
    assert found[0].status == "unreachable"
    assert scan_module._STATUS_OF_KIND["stalled"] == "unreachable"


@pytest.mark.parametrize("how", ["timeout", "reset"])
def test_a_stalled_server_resets_the_streak_and_overturns_a_stop_when_held(how, tmp_path):
    with stub_server("tools") as stub:
        stalled_stub(stub, how)
        entries = entries_with(stub)

        async def lint(entry):
            if entry.index == 1:
                return await scan_module._lint_entry(
                    entry, {}, timeout_s=1.0, max_retries=1, pause_s=0, save_tool_lists=False
                )
            await anyio.sleep(0)
            return NO_CONNECTION

        results = run(entries, tmp_path, lint, down)
        stub._release.set()
    assert len(results) == len(rows(tmp_path)) == 29


@pytest.mark.parametrize("how", ["timeout", "reset"])
def test_the_failure_kind_without_any_answer_stays_as_it_was(how, tmp_path):
    with stub_server("hang" if how == "timeout" else "reset") as stub:
        with pytest.raises(SurfaceError) as caught:
            anyio.run(partial(read_url, f"{stub.origin}/mcp", timeout_s=0.5))
        stub._release.set()
    assert caught.value.kind == ("timeout" if how == "timeout" else "unreachable")
    assert caught.value.kind in CONNECTION_KINDS


@pytest.mark.parametrize("how", ["timeout", "reset"])
def test_the_kind_after_an_answer_is_stalled_and_outside_the_streak(how):
    with stub_server("tools") as stub:
        stalled_stub(stub, how)
        with pytest.raises(SurfaceError) as caught:
            anyio.run(partial(read_url, f"{stub.origin}/mcp", timeout_s=1.0))
        stub._release.set()
    assert caught.value.kind == "stalled"
    assert "stalled" not in CONNECTION_KINDS


@pytest.mark.parametrize(
    ("how", "words"),
    [("timeout", ["No answer from", "within 1s"]), ("reset", ["was reset before an answer"])],
)
def test_lint_url_reports_a_stall_after_an_answer_as_before(how, words):
    with stub_server("tools") as stub:
        stalled_stub(stub, how)
        result = invoke("lint", "--url", f"{stub.origin}/mcp", "--timeout", "1")
        stub._release.set()
    assert result.exit_code == 2
    assert result.stdout == ""
    for word in words:
        assert word in result.stderr


def test_a_stop_still_stands_when_nothing_in_flight_reached_a_server(tmp_path):
    entries = [Entry(n, f"S{n}", f"https://h.d{n}.invalid/m") for n in range(1, 30)]

    async def lint(entry):
        await anyio.sleep(0)
        return NO_CONNECTION

    with pytest.raises(ConnectionDownError):
        run(entries, tmp_path, lint, down)
