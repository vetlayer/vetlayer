"""The report of a guarded bike shop session with two unguarded tool calls refused because they
had no id that is a string or a whole number: one without an id and one with the id null, both
under the cause `call_id`.

The session is recorded through the real proxy into a temporary directory, indexed with
`vetlayer reindex` and reported with `vetlayer report`. `guard_call_id_section.txt` is the
section "9. The guard" of that report; write it again by running the same steps, never by hand.
"""

from pathlib import Path

from test_cli import invoke
from test_proxy_guard_call_id import unguarded_calls

from vetlayer.report import GUARD_CAUSE_MEANINGS

EXPECTED = Path(__file__).resolve().parent / "fixtures" / "report" / "guard_call_id_section.txt"
MEANING = "a tool call had no id, or an id that is neither a string nor a whole number"


def recorded_session(tmp_path: Path) -> Path:
    session = unguarded_calls(tmp_path)
    result = invoke("reindex", "--dir", str(session.directory))
    assert result.exit_code == 0, result.stderr
    return session.directory


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_cause_has_its_meaning_after_jsonrpc_version():
    assert GUARD_CAUSE_MEANINGS["call_id"] == MEANING
    causes = list(GUARD_CAUSE_MEANINGS)
    assert causes[causes.index("jsonrpc_version") + 1] == "call_id"


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path, capfd):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and result.stderr == ""
    assert guard_section(result.stdout) == EXPECTED.read_text()


def test_the_section_counts_the_lines_under_the_cause_with_its_meaning(tmp_path, capfd):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    text = guard_section(result.stdout)
    assert "  call_id      2\n" in text
    assert "call_id: " + MEANING in " ".join(text.split())
