"""A key of more than MAX_FOLDED characters looks like every key the recorder reads, and is not
folded. Unicode normalization takes time by the square of the length for some texts and holds
the interpreter lock, so one such key could stop every thread of a proxy for hours."""

import json
import time
import unicodedata
from types import SimpleNamespace

import pytest
from recording import Session

import vetlayer.record as record
from vetlayer.record import MAX_FOLDED, MAX_FOLDED_KEYS, lookalike, parse_message

FOUR_MIB = 4 * 1024 * 1024
MARKS = FOUR_MIB // 4  # each takes two bytes, and half of them are to go before the other half
WORST = "a" + "\u0301" * MARKS + "\u0316" * MARKS
INFO = "io.modelcontextprotocol/clientInfo"
TOOL = {"name": "get_bike", "inputSchema": {"type": "object", "properties": {"q": {}}}}


def asks(method: object, params: object = None, number: object = 1) -> tuple[str, dict]:
    return "client", {"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}}


def says(result: object, number: object = 1, name: str = "result") -> tuple[str, dict]:
    return "server", {"jsonrpc": "2.0", "id": number, name: result}


def listed(**changed: object) -> list[tuple[str, dict]]:
    return [asks("tools/list"), says({"tools": [TOOL | changed]})]


def everywhere(text: str) -> dict[str, list[tuple[str, dict]]]:
    """Each place of a message where a peer can put a string or a key of its own."""
    calls = [*listed(), asks("tools/call", {"name": "get_bike", "arguments": {}}, 2)]
    return {
        "method": [asks(text)],
        "id": [asks("ping", number=text)],
        "id of an answer": [says({}, text), says({}, {text: [text]})],
        "key of a message": [("client", asks("ping")[1] | {text: 1})],
        "key of params": [asks("ping", {text: 1})],
        "key of a call": [asks("tools/call", {"name": "get_bike", text: 1})],
        "tool name": [*listed(), asks("tools/call", {"name": text}, 2)],
        "argument": [
            *listed(),
            asks("tools/call", {"name": "get_bike", "arguments": {text: 1, "q": text}}, 2),
        ],
        "listed name": listed(name=text),
        "listed tool": listed(description=text, annotations={text: text}, **{text: 1}),
        "listed property": listed(inputSchema={"type": "object", "properties": {text: {}}}),
        "client": [
            asks(
                "initialize",
                {
                    "clientInfo": {"name": text, "version": text},
                    "protocolVersion": text,
                    "capabilities": {text: text},
                },
            )
        ],
        "key of a client": [asks("initialize", {"clientInfo": {text: 1}})],
        "server": [
            asks("initialize"),
            says({"serverInfo": {"name": text, "version": text}, "protocolVersion": text}),
        ],
        "key of a server": [asks("initialize"), says({"serverInfo": {text: 1}})],
        "key of a result": [*calls, says({"content": [], text: 1}, 2)],
        "structured content": [
            *calls,
            says({"structuredContent": {text: 1, "a": {text: text}}}, 2),
        ],
        "content": [*calls, says({"content": [{"type": text, "text": text, "data": text}]}, 2)],
        "error": [
            asks("ping"),
            says({"code": text, "message": text, "data": text, text: 1}, name="error"),
        ],
        "key of _meta": [asks("ping", {"_meta": {text: 1}}), says({"_meta": {text: 1}})],
        "key of an identity": [asks("ping", {"_meta": {INFO: {text: 1}}})],
        "identity": [
            asks("ping", {"_meta": {INFO: {"name": text, "version": text}}}),
        ],
        "notification": [("server", {"jsonrpc": "2.0", "method": text, "params": {text: text}})],
    }


@pytest.fixture
def folded(monkeypatch) -> list[int]:
    """The length of each text that is normalized; one that is too long is not, so that a test
    that fails does so at once."""
    lengths = []

    def normalize(form: str, text: str) -> str:
        lengths.append(len(text))
        return unicodedata.normalize(form, text) if len(text) <= MAX_FOLDED else ""

    monkeypatch.setattr(record, "unicodedata", SimpleNamespace(normalize=normalize))
    return lengths


@pytest.mark.parametrize("place", everywhere("x"))
def test_no_text_of_4_mib_is_folded_wherever_it_stands(tmp_path, folded, place):
    session = Session(tmp_path)
    sizes = []
    for sender, message in everywhere(WORST)[place]:
        data = json.dumps(message, ensure_ascii=False).encode()
        sizes.append(len(data))
        session.recorder.message(sender, parse_message(data, line=False))
    session.close()
    assert max(sizes) > FOUR_MIB
    assert max(folded, default=0) <= MAX_FOLDED
    assert session.last()["kind"] == "session_end" and session.last()["dropped"] == 0
    assert len(session.raw()) < 5000


def test_a_key_whose_marks_take_long_to_order_costs_no_time(tmp_path):
    """With the real normalization. On Python 3.12.13 the time of one such key grows by the square
    of its length: 80,000 marks took 3 seconds for two forms, and there are 200,000 here."""
    session = Session(tmp_path)
    key = "a" + "\u0301\u0316" * 100_000
    message = parse_message(json.dumps(asks("ping", {key: 1})[1], ensure_ascii=False).encode())
    began = time.process_time()
    session.recorder.message("client", message)
    assert time.process_time() - began < 1
    session.close()


def key_of(length: int) -> str:
    return "z" * length


def test_a_long_key_looks_like_every_key_and_a_shorter_one_is_folded():
    assert not lookalike({key_of(256): 1, "name": 2}, ("name",))
    assert lookalike({key_of(257): 1}, ("name",))
    assert lookalike({"\u200b" * 252 + "NAME": 1}, ("name",))


def many_keys(characters: int, first: int = 0) -> dict[str, int]:
    """Keys of 200 characters and a last shorter one that have so many together, and like none.
    They are others for each `first` that is a thousand more."""
    count, rest = divmod(characters, 200)
    lengths = [200] * count + [rest]
    return {f"{n:06d}".ljust(length, "z"): 1 for n, length in enumerate(lengths, first)}


def test_many_keys_together_look_like_every_key_past_so_many_characters(folded):
    """Each is short enough to be folded, and all of them take seconds."""
    assert MAX_FOLDED_KEYS == 65_536
    for characters, alike in ((65_536, False), (65_537, True), (4_000_100, True)):
        folded.clear()
        keys = many_keys(characters)
        assert sum(map(len, keys)) == characters
        assert lookalike({"name": 1, "arguments": 2} | keys, ("name", "arguments")) is alike
        assert sum(folded) <= 65_536 + len("namearguments")
    assert not lookalike(many_keys(65_536), tuple(many_keys(1100)))  # what is read is not counted
    assert not lookalike({name: 1 for name in many_keys(70_100)}, tuple(many_keys(70_100)))


@pytest.mark.parametrize(("characters", "plain"), [(65_536, True), (65_537, False)])
def test_a_request_with_many_keys_beside_its_name_is_not_plain(tmp_path, characters, plain):
    session = Session(tmp_path)
    session.call("get_bike", {}, 1, **many_keys(characters))
    session.close()
    stopped = session.last()["pairing_stopped"]["client"]
    assert (stopped is None) == plain and (stopped or {}).get("cause") in (None, "lookalike")


@pytest.fixture
def cost(monkeypatch):
    """How many characters of keys that are not the recorder's own were folded."""
    own = {"name", "arguments", "_meta", "confirm_token", "version", "tools", "content"}
    own |= {"protocolVersion", "clientInfo", "capabilities", "isError", "structuredContent"}
    own |= {INFO, INFO.replace("clientInfo", "protocolVersion"), INFO.replace("client", "server")}
    texts = []

    def normalize(form: str, text: str) -> str:
        texts.append(text)
        return unicodedata.normalize(form, text)

    monkeypatch.setattr(record, "unicodedata", SimpleNamespace(normalize=normalize))
    return lambda: sum(len(text) for text in texts if text not in own)


HOW = [{}, {"exchange": 1}, {"guard": "refused", "cause": "batch"}]


def call_with(number: int, more: dict[str, int]) -> dict:
    return asks("tools/call", {"name": "get_bike", "arguments": {}} | more, number)[1]


def kinds(session: Session) -> list[str]:
    return [event["kind"] for event in session.events()[1:]]


@pytest.mark.parametrize("how", HOW)
def test_the_keys_of_a_whole_batch_are_folded_up_to_the_one_bound(tmp_path, cost, how):
    """20 calls with 65,000 characters of keys each, in 4 MB, took seconds."""
    session = Session(tmp_path)
    batch = [call_with(n, many_keys(65_100, n * 1000)) for n in range(20)]
    session.recorder.message("client", batch, **how)
    assert 65_000 < cost() <= 65_536
    assert kinds(session) == ["request"] + ["other"] * 19


@pytest.mark.parametrize("how", HOW)
def test_the_ordinary_calls_of_such_a_batch_stay_plain(tmp_path, how):
    session = Session(tmp_path)
    for sender, message in listed():
        session.recorder.message(sender, message, **{k: v for k, v in how.items() if k[0] == "e"})
    before = len(kinds(session))
    batch = [call_with(n, {}) for n in range(9)]
    batch[2:2] = [call_with(20, many_keys(65_100)), call_with(21, many_keys(65_100, 1000))]
    batch[7:7] = [call_with(22, {"short": 1}), call_with(23, many_keys(65_100))]
    session.recorder.message("client", batch, **how)
    after = kinds(session)[before:]
    # The keys of the last one were folded before, with those of the first.
    assert after == ["request"] * 3 + ["other"] + ["request"] * 3 + ["other"] + ["request"] * 5
    calls = [event for event in session.of_kind("request") if event["method"] == "tools/call"]
    assert {event["tool"] for event in calls} == {"get_bike"}


@pytest.mark.parametrize("token", [None, "confirm_token"])
@pytest.mark.parametrize("how", HOW)
def test_a_long_batch_of_ordinary_calls_stays_plain(tmp_path, cost, how, token):
    session = Session(tmp_path, token_param=token)
    for sender, message in listed():
        session.recorder.message(sender, message, **{k: v for k, v in how.items() if k[0] == "e"})
    meta = {"progressToken": 1, INFO: {"name": "rider", "version": "7", "title": "Rider"}}
    arguments = {"q": "blue", "a_name_that_the_tool_does_not_have": 1}
    params = {"name": "get_bike", "arguments": arguments, "_meta": meta, "task": {"ttl": 9}}
    batch = [asks("tools/call", params, n)[1] for n in range(10, 1010)]
    assert sum(len(key) for key in (*params, *arguments, *meta)) * 1000 > 65_536
    session.recorder.message("client", batch, **how)
    calls = session.of_kind("request")[1:]
    assert len(calls) == 1000 and session.of_kind("other") == []
    assert calls[0]["client"] == {"name": "rider", "version": "7"}
    for event in calls:
        assert event["args"] == {"q": "<redacted:4>", "<redacted:key>": 1}
    assert len({event["args_hash"] for event in calls}) == 1
    assert cost() < 200


@pytest.mark.parametrize("how", HOW)
def test_the_count_starts_anew_with_each_message(tmp_path, cost, how):
    session = Session(tmp_path)
    for n in range(3):
        session.recorder.message("client", call_with(n, many_keys(65_536, n * 1000)), **how)
        session.recorder.message("client", [call_with(9, many_keys(65_536, n * 1000))], **how)
    assert kinds(session) == ["request"] * 6 and cost() == 6 * 65_536


def test_all_mappings_of_one_message_have_the_one_bound(tmp_path, cost):
    halves = many_keys(40_000 - 1), many_keys(40_000 - 1, 1000)
    known = {"name": "rider", "version": "7"}
    session = Session(tmp_path / "a")
    session.client(asks("initialize", {"clientInfo": known | halves[0]} | halves[1])[1])
    assert kinds(session) == ["other"] and cost() <= 65_536
    for more, who in ((halves[0], known), (halves[1], None)):
        session = Session(tmp_path / "b")
        meta = {INFO: known} | more
        session.client(asks("tools/call", {"name": "x", "_meta": meta} | halves[0])[1])
        (event,) = session.of_kind("request")  # an identity that is not read stops nothing
        assert event.get("client") == who


@pytest.mark.parametrize("how", HOW)
def test_past_the_bound_the_keys_the_recorder_reads_are_read(tmp_path, how):
    session = Session(tmp_path)
    who = {"name": "rider", "version": "7"}
    batch = [call_with(1, many_keys(70_100)), call_with(2, {"_meta": {INFO: who}})]
    session.recorder.message("client", batch, **how)
    assert kinds(session) == ["other", "request"]
    assert session.of_kind("request")[0]["client"] == who


def test_the_answers_of_a_batch_have_the_one_bound_too(tmp_path, cost):
    session = Session(tmp_path)
    for n in range(4):
        session.client(call_with(n, {}))
    before = cost()
    more = [many_keys(40_100), many_keys(40_100, 1000), {}, many_keys(40_100)]
    session.server([says({"content": []} | keys, n)[1] for n, keys in enumerate(more)])
    answers = session.of_kind("response")
    assert [event.get("unpaired") for event in answers] == [None, "ambiguous", None, None]
    assert cost() - before <= 65_536


def test_a_batch_is_read_the_same_with_the_word_of_the_guard_and_without(tmp_path):
    """With it the shapes of all items are decided before the first is written."""
    found = []
    for n, how in enumerate(HOW):
        session = Session(tmp_path / f"{n}")
        who = {INFO: {"name": "rider"}} | many_keys(40_100)
        batch = [
            asks("ping", {"_meta": who}, 1)[1],
            call_with(2, many_keys(40_100, 1000)),
            call_with(3, many_keys(40_100, 2000)),
        ]
        session.recorder.message("client", batch, **how)
        found.append([(event["kind"], "client" in event) for event in session.events()[1:]])
    assert found == [[("request", False), ("request", False), ("other", False)]] * 3


@pytest.mark.parametrize("how", HOW)
def test_past_the_bound_an_argument_is_taken_for_the_token(tmp_path, cost, how):
    session = Session(tmp_path, token_param="confirm_token")
    batch = []
    for n in range(5):
        batch.append(asks("tools/call", {"name": "x", "arguments": many_keys(40_100, n * 1000)})[1])
        batch[-1]["id"] = n
    batch.append(asks("tools/call", {"name": "x", "arguments": {}}, 9)[1])
    session.recorder.message("client", batch, **how)
    hashes = [event["args_hash"] for event in session.of_kind("request")]
    assert len(set(hashes)) == 3 and len(set(hashes[2:])) == 1 and hashes[0] != hashes[1]
    assert cost() <= 65_536


def test_a_long_key_that_is_one_the_recorder_reads_is_none():
    assert not lookalike({key_of(300): 1}, (key_of(300),))


@pytest.mark.parametrize(("length", "plain"), [(256, True), (257, False)])
def test_a_request_with_a_long_key_beside_its_name_is_not_plain(tmp_path, length, plain):
    session = Session(tmp_path)
    session.call("get_bike", {}, 1, **{key_of(length): 1})
    session.result(1, {"content": []})
    session.close()
    stopped = session.last()["pairing_stopped"]["client"]
    if plain:
        assert stopped is None and session.of_kind("response")[0]["method"] == "tools/call"
    else:
        assert stopped["cause"] == "lookalike" and session.of_kind("request") == []


@pytest.mark.parametrize(("length", "word"), [(256, None), (257, "ambiguous")])
def test_a_result_with_a_long_key_is_not_read(tmp_path, length, word):
    session = Session(tmp_path)
    session.call("get_bike", {}, 1)
    session.result(1, {"content": [], key_of(length): 1})
    assert session.of_kind("response")[0].get("unpaired") == word


@pytest.mark.parametrize(("length", "known"), [(256, True), (257, False)])
def test_a_long_key_beside_an_identity_closes_it(tmp_path, length, known):
    who = {"name": "rider", "version": "7"}
    for place in range(3):
        meta, info, params = {INFO: dict(who)}, {}, {}
        [params, meta, info][place][key_of(length)] = 1
        meta[INFO] |= info
        session = Session(tmp_path)
        session.client(asks("ping", params | {"_meta": meta})[1])
        session.client(asks("ping", {"_meta": {INFO: who}}, 2)[1])
        assert [e.get("client") for e in session.of_kind("request")] == [
            who if known else None,
            None,
        ]
