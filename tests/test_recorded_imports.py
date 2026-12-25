"""The modules that read recordings for lint use only public names of the rest of the package."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "vetlayer"
MODULES = [
    "recorded.py",
    "rules/recorded.py",
    "rules/r8.py",
    "rules/r12.py",
    "rules/r14.py",
]


@pytest.mark.parametrize("module", MODULES)
def test_no_name_starting_with_an_underscore_is_imported_from_another_module(module):
    tree = ast.parse((PACKAGE / module).read_text())
    private = [
        f"{node.module}.{alias.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name.startswith("_")
    ]
    assert private == []


def test_the_check_sees_a_private_import():
    tree = ast.parse("from vetlayer.report import _open, Source\n")
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names]
    assert [n for n in names if n.startswith("_")] == ["_open"]
