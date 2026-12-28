"""Pairing when each answer comes with the request it belongs to, as over HTTP: the requests of a
client are looked for in one exchange alone, and the file gives no id twice at the same time."""

import random
from contextlib import closing
from dataclasses import dataclass, field

import pytest
from recording import Session, tool

import vetlayer.record as record
from vetlayer.index import open_index, reindex
from vetlayer.record import AMBIGUOUS, Allowlist, Recorder

TOOLS = [tool(f"get_{part}", ["q"]) for part in ("bike", "wheel", "chain", "bell")]


def call(number: object, name: str = "get_bike") -> dict:
    params = {"name": name, "arguments": {}}
    return {"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": params}


def ping(number: object) -> dict:
    return {"jsonrpc": "2.0", "id": number, "method": "ping"}


def result(number: object, **values: object) -> dict:
    return {"jsonrpc": "2.0", "id": number, "result": values}


def error(number: object, code: int) -> dict:
    return {"jsonrpc": "2.0", "id": number, "error": {"code": code, "message": "no"}}


@pytest.fixture
def session(tmp_path):
    made = Session(tmp_path, transport="http")
    made.list_tools(TOOLS, 0)
    return made


def client(session, message: object, exchange: int) -> None:
    session.recorder.message("client", message, exchange=exchange)


def server(session, message: object, exchange: int) -> None:
    session.recorder.message("server", message, exchange=exchange)


def shown(session, kind: str) -> list[tuple]:
    """The written id and what says how it was paired, of each request or response after the
    list of tools."""
    keys = ("id", "tool", "method", "unpaired")
    events = session.of_kind(kind)[1:]
    return [
        tuple(e[k] for k in keys if k in e and (k != "method" or "tool" not in e)) for e in events
    ]


def rows(directory) -> list[tuple]:
    """The tool and the code of the answer of each call, as the index pairs them."""
    reindex(directory)
    with closing(open_index(directory / "index.db")) as connection:
        found = connection.execute("SELECT tool, error_code FROM calls ORDER BY session, seq")
        return [tuple(row) for row in found]


# Two exchanges at the same time


@pytest.mark.parametrize("last", [1, 2])
def test_two_clients_with_one_id_at_one_time_are_paired_rightly(tmp_path, session, last):
    client(session, call(1, "get_bike"), 1)
    client(session, call(1, "get_wheel"), 2)
    for exchange in (3 - last, last):
        server(session, error(1, exchange), exchange)
    assert shown(session, "request") == [(1, "get_bike"), ("#0", "get_wheel")]
    answers = [(1, "get_bike"), ("#0", "get_wheel")]
    assert shown(session, "response") == (answers if last == 2 else answers[::-1])
    session.close()
    assert rows(tmp_path) == [("get_bike", 1), ("get_wheel", 2)]


def test_the_same_tool_with_one_id_at_one_time_is_paired_rightly_in_the_index(tmp_path, session):
    for exchange in (1, 2, 3):
        client(session, call("a"), exchange)
    for exchange in (2, 3, 1):
        server(session, error("a", exchange), exchange)
    assert [row[0] for row in shown(session, "request")] == ["#0", "#1", "#2"]
    assert [row[0] for row in shown(session, "response")] == ["#1", "#2", "#0"]
    session.close()
    assert rows(tmp_path) == [("get_bike", 1), ("get_bike", 2), ("get_bike", 3)]


def test_an_id_that_was_answered_is_written_as_it_is_again(session):
    for exchange in range(1, 4):
        client(session, call(7), exchange)
        server(session, result(7), exchange)
        session.recorder.finish(exchange)
    assert shown(session, "request") == shown(session, "response") == [(7, "get_bike")] * 3


@pytest.mark.parametrize("finished", [True, False])
def test_an_id_that_got_no_answer_is_not_written_again(tmp_path, session, finished):
    client(session, call(7), 1)
    if finished:
        session.recorder.finish(1)
    for exchange in (2, 3):
        client(session, call(7), exchange)
        server(session, error(7, exchange), exchange)
    assert shown(session, "request") == [(7, "get_bike"), ("#0", "get_bike"), ("#1", "get_bike")]
    session.close()
    assert rows(tmp_path) == [("get_bike", None), ("get_bike", 2), ("get_bike", 3)]


def test_an_answer_in_another_exchange_is_not_one(tmp_path, session):
    """As on a standing GET, or on a stream that a client took up again."""
    client(session, call(1), 1)
    server(session, error(1, 5), 2)
    server(session, error(1, 6), 1)
    server(session, error(1, 7), 1)
    unpaired = (1, "unknown")
    assert shown(session, "response") == [unpaired, (1, "get_bike"), unpaired]
    session.close()
    assert rows(tmp_path) == [("get_bike", 6)]


def test_what_is_answered_after_its_exchange_has_ended_is_not_paired(session):
    client(session, call(1), 1)
    session.recorder.finish(1)
    server(session, result(1), 1)
    assert shown(session, "response") == [(1, "unknown")]


def test_ids_that_are_not_canonical_are_not_looked_for(session):
    client(session, call(1), 1)
    for number in (True, 1.0, "1", None, {"a": []}):
        server(session, result(number), 1)
    server(session, result(1), 1)
    words = [row[-1] for row in shown(session, "response")]
    assert words == ["unknown"] * 5 + ["get_bike"]


def test_an_id_that_only_equals_one_does_not_free_it(session):
    client(session, call(1), 1)
    client(session, call(1), 2)
    for number in (True, 1.0, 1):
        server(session, result(number), 2)
    assert shown(session, "response")[-1] == ("#0", "get_bike")


def test_what_comes_without_an_exchange_is_not_looked_for_in_the_last_one(session):
    client(session, call(1), 1)
    session.recorder.message("server", result(1))
    session.recorder.lost("client", exchange=1)
    session.recorder.message("client", call(2))
    session.recorder.message("server", result(2))
    assert shown(session, "response") == [(1, "unknown"), (2, "get_bike")]


# What stops pairing


@pytest.mark.parametrize(
    "bad", [AMBIGUOUS, {"jsonrpc": "2.0"}, ping(1.5), ping(1) | {"ID": 1}, 5, [[]]]
)
def test_a_body_that_is_not_plain_stops_only_its_own_exchange(session, bad):
    client(session, call(1), 1)
    client(session, bad, 2)
    client(session, call(2), 3)
    for number, exchange in ((1, 1), (2, 2), (2, 3)):
        server(session, result(number), exchange)
    assert shown(session, "response") == [(1, "get_bike"), (2, "gap"), (2, "get_bike")]
    session.close()
    assert len(session.of_kind("other")) == 1
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}


def test_a_request_behind_an_item_that_is_not_plain_takes_no_id_from_another(tmp_path, session):
    client(session, call(1), 1)
    client(session, [5, call(1)], 2)
    server(session, error(1, 2), 2)
    server(session, error(1, 1), 1)
    assert shown(session, "request") == [(1, "get_bike"), ("#0", "get_bike")]
    assert shown(session, "response") == [("#0", "gap"), (1, "get_bike")]
    session.close()
    assert rows(tmp_path) == [("get_bike", 1), ("get_bike", None)]


def test_a_request_that_was_lost_stops_only_its_own_exchange(session):
    client(session, call(1), 1)
    session.recorder.lost("client", exchange=2)
    session.recorder.lost("client", exchange=3)
    for exchange in (1, 2):
        server(session, result(1), exchange)
    assert shown(session, "response") == [(1, "get_bike"), (1, "gap")]
    session.close()
    assert session.last()["pairing_stopped"]["client"] is None
    assert session.last()["lost"] == {"client": 2, "server": 0}


def test_the_kind_of_the_ids_is_that_of_the_exchange(session):
    client(session, call(1), 1)
    client(session, call("a"), 2)
    client(session, [call(1), call("b")], 3)
    server(session, result(1), 1)
    server(session, result("a"), 2)
    server(session, result(1), 3)
    # An id of the other kind in one body is a gap, as in a session over stdio.
    assert [row[-1] for row in shown(session, "response")] == ["get_bike", "get_bike", "gap"]
    session.close()
    assert session.last()["pairing_stopped"] == {"client": None, "server": None}


def test_one_id_twice_in_one_body_is_ambiguous_as_ever(tmp_path, session):
    client(session, call(1), 1)
    client(session, [call(1, "get_wheel"), call(1, "get_bell")], 2)
    for exchange in (2, 2, 1):
        server(session, error(1, exchange), exchange)
    ids = [row[0] for row in shown(session, "request")]
    assert ids == [1, "#0", "#0"]
    assert shown(session, "response") == [("#0", "ambiguous")] * 2 + [(1, "get_bike")]
    session.close()
    assert rows(tmp_path) == [("get_bike", 1), ("get_wheel", None), ("get_bell", None)]


# The other direction belongs to the whole recording


def test_a_request_of_the_server_is_answered_in_another_exchange(session):
    server(session, ping(9), 1)
    client(session, result(9), 2)
    assert shown(session, "response") == [(9, "ping")]
    server(session, ping(9), 3)
    server(session, ping(9), 4)
    client(session, result(9), 5)
    assert shown(session, "response")[1:] == [(9, "ambiguous")]


def test_a_gap_of_the_server_is_one_of_the_whole_recording(session):
    server(session, ping(9), 1)
    server(session, AMBIGUOUS, 2)
    client(session, result(9), 3)
    client(session, call(1), 4)
    server(session, result(1), 4)
    assert shown(session, "response") == [(9, "gap"), (1, "get_bike")]
    session.close()
    stopped = session.last()["pairing_stopped"]
    assert stopped["client"] is None and stopped["server"]["cause"] == "parse"


def test_a_body_that_is_not_plain_leaves_the_requests_of_the_server_alone(session):
    server(session, ping(9), 1)
    client(session, AMBIGUOUS, 2)
    client(session, result(9), 2)
    assert shown(session, "response") == [(9, "ping")]


def test_an_answer_of_the_proxy_is_looked_for_in_its_exchange_too(session):
    client(session, call(1, "get_bike"), 1)
    client(session, call(1, "get_bell"), 2)
    session.recorder.message("proxy", result(1), exchange=2)
    server(session, result(1), 1)
    assert shown(session, "response") == [("#0", "get_bell"), (1, "get_bike")]


# What is remembered


def test_nothing_of_an_exchange_is_remembered_after_it(session):
    for exchange in range(50):
        client(session, [call(1), call("a"), 5], exchange)
        session.recorder.lost("client", exchange=100 + exchange)
        server(session, result(3), 200 + exchange)
    for exchange in range(250):
        session.recorder.finish(exchange)
    assert session.recorder._exchanges == {} and session.recorder._held == 0


def test_what_only_the_server_said_in_an_exchange_is_not_remembered(session):
    for exchange in range(50):
        server(session, result(3), exchange)
        server(session, ping(exchange), exchange)
    assert len(session.recorder._exchanges) == 0


def test_past_the_bound_every_id_is_a_new_one(tmp_path, session, monkeypatch):
    monkeypatch.setattr(record, "MAX_UNANSWERED", 2)
    for exchange in range(1, 5):
        client(session, call(exchange), exchange)
        session.recorder.finish(exchange)
    client(session, call(9), 5)
    server(session, error(9, 5), 5)
    assert [row[0] for row in shown(session, "request")] == [1, 2, "#0", "#1", "#2"]
    assert shown(session, "response") == [("#2", "get_bike")]
    assert len(session.recorder._unanswered) == 2
    session.close()
    assert rows(tmp_path)[-1] == ("get_bike", 5)


def test_a_request_past_the_bound_of_what_waits_stops_its_exchange(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_PENDING", 2)
    client(session, call(1), 1)
    client(session, [call(1), call(2)], 2)
    server(session, ping(1), 3)  # the requests of the server are counted apart
    client(session, result(1), 4)
    for number, exchange in ((1, 1), (1, 2), (2, 2)):
        server(session, result(number), exchange)
    client(session, call(5), 5)
    server(session, result(5), 5)
    ids = [row[0] for row in shown(session, "request")]
    assert ids == [1, "#0", "#1", 1, 5]
    assert shown(session, "response") == [
        (1, "ping"),
        (1, "get_bike"),
        ("#0", "gap"),
        (2, "gap"),
        (5, "get_bike"),
    ]


def test_who_leaves_many_requests_open_does_not_stop_the_pairing_of_others(session, monkeypatch):
    """Each exchange has room for one id at least."""
    monkeypatch.setattr(record, "MAX_PENDING", 3)
    client(session, [call(n) for n in range(5)], 1)
    client(session, call(1), 2)
    client(session, [call(1), call(2)], 3)
    for number, exchange in ((1, 2), (1, 3), (2, 3)):
        server(session, error(number, exchange), exchange)
    words = [row[-1] for row in shown(session, "response")]
    assert words == ["get_bike", "gap", "gap"]
    for exchange in (1, 2, 3):
        session.recorder.finish(exchange)
    assert session.recorder._held == 0 and session.recorder._exchanges == {}


def test_new_ids_go_on_after_the_last_number_of_the_others(session, monkeypatch):
    monkeypatch.setattr(record, "MAX_ID_NUMBERS", 1)
    for exchange in range(3):
        client(session, call(1), exchange)
    client(session, call("a"), 3)
    client(session, call("b"), 4)
    client(session, call("a"), 5)
    ids = [row[0] for row in shown(session, "request")]
    assert ids == [1, "#0", "#1", "#2", "#3", "#4"]


def test_past_the_last_number_of_an_id_each_request_is_still_paired_in_the_index(
    tmp_path, session, monkeypatch
):
    """An index pairs no `#?`, and a reader could take one for another."""
    monkeypatch.setattr(record, "MAX_ID_NUMBERS", 1)
    for exchange, number in enumerate(("a", "b", "c", "b")):
        client(session, call(number), exchange)
        server(session, error(number, exchange), exchange)
        server(session, error(number, 9), exchange)  # a second one, which answers nothing
        session.recorder.finish(exchange)
    asked = [row[0] for row in shown(session, "request")]
    paired = [row[0] for row in shown(session, "response") if row[-1] != "unknown"]
    assert asked == paired and len(set(asked)) == 4
    assert b"#?" not in session.raw()
    assert not any("?" in str(text) for text in session.recorder._unanswered)
    session.close()
    assert rows(tmp_path) == [("get_bike", code) for code in range(4)]


@pytest.mark.parametrize("exchange", [[], {}, float("nan"), "x", -1, True])
def test_no_value_of_an_exchange_raises(session, exchange):
    session.recorder.message("client", call(1), exchange=exchange)
    session.recorder.message("server", result(1), exchange=exchange)
    session.recorder.lost("client", exchange=exchange)
    session.recorder.finish(exchange)
    session.close()
    session.recorder.finish(exchange)
    session.recorder.lost("client", exchange=exchange)


# Any mix


@dataclass
class Asked:
    """What one exchange asked, as the rule has it: written from the rule, not from the code."""

    tools: dict[object, list[str]] = field(default_factory=dict)  # still without an answer
    twice: set[object] = field(default_factory=set)
    kind: type | None = None
    gap: bool = False


IDS = [0, 1, 2, 3, "a", "b", "#0", "#1"]


class Mix:
    """A recording of many exchanges at once, and for each answer the call it belongs to. A call
    has a name of its own: that of its tool, which is then also in the event of its answer, or
    with `one_tool` only an argument, so that an index can take one call for another."""

    def __init__(self, seed: int, directory, one_tool: bool) -> None:
        self.rng = random.Random(seed)
        self.one_tool = one_tool
        self.session = Session(directory, Allowlist.parse(["*:args.q"]), transport="http")
        self.names = iter([f"get_part_{n}" for n in range(200)])
        self.session.list_tools([tool(f"get_part_{n}", ["q"]) for n in range(200)], 0)
        self.open: dict[int, Asked] = {}
        self.numbers = iter(range(1, 10_000))
        self.expected: dict[int, str | None] = {}  # the code of an answer and its call
        self.homes: dict[str, int] = {}  # a call and its exchange
        self.answers: dict[int, int] = {}  # the code of an answer and its exchange

    def item(self, number: int, asked: Asked) -> object:
        rng = self.rng
        if rng.random() < 0.1:
            asked.gap = True
            return rng.choice([5, {}, call(1.5), call(1) | {"ID": 1}, {"jsonrpc": "2.0", "id": 1}])
        raw = rng.choice(IDS)
        if asked.kind not in (None, type(raw)):
            raw = (
                rng.choice([i for i in IDS if type(i) is asked.kind]) if rng.random() < 0.9 else raw
            )
        name = next(self.names, None)
        if name is None:
            return {"jsonrpc": "2.0", "method": "notifications/initialized"}
        self.homes[name] = number
        if asked.kind not in (None, type(raw)):
            asked.gap = True
        elif not asked.gap:
            asked.kind = type(raw)
            asked.tools.setdefault(raw, []).append(name)
            if len(asked.tools[raw]) > 1:
                asked.twice.add(raw)
        asks = call(raw, "get_part_0" if self.one_tool else name)
        asks["params"]["arguments"]["q"] = name
        return asks

    def step(self) -> None:
        rng, recorder = self.rng, self.session.recorder
        roll = rng.random()
        if roll < 0.35 or not self.open:
            number, asked = next(self.numbers), Asked()
            self.open[number] = asked
            if rng.random() < 0.05:
                asked.gap = True
                recorder.lost("client", exchange=number)
            elif rng.random() < 0.05:
                asked.gap = True
                client(self.session, AMBIGUOUS, number)
            elif rng.random() < 0.1:
                pass  # a standing GET
            elif rng.random() < 0.7:
                client(self.session, self.item(number, asked), number)
            else:
                items = [self.item(number, asked) for _ in range(rng.randint(1, 4))]
                client(self.session, items, number)
        elif roll < 0.8:
            number = rng.choice(list(self.open))
            asked = self.open[number]
            waiting = list(asked.tools)
            raw = rng.choice(waiting) if waiting and rng.random() < 0.7 else rng.choice(IDS)
            code = len(self.expected) + 1
            found = asked.tools.get(raw)
            self.answers[code], self.expected[code] = number, None
            if found and not asked.gap:
                if raw not in asked.twice:
                    self.expected[code] = found[0]
                found.pop()
                if not found:
                    del asked.tools[raw]
                    asked.twice.discard(raw)
            server(self.session, error(raw, code), number)
        elif roll < 0.95:
            number = rng.choice(list(self.open))
            del self.open[number]
            recorder.finish(number)
        else:
            server(self.session, rng.choice([ping(1), AMBIGUOUS, ping("a")]), next(self.numbers))
            client(self.session, result(rng.choice([1, "a"])), next(self.numbers))


def mixed(seed: int, directory, one_tool: bool = False) -> Mix:
    mix = Mix(seed, directory, one_tool)
    for _ in range(120):
        mix.step()
    mix.session.close()
    return mix


def in_the_file(mix: Mix) -> dict[int, str]:
    """For the code of each answer that is paired, the tool of the call it is paired with."""
    answers = [e for e in mix.session.of_kind("response") if "error" in e]
    assert all(("tool" in e) != ("unpaired" in e) for e in answers)
    assert {e["error"]["code"] for e in answers} == set(mix.expected)
    return {e["error"]["code"]: e["tool"] for e in answers if "tool" in e}


def in_the_index(mixes: list[Mix], directory) -> list[dict[int, str]]:
    """For each mix the code of each answer that the index gives to a call, and that call."""
    reindex(directory)
    found: list[dict[int, str]] = []
    with closing(open_index(directory / "index.db")) as connection:
        for mix in mixes:
            names = {
                e["seq"]: e["args"]["q"] for e in mix.session.of_kind("request") if "args" in e
            }
            wanted = (
                "SELECT error_code, seq FROM calls WHERE session = ? AND error_code IS NOT NULL"
            )
            pairs = connection.execute(wanted, (mix.session.recorder.session_id,)).fetchall()
            assert len(dict(pairs)) == len(pairs), "one answer for two calls"
            found.append({code: names[seq] for code, seq in pairs})
    return found


@pytest.mark.parametrize("one_tool", [False, True])
def test_any_mix_of_exchanges_is_paired_as_the_rule_says(tmp_path, one_tool):
    mixes = [mixed(seed, tmp_path, one_tool) for seed in range(150)]
    paired = 0
    for seed, (mix, index) in enumerate(zip(mixes, in_the_index(mixes, tmp_path), strict=True)):
        right = {code: name for code, name in mix.expected.items() if name is not None}
        file = in_the_file(mix)
        assert file.keys() == right.keys() and (one_tool or file == right), seed
        assert index == right, seed
        assert mix.session.last()["pairing_stopped"]["client"] is None
        paired += len(right)
    assert paired > 1000


@pytest.mark.parametrize("one_tool", [False, True])
@pytest.mark.parametrize("bounds", [(3, 3, 5), (2, 50, 100_000), (50, 2, 0), (1, 1, 1)])
def test_at_every_bound_no_answer_is_given_to_a_call_of_another_exchange(
    tmp_path, monkeypatch, bounds, one_tool
):
    names = ("MAX_PENDING", "MAX_UNANSWERED", "MAX_ID_NUMBERS")
    for name, value in zip(names, bounds, strict=True):
        monkeypatch.setattr(record, name, value)
    mixes = [mixed(seed, tmp_path, one_tool) for seed in range(60)]
    paired = 0
    for seed, (mix, index) in enumerate(zip(mixes, in_the_index(mixes, tmp_path), strict=True)):
        file = in_the_file(mix)
        assert index.keys() == file.keys() and (one_tool or index == file), seed
        for pairs in (index, {} if one_tool else file):
            for code, name in pairs.items():
                assert name == mix.expected[code], seed
                assert mix.homes[name] == mix.answers[code], seed
                paired += 1
    assert paired > 50


@pytest.mark.parametrize("broken", ["one place for all", "ids as they came"])
def test_the_mix_finds_a_recorder_that_confuses_exchanges(tmp_path, monkeypatch, broken):
    if broken == "one place for all":
        real = Recorder.message
        monkeypatch.setattr(
            Recorder,
            "message",
            lambda self, sender, message, exchange=None: real(self, sender, message),
        )
    else:
        own = Recorder._request_id
        monkeypatch.setattr(
            Recorder,
            "_request_id",
            lambda self, side, raw: self._unanswered.clear() or own(self, side, raw),
        )
    mixes = [mixed(seed, tmp_path, True) for seed in range(20)]
    wrong = 0
    for mix, index in zip(mixes, in_the_index(mixes, tmp_path), strict=True):
        wrong += sum(name != mix.expected[code] for code, name in index.items())
    assert wrong > 0
