"""`Guard.tool_list_answer`: what a `tools/list` answer becomes while tools are guarded."""

import copy
import json

import pytest
from test_guard import (
    MARK,
    DictSub,
    ListSub,
    StrSub,
    Tokens,
    Unhashable,
    Unreadable,
    assert_refused,
    call,
    make,
)

import vetlayer.guard as guard_module
from vetlayer.guard import GUARDED_TOOL_SENTENCE, TOKEN_PARAM_SENTENCE, Guard, serialize
from vetlayer.record import AMBIGUOUS, BLANK

A = "The confirmation token from the proposal for this call. Leave it out on the first call."
B = (
    "VetLayer guards this tool: a call without a confirmation token does nothing and returns a "
    "proposal to show the user and a token; calling again with the same arguments and that "
    "token runs it."
)
TOKEN_PROPERTY = {"type": "string", "description": A}

# The keys of a top-level schema beside which an added property may be invalid or mean nothing.
UNSAFE_KEYS = (
    "oneOf",
    "anyOf",
    "allOf",
    "not",
    "$ref",
    "if",
    "then",
    "else",
    "patternProperties",
    "propertyNames",
    "maxProperties",
    "unevaluatedProperties",
    "dependentSchemas",
    "const",
    "enum",
    "$dynamicRef",
    "$recursiveRef",
    "extends",
    "disallow",
)


def schema(**properties: object) -> dict:
    return {"type": "object", "properties": dict(properties)}


def tool(name: object, input_schema: object = None, **more: object) -> dict:
    entry: dict = {"name": name}
    entry.update(more)
    if input_schema is not None:
        entry["inputSchema"] = input_schema
    return entry


def answer(tools: object, request_id: object = 1, **result: object) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools, **result}}


def counts(made: Guard) -> tuple[int, int, int]:
    return made.lists_extended, made.tools_left, made.lists_unreadable


DELETE = tool(
    "delete_ticket",
    {"type": "object", "properties": {"ticket_id": {"type": "integer"}}, "required": ["ticket_id"]},
    description="Delete ticket.",
)
READ = tool("get_tickets", schema(status={"type": "string"}), description="Get tickets.")


# The sentences


def test_the_two_sentences_are_fixed():
    assert TOKEN_PARAM_SENTENCE == A
    assert GUARDED_TOOL_SENTENCE == B
    for sentence in (A, B):
        assert "please" not in sentence.lower()
        assert sentence.endswith(".")
        assert sentence.isascii()


def test_the_guard_still_has_no_switch_and_shows_only_counts():
    made = make()
    made.tool_list_answer(answer([copy.deepcopy(DELETE)]))
    assert repr(made) == "Guard(outstanding=0, spent=0, forwarded_calls=0, dropped=0)"
    assert [name for name, value in vars(made).items() if type(value) is bool] == []


# An answer that cannot be read


@pytest.mark.parametrize(
    "message",
    [
        None,
        7,
        "tools",
        [],
        [answer([DELETE])],
        AMBIGUOUS,
        BLANK,
        {},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "delete_ticket"}},
        {"jsonrpc": "2.0", "id": 1, "result": None},
        {"jsonrpc": "2.0", "id": 1, "result": [DELETE]},
        {"jsonrpc": "2.0", "id": 1, "result": {}},
        {"jsonrpc": "2.0", "id": 1, "result": {"Tools": [DELETE]}},
        {"jsonrpc": "2.0", "id": 1, "result": {"tools": None}},
        {"jsonrpc": "2.0", "id": 1, "result": {"tools": {"delete_ticket": DELETE}}},
        {"jsonrpc": "2.0", "id": 1, "result": {"tools": "delete_ticket"}},
        DictSub(answer([DELETE])),
        {"jsonrpc": "2.0", "id": 1, "result": DictSub(tools=[DELETE])},
        {"jsonrpc": "2.0", "id": 1, "result": {"tools": ListSub([DELETE])}},
    ],
)
def test_an_answer_that_cannot_be_read_is_left_and_counted(message):
    made = make()
    assert made.tool_list_answer(message) is None
    assert counts(made) == (0, 0, 1)
    assert made.decide(call("delete_ticket", {"ticket_id": 7})).guard == "held"


@pytest.mark.parametrize(
    "tools",
    [
        [Unreadable()],
        [{Unreadable(): 1, "name": "delete_ticket"}],
        [tool("delete_ticket", {"type": Unreadable(), "properties": {}})],
        [tool("delete_ticket", {"type": "object", "properties": {Unreadable(): {}}})],
        [tool("delete_ticket", schema(ticket_id=float("nan")))],
        [tool("delete_ticket", schema(ticket_id=Unreadable()))],
        [tool(Unhashable())],
    ],
)
def test_it_never_raises_and_shows_nothing_of_what_it_could_not_read(tools):
    made = make()
    result = made.tool_list_answer(answer(tools))
    assert result is None
    assert made.lists_extended == 0
    assert MARK not in repr(made)


def test_an_answer_the_guard_fails_on_is_left_and_counted(monkeypatch):
    def boom(message):
        raise RuntimeError(MARK)

    monkeypatch.setattr(guard_module, "serialize", boom)
    made = make()
    assert made.tool_list_answer(answer([copy.deepcopy(DELETE)])) is None
    assert counts(made) == (0, 0, 1)


# Entries that are not touched


def test_an_answer_without_a_guarded_tool_changes_nothing_and_counts_nothing():
    made = make()
    assert made.tool_list_answer(answer([READ, tool("get_customers", schema())])) is None
    assert made.tool_list_answer(answer([])) is None
    assert counts(made) == (0, 0, 0)


@pytest.mark.parametrize(
    "entry",
    [
        None,
        "delete_ticket",
        ["delete_ticket"],
        7,
        {},
        {"inputSchema": schema()},
        tool(None, schema()),
        tool(7, schema()),
        tool(["delete_ticket"], schema()),
        tool(StrSub("delete_ticket"), schema()),
        DictSub(tool("delete_ticket", schema())),
        tool("Delete_Ticket", schema()),
        tool("delete-ticket", schema()),
        tool("delete_ticket ", schema()),
        tool("DELETE_TICKET", schema(confirm_token={"type": "string"})),
    ],
)
def test_an_entry_that_is_not_a_guarded_tool_by_its_exact_name_is_not_touched(entry):
    made = make()
    assert made.tool_list_answer(answer([entry, READ])) is None
    assert counts(made) == (0, 0, 0)


def test_a_lookalike_entry_with_the_token_parameter_marks_nothing():
    made = make()
    taken = tool("Delete_Ticket", schema(confirm_token={"type": "string"}))
    assert made.tool_list_answer(answer([taken])) is None
    assert made.decide(call("delete_ticket", {"ticket_id": 7})).guard == "held"


# Entries that are left: the schema is not extended, the tool is still held

LEFT = {
    **{
        f"the key {key}": tool(
            "delete_ticket", {"type": "object", "properties": {}, key: {"type": "object"}}
        )
        for key in UNSAFE_KEYS
    },
    "oneOf as a list": tool(
        "delete_ticket", {"type": "object", "properties": {}, "oneOf": [{"required": ["a"]}]}
    ),
    "not as false": tool("delete_ticket", {"type": "object", "properties": {}, "not": False}),
    "maxProperties as a number": tool(
        "delete_ticket", {"type": "object", "properties": {}, "maxProperties": 1}
    ),
    "no type": tool("delete_ticket", {"properties": {}}),
    "type array": tool("delete_ticket", {"type": "array", "properties": {}}),
    "type in a list": tool("delete_ticket", {"type": ["object"], "properties": {}}),
    "type Object": tool("delete_ticket", {"type": "Object", "properties": {}}),
    "type null": tool("delete_ticket", {"type": None, "properties": {}}),
    "type of a subclass": tool("delete_ticket", {"type": StrSub("object"), "properties": {}}),
    "properties null": tool("delete_ticket", {"type": "object", "properties": None}),
    "properties a list": tool("delete_ticket", {"type": "object", "properties": []}),
    "properties a string": tool("delete_ticket", {"type": "object", "properties": "ticket_id"}),
    "properties false": tool("delete_ticket", {"type": "object", "properties": False}),
    "properties true": tool("delete_ticket", {"type": "object", "properties": True}),
    "properties of a subclass": tool(
        "delete_ticket", {"type": "object", "properties": DictSub(ticket_id={})}
    ),
    "no inputSchema": tool("delete_ticket"),
    "inputSchema null": {"name": "delete_ticket", "inputSchema": None},
    "inputSchema true": tool("delete_ticket", True),
    "inputSchema a list": tool("delete_ticket", [schema()]),
    "inputSchema a string": tool("delete_ticket", "object"),
    "inputSchema of a subclass": tool("delete_ticket", DictSub(schema())),
    "a look-alike of inputSchema": {"name": "delete_ticket", "input_schema": schema()},
    "description null": tool("delete_ticket", schema(), description=None),
    "description a number": tool("delete_ticket", schema(), description=7),
    "description a list": tool("delete_ticket", schema(), description=["Delete ticket."]),
    "description of a subclass": tool("delete_ticket", schema(), description=StrSub("Delete.")),
}


def bare(**more: object) -> dict:
    """The entry of a guarded tool whose object schema has no `properties`."""
    return tool("delete_ticket", {"type": "object", **more}, description="Delete ticket.")


# A schema without `properties` that is not extended because another part of the rule stops it.
# Those that are not extended because they name the token parameter, or may, are in `NAMING`.
LEFT |= {
    **{
        f"no properties and the key {key}": bare(**{key: {"type": "object"}}) for key in UNSAFE_KEYS
    },
    "no properties and no type": tool("delete_ticket", {}),
    "no properties and a type in a list": bare(type=["object", "null"]),
    "no properties and type string": bare(type="string"),
    "no properties and description null": bare() | {"description": None},
}


def declared(**more: object) -> dict:
    """The entry of a guarded tool whose object schema declares a parameter in `properties`."""
    schema = {"type": "object", "properties": {"ticket_id": {}}, **more}
    return tool("delete_ticket", schema, description="Delete ticket.")


# The keys beside `properties`, or in place of them, that name the token parameter, or may: the
# server then takes an argument of that name that its schema does not declare.
NAMING = {
    "required has the token parameter": {"required": ["ticket_id", "confirm_token"]},
    "required has the token parameter first": {"required": ["confirm_token", "ticket_id"]},
    "required has the token parameter in the middle": {
        "required": ["ticket_id", "confirm_token", "why"]
    },
    "required has a look-alike of it": {"required": ["Confirm_Token"]},
    "required is no list": {"required": "ticket_id"},
    "required null": {"required": None},
    "required true": {"required": True},
    "required of a subclass": {"required": ListSub()},
    "required has a number": {"required": ["ticket_id", 7]},
    "required has a str of a subclass": {"required": [StrSub("ticket_id")]},
    **{
        f"{key} {what}": {key: value}
        for key in ("dependentRequired", "dependencies")
        for what, value in {
            "has the token parameter as a key": {"confirm_token": ["ticket_id"]},
            "has the token parameter as the first key": {"confirm_token": [], "ticket_id": []},
            "has the token parameter as the last key": {"ticket_id": [], "confirm_token": []},
            "has a look-alike of it as a key": {"Confirm_Token": []},
            "has the token parameter as a name": {"ticket_id": ["why", "confirm_token"]},
            "has the token parameter as the first name": {"ticket_id": ["confirm_token", "why"]},
            "has the token parameter in a value that is not the last": {
                "ticket_id": ["confirm_token"],
                "why": [],
            },
            "has a look-alike of it as a name": {"a": [], "ticket_id": ["CONFIRM_TOKEN"]},
            "is no object": ["ticket_id"],
            "null": None,
            "has a value that is no list": {"ticket_id": "why"},
            "has a name that is no str": {"ticket_id": [7]},
            "has a schema": {"ticket_id": {"required": ["confirm_token"]}},
            "has the schema true": {"ticket_id": True},
        }.items()
    },
    # One place names it, and the places beside it are clean.
    **{
        f"only {key} has the token parameter": {
            "required": ["ticket_id"],
            "dependentRequired": {"ticket_id": ["why"]},
            "dependencies": {"ticket_id": ["why"]},
            key: value,
        }
        for key, value in {
            "required": ["ticket_id", "confirm_token"],
            "dependentRequired": {"confirm_token": ["ticket_id"]},
            "dependencies": {"confirm_token": ["ticket_id"]},
        }.items()
    },
}
LEFT |= {name: bare(**more) for name, more in NAMING.items()}
LEFT |= {f"properties, and {name}": declared(**more) for name, more in NAMING.items()}


@pytest.mark.parametrize("shape", LEFT)
def test_an_entry_whose_schema_cannot_be_extended_safely_is_left_and_counted(shape):
    made = make()
    entry = LEFT[shape]
    before = copy.deepcopy(entry)
    assert made.tool_list_answer(answer([READ, entry])) is None
    assert entry == before
    assert counts(made) == (0, 1, 0)
    assert made.decide(call("delete_ticket", {"ticket_id": 7})).guard == "held"


def test_every_key_of_the_rule_has_its_left_shape():
    assert {f"the key {key}" for key in UNSAFE_KEYS} <= set(LEFT)
    assert len(UNSAFE_KEYS) == 19


def test_an_unsafe_key_below_the_top_level_is_not_looked_at():
    made = make()
    nested = schema(
        ticket={"oneOf": [{"type": "integer"}, {"type": "string"}], "not": {}},
        kind={"enum": [1]},
        size={"const": 1},
        part={"$dynamicRef": "#part", "$recursiveRef": "#", "extends": {"type": "string"}},
        note={"disallow": "integer"},
    )
    result = made.tool_list_answer(answer([tool("delete_ticket", nested)]))
    assert result is not None
    assert counts(made) == (1, 0, 0)


# Entries whose own parameter is the token parameter or looks like it

TAKEN_KEYS = [
    "confirm_token",
    "Confirm_Token",
    "CONFIRM_TOKEN",
    "confirm_-token",
    " confirm_token",
    "confirm_token\u200b",
    "confirm_ token.",
    "ｃｏｎｆｉｒｍ_ｔｏｋｅｎ",
]


@pytest.mark.parametrize("key", TAKEN_KEYS)
def test_a_tool_with_a_parameter_named_like_the_token_parameter_is_marked_left_and_counted(key):
    made = make()
    entry = tool(
        "delete_ticket", schema(ticket_id={"type": "integer"}, **{key: {"type": "string"}})
    )
    before = copy.deepcopy(entry)
    assert made.tool_list_answer(answer([entry, READ])) is None
    assert entry == before
    assert counts(made) == (0, 1, 0)
    assert_refused(made.decide(call("delete_ticket", {"ticket_id": 7})), "token_param_taken")
    assert made.decide(call("post_tickets", {})).guard == "held"


@pytest.mark.parametrize("key", ["confirm-token", "confirm token", "confirmtoken", "token"])
def test_a_parameter_that_does_not_fold_to_the_token_parameter_does_not_take_it(key):
    made = make()
    entry = tool("delete_ticket", schema(**{key: {"type": "string"}}))
    result = made.tool_list_answer(answer([entry]))
    assert list(result["result"]["tools"][0]["inputSchema"]["properties"]) == [key, "confirm_token"]
    assert counts(made) == (1, 0, 0)
    assert made.decide(call("delete_ticket", {"ticket_id": 7})).guard == "held"


@pytest.mark.parametrize("key", [*UNSAFE_KEYS, "description"])
def test_a_taken_parameter_is_found_also_in_a_schema_that_is_left_for_another_reason(key):
    made = make()
    entry = tool("delete_ticket", schema(confirm_token={"type": "string"}))
    if key == "description":
        entry["description"] = None
    else:
        entry["inputSchema"][key] = {"type": "object"}
    assert made.tool_list_answer(answer([entry])) is None
    assert counts(made) == (0, 1, 0)
    assert_refused(made.decide(call("delete_ticket", {"ticket_id": 7})), "token_param_taken")


def test_a_taken_parameter_is_found_whatever_the_type_of_the_schema_says():
    made = make()
    entry = tool("delete_ticket", {"type": "array", "properties": {"Confirm_Token": {}}})
    assert made.tool_list_answer(answer([entry])) is None
    assert counts(made) == (0, 1, 0)
    assert_refused(made.decide(call("delete_ticket", {"ticket_id": 7})), "token_param_taken")


def test_the_configured_token_parameter_is_the_one_that_is_looked_for():
    made = make(token_param="vl_token")
    taken = tool("delete_ticket", schema(VL_Token={"type": "string"}))
    free = tool("post_tickets", schema(confirm_token={"type": "string"}))
    result = made.tool_list_answer(answer([taken, free]))
    assert result is not None
    assert result["result"]["tools"][0] is taken
    assert list(result["result"]["tools"][1]["inputSchema"]["properties"]) == [
        "confirm_token",
        "vl_token",
    ]
    assert counts(made) == (1, 1, 0)
    assert_refused(made.decide(call("delete_ticket", {})), "token_param_taken")
    assert made.decide(call("post_tickets", {})).guard == "held"


# The extended entry


def test_a_guarded_tool_gets_the_token_parameter_and_the_sentence_and_nothing_else_changes():
    made = make()
    message = {
        "id": "list-1",
        "result": {
            "_meta": {"a": 1},
            "tools": [
                copy.deepcopy(READ),
                {
                    "title": "Delete",
                    "inputSchema": {
                        "required": ["ticket_id"],
                        "properties": {"ticket_id": {"type": "integer"}, "why": {}},
                        "additionalProperties": False,
                        "type": "object",
                    },
                    "description": "Delete ticket.",
                    "annotations": {"destructiveHint": True},
                    "name": "delete_ticket",
                    "outputSchema": {"type": "object", "properties": {"deleted": {}}},
                },
                tool("get_customers", schema()),
            ],
            "nextCursor": "page-2",
        },
        "jsonrpc": "2.0",
    }
    before = copy.deepcopy(message)
    result = made.tool_list_answer(message)
    assert message == before
    expected = copy.deepcopy(before)
    entry = expected["result"]["tools"][1]
    entry["inputSchema"]["properties"]["confirm_token"] = TOKEN_PROPERTY
    entry["description"] = "Delete ticket. " + B
    assert result == expected
    assert counts(made) == (1, 0, 0)
    # The order of every key is the server's, and the token parameter comes last.
    assert list(result) == ["id", "result", "jsonrpc"]
    assert list(result["result"]) == ["_meta", "tools", "nextCursor"]
    changed = result["result"]["tools"][1]
    assert list(changed) == [
        "title",
        "inputSchema",
        "description",
        "annotations",
        "name",
        "outputSchema",
    ]
    assert list(changed["inputSchema"]) == [
        "required",
        "properties",
        "additionalProperties",
        "type",
    ]
    assert list(changed["inputSchema"]["properties"]) == ["ticket_id", "why", "confirm_token"]
    assert changed["inputSchema"]["required"] == ["ticket_id"]
    # What changed is made of new dicts and a new list; what did not is the server's own.
    assert result is not message
    assert result["result"] is not message["result"]
    assert result["result"]["tools"] is not message["result"]["tools"]
    assert changed is not message["result"]["tools"][1]
    assert changed["inputSchema"] is not message["result"]["tools"][1]["inputSchema"]
    assert result["result"]["tools"][0] is message["result"]["tools"][0]
    assert result["result"]["tools"][2] is message["result"]["tools"][2]
    assert changed["annotations"] is message["result"]["tools"][1]["annotations"]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ({}, B),
        ({"description": ""}, B),
        ({"description": "Delete ticket."}, "Delete ticket. " + B),
        ({"description": " "}, "  " + B),
        ({"description": "No full stop"}, "No full stop " + B),
        ({"description": "caf\u00e9\n"}, "caf\u00e9\n " + B),
    ],
)
def test_the_sentence_follows_the_description_after_one_space_or_stands_alone(given, expected):
    made = make()
    entry = {"name": "delete_ticket", **given, "inputSchema": schema()}
    result = made.tool_list_answer(answer([entry]))
    changed = result["result"]["tools"][0]
    assert changed["description"] == expected
    if given:
        assert list(changed) == ["name", "description", "inputSchema"]
    else:
        assert list(changed) == ["name", "inputSchema", "description"]


@pytest.mark.parametrize(
    "more",
    [
        {},
        {"additionalProperties": False},
        {"required": []},
        {"title": "Delete", "required": ["ticket_id", "token"], "$defs": {"a": {"oneOf": []}}},
        {"dependentRequired": {"ticket_id": ["why"]}, "dependencies": {"why": ["ticket_id"]}},
        {"dependentRequired": {}, "dependencies": {}, "x-note": "confirm_token"},
    ],
)
def test_a_schema_without_properties_gets_them_last_with_the_token_parameter_alone(more):
    made = make()
    message = answer([READ, bare(**more) | {"description": "Delete ticket."}])
    before = copy.deepcopy(message)
    result = made.tool_list_answer(message)
    assert message == before
    assert counts(made) == (1, 0, 0)
    changed = result["result"]["tools"][1]
    assert changed["description"] == "Delete ticket. " + B
    assert list(changed["inputSchema"].items()) == [
        ("type", "object"),
        *more.items(),
        ("properties", {"confirm_token": TOKEN_PROPERTY}),
    ]
    assert made.decide(call("delete_ticket", {})).guard == "held"


@pytest.mark.parametrize(
    "more",
    [
        {"required": []},
        {"required": ["ticket_id"]},
        {"required": ["ticket_id", "token", "why"]},
        {"title": "Delete", "$defs": {"a": {"oneOf": []}}, "additionalProperties": False},
        {"dependentRequired": {"ticket_id": ["why"]}, "dependencies": {"why": ["ticket_id"]}},
        {"dependentRequired": {}, "dependencies": {}, "x-note": "confirm_token"},
    ],
)
def test_a_schema_whose_other_keys_name_no_token_parameter_is_extended_in_its_own_order(more):
    made = make()
    message = answer([READ, declared(**more)])
    before = copy.deepcopy(message)
    result = made.tool_list_answer(message)
    assert message == before
    assert counts(made) == (1, 0, 0)
    changed = result["result"]["tools"][1]
    assert list(changed["inputSchema"].items()) == [
        ("type", "object"),
        ("properties", {"ticket_id": {}, "confirm_token": TOKEN_PROPERTY}),
        *more.items(),
    ]


@pytest.mark.parametrize(
    "more",
    [
        {"required": ["confirm_token"]},
        {"dependentRequired": {"confirm_token": ["ticket_id"]}},
        {"dependencies": {"ticket_id": ["Confirm_Token"]}},
        {"required": None},
    ],
)
def test_a_tool_whose_properties_hold_the_token_parameter_is_marked_whatever_names_it_too(more):
    made = make()
    entry = tool("delete_ticket", schema(ticket_id={}, confirm_token={"type": "string"}))
    entry["inputSchema"] |= more
    assert made.tool_list_answer(answer([entry])) is None
    assert counts(made) == (0, 1, 0)
    assert_refused(made.decide(call("delete_ticket", {"ticket_id": 7})), "token_param_taken")


def test_a_name_beside_properties_does_not_mark_the_tool_taken():
    made = make()
    assert made.tool_list_answer(answer([declared(required=["Confirm_Token"])])) is None
    assert made.decide(call("delete_ticket", {"ticket_id": 7})).guard == "held"


@pytest.mark.parametrize("kind", [bare, declared])
def test_the_configured_token_parameter_is_the_one_looked_for_in_the_other_keys(kind):
    made = make(token_param="vl_token")
    left, given = kind(required=["VL_Token"]), kind(required=["confirm_token"])
    result = made.tool_list_answer(answer([left, given]))
    tools = result["result"]["tools"]
    assert tools[0] is left
    assert list(tools[1]["inputSchema"]["properties"])[-1] == "vl_token"
    assert counts(made) == (1, 1, 0)


def test_required_is_never_touched_and_is_not_added():
    made = make()
    result = made.tool_list_answer(answer([tool("delete_ticket", schema())]))
    changed = result["result"]["tools"][0]["inputSchema"]
    assert changed == {"type": "object", "properties": {"confirm_token": TOKEN_PROPERTY}}


def test_every_guarded_tool_of_one_answer_is_looked_at_by_itself():
    made = make()
    tools = [
        copy.deepcopy(DELETE),
        tool("post_tickets", {"type": "object", "properties": {}, "anyOf": [{}]}),
        tool("put_ticket_by_id", schema(Confirm_Token={})),
        copy.deepcopy(READ),
        copy.deepcopy(DELETE),
    ]
    result = made.tool_list_answer(answer(tools))
    got = result["result"]["tools"]
    assert [entry is given for entry, given in zip(got, tools, strict=True)] == [
        False,
        True,
        True,
        True,
        False,
    ]
    assert "confirm_token" in got[0]["inputSchema"]["properties"]
    assert "confirm_token" in got[4]["inputSchema"]["properties"]
    assert counts(made) == (1, 2, 0)
    assert made.decide(call("delete_ticket", {})).guard == "held"
    assert made.decide(call("post_tickets", {})).guard == "held"
    assert_refused(made.decide(call("put_ticket_by_id", {})), "token_param_taken")


def test_the_counts_add_up_over_the_answers_of_a_session():
    made = make()
    for _ in range(3):
        assert made.tool_list_answer(answer([copy.deepcopy(DELETE)])) is not None
    made.tool_list_answer(answer([tool("post_tickets")]))
    made.tool_list_answer({"jsonrpc": "2.0", "id": 4, "error": {"code": 1, "message": "x"}})
    made.tool_list_answer(answer([READ]))
    assert counts(made) == (3, 1, 1)


def test_an_extended_answer_is_one_that_serialize_writes():
    made = make()
    entry = tool("delete_ticket", schema(note={"default": "caf\u00e9", "maximum": 1.10}))
    result = made.tool_list_answer(answer([entry]))
    line = serialize(result)
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    assert json.loads(line) == result
    assert b"caf\\u00e9" in line and b"1.1}" in line


def test_a_token_is_never_part_of_a_tool_list():
    tokens = Tokens()
    made = make(tokens=tokens)
    made.decide(call("delete_ticket", {"ticket_id": 7}))
    result = made.tool_list_answer(answer([copy.deepcopy(DELETE)]))
    assert tokens.token(0) not in json.dumps(result)


def test_the_docstring_names_every_key_of_the_rule_in_the_order_of_the_rule():
    text = " ".join(Guard.tool_list_answer.__doc__.split())
    keys = guard_module._UNSAFE_SCHEMA_KEYS
    listed = ", ".join(f"`{key}`" for key in keys[:-1]) + f" and `{keys[-1]}`,"
    assert text.count("none of the keys " + listed) == 1
    assert keys == UNSAFE_KEYS
