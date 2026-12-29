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
