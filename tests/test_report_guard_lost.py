"""Lost messages that the guard decided about in the report: counted under their word, in a row
that is no tool name, among the calls that were passed on when they are confirmed. A held call is
not said to be never confirmed when a lost confirmed call could be its confirmation. A recording
that says its counts are not complete is counted, with a sentence. The expected text is a file."""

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


def test_a_lost_held_call_is_not_said_to_be_never_confirmed(tmp_path):
    one = guarded(tmp_path, 1)
    lost(one, "held", times=4)
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["never_confirmed"] == 0 and never["without_hash"] == 0
    assert never["tools"] == []


def test_a_held_call_may_have_been_confirmed_by_a_lost_one_and_the_report_says_so(tmp_path):
    lost_sessions(tmp_path)
    never = guard_of(tmp_path)["never_confirmed"]
    # Session one: two held, two lost confirmed. Two: one held, one lost confirmed. Three: none.
    assert never["never_confirmed"] == 3
    assert never["lost_may_confirm"] is True
    text = " ".join(render_text(data_of(tmp_path)).split())
    assert " ".join(SENTENCES["guard_maybe"].split()) in text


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
    assert guard_of(tmp_path)["never_confirmed"]["lost_may_confirm"] is True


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
    nowhere."""
    one = guarded(tmp_path, 1)
    ask(one, "delete_ticket", {"ticket_id": 1}, "held")
    lost(one, "held", times=2)
    lost(one, "refused", "used")
    one.close()
    never = guard_of(tmp_path)["never_confirmed"]
    assert never["never_confirmed"] == 1 and "lost_may_confirm" not in never
