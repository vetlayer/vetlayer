"""The guard, one decision at a time: every row of its decision order and every cause."""

import ast
import dataclasses

import pytest

import vetlayer.guard as guard_module
import vetlayer.record as record
from vetlayer.guard import (
    CAUSES,
    OVERSIZE,
    REFUSALS,
    Decision,
    Guard,
    GuardConfig,
)
from vetlayer.record import AMBIGUOUS, BLANK

GUARDED = frozenset({"delete_ticket", "post_tickets", "put_ticket_by_id"})
MARK = "zq" + "7f3a9c" + "qz"  # a marker no fixed sentence holds


class Clock:
    """The monotonic clock the guard is given; the test moves it."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Tokens:
    """A token factory whose tokens the test can name: `token(0)`, `token(1)`, ..."""

    def __init__(self) -> None:
        self.made = 0

    @staticmethod
    def token(number: int) -> str:
        return "tok" + f"{number:04d}" + "-" + "zQ9_" * 8

    def __call__(self) -> str:
        self.made += 1
        return self.token(self.made - 1)


def config(**changes: object) -> GuardConfig:
    return GuardConfig(**{"tools": GUARDED, **changes})  # type: ignore[arg-type]


def make(clock: Clock | None = None, tokens: Tokens | None = None, **changes: object) -> Guard:
    return Guard(config(**changes), clock or Clock(), tokens or Tokens())


def call(name: object, arguments: object = None, request_id: object = 1, **params: object) -> dict:
    """A `tools/call` request; `arguments=None` leaves the key out."""
    inner: dict[str, object] = {"name": name}
    if arguments is not None:
        inner["arguments"] = arguments
    inner.update(params)
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": inner}


def refusal(request_id: object, cause: str) -> dict:
    """The exact answer a refused request with a readable id gets."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {"content": [{"type": "text", "text": REFUSALS[cause]}], "isError": True},
    }


def assert_refused(decision: Decision, cause: str, request_id: object = 1) -> None:
    assert decision.kind == "answer"
    assert decision.guard == "refused"
    assert decision.cause == cause
    assert decision.message == refusal(request_id, cause)


def assert_dropped(decision: Decision, cause: str) -> None:
    assert decision.kind == "drop"
    assert decision.guard == "refused"
    assert decision.cause == cause
    assert decision.message is None


def assert_forwarded(decision: Decision) -> None:
    assert decision == Decision("forward")
    assert decision.message is None and decision.guard is None and decision.cause is None


class DictSub(dict):
    pass


class ListSub(list):
    pass


class StrSub(str):
    pass


class IntSub(int):
    pass


# The recorder's definitions


def test_the_recorder_gives_its_one_definition_of_lookalike_and_of_a_canonical_id():
    assert {"fold", "lookalike", "id_kind"} <= set(record.__all__)
    assert record.fold("NA-me\u200b ") == "name"
    assert record.lookalike({"Name": 1}, ("name",)) is True
    assert record.lookalike({"name": 1, "other": 2}, ("name",)) is False
    assert record.id_kind(7) == "int"
    assert record.id_kind("a-1") == "str"
    assert record.id_kind(True) is None
    assert not hasattr(record, "_fold")
    assert not hasattr(record, "_lookalike")
    assert not hasattr(record, "_id_kind")


# The module


def test_the_module_reads_nothing_and_writes_nothing():
    """No I/O, no logging, no clock, no threads, no environment: the imports say so."""
    source = open(guard_module.__file__, encoding="utf-8").read()
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert imported <= {
        "hashlib",
        "hmac",
        "json",
        "math",
        "re",
        "secrets",
        "unicodedata",
        "collections.abc",
        "dataclasses",
        "types",
        "typing",
        "vetlayer.record",
    }
    for word in ("print(", "open(", "isinstance(", ".format(", "getenv", "global "):
        assert word not in source, word


def test_the_name_is_spelled_as_the_product_spells_it():
    source = open(guard_module.__file__, encoding="utf-8").read()
    assert "VetLayer" in source
    assert "Vet" + "layer" not in source


def test_the_causes_are_the_fixed_ten():
    assert CAUSES == (
        "expired",
        "used",
        "unknown_token",
        "other_tool",
        "other_arguments",
        "lookalike",
        "unreadable",
        "cap",
        "token_param_taken",
        "internal",
    )
    assert tuple(REFUSALS) == CAUSES


def test_the_ten_refusals_are_these_sentences():
    assert dict(REFUSALS) == {
        "expired": (
            "Nothing was done. The confirmation token is too old and is now spent. "
            "Call the tool again without a token to get a new proposal."
        ),
        "used": (
            "Nothing was done. The confirmation token was already spent: a token works once, "
            "whether its call was run or refused. "
            "Call the tool again without a token to get a new proposal."
        ),
        "unknown_token": (
            "Nothing was done. VetLayer has no proposal for this confirmation token. "
            "Call the tool again without a token to get a proposal and its token."
        ),
        "other_tool": (
            "Nothing was done. The confirmation token was given for another tool and is now "
            "spent. Call this tool again without a token to get a proposal for it."
        ),
        "other_arguments": (
            "Nothing was done. The arguments are not the ones the confirmation token was given "
            "for, and the token is now spent. Call the tool again without a token to get a "
            "proposal for these arguments, then confirm with exactly the same arguments."
        ),
        "lookalike": (
            "Nothing was done. A key, the method or the tool name in this request looks like "
            "another one without being it. "
            "Send the request again with every key and name spelled exactly."
        ),
        "unreadable": (
            "Nothing was done. VetLayer could not read this request as one tool call. "
            "Send it again with params as an object, name as a string and arguments as an object."
        ),
        "cap": (
            "Nothing was done. This session has reached its limit of tool calls, so no more tool "
            "calls will run in it. Tell the user that the limit was reached."
        ),
        "token_param_taken": (
            "Nothing was done. This tool has a parameter of its own with the name VetLayer uses "
            "for the confirmation token, so its calls cannot be confirmed. Tell the user to "
            "choose another name for the token parameter in the guard settings."
        ),
        "internal": (
            "Nothing was done. VetLayer could not check this request because of a fault of its "
            "own. Tell the user, and do not count on a second try to work."
        ),
    }


def test_no_refusal_says_please_and_each_says_what_to_do_next():
    for sentence in REFUSALS.values():
        assert "please" not in sentence.lower()
        assert sentence.startswith("Nothing was done. ")
        last = sentence.rstrip(".").rsplit(". ", 1)[-1]
        assert last.split()[0] in ("Call", "Send", "Tell"), sentence


def test_the_refusals_cannot_be_changed():
    with pytest.raises(TypeError):
        REFUSALS["cap"] = "x"  # type: ignore[index]


# GuardConfig


def test_the_defaults_of_the_config():
    made = GuardConfig(tools=GUARDED)
    assert made.expires_s == 300
    assert made.max_calls is None
    assert made.token_param == "confirm_token"
    assert dict(made.proposals) == {}
    assert dict(made.idempotency) == {}


def test_the_config_is_frozen_and_keeps_its_own_copies():
    proposals = {"delete_ticket": "Delete ticket {ticket_id}"}
    idempotency = {"post_tickets": "idempotency_key"}
    made = config(proposals=proposals, idempotency=idempotency)
    proposals["delete_ticket"] = "{"
    idempotency["post_tickets"] = "confirm_token"
    assert dict(made.proposals) == {"delete_ticket": "Delete ticket {ticket_id}"}
    assert dict(made.idempotency) == {"post_tickets": "idempotency_key"}
    with pytest.raises(dataclasses.FrozenInstanceError):
        made.expires_s = 30  # type: ignore[misc]
    with pytest.raises(TypeError):
        made.proposals["delete_ticket"] = "{"  # type: ignore[index]
    with pytest.raises(TypeError):
        made.idempotency["post_tickets"] = "confirm_token"  # type: ignore[index]


TOOLS_MESSAGE = "guard: tools must be a frozenset of strings"
EXPIRES_MESSAGE = "guard: expires_s must be an integer from 30 to 3600"
MAX_CALLS_MESSAGE = "guard: max_calls must be None or an integer from 1"
TOKEN_PARAM_MESSAGE = "guard: token_param must be 1 to 64 letters, digits or underscores"
PROPOSALS_MESSAGE = "guard: proposals must map tool names to templates, all strings"
TEMPLATE_MESSAGE = "guard: a template may hold text and {name} placeholders and no other brace"
IDEMPOTENCY_MESSAGE = "guard: idempotency must map tool names to parameter names, all strings"
IDEMPOTENCY_TOKEN_MESSAGE = (
    "guard: an idempotency parameter must not be the token parameter or look like it"
)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"tools": {"delete_ticket"}}, TOOLS_MESSAGE),
        ({"tools": ["delete_ticket"]}, TOOLS_MESSAGE),
        ({"tools": "delete_ticket"}, TOOLS_MESSAGE),
        ({"tools": frozenset({"delete_ticket", 5})}, TOOLS_MESSAGE),
        ({"tools": frozenset({StrSub("delete_ticket")})}, TOOLS_MESSAGE),
        ({"expires_s": 29}, EXPIRES_MESSAGE),
        ({"expires_s": 3601}, EXPIRES_MESSAGE),
        ({"expires_s": 300.0}, EXPIRES_MESSAGE),
        ({"expires_s": True}, EXPIRES_MESSAGE),
        ({"expires_s": "300"}, EXPIRES_MESSAGE),
        ({"expires_s": None}, EXPIRES_MESSAGE),
        ({"max_calls": 0}, MAX_CALLS_MESSAGE),
        ({"max_calls": -1}, MAX_CALLS_MESSAGE),
        ({"max_calls": 1.0}, MAX_CALLS_MESSAGE),
        ({"max_calls": True}, MAX_CALLS_MESSAGE),
        ({"max_calls": "3"}, MAX_CALLS_MESSAGE),
        ({"token_param": ""}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "a" * 65}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "confirm token"}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "confirm-token"}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "confirm_token\n"}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "t\u00f6ken"}, TOKEN_PARAM_MESSAGE),
        ({"token_param": "{confirm_token}"}, TOKEN_PARAM_MESSAGE),
        ({"token_param": 5}, TOKEN_PARAM_MESSAGE),
        ({"token_param": StrSub("confirm_token")}, TOKEN_PARAM_MESSAGE),
        ({"proposals": ["delete_ticket"]}, PROPOSALS_MESSAGE),
        ({"proposals": 5}, PROPOSALS_MESSAGE),
        ({"proposals": {"delete_ticket": 5}}, PROPOSALS_MESSAGE),
        ({"proposals": {5: "x"}}, PROPOSALS_MESSAGE),
        ({"proposals": {"delete_ticket": StrSub("x")}}, PROPOSALS_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket_id"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete ticket_id}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {{ticket_id}}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket_id!r}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket_id:>10}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket.id}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket[0]}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {0.__class__}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket id}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {t\u00efcket}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {" + "a" * 65 + "}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {a{b}}"}}, TEMPLATE_MESSAGE),
        ({"proposals": {"delete_ticket": "Delete {ticket_id}}"}}, TEMPLATE_MESSAGE),
        ({"idempotency": ["post_tickets"]}, IDEMPOTENCY_MESSAGE),
        ({"idempotency": {"post_tickets": 5}}, IDEMPOTENCY_MESSAGE),
        ({"idempotency": {5: "idempotency_key"}}, IDEMPOTENCY_MESSAGE),
        ({"idempotency": {"post_tickets": StrSub("idempotency_key")}}, IDEMPOTENCY_MESSAGE),
        ({"idempotency": {"post_tickets": "confirm_token"}}, IDEMPOTENCY_TOKEN_MESSAGE),
        ({"idempotency": {"post_tickets": "Confirm_Token"}}, IDEMPOTENCY_TOKEN_MESSAGE),
        ({"idempotency": {"post_tickets": "confirm_token "}}, IDEMPOTENCY_TOKEN_MESSAGE),
        ({"idempotency": {"post_tickets": "confirm\u200b_token"}}, IDEMPOTENCY_TOKEN_MESSAGE),
        (
            {"token_param": "vl_token", "idempotency": {"post_tickets": "VL_token"}},
            IDEMPOTENCY_TOKEN_MESSAGE,
        ),
    ],
)
def test_the_config_refuses_what_would_make_the_guard_unsound(changes, message):
    with pytest.raises(ValueError) as caught:
        config(**changes)
    assert str(caught.value) == message


def test_an_idempotency_parameter_that_folds_to_another_name_is_accepted():
    """A hyphen folds away and an underscore does not, so `VL-TOKEN` is not `vl_token`."""
    made = config(token_param="vl_token", idempotency={"post_tickets": "VL-TOKEN"})
    assert made.idempotency["post_tickets"] == "VL-TOKEN"


def test_the_limits_of_the_config_are_accepted():
    assert config(expires_s=30).expires_s == 30
    assert config(expires_s=3600).expires_s == 3600
    assert config(max_calls=1).max_calls == 1
    assert config(token_param="a").token_param == "a"
    assert config(token_param="A1_" * 21 + "b").token_param == "A1_" * 21 + "b"
    assert config(tools=frozenset()).tools == frozenset()
    made = config(proposals={"delete_ticket": "{a}{b_2} and {" + "c" * 64 + "}\nplain"})
    assert made.proposals["delete_ticket"].endswith("plain")


def test_a_guard_needs_a_config():
    with pytest.raises(ValueError) as caught:
        Guard({"tools": GUARDED}, Clock())  # type: ignore[arg-type]
    assert str(caught.value) == "guard: a Guard needs a GuardConfig"


# Decision


def test_a_decision_is_frozen_and_its_repr_never_prints_its_message():
    decision = Decision("answer", {"text": MARK}, "held", None, "delete_ticket")
    assert MARK not in repr(decision)
    assert MARK not in str(decision)
    assert repr(decision) == (
        "Decision(kind='answer', guard='held', cause=None, tool='delete_ticket')"
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        decision.kind = "forward"  # type: ignore[misc]


def test_the_repr_of_a_guard_shows_counts_only():
    made = make()
    made.decide(AMBIGUOUS)
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=1)"


# Row 0: an exception is a refusal


class Boom(RuntimeError):
    pass


class BrokenAtTheMethod(Guard):
    def _check_lookalike_method(self, method: object) -> bool:
        raise Boom(MARK)


class BrokenEverywhere(Guard):
    def _check_ambiguous_line(self, message: object) -> bool:
        raise Boom(MARK)


def test_an_exception_in_the_guard_is_the_internal_refusal():
    made = BrokenAtTheMethod(config(), Clock())
    decision = made.decide({"jsonrpc": "2.0", "id": 4, "method": "ping"})
    assert_refused(decision, "internal", 4)
    assert decision.tool is None
    assert MARK not in repr(decision) + repr(decision.message)


def test_an_exception_on_a_line_without_a_readable_id_is_a_drop():
    made = BrokenEverywhere(config(), Clock())
    for message in (AMBIGUOUS, BLANK, 5, [1], {"jsonrpc": "2.0", "method": "ping"}, {"id": 1}):
        assert_dropped(made.decide(message), "internal")
    assert made.dropped == 6


class RaisingKey:
    """A key that cannot be compared: reading `method` out of its dict raises."""

    def __hash__(self) -> int:
        return hash("method")

    def __eq__(self, other: object) -> bool:
        raise Boom(MARK)


def test_a_message_that_cannot_even_be_read_for_its_id_is_dropped():
    made = make()
    decision = made.decide({"jsonrpc": "2.0", "id": 1, RaisingKey(): "tools/call"})
    assert_dropped(decision, "internal")
    assert made.dropped == 1


def test_decide_line_never_raises():
    made = make()
    assert_dropped(made.decide_line("{}", 100), "internal")  # type: ignore[arg-type]
    assert_dropped(made.decide_line(None, 100), "internal")  # type: ignore[arg-type]
    assert_dropped(made.decide_line(bytearray(b"{}"), 100), "internal")  # type: ignore[arg-type]
    assert_dropped(made.decide_line(b"{}", None), "internal")  # type: ignore[arg-type]
    assert made.dropped == 4


# Row 1: lines a strict reader did not read


def test_an_oversize_line_is_dropped():
    made = make()
    assert_dropped(made.decide(OVERSIZE), "unreadable")
    assert made.dropped == 1
    assert repr(OVERSIZE) == "OVERSIZE"


def test_an_ambiguous_line_is_dropped_and_no_id_is_read_out_of_it():
    made = make()
    assert_dropped(made.decide(AMBIGUOUS), "unreadable")
    line = b'{"jsonrpc":"2.0","id":1,"id":1,"method":"ping"}'
    assert_dropped(made.decide_line(line, 1000), "unreadable")
    assert made.dropped == 2


def test_a_blank_line_is_forwarded():
    made = make()
    assert_forwarded(made.decide(BLANK))
    assert_forwarded(made.decide_line(b" \r\n", 1000))
    assert made.dropped == 0


def test_decide_line_measures_the_line_before_it_reads_it():
    made = make()
    line = b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
    assert_forwarded(made.decide_line(line, len(line)))
    assert_dropped(made.decide_line(line, len(line) - 1), "unreadable")
    assert_dropped(made.decide_line(b" " * 50, 49), "unreadable")


@pytest.mark.parametrize(
    "line",
    [
        b'{"jsonrpc":"2.0","id":1,"method":"ping"} trailing',
        b'\xef\xbb\xbf{"jsonrpc":"2.0","id":1,"method":"ping"}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","x":"\xff"}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","x":NaN}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","x":1e999}',
        b'{"jsonrpc":"2.0","id":1,\r"method":"ping"}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","x":"\\ud800"}',
        b"not json",
    ],
)
def test_every_kind_of_ambiguous_line_is_dropped(line):
    made = make()
    assert_dropped(made.decide_line(line, 1000), "unreadable")


# Row 2: a value that is not a message


@pytest.mark.parametrize("value", [5, 0, -1.5, "tools/call", "", True, False, None])
def test_a_bare_json_scalar_is_forwarded(value):
    assert_forwarded(make().decide(value))


@pytest.mark.parametrize(
    "value",
    [
        object(),
        (1, 2),
        b"{}",
        {1, 2},
        DictSub({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        ListSub([1]),
        StrSub("x"),
        IntSub(5),
        call,
    ],
)
def test_a_value_no_strict_reader_produces_is_dropped(value):
    made = make()
    assert_dropped(made.decide(value), "unreadable")
    assert made.dropped == 1


# Row 3: batches

PING = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
RESULT = {"jsonrpc": "2.0", "id": 3, "result": {}}


@pytest.mark.parametrize(
    "batch",
    [
        [],
        [PING],
        [PING, RESULT, {"jsonrpc": "2.0", "method": "notifications/initialized"}],
        [[PING], [[RESULT]], 5, "tools/call", None, True, 1.5],
        [{"jsonrpc": "2.0", "id": 1, "method": ["tools/call"]}],
        [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}],
        [{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"method": "tools/call"}}],
    ],
)
def test_a_batch_without_a_call_is_forwarded(batch):
    made = make()
    assert_forwarded(made.decide(batch))
    assert made.dropped == 0


@pytest.mark.parametrize(
    "batch",
    [
        [call("get_tickets")],
        [call("delete_ticket", {"ticket_id": 7})],
        [PING, call("get_tickets")],
        [PING, [RESULT, [[call("get_tickets")]]]],
        [{"jsonrpc": "2.0", "method": "tools/call"}],
        [{"method": "Tools/Call"}],
        [{"method": "tools/call "}],
        [{"method": "\uff54ools/call"}],
        [{"jsonrpc": "2.0", "id": 1, "Method": "ping"}],
        [{"jsonrpc": "2.0", "id": 1, "method": "ping", "ID": 2}],
        [{"jsonrpc": "2.0", "id": 1, "method": "ping", "para\u200bms": {}}],
        [{"jsonrpc": "2.0", "id": 1, "method": StrSub("tools/call")}],
        [PING, DictSub(PING)],
        [PING, ListSub([PING])],
        [PING, StrSub("x")],
        [PING, object()],
        [PING, (1, 2)],
    ],
)
def test_a_batch_that_holds_a_call_or_anything_unclear_is_dropped_never_answered(batch):
    made = make()
    assert_dropped(made.decide(batch), "unreadable")
    assert made.dropped == 1


# Row 4: a top-level key that looks like one the guard reads

TOP_LOOKALIKES = [
    "JSONRPC",
    "Id",
    "ID",
    "id ",
    " id",
    "i\u200bd",
    "\uff49\uff44",
    "Method",
    "METHOD",
    "method\u0000",
    "me-thod",
    "\uff4dethod",
    "Params",
    "params\n",
    "par\u00adams",
    "\u0131d",
]


@pytest.mark.parametrize("key", TOP_LOOKALIKES)
def test_a_top_level_lookalike_key_is_refused(key):
    made = make()
    message = {"jsonrpc": "2.0", "id": 9, "method": "ping", key: MARK}
    decision = made.decide(message)
    assert_refused(decision, "lookalike", 9)
    assert decision.tool is None
    assert MARK not in repr(decision.message)


@pytest.mark.parametrize("key", TOP_LOOKALIKES)
def test_a_top_level_lookalike_key_on_a_call_of_a_guarded_tool_is_refused(key):
    message = {**call("delete_ticket", {"ticket_id": 7}), key: "x"}
    assert_refused(make().decide(message), "lookalike")


def test_a_top_level_lookalike_key_without_a_readable_id_or_a_method_is_dropped():
    made = make()
    assert_dropped(made.decide({"jsonrpc": "2.0", "method": "ping", "Params": {}}), "lookalike")
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "Method": "ping"}), "lookalike")
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "result": {}, "ID": 2}), "lookalike")
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "method": 5, "Params": {}}), "lookalike")
    assert made.dropped == 4


def test_a_key_that_is_not_a_string_is_a_lookalike():
    assert_refused(make().decide({"jsonrpc": "2.0", "id": 1, "method": "ping", 5: 1}), "lookalike")


@pytest.mark.parametrize("key", ["extra", "result", "error", "Result", "_meta", "name", "ids"])
def test_a_top_level_key_that_looks_like_none_of_the_four_passes(key):
    assert_forwarded(make().decide({"jsonrpc": "2.0", "id": 1, "method": "ping", key: {}}))


# Row 5: the method

METHOD_LOOKALIKES = [
    "Tools/Call",
    "TOOLS/CALL",
    "tools/call ",
    " tools/call",
    "tools/call\n",
    "tools/\u200bcall",
    "tools\uff0fcall",
    "\uff54\uff4f\uff4f\uff4c\uff53/call",
    "tools.call",
    "tools-call",
    "toolscall",
    "tools//call",
    "tools/call\u0000",
]


@pytest.mark.parametrize("method", METHOD_LOOKALIKES)
def test_a_method_that_looks_like_tools_call_is_refused(method):
    message = {
        "jsonrpc": "2.0",
        "id": "r-1",
        "method": method,
        "params": {"name": "get_tickets", "arguments": {}},
    }
    decision = make().decide(message)
    assert_refused(decision, "lookalike", "r-1")
    assert decision.tool is None


def test_a_method_lookalike_without_a_readable_id_is_dropped():
    made = make()
    assert_dropped(made.decide({"jsonrpc": "2.0", "method": "Tools/Call"}), "lookalike")
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": None, "method": "TOOLS/CALL"}), "lookalike")
    assert made.dropped == 2


@pytest.mark.parametrize(
    "method",
    ["ping", "tools/list", "initialize", "tools_call", "tools/called", "call/tools", "", "tools"],
)
def test_any_other_method_is_forwarded(method):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {"name": "delete_ticket", "arguments": {"ticket_id": 7}},
    }
    made = make()
    assert_forwarded(made.decide(message))
    assert made.forwarded_calls == 0


@pytest.mark.parametrize("method", [5, 1.5, None, True, ["tools/call"], {"tools/call": 1}])
def test_a_method_that_is_not_a_string_is_forwarded(method):
    assert_forwarded(make().decide({"jsonrpc": "2.0", "id": 1, "method": method}))


def test_a_response_and_a_notification_are_forwarded():
    made = make()
    assert_forwarded(made.decide({"jsonrpc": "2.0", "id": 1, "result": {"content": []}}))
    assert_forwarded(made.decide({"jsonrpc": "2.0", "id": 1, "error": {"code": 1}}))
    assert_forwarded(made.decide({"jsonrpc": "2.0", "method": "notifications/cancelled"}))
    assert_forwarded(made.decide({}))


@pytest.mark.parametrize("method", [StrSub("tools/call"), StrSub("ping"), object(), (1,), b"x"])
def test_a_method_no_strict_reader_produces_is_dropped(method):
    made = make()
    assert_dropped(made.decide({"jsonrpc": "2.0", "id": 1, "method": method}), "lookalike")
    assert made.dropped == 1


# Row 6: the shape of a call


def raw_call(params: object = None, request_id: object = 1, **top: object) -> dict:
    message: dict[str, object] = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call"}
    if params is not None:
        message["params"] = params
    message.update(top)
    return message


@pytest.mark.parametrize(
    "params",
    [
        None,  # absent
        ["delete_ticket", {"ticket_id": 7}],
        "delete_ticket",
        5,
        True,
        DictSub({"name": "get_tickets", "arguments": {}}),
    ],
)
def test_params_that_are_not_exactly_a_dict_are_unreadable(params):
    made = make()
    assert_refused(made.decide(raw_call(params)), "unreadable")
    message = raw_call(params)
    del message["id"]
    assert_dropped(made.decide(message), "unreadable")


def test_params_that_are_null_are_unreadable():
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": None}
    assert_refused(make().decide(message), "unreadable")


PARAMS_LOOKALIKES = [
    "Name",
    "NAME",
    "name ",
    "na\u200bme",
    "\uff4e\uff41\uff4d\uff45",
    "name\u0000",
    "n-ame",
    "Arguments",
    "ARGUMENTS",
    "arguments\t",
    "argu\u200dments",
    "\uff41rguments",
]


@pytest.mark.parametrize("key", PARAMS_LOOKALIKES)
@pytest.mark.parametrize("name", ["get_tickets", "delete_ticket"])
def test_a_params_key_that_looks_like_name_or_arguments_is_refused(key, name):
    made = make()
    decision = made.decide(call(name, {"ticket_id": 7}, **{key: MARK}))
    assert_refused(decision, "lookalike")
    assert decision.tool is None
    assert MARK not in repr(decision.message)
    assert made.forwarded_calls == 0


@pytest.mark.parametrize("key", PARAMS_LOOKALIKES)
def test_a_params_lookalike_in_place_of_the_real_key_is_refused(key):
    message = raw_call({key: "delete_ticket"})
    assert_refused(make().decide(message), "lookalike")


def test_a_params_lookalike_is_named_before_a_missing_name():
    """The order of the rows: the look-alike is the cause, though `name` is absent too."""
    assert_refused(make().decide(raw_call({"Name": "delete_ticket"})), "lookalike")
    assert_refused(make().decide(raw_call({"name": 5, "Arguments": {}})), "lookalike")


@pytest.mark.parametrize(
    "name", [5, None, True, 1.5, ["delete_ticket"], {"delete_ticket": 1}, StrSub("delete_ticket")]
)
def test_a_name_that_is_not_exactly_a_string_is_unreadable(name):
    made = make()
    assert_refused(made.decide(raw_call({"name": name, "arguments": {}})), "unreadable")
    assert_dropped(
        made.decide(raw_call({"name": name, "arguments": {}}, request_id=None)), "unreadable"
    )


def test_a_call_without_a_name_is_unreadable():
    assert_refused(make().decide(raw_call({"arguments": {}})), "unreadable")
    assert_refused(make().decide(raw_call({})), "unreadable")


@pytest.mark.parametrize(
    "arguments", [[1, 2], "x", 5, True, 1.5, DictSub({"ticket_id": 7}), DictSub()]
)
@pytest.mark.parametrize("name", ["get_tickets", "delete_ticket"])
def test_arguments_that_are_not_exactly_a_dict_are_unreadable(arguments, name):
    made = make()
    decision = made.decide(raw_call({"name": name, "arguments": arguments}))
    assert_refused(decision, "unreadable")
    assert decision.tool is None
    assert made.forwarded_calls == 0


@pytest.mark.parametrize("name", ["get_tickets", "delete_ticket"])
def test_arguments_that_are_null_are_unreadable(name):
    message = raw_call({"name": name, "arguments": None})
    assert_refused(make().decide(message), "unreadable")


# Row 7: a name that looks like a guarded one

NAME_LOOKALIKES = [
    "Delete_Ticket",
    "DELETE_TICKET",
    "delete_ticket ",
    " delete_ticket",
    "delete_ticket\n",
    "delete_ticket\u0000",
    "delete\u200b_ticket",
    "delete-_ticket",
    "delete_ticket.",
    "\uff44\uff45\uff4c\uff45\uff54\uff45_ticket",
    "delete\uff3fticket",
    "delete_t\u0131cket",
    "delete_ticket\u00ad",
    "d\u2060elete_ticket",
]


@pytest.mark.parametrize("name", NAME_LOOKALIKES)
def test_a_name_that_looks_like_a_guarded_one_is_refused(name):
    made = make()
    decision = made.decide(call(name, {"ticket_id": 7}))
    assert_refused(decision, "lookalike")
    assert decision.tool is None
    assert made.forwarded_calls == 0


def test_a_name_lookalike_without_a_readable_id_is_dropped():
    made = make()
    assert_dropped(made.decide(call("DELETE_TICKET", {}, request_id=1.5)), "lookalike")
    assert made.dropped == 1


@pytest.mark.parametrize(
    "request_id",
    [
        None,
        True,
        False,
        1.0,
        -1,
        2**31,
        "",
        " a",
        "a ",
        "a" * 129,
        "caf\u00e9",
        "a\nb",
        [1],
        {"a": 1},
        IntSub(5),
        StrSub("a"),
    ],
)
def test_an_id_of_every_unreadable_kind_gets_no_answer(request_id):
    made = make()
    assert_dropped(made.decide(call("DELETE_TICKET", {}, request_id=request_id)), "lookalike")
    assert_dropped(made.decide(raw_call([], request_id=request_id)), "unreadable")
    assert made.dropped == 2


@pytest.mark.parametrize("request_id", [0, 7, 2**31 - 1, "a", "a b", "x" * 128, "~!"])
def test_an_id_of_every_readable_kind_is_echoed(request_id):
    assert_refused(make().decide(raw_call([], request_id=request_id)), "unreadable", request_id)
