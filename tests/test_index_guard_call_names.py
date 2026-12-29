"""`tools_seen.is_write` of a tool that no tool list named: a call without a class (a guarded
tool the recorder wrote by name, though no list named it) does not take away a class that an
earlier call had."""

import recording
from index_sessions import OK, table
from recording import BIKESHOP_TOOLS, Session
from report_sessions import day
from test_index_guard import rewritten

from vetlayer.index import reindex
from vetlayer.record import TOO_LARGE


def made(directory, number):
    saved = recording.START
    recording.START = day(number)
    try:
        return Session(directory, token_param="confirm_token", guarded_tools=["delete_ticket"])
    finally:
        recording.START = saved


def test_a_named_call_without_a_class_keeps_the_class_an_earlier_call_gave(tmp_path):
    one = made(tmp_path, 1)
    one.list_tools(BIKESHOP_TOOLS)
    one.result(one.call("delete_ticket", {"ticket_id": 1}), OK)
    one.close()

    def shrink(events):
        for event in events:
            if event["kind"] == "tools":
                event["tools"] = TOO_LARGE

    rewritten(tmp_path, shrink)
    two = made(tmp_path, 2)
    two.result(two.call("delete_ticket", {"ticket_id": 2}), OK)  # named, no class
    two.close()
    reindex(tmp_path)
    rows = {row["name"]: row for row in table(tmp_path / "index.db", "tools_seen")}
    assert rows["delete_ticket"]["listed"] == 0 and rows["delete_ticket"]["calls"] == 2
    assert rows["delete_ticket"]["is_write"] == 1
