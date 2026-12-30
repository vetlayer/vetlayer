"""The report of a guarded bike shop session with guarded calls refused because their id is a
string or a whole number that pairing does not accept, all under the cause `call_id_range`.

The session is recorded through the real proxy into a temporary directory, indexed with
`vetlayer reindex` and reported with `vetlayer report`. `guard_call_id_range_section.txt` is the
section "9. The guard" of that report; it is written by running this file,
`uv run python tests/test_report_guard_call_id_range.py`, never by hand.
"""

from pathlib import Path

from test_cli import invoke
from test_proxy_guard_call_id_range import OUT_OF_RANGE, answered_calls

from vetlayer.report import GUARD_CAUSE_MEANINGS

EXPECTED = (
    Path(__file__).resolve().parent / "fixtures" / "report" / "guard_call_id_range_section.txt"
)
MEANING = (
    "a call of a guarded tool had an id that VetLayer does not answer with a proposal: a whole "
    "number below 0 or above 2147483647, or a string that is empty, longer than 128 characters, "
    "with a character outside printable ASCII, or with a space at either end"
)


def recorded_session(tmp_path: Path) -> Path:
    session = answered_calls(tmp_path)
    result = invoke("reindex", "--dir", str(session.directory))
    assert result.exit_code == 0, result.stderr
    return session.directory


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def section_of(tmp_path: Path) -> str:
    directory = recorded_session(tmp_path)
    result = invoke("report", "--dir", str(directory))
    assert result.exit_code == 0 and result.stderr == ""
    return guard_section(result.stdout)


def test_the_cause_has_its_meaning_after_call_id():
    assert GUARD_CAUSE_MEANINGS["call_id_range"] == MEANING
    causes = list(GUARD_CAUSE_MEANINGS)
    assert causes[causes.index("call_id") + 1] == "call_id_range"


def test_the_section_counts_the_lines_under_the_cause_with_its_meaning(tmp_path, capfd):
    text = section_of(tmp_path)
    assert f"  call_id_range      {len(OUT_OF_RANGE)}\n" in text
    assert "call_id_range: " + MEANING in " ".join(text.split())


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path, capfd):
    assert section_of(tmp_path) == EXPECTED.read_text()


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        EXPECTED.write_text(section_of(Path(folder)), encoding="utf-8")
    print(f"wrote {EXPECTED}")
