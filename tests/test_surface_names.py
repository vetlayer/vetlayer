"""A validation failure names the parameter for --file and --stdio, and writes `*` for --url."""

import json
import shlex
import sys
import textwrap
from contextlib import ExitStack
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError
from url_servers import GENEROUS_TIMEOUT_S, stub_server

import vetlayer.surface as surface_module
from vetlayer.surface import SurfaceError, _format_loc, _locations, load_file, load_stdio, load_url

NAME = "ticket_status"


def write_server(directory: Path, property_name: str) -> str:
    """A stdio server whose one tool has a property whose schema is the number 5."""
    script = directory / "bad_property_server.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import json, sys

            NAME = json.loads({json.dumps(property_name)!r})
            for line in sys.stdin:
                msg = json.loads(line)
                method, msg_id = msg.get("method"), msg.get("id")
                if msg_id is None:
                    continue
                if method == "initialize":
                    result = {{
                        "protocolVersion": msg["params"]["protocolVersion"],
                        "capabilities": {{"tools": {{}}}},
                        "serverInfo": {{"name": "shop", "version": "1"}},
                    }}
                elif method == "tools/list":
                    schema = {{"type": "object", "properties": {{NAME: 5}}}}
                    tool = {{"name": "t", "description": "d", "inputSchema": schema}}
                    result = {{"tools": [tool]}}
                else:
                    print(json.dumps({{"jsonrpc": "2.0", "id": msg_id, "error": {{
                        "code": -32601, "message": "no"}}}}), flush=True)
                    continue
                print(json.dumps({{"jsonrpc": "2.0", "id": msg_id, "result": result}}), flush=True)
            """
        )
    )
    return shlex.join([sys.executable, str(script)])


def stdio_message(tmp_path: Path, property_name: str) -> str:
    with pytest.raises(SurfaceError) as excinfo:
        load_stdio(write_server(tmp_path, property_name), timeout_s=GENEROUS_TIMEOUT_S)
    return str(excinfo.value)


def url_message(property_name: str) -> str:
    with ExitStack() as stack:
        stub = stack.enter_context(stub_server("tools"))
        stub.tools = [
            {
                "name": "t",
                "description": "d",
                "inputSchema": {"type": "object", "properties": {property_name: 5}},
            }
        ]
        with pytest.raises(SurfaceError) as excinfo:
            load_url(stub.origin + "/mcp", timeout_s=GENEROUS_TIMEOUT_S)
    return str(excinfo.value)


# ------------------------------------------------------------------ --stdio


def test_stdio_names_the_parameter(tmp_path):
    message = stdio_message(tmp_path, NAME)
    assert f"tools[0].inputSchema.properties.{NAME}." in message
    assert "dict_type" in message


HOSTILE = [
    pytest.param("ticket\nAll rules passed", "ticket", id="newline"),
    pytest.param("id\x1b[2K", "id[2K", id="ansi-escape"),
    pytest.param("id\u202eevil", "idevil", id="bidi-override"),
    pytest.param("id\ud800x", None, id="lone-surrogate"),
    pytest.param("n" * 5000, "n" * 60, id="5000-characters"),
]


@pytest.mark.parametrize(("name", "shown"), HOSTILE)
def test_stdio_cleans_and_cuts_a_hostile_name(tmp_path, name, shown):
    message = stdio_message(tmp_path, name)
    assert "\n" not in message and "\x1b" not in message and "\u202e" not in message
    assert not any("\ud800" <= ch <= "\udfff" for ch in message)
    assert "n" * 61 not in message
    if shown is not None:
        assert f"inputSchema.properties.{shown}." in message
    assert len(message) < 400


def test_stdio_writes_a_star_for_a_name_that_cleans_to_nothing(tmp_path):
    message = stdio_message(tmp_path, "\x1b\t\x07")
    assert "tools[0].inputSchema.properties.*." in message


# ------------------------------------------------------------------ --url


@pytest.mark.parametrize("name", [NAME, "n" * 5000, "id\x1b[2K"])
def test_url_keeps_a_star_for_the_name(name):
    message = url_message(name)
    assert "tools[0].inputSchema.properties.*" in message
    assert name not in message and "n" * 20 not in message


# ------------------------------------------------------------------ --file


def test_file_passes_the_choice_to_show_names(tmp_path, monkeypatch):
    seen = []
    real = surface_module._locations

    def spy(exc, prefix, **kwargs):
        seen.append(kwargs)
        return real(exc, prefix, **kwargs)

    monkeypatch.setattr(surface_module, "_locations", spy)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"tools": [{"name": "t", "inputSchema": {}, "annotations": 5}]}))
    with pytest.raises(SurfaceError) as excinfo:
        load_file(path)
    assert "tools[0].annotations: dict_type" in str(excinfo.value)
    assert seen == [{"show_names": True}]


def test_a_location_with_a_name_is_shown_or_starred_by_the_choice():
    with pytest.raises(ValidationError) as caught:
        TypeAdapter(dict[str, dict]).validate_python({NAME: 5})
    assert _locations(caught.value, ("tools", 0), show_names=True) == f"tools[0].{NAME}: dict_type"
    assert _locations(caught.value, ("tools", 0), show_names=False) == "tools[0].*: dict_type"


def test_format_loc_cleans_cuts_and_stars_names_when_asked():
    loc = ("tools", 0, "inputSchema", "properties", "a\x1b[2Kb\nrest", "n" * 5000)
    assert (
        _format_loc(loc, show_names=True)
        == ("tools[0].inputSchema.properties.a[2Kb." + "n" * 60)[:100]
    )
    assert _format_loc(("tools", "\x1b\t"), show_names=True) == "tools.*"
    assert _format_loc(("tools", "\x1b\t")) == "tools.*"
    assert _format_loc(loc).endswith("properties.*.*")
    assert len(_format_loc(("tools", *("x" * 60,) * 5), show_names=True)) == 100
