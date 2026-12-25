"""The guard, one decision at a time: every row of its decision order and every cause."""

import vetlayer.record as record


def test_the_recorder_gives_its_one_definition_of_lookalike_and_of_a_canonical_id():
    assert {"fold", "lookalike", "id_kind"} <= set(record.__all__)
    assert record.fold("NA-me\u200b ") == "name"
    assert record.lookalike({"Name": 1}, ("name",)) is True
    assert record.lookalike({"name": 1, "other": 2}, ("name",)) is False
    assert record.id_kind(7) == "int"
    assert record.id_kind("a-1") == "str"
    assert record.id_kind(True) is None
    assert not hasattr(record, "_fold")
    assert not hasattr(record, "_lookalike")
    assert not hasattr(record, "_id_kind")
