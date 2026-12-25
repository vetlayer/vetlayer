"""The token parameter: the argument a confirming call carries its token in is never written.

A recorder that is given `token_param` writes neither that key nor a look-alike of it among a
call's arguments, lets nothing under it pass the allowlist, and computes `args_hash` without
it, so nothing that comes from a token is in the file.
"""

import pytest
from recording import SALT, Session, tool

from vetlayer import guard, record
from vetlayer.record import Allowlist, Recorder

TOKEN = "zqTokenMark002Qx7_Kd-n4Vw_Zn4Vw_Zn4Vw_Zn4Vw_Z"
FULL_WIDTH = "\uff43\uff4f\uff4e\uff46\uff49\uff52\uff4d_\uff54\uff4f\uff4b\uff45\uff4e"
TOOLS = [
    tool("delete_ticket", ["ticket_id", "confirm_token", "Confirm_Token", "note"]),
    tool("get_tickets", ["status", "confirm_token"]),
]
KEEP_ALL = [
    "*:args.confirm_token",
    "delete_ticket:args.confirm_token",
    "delete_ticket:args.confirm_token.x",
    "delete_ticket:args.confirm_token.x.y",
    "*:args.Confirm_Token",
    "delete_ticket:args.Confirm_Token.x",
    f"*:args.{FULL_WIDTH}",
    "*:args.note",
    "*:args.status",
]


def pieces(text: str, size: int = 8) -> list[bytes]:
    return [text[start : start + size].encode() for start in range(len(text) - size + 1)]


def guarded(tmp_path, keep: list[str] | None = None, token_param: str = "confirm_token") -> Session:
    allowlist = Allowlist.parse(KEEP_ALL if keep is None else keep)
    session = Session(tmp_path, allowlist, token_param=token_param)
    session.list_tools(TOOLS)
    return session


def unguarded(tmp_path, keep: list[str] | None = None) -> Session:
    session = Session(tmp_path, Allowlist.parse(KEEP_ALL if keep is None else keep))
    session.list_tools(TOOLS)
    return session


def last_call(session: Session, name: str, arguments: object) -> dict:
    session.call(name, arguments)
    return session.last()


def test_the_cap_of_the_fold_is_the_guards():
    assert record.MAX_FOLDED == guard.MAX_FOLDED


# Refusals first


@pytest.mark.parametrize("value", ["", 7, True, b"confirm_token", ["confirm_token"], 0, 1.5])
def test_a_token_parameter_that_is_not_a_non_empty_string_is_a_caller_error(tmp_path, value):
    with pytest.raises(ValueError):
        Recorder(tmp_path, salt=SALT, token_param=value)  # type: ignore[arg-type]
    assert not (tmp_path / "sessions").exists()


@pytest.mark.parametrize(
    "value",
    [TOKEN, {"x": TOKEN}, {"x": {"y": TOKEN}}, [TOKEN], [{"x": TOKEN}], 7, True, None],
    ids=["text", "under x", "under x.y", "in a list", "under x in a list", "7", "true", "null"],
)
def test_the_token_parameter_is_never_a_key_and_nothing_under_it_is_kept(tmp_path, value):
    session = guarded(tmp_path)
    event = last_call(session, "delete_ticket", {"ticket_id": 7, "confirm_token": value})
    assert event["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}
    session.close()
    raw = session.raw()
    assert not any(piece in raw for piece in pieces(TOKEN))
    assert raw.count(b"confirm_token") == 2  # the two tool list entries that declare it


@pytest.mark.parametrize(
    "key",
    ["Confirm_Token", "CONFIRM_TOKEN", "confirm_token ", "confirm-_token", FULL_WIDTH],
    ids=["capitals", "upper case", "a trailing space", "a hyphen", "full-width letters"],
)
def test_a_look_alike_of_the_token_parameter_is_never_a_key_either(tmp_path, key):
    session = guarded(tmp_path)
    event = last_call(session, "delete_ticket", {"ticket_id": 7, key: TOKEN, "note": "n"})
    assert event["args"] == {"ticket_id": "<redacted:number>", "note": "n", "<redacted:key>": 1}
    session.close()
    assert not any(piece in session.raw() for piece in pieces(TOKEN))


def test_a_key_too_long_to_fold_is_taken_for_a_look_alike(tmp_path):
    session = guarded(tmp_path)
    plain = last_call(session, "delete_ticket", {"ticket_id": 7})
    cap = record.MAX_FOLDED
    long = last_call(session, "delete_ticket", {"ticket_id": 7, "k" * (cap + 1): TOKEN})
    short = last_call(session, "delete_ticket", {"ticket_id": 7, "k" * cap: TOKEN})
    assert long["args"] == short["args"] == {"ticket_id": "<redacted:number>", "<redacted:key>": 1}
    assert long["args_hash"] == plain["args_hash"] != short["args_hash"]


def test_the_rule_holds_for_a_tool_that_is_not_guarded_and_for_one_that_is_not_listed(tmp_path):
    session = guarded(tmp_path)
    event = last_call(session, "get_tickets", {"status": "open", "confirm_token": TOKEN})
    assert event["args"] == {"status": "open", "<redacted:key>": 1}
    event = last_call(session, "archive_ticket", {"confirm_token": TOKEN, "Confirm_Token": TOKEN})
    assert event["tool"] == "<unlisted>" and event["args"] == {"<redacted:key>": 2}
    session.close()
    assert not any(piece in session.raw() for piece in pieces(TOKEN))


def test_the_hash_of_a_call_does_not_come_from_its_token(tmp_path):
    session = guarded(tmp_path / "a")
    first = last_call(session, "delete_ticket", {"ticket_id": 7})
    confirming = last_call(session, "delete_ticket", {"ticket_id": 7, "confirm_token": TOKEN})
    again = last_call(session, "delete_ticket", {"confirm_token": "zq-other", "ticket_id": 7})
    alike = last_call(session, "delete_ticket", {"ticket_id": 7, "Confirm_Token": TOKEN})
    both = {"ticket_id": 7, "confirm_token": TOKEN, FULL_WIDTH: "zq"}
    other = last_call(session, "delete_ticket", {"ticket_id": 8, "confirm_token": TOKEN})
    twice = last_call(session, "delete_ticket", both)
    for event in (confirming, again, alike, twice):
        assert event["args_hash"] == first["args_hash"]
    assert other["args_hash"] != first["args_hash"]
    plain = unguarded(tmp_path / "b")
    assert last_call(plain, "delete_ticket", {"ticket_id": 7})["args_hash"] == first["args_hash"]


def test_only_a_top_level_key_is_the_token_parameter(tmp_path):
    session = guarded(tmp_path)
    deep = last_call(session, "delete_ticket", {"ticket_id": 7, "note": {"confirm_token": "zq"}})
    plain = last_call(session, "delete_ticket", {"ticket_id": 7, "note": {}})
    assert deep["args_hash"] != plain["args_hash"]
    assert deep["args"] == {"ticket_id": "<redacted:number>", "note": "<redacted:object:1>"}


def test_arguments_that_are_not_an_object_are_a_marker_as_without_the_parameter(tmp_path):
    session, plain = guarded(tmp_path / "a"), unguarded(tmp_path / "b")
    for arguments in (["confirm_token", TOKEN], "confirm_token", 7):
        event = last_call(session, "delete_ticket", arguments)
        same = last_call(plain, "delete_ticket", arguments)
        assert event["args"] == same["args"] and event["args_hash"] == same["args_hash"]
        assert type(event["args"]) is str and event["args"].startswith("<redacted:")


def test_another_name_for_the_token_parameter_is_the_one_that_is_never_written(tmp_path):
    session = guarded(tmp_path, token_param="note")
    arguments = {"ticket_id": 7, "note": TOKEN, "Note": TOKEN, "confirm_token": "zq-kept"}
    event = last_call(session, "delete_ticket", arguments)
    assert event["args"] == {
        "ticket_id": "<redacted:number>",
        "confirm_token": "zq-kept",
        "<redacted:key>": 2,
    }


# A name or a version in the shape of a token

SHAPED = "Kd4nVw_Z-x" * 5  # 50 characters of a token's alphabet
SHAPES = {
    "a token": SHAPED[:43],
    "longer than a token": SHAPED,
    "a token after a word": "shop " + SHAPED[:43],
    "a token between words": "v1.0/" + SHAPED[:43] + " (beta)",
}
CARRIERS = ["initialize", "client _meta", "initialize answer", "server _meta"]


def identify(session: Session, carrier: str, name: object, version: object) -> dict:
    """One exchange in which the client or the server says who it is; the identity it wrote."""
    info = {"name": name, "version": version}
    ask: dict = {"jsonrpc": "2.0", "id": 900, "method": "ping"}
    result: dict = {}
    if carrier == "initialize":
        ask |= {"method": "initialize", "params": {"clientInfo": info}}
    elif carrier == "client _meta":
        ask["params"] = {"_meta": {record.CLIENT_INFO_META: info}}
    elif carrier == "initialize answer":
        ask["method"] = "initialize"
        result = {"serverInfo": info}
    else:
        result = {"_meta": {record.SERVER_INFO_META: info}}
    session.client(ask)
    session.server({"jsonrpc": "2.0", "id": 900, "result": result})
    request, response = session.events()[-2:]
    return (
        request["client"] if "client" in carrier or carrier == "initialize" else response["server"]
    )


@pytest.mark.parametrize("carrier", CARRIERS)
@pytest.mark.parametrize("shape", SHAPES)
def test_with_the_guard_on_a_name_or_a_version_in_a_tokens_shape_is_a_marker(
    tmp_path, carrier, shape
):
    text = SHAPES[shape]
    assert len(text) <= record.MAX_IDENTITY
    marker = f"<redacted:{len(text)}>"
    session = guarded(tmp_path / "a")
    assert identify(session, carrier, text, "1.2") == {"name": marker, "version": "1.2"}
    session.close()
    assert not any(piece in session.raw() for piece in pieces(SHAPED[:43]))
    session = guarded(tmp_path / "b")
    assert identify(session, carrier, "shop", text) == {"name": "shop", "version": marker}


@pytest.mark.parametrize("carrier", CARRIERS)
def test_with_the_guard_on_a_shorter_run_is_kept(tmp_path, carrier):
    text = SHAPED[:42] + "." + SHAPED[:21]
    session = guarded(tmp_path)
    assert identify(session, carrier, text, "bike-shop_client") == {
        "name": text,
        "version": "bike-shop_client",
    }


@pytest.mark.parametrize("carrier", CARRIERS)
def test_without_the_guard_a_name_in_a_tokens_shape_is_kept_as_any_name(tmp_path, carrier):
    session = unguarded(tmp_path)
    assert identify(session, carrier, SHAPED, SHAPED[:43]) == {
        "name": SHAPED,
        "version": SHAPED[:43],
    }


def test_every_token_the_guard_makes_has_the_shape():
    for _ in range(500):
        token = guard._new_token()
        assert len(token) == 43 and record.TOKEN_SHAPE.fullmatch(token)
        assert record._identity("a " + token, True) == "<redacted:45>"


# Without the parameter the recorder is what it is without a guard


def test_without_a_token_parameter_the_key_is_an_argument_like_any_other(tmp_path):
    session = unguarded(tmp_path)
    arguments = {"ticket_id": 7, "confirm_token": "zq-kept", "Confirm_Token": "zq-too"}
    event = last_call(session, "delete_ticket", arguments)
    assert event["args"] == {
        "ticket_id": "<redacted:number>",
        "confirm_token": "zq-kept",
        "Confirm_Token": "zq-too",
    }
    bare = last_call(session, "delete_ticket", {"ticket_id": 7})
    assert event["args_hash"] != bare["args_hash"]


def test_none_is_the_default_and_means_no_token_parameter(tmp_path):
    given = Session(tmp_path / "a", Allowlist.parse(KEEP_ALL), token_param=None)
    default = unguarded(tmp_path / "b")
    given.list_tools(TOOLS)
    arguments = {"ticket_id": 7, "confirm_token": "zq-kept"}
    first, second = (last_call(made, "delete_ticket", arguments) for made in (given, default))
    assert first["args"] == second["args"] and first["args_hash"] == second["args_hash"]
    assert first["args"]["confirm_token"] == "zq-kept"


# The opening event says that a guard looked at the session


def test_the_opening_event_of_a_recorder_with_a_token_parameter_says_guard_true(tmp_path):
    session = Session(tmp_path, token_param="confirm_token")
    start = session.events()[0]
    assert start["kind"] == "session_start" and start["guard"] is True
    assert list(start)[-4:] == ["v", "vetlayer", "transport", "guard"]
    assert b"confirm_token" not in session.raw()


def test_the_opening_event_of_a_recorder_without_one_has_no_guard_key(tmp_path):
    for options in ({}, {"token_param": None}):
        session = Session(tmp_path, **options)
        start = session.events()[0]
        assert list(start) == ["t", "session", "seq", "kind", "v", "vetlayer", "transport"]
