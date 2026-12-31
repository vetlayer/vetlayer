"""With `require_recording` left out nothing is different: one run of the real layer, with the guard
and without it, gives the answers, the requests to the server and the recordings that are stored in
`fixtures/proxy/http_option_off.json`. They were made with the code from before the option;
since then only `guard_passed_on` came to the last line of a recording with a guard. Only what every
run makes anew is taken out: times, ports, session ids, tokens, and the hashes that
depend on the salt."""

import json
import re
from pathlib import Path

import pytest
from http_guard_support import (
    FORMS,
    OTHER,
    RIDER,
    SESSION,
    Shop,
    call,
    rig,
    rpc,
    send,
    with_answer,
    with_token,
)
from http_proxy_support import TRAILS, Answer, ask, layer, request, server
from http_trail_support import recordings
from proxy_support import wait_until

STORED = Path(__file__).parent / "fixtures" / "proxy" / "http_option_off.json"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
NEW = {"t": "T", "ms": 0, "session": "S", "args_hash": "H"}  # what each run makes anew
LARGE = call({"ticket_id": 3, "note": "zq " * 30_000}, number="large")


def plain(data: bytes) -> str:
    """Bytes as text without ports and tokens, and a long run of one text in short."""
    text = re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:PORT", data.decode())
    return TOKEN.sub("TOKEN", text.replace("zq " * 30_000, "<30,000 times zq>"))


def run(directory: Path, guarded: bool) -> dict:
    """What the clients got, what the server got, and what the files say."""
    got: list[list] = []
    seen: list[list] = []

    def noted(answer: Answer) -> str:
        wait_until(lambda: TRAILS[-1]._done == TRAILS[-1]._put, what="the worker")
        got.append([answer.status, plain(answer.body)])
        return answer.body.decode()

    def session(port: int) -> None:
        def said(message: object, *headers: str, who: str | None = RIDER) -> str:
            return noted(send(port, message, *headers, who=who))

        def token(text: str) -> str:
            """The secret in an answer of the guard; without a guard there is none."""
            return found[0] if (found := TOKEN.findall(text)) else "zq-none"

        said(rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}, 1))
        said(rpc("tools/list", number=2))
        said(call(name="get_ticket", number=3))
        first = call({"ticket_id": 1}, number=4)
        spent = token(said(first))
        said(with_token(first, spent))
        said(with_token(first, spent))  # it is used up
        said(with_token(call({"ticket_id": 2}, number=5), token(said(first))))  # of another call
        said(with_token(call(number=6), "zq-unknown"))
        form = call(number=7, _meta=FORMS)
        state = "vetlayer-confirm:" + token(said(form))
        said(with_answer(form, state, {"action": "decline"}))
        said(with_answer(form, "vetlayer-confirm:" + token(said(form))))
        said(with_token(LARGE, token(said(LARGE))))
        said([rpc("ping", number=8), call(number=9)])
        said({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 4}})
        said({key: value for key, value in call().items() if key != "id"})
        said(call(number=1.5))
        said(b"zq")
        said(rpc("ping", number=10), who=OTHER)
        theirs = call(number=11)
        said(with_token(theirs, token(said(theirs, who=OTHER))))  # the token of another caller
        said(rpc("ping", number=12), SESSION)
        said(with_token(theirs, token(said(theirs, SESSION))), SESSION)
        said(theirs, who=None)
        noted(ask(port, request("DELETE", "/mcp", RIDER, SESSION)))
        said(rpc("ping", number=13), SESSION)

    shop = Shop()
    if guarded:
        with rig(directory) as made:
            session(made.port)
            upstream = made.upstream
    else:
        with server(shop) as upstream, layer(upstream.url, directory) as port:
            session(port)
    for one in upstream.requests:
        headers = sorted(f"{name}: {plain(value.encode())}" for name, value in one.headers)
        headers = [line for line in headers if not line.lower().startswith("content-length")]
        seen.append([one.method, one.target, headers, plain(one.body)])
    files = [
        [{**event, **{key: NEW[key] for key in NEW if key in event}} for event in events]
        for events in recordings(directory)
    ]
    for events in files:
        events[0].pop("vetlayer")
    return {"answers": got, "server": seen, "files": files}


@pytest.mark.parametrize("guarded", [True, False])
def test_the_run_is_the_one_from_before_the_option(tmp_path, guarded):
    stored = json.loads(STORED.read_text(encoding="utf-8"))["guard" if guarded else "no guard"]
    found = json.loads(json.dumps(run(tmp_path, guarded)))
    for part in ("answers", "server", "files"):
        assert found[part] == stored[part], part
