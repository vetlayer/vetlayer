"""The one-line descriptor stands the same in every place a reader meets it."""

import tomllib
from pathlib import Path

from test_cli import invoke

import vetlayer
from vetlayer.cli import app

ROOT = Path(__file__).resolve().parent.parent
DESCRIPTOR = "The vetting layer for MCP servers."
EARLIER_SENTENCE = "VetLayer vets the MCP server your customers' AI agents use."


def test_readme_line_three():
    assert (ROOT / "README.md").read_text().splitlines()[2] == DESCRIPTOR


def test_pyproject_description():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert data["project"]["description"] == DESCRIPTOR


def test_package_docstring():
    assert vetlayer.__doc__.strip() == DESCRIPTOR


def test_app_help():
    assert app.info.help == DESCRIPTOR


def test_help_output_opens_with_it():
    result = invoke("--help")
    assert result.exit_code == 0
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    assert lines[0].startswith("Usage:")
    assert lines[1] == DESCRIPTOR


def test_the_earlier_sentence_is_in_none_of_them():
    for name in ("README.md", "pyproject.toml", "vetlayer/__init__.py", "vetlayer/cli.py"):
        assert EARLIER_SENTENCE not in (ROOT / name).read_text(), name
