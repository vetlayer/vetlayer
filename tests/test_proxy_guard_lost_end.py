"""The whole way over stdio, with the real relay and a real upstream: the recorder stalls, a
confirmed call is sent meanwhile, the upstream runs it, and the report counts it as confirmed,
told by its word. Over stdio a line that the queue to the recorder does not take is still
passed on, so the report must not call it nothing.

The expected report in `tests/fixtures/report/guard_proxy_lost_confirmed_report.txt` is written
by running this file, `uv run python tests/test_proxy_guard_lost_end.py`, never by hand.
"""

import threading
from pathlib import Path

import pytest
from guard_proxy_support import Session, call, config, line, ping, stub_line
from proxy_support import WAIT
from test_proxy_guard_recording import LISTED, confirming, list_tools
from test_proxy_guard_report_count import FIXTURES, report, timeless

from vetlayer.proxy import stdio
from vetlayer.record import Recorder
from vetlayer.report import SENTENCES, make_report, render_text

BIG = {"ticket_id": 7, "note": "x" * 30000}


class Stall:
    """Holds the recorder at one request of the client until the test lets it go."""

    def __init__(self, monkeypatch) -> None:
        self.entered = threading.Event()
        self.gate = threading.Event()
        real = Recorder.message

        def message(recorder, side, body, *args, **options):
            if isinstance(body, dict) and body.get("method") == "slow/disk":
                self.entered.set()
                assert self.gate.wait(WAIT)
            return real(recorder, side, body, *args, **options)

        monkeypatch.setattr(Recorder, "message", message)
        monkeypatch.setattr(stdio, "QUEUE_CHUNKS", 1)  # 64 KiB may wait, in place of 16 MiB


@pytest.fixture
def stall(monkeypatch):
    return Stall(monkeypatch)


def said_in(text: str) -> dict[str, bool]:
    """Which sentences about lost calls a report says."""
    text = " ".join(text.split())
    keys = ("guard_lost", "guard_unsaid", "guard_incomplete", "guard_open")
    return {key: " ".join(SENTENCES[key].split()) in text for key in keys}


def run_session(tmp_path, stall):
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        token = session.held(line(call("delete_ticket", BIG, 1)), 1)
        session.passes(line({**ping(2), "method": "slow/disk"}), stub_line(2, "slow/disk"))
        assert stall.entered.wait(WAIT)  # the recorder is now stuck on that line
        session.passes(line({**ping(3), "params": {"pad": "y" * 40000}}), stub_line(3, "ping"))
        session.passes_rewritten(
            confirming("delete_ticket", BIG, token, 4),
            line(call("delete_ticket", BIG, 4)),
            stub_line(4, "tools/call"),
        )
        stall.gate.set()
        session.finish()
    return session


def test_a_confirmed_call_that_the_server_ran_is_counted_when_its_message_was_lost(tmp_path, stall):
    session = run_session(tmp_path, stall)
    assert b"delete_ticket" in session.upstream  # the server ran it
    data = make_report(session.directory).data
    found = data["guard"]
    assert found["held"] == 1 and found["confirmed"] == 1 and found["refused"] == 0
    assert found["lost"] == {"held": 0, "confirmed": 1, "refused": 0}
    assert "unsaid_sessions" not in found and "incomplete_sessions" not in found
    assert "open_sessions" not in found
    text = " ".join(render_text(data).split())
    assert " ".join(SENTENCES["guard_lost"].split()) in text
    assert (
        "Calls whose message was lost, told by their word: 1 (held 0, confirmed 1, refused 0)"
        in text
    )
    assert " ".join(SENTENCES["guard_unsaid"].split()) not in text


def test_the_lost_confirmed_call_is_among_the_calls_passed_on(tmp_path, stall):
    session = run_session(tmp_path, stall)
    data = make_report(session.directory).data
    assert data["totals"]["tool_calls"] == 1
    never = data["guard"]["never_confirmed"]
    # One call was held and one was confirmed, and the recording has both, so the lost confirmed
    # call settled the held one.
    assert (never["held"], never["never_confirmed"]) == (1, 0)
    assert "confirmation_not_known" not in never
    assert "lost_may_confirm" not in never


def test_a_clean_guarded_session_over_stdio_has_no_word_of_lost_calls(tmp_path):
    with Session(tmp_path, config(), answers={"9": LISTED}) as session:
        list_tools(session)
        token = session.held(line(call("delete_ticket", BIG, 1)), 1)
        session.passes_rewritten(
            confirming("delete_ticket", BIG, token, 2),
            line(call("delete_ticket", BIG, 2)),
            stub_line(2, "tools/call"),
        )
        session.finish()
    data = make_report(session.directory).data
    assert said_in(render_text(data)) == dict.fromkeys(said_in(""), False)
    assert "<lost>" not in render_text(data)


def test_the_stalled_session_says_only_the_sentence_about_words(tmp_path, stall):
    session = run_session(tmp_path, stall)
    found = said_in(render_text(make_report(session.directory).data))
    assert found == {**dict.fromkeys(found, False), "guard_lost": True}


EXPECTED = FIXTURES / "guard_proxy_lost_confirmed_report.txt"
SECTION_5_SCOPE = (
    "This section counts the calls recorded as requests. 1 call passed on (section 1) is not among "
    "them."
)


def test_the_report_of_the_stalled_session_names_the_lost_call_where_it_is_left_out(
    tmp_path, stall
):
    """The confirmed delete_ticket ran with no earlier read call, and its message was lost:
    section 5 has no tool to judge it by and says that it leaves one call out."""
    session = run_session(tmp_path, stall)
    text = report(session.directory)
    five = text[text.index("\n5. ") : text.index("\n6. ")]
    assert SECTION_5_SCOPE in " ".join(five.split())
    assert timeless(text) == EXPECTED.read_text()


if __name__ == "__main__":
    import tempfile

    class _Patch:
        """Stands in for pytest's monkeypatch while the expected text is written."""

        def __init__(self) -> None:
            self.undo: list = []

        def setattr(self, target, name, value) -> None:
            self.undo.append((target, name, getattr(target, name)))
            setattr(target, name, value)

    patch = _Patch()
    with tempfile.TemporaryDirectory() as folder:
        written = report(run_session(Path(folder), Stall(patch)).directory)
        EXPECTED.write_text(timeless(written), encoding="utf-8")
    for target, name, value in reversed(patch.undo):
        setattr(target, name, value)
    print(f"wrote {EXPECTED}")
