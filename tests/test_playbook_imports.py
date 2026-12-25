"""`vetlayer/playbook.py` uses only the public names of the other modules of the package."""

import ast
from pathlib import Path

PLAYBOOK = Path(__file__).resolve().parent.parent / "vetlayer" / "playbook.py"


def test_no_name_starting_with_an_underscore_is_imported_from_another_module():
    tree = ast.parse(PLAYBOOK.read_text())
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
