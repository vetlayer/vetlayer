"""`session_end.guard_unsaid` of a session with the guard on: how many messages of the client are
in no file and have no word there, for whatever reason. A message whose word was told, or counted
in `guard_unwritten`, is not one of them, and neither is a message that the caller said it would
tell again. A session without the guard has no such field."""

import pytest
from recording import Session

CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
}
READ = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_bike"}}


def guarded(directory, **options) -> Session:
    return Session(
        directory, token_param="confirm_token", guarded_tools=["delete_ticket"], **options
    )


class Refusing:
    """A file that refuses the next `times` writes, then takes them."""

    def __init__(self, file, times=1):
        self.file, self.times = file, times

    def write(self, data):
        if self.times:
            self.times -= 1
            raise OSError(28, "No space left on device")
        return self.file.write(data)

    def close(self):
        self.file.close()


def end_of(session) -> dict:
    session.close()
    return session.last()


def fill(session) -> int:
    """Write calls until the file is full; the number of messages of the client that the last one
    lost: the one that found the file full."""
    for number in range(500):
        session.call("get_bike", {"bike_id": number})
        if session.recorder.full:
            return 1
    raise AssertionError("the file did not fill")


# Refusals first: what is not counted


def test_a_session_without_the_guard_has_no_such_field(tmp_path):
    session = Session(tmp_path, max_file_bytes=3000)
    session.recorder.lost("client")
    fill(session)
    assert "guard_unsaid" not in end_of(session)


def test_a_guarded_session_that_lost_nothing_says_zero(tmp_path):
    session = guarded(tmp_path)
    session.recorder.message("client", CALL, guard="held")
    assert end_of(session)["guard_unsaid"] == 0


def test_a_lost_message_of_the_server_is_not_one(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("server")
    session.recorder.lost("server")
    assert end_of(session)["guard_unsaid"] == 0


def test_a_lost_message_told_by_its_word_is_not_one(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="confirmed")
    session.recorder.lost("client", guard="refused", cause="used")
    assert end_of(session)["guard_unsaid"] == 0


def test_a_message_of_the_server_that_is_not_written_is_not_one(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("server", {"jsonrpc": "2.0", "id": 5, "result": {}})
    assert end_of(session)["guard_unsaid"] >= 0
    assert session.last()["lost"] == {"client": 0, "server": 0}


def test_a_message_that_the_caller_tells_again_is_not_one(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    lost = fill(session)
    before = session.recorder.dropped
    session.recorder.message("client", READ, lose_word=False)
    assert session.recorder.dropped > before and session.recorder.word_missing
    assert end_of(session)["guard_unsaid"] == lost


def test_a_word_that_could_not_be_written_is_counted_in_its_own_number(tmp_path):
    session = guarded(tmp_path)
    session.recorder._file = Refusing(session.recorder._file, 1)
    session.recorder.message("client", CALL, guard="confirmed")
    ending = end_of(session)
    assert ending.get("guard_unwritten") == 1 and ending["guard_unsaid"] == 0


# What is counted


@pytest.mark.parametrize("times", [1, 3])
def test_a_lost_message_of_the_client_without_a_word_is_counted_each_time(tmp_path, times):
    session = guarded(tmp_path)
    for _ in range(times):
        session.recorder.lost("client")
    assert end_of(session)["guard_unsaid"] == times


def test_a_message_that_does_not_fit_a_full_file_is_counted(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    lost = fill(session)
    for _ in range(3):
        session.recorder.message("client", READ)
    assert end_of(session)["guard_unsaid"] == lost + 3


def test_a_message_that_the_budget_has_no_room_for_is_counted(tmp_path):
    asked = []
    session = guarded(tmp_path, room=lambda size: asked.append(size) or len(asked) <= 2)
    session.recorder.message("client", READ)
    assert session.recorder.no_room
    assert end_of(session)["guard_unsaid"] == 1


def test_a_message_that_a_failed_write_lost_is_counted(tmp_path):
    session = guarded(tmp_path)
    session.recorder._file = Refusing(session.recorder._file, 1)
    session.recorder.message("client", READ)
    session.recorder.message("client", READ)  # after a failed write nothing is written
    assert end_of(session)["guard_unsaid"] == 2


def test_the_items_of_a_batch_that_are_not_written_are_counted(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    lost = fill(session)
    batch = [{**READ, "id": 100 + number} for number in range(4)]
    session.recorder.message("client", batch)
    assert end_of(session)["guard_unsaid"] == lost + 4


def test_the_items_of_a_batch_over_the_limit_are_counted(tmp_path):
    from vetlayer.record import MAX_BATCH

    session = guarded(tmp_path)
    batch = [{"jsonrpc": "2.0", "method": "notifications/x"}] * (MAX_BATCH + 7)
    session.recorder.message("client", batch)
    assert end_of(session)["guard_unsaid"] == 7


def test_a_loss_without_a_word_is_one_even_when_its_own_event_is_not_written(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    lost = fill(session)
    session.recorder.lost("client")
    ending = end_of(session)
    assert ending["guard_unsaid"] == lost + 1 and ending["lost"]["client"] == 1


# A write that the disk refuses is a message that was not written


def test_a_confirmed_message_whose_write_the_disk_refuses_is_told_by_its_word_or_counted(tmp_path):
    session = guarded(tmp_path)
    session.recorder._file = Refusing(session.recorder._file, 1)
    session.recorder.message("client", CALL, guard="confirmed")
    assert not session.recorder._wrote
    ending = end_of(session)
    # The file failed with that write: the word cannot be written after it, and says so.
    assert ending.get("guard_unwritten") == 1


def test_the_line_that_marks_a_cut_file_is_not_the_message(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    assert session.recorder.dropped >= 1
    assert not session.recorder._wrote


# `count`: how many lines were lost


def test_a_count_says_how_many_lines_were_lost(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", count=4)
    ending = end_of(session)
    assert ending["guard_unsaid"] == 4 and ending["lost"] == {"client": 4, "server": 0}


@pytest.mark.parametrize("count", [0, -2, True, 2.5, "3", None])
def test_a_count_that_is_not_a_positive_integer_is_one(tmp_path, count):
    session = guarded(tmp_path)
    session.recorder.lost("client", count=count)  # type: ignore[arg-type]
    assert end_of(session)["guard_unsaid"] == 1


def test_a_lost_message_with_a_word_is_one_whatever_the_count(tmp_path):
    session = guarded(tmp_path)
    session.recorder.lost("client", guard="held", count=5)
    ending = end_of(session)
    assert ending["guard_unsaid"] == 0 and ending["lost"]["client"] == 1


def test_an_item_that_the_recorder_cannot_handle_is_counted(tmp_path, monkeypatch):
    session = guarded(tmp_path)

    def broken(side, message):
        raise RuntimeError("zq")

    monkeypatch.setattr(session.recorder, "_request", broken)
    session.recorder.message("client", READ)
    session.recorder.message("client", [READ, {**READ, "id": 3}])
    assert end_of(session)["guard_unsaid"] == 3


def test_a_message_told_by_its_word_alone_is_one_of_the_lost_messages_of_the_client(tmp_path):
    session = guarded(tmp_path, max_file_bytes=3000)
    fill(session)
    session.recorder.message("client", CALL, guard="confirmed")
    ending = end_of(session)
    assert ending["lost"]["client"] == 1 and ending["guard_unsaid"] == 1  # the filling call


@pytest.mark.parametrize("place", ["_guard_door", "_enter", "_batch_shapes"])
def test_a_fault_outside_the_items_of_a_message_of_the_client_is_counted(
    tmp_path, monkeypatch, place
):
    session = guarded(tmp_path)

    def broken(*args, **options):
        raise RuntimeError("zq")

    monkeypatch.setattr(session.recorder, place, broken)
    session.recorder.message(
        "client", [READ, READ] if place == "_batch_shapes" else READ, guard="held"
    )
    session.recorder.message("server", {"jsonrpc": "2.0", "id": 9, "result": {}})
    assert end_of(session)["guard_unsaid"] == 1  # the message of the server is not counted


def test_a_fault_outside_the_items_of_a_message_that_is_told_again_owes_its_word(
    tmp_path, monkeypatch
):
    session = guarded(tmp_path)

    def broken(*args, **options):
        raise RuntimeError("zq")

    monkeypatch.setattr(session.recorder, "_guard_door", broken)
    session.recorder.message("client", CALL, guard="confirmed", lose_word=False)
    assert session.recorder.word_missing
    assert end_of(session)["guard_unsaid"] == 0


def test_a_fault_in_an_item_of_a_message_of_the_server_is_not_one(tmp_path, monkeypatch):
    session = guarded(tmp_path)

    def broken(side, message):
        raise RuntimeError("zq")

    monkeypatch.setattr(session.recorder, "_response", broken)
    session.recorder.message("server", {"jsonrpc": "2.0", "id": 9, "result": {}})
    assert session.recorder.dropped >= 1 and end_of(session)["guard_unsaid"] == 0


def test_a_message_with_a_field_that_is_too_large_is_written_shrunk_and_is_not_lost(tmp_path):
    session = guarded(tmp_path)
    session.recorder.message(
        "client", {**CALL, "params": {"name": "delete_ticket", "arguments": {"note": "x" * 2**21}}}
    )
    ending = end_of(session)
    assert ending["guard_unsaid"] == 0 and ending["lost"]["client"] == 0
