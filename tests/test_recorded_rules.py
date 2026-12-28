"""R8, R12 and R14 read counts taken from recordings: fixture pairs, limits and evidence."""

import json

import pytest
from recorded_fixtures import FIXTURES, load
from recording import Session, tool

from vetlayer.rules import doc_url, r8, r12, r14
from vetlayer.rules.recorded import Answer, ErrorFact, Recorded
from vetlayer.summary import _R8_NOTE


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


def r8_of(*errors, indexed=None):
    return r8.check(Recorded(sessions=[], answers=[], errors=errors), indexed)


def fact(words, names_tool=True, names_param=True, tool="t"):
    return ErrorFact(tool, words, names_tool, names_param)


def test_r8_counts_the_short_and_the_nameless_messages_per_tool_as_info():
    outcome = r8.check(load("r8", "bad"))
    assert outcome.checked is True
    first, second, third = outcome.findings
    assert [f.tool for f in outcome.findings] == [
        "delete_ticket",
        "get_ticket_by_id",
        "put_ticket_by_id",
    ]
    assert first.rule == "R8" and first.severity == "info" and first.doc == doc_url("R8")
    assert first.message == (
        "2 of 3 error messages have fewer than 15 words, "
        f"2 of 3 name no other tool and no parameter: {r8.FIX}"
    )
    assert second.message == (
        f"1 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no "
        f"parameter: "
        f"{r8.FIX}"
    )
    assert third.message == f"1 of 1 error message names no other tool and no parameter: {r8.FIX}"
    assert first.fix == r8.FIX
    assert [(f.evidence[0].field, f.evidence[0].note) for f in outcome.findings] == [
        (
            "recording",
            "2 of 3 error messages have fewer than 15 words, 2 of 3 name no other tool and no "
            "parameter",
        ),
        (
            "recording",
            "1 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no "
            "parameter",
        ),
        (
            "recording",
            "0 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no "
            "parameter",
        ),
    ]
    assert all(len(f.evidence) == 1 for f in outcome.findings)


@pytest.mark.parametrize(("words", "short"), [(0, 1), (4, 1), (14, 1), (15, 0), (16, 0)])
def test_r8_fifteen_words_is_the_boundary(words, short):
    outcome = r8_of(fact(words))
    assert outcome.checked is True and outcome.notes == ()
    assert len(outcome.findings) == short


@pytest.mark.parametrize(
    ("names_tool", "names_param", "counted", "known"),
    [
        (False, False, True, True),
        (True, False, False, True),
        (False, True, False, True),
        (True, True, False, True),
        (True, None, False, True),
        (None, True, False, True),
        (False, None, False, False),
        (None, False, False, False),
        (None, None, False, False),
    ],
)
def test_r8_a_message_is_nameless_only_when_both_facts_are_known_and_false(
    names_tool, names_param, counted, known
):
    outcome = r8_of(fact(15, names_tool, names_param))
    assert outcome.checked is True
    assert len(outcome.findings) == counted
    assert outcome.notes == (() if known else (r8.NOT_IN_FULL,))


def test_r8_says_in_the_evidence_for_how_many_messages_the_names_are_not_known():
    (found,) = r8_of(fact(3, None, None), fact(20, False, False), fact(20)).findings
    assert found.message == (
        f"1 of 3 error messages has fewer than 15 words, 1 of 3 names no other tool and no "
        f"parameter: "
        f"{r8.FIX}"
    )
    assert found.evidence[0].note == (
        "1 of 3 error messages has fewer than 15 words, 1 of 3 names no other tool and no "
        "parameter (not known for 1 of 3)"
    )


@pytest.mark.parametrize(
    ("total", "short", "nameless", "message", "note"),
    [
        (1, 1, 1, "1 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no "
         "parameter", None),
        (1, 1, 0, "1 of 1 error message has fewer than 15 words",
         "1 of 1 error message has fewer than 15 words, 0 of 1 names no other tool and no "
         "parameter"),
        (1, 0, 1, "1 of 1 error message names no other tool and no parameter",
         "0 of 1 error message has fewer than 15 words, 1 of 1 names no other tool and no "
         "parameter"),
        (3, 1, 2, "1 of 3 error messages has fewer than 15 words, 2 of 3 name no other tool and no "
         "parameter", None),
        (3, 2, 1, "2 of 3 error messages have fewer than 15 words, 1 of 3 names no other tool "
         "and no parameter", None),
        (3, 3, 0, "3 of 3 error messages have fewer than 15 words",
         "3 of 3 error messages have fewer than 15 words, 0 of 3 name no other tool and no "
         "parameter"),
        (3, 0, 3, "3 of 3 error messages name no other tool and no parameter",
         "0 of 3 error messages have fewer than 15 words, 3 of 3 name no other tool and no "
         "parameter"),
        (2, 0, 1, "1 of 2 error messages names no other tool and no parameter",
         "0 of 2 error messages have fewer than 15 words, 1 of 2 names no other tool and no "
         "parameter"),
    ],
)  # fmt: skip
def test_r8_every_form_of_its_message_and_evidence_agrees_and_the_summary_reads_it(
    total, short, nameless, message, note
):
    errors = [
        fact(2 if number < short else 20, *([False] * 2 if number >= total - nameless else []))
        for number in range(total)
    ]
    (found,) = r8_of(*errors).findings
    note = message if note is None else note
    assert found.message == f"{message}: {r8.FIX}"
    assert found.evidence[0].note == note
    unknown = r8_of(*errors, fact(20, None, None)).findings[0].evidence[0].note
    for said in (note, unknown):
        assert _R8_NOTE.fullmatch(said)[1] == "15", said


SHOP = [
    tool("delete_ticket", ["ticket_id"]),
    tool("get_ticket_by_id", ["ticket_id"]),
    tool("put_ticket_by_id", ["ticket_id", "status"]),
    tool("get_tickets", ["status"]),
    tool("get_customers", []),
    tool("get_customer_by_id", ["customer_id"]),
]


@pytest.mark.parametrize("name", ["bad", "clean"])
def test_the_facts_of_the_r8_fixtures_are_those_the_recorder_writes(tmp_path, name):
    errors = json.loads((FIXTURES / "r8" / f"{name}.json").read_text("utf-8"))["errors"]
    session = Session(tmp_path)
    session.list_tools(SHOP)
    messages = [error for error in errors if "message" in error]
    assert messages
    for error in messages:
        result = {"isError": True, "content": [{"type": "text", "text": error["message"]}]}
        session.result(session.call(error["tool"], {}), result)
        written = session.last()
        assert written["tool"] == error["tool"]
        read = ErrorFact._fields[1:]  # the facts R8 reads
        assert {key: written["error"][key] for key in read} == {key: error[key] for key in read}


def test_the_r8_clean_fixture_holds_a_message_of_exactly_the_minimum():
    errors = json.loads((FIXTURES / "r8" / "clean.json").read_text("utf-8"))["errors"]
    assert min(e["words"] for e in errors if e["words"] is not None) == r8.MIN_WORDS == 15


def test_r8_with_no_word_count_is_not_checked_and_says_so():
    outcome = r8_of(ErrorFact("t", None), ErrorFact("u", None, True, True))
    assert outcome == (False, [], (r8.NO_WORD_COUNT,))


def test_r8_with_no_errors_at_all_is_not_checked():
    assert r8_of() == (False, [], (r8.NO_ERRORS,))


def test_r8_leaves_an_error_without_a_word_count_out_of_every_count_and_says_so():
    outcome = r8_of(ErrorFact("t", None), ErrorFact("t", None, False, False), fact(2))
    assert outcome.checked is True and outcome.notes == (r8.NOT_IN_FULL,)
    assert "1 of 1 error message " in outcome.findings[0].message


def test_r8_the_sentences_about_errors_recorded_without_the_facts_are_pinned():
    assert r8.NO_WORD_COUNT == (
        "R8 was not checked: the recordings do not say how many words any error message has."
    )
    assert r8.NOT_IN_FULL == (
        "R8 could not check every error in full: for some, the recordings do not say how many "
        "words the message has, or whether it names another tool or a parameter."
    )


def test_r8_the_no_errors_sentence_is_pinned():
    assert r8.NO_ERRORS == "R8 was not checked: no recorded tool call returned an error."


def test_r8_with_every_fact_has_nothing_to_add_with_findings_and_without():
    assert r8_of(fact(20)) == (True, [], ())
    short = r8_of(fact(2, False, False))
    assert short.notes == () and len(short.findings) == 1


def test_r8_findings_come_in_tool_name_order_whatever_the_order_read():
    errors = [fact(1, tool="b_tool"), fact(1, tool="a_tool"), fact(20, False, False, "c_tool")]
    outcome = r8_of(*errors)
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
