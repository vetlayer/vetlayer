"""A confirmation token is in the held answer and nowhere else the proxy writes.

One session holds calls, confirms one and gets every refusal, each with a token whose text the
test chose; afterwards no file of the recording directory, the index included, and nothing on
stderr or in an exception holds a token, plain or encoded.
"""

import base64
import itertools
import json
import traceback

import pytest
from guard_proxy_support import Session, call, config, line, stub_line
from test_guard import MARK, Clock

import vetlayer.guard as guard_module
from vetlayer.guard import Guard, serialise
from vetlayer.index import reindex
from vetlayer.proxy.stdio import DIAGNOSTICS, GuardCounts

ARGS = {"ticket_id": 7}
ISSUED = 11


def marked_token(number: int) -> str:
    """A token no other text of a session holds; the first twenty characters name it."""
    return f"zqTokenMark{number:03d}Qx7_Kd" + "-" + "n4Vw_Z" * 4


def forms(text: str) -> list[bytes]:
    """`text` as it could stand in a file: plain, with every byte percent-encoded, and in
    base64, standard and URL-safe, at each of the three alignments. Of a base64 form only the
    characters that the text alone decides are kept."""
    raw = text.encode()
    found = [raw]
    for digits in ("%{:02X}", "%{:02x}"):
        found.append("".join(digits.format(byte) for byte in raw).encode())
    for offset, encode in itertools.product(range(3), (base64.b64encode, base64.urlsafe_b64encode)):
        encoded = encode(b"\x00" * offset + raw)
        start = (0, 2, 3)[offset]
        end = len(encoded) - (0, 3, 2)[(offset + len(raw)) % 3]
        found.append(encoded[start:end])
    return found


def all_forms(tokens: list[str]) -> list[bytes]:
    """The forms of each token and of the twenty characters that name it."""
    return [form for token in tokens for text in (token, token[:20]) for form in forms(text)]


def test_the_forms_are_found_where_a_token_is_planted():
    token = marked_token(3)
    for before, after in itertools.product((b"", b"a", b"ab", b"abc"), (b"", b"z", b"zy")):
        hidden = before + token.encode() + after
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            assert any(form in encode(hidden) for form in forms(token)), (before, after)
    assert token.encode() in forms(token)
    assert b"%7A%71%54" in forms(token)[1] and b"%7a%71%54" in forms(token)[2]
    assert all(len(form) >= 20 for form in forms(token[:20]))
    assert not any(form in b"zqTokenMark004" for form in all_forms([token]))


class SwitchedClock(Clock):
    """A clock the test moves, and can make fail."""

    fails = False

    def __call__(self) -> float:
        if self.fails:
            raise RuntimeError(MARK)
        return self.now


def confirming(name: str, arguments: dict, token: str, request_id: int, **more: object) -> bytes:
    return line(call(name, {**arguments, "confirm_token": token, **more}, request_id))


def test_no_token_reaches_a_file_the_index_stderr_or_an_exception(tmp_path, monkeypatch, capfd):
    made = iter(marked_token(number) for number in range(ISSUED))
    monkeypatch.setattr(guard_module.secrets, "token_urlsafe", lambda nbytes=None: next(made))
    caught: list[str] = []
    real = Guard._check_exception_refuses

    def noting(guard, message):
        caught.append(traceback.format_exc())
        return real(guard, message)

    monkeypatch.setattr(Guard, "_check_exception_refuses", noting)
    clock = SwitchedClock()
    taken = {"name": "put_ticket_by_id", "inputSchema": {"type": "object"}}
    taken["inputSchema"]["properties"] = {"confirm_token": {"type": "string"}}
    listed = json.dumps({"jsonrpc": "2.0", "id": 50, "result": {"tools": [taken]}})
    guard = config(max_calls=3, idempotency={"delete_ticket": "idempotency_key"})
    tokens: list[str] = []

    with Session(tmp_path, guard, answers={"50": listed}, clock=clock) as session:

        def hold(request_id: int, arguments: dict = ARGS) -> str:
            tokens.append(
                session.held(line(call("delete_ticket", arguments, request_id)), request_id)
            )
            return tokens[-1]

        request = {"jsonrpc": "2.0", "id": 50, "method": "tools/list"}
        session.passes(line(request), listed.encode() + b"\n")
        # Held, confirmed, used.
        token = hold(1)
        key = guard_module.hashlib.sha256(token.encode()).hexdigest()[:32]
        rewritten = serialise(call("delete_ticket", {**ARGS, "idempotency_key": key}, 2))
        session.passes_rewritten(
            confirming("delete_ticket", ARGS, token, 2), rewritten, stub_line(2, "tools/call")
        )
        session.refused(confirming("delete_ticket", ARGS, token, 3), 3, "used")
        # A token of another tool, and one for other arguments.
        session.refused(confirming("post_tickets", ARGS, hold(4), 5), 5, "other_tool")
        session.refused(
            confirming("delete_ticket", {"ticket_id": 8}, hold(6), 7), 7, "other_arguments"
        )
        # Too old.
        token = hold(8)
        clock.now += 300
        session.refused(confirming("delete_ticket", ARGS, token, 9), 9, "expired")
        # The guard fails while it holds the token in its hands.
        token = hold(10)
        clock.fails = True
        session.refused(confirming("delete_ticket", ARGS, token, 11), 11, "internal")
        clock.fails = False
        # A tool whose own parameter has the name; a look-alike of the key beside the token.
        session.refused(confirming("put_ticket_by_id", ARGS, hold(12), 13), 13, "token_param_taken")
        session.refused(
            confirming("delete_ticket", ARGS, hold(14), 15, Confirm_Token="zq"), 15, "lookalike"
        )
        # A token nobody issued, which is no secret, and one in a call that cannot be read.
        session.refused(confirming("delete_ticket", ARGS, "zq-none", 16), 16, "unknown_token")
        unreadable = {**call("x", None, 18), "params": ["delete_ticket", hold(17)]}
        session.refused(line(unreadable), 18, "unreadable")
        # Tokens in lines that are dropped: a repeated key, and a call without an id.
        token = hold(19)
        session.dropped(
            b'{"jsonrpc":"2.0","id":20,"id":21,"method":"tools/call","params":{"name":'
            b'"delete_ticket","arguments":{"ticket_id":7,"confirm_token":"'
            + token.encode()
            + b'"}}}\n'
        )
        nameless = call("delete_ticket", {**ARGS, "confirm_token": hold(22)}, 0)
        del nameless["id"]
        session.dropped(line(nameless))
        # The cap: two more calls are forwarded, and the token that is still good confirms nothing.
        token = hold(23)
        session.passes(line(call("get_tickets", {}, 24)), stub_line(24, "tools/call"))
        session.passes(line(call("get_tickets", {}, 25)), stub_line(25, "tools/call"))
        session.refused(confirming("delete_ticket", ARGS, token, 26), 26, "cap")
        session.works(101)
        outcome = session.finish()

    assert tokens == [marked_token(number) for number in range(ISSUED)]
    assert outcome.guard == GuardCounts(held=11, confirmed=1, refused=10, dropped=2, tools_left=1)
    # The client was given each token, once, in its held answer; the upstream never was.
    for token in tokens:
        assert session.out.count(token.encode()) == 1
    marks = all_forms(tokens)
    assert not any(mark in session.upstream for mark in marks)

    indexed = reindex(session.directory)
    assert indexed.sessions == 1
    files = [path for path in session.directory.rglob("*") if path.is_file()]
    assert {path.suffix for path in files} >= {".jsonl", ".db"}
    for path in files:
        data = path.read_bytes()
        assert not any(mark in data for mark in marks), path.name
    assert any(b"tools/call" in path.read_bytes() for path in files)  # it was recorded

    err = capfd.readouterr().err
    # The one list the server gave has none of the other guarded tools.
    said = [DIAGNOSTICS["guarded_not_listed"], DIAGNOSTICS["guard_dropped"]]
    assert err == "".join(sentence + "\n" for sentence in said)
    shown = "\n".join([err, repr(outcome), repr(session.error), *caught]).encode()
    assert len(caught) == 1 and MARK in caught[0]
    assert not any(mark in shown for mark in marks)


@pytest.mark.parametrize("number", [0, 7])
def test_a_marked_token_is_one_the_guard_accepts(number):
    assert guard_module._TOKEN.fullmatch(marked_token(number))
    assert marked_token(number) != marked_token(number + 1)
    assert marked_token(number)[:20] != marked_token(number + 1)[:20]
