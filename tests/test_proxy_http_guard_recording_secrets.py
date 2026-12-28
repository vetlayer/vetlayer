"""With the guard on, what the recording must never hold is in no file: not the token, not the
state of a form, not the text of a proposal, not a header, not a hash of a caller. The allowlist
names every path it can, and the client puts secrets where they do not belong."""

import re
from pathlib import Path

import pytest
from http_guard_support import (
    FORMS,
    OTHER,
    RIDER,
    SESSION,
    YES,
    call,
    rig,
    rpc,
    with_answer,
    with_token,
)
from http_trail_support import recordings

from vetlayer.record import Allowlist

# Everything an allowlist can name that a token, a state or a proposal could stand under; the config
# file refuses some of these, so the relay is given the list directly.
KEEP = Allowlist.parse(
    [
        "*:args.confirm_token",
        "delete_ticket:args.confirm_token",
        "*:args.Confirm_Token",
        "*:args.requestState",
        "*:args.inputResponses",
        "*:args.vetlayer-confirm",
        "*:error.message",
        "*:result.content",
        "*:result.text",
        "*:result.requestState",
        "*:result.inputRequests",
        "*:result.resultType",
        "*:result.structuredContent",
        "*:result.isError",
    ]
)
MARK = "zq-proposal-mark"
ARGS = {"ticket_id": 7, "note": MARK}
NO = {"action": "decline"}
LONG_RUN = re.compile(rb"[A-Za-z0-9_-]{32,}")  # a token, a state or a hash is one
HEADERS = [b"rider-1", b"rider-2", b"bikeshop-session-1", b"Bearer", b"Authorization"]
SENTENCES = [b"VetLayer is holding", b"Proposal", b"Confirmation token", MARK.encode()]


def pieces(text: str, size: int = 8) -> list[bytes]:
    return [text[start : start + size].encode() for start in range(len(text) - size + 1)]


def files_of(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in directory.rglob("*") if p.is_file()}


def script(shop) -> None:
    """Every kind of request that carries a secret, by token and by form, from three callers."""
    for who in (RIDER, OTHER, SESSION):
        message = call(ARGS)
        token = shop.hold(message, who=who)
        shop.send(with_token(message, token), who=who)
        shop.send(with_token(message, token), who=who)  # used
        again = shop.hold(message, who=who)
        shop.send(with_token(call({"ticket_id": 8}), again), who=who)  # other arguments
        third = shop.hold(message, who=who)
        # The token where it does not belong: deep in the value, under another case, beside others.
        shop.send(with_token(message, {"x": third, "y": [third]}), who=who)
        shop.send(call({**ARGS, "Confirm_Token": third}), who=who)
        shop.send(call({**ARGS, "note": third}), who=who)
        shop.send(with_token(message, third), who=who)
        # The token as a name, a version and in a message that is no call.
        info = {"name": "a" + third, "version": "a" + third}
        shop.send(rpc("ping", {"_meta": {"io.modelcontextprotocol/clientInfo": info}}), who=who)
        shop.send(rpc("ping", {"requestState": third}), who=who)
        # The form: held, declined, held, confirmed, a state used twice, and a state in a token.
        form = call(ARGS, _meta=FORMS)
        state = shop.ask(form, who=who)
        shop.send(with_answer(form, state, NO), who=who)
        state = shop.ask(form, who=who)
        shop.send(with_answer(form, state, YES), who=who)
        shop.send(with_answer(form, state, YES), who=who)  # used
        state = shop.ask(form, who=who)
        shop.send(with_token(form, state), who=who)
        shop.send(with_token(with_answer(form, state), state), who=who)
        shop.send(rpc("ping", {"requestState": state}), who=who)
        shop.send(call({**ARGS, "requestState": state}), who=who)
        state = shop.ask(form, who=who)
        shop.send(with_answer(form, state, {"vetlayer-confirm": YES}), who=who)
        shop.send(with_answer(form, state[17:], YES), who=who)


def test_no_secret_of_the_guard_is_in_a_file_whatever_the_allowlist_names(tmp_path):
    with rig(tmp_path, trail={"allowlist": KEEP}) as shop:
        script(shop)
        secrets = list(shop.secrets.made)
    assert len(secrets) > 30
    files = files_of(tmp_path)
    assert {name.rpartition(".")[2] for name in files} <= {"jsonl", "salt", "db"} or files
    assert len(recordings(tmp_path)) == 3
    for name, data in files.items():
        if not name.endswith(".jsonl"):
            continue
        for secret in secrets:
            assert not any(piece in data for piece in pieces(secret)), name
            assert secret.encode() not in data
        for text in (*HEADERS, *SENTENCES, b"vetlayer-confirm", b"requestState"):
            assert text not in data, (name, text)
        assert not LONG_RUN.findall(data), name


def test_what_the_layer_asked_the_server_is_not_in_a_file(tmp_path):
    """The script sends 3 pings for each of 3 callers; the layer asks more of its own."""
    with rig(tmp_path, trail={"allowlist": KEEP}) as shop:
        script(shop)
        assert len(shop.shop.questions) >= 3
    events = [event for events in recordings(tmp_path) for event in events]
    assert [e.get("method") for e in events if e["kind"] == "request"].count("ping") == 9
    assert not any(e.get("method") == "server/discover" for e in events)
    assert b'vetlayer",' not in b"".join(files_of(tmp_path).values()).replace(b'"vetlayer":', b"")


def test_the_form_has_no_state_in_the_answer_of_the_layer_or_in_the_call_of_the_client(tmp_path):
    with rig(tmp_path, trail={"allowlist": KEEP}) as shop:
        form = call(ARGS, _meta=FORMS)
        state = shop.ask(form)
        shop.send(with_answer(form, state, YES))
    (events,) = recordings(tmp_path)
    held, asked, confirmed, ran = [e for e in events if e["kind"] in ("request", "response")]
    assert asked["from"] == "proxy" and "requestState" not in str(asked)
    assert set(asked) <= {
        "t",
        "session",
        "seq",
        "kind",
        "from",
        "id",
        "method",
        "tool",
        "ok",
        "bytes",
        "ms",
        "error",
        "content",
        "result",
    }
    assert "requestState" not in str(confirmed) and "inputResponses" not in str(confirmed)
    assert held["args_hash"] == confirmed["args_hash"]


@pytest.mark.parametrize("who", [RIDER, SESSION])
def test_no_hash_of_a_caller_is_written(tmp_path, who):
    with rig(tmp_path) as shop:
        shop.hold(who=who)
        shop.send(call(name="Delete_Ticket"), who=who)
        shop.send(rpc("ping"), who=who)
    (events,) = recordings(tmp_path)
    for event in events:
        for value in event.values():
            assert not (isinstance(value, str) and LONG_RUN.fullmatch(value.encode()))
    assert not LONG_RUN.findall(
        b"".join(files_of(tmp_path)[name] for name in files_of(tmp_path) if name.endswith(".jsonl"))
    )


PLACE = Allowlist.parse(["delete_ticket:args.ticket_id"])


def _text_of(directory: Path) -> bytes:
    files = files_of(directory)
    return b"".join(files[name] for name in files if name.endswith(".jsonl"))


def test_a_token_that_the_client_puts_elsewhere_is_text_like_any_other_and_an_entry_writes_it(
    tmp_path,
):
    """Only the value of the token parameter is never written. Where else a client puts a token
    is a place like any other: an entry of the allowlist for it writes what is there."""
    with rig(tmp_path, trail={"allowlist": PLACE}) as shop:
        shop.send(rpc("tools/list"))
        token = shop.hold(call({"ticket_id": 7}))
        shop.send(call({"ticket_id": token}))
        shop.send(with_token(call({"ticket_id": 7}), token))  # in the parameter: never written
    assert _text_of(tmp_path).count(token.encode()) == 1


def test_a_state_that_the_client_puts_elsewhere_is_text_like_any_other_and_an_entry_writes_it(
    tmp_path,
):
    """The `requestState` in `params` is never written. A state in another place is text."""
    with rig(tmp_path, trail={"allowlist": PLACE}) as shop:
        shop.send(rpc("tools/list"))
        form = call({"ticket_id": 7}, _meta=FORMS)
        state = shop.ask(form)
        shop.send(call({"ticket_id": state}))
        shop.send(with_answer(form, state, YES))  # in `params`: never written
    assert _text_of(tmp_path).count(state.encode()) == 1
