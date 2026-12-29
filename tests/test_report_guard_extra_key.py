"""The report of a guarded bike shop session with a line of each kind refused for a key at its
top that does not belong there: a request, a `tools/call`, a notification, an answer of the
client and a batch, all under the cause `extra_key`.

The session is recorded through the real proxy into a temporary directory, indexed with
`vetlayer reindex` and reported with `vetlayer report`. `guard_extra_key_section.txt` is the
section "9. The guard" of that report; write it again by running the same steps, never by hand.
"""

from pathlib import Path

from test_cli import invoke
from test_proxy_guard_message_kinds import five_kinds

EXPECTED = Path(__file__).resolve().parent / "fixtures" / "report" / "guard_extra_key_section.txt"


def recorded_session(tmp_path: Path) -> Path:
    session = five_kinds(tmp_path)
    result = invoke("reindex", "--dir", str(session.directory))
    assert result.exit_code == 0, result.stderr
    return session.directory


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path, capfd):
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and result.stderr == ""
    assert guard_section(result.stdout) == EXPECTED.read_text()


def test_the_section_says_that_no_line_recorded_as_a_request_for_a_tool_call_was_decided(
    tmp_path, capfd
):
    """A `tools/call` refused for an extra key is not recorded as a request, so the section does
    not say that no request for a tool call was refused."""
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    text = " ".join(guard_section(result.stdout).split())
    assert "No request for a tool call was held" not in text
    assert "No line recorded as a request for a tool call was held, confirmed or refused." in text
