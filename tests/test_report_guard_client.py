"""Section 9 of `vetlayer report --client NAME`: it is about the sessions of that client, as the
sections above it are. Two clients, the guard on in the sessions of both."""

import pytest
import recording
from index_sessions import initialize
from report_sessions import SHOP_TOOLS, day
from test_report_guard import ask

from vetlayer.report import make_report, render_text

DESK = "bike-desk"
PHONE = "bike-phone"


def session(directory, number: int, client: str, names, *, listed: bool = True):
    """A session of `client` on day `number` with the guard on for the tools `names`."""
    saved = recording.START
    recording.START = day(number)
    try:
        made = recording.Session(directory, token_param="confirm_token", guarded_tools=names)
    finally:
        recording.START = saved
    initialize(made, client={"name": client, "version": "1"})
    if listed:
        made.list_tools(SHOP_TOOLS)
    return made


@pytest.fixture
def two_clients(tmp_path):
    """Two sessions of the desk, one of them without a tool list, and three of the phone."""
    desk = session(tmp_path, 1, DESK, {"delete_ticket", "old_desk_tool"})
    ask(desk, "delete_ticket", {"ticket_id": 1}, "held")
    ask(desk, "put_ticket_by_id", {"ticket_id": 1})
    desk.recorder.message("client", 7, guard="refused", cause="unreadable")
    desk.close()
    session(tmp_path, 2, DESK, {"old_desk_tool"}, listed=False).close()
    for number in (3, 4, 5):
        phone = session(tmp_path, number, PHONE, {"post_tickets", "old_phone_tool"})
        ask(phone, "post_tickets", {"subject": "bell"}, "refused", "used")
        for _ in range(number):
            phone.recorder.message("client", [8], guard="refused", cause="lookalike")
        phone.close()
    return tmp_path


def section(directory, client: str | None, since: str | None = None) -> dict:
    return make_report(directory, since, client=client).data["guard"]


def test_the_sessions_with_the_guard_on_are_those_of_the_client(two_clients):
    assert section(two_clients, DESK)["sessions"] == 2
    assert section(two_clients, PHONE)["sessions"] == 3
    assert section(two_clients, None)["sessions"] == 5


def test_the_lines_refused_outside_calls_are_those_of_the_client(two_clients):
    desk = [{"cause": "unreadable", "count": 1}]
    phone = [{"cause": "lookalike", "count": 12}]
    assert section(two_clients, DESK)["refused_outside_calls"] == desk
    assert section(two_clients, PHONE)["refused_outside_calls"] == phone
    assert section(two_clients, None)["refused_outside_calls"] == phone + desk


def test_the_sessions_with_a_tool_list_are_those_of_the_client(two_clients):
    def counts(client):
        found = section(two_clients, client)["guarded_not_listed"]
        return found["sessions"], found["sessions_without_tool_list"]

    assert (counts(DESK), counts(PHONE), counts(None)) == ((1, 1), (3, 0), (4, 1))


def test_the_guarded_names_that_no_list_names_are_those_of_the_client(two_clients):
    def names(client):
        found = section(two_clients, client)["guarded_not_listed"]["tools"]
        return [(row["tool"], row["sessions"]) for row in found]

    assert names(DESK) == [("old_desk_tool", 1)]
    assert names(PHONE) == [("old_phone_tool", 3)]
    assert names(None) == [("old_phone_tool", 3), ("old_desk_tool", 1)]


def test_the_calls_of_the_section_are_those_of_the_client(two_clients):
    desk, phone = section(two_clients, DESK), section(two_clients, PHONE)
    assert [row["tool"] for row in desk["tools"]] == ["delete_ticket"]
    assert [row["tool"] for row in phone["tools"]] == ["post_tickets"]
    assert desk["writes_not_guarded"]["guard_on"] == [{"tool": "put_ticket_by_id", "calls": 1}]
    assert phone["writes_not_guarded"]["guard_on"] == []


def test_the_window_and_the_client_hold_together(two_clients):
    found = section(two_clients, PHONE, "2026-03-05")
    assert found["sessions"] == 1
    assert found["refused_outside_calls"] == [{"cause": "lookalike", "count": 5}]
    assert found["guarded_not_listed"]["tools"] == [{"tool": "old_phone_tool", "sessions": 1}]
    assert section(two_clients, DESK, "2026-03-05")["sessions"] == 0


def test_the_text_for_one_client_has_nothing_of_the_other(two_clients):
    text = render_text(make_report(two_clients, client=DESK).data)
    assert "old_desk_tool" in text and "delete_ticket" in text
    assert "phone" not in text and "lookalike" not in text and "Calls refused: 0" in text
