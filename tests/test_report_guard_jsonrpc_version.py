"""The report of a guarded bike shop session with a line of each kind refused because `jsonrpc`
at its top was not exactly "2.0": a request, a `tools/call`, a notification, an answer of the
client and a batch, all under the cause `jsonrpc_version`.

The session is recorded through the real proxy into a temporary directory, indexed with
`vetlayer reindex` and reported with `vetlayer report`. `guard_jsonrpc_version_section.txt` is
the section "9. The guard" of that report; write it again by running the same steps, never by
hand.
"""

from pathlib import Path

from test_cli import invoke
from test_proxy_guard_jsonrpc_version import five_kinds

from vetlayer.report import GUARD_CAUSE_MEANINGS

EXPECTED = (
    Path(__file__).resolve().parent / "fixtures" / "report" / "guard_jsonrpc_version_section.txt"
)


def recorded_session(tmp_path: Path) -> Path:
    session = five_kinds(tmp_path)
    result = invoke("reindex", "--dir", str(session.directory))
    assert result.exit_code == 0, result.stderr
    return session.directory


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_cause_has_its_meaning():
    assert GUARD_CAUSE_MEANINGS["jsonrpc_version"] == (
        'a message did not have "jsonrpc": "2.0" at its top'
    )
    causes = list(GUARD_CAUSE_MEANINGS)
    assert causes[causes.index("extra_key") + 1] == "jsonrpc_version"


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path, capfd):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and result.stderr == ""
    assert guard_section(result.stdout) == EXPECTED.read_text()


def test_the_section_counts_the_lines_under_the_cause_with_its_meaning(tmp_path, capfd):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    text = guard_section(result.stdout)
    assert "  jsonrpc_version      5\n" in text
    assert "jsonrpc_version: " + GUARD_CAUSE_MEANINGS["jsonrpc_version"] in " ".join(text.split())
