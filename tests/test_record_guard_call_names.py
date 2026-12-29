"""A call to a guarded tool that no tool list of the session names is written with its name.

The names are the user's own words from the config and are in the `guard` events of the file. A
call whose name is exactly one of them is written with it, listed or not. Any other name stays
`<unlisted>`, a look-alike too. Only the name: the arguments of such a call follow the rules for
an unlisted tool, and the tool does not become known.
"""

import random

import pytest
from recording import BIKESHOP_TOOLS, Session, tool

from vetlayer.record import UNLISTED, Allowlist

GUARDED = ["delete_ticket", "post_tickets"]
KEEP_ALL = Allowlist.parse(["*:args.ticket_id", "*:args.note"])


def guarded(directory, tools=GUARDED, **options) -> Session:
    return Session(directory, token_param="confirm_token", guarded_tools=tools, **options)


def call_events(session: Session) -> list[dict]:
    return [
        e for e in session.events() if e["kind"] == "request" and e.get("method") == "tools/call"
    ]


def names(session: Session) -> list[str]:
    return [e["tool"] for e in call_events(session)]


# Refusals: a name that is not exactly a word of the config stays `<unlisted>`


@pytest.mark.parametrize(
    "name",
    [
        "Delete_ticket",
        "DELETE_TICKET",
        "delete-ticket",
        "delete ticket",
        " delete_ticket",
        "delete_ticket ",
        "delete_ticket\n",
        "delete_ticke",
        "delete_ticket2",
        "delete_tіcket",  # a Cyrillic letter
        "delete_ticket\u200b",
        "d" * 300,
        "",
        None,
        7,
        ["delete_ticket"],
        {"name": "delete_ticket"},
        b"delete_ticket",
    ],
)
def test_a_look_alike_is_not_written_by_name(tmp_path, name):
    session = guarded(tmp_path)
    session.call(name, {"ticket_id": 7})
    assert names(session) == [UNLISTED]


def test_a_long_name_is_not_written_even_when_the_config_has_it(tmp_path):
    long = "x" * 300
    session = guarded(tmp_path, [long])
    session.call(long)
    assert names(session) == [UNLISTED]


@pytest.mark.parametrize(
    "word", ["<unlisted>", "a<b", "a>b", "<redacted:3>", "two  spaces", "caf\u00e9", "a\tb"]
)
def test_a_name_of_the_config_that_is_not_clean_is_not_written_on_a_call(tmp_path, word):
    session = guarded(tmp_path, [word, "delete_ticket"])
    session.call(word)
    session.call("delete_ticket")
    assert names(session) == [UNLISTED, "delete_ticket"]


def test_a_name_in_a_guard_event_that_is_too_large_is_not_written_on_a_call(tmp_path, monkeypatch):
    import vetlayer.record as record

    monkeypatch.setattr(record, "MAX_LINE_BYTES", 400)
    many = [f"tool_{n:03d}_" + "k" * 100 for n in range(30)]
    session = guarded(tmp_path, many)
    written = {
        n
        for e in session.of_kind("guard")
        for n in e["tools"]
        if isinstance(n, str) and n != record.TOO_LARGE
    }
    session.call(many[0])
    session.call(many[-1])
    for call, name in zip(call_events(session), (many[0], many[-1]), strict=True):
        assert call["tool"] == (name if name in written else UNLISTED)


def test_a_recorder_without_a_token_parameter_is_as_before(tmp_path):
    session = Session(tmp_path, guarded_tools=GUARDED)
    session.call("delete_ticket", {"ticket_id": 7})
    assert names(session) == [UNLISTED]
    assert b"delete_ticket" not in session.raw()


def test_a_recorder_with_a_token_parameter_and_no_names_is_as_before(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    session.call("delete_ticket", {"ticket_id": 7})
    assert names(session) == [UNLISTED]


def test_a_name_that_is_not_guarded_is_unlisted_beside_one_that_is(tmp_path):
    session = guarded(tmp_path)
    session.call("get_bike", {"bike_id": 1})
    session.call("delete_ticket", {"ticket_id": 1})
    assert names(session) == [UNLISTED, "delete_ticket"]


# Only the name


def test_an_unlisted_guarded_call_has_no_class_and_no_listed_tool_and_follows_the_unlisted_rules(
    tmp_path,
):
    allowlist = Allowlist.parse(["delete_ticket:args.ticket_id"])
    plain = guarded(tmp_path / "plain", ["other"], allowlist=allowlist)
    named = guarded(tmp_path / "named", allowlist=allowlist)
    arguments = {"ticket_id": 7, "note": "zq-note", "confirm_token": "zq-token"}
    for session in (plain, named):
        session.call("delete_ticket", arguments)
    (a,), (b,) = call_events(plain), call_events(named)
    assert a["tool"] == UNLISTED and b["tool"] == "delete_ticket"
    assert "class" not in b
    for key in ("args", "args_hash"):
        assert a[key] == b[key]
    assert b"zq-note" not in named.raw() and b"zq-token" not in named.raw()


def test_the_allowlist_of_the_tool_name_does_not_apply_to_an_unlisted_call(tmp_path):
    allowlist = Allowlist.parse(["delete_ticket:args.ticket_id"])
    session = guarded(tmp_path, allowlist=allowlist)
    session.call("delete_ticket", {"ticket_id": 7})
    (event,) = call_events(session)
    assert "7" not in str(event["args"])
    session.list_tools()
    session.call("delete_ticket", {"ticket_id": 8})
    assert "8" in str(call_events(session)[1]["args"])


def test_the_answer_to_an_unlisted_guarded_call_carries_its_name_and_no_value(tmp_path):
    allowlist = Allowlist.parse(["delete_ticket:args.ticket_id"])
    session = guarded(tmp_path, allowlist=allowlist)
    request_id = session.call("delete_ticket", {"ticket_id": 7})
    session.result(request_id, {"content": [{"type": "text", "text": "zq-secret-answer"}]})
    answer = session.last()
    assert answer["tool"] == "delete_ticket" and answer["ok"] is True
    assert b"zq-secret-answer" not in session.raw()


def test_the_error_facts_of_an_unlisted_guarded_call_do_not_know_the_tool(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([tool("get_bike", ["bike_id"])])
    request_id = session.call("delete_ticket", {"ticket_id": 7})
    session.result(request_id, error={"code": -1, "message": "delete_ticket failed; use get_bike"})
    error = session.last()["error"]
    assert error["names_called_tool"] is True and error["names_tool"] is True
    assert error["names_param"] is None  # the tool is not known


def test_the_token_parameter_rule_holds_for_an_unlisted_guarded_call(tmp_path):
    session = guarded(tmp_path, allowlist=KEEP_ALL)
    session.call(
        "delete_ticket", {"ticket_id": 7, "CONFIRM_TOKEN": "zq-token", "Confirm-Token": "zq-t2"}
    )
    assert b"zq-token" not in session.raw() and b"zq-t2" not in session.raw()


# What stays as it was


def test_a_listed_tool_is_written_as_listed_with_its_class(tmp_path):
    session = guarded(tmp_path)
    session.list_tools()
    session.call("delete_ticket", {"ticket_id": 7})
    assert names(session) == ["delete_ticket"]
    assert "class" in call_events(session)[0]


def test_a_guarded_call_before_the_list_is_named_and_after_it_is_the_same(tmp_path):
    session = guarded(tmp_path)
    session.call("delete_ticket", {"ticket_id": 7})
    session.list_tools()
    session.call("delete_ticket", {"ticket_id": 7})
    first, second = call_events(session)
    assert first["tool"] == second["tool"] == "delete_ticket"
    assert "class" not in first and "class" in second
    assert first["args_hash"] == second["args_hash"]


def test_the_name_of_a_tool_that_the_list_could_not_register_is_written_when_guarded(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([tool("delete_ticket\n", ["ticket_id"]), tool("get_bike")])
    session.call("delete_ticket")
    assert names(session) == ["delete_ticket"]


# The property: a written name is in the config, in a list of the session, or `<unlisted>`


PIECES = [
    "delete_ticket",
    "post_tickets",
    "get_bike",
    "Delete_ticket",
    "x",
    "a b",
    "<",
    "é",
    "",
    "k" * 201,
]


@pytest.mark.parametrize("seed", range(120))
def test_a_written_name_is_in_the_config_or_a_list_or_unlisted(tmp_path, seed):
    rng = random.Random(seed)

    def word() -> str:
        return "".join(
            rng.choice(PIECES[:7] + PIECES[7:]) if rng.random() < 0.3 else rng.choice("ab_ <>-é")
            for _ in range(rng.randint(0, 3))
        )

    config = [word() for _ in range(rng.randint(0, 4))] + rng.sample(PIECES, 2)
    config = [w for w in config if isinstance(w, str) and w]
    session = Session(
        tmp_path,
        **({"token_param": "t", "guarded_tools": config} if rng.random() < 0.8 else {}),
    )
    listed = [rng.choice(PIECES) for _ in range(rng.randint(0, 3))]
    if rng.random() < 0.5:
        session.list_tools([tool(n) for n in listed if n])
    asked = [rng.choice(PIECES + config + [word()]) for _ in range(6)]
    for name in asked:
        session.call(name)
    lists = {t["name"] for e in session.of_kind("tools") for t in e["tools"] if isinstance(t, dict)}
    written = {n for e in session.of_kind("guard") for n in e["tools"]}
    for event in call_events(session):
        name = event["tool"]
        assert name == UNLISTED or name in written or name in lists, name
        if name in written and name not in lists:
            assert name in config
    # and without the token parameter the config buys nothing
    if "guard" not in session.events()[0]:
        assert all(n == UNLISTED or n in lists for n in names(session))


def test_bikeshop_listed_names_are_unchanged(tmp_path):
    session = guarded(tmp_path)
    session.list_tools(BIKESHOP_TOOLS)
    for t in BIKESHOP_TOOLS:
        session.call(t["name"])
    assert names(session) == [t["name"] for t in BIKESHOP_TOOLS]


# The answer, the error facts, shared recordings, refused calls, shrunk events


def test_the_allowlist_of_the_tool_stays_off_the_answer_to_a_named_unlisted_call(tmp_path):
    allowlist = Allowlist.parse(["delete_ticket:result.owner", "delete_ticket:error.message"])
    answers = [
        {"result": {"owner": "zq-owner", "structuredContent": {"owner": "zq-owner"}}},
        {"error": {"code": -1, "message": "zq-message"}},
    ]
    for number, answer in enumerate(answers):
        for listed in (False, True):
            session = guarded(tmp_path / f"{number}{listed}", allowlist=allowlist)
            if listed:
                session.list_tools()
            request_id = session.call("delete_ticket", {"ticket_id": 7})
            session.server({"jsonrpc": "2.0", "id": request_id, **answer})
            marker = b"zq-owner" if "result" in answer else b"zq-message"
            assert session.last()["tool"] == "delete_ticket"
            # a control: the same allowlist keeps the value for a tool that was listed
            assert (marker in session.raw()) is listed


def test_the_called_name_is_not_a_tool_of_the_session_for_the_error_facts(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([tool("get_bike", ["bike_id"])])
    request_id = session.call("delete_ticket", {"ticket_id": 7})
    session.result(request_id, error={"code": -1, "message": "delete_ticket failed"})
    error = session.last()["error"]
    assert error["names_called_tool"] is True
    assert error["names_tool"] is False


def test_a_shared_recording_names_the_guarded_tool(tmp_path):
    session = guarded(tmp_path, shared=True, transport="http")
    session.call("delete_ticket", {"ticket_id": 7})
    session.call("get_bike", {"bike_id": 7})
    assert names(session) == ["delete_ticket", UNLISTED]


def test_a_refused_call_and_the_answer_of_the_proxy_are_named(tmp_path):
    session = guarded(tmp_path, shared=True, transport="http")
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
    }
    session.recorder.message("client", message, guard="refused", cause="used")
    session.recorder.message("proxy", {"jsonrpc": "2.0", "id": 1, "result": {"content": []}})
    request, response = call_events(session)[0], session.last()
    assert request["tool"] == "delete_ticket" and request["guard"] == "refused"
    assert response["from"] == "proxy" and response["tool"] == "delete_ticket"


def test_an_event_shrunk_to_a_marker_does_not_give_its_names(tmp_path, monkeypatch):
    import vetlayer.record as record

    monkeypatch.setattr(record, "MAX_LINE_BYTES", 250)
    name = "k" * 180
    session = guarded(tmp_path, [name])
    (event,) = session.of_kind("guard")
    assert event["tools"] == record.TOO_LARGE
    session.call(name)
    assert names(session) == [UNLISTED]


def test_another_guarded_name_in_an_error_text_is_not_a_tool_of_the_session(tmp_path):
    session = guarded(tmp_path)
    session.list_tools([tool("get_bike", ["bike_id"])])
    request_id = session.call("delete_ticket", {"ticket_id": 7})
    session.result(request_id, error={"code": -1, "message": "first post_tickets, then retry"})
    error = session.last()["error"]
    assert error["names_called_tool"] is False
    assert error["names_tool"] is False
