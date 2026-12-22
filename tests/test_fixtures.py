"""The saved bikeshop surface matches the live example server.

Regenerate it with `uv run python tests/test_fixtures.py` after changing
examples/bikeshop/server.py.
"""

import json
import shlex
import sys
from pathlib import Path

from vetlayer.surface import load_file, load_stdio

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "examples" / "bikeshop" / "server.py"
BIKESHOP_JSON = ROOT / "tests" / "fixtures" / "bikeshop.json"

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


if __name__ == "__main__":
    BIKESHOP_JSON.parent.mkdir(parents=True, exist_ok=True)
    BIKESHOP_JSON.write_text(generate_bikeshop_json(), encoding="utf-8")
