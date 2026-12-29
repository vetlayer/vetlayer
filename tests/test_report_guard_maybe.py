"""A held call counted as never confirmed may have been confirmed by a call that is not on record.
The report says so, one sentence for each reason a session in scope gives, only when the count of
held calls never confirmed (its lower end, when it is a range) has a part in a session that gives
that reason, a held call of that session counted as never confirmed: a recording that says
its counts of guarded calls are not complete; a session that lost calls with no word of the guard
(a loss that `session_end` counts and no event tells, or requests a recording says it missed); and
a guarded session that has no closing line."""

from datetime import UTC, datetime

import pytest
from test_report_guard import ask, data_of, guarded

from vetlayer.report import SENTENCES, render_text

KEYS = ("guard_maybe", "guard_maybe_unsaid", "guard_maybe_open")
FLAGS = {
    "guard_maybe": "lost_may_confirm",
    "guard_maybe_unsaid": "unsaid_may_confirm",
    "guard_maybe_open": "open_may_confirm",
}
UNSAID = (
    "A held call counted as never confirmed in a session that lost calls with no word of the guard "
    "may have been confirmed by one of them: such a call is not on record, so it cannot be matched "
    "with it."
)
OPEN = (
    "A held call counted as never confirmed in a session that has no closing line may have been "
    "confirmed after the last line that was written: such a call is not on record, so it cannot be "
    "matched with it."
)


def said(directory) -> dict[str, bool]:
    """Which of the sentences the report says, and that the JSON flags agree with it."""
    data = data_of(directory)
    text = " ".join(render_text(data).split())
    out = {key: " ".join(SENTENCES[key].split()) in text for key in KEYS}
    never = data["guard"]["never_confirmed"]
    for key, flag in FLAGS.items():
        assert never.get(flag, False) is out[key], key
    return out


def unsaid(session) -> None:
    session.recorder.lost("client")


def missed(session) -> None:
    stopped = datetime(2026, 3, 1, 9, 31, tzinfo=UTC)
    session.recorder.note("recording_stopped")
    session.recorder.note("recording_started_again", stopped=stopped, missed=3)


def incomplete(session) -> None:
    session.recorder.guard_incomplete(2)


REASONS = {"unsaid": unsaid, "missed": missed, "incomplete": incomplete}
SAYS = {"unsaid": "guard_maybe_unsaid", "missed": "guard_maybe_unsaid", "incomplete": "guard_maybe"}


def held_then(directory, reasons=(), close=True, number=1, confirmed=False) -> None:
    """A held delete_ticket call, with `confirmed` its confirmation on record, then the reasons."""
    session = guarded(directory, number)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    if confirmed:
        ask(session, "delete_ticket", {"ticket_id": 1}, "confirmed")
    for name in reasons:
        REASONS[name](session)
    if close:
        session.close(guard_passed_on=1 if confirmed else 0)


def test_the_sentences_are_these():
    assert SENTENCES["guard_maybe_unsaid"] == UNSAID
    assert SENTENCES["guard_maybe_open"] == OPEN


# Each reason with a held call counted as never confirmed


@pytest.mark.parametrize("reason", list(REASONS))
def test_each_reason_says_its_own_sentence(tmp_path, reason):
    held_then(tmp_path, [reason])
    assert data_of(tmp_path)["guard"]["never_confirmed"]["never_confirmed"] == 1
    assert said(tmp_path) == {key: key == SAYS[reason] for key in KEYS}


def test_a_confirmation_lost_with_no_word_is_said_to_be_possible(tmp_path):
    """A held call, then its confirmation lost with no word: the truth is 0 never confirmed, the
    recording shows 1, and the report says that a call not on record may have confirmed it."""
    session = guarded(tmp_path, 1)
    ask(session, "delete_ticket", {"ticket_id": 1}, "held")
    session.recorder.lost("client")
    session.close(guard_passed_on=1)
    text = " ".join(render_text(data_of(tmp_path)).split())
    assert "Held calls never confirmed: 1 of 1" in text
    assert UNSAID in text


def test_a_session_without_a_closing_line_says_its_sentence(tmp_path):
    held_then(tmp_path, close=False)
    assert said(tmp_path) == {key: key == "guard_maybe_open" for key in KEYS}


def test_all_three_together(tmp_path):
    held_then(tmp_path, ["unsaid", "incomplete"], number=1)
    held_then(tmp_path, close=False, number=2)
    assert said(tmp_path) == dict.fromkeys(KEYS, True)


# Absent when the lower end is 0, and when no session gives a reason


@pytest.mark.parametrize("reason", [*REASONS, "open"])
def test_no_sentence_when_no_held_call_is_counted_as_never_confirmed(tmp_path, reason):
    held_then(
        tmp_path,
        [] if reason == "open" else [reason],
        close=reason != "open",
        confirmed=True,
    )
    assert data_of(tmp_path)["guard"]["never_confirmed"]["never_confirmed"] == 0
    assert said(tmp_path) == dict.fromkeys(KEYS, False)


def test_no_sentence_when_no_session_gives_a_reason(tmp_path):
    held_then(tmp_path)
    assert data_of(tmp_path)["guard"]["never_confirmed"]["never_confirmed"] == 1
    assert said(tmp_path) == dict.fromkeys(KEYS, False)


@pytest.mark.parametrize("reason", [*REASONS, "open"])
def test_a_reason_in_another_session_than_the_call_never_confirmed_says_nothing(tmp_path, reason):
    """A sentence says that this may have happened here: a session that gives the reason and
    has no held call counted as never confirmed of its own gives no sentence."""
    held_then(tmp_path, number=1)
    session = guarded(tmp_path, 2)
    if reason != "open":
        REASONS[reason](session)
        session.close()
    assert data_of(tmp_path)["guard"]["never_confirmed"]["never_confirmed"] == 1
    assert said(tmp_path) == dict.fromkeys(KEYS, False)


@pytest.mark.parametrize("reason", [*REASONS, "open"])
def test_a_reason_in_the_session_of_the_call_never_confirmed_is_said(tmp_path, reason):
    """The same folder with the held call in the session that gives the reason, and a clean
    session beside it."""
    held_then(tmp_path, [] if reason == "open" else [reason], close=reason != "open", number=1)
    session = guarded(tmp_path, 2)
    session.close()
    key = "guard_maybe_open" if reason == "open" else SAYS[reason]
    assert said(tmp_path) == {name: name == key for name in KEYS}


def test_a_reason_beside_a_call_never_confirmed_of_its_own_held_outside_the_rows(tmp_path):
    """A call held on a line not recorded as a request, in a session with no confirmed call, is
    that session's part of the lower end too."""
    session = guarded(tmp_path, 1)
    message = {
        "jsonrpc": "2.0",
        "id": "s1",
        "method": "tools/call",
        "params": {"name": "delete_ticket", "arguments": {"ticket_id": 1}},
    }
    session.recorder.message("client", message, guard="held")
    unsaid(session)
    session.close()
    never = data_of(tmp_path)["guard"]["never_confirmed"]
    assert never["never_confirmed"] == 1 and never["never_confirmed_tool_not_known"] == 1
    assert said(tmp_path) == {key: key == "guard_maybe_unsaid" for key in KEYS}
