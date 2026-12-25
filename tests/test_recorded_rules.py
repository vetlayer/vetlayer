"""R8, R12 and R14 read counts taken from recordings: fixture pairs, limits and evidence."""

import json

import pytest
from recorded_fixtures import FIXTURES, load

from vetlayer.rules import doc_url, r8, r12, r14
from vetlayer.rules.recorded import Answer, ErrorFact, Recorded


def found12(recorded, **limits):
    return r12.check(recorded, **limits).findings


def found14(recorded, **limits):
    return r14.check(recorded, **limits).findings


def findings_of(module, rule, name, **limits):
    return module.check(load(rule, name), **limits).findings


@pytest.mark.parametrize(("module", "rule"), [(r8, "r8"), (r12, "r12"), (r14, "r14")])
def test_each_rule_has_a_fixture_pair(module, rule):
    for name in ("bad", "clean"):
        assert (FIXTURES / rule / f"{name}.json").is_file()
    assert findings_of(module, rule, "bad")
    assert findings_of(module, rule, "clean") == []


@pytest.mark.parametrize(("module", "rule"), [(r8, "r8"), (r12, "r12"), (r14, "r14")])
def test_a_rule_is_silent_on_every_other_rules_clean_fixture(module, rule):
    for other in ("r8", "r12", "r14"):
        assert module.check(load(other, "clean")).findings == []


def test_r12_one_finding_with_the_three_numbers_and_the_limit():
    (found,) = found12(load("r12", "bad"))
    assert found.rule == "R12"
    assert found.severity == "warning"
    assert found.tool is None
    assert found.doc == doc_url("R12")
    assert "2 of 4 recorded sessions" in found.message
    assert "more than 100 tool calls" in found.message
    assert "most in one session: 250" in found.message
    assert found.message.endswith(found.fix) and found.fix
    (item,) = found.evidence
    assert item.field == "recording"
    assert item.note == "2 of 4 sessions; the most calls in one: 250; the limit: 100"


@pytest.mark.parametrize(
    ("counts", "over"), [([100], 0), ([101], 1), ([100, 100, 100], 0), ([0, 1, 101], 1)]
)
def test_r12_exactly_the_limit_is_clean(counts, over):
    found = found12(Recorded(sessions=counts, answers=[], errors=[]))
    assert len(found) == (1 if over else 0)


def test_r12_takes_the_limit_as_given():
    data = Recorded(sessions=[5, 6], answers=[], errors=[])
    (found,) = found12(data, limit=5)
    assert "1 of 2 recorded sessions" in found.message and "more than 5 tool calls" in found.message
    assert found12(Recorded(sessions=[5, 6], answers=[], errors=[]), limit=6) == []


def test_r12_a_single_session_is_worded_in_the_singular():
    (found,) = found12(Recorded(sessions=[101], answers=[], errors=[]))
    assert "1 of 1 recorded session made" in found.message


def test_r12_no_sessions_is_clean():
    assert found12(Recorded(sessions=[], answers=[], errors=[])) == []


def test_r14_one_finding_per_tool_with_counts_and_the_largest():
    (found,) = found14(load("r14", "bad"))
    assert found.rule == "R14"
    assert found.severity == "warning"
    assert found.tool == "list_tickets"
    assert found.doc == doc_url("R14")
    assert "2 of 3 measured answers" in found.message
    assert "are larger than 50000 bytes" in found.message
    assert "the largest is 90000 bytes" in found.message
    assert found.message.endswith(found.fix) and found.fix
    (item,) = found.evidence
    assert item.field == "recording"
    assert item.note == "2 of 3 measured answers; the largest: 90000 bytes; the limit: 50000"


def test_r14_findings_are_in_tool_name_order():
    answers = [Answer("b_tool", 10), Answer("a_tool", 10)]
    found = found14(Recorded(sessions=[], answers=answers, errors=[]), limit=5)
    assert [f.tool for f in found] == ["a_tool", "b_tool"]


@pytest.mark.parametrize(("size", "flagged"), [(49_999, 0), (50_000, 0), (50_001, 1)])
def test_r14_exactly_the_limit_is_clean(size, flagged):
    found = found14(Recorded(sessions=[], answers=[Answer("t", size)], errors=[]))
    assert len(found) == flagged


def test_r14_an_answer_without_bytes_is_not_counted_either_way():
    answers = [Answer("t", None), Answer("t", None), Answer("t", 60_000)]
    (found,) = found14(Recorded(sessions=[], answers=answers, errors=[]))
    assert "1 of 1 measured answer is larger than 50000 bytes" in found.message


def test_r14_takes_the_limit_as_given():
    answers = [Answer("t", 10), Answer("t", 11)]
    (found,) = found14(Recorded(sessions=[], answers=answers, errors=[]), limit=10)
    assert "1 of 2 measured answers" in found.message


def test_r8_counts_short_kept_messages_per_tool_as_info():
    outcome = r8.check(load("r8", "bad"))
    assert outcome.checked is True
    assert [f.tool for f in outcome.findings] == ["delete_ticket", "get_ticket_by_id"]
    first, second = outcome.findings
    assert first.rule == "R8" and first.severity == "info" and first.doc == doc_url("R8")
    assert "2 of 3 kept error messages" in first.message
    assert "have fewer than 15 words" in first.message
    assert "1 of 1 kept error message has fewer than 15 words" in second.message
    assert first.message.endswith(first.fix) and first.fix
    (item,) = first.evidence
    assert item.field == "recording"
    assert item.note == "2 of 3 kept error messages; fewer than 15 words"


@pytest.mark.parametrize(("words", "short"), [(0, 1), (4, 1), (14, 1), (15, 0), (16, 0)])
def test_r8_fifteen_words_is_the_boundary(words, short):
    outcome = r8.check(Recorded(sessions=[], answers=[], errors=[ErrorFact("t", words)]))
    assert outcome.checked is True
    assert len(outcome.findings) == short


def test_the_messages_of_the_r8_fixtures_have_the_words_the_fixtures_count():
    for name in ("bad", "clean"):
        errors = json.loads((FIXTURES / "r8" / f"{name}.json").read_text("utf-8"))["errors"]
        assert any("message" in e for e in errors)
        for error in errors:
            if "message" in error:
                assert len(error["message"].split()) == error["words"]
                assert len(error["message"]) <= 256  # a longer one is not kept


def test_the_r8_clean_fixture_holds_a_message_of_exactly_the_minimum():
    errors = json.loads((FIXTURES / "r8" / "clean.json").read_text("utf-8"))["errors"]
    assert min(e["words"] for e in errors if e["words"] is not None) == r8.MIN_WORDS == 15


def test_r8_with_no_kept_message_is_not_checked_and_says_so():
    errors = [ErrorFact("t", None), ErrorFact("u", None)]
    outcome = r8.check(Recorded(sessions=[], answers=[], errors=errors))
    assert outcome.checked is False
    assert outcome.findings == []


def test_r8_with_no_errors_at_all_is_not_checked():
    assert r8.check(Recorded(sessions=[], answers=[], errors=[])).checked is False


def test_r8_one_kept_message_among_markers_makes_it_checked():
    errors = [ErrorFact("t", None), ErrorFact("t", 2)]
    outcome = r8.check(Recorded(sessions=[], answers=[], errors=errors))
    assert outcome.checked is True
    assert "1 of 1 kept error message " in outcome.findings[0].message


def test_r8_the_not_kept_sentence_is_pinned_and_says_what_the_recorder_does():
    assert r8.NOT_KEPT == (
        "R8 was not checked: no error message was kept in the recordings. A recording keeps "
        "only the message of a protocol error, of at most 256 characters, and only with "
        "error.message on the keep list of config.toml."
    )


def test_r8_the_no_errors_sentence_is_pinned():
    assert r8.NO_ERRORS == "R8 was not checked: no recorded tool call returned an error."


def test_r8_the_length_only_sentence_is_pinned():
    assert r8.LENGTH_ONLY == (
        "R8 checked only the length of the kept error messages, not whether they name a tool "
        "or a parameter."
    )


@pytest.mark.parametrize("name", ["bad", "clean"])
def test_r8_says_only_the_length_was_checked_with_findings_and_without(name):
    assert r8.check(load("r8", name)).notes == (r8.LENGTH_ONLY,)


def test_r8_says_why_it_was_not_checked():
    none = r8.check(Recorded(sessions=[], answers=[], errors=[]))
    marked = r8.check(Recorded(sessions=[], answers=[], errors=[ErrorFact("t", None)]))
    kept = r8.check(Recorded(sessions=[], answers=[], errors=[ErrorFact("t", 9)]))
    assert (none.checked, none.notes) == (False, (r8.NO_ERRORS,))
    assert (marked.checked, marked.notes) == (False, (r8.NOT_KEPT,))
    assert (kept.checked, kept.notes) == (True, (r8.LENGTH_ONLY,))


def test_r8_findings_come_in_tool_name_order_whatever_the_order_read():
    errors = [ErrorFact("b_tool", 1), ErrorFact("a_tool", 1), ErrorFact("c_tool", 1)]
    outcome = r8.check(Recorded(sessions=[], answers=[], errors=errors))
    assert [f.tool for f in outcome.findings] == ["a_tool", "b_tool", "c_tool"]


def test_r12_with_no_session_is_not_checked_and_with_one_is():
    assert r12.check(Recorded(sessions=[], answers=[], errors=[])).checked is False
    assert r12.check(Recorded(sessions=[0], answers=[], errors=[])).checked is True


def test_r14_with_no_measured_answer_is_not_checked_and_says_so():
    answers = [Answer("t", None)]
    outcome = r14.check(Recorded(sessions=[], answers=answers, errors=[]))
    assert outcome.checked is False and outcome.findings == []
    assert outcome.notes == (r14.NO_ANSWERS,)
    assert r14.NO_ANSWERS == "R14 was not checked: no recorded tool call has an answer with a size."
    assert r14.check(Recorded(sessions=[], answers=[Answer("t", 0)], errors=[])).checked is True


def test_r14_the_largest_is_the_largest_not_the_last_seen():
    answers = [Answer("t", 900), Answer("t", 100), Answer("t", 500)]
    (found,) = found14(Recorded(sessions=[], answers=answers, errors=[]), limit=50)
    assert "the largest is 900 bytes" in found.message


def test_the_default_limits_are_those_of_the_rules():
    assert (r12.DEFAULT_LIMIT, r14.DEFAULT_LIMIT) == (100, 50_000)


def test_a_limit_of_one_is_worded_in_the_singular():
    (found,) = found12(Recorded(sessions=[2], answers=[], errors=[]), limit=1)
    assert "more than 1 tool call (" in found.message
    (found,) = found14(Recorded(sessions=[], answers=[Answer("t", 2)], errors=[]), limit=1)
    assert "larger than 1 byte (" in found.message


def test_the_titles_are_those_of_the_registry_of_rules_not_run():
    from vetlayer.rules import NOT_RUN

    titles = {rule.id: rule.title for rule in NOT_RUN}
    assert {m.ID: m.TITLE for m in (r8, r12, r14)} == {k: titles[k] for k in ("R8", "R12", "R14")}
