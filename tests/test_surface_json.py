"""`surface_json`: the text of a surface that `load_file` reads back to an equal surface."""

import json

import pytest
from builders import surface, tool
from test_fixtures import BIKESHOP_JSON, CLEAN_JSON

from vetlayer.surface import Surface, Tool, load_file, surface_json

HOSTILE = "a\x00b\x1b[2K\u202eevil\u2028x\u2029y\ud800z\u00e9\u4e2d\U0001f6b2 \x7f"


def hostile_surface() -> Surface:
    return Surface(
        server_name=f"srv{HOSTILE}",
        server_version=f"1.0{HOSTILE}",
        protocol_version="2025-06-18",
        tools=[
            Tool(
                name=f"delete{HOSTILE}" + "n" * 5000,
                title=f"T{HOSTILE}",
                description=f"D{HOSTILE}" * 50,
                inputSchema={
                    "type": "object",
                    "properties": {
                        f"p{HOSTILE}": {"type": "string", "description": f"d{HOSTILE}"},
                        "n": {"type": "string", "default": None, "enum": ["a", None]},
                    },
                    "required": [f"p{HOSTILE}"],
                },
                outputSchema={"type": "object", "properties": {"x": {"type": "integer"}}},
                annotations={"title": f"A{HOSTILE}", "readOnlyHint": True, "extra": None},
            ),
            Tool(name="bare", inputSchema={"type": "object"}),
        ],
    )


def written(text, tmp_path):
    path = tmp_path / "tools-list.json"
    path.write_bytes(text.encode("ascii"))
    return load_file(path)


@pytest.mark.parametrize(
    "make",
    [
        lambda: load_file(BIKESHOP_JSON),
        lambda: load_file(CLEAN_JSON),
        lambda: surface(),
        lambda: Surface(
            server_name="s", server_version="1", protocol_version="2025-06-18", tools=[]
        ),
        hostile_surface,
        lambda: surface(tool("x", "d", {"a": {"type": "string"}}, ["a"])),
    ],
    ids=["bikeshop", "clean", "empty", "empty-with-identity", "hostile", "plain"],
)
def test_load_file_reads_back_an_equal_surface(make, tmp_path):
    original = make()
    text = surface_json(original)
    assert written(text, tmp_path) == original
    assert text.isascii()
    assert text.endswith("\n") and "\n" not in text[:-1]


def test_the_text_is_compact_with_the_wire_names():
    text = surface_json(load_file(BIKESHOP_JSON))
    data = json.loads(text)
    assert set(data) == {"server_name", "tools"}
    assert "inputSchema" in data["tools"][0]
    assert len(text) < len(BIKESHOP_JSON.read_text(encoding="utf-8"))


def test_a_field_that_is_not_set_is_left_out():
    data = json.loads(surface_json(surface(tool("x"))))
    assert set(data["tools"][0]) == {"name", "description", "inputSchema"}


def test_the_order_of_keys_is_kept():
    original = surface(
        tool("x", "d", {"zeta": {"type": "string"}, "alpha": {"type": "string"}}, ["zeta"])
    )
    data = json.loads(surface_json(original))
    properties = data["tools"][0]["inputSchema"]["properties"]
    assert list(properties) == ["zeta", "alpha"]
    assert list(data["tools"][0]) == ["name", "description", "inputSchema"]


def test_the_text_has_no_space_after_a_separator():
    for make in (hostile_surface, lambda: load_file(BIKESHOP_JSON)):
        text = surface_json(make())
        assert text == json.dumps(json.loads(text), ensure_ascii=True, separators=(",", ":")) + "\n"
