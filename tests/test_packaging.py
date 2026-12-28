"""Checks on the repository's own packaging and CI files."""

import ast
import re
import sys
import tomllib
from importlib.metadata import requires
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def _requirements() -> dict[str, str]:
    """Map normalized dependency name to the remainder of its requirement string."""
    out: dict[str, str] = {}
    for dep in _pyproject()["project"]["dependencies"]:
        m = re.match(r"^([A-Za-z0-9._-]+)\s*(.*)$", dep)
        assert m, dep
        out[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2).replace(" ", "")
    return out


def test_anyio_is_declared():
    assert "anyio" in _requirements()


def test_httpx2_is_declared_at_the_floor_mcp_requires():
    assert _requirements()["httpx2"] == ">=2.10"


# Import names that differ from the name of the distribution that provides them.
_DISTRIBUTION = {"yaml": "pyyaml"}


def _imported_third_party() -> set[str]:
    """Distribution names of the third-party modules imported anywhere under vetlayer/."""
    imported: set[str] = set()
    for path in (ROOT / "vetlayer").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])
    third_party = {
        _DISTRIBUTION.get(m, m)
        for m in imported
        if m not in sys.stdlib_module_names and m != "vetlayer"
    }
    assert third_party, "no third-party imports found; the walk is broken"
    return third_party


# The web server of `vetlayer proxy` over HTTP and the parser in it, each with the distribution
# that requires it. They are not declared, because they come with `mcp`.
_COMES_WITH = {"uvicorn": "mcp", "h11": "uvicorn"}


def test_third_party_imports_are_declared():
    declared = set(_requirements()) | set(_COMES_WITH)
    assert {m.replace("_", "-") for m in _imported_third_party()} <= declared


def test_what_comes_with_mcp_is_required_by_it_on_every_system_the_proxy_runs_on():
    for name, parent in _COMES_WITH.items():
        lines = [line.partition(";") for line in requires(parent) or []]
        found = {
            re.split(r"[^A-Za-z0-9._-]", line)[0]: marker.strip().replace('"', "'")
            for line, _, marker in lines
        }
        assert name in found and found[name] in ("", "sys_platform != 'emscripten'")


def test_every_declared_dependency_is_imported():
    imported = {m.replace("_", "-") for m in _imported_third_party()}
    assert set(_requirements()) <= imported


def test_mcp_range_is_open_below_three():
    assert _requirements()["mcp"] == ">=2.4,<3"


def test_lock_resolves_mcp_to_2_4_0():
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    versions = [p["version"] for p in lock["package"] if p["name"] == "mcp"]
    assert versions == ["2.4.0"]


def test_workflow_actions_are_pinned_to_commit_shas():
    pinned = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40} # v[0-9.]+$")
    uses_lines = []
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        for line in wf.read_text().splitlines():
            m = re.match(r"^\s*-?\s*uses:\s*(.*\S)\s*$", line)
            if m:
                uses_lines.append((wf.name, m.group(1)))
    assert uses_lines, "no uses: lines found"
    for name, ref in uses_lines:
        assert pinned.match(ref), f"{name}: {ref}"


def test_the_wheel_ships_the_package_and_not_the_scripts():
    wheel = _pyproject()["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert wheel["packages"] == ["vetlayer"]
    assert "include" not in wheel and "force-include" not in wheel
    assert "scripts" not in str(wheel)


def test_ci_checks_formatting():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "uv run ruff format --check" in ci
