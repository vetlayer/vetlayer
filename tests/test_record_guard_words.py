"""What `message` and `lost` do with the word of a client's message that is not written: for each
kind of event that carries a word, for what the caller said it would do, and across calls."""

import pytest
from test_record_guard_unsaid import CALL, READ, Refusing, fill, guarded

NOTIFICATION = {"jsonrpc": "2.0", "method": "notifications/x"}
ANSWER = {"jsonrpc": "2.0", "id": 3, "result": {}}
SHAPES = {
    "request": CALL,
    "notification": NOTIFICATION,
    "answer of the client": ANSWER,
    "no message": ["not", "plain"],
}


def words_of(session) -> list[dict]:
    return [e for e in session.events() if e["kind"] == "other" and e.get("reason") == "lost"]


@pytest.mark.parametrize("shape", list(SHAPES))
@pytest.mark.parametrize("word", ["held", "confirmed"])
def test_every_kind_of_event_that_has_a_word_is_told_by_it_when_it_is_not_written(
    tmp_path, shape, word
):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("client", SHAPES[shape], guard=word)
    assert [e["guard"] for e in words_of(session) if "guard" in e] == [word]


@pytest.mark.parametrize("shape", list(SHAPES))
def test_a_refusal_of_any_kind_of_event_is_told_with_its_cause(tmp_path, shape):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("client", SHAPES[shape], guard="refused", cause="unsafe_key")
    (found,) = [e for e in words_of(session) if "guard" in e]
    assert (found["guard"], found["cause"]) == ("refused", "unsafe_key")


def test_a_word_that_the_caller_will_tell_again_is_not_told_by_the_recorder(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("client", CALL, guard="confirmed", lose_word=False)
    assert session.recorder.word_missing
    assert not [e for e in words_of(session) if "guard" in e]


def test_what_the_caller_said_is_for_that_message_only(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("client", CALL, guard="confirmed", lose_word=False)
    session.recorder.message("client", CALL, guard="held")
    assert [e["guard"] for e in words_of(session) if "guard" in e] == ["held"]


def test_the_mark_that_a_word_was_not_written_is_for_that_message_only(tmp_path):
    session = guarded(tmp_path)
    session.recorder._file = Refusing(session.recorder._file, 1)
    session.recorder.message("client", READ, lose_word=False)
    assert session.recorder.word_missing
    session.recorder._failed = False
    session.recorder._file = session.recorder._file.file
    session.recorder.message("client", {**READ, "id": 9}, lose_word=False)
    assert not session.recorder.word_missing


def test_the_plain_event_is_written_for_the_first_plain_loss_not_the_first_loss(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="held")
    session.recorder.lost("client")
    session.recorder.lost("client")
    plain = [e for e in words_of(session) if "guard" not in e]
    assert len(plain) == 1
    session.close()
    assert session.last()["lost"]["client"] == 3
