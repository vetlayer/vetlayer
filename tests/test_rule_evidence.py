"""The shared builders for the evidence items rules attach."""

from vetlayer.rules import evidence, words
from vetlayer.rules.finding import Evidence


def test_write_evidence_for_a_name_and_a_description_span():
    assert evidence.write_evidence("delete", "name", 0, 6) == Evidence(
        field="name", start=0, end=6, note='write verb "delete"'
    )
    assert evidence.write_evidence("create", "description", 3, 9) == Evidence(
        field="description", start=3, end=9, note='write verb "create"'
    )


def test_write_evidence_for_the_annotation_has_no_span():
    assert evidence.write_evidence("destructiveHint", "annotations", None, None) == Evidence(
        field="annotations", note="destructiveHint is true"
    )


def test_parameter_count():
    assert evidence.parameter_count({"properties": {"a": {}, "b": {}}}) == 2
    assert evidence.parameter_count({"properties": []}) == 0
    assert evidence.parameter_count({}) == 0


def test_the_word_lists_module_does_not_build_evidence():
    assert not hasattr(words, "Evidence")
    assert not hasattr(words, "write_evidence")
    assert not hasattr(words, "parameter_count")


def test_counted_uses_the_singular_for_one():
    assert evidence.counted(1, "word") == "1 word"
    assert evidence.counted(0, "word") == "0 words"
    assert evidence.counted(2, "word") == "2 words"


def test_item_builders():
    assert evidence.surface_evidence("n") == Evidence(field="surface", note="n")
    assert evidence.text_evidence("name", "n", "other") == Evidence(
        tool="other", field="name", note="n"
    )
    assert evidence.parameter_evidence("p", "n", 1, 4) == Evidence(
        field="parameter", parameter="p", start=1, end=4, note="n"
    )
    assert evidence.parameter_evidence("p", "n") == Evidence(
        field="parameter", parameter="p", note="n"
    )
    assert evidence.required_evidence(7) == Evidence(field="required", note="7 required parameters")
