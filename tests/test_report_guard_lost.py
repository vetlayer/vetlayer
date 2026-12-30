"""Lost messages that the guard decided about in the report: counted under their word, in a row
that is no tool name, among the calls that were passed on when they are confirmed. A lost call has
no tool and no arguments on record, as a call on a line not recorded as a request: a lost
confirmed call can have settled the held calls of one tool and arguments, and a lost held call is
never confirmed only in a session with no confirmed call, so the count of held calls never
confirmed is a range when it is not known. A recording that says its counts are not complete is
counted, with a sentence. The expected text is a file."""

from pathlib import Path

import pytest
from report_sessions import SHOP_TOOLS, run
from test_report_guard import ask, data_of, guarded

from vetlayer.index import LOST_CALL
from vetlayer.report import SENTENCES, render_json, render_text

SECTION = Path(__file__).resolve().parent / "fixtures" / "report" / "guard_lost_section.txt"


def lost(session, word, cause=None, times=1):
    for _ in range(times):
        session.recorder.lost("client", guard=word, cause=cause)


def lost_sessions(directory: Path) -> None:
    """One session with lost calls of each word, one with a number of words that did not fit,
    and one that lost nothing."""
    one = guarded(directory, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    ask(one, "delete_ticket", {"ticket_id": 2}, "held")
    lost(one, "confirmed", times=2)
    lost(one, "held", times=3)
    lost(one, "refused", "used")
    ask(one, "get_ticket_by_id", {"ticket_id": 1})
    one.close()
    two = guarded(directory, 2)
    ask(two, "delete_ticket", {"ticket_id": 3}, "held")
    lost(two, "confirmed")
    two.recorder.guard_incomplete(4)
    two.close()
    three = guarded(directory, 3)
    ask(three, "delete_ticket", {"ticket_id": 4}, "held")
    ask(three, "delete_ticket", {"ticket_id": 4}, "confirmed")
    three.close()


def guard_of(directory: Path) -> dict:
    return data_of(directory)["guard"]


# Refusals first: nothing changes where nothing was lost


def test_a_report_without_a_lost_call_has_no_word_of_them(tmp_path):
    one = guarded(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    one.close()
    found = guard_of(tmp_path)
    assert "lost" not in found and "incomplete_sessions" not in found
    assert "lost_may_confirm" not in found["never_confirmed"]
    text = render_text(data_of(tmp_path))
    assert "Calls whose message was lost" not in text and "not complete" not in text


def test_a_lost_call_is_no_tool_of_the_tool_list_sections(tmp_path):
    lost_sessions(tmp_path)
    data = data_of(tmp_path)
    assert LOST_CALL not in data["never_called"]["tools"]
    assert LOST_CALL not in [row["tool"] for row in data["writes_without_prior_read"]]
    assert LOST_CALL not in [row["tool"] for row in data["repeated_calls"]]


def test_a_lost_call_makes_no_pair_with_the_calls_around_it(tmp_path):
    one = guarded(tmp_path, 1)
    run(one, "list_tickets", {"status": "open"})
    lost(one, "confirmed")
    run(one, "get_ticket_by_id", {"ticket_id": 1})
    one.close()
    data = data_of(tmp_path)
    assert all(LOST_CALL not in p["tools"] for p in data["pairs"])
    assert data["pairs"] == []


# The counts


def test_the_calls_are_counted_under_their_word(tmp_path):
    lost_sessions(tmp_path)
    found = guard_of(tmp_path)
    assert found["lost"] == {"held": 3, "confirmed": 3, "refused": 1}
    assert found["held"] == 3 + 2 + 1 + 1  # three lost, and four that were recorded
    assert found["confirmed"] == 3 + 1 and found["refused"] == 1


def test_the_table_by_tool_has_a_row_of_its_own_that_no_tool_has(tmp_path):
    lost_sessions(tmp_path)
    rows = {row["tool"]: row for row in guard_of(tmp_path)["tools"]}
    assert rows[LOST_CALL] == {"tool": LOST_CALL, "held": 3, "confirmed": 3, "refused": 1}
    assert LOST_CALL not in {t["name"] for t in SHOP_TOOLS}


def test_a_lost_confirmed_call_is_one_of_the_calls_passed_on(tmp_path):
    lost_sessions(tmp_path)
    data = data_of(tmp_path)
    by_tool = {row["tool"]: row for row in data["tools"]}
    assert by_tool[LOST_CALL]["calls"] == 3  # confirmed only: held and refused went nowhere
    assert by_tool[LOST_CALL]["no_response"] == 3
    assert data["totals"]["tool_calls"] == 1 + 3 + 1  # get_ticket_by_id, lost, and the confirmed


def test_a_lost_held_call_in_a_session_with_no_confirmed_call_is_never_confirmed(tmp_path):
    one = guarded(tmp_path, 1)
    lost(one, "held", times=4)
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert (never["held"], never["never_confirmed"], never["without_hash"]) == (4, 4, 0)
    assert never["never_confirmed_tool_not_known"] == 4
    assert "confirmation_not_known" not in never
    assert never["tools"] == []  # it has no tool
    text = render_text(data_of(tmp_path))
    assert "  Held calls never confirmed: 4 of 4\n" in text
    assert (
        "  Of them, with no tool on record (on lines not recorded as a request, or lost): 4\n"
        in text
    )


def test_a_lost_held_call_beside_a_confirmed_call_may_have_been_settled_by_it(tmp_path):
    one = guarded(tmp_path, 1)
    lost(one, "held", times=2)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    ask(one, "delete_ticket", {"ticket_id": 1}, "confirmed")
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert (never["held"], never["never_confirmed"]) == (3, 0)
    assert never["confirmation_not_known"] == 2 and never["never_confirmed_at_most"] == 2
    assert "never_confirmed_tool_not_known" not in never


def test_a_held_call_a_lost_confirmed_call_may_have_settled_is_in_the_range(tmp_path):
    lost_sessions(tmp_path)
    never = guard_of(tmp_path)["never_confirmed"]
    # Session one: two held calls of two tickets and two lost confirmed calls, which can have
    # settled both, and three lost held calls beside confirmed calls: five held and two confirmed,
    # so at most three. Two: one held, one lost confirmed, and its counts are not complete. Three:
    # held and confirmed.
    assert (never["held"], never["never_confirmed"]) == (7, 0)
    assert never["confirmation_not_known"] == 4 and never["never_confirmed_at_most"] == 4
    assert "lost_may_confirm" not in never  # the range says it; no call is said never confirmed
    text = " ".join(render_text(data_of(tmp_path)).split())
    assert "Held calls never confirmed: at least 0 and at most 4 of 7" in text
    assert " ".join(SENTENCES["guard_never_unknown"].split()) in text
    assert (
        "a call was confirmed on a line not recorded as a request or in a message that was lost"
        in text
    )
    assert " ".join(SENTENCES["guard_maybe"].split()) not in text


def test_a_lost_confirmed_call_settles_at_most_one_tool_and_arguments_of_held_calls(tmp_path):
    one = guarded(tmp_path, 1)
    for ticket in (1, 1, 2):
        ask(one, "delete_ticket", {"ticket_id": ticket}, "held")
    lost(one, "confirmed")
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    # The two calls of ticket 1 are not known; three held less one confirmed leaves one open.
    assert (never["never_confirmed"], never["confirmation_not_known"]) == (1, 1)
    assert never["tools"] == [{"tool": "delete_ticket", "held": 3, "never_confirmed": 1}]


def test_the_sentence_has_no_number_and_stands_with_held_calls_never_confirmed_only(tmp_path):
    one = guarded(tmp_path, 1)
    lost(one, "confirmed", times=5)  # a lost confirmed call, and no held call at all
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["never_confirmed"] == 0 and "lost_may_confirm" not in never
    assert "{n}" not in SENTENCES["guard_maybe"] and "maybe_confirmed" not in never


def test_a_session_that_is_not_complete_may_have_lost_a_confirmation_too(tmp_path):
    one = guarded(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    one.recorder.guard_incomplete(2)
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["lost_may_confirm"] is True
    assert "confirmation_not_known" not in never  # a word not written is on no record at all
    text = " ".join(render_text(data_of(tmp_path)).split())
    assert " ".join(SENTENCES["guard_maybe"].split()) in text
    assert "by a call whose word the recording could not write" in text


def test_held_calls_never_confirmed_in_clean_sessions_have_no_such_sentence(tmp_path):
    one = guarded(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["never_confirmed"] == 1 and "lost_may_confirm" not in never
    assert " ".join(SENTENCES["guard_maybe"].split()) not in " ".join(
        render_text(data_of(tmp_path)).split()
    )


# Not complete


def test_sessions_that_say_their_counts_are_not_complete_are_counted(tmp_path):
    lost_sessions(tmp_path)
    assert guard_of(tmp_path)["incomplete_sessions"] == 1


def test_the_sentences(tmp_path):
    lost_sessions(tmp_path)
    text = " ".join(render_text(data_of(tmp_path)).split())
    assert " ".join(SENTENCES["guard_lost"].split()) in text
    assert " ".join(SENTENCES["guard_incomplete"].split()) in text
    assert "Sessions whose counts of guarded calls are not complete: 1" in text
    assert "Calls whose message was lost, told by their word: 7" in text


@pytest.mark.parametrize("word", ["held", "confirmed", "refused"])
def test_the_json_report_has_the_numbers(tmp_path, word):
    lost_sessions(tmp_path)
    assert f'"{word}"' in render_json(data_of(tmp_path))


# Expected output


def guard_section(text: str) -> str:
    return text[text.index("9. The guard\n") :]


def test_the_guard_section_of_the_report_is_the_expected_text(tmp_path):
    lost_sessions(tmp_path)
    assert guard_section(render_text(data_of(tmp_path))) == SECTION.read_text()


def test_a_lost_held_or_refused_call_is_no_lost_confirmation(tmp_path):
    """Only a lost confirmed call may have confirmed a held one: held and refused ones went
    nowhere. So the held call and the two lost held calls were never confirmed."""
    one = guarded(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    lost(one, "held", times=2)
    lost(one, "refused", "used")
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["never_confirmed"] == 3 and "lost_may_confirm" not in never
    assert "confirmation_not_known" not in never
