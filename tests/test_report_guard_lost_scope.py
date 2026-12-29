"""Which sections count a call told by the guard's word alone, whose message was lost, and what
each says when it leaves such calls out.

A lost confirmed call is a call passed on (section 1) with no tool and no arguments on record.
Section 2 counts it as `<lost>` and section 4 counts its session among those with a call passed
on; sections 3, 5 and 7 leave it out, for they need the call's tool or its place among the
others, and say so in their scope line, also when it is the only call they leave out. Section 6
leaves out every lost word, held, confirmed or refused: the tool of such a call is not on record,
so a tool listed there may have been called. The sessions are made by the real recorder and
indexed by the real index.

The expected texts in `tests/fixtures/report/guard_lost_scope_*.txt` are written by running
this file, `uv run python tests/test_report_guard_lost_scope.py`, never by hand.
"""

from pathlib import Path

import pytest
from test_report_guard import ask, guarded
from test_report_guard_count import DELETE, FIXTURES, data_of, flat, outside

from vetlayer.report import render_text

SCOPE = "This section counts the calls recorded as requests."
LINES = f"{SCOPE} Lines not recorded as a request are not among them (section 9):"
LOST_SECTION_1 = (
    "A confirmed call told by the guard's word alone, whose message was lost, has no tool and no "
    "arguments in the recording. Sections 2 and 4 count such calls, section 2 as <lost>, which is "
    "no tool; sections 3, 5, 6 and 7 do not."
)
LOST_SECTION_2 = (
    "This section counts the calls recorded as requests and, as <lost>, the confirmed calls told "
    "by their word alone."
)
LOST_SECTION_4 = (
    "This section counts the calls recorded as requests and the confirmed calls told by their "
    "word alone."
)
LOST_SECTION_6 = {
    1: (
        f"{SCOPE} 1 call told by the guard's word alone (section 9) is not among them: its tool "
        "is not on record, so a tool listed here may have been called."
    ),
    2: (
        f"{SCOPE} 2 calls told by the guard's word alone (section 9) are not among them: their "
        "tools are not on record, so a tool listed here may have been called."
    ),
}
PAIRS = "A pair or a triple is not counted across a confirmed call told by the guard's word alone."
RUNS = "A run ends at a confirmed call told by the guard's word alone."
NOR_LOST = {
    1: (
        "Nor is 1 call told by the guard's word alone: its tool is not on record, so a tool "
        "listed here may have been called."
    ),
    2: (
        "Nor are 2 calls told by the guard's word alone: their tools are not on record, so a "
        "tool listed here may have been called."
    ),
    3: (
        "Nor are 3 calls told by the guard's word alone: their tools are not on record, so a "
        "tool listed here may have been called."
    ),
}


def among(count: int) -> str:
    if count == 1:
        return "1 call passed on (section 1) is"
    return f"{count} calls passed on (section 1) are"


def part(text: str, number: int) -> str:
    """Section `number` of a report, on one line, without its heading."""
    start = text.index(f"\n{number}. ")
    end = text.find(f"\n{number + 1}. ", start + 1)
    body = text[start:] if end < 0 else text[start:end]
    return flat(body.split("\n", 2)[2])


def scope_of(text: str, number: int) -> str:
    """The first paragraph of a section, on one line, when it is a scope line, else ""."""
    start = text.index(f"\n{number}. ")
    paragraph = text[start:].split("\n", 2)[2].split("\n\n", 1)[0]
    found = flat(paragraph)
    return found if found.startswith("This section counts") else ""


def lost_alone(directory: Path, rows_after: int = 0) -> None:
    """One list_tickets row, a confirmed call lost and told by its word, and `rows_after` more
    rows; the guard's count agrees."""
    session = guarded(directory, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="confirmed")
    for number in range(rows_after):
        ask(session, "get_ticket", {"ticket_id": number})
    session.close(guard_passed_on=2 + rows_after)


# What a section says when the lost confirmed calls are all it leaves out


def test_a_lost_confirmed_call_alone_is_named_by_the_sections_that_leave_it_out(tmp_path):
    lost_alone(tmp_path)
    data = data_of(tmp_path)
    assert data["totals"]["tool_calls"] == 2
    text = render_text(data)
    assert LOST_SECTION_1 in flat(part(text, 1))
    assert "Sections 2 to 7" not in flat(text)
    assert {number: scope_of(text, number) for number in range(2, 8)} == {
        2: "",
        3: f"{SCOPE} {among(1)} not among them. {PAIRS}",
        4: "",
        5: f"{SCOPE} {among(1)} not among them.",
        6: LOST_SECTION_6[1],
        7: f"{SCOPE} {among(1)} not among them. {RUNS}",
    }
    assert "<lost>" in part(text, 2)


def test_with_a_row_after_the_lost_call_section_3_says_no_pair_is_counted_across_it(tmp_path):
    """A row, a lost confirmed call and a row: three calls passed on, and no pair or triple of
    them is known. Section 3 finds none, and its scope line says both the call it left out and
    that no pair is counted across that call, so "no session has two" reads true."""
    lost_alone(tmp_path, rows_after=1)
    text = render_text(data_of(tmp_path))
    assert scope_of(text, 3) == f"{SCOPE} {among(1)} not among them. {PAIRS}"
    three = part(text, 3)
    assert "No session has two tool calls passed on." in three
    assert "No session has three tool calls passed on." in three


def test_two_rows_before_the_lost_call_are_a_pair_and_no_triple_is_counted_across_it(tmp_path):
    """A row, a row, a lost confirmed call and a row: the two rows before it are a pair; no pair
    or triple takes in the call after it."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    ask(session, "get_ticket_by_id", {"ticket_id": 1})
    session.recorder.lost("client", guard="confirmed")
    ask(session, "get_customers", {})
    session.close(guard_passed_on=4)
    text = render_text(data_of(tmp_path))
    assert scope_of(text, 3) == f"{SCOPE} {among(1)} not among them. {PAIRS}"
    three = part(text, 3)
    assert "1 list_tickets > get_ticket_by_id" in three
    assert "get_customers" not in three
    assert "No session has three tool calls passed on." in three


def test_a_run_of_identical_calls_ends_at_a_lost_confirmed_call(tmp_path):
    """A row, a lost confirmed call and the same row: a repeat in the session, and a longest run
    of 1, which the scope line of section 7 makes true."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="confirmed")
    ask(session, "list_tickets", {"status": "open"})
    session.close(guard_passed_on=3)
    text = render_text(data_of(tmp_path))
    assert scope_of(text, 7) == f"{SCOPE} {among(1)} not among them. {RUNS}"
    assert "list_tickets 1 1 1" in part(text, 7)


def test_without_a_lost_confirmed_call_no_clause_on_pairs_or_runs(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="held")
    outside(session, "delete_ticket", DELETE, "confirmed")
    session.close(guard_passed_on=2)
    text = flat(render_text(data_of(tmp_path)))
    assert PAIRS not in text and RUNS not in text


def test_two_lost_confirmed_calls_are_counted_in_each_scope_line(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="confirmed")
    session.recorder.lost("client", guard="confirmed")
    session.close(guard_passed_on=3)
    text = render_text(data_of(tmp_path))
    for number, clause in ((3, f" {PAIRS}"), (5, ""), (7, f" {RUNS}")):
        assert scope_of(text, number) == f"{SCOPE} {among(2)} not among them.{clause}"
    assert scope_of(text, 6) == LOST_SECTION_6[2]
    assert scope_of(text, 2) == scope_of(text, 4) == ""


# Beside calls outside the rows


@pytest.mark.parametrize("unrecorded", [0, 1])
def test_beside_calls_outside_the_rows_each_section_counts_what_it_leaves_out(tmp_path, unrecorded):
    """A call held and one confirmed on lines not recorded as a request, a lost confirmed call,
    and with `unrecorded` a call lost with no word that the guard's count has. Sections 2 and 4
    leave out the call outside the rows and the one not recorded; 3, 5 and 7 the lost one too."""
    session = guarded(tmp_path, 1)
    outside(session, "delete_ticket", DELETE, "held")
    outside(session, "delete_ticket", DELETE, "confirmed")
    session.recorder.lost("client", guard="confirmed")
    if unrecorded:
        session.recorder.lost("client")
    session.close(guard_passed_on=2 + unrecorded)
    text = render_text(data_of(tmp_path))
    assert LOST_SECTION_1 in flat(part(text, 1))
    rows = 1 + unrecorded
    assert scope_of(text, 2) == f"{LOST_SECTION_2} {among(rows)} not among them."
    assert scope_of(text, 4) == f"{LOST_SECTION_4} {among(rows)} not among them."
    for number, clause in ((3, f" {PAIRS}"), (5, ""), (7, f" {RUNS}")):
        assert scope_of(text, number) == f"{SCOPE} {among(rows + 1)} not among them.{clause}"
    nor = (
        " Nor is 1 call passed on by the guard and not recorded as a call passed on."
        if unrecorded
        else ""
    )
    assert scope_of(text, 6) == (
        f"{LINES} 1 line of a held call and 1 of a confirmed call.{nor} {NOR_LOST[1]}"
    )


def test_a_call_held_outside_the_rows_beside_a_lost_confirmed_call_says_both(tmp_path):
    """Section 1 says that section 6 leaves out the held line, and which sections count the lost
    confirmed call: both are true, and neither sentence hides the other."""
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    outside(session, "delete_ticket", DELETE, "held")
    session.recorder.lost("client", guard="confirmed")
    session.close(guard_passed_on=2)
    text = render_text(data_of(tmp_path))
    first = flat(part(text, 1))
    held = (
        "Section 6 is about the calls recorded as requests: a call held on a line not recorded as "
        "a request has no tool and no arguments in the recording, and is not counted there."
    )
    assert first.endswith(f"{held} {LOST_SECTION_1}")
    for number, clause in ((3, f" {PAIRS}"), (5, ""), (7, f" {RUNS}")):
        assert scope_of(text, number) == f"{SCOPE} {among(1)} not among them.{clause}"
    assert scope_of(text, 6) == f"{LINES} 1 line of a held call. {NOR_LOST[1]}"


# Section 6 and lost words of every kind


@pytest.mark.parametrize("word", ["held", "confirmed", "refused"])
def test_section_6_leaves_out_a_lost_word_of_any_kind_and_says_so(tmp_path, word):
    """Both guarded tools are listed and the only calls of them were lost: neither tool is on
    record as called, so both stand under "Listed and never called", and the line says that one
    of them may have been called."""
    session = guarded(tmp_path, 1)
    session.recorder.lost("client", guard=word, cause="used" if word == "refused" else None)
    session.close(guard_passed_on=1 if word == "confirmed" else 0)
    text = render_text(data_of(tmp_path))
    six = scope_of(text, 6)
    assert six == LOST_SECTION_6[1]
    assert "Listed and never called" in part(text, 6)
    assert (LOST_SECTION_1 in flat(part(text, 1))) == (word == "confirmed")


def test_a_call_held_and_confirmed_both_lost_is_two_words_in_section_6(tmp_path):
    session = guarded(tmp_path, 1)
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client", guard="confirmed")
    session.close(guard_passed_on=1)
    text = render_text(data_of(tmp_path))
    assert scope_of(text, 6) == LOST_SECTION_6[2]


def test_lost_words_are_named_after_the_calls_not_recorded_in_section_6(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client", guard="refused", cause="used")
    session.recorder.lost("client", guard="confirmed")
    session.recorder.lost("client")
    session.close(guard_passed_on=3)
    text = render_text(data_of(tmp_path))
    assert scope_of(text, 6) == (
        f"{SCOPE} 1 call passed on by the guard and not recorded as a call passed on (section 9) "
        f"is not among them. {NOR_LOST[3]}"
    )


# Nothing changes without a lost word


def test_without_a_lost_word_no_sentence_on_lost_calls_is_said(tmp_path):
    session = guarded(tmp_path, 1)
    ask(session, "list_tickets", {"status": "open"})
    session.close(guard_passed_on=1)
    text = flat(render_text(data_of(tmp_path)))
    assert "This section counts" not in text
    assert "word alone" not in text


# Whole reports


def lost_alone_report(directory: Path) -> None:
    lost_alone(directory)


def lost_between_rows_report(directory: Path) -> None:
    lost_alone(directory, rows_after=1)


def lost_after_two_rows_report(directory: Path) -> None:
    session = guarded(directory, 1)
    ask(session, "list_tickets", {"status": "open"})
    ask(session, "get_ticket_by_id", {"ticket_id": 1})
    session.recorder.lost("client", guard="confirmed")
    ask(session, "get_customers", {})
    session.close(guard_passed_on=4)


REPORTS = {
    "guard_lost_scope_alone_report.txt": lost_alone_report,
    "guard_lost_scope_between_rows_report.txt": lost_between_rows_report,
    "guard_lost_scope_after_two_rows_report.txt": lost_after_two_rows_report,
}


@pytest.mark.parametrize("name", REPORTS)
def test_the_report_is_the_expected_text(tmp_path, name):
    REPORTS[name](tmp_path)
    assert render_text(data_of(tmp_path)) == (FIXTURES / name).read_text()


if __name__ == "__main__":
    import tempfile

    for name, make in REPORTS.items():
        with tempfile.TemporaryDirectory() as folder:
            make(Path(folder))
            (FIXTURES / name).write_text(render_text(data_of(Path(folder))), encoding="utf-8")
        print(f"wrote {FIXTURES / name}")
