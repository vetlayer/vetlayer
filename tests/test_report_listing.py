"""Section 6 under a window: a session kept open for days is counted whole, so the tools its
list named are listed in the window."""

import json
from datetime import UTC, datetime

from report_sessions import SHOP_TOOLS, run, started
from test_cli import invoke

import vetlayer.cli as cli_module

NOW = datetime(2026, 3, 4, 9, 30, 0, tzinfo=UTC)


def test_a_long_session_in_a_short_window_keeps_its_listed_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_module, "_now", lambda: NOW)
    session = started(tmp_path, datetime(2026, 2, 20, tzinfo=UTC))  # lists the 9 shop tools
    run(session, "get_customers", {})
    session.clock.now = datetime(2026, 3, 4, 8, 0, tzinfo=UTC)
    run(session, "list_tickets", {})
    session.close("close")
    whole = json.loads(invoke("report", "--dir", str(tmp_path), "--json").stdout)
    window = json.loads(invoke("report", "--dir", str(tmp_path), "--since", "1d", "--json").stdout)
    assert window["totals"] == {**whole["totals"]}  # the same single session, whole
    assert window["never_called"] == whole["never_called"]
    assert whole["never_called"]["listed"] == len(SHOP_TOOLS)
    text = invoke("report", "--dir", str(tmp_path), "--since", "1d").stdout
    assert "No tool was listed and never called." not in text
