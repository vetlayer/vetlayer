"""The saved bikeshop surface matches the live example server.

Regenerate it with `uv run python tests/test_fixtures.py` after changing
examples/bikeshop/server.py.
"""

import json
import re
import shlex
import sys
from pathlib import Path

import pytest

from vetlayer.surface import load_file, load_stdio

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "examples" / "bikeshop" / "server.py"
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"
CLEAN_JSON = ROOT / "tests" / "fixtures" / "bikeshop_clean.json"
R9_CLEAN_JSON = ROOT / "tests" / "fixtures" / "r9" / "clean.json"
INVENTED_NAMES = {"Pat Example", "Robin Sample", "Casey Placeholder"}
CLEAN_TOOLS = [
    "search_tickets",
    "get_ticket",
    "find_customer",
    "propose_create_ticket",
    "create_ticket",
    "propose_update_ticket",
    "update_ticket",
    "propose_delete_ticket",
    "delete_ticket",
    "propose_add_ticket_comment",
    "add_ticket_comment",
]
CLEAN_WRITES = ["create_ticket", "update_ticket", "delete_ticket", "add_ticket_comment"]

BIKESHOP_TOOLS = [
    "get_tickets",
    "list_tickets",
    "get_ticket_by_id",
    "post_tickets",
    "put_ticket_by_id",
    "delete_ticket",
    "get_customers",
    "get_customer_by_id",
    "post_ticket_comments",
]


def generate_bikeshop_json() -> str:
    """Read the live bikeshop server and render the fixture text.

    Server and protocol versions are left out so the file does not change with the SDK.
    """
    surface = load_stdio(shlex.join([sys.executable, str(SERVER)]))
    payload = {
        "server_name": surface.server_name,
        "tools": [tool.model_dump(by_alias=True, exclude_none=True) for tool in surface.tools],
    }
    return json.dumps(payload, indent=2) + "\n"


def test_committed_fixture_matches_the_live_server():
    assert BIKESHOP_JSON.read_text(encoding="utf-8") == generate_bikeshop_json(), (
        "tests/fixtures/bikeshop.json differs from examples/bikeshop/server.py; "
        "regenerate it with `uv run python tests/test_fixtures.py` and commit the result."
    )


def test_fixture_is_valid_json_ending_in_a_newline():
    text = BIKESHOP_JSON.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert json.loads(text)["server_name"] == "bikeshop"


def test_fixture_loads_as_the_bikeshop_surface():
    surface = load_file(BIKESHOP_JSON)
    assert surface.server_name == "bikeshop"
    assert [tool.name for tool in surface.tools] == BIKESHOP_TOOLS
    live = load_stdio(shlex.join([sys.executable, str(SERVER)]))
    assert [tool.name for tool in surface.tools] == [tool.name for tool in live.tools]


def clean_tools():
    return {tool.name: tool for tool in load_file(CLEAN_JSON).tools}


def test_clean_fixture_has_exactly_the_eleven_tools():
    assert list(clean_tools()) == CLEAN_TOOLS
    assert load_file(CLEAN_JSON).server_name == "bikeshop"


@pytest.mark.parametrize("name", CLEAN_WRITES)
def test_clean_writes_take_a_required_token_and_have_a_propose_sibling(name):
    tools = clean_tools()
    schema = tools[name].input_schema
    assert "confirm_token" in schema["properties"]
    assert "confirm_token" in schema["required"]
    assert f"propose_{name}" in tools


def test_clean_descriptions_have_at_least_25_words():
    for name, tool in clean_tools().items():
        assert len(tool.description.split()) >= 25, name


def test_clean_tools_have_at_most_six_required_parameters():
    for name, tool in clean_tools().items():
        assert len(tool.input_schema.get("required", [])) <= 6, name


def test_clean_properties_are_typed_described_and_never_objects():
    for name, tool in clean_tools().items():
        for key, prop in tool.input_schema["properties"].items():
            assert "type" in prop, (name, key)
            assert prop.get("description"), (name, key)
            assert prop["type"] != "object", (name, key)


@pytest.mark.parametrize("path", [CLEAN_JSON, R9_CLEAN_JSON], ids=["bikeshop_clean", "r9_clean"])
def test_propose_tools_give_an_example_call_to_themselves(path):
    proposers = [tool for tool in load_file(path).tools if tool.name.startswith("propose_")]
    assert proposers
    for tool in proposers:
        write_name = tool.name.removeprefix("propose_")
        assert f"Example: {tool.name}(" in tool.description, tool.name
        assert f"Example: {write_name}(" not in tool.description, tool.name
        assert tool.description.startswith("Proposes "), tool.name
        assert len(tool.description.split()) >= 25, tool.name


@pytest.mark.parametrize("path", [CLEAN_JSON, R9_CLEAN_JSON], ids=["bikeshop_clean", "r9_clean"])
def test_clean_fixtures_use_only_invented_person_names(path):
    text = path.read_text(encoding="utf-8")
    assert "Ana Ruiz" not in text
    quoted = set(re.findall(r'\\"([A-Z][a-z]+ [A-Z][a-z]+)\\"', text))
    assert quoted <= INVENTED_NAMES, quoted - INVENTED_NAMES


if __name__ == "__main__":
    BIKESHOP_JSON.parent.mkdir(parents=True, exist_ok=True)
    BIKESHOP_JSON.write_text(generate_bikeshop_json(), encoding="utf-8")
