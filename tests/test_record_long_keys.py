"""A key of more than MAX_FOLDED characters looks like every key the recorder reads, and is not
folded. Unicode normalization takes time by the square of the length for some texts and holds
the interpreter lock, so one such key could stop every thread of a proxy for hours."""

import json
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


def key_of(length: int) -> str:
    return "z" * length


def test_a_long_key_looks_like_every_key_and_a_shorter_one_is_folded():
    assert not lookalike({key_of(256): 1, "name": 2}, ("name",))
    assert lookalike({key_of(257): 1}, ("name",))
    assert lookalike({"\u200b" * 252 + "NAME": 1}, ("name",))


def many_keys(characters: int) -> dict[str, int]:
    """Keys of 200 characters and a last shorter one that have so many together, and like none."""
    count, rest = divmod(characters, 200)
    return {f"{n:06d}".ljust(length, "z"): 1 for n, length in enumerate([200] * count + [rest])}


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
