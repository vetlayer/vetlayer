"""With the guard on, no token, state, caller hash, header value or text of an exception is in a
file, in a log record, on stderr, or in an answer that is not the one it is for."""

import base64

import pytest
from http_guard_support import FORMS, call, rig, rpc, state_of, token_of, with_answer, with_token
from http_proxy_support import forms, reply
from http_trail_support import recordings
from test_proxy_http_credentials import kept  # noqa: F401, a fixture

from vetlayer.guard import Guard

MARKS = {
    "token": "zq?Token/41+a~token",
    "cookie": "zqCookie=42+acookie",
    "session": "zqSession-43-asession",
    "unknown": "zqUnknown/44/unknown",
    "parameter": "zqParam/45/aparam",
    "exception": "zqException/46/text",
    "server": "zqServer/47/aserver",
}
WHO = f"Authorization: Bearer {MARKS['token']}"
HEADERS = [
    f"Cookie: sid={MARKS['cookie']}",
    f"Mcp-Session-Id: {MARKS['session']}",
    f"X-Bikeshop-Key: {MARKS['unknown']}",
]


def script(shop, monkeypatch) -> list:
    """Every kind of answer the layer gives; the answers that must hold no secret at all."""
    answers = []

    def say(message, *headers, **who):
        answers.append(shop.send(message, *HEADERS, *headers, **{"who": WHO, **who}))
        return answers[-1]

    shop.shop.question = reply(f"500 {MARKS['server']}", f"X-A: {MARKS['server']}", body=b"zq")
    say(call())
    shop.shop.question = MARKS["server"].encode()
    say(call())
    shop.shop.question = None
    say(rpc("tools/list"))
    token = token_of(shop.send(call(), *HEADERS, who=WHO))
    say(with_token(call({"ticket_id": 8}), token))
    say(with_token(call(), token))
    token = token_of(shop.send(call(), *HEADERS, who=WHO))
    say(with_token(call(), token))
    asking = call(_meta=FORMS)
    for answer in ({"action": "decline"}, {"action": "accept", "content": {"confirm": True}}):
        state = state_of(shop.send(asking, *HEADERS, who=WHO))
        say(with_answer(asking, state, answer))
        say(with_answer(asking, state))
        say(rpc("ping", {"requestState": state}))
        say(with_token(call(), state))
    say(call(), WHO)
    say(call(), f"Mcp-Param-Ticket: {MARKS['parameter']}")
    say(call(), f"Mcp-Name: {MARKS['parameter']}")
    say(call(), f"Content-Encoding: {MARKS['parameter']}")
    say(b"{" + MARKS["exception"].encode())

    def fail(guard, message):
        raise RuntimeError(MARKS["exception"])

    with monkeypatch.context() as broken:
        broken.setattr(Guard, "decide", fail)
        say(call())
        say(rpc("ping"))
    return answers


def test_they_are_nowhere(tmp_path, kept, capfd, monkeypatch):  # noqa: F811
    with rig(tmp_path / "recorded") as shop:
        answers = script(shop, monkeypatch)
        assert len(shop.shop.ran) == 2
        secrets = dict(MARKS)
        secrets |= {f"secret {number}": made for number, made in enumerate(shop.secrets.made)}
        looked_for = [(name, form) for name, value in secrets.items() for form in forms(value)]
        for key in [shop.guard._key, *shop.guard._callers]:
            looked_for += [
                ("a key or a hash", form)
                for form in (key, key.hex().encode(), base64.b64encode(key)[:40])
            ]
        assert shop.guard._callers and len(shop.secrets.made) >= 6
    out, err = capfd.readouterr()
    places = {
        "stdout": out.encode(),
        "stderr": err.encode(),
        "the log": "\n".join(kept.lines).encode(),
    }
    for number, answer in enumerate(answers):
        places[f"answer {number}"] = answer.body + repr(answer.headers).encode()
    for path in tmp_path.rglob("*"):
        places[f"the name {path.name}"] = path.name.encode()
        if path.is_file():
            places[f"the file {path.name}"] = path.read_bytes()
    assert recordings(tmp_path / "recorded") and kept.lines
    for place, data in places.items():
        for name, form in looked_for:
            assert form not in data, f"{name} is in {place}"


def test_no_repr_shows_one():
    from vetlayer.proxy import http_guard

    who = http_guard._Who(b"zqkey")
    for made in (
        who,
        http_guard.Forward(b"zqkey", [(b"zqkey", b"zqkey")]),
        http_guard.Reply(200, [(b"zqkey", b"zqkey")], b"zqkey"),
        http_guard.Listing(who, ("str", "zqkey"), 0, False),
        http_guard.Listed(b"zqkey", b"zqkey", True),
        http_guard._Form("zqkey", {"requestState": "zqkey"}, 1.0),
        http_guard._Unasked({"zqkey": 1}, "delete_ticket", "ping", b"zqkey"),
    ):
        assert "zqkey" not in repr(made)


@pytest.mark.parametrize("status", [401, 403])
def test_a_refusal_of_the_server_is_not_recorded(tmp_path, status):
    with rig(tmp_path) as shop:
        shop.shop.question = reply(f"{status} No", body=MARKS["server"].encode())
        assert shop.send(call(), who=WHO).status == status
        shop.shop.question = None
        shop.send(rpc("ping"), who=WHO)
    for path in tmp_path.rglob("*.jsonl"):
        assert MARKS["server"].encode() not in path.read_bytes()
    (events,) = recordings(tmp_path)
    assert [event["method"] for event in events if event["kind"] == "request"] == ["ping"]
