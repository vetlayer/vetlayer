"""The README section on scanning many servers states what `vetlayer scan` does and enforces."""

import re
from pathlib import Path

from test_cli import invoke

from vetlayer import scan
from vetlayer.cli import STATUSES

ROOT = Path(__file__).resolve().parent.parent
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def section() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"^## Scanning many servers\n(.*?)(?=^## |^Status:|\Z)", text, re.M | re.S)
    assert match, "README.md has no '## Scanning many servers' section"
    return match.group(1)


def test_the_section_sits_between_the_reports_and_the_status_line():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    order = [
        text.index(m) for m in ("## Three real reports", "## Scanning many servers", "Status:")
    ]
    assert order == sorted(order)


def test_it_lists_exactly_the_columns_of_the_csv_header():
    [line] = [x for x in section().splitlines() if x.startswith("The columns of `summary.csv`")]
    assert tuple(re.findall(r"`([a-z0-9_]+)`", line.split(":", 1)[1])) == scan.CSV_COLUMNS


def test_it_names_the_four_statuses_one_per_line():
    lines = section().splitlines()
    for status in STATUSES:
        assert [x for x in lines if x.startswith(f"- `{status}`")], status


def test_it_states_the_limits_the_module_enforces():
    text = " ".join(section().split())
    assert f"{NUMBER_WORDS[scan.CONCURRENCY]} servers at a time" in text
    assert f"{scan.TIMEOUT_S:g} seconds per attempt" in text
    assert f"at most {NUMBER_WORDS[scan.MAX_RETRIES]} retries" in text
    assert "vetlayer-scan/<version>" in text


def test_it_gives_the_command_and_points_to_the_starting_list():
    text = section()
    assert "vetlayer scan --servers servers.yaml --out scan-out" in text
    assert "`servers.yaml`" in text
    for name in ("report.json", "write_indicators.json", "summary.csv"):
        assert re.search(rf"`[^`]*{re.escape(name)}`", text), name


def test_it_says_what_a_scan_sends_and_stores():
    text = " ".join(section().split())
    assert "the MCP handshake and `tools/list`" in text
    assert "calls no tool" in text
    assert "stores no descriptions or schemas" in text


def test_its_example_file_loads_and_uses_invented_hosts(tmp_path):
    [block] = re.findall(r"```yaml\n(.*?)```", section(), re.S)
    path = tmp_path / "servers.yaml"
    path.write_text(block, encoding="utf-8")
    entries = scan.load_servers(path)
    assert any(entry.header_env for entry in entries)
    assert any(entry.header_env is None for entry in entries)
    assert all(entry.url.split("/")[2].endswith(".example") for entry in entries)


def test_the_help_mentions_both_options():
    result = invoke("scan", "--help")
    assert "--servers" in result.stdout and "--out" in result.stdout


def test_it_says_why_the_file_never_holds_a_key():
    text = " ".join(section().split())
    assert (
        "The file never holds a key: the format has no place for one, and a URL with userinfo "
        "or a query is refused."
    ) in text
