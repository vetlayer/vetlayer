"""The sentence on stderr for a guarded name that is not in the server's first tool list."""

import io
import json
import os
import shlex
import sys
from types import SimpleNamespace

import pytest
from guard_proxy_support import SHOP_UPSTREAM, Session, config, line, ping, stub_line
from proxy_support import WAIT, read_line, running_proxy, wait_until
from test_proxy_guard_tool_list import (
    DELETE,
    POST,
    READ,
    answer,
    as_sent,
    as_server,
    extended,
    listing,
    tool,
)

from vetlayer.guard import FirstToolList, Guard, serialize
from vetlayer.proxy import stdio

SENTENCE = (
    "vetlayer proxy: at least one name in the guard's list is not in the server's tool list, so "
    "the tool you meant may not be guarded; check the names in config.toml.\n"
)
GUARDED = config(tools=frozenset({"delete_ticket", "post_tickets"}))
LOOKALIKE = tool("p\u043est_tickets", "Post.")  # the second letter is Cyrillic
ERROR = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "delete_ticket"}}
REPEATED = '{"jsonrpc":"2.0","id":1,"id":1,"result":{"tools":[]}}'
LONG = answer([READ], _meta={"pad": "x" * 5000})
CAP = 4096


def number(message: dict, request_id: int) -> dict:
    return {**message, "id": request_id}


def talk(session: Session, exchange: list[tuple[dict, object]]) -> None:
    """Each request in turn, once the answer to the one before has arrived."""
    for request_id, (params, _) in enumerate(exchange, 1):
        session.send(line(listing(request_id, **params)))
        session.read_line()


def run(tmp_path, exchange: list[tuple[dict, object]], guard=GUARDED) -> Session:
    """A session in which each request, of these `params`, gets the answer beside it."""
    answers = {
        str(place): given if type(given) is str else as_server(number(given, place))
        for place, (_, given) in enumerate(exchange, 1)
    }
    with Session(tmp_path, guard, answers=answers) as session:
        talk(session, exchange)
        session._finished = True
        session.close()
        assert session._returned.wait(WAIT)
    assert session.outcome.code == 0 and session.outcome.failures == 0
    return session


FIRST = {}
SAID = {
    "a name is missing": [(FIRST, answer([READ, DELETE]))],
    "a look-alike letter": [(FIRST, answer([DELETE, LOOKALIKE]))],
    "an empty list": [(FIRST, answer([]))],
    "missing on every page": [
        (FIRST, answer([READ], nextCursor="a")),
        ({"cursor": "a"}, answer([DELETE], nextCursor="b")),
        ({"cursor": "b"}, answer([])),
    ],
    "two such lists": [(FIRST, answer([READ])), (FIRST, answer([READ]))],
    "after an error": [(FIRST, ERROR), (FIRST, answer([READ]))],
    "after an unreadable answer": [(FIRST, REPEATED), (FIRST, answer([READ]))],
    "after an answer over the cap": [(FIRST, LONG), (FIRST, answer([READ]))],
}
NOT_SAID = {
    "all are listed": [(FIRST, answer([READ, DELETE, POST]))],
    "the last page has the name": [
        (FIRST, answer([READ, DELETE], nextCursor="a")),
        ({"cursor": "a"}, answer([POST])),
    ],
    "the first page only": [(FIRST, answer([READ], nextCursor="a"))],
    "a later list lacks a name": [(FIRST, answer([DELETE, POST])), (FIRST, answer([READ]))],
    "an error": [(FIRST, ERROR)],
    "an unreadable answer": [(FIRST, REPEATED)],
    "an answer over the cap": [(FIRST, LONG), (FIRST, answer([DELETE, POST]))],
}


@pytest.fixture
def short_cap(monkeypatch) -> None:
    monkeypatch.setattr(stdio, "MAX_LINE", CAP)


@pytest.mark.parametrize("what", SAID)
def test_the_sentence_is_said_once(tmp_path, capsys, short_cap, what):
    run(tmp_path, SAID[what])
    assert capsys.readouterr().err == SENTENCE


@pytest.mark.parametrize("what", NOT_SAID)
def test_nothing_is_said(tmp_path, capsys, short_cap, what):
    run(tmp_path, NOT_SAID[what])
    assert capsys.readouterr().err == ""


def test_nothing_is_said_without_a_guard(tmp_path, capsys):
    run(tmp_path, [(FIRST, answer([]))], guard=None)
    assert capsys.readouterr().err == ""


def test_the_answer_to_a_forgotten_request_does_not_decide(tmp_path, capsys, monkeypatch):
    """The second request pushes out the first, whose answer comes before its own."""
    monkeypatch.setattr(stdio, "MAX_LISTS", 1)
    second = number(answer([DELETE, POST]), 2)
    answers = {"1": [], "2": [as_server(answer([])), as_server(second)]}
    with Session(tmp_path, GUARDED, answers=answers) as session:
        for request_id in (1, 2):
            session.send(line(listing(request_id)))
            session.forwarded.append(line(listing(request_id)))
        session.shown += [as_sent(answer([])), extended(second)]
        assert [session.read_line(), session.read_line()] == session.shown
    assert capsys.readouterr().err == ""


# It changes nothing else


def events(session: Session) -> list[dict]:
    """What was recorded, without what differs from one session to the next."""
    (path,) = (session.directory / "sessions").glob("*.jsonl")
    found = [json.loads(text) for text in path.read_text().splitlines()]
    assert [event["kind"] for event in found][0] == "session_start"
    for event in found:
        for key in ("t", "ts", "session", "ms"):
            event.pop(key, None)
    return found


@pytest.mark.parametrize("fault", ["asked", "answered"])
def test_a_fault_in_it_is_swallowed_and_the_sentence_changes_nothing(
    tmp_path, capsys, monkeypatch, fault
):
    """The session with the sentence and the one in which the looking fails are the same."""
    exchange = [(FIRST, answer([READ, DELETE])), (FIRST, answer([READ, DELETE]))]
    sessions = []
    for name in ("with", "fault"):
        (tmp_path / name).mkdir()
        if name == "fault":

            def fails(*_):
                raise RuntimeError("no")

            monkeypatch.setattr(FirstToolList, fault, fails)
        sessions.append(run(tmp_path / name, exchange))
        assert capsys.readouterr().err == (SENTENCE if name == "with" else "")
    one, two = sessions
    assert (
        one.out
        == two.out
        == b"".join(extended(number(given, place)) for place, (_, given) in enumerate(exchange, 1))
    )
    assert one.upstream == two.upstream == line(listing(1)) + line(listing(2))
    assert one.outcome == two.outcome
    assert events(one) == events(two) and len(events(one)) > 4


def test_it_is_said_after_the_client_has_the_list_and_with_no_lock_held(
    tmp_path, monkeypatch, short_cap
):
    """The start of a line over the cap comes in one piece with the list: while such a line is
    relayed the lock of the writers to the client is held."""
    said = []
    given = answer([READ, DELETE])
    long = "x" * 2 * CAP

    def say(key) -> bool:
        (relay,) = session.relays
        locks = [relay.writing, relay.deciding, relay.listing]
        said.append((key, [lock.locked() for lock in locks]))
        wait_until(lambda: session.out == extended(given), WAIT, "the list to reach the client")
        return True

    monkeypatch.setattr(stdio, "_say", say)
    answers = {"1": {"pieces": [as_server(given) + "\n" + long, "\n"], "gates": str(tmp_path)}}
    with Session(tmp_path, GUARDED, answers=answers) as session:
        session.passes(line(listing(1)), extended(given))
        (tmp_path / "go-0").touch()
        assert session.read_line() == long.encode() + b"\n"
        session.shown.append(long.encode() + b"\n")
        assert session.finish().failures == 0
    assert said == [("guarded_not_listed", [False, False, False])]


def test_a_stderr_that_is_full_does_not_hold_the_relay_and_gets_the_sentence_later(
    tmp_path, monkeypatch
):
    source, sink = os.pipe()
    os.set_blocking(source, False)
    os.set_blocking(sink, False)
    try:
        while os.write(sink, b"x" * 256):
            pass
    except BlockingIOError:
        os.set_blocking(sink, True)

    def empty() -> bytes:
        data = b""
        try:
            while found := os.read(source, 65536):
                data += found
        except BlockingIOError:
            pass
        return data

    given = answer([READ])
    try:
        with os.fdopen(sink, "w") as stderr:
            monkeypatch.setattr(sys, "stderr", stderr)
            with Session(tmp_path, GUARDED, answers={"1": as_server(given)}) as session:
                try:
                    session.passes(line(listing(1)), as_sent(given))
                    session.send(line(ping(2)))
                    session.forwarded.append(line(ping(2)))
                    session.shown.append(session.read_line())
                finally:
                    held_back = empty()
                session.works(3)
                session.works(4)
                session.finish()
        # The look after the second answer can come once the pipe has been emptied.
        assert (held_back + empty()).lstrip(b"x").decode() == SENTENCE
    finally:
        monkeypatch.undo()
        os.close(source)


def test_a_sentence_that_could_not_be_written_is_said_after_the_next_line(tmp_path, monkeypatch):
    """The pipe that is stderr has no reader at the first write, and one from then on."""
    unread, broken = os.pipe()
    os.close(unread)
    source, sink = os.pipe()
    stderr = SimpleNamespace(fileno=lambda: sink if results else broken)
    results = []
    real = stdio.say

    def say(sentence):
        written = real(sentence)
        results.append(written)
        return written

    monkeypatch.setattr(stdio, "say", say)
    monkeypatch.setattr(sys, "stderr", stderr)
    given = answer([READ])
    try:
        with Session(tmp_path, GUARDED, answers={"1": as_server(given)}) as session:
            session.passes(line(listing(1)), as_sent(given))
            session.works(2)
            session.works(3)
    finally:
        monkeypatch.undo()
        os.close(broken)
        os.close(sink)
        with os.fdopen(source) as said:
            text = said.read()
    assert (results, text) == ([False, True], SENTENCE)


def test_say_tells_whether_the_line_was_written_and_leaves_nothing_behind(monkeypatch):
    source, sink = os.pipe()
    os.set_blocking(source, False)
    with os.fdopen(sink, "w") as stderr:  # closing it writes what was left behind
        with monkeypatch.context() as patched:
            patched.setattr(sys, "stderr", stderr)
            assert stdio.say("one") is True
            assert os.read(source, 100) == b"one\n"
            os.close(source)
            assert stdio.say("two") is False


def test_say_writes_a_line_whole_that_is_taken_in_pieces(monkeypatch):
    """And one with a character that cannot be encoded."""
    source, sink = os.pipe()
    os.set_blocking(source, False)
    real = os.write
    with os.fdopen(sink, "w") as stderr:
        with monkeypatch.context() as patched:
            patched.setattr(sys, "stderr", stderr)
            patched.setattr(os, "write", lambda descriptor, data: real(descriptor, data[:3]))
            assert stdio.say("a longer \ud800 line") is True
        assert os.read(source, 100) == b"a longer ? line\n"
    os.close(source)


def test_say_writes_to_a_stream_that_is_no_file(monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(raw))
    assert stdio.say("one") is True
    assert raw.getvalue() == b"one\n"


def test_the_names_in_the_servers_own_answer_count(tmp_path, capsys, monkeypatch):
    """Not those in what the client is given in its place."""
    given = answer([DELETE, POST])
    monkeypatch.setattr(Guard, "tool_list_answer", lambda *_: answer([]))
    with Session(tmp_path, GUARDED, answers={"1": as_server(given)}) as session:
        session.passes(line(listing(1)), serialize(answer([])))
    assert capsys.readouterr().err == ""


def test_nothing_is_said_when_the_list_did_not_reach_the_client(tmp_path, capsys):
    pieces = {"pieces": ["", as_server(answer([READ])) + "\n"], "gates": str(tmp_path)}
    with Session(tmp_path, GUARDED, answers={"1": pieces}) as session:
        session.send(line(listing(1)))
        session.forwarded.append(line(listing(1)))
        wait_until((tmp_path / "wrote-0").exists, WAIT, "the server to have the request")
        session.stop_reading()
        (tmp_path / "go-0").touch()
        session.finish(compare_out=False)
    assert capsys.readouterr().err == ""


def test_an_answer_to_an_id_that_was_used_twice_does_not_decide(tmp_path, capsys):
    """The answer is the one to the first request with the id, the last page of a list that has
    every name; as the answer to the second it would be a whole list that lacks one."""
    first, last = answer([DELETE], 5, nextCursor="a"), answer([POST])
    pong = stub_line(9, "ping")
    lacking = answer([READ], 10)
    answers = {"5": first, "10": lacking}
    answers = {key: as_server(given) for key, given in answers.items()}
    answers |= {"1": [], "9": [as_server(last), pong.decode().rstrip("\n")]}
    with Session(tmp_path, GUARDED, answers=answers) as session:
        session.passes(line(listing(5)), extended(first))
        sent = [listing(1, cursor="a"), listing(1), ping(9)]
        session.send(b"".join(map(line, sent)))
        session.forwarded += map(line, sent)
        session.shown += [extended(last), pong]
        assert [session.read_line(), session.read_line()] == session.shown[-2:]
        session.works(6)
        assert capsys.readouterr().err == ""
        session.passes(line(listing(10)), as_sent(lacking))
    assert capsys.readouterr().err == SENTENCE


@pytest.mark.parametrize(
    ("name", "said"), [("delete_ticket", b""), ("delete_tickte", SENTENCE.encode())]
)
def test_the_command_says_it_for_a_name_with_a_typo(tmp_path, name, said):
    directory = tmp_path / "d"
    directory.mkdir()
    (directory / "config.toml").write_text(f'[guard]\ntools = ["{name}"]\n')
    given = answer([READ, DELETE])
    (tmp_path / "answers.json").write_text(json.dumps({"1": as_server(given)}))
    command = [sys.executable, SHOP_UPSTREAM, tmp_path / "log", tmp_path / "answers.json"]
    with running_proxy(shlex.join(map(str, command)), directory, tmp_path / "pid") as proc:
        os.write(proc.stdin.fileno(), line(listing(1)))
        assert read_line(proc.stdout) == (as_sent(given) if said else extended(given))
        proc.stdin.close()
        assert proc.wait(timeout=WAIT) == 0
        assert proc.stderr.read() == said
