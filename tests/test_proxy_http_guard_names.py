"""Over HTTP a later recording starts in the middle of a client's work: it holds a call to a guarded
tool that the client never listed in it. Each recording has the `guard` event and names the tool.
The report of such recordings is the expected text."""

from pathlib import Path

from http_guard_support import rig
from http_trail_support import recordings

from vetlayer.report import make_report, render_text

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "report" / "guard_names_section.txt"


def hold_many(directory: Path, count: int = 12) -> list[list[dict]]:
    with rig(directory, trail={"max_file_bytes": 3000}) as shop:
        for _ in range(count):
            shop.hold()
    return recordings(directory)


def calls_of(files: list[list[dict]]) -> list[dict]:
    return [e for events in files for e in events if e.get("method") == "tools/call"]


def test_every_recording_has_the_guard_event_and_names_only_the_guarded_tool(tmp_path):
    files = hold_many(tmp_path)
    assert len(files) > 2  # the file filled, so later recordings start in the middle
    for events in files:
        assert [e["tools"] for e in events if e["kind"] == "guard"] == [["delete_ticket"]]
    calls = calls_of(files)
    assert calls and {e["tool"] for e in calls} == {"delete_ticket"}
    assert not [e for events in files for e in events if e.get("tool") == "<unlisted>"]


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path):
    hold_many(tmp_path)
    found = guard_section(render_text(make_report(tmp_path).data))
    assert "<unlisted>" not in found
    assert found == FIXTURE.read_text()
