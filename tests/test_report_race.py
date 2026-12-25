"""A session file written while the index is being built (after the files were read, before
the new index was committed) must make the next report rebuild."""

import json
import time
from datetime import UTC, datetime

from report_sessions import run, started
from test_cli import invoke

import vetlayer.index as index_module


def test_a_file_written_during_the_build_is_seen_by_the_next_report(tmp_path, monkeypatch):
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    run(session, "get_customers", {})
    real_merge = index_module._merge

    def late_write(merged, read):
        monkeypatch.setattr(index_module, "_merge", real_merge)
        run(session, "list_tickets", {})  # the recorder appends after the files were read
        session.close("close")
        time.sleep(0.02)
        return real_merge(merged, read)

    monkeypatch.setattr(index_module, "_merge", late_write)
    first = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)
    assert first["totals"]["tool_calls"] == 1
    second = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)
    assert second["totals"]["tool_calls"] == 2


def test_a_file_written_during_the_build_is_seen_when_the_process_clock_runs_ahead(
    tmp_path, monkeypatch
):
    real_time = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real_time() + 50_000_000)
    session = started(tmp_path, datetime(2026, 3, 1, tzinfo=UTC))
    run(session, "get_customers", {})
    real_merge = index_module._merge

    def late_write(merged, read):
        monkeypatch.setattr(index_module, "_merge", real_merge)
        run(session, "list_tickets", {})
        session.close("close")
        time.sleep(0.02)
        return real_merge(merged, read)

    monkeypatch.setattr(index_module, "_merge", late_write)
    first = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)
    assert first["totals"]["tool_calls"] == 1
    second = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)
    assert second["totals"]["tool_calls"] == 2
