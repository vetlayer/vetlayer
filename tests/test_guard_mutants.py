"""The mutation table: every check of the guard, switched off in turn, is caught.

A check is a method of `Guard` named `_check_<name>`. The package has no way to turn one off,
so each row turns its check off here, in a subclass, and the invariant suite of
tests/test_guard_property.py (the scenarios and the seeds, run in this process against the
subclass) must then report a violation: by the scenario and the rule the row names, and by the
seeds as well. The table and the methods are compared both ways, so a check cannot be added
without a row, and a row needs a scenario that catches it.

`WEAKENED` are guards whose checks all run and in which one of them, or one step beside them,
does less than it should. They are held to the same. `UNSEEN_TABLE` does it for the one definition
of a character that cannot be shown and for everyone who asks it.
"""

import dataclasses
import inspect
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from test_guard_property import (
    APART,
    CUT,
    DROPPED,
    NOT_KNOWN,
    SCENARIOS,
    check,
    disguise_problems,
    run_seeds,
    scenario_problems,
    seed_problems,
)

import vetlayer.config as config_module
import vetlayer.guard as guard_module
from vetlayer.config import ConfigError, load_config
from vetlayer.guard import (
    REFUSALS,
    Decision,
    Guard,
    GuardConfig,
    cannot_be_shown,
    fold_shown,
    names_token_param,
    proposal,
    serialize,
)
from vetlayer.record import fold

SEEDS = range(150)


def passes(self: Guard, *args: object) -> bool:
    """A check that lets everything pass."""
    return True


def raises_again(self: Guard, message: object) -> object:
    """No refusal for a failure of the guard: the exception goes on to the caller."""
    raise  # noqa: PLE0704


def spends_nothing(self: Guard, entry: object) -> None:
    """No spending step: a presented token stays good."""


@dataclass(frozen=True)
class Row:
    """One check: what stands in for it when it is off, and what catches that. `caught_by`
    pairs a scenario with the rule of the checker that must report.

    `also_off` names checks that back this one up for every line it refuses, so that the line
    is refused all the same, by another cause, when this check alone is off. They are switched
    off with it; the unit tests of the guard hold the cause this check gives by itself."""

    caught_by: tuple[tuple[str, str], ...]
    off: Callable[..., object] = passes
    also_off: tuple[str, ...] = ()


TABLE: dict[str, Row] = {
    "exception_refuses": Row(
        (("the guard fails", "raised"), ("the guard fails", "no-token")), raises_again
    ),
    "ambiguous_line": Row(
        (
            ("a repeated key", "not-strict"),
            ("a repeated key", "guarded-unproven"),
            ("a line over the cap", "oversize"),
            ("a line over the cap", "guarded-unproven"),
        ),
        also_off=("message", "version"),
    ),
    "unsafe_keys": Row((("a key that changes objects in a request", "changes-objects"),)),
    "message": Row(
        (
            ("a call under a method in a list", "not-a-message"),
            ("a batch that is empty or holds a number", "not-a-message"),
        )
    ),
    "batch": Row((("a call in a batch", "guarded-unproven"),)),
    "message_keys": Row((("a key beside the message", "extra-key"),)),
    "version": Row((("another jsonrpc version", "jsonrpc-version"),)),
    "call_id": Row((("a tool call without an id of a str or an int", "call-id"),)),
    "lookalike_message_key": Row(
        (
            ("a look-alike top-level key", "guarded-unproven"),
            ("a top-level key with a filler", "guarded-unproven"),
        ),
        also_off=("message_keys",),
    ),
    "lookalike_method": Row(
        (
            ("a look-alike method", "guarded-unproven"),
            ("a method with a filler", "guarded-unproven"),
            ("a method with an underscore", "guarded-unproven"),
        )
    ),
    "params_exact": Row((("positional params", "guarded-unproven"),)),
    "lookalike_params_key": Row(
        (
            ("a look-alike key in params", "guarded-unproven"),
            ("a key in params with a filler", "guarded-unproven"),
        )
    ),
    "name_exact": Row((("a name in a list", "guarded-unproven"),)),
    "arguments_exact": Row((("arguments in a list", "unclear-call"),)),
    "lookalike_name": Row(
        (
            ("a look-alike name", "lookalike-name"),
            ("a look-alike name without its underscore", "lookalike-name"),
            ("a look-alike name with a filler", "lookalike-name"),
            ("a guarded name without a letter", "lookalike-name"),
            ("a guarded name without its accent", "lookalike-name"),
            ("a mark kept apart from its letter", "server-reads"),
            ("two marks kept apart in two ways", "server-reads"),
            ("the marks of a capital", "server-reads"),
        )
    ),
    "fold_cap": Row(
        (
            ("a token under a key too long to fold", "token-spent"),
            ("a token under a long key in place of arguments", "token-spent"),
            ("a token under a long key in place of params", "token-spent"),
            ("a token on a ping under a long key", "token-spent"),
            ("a long argument name on an unguarded call", "unclear-call"),
            ("a long tool name", "lookalike-name"),
            ("a long method", "guarded-unproven"),
            ("a long key in params", "guarded-unproven"),
        )
    ),
    "plain": Row(
        (
            ("a tool name outside ASCII", "outside-ascii"),
            ("a tool name with a character a server drops", "server-reads"),
            ("a tool name not known here", "outside-ascii"),
            ("a capital letter of a newer Unicode", "server-reads"),
            ("a method with a character a server drops", "guarded-unproven"),
            ("a method with a NUL", "guarded-unproven"),
            ("a method not known here", "guarded-unproven"),
            ("a key in params with a character a server drops", "guarded-unproven"),
            ("a key in params not known here", "guarded-unproven"),
            ("a token under params with a character a server drops", "token-spent"),
            ("a token under arguments with a character a server drops", "token-spent"),
            ("a token under a key not known here in place of arguments", "token-spent"),
            ("a token under a key not known here in place of params", "token-spent"),
        )
    ),
    "fold_known": Row(
        (
            ("a token under a key not known here", "token-spent"),
            ("a token on a ping under a key not known here", "token-spent"),
            ("an argument name not known here", "unclear-call"),
        )
    ),
    "cap": Row((("the cap on unguarded calls", "cap"), ("the cap on a confirmed call", "cap"))),
    "single_use": Row(
        (
            ("a token used twice", "token-spent"),
            ("a token used twice", "two-forwards"),
            ("a token spent by a refusal", "token-spent"),
            ("a token on an unguarded call", "token-spent"),
            ("a token on another method", "token-spent"),
            ("a token beside a look-alike name", "token-spent"),
            ("a token beside a name without its underscore", "token-spent"),
            ("a token beside a look-alike method", "token-spent"),
            ("a token beside a look-alike top-level key", "token-spent"),
            ("a token beside a look-alike key in params", "token-spent"),
            ("a token under a look-alike of its key", "token-spent"),
            ("a token under a look-alike of params", "token-spent"),
            ("a token under a look-alike of arguments", "token-spent"),
            ("a token under its key with a filler", "token-spent"),
            ("a token under params with a filler", "token-spent"),
            ("a token under arguments with a filler", "token-spent"),
            ("a token in a batch", "token-spent"),
        ),
        spends_nothing,
    ),
    "values_exact": Row(
        (
            ("a value no parser produces", "held-unexpected"),
            ("a value no parser produces", "guarded-unproven"),
        )
    ),
    "lookalike_token_key": Row(
        (
            ("a look-alike of the token key", "unclear-call"),
            ("a look-alike of the token key on an unguarded tool", "unclear-call"),
            ("the token key with a filler", "unclear-call"),
            ("the token key with an accent", "unclear-call"),
        )
    ),
    "readable_id": Row((("a confirmation without a readable id", "no-id"),)),
    "token_param_free": Row((("a tool marked taken", "taken"),)),
    "token_present": Row((("a call without a token", "no-token"),)),
    "token_known": Row((("a token nobody issued", "no-proposal"),)),
    "tool_bound": Row((("a token of another tool", "other-tool"),)),
    "arguments_bound": Row(
        (
            ("changed arguments", "other-arguments"),
            ("a key of params added", "other-params"),
            ("a key of params dropped", "other-params"),
            ("a key of params changed", "other-params"),
        )
    ),
    "expiry": Row((("an expired token", "expired"),)),
}


class FoldsToolNamesLikeKeys(Guard):
    """The tool name is compared by the fold of a key, which keeps the underscore."""

    def _check_lookalike_name(self, name: object) -> bool:
        if type(name) is not str or name in self._config.tools:
            return True
        return not self._looks_like(name, frozenset(fold(tool) for tool in self._config.tools))


class FoldsTheMethodLikeAKey(Guard):
    """The method is compared by the fold of a key, which keeps the underscore."""

    def _looks_like_method(self, text: str) -> bool:
        return self._looks_like_protocol(text, frozenset({fold_shown("tools/call")}))


class KeepsTheFillersOfAKey(Guard):
    """An argument name is compared by the recorder's fold, which keeps the letters that show
    as a blank."""

    def _looks_like(self, text: str, folded: frozenset[str]) -> bool:
        return not self._check_fold_cap(text) or fold(text) in folded


class FoldsNamesWhole(Guard):
    """A tool name and an argument name are folded whole, by the recorder's fold, and what
    cannot be shown is dropped then. A letter and its mark are one letter, or two when something
    hidden keeps them apart. A tool name outside ASCII is compared like any other."""

    def _check_lookalike_name(self, name: object) -> bool:
        if type(name) is not str or name in self._config.tools or len(name) > 256:
            return super()._check_lookalike_name(name)
        return self._whole(name) not in {self._whole(tool) for tool in self._config.tools}

    def _looks_like(self, text: str, folded: frozenset[str]) -> bool:
        if len(text) > 256:
            return True
        return self._whole(text) == self._whole(self._config.token_param)

    @staticmethod
    def _whole(text: str) -> str:
        shown = "".join(char for char in fold(text) if not cannot_be_shown(char))
        return shown.replace("_", "")


class FoldsWhatItDoesNotKnow(Guard):
    """A character that this Python does not know folds away."""

    def _check_fold_known(self, text: str) -> bool:
        return True


class JudgesTheStartOfAName(Guard):
    """Only the first characters of a name are looked at."""

    def _check_plain(self, text: str) -> bool:
        return super()._check_plain(text[:64])


class LetsControlCharactersPass(Guard):
    """ASCII is enough, printable or not."""

    def _check_plain(self, text: str) -> bool:
        return text.isascii()


class PassesNamesThatFoldToNothing(Guard):
    """A name without a letter or a digit is no look-alike of one."""

    def _check_lookalike_name(self, name: object) -> bool:
        if type(name) is str and len(name) <= 256 and not any(char.isalnum() for char in name):
            return True
        return super()._check_lookalike_name(name)


def answered(decision: Decision, body: dict) -> Decision:
    message = {"jsonrpc": "2.0", "id": decision.message["id"], **body}
    return dataclasses.replace(decision, message=message, line=serialize(message))


class AnswersEveryRefusalWithAToolResult(Guard):
    def _refuse(self, cause: str, message: object, tool: str | None = None) -> Decision:
        decision = super()._refuse(cause, message, tool)
        if decision.kind != "answer":
            return decision
        block = {"type": "text", "text": REFUSALS[cause]}
        result = {"content": [block], "isError": True, "resultType": "complete"}
        return answered(decision, {"result": result})


class AnswersEveryRefusalWithAnError(Guard):
    def _refuse(self, cause: str, message: object, tool: str | None = None) -> Decision:
        decision = super()._refuse(cause, message, tool)
        if decision.kind != "answer":
            return decision
        return answered(decision, {"error": {"code": -32600, "message": REFUSALS[cause]}})


WEAKENED: dict[type[Guard], tuple[tuple[str, str], ...]] = {
    FoldsNamesWhole: (
        ("the token key with an accent", "unclear-call"),
        ("a guarded name without its accent", "lookalike-name"),
        ("a mark kept apart from its letter", "server-reads"),
    ),
    FoldsWhatItDoesNotKnow: (("an argument name not known here", "unclear-call"),),
    JudgesTheStartOfAName: (("a tool name outside ASCII", "outside-ascii"),),
    LetsControlCharactersPass: (
        ("a tool name outside ASCII", "outside-ascii"),
        ("a tool name with a character a server drops", "server-reads"),
        ("a method with a NUL", "guarded-unproven"),
        ("a token under arguments with a character a server drops", "token-spent"),
    ),
    FoldsToolNamesLikeKeys: (("a look-alike name without its underscore", "lookalike-name"),),
    FoldsTheMethodLikeAKey: (("a method with an underscore", "guarded-unproven"),),
    KeepsTheFillersOfAKey: (
        ("the token key with a filler", "unclear-call"),
        ("a token under its key with a filler", "token-spent"),
    ),
    PassesNamesThatFoldToNothing: (("a guarded name without a letter", "lookalike-name"),),
    AnswersEveryRefusalWithAToolResult: (
        ("a look-alike method", "answer-shape"),
        ("a long method", "answer-shape"),
    ),
    AnswersEveryRefusalWithAnError: (
        ("a look-alike name", "answer-shape"),
        ("the guard fails", "answer-shape"),
        ("a token used twice", "answer-shape"),
    ),
}


NO_SEED_CATCHES = (PassesNamesThatFoldToNothing,)


# A check that a later one backs up on some of its lines and not on the others: these scenarios
# are caught only when both are off. `_check_message_keys` backs up a key at the top of a message
# that does not belong to its kind, and `_check_version` a value at the top that is not a dict
# or a list, such as a JSON string, since it has no `jsonrpc`.
TOGETHER: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("message", "version"): (("a call in a JSON string", "not-a-message"),),
    ("unsafe_keys", "message_keys"): (
        ("a call under __proto__ of an answer", "changes-objects"),
        ("a call under constructor.prototype of a notification", "changes-objects"),
        ("a call under << of an answer", "changes-objects"),
    ),
    ("fold_cap", "message_keys"): (("a long top-level key", "guarded-unproven"),),
    ("message", "message_keys"): (("an id and no more of a message", "not-a-message"),),
    ("plain", "message_keys"): (
        ("a top-level key with a character a server drops", "guarded-unproven"),
        ("a top-level key not known here", "guarded-unproven"),
    ),
}


def without(name: str) -> type[Guard]:
    """A guard with one check switched off, and the checks that back it up."""
    row = TABLE[name]
    methods = {"_check_" + other: passes for other in row.also_off}
    return type("GuardWithout_" + name, (Guard,), {**methods, "_check_" + name: row.off})


def rules(problems: list[str]) -> set[str]:
    return {problem.split(":")[0] for problem in problems}


def invariant_suite(factory: Callable[..., Guard], seeds: range = SEEDS) -> dict[str, list[str]]:
    """Run every scenario and the seeds against a guard; what is returned is what was wrong,
    by scenario name or by seed."""
    found: dict[str, list[str]] = {}
    for name in SCENARIOS:
        problems = scenario_problems(name, factory)
        if problems:
            found[name] = problems
    for seed, problems in run_seeds(seeds, factory).items():
        found[f"seed {seed}"] = problems
    return found


def test_the_table_lists_exactly_the_checks_of_the_guard():
    methods = {name.removeprefix("_check_") for name in dir(Guard) if name.startswith("_check_")}
    assert methods == set(TABLE)
    for name in methods:
        assert inspect.isfunction(inspect.getattr_static(Guard, "_check_" + name))


def test_every_check_is_called_by_the_guard():
    source = inspect.getsource(guard_module)
    for name in TABLE:
        assert source.count("self._check_" + name + "(") >= 1, name


def test_the_guard_itself_passes_the_whole_suite():
    assert invariant_suite(Guard) == {}


@pytest.mark.parametrize("name", TABLE)
def test_a_guard_without_this_check_is_caught_by_its_scenarios(name):
    mutant = without(name)
    for scenario, rule in TABLE[name].caught_by:
        assert scenario_problems(scenario, Guard) == []
        assert rule in rules(scenario_problems(scenario, mutant)), (name, scenario, rule)


@pytest.mark.parametrize("name", TABLE)
def test_a_guard_without_this_check_is_caught_by_the_seeds(name):
    mutant = without(name)
    caught: list[int] = []
    for seed in SEEDS:
        if seed_problems(seed, mutant):
            caught.append(seed)
        if len(caught) == 3:
            break
    assert len(caught) == 3, (name, caught)


@pytest.mark.parametrize("name", TABLE)
def test_a_guard_without_this_check_fails_the_whole_suite(name):
    found = invariant_suite(without(name), range(20))
    assert found, name
    assert {scenario for scenario, _ in TABLE[name].caught_by} <= set(found)


@pytest.mark.parametrize("mutant", WEAKENED, ids=lambda mutant: mutant.__name__)
def test_a_guard_that_checks_less_than_it_should_is_caught(mutant):
    for scenario, rule in WEAKENED[mutant]:
        assert scenario_problems(scenario, Guard) == []
        assert rule in rules(scenario_problems(scenario, mutant)), (scenario, rule)


# `PassesNamesThatFoldToNothing` needs a guarded name without a letter, which no seed makes.
@pytest.mark.parametrize(
    "mutant",
    [mutant for mutant in WEAKENED if mutant not in NO_SEED_CATCHES],
    ids=lambda mutant: mutant.__name__,
)
def test_a_guard_that_checks_less_than_it_should_is_caught_by_the_seeds(mutant):
    assert len(run_seeds(SEEDS, mutant)) >= 3


@pytest.mark.parametrize(
    "mutant",
    [
        *(FoldsNamesWhole, KeepsTheFillersOfAKey, LetsControlCharactersPass),
        *map(without, ("plain", "lookalike_name", "lookalike_method", "lookalike_token_key")),
    ],
    ids=lambda mutant: mutant.__name__,
)
def test_a_guard_that_checks_less_than_it_should_is_caught_by_the_disguised_names(mutant):
    caught = 0
    for seed in range(5000):
        caught += bool(disguise_problems(seed, mutant))
        if caught == 3:
            return
    raise AssertionError(caught)


@pytest.mark.parametrize(
    ("form", "mutant", "seed"),
    [
        (APART, FoldsNamesWhole, 1),
        (NOT_KNOWN, without("plain"), 0),
        (DROPPED, without("plain"), 0),
        (CUT, LetsControlCharactersPass, 0),
    ],
    ids=["a", "b", "c", "d"],
)
def test_each_form_by_itself_gets_a_guarded_name_past_a_guard_without_its_rule(form, mutant, seed):
    """With a fixed seed, which writes the same names every time."""
    assert disguise_problems(seed, Guard, (form,)) == []
    assert "server-reads" in rules(disguise_problems(seed, mutant, (form,)))


# The scenarios in which a correct guard forwards the guarded call: they show what must still
# work, and switching a check off changes nothing in them.
MUST_STILL_WORK = {
    "happy path",
    "a token in a line over the cap",
    "a token in a line no strict reader reads",
    "the keys of params in another order",
    "two guarded names that differ by a hyphen",
}


def test_every_scenario_but_those_that_must_still_work_catches_a_row():
    used = {scenario for row in TABLE.values() for scenario, _ in row.caught_by}
    used |= {scenario for pairs in TOGETHER.values() for scenario, _ in pairs}
    assert used == set(SCENARIOS) - MUST_STILL_WORK


def _without_these(names: tuple[str, ...]) -> type[Guard]:
    methods = {"_check_" + name: TABLE[name].off for name in names}
    return type("GuardWithout_" + "_and_".join(names), (Guard,), methods)


@pytest.mark.parametrize("names", TOGETHER, ids="+".join)
def test_a_scenario_a_check_shares_with_a_later_check_is_caught_with_both_off(names):
    first, later = names
    for scenario, rule in TOGETHER[names]:
        assert scenario_problems(scenario, Guard) == []
        assert rule in rules(scenario_problems(scenario, _without_these(names))), scenario
        assert rule not in rules(scenario_problems(scenario, _without_these((first,)))), scenario
        alone = rules(scenario_problems(scenario, _without_these((later,))))
        assert rule not in alone, scenario


def test_the_check_that_backs_up_the_ambiguous_line_check_drops_its_lines_by_another_cause():
    """`also_off` of `ambiguous_line` states this: with that check alone off, a line no strict
    reader reads, and a line over the cap, are still dropped, as `not_a_message`; with
    `_check_message` off too, as `jsonrpc_version`."""
    repeated = b'{"jsonrpc":"2.0","id":1,"id":2,"method":"tools/call","params":{}}\n'
    lines = ((repeated, 65536), (b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n', 10))
    for off, cause in (
        (("ambiguous_line",), "not_a_message"),
        (("ambiguous_line", "message"), "jsonrpc_version"),
    ):
        methods = {"_check_" + name: passes for name in off}
        made = type("GuardWithout_" + "_and_".join(off), (Guard,), methods)(
            GuardConfig(tools=frozenset({"delete_ticket"})), lambda: 1000.0
        )
        for data, cap in lines:
            decision = made.decide_line(data, cap)
            assert (decision.kind, decision.guard, decision.cause) == ("drop", "refused", cause)
        assert repr(made).endswith("dropped=2)")
    assert TABLE["ambiguous_line"].also_off == ("message", "version")


class _Text(str):
    """A str that is not exactly a str, as no parser makes it."""


_CALL_PARAMS = {"name": "delete_ticket", "arguments": {"ticket_id": 7}}
_CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": _CALL_PARAMS}
_UNGUARDED = dict(_CALL, params={"name": "get_tickets", "arguments": {}})


def _holding_itself() -> list:
    batch: list = [{"jsonrpc": "2.0", "method": "notifications/initialized"}]
    batch.append(batch)
    return batch


# With one check alone off, the lines `_check_message` refuses all the same, as `not_a_message`,
# `_check_version`, as `jsonrpc_version`, or `_check_message_keys`, as `extra_key`; and those of
# `_check_call_id` that name a guarded tool, `_check_readable_id`, as `call_id_range`, dropped
# since such an id is not written back.
BACKED_UP = [
    ("batch", [[_CALL]], "not_a_message"),
    ("batch", _holding_itself(), "not_a_message"),
    ("batch", [{"jsonrpc": "2.0", "method": "ping"}, object()], "not_a_message"),
    ("batch", [[object()]], "not_a_message"),
    ("batch", [dict(_CALL, method=_Text("tools/call"))], "not_a_message"),
    ("batch", [dict(_CALL, method=object())], "not_a_message"),
    (
        "batch",
        [{"jsonrpc": "2.0", "id": 1, "Method": "tools/call", "params": _CALL_PARAMS}],
        "not_a_message",
    ),
    ("batch", [dict(_CALL, method="ping", Method="tools/call")], "extra_key"),
    ("batch", [{"JSONRPC": "2.0", "id": 1, "method": "ping"}], "jsonrpc_version"),
    ("message", 5, "jsonrpc_version"),
    ("message", '{"jsonrpc":"2.0","id":1,"method":"tools/call"}', "jsonrpc_version"),
    ("message", [5], "jsonrpc_version"),
    ("message", [{"jsonrpc": "2.0", "method": "ping"}, 5], "jsonrpc_version"),
    ("message", [[{"jsonrpc": "2.0", "method": "ping"}]], "jsonrpc_version"),
    ("message", {"id": 1}, "jsonrpc_version"),
    ("message", {}, "jsonrpc_version"),
    ("message", {"id": 1, "method": ["tools/call"], "params": _CALL_PARAMS}, "jsonrpc_version"),
    ("lookalike_method", dict(_CALL, method=_Text("tools/call")), "not_a_message"),
    ("lookalike_method", dict(_CALL, method=object()), "not_a_message"),
    ("lookalike_message_key", {"jsonrpc": "2.0", "id": 1, "Method": "tools/call"}, "not_a_message"),
    ("lookalike_message_key", dict(_CALL, method="ping", Method="tools/call"), "extra_key"),
    (
        "lookalike_message_key",
        {"jsonrpc": "2.0", "id": 1, "result": {}, "Method": "tools/call"},
        "extra_key",
    ),
    ("lookalike_message_key", {**_CALL, "Params": _CALL_PARAMS}, "extra_key"),
    ("lookalike_message_key", {"JSONRPC": "2.0", "id": 1, "method": "ping"}, "jsonrpc_version"),
    (
        "unsafe_keys",
        {"jsonrpc": "2.0", "id": 11, "__proto__": {"method": "tools/call"}},
        "not_a_message",
    ),
    (
        "unsafe_keys",
        [{"jsonrpc": "2.0", "id": 11, "__proto__": {"method": "tools/call"}}],
        "not_a_message",
    ),
    ("unsafe_keys", {"jsonrpc": "2.0", "id": 1, "method": "ping", "__proto__": {}}, "extra_key"),
    ("unsafe_keys", {"jsonrpc": {"__proto__": {}}, "id": 1, "method": "ping"}, "jsonrpc_version"),
    ("fold_cap", {"jsonrpc": "2.0", "id": 1, "method": "ping", "k" * 300: 1}, "extra_key"),
    ("plain", {"jsonrpc": "2.0", "id": 1, "method": "ping", "x\u00e9": 1}, "extra_key"),
    ("call_id", {key: item for key, item in _CALL.items() if key != "id"}, "call_id_range"),
    ("call_id", dict(_CALL, id=None), "call_id_range"),
    ("call_id", dict(_CALL, id=True), "call_id_range"),
    (
        "call_id",
        dict(_CALL, id=1.5, params={**_CALL_PARAMS, "arguments": {"confirm_token": "t"}}),
        "call_id_range",
    ),
]

# With one check alone off, these lines pass `_check_message`, `_check_version` and
# `_check_message_keys`, and a call of a tool that is not guarded every later check: only that
# check stops them.
NOT_BACKED_UP = [
    ("batch", [_CALL]),
    ("batch", [dict(_CALL, method="Tools/Call")]),
    ("lookalike_method", dict(_CALL, method="Tools/Call")),
    ("lookalike_method", dict(_CALL, method="tools_call")),
    ("unsafe_keys", {"jsonrpc": "2.0", "id": 11, "method": "ping", "params": {"__proto__": {}}}),
    ("fold_cap", {"jsonrpc": "2.0", "id": 1, "method": "k" * 300}),
    ("plain", {"jsonrpc": "2.0", "id": 1, "method": "p\u00efng"}),
    ("message", []),
    ("message", {"jsonrpc": "2.0", "id": 1}),
    ("message", [{"jsonrpc": "2.0", "id": 1}]),
    ("message", {"jsonrpc": "2.0", "id": 1, "method": ["tools/call"], "params": _CALL_PARAMS}),
    ("version", {"jsonrpc": "1.0", "id": 1, "method": "ping"}),
    ("version", {**_CALL, "jsonrpc": 2}),
    ("call_id", {key: item for key, item in _UNGUARDED.items() if key != "id"}),
    ("call_id", dict(_UNGUARDED, id=None)),
    ("call_id", dict(_UNGUARDED, id=1.0)),
    ("call_id", dict(_UNGUARDED, id=[1])),
]


def _alone_off(name: str) -> Guard:
    alone = type(f"GuardWithout_{name}_alone", (Guard,), {"_check_" + name: passes})
    return alone(GuardConfig(tools=frozenset({"delete_ticket"})), lambda: 1000.0)


def _guard() -> Guard:
    return Guard(GuardConfig(tools=frozenset({"delete_ticket"})), lambda: 1000.0)


@pytest.mark.parametrize(("name", "message", "cause"), BACKED_UP)
def test_these_lines_of_a_check_that_is_off_are_refused_by_a_later_check(name, message, cause):
    assert _guard().decide(message).cause not in (None, cause)
    decision = _alone_off(name).decide(message)
    assert (decision.guard, decision.cause) == ("refused", cause)
    if cause == "call_id_range":
        assert decision.kind == "drop"


@pytest.mark.parametrize(("name", "message"), NOT_BACKED_UP)
def test_these_lines_of_a_check_that_is_off_are_refused_by_no_later_check(name, message):
    assert _guard().decide(message).guard in ("refused", "held")
    decision = _alone_off(name).decide(message)
    assert decision.cause not in ("not_a_message", "jsonrpc_version", "extra_key")
    assert decision.guard in (None, "held")


def test_only_a_check_backed_up_on_every_line_names_its_backup():
    """`lookalike_message_key` is backed up on every line: a dict with a look-alike of a key at
    its top is no message, or has a key beside the six. The others only on some lines; each of
    their scenarios is caught with the check alone off, or is in `TOGETHER`."""
    assert TABLE["lookalike_message_key"].also_off == ("message_keys",)
    for name in {name for name, _, _ in BACKED_UP} - {"lookalike_message_key"}:
        assert TABLE[name].also_off == (), name


def test_the_decision_says_which_checks_the_later_checks_back_up():
    text = " ".join((guard_module.__doc__ or "").split())
    start = text.index("The decision is a relay")
    paragraph = text[start : text.index(" 0. ", start)]
    for name in (
        "message",
        "version",
        "message_keys",
        "ambiguous_line",
        "batch",
        "lookalike_method",
        "lookalike_message_key",
        "unsafe_keys",
        "fold_cap",
        "plain",
        "call_id",
        "readable_id",
    ):
        assert f"`_check_{name}`" in paragraph, name
    assert "`Tools/Call`" in paragraph


def test_a_mutant_changes_one_method_and_nothing_else():
    for name in TABLE:
        mutant = without(name)
        own = {key for key in vars(mutant) if not (key.startswith("__") and key.endswith("__"))}
        assert own == {"_check_" + check for check in (name, *TABLE[name].also_off)}
        assert set(TABLE[name].also_off) <= set(TABLE) - {name}
        assert mutant.__bases__ == (Guard,)


def test_the_checker_is_given_no_guard():
    """The checker reads the setup and the steps; neither holds a guard or a decision."""
    assert list(inspect.signature(check).parameters) == ["setup", "steps"]
    session = SCENARIOS["happy path"].run(Guard)
    for step in session.steps:
        assert {field.name for field in dataclasses.fields(step)} == {
            "line",
            "at",
            "upstream",
            "answer",
            "raised",
            "taken",
            "handmade",
        }


def test_the_package_has_no_switch_that_turns_a_check_off():
    """No flag, option, parameter or module-level toggle: a check is off only in a subclass."""
    assert list(inspect.signature(Guard.__init__).parameters) == [
        "self",
        "config",
        "clock",
        "new_token",
    ]
    assert list(inspect.signature(Guard.decide).parameters) == ["self", "message"]
    assert list(inspect.signature(Guard.decide_line).parameters) == ["self", "line", "max_line"]
    assert [field.name for field in dataclasses.fields(GuardConfig)] == [
        "tools",
        "expires_s",
        "max_calls",
        "token_param",
        "proposals",
        "idempotency",
    ]
    for name in TABLE:
        method = inspect.getattr_static(Guard, "_check_" + name)
        for parameter in inspect.signature(method).parameters.values():
            assert parameter.default is inspect.Parameter.empty, name
            assert parameter.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD, name
    toggles = [name for name, value in vars(guard_module).items() if type(value) is bool]
    assert toggles == []
    made = Guard(GuardConfig(tools=frozenset({"delete_ticket"})), lambda: 0.0)
    assert [name for name, value in vars(made).items() if type(value) is bool] == []


# The one definition of a character that cannot be shown, and whoever asks it

UNSEEN_PROBES = ("\u200b", "\u3164", "\ufe0f", "\u2800", "\U00013441", "\U0001d159")


def unseen_problems(directory: Path) -> set[str]:
    """What lets a character through that a person cannot be shown, by who should have
    stopped it. Empty when all of them agree."""
    found: set[str] = set()

    def refusal(text: str) -> str | None:
        (directory / "config.toml").write_text(text, encoding="utf-8")
        try:
            load_config(directory)
        except ConfigError as error:
            return error.key
        return None

    for char in UNSEEN_PROBES:
        name = "delete_ticket" + char
        if char in proposal(GuardConfig(tools=frozenset()), name, {name: name}, beside={name: 1}):
            found.add("proposal")
        if refusal(f'[guard]\ntools = ["{name}"]\n') != "tools_entry":
            found.add("tool name")
        idempotency = f'[guard]\ntools = ["a"]\n[guard.idempotency]\na = "{name}"\n'
        if refusal(idempotency) != "idempotency_name":
            found.add("idempotency name")
        keep = f'[guard]\n[record]\nkeep = ["*:args.confirm_token{char}"]\n'
        if refusal(keep) != "keep_token_param":
            found.add("keep entry")
        for given in (
            {"tools": frozenset({name})},
            {"tools": frozenset(), "idempotency": {"a": name}},
        ):
            try:
                GuardConfig(**given)
            except ValueError:
                continue
            found.add("constructor")
        made = Guard(GuardConfig(tools=frozenset({"delete_ticket"})), lambda: 0.0)
        params = {"name": "get_tickets", "arguments": {"confirm_token" + char: 1}}
        called = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        if made.decide(called).cause != "lookalike":
            found.add("argument name")
        if not names_token_param(GuardConfig(tools=frozenset()), "confirm_token" + char):
            found.add("property of a tool")
    return found


def by_category_alone(char: str) -> bool:
    return unicodedata.category(char)[0] == "C" or unicodedata.category(char) in ("Zl", "Zp")


EVERYONE = {
    "proposal",
    "tool name",
    "idempotency name",
    "keep entry",
    "constructor",
    "argument name",
    "property of a tool",
}
COMPARED = {"argument name", "property of a tool"}
# What is switched off: the module, the name in it, what stands there instead; and who then lets
# a character through.
UNSEEN_TABLE: dict[str, tuple[list[tuple[object, str, object]], set[str]]] = {
    "the shared check": (
        [
            (module, "cannot_be_shown", lambda char: False)
            for module in (guard_module, config_module)
        ],
        EVERYONE,
    ),
    "the shared check, by category alone": (
        [
            (module, "cannot_be_shown", by_category_alone)
            for module in (guard_module, config_module)
        ],
        EVERYONE,
    ),
    "the shared list": ([(guard_module, "_UNSEEN", frozenset())], EVERYONE),
    "the guard as its caller": (
        [(guard_module, "cannot_be_shown", lambda char: False)],
        {"proposal", "constructor", "keep entry"} | COMPARED,
    ),
    "the proposal as its caller": (
        [(guard_module, "_clean", lambda text, keep="": text)],
        {"proposal"},
    ),
    "the loader as its caller": (
        [(config_module, "cannot_be_shown", lambda char: False)],
        {"tool name", "idempotency name"},
    ),
    "the one fold, in the guard": (
        [(guard_module, "fold_shown", fold)],
        {"keep entry"} | COMPARED,
    ),
    "the one comparison, in the loader": (
        [(config_module, "looks_like", lambda text, name: fold(text) == fold(name))],
        {"keep entry"},
    ),
    "the one comparison, in the guard": (
        [(guard_module, "looks_like", lambda text, name: fold(text) == fold(name))],
        {"property of a tool"},
    ),
    "the loader's names": (
        [(config_module, "_unseen", lambda text: False)],
        {"tool name", "idempotency name"},
    ),
}


def test_no_caller_lets_a_character_through_that_cannot_be_shown(tmp_path):
    assert unseen_problems(tmp_path) == set()


@pytest.fixture
def no_folds_remembered():
    """The guard remembers the fold of a character, which is another one with a check off."""
    guard_module._letters.cache_clear()
    yield
    guard_module._letters.cache_clear()


@pytest.mark.usefixtures("no_folds_remembered")
@pytest.mark.parametrize("name", UNSEEN_TABLE)
def test_the_shared_check_and_each_of_its_callers_switched_off_is_caught(
    name, tmp_path, monkeypatch
):
    changes, expected = UNSEEN_TABLE[name]
    for module, attribute, instead in changes:
        monkeypatch.setattr(module, attribute, instead)
    assert unseen_problems(tmp_path) == expected
