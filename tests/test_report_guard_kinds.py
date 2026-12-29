"""The sentences about lost calls for each kind of guarded session, over each transport, alone and
beside clean ones: a session that lost nothing, or lost only a message of the server, has no word of
any of them, and every other kind has the sentence of its own reason and no other."""

import pytest
from recording import START, Session
from test_proxy_guard_lost_end import said_in

from vetlayer.report import make_report, render_text

GUARDED = {"token_param": "confirm_token", "guarded_tools": ["delete_ticket"]}
CALL = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
}
NONE: set[str] = set()


def make(directory, transport, kind, guard=True):
    options = {"max_file_bytes": 8000} if kind == "full" else {}
    s = Session(directory, transport=transport, **(GUARDED if guard else {}), **options)
    s.list_tools()
    answered = s.call("get_bike", {"bike_id": 1})
    s.result(answered, {"content": []})
    if guard:
        s.recorder.message("client", CALL, guard="held")
    r = s.recorder
    if kind == "word":
        r.lost("client", guard="confirmed")
    if kind == "plain":
        r.lost("client")
    if kind == "server":
        r.lost("server")
    if kind == "unwritten":
        r.guard_incomplete(1)
    if kind == "full":
        for number in range(60):
            s.call("get_bike", {"bike_id": number})
    if kind == "stopped":
        r.note("recording_stopped")
    if kind == "again":
        r.note("recording_started_again", stopped=START, missed=2)
    if kind == "room":
        r._room = lambda size: False
        s.call("get_bike", {"bike_id": 9})
        r.message("server", {"jsonrpc": "2.0", "id": 3, "result": {}})
    if kind != "open":
        s.close()
    return s


EXPECTED = {
    "clean": NONE,
    "word": {"guard_lost"},
    "plain": {"guard_unsaid"},
    "server": NONE,
    "unwritten": {"guard_incomplete"},
    "open": {"guard_open"},
    "full": {"guard_unsaid"},
    "room": {"guard_unsaid"},
    "stopped": {"guard_unsaid"},
    "again": {"guard_unsaid"},
}


def sentences(directory) -> set[str]:
    found = said_in(render_text(make_report(directory).data))
    return {key for key, said in found.items() if said}


@pytest.mark.parametrize("transport", ["stdio", "http"])
@pytest.mark.parametrize("kind", list(EXPECTED))
@pytest.mark.parametrize("beside", [0, 3])
def test_each_kind_of_session_says_its_own_sentence_alone_or_beside_clean_ones(
    tmp_path, transport, kind, beside
):
    make(tmp_path, transport, kind)
    for number in range(beside):
        make(tmp_path, ("stdio", "http")[number % 2], "clean")
    assert sentences(tmp_path) == EXPECTED[kind]


@pytest.mark.parametrize("kind", ["plain", "open", "stopped", "full"])
def test_a_session_without_the_guard_gives_no_reason_beside_a_clean_guarded_one(tmp_path, kind):
    make(tmp_path, "stdio", "clean")
    make(tmp_path, "http", kind, guard=False)
    assert sentences(tmp_path) == NONE
