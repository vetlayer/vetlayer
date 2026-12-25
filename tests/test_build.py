"""The wheel and the sdist that `uv build` makes hold what they should and nothing else."""

import email
import os
import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest
from conftest import PROXY_VARIABLES, ROOT, build_into

SHELL_PROXY = {k: v for k, v in os.environ.items() if k.upper() in PROXY_VARIABLES}
VERSION = "0.1.0"
URLS = {
    "Homepage": "https://vetlayer.dev",
    "Repository": "https://github.com/vetlayer/vetlayer",
    "Rules": "https://vetlayer.dev/rules",
    "Issues": "https://github.com/vetlayer/vetlayer/issues",
}


@pytest.fixture(autouse=True)
def no_proxy_from_the_shell():
    """These tests run the package tools, which reach the index the way the shell does."""


def test_the_shells_proxy_variables_are_visible_to_the_package_tools():
    now = {k: v for k, v in os.environ.items() if k.upper() in PROXY_VARIABLES}
    assert now == SHELL_PROXY


def _git_files(*args: str) -> list[str] | None:
    result = subprocess.run(
        ["git", "ls-files", "-z", *args], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return None
    return [name for name in result.stdout.split("\0") if name]


def _tracked() -> list[str] | None:
    return _git_files()


def _not_ignored() -> list[str] | None:
    """Tracked files plus untracked files that no ignore rule covers."""
    return _git_files("--cached", "--others", "--exclude-standard")


def _wheel_names(wheel: Path) -> list[str]:
    with zipfile.ZipFile(wheel) as z:
        return z.namelist()


def _wheel_text(wheel: Path, suffix: str) -> str:
    with zipfile.ZipFile(wheel) as z:
        (name,) = [n for n in z.namelist() if n.endswith(suffix)]
        return z.read(name).decode("utf-8")


def _sdist_names(sdist: Path) -> list[str]:
    """Member paths with the top folder removed; files only."""
    with tarfile.open(sdist) as t:
        return [m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile()]


def test_the_version_is_0_1_0():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == VERSION


def test_the_build_backend_is_one_exact_pin_and_the_wheel_names_it(built_dist):
    """A hatchling release cannot change what is built from the same commit."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    [requirement] = pyproject["build-system"]["requires"]
    pin = re.fullmatch(r"hatchling==(\d+(?:\.\d+)+)", requirement)
    assert pin, requirement
    wheel = email.message_from_string(_wheel_text(built_dist.wheel, ".dist-info/WHEEL"))
    assert wheel["Generator"] == f"hatchling {pin.group(1)}"


def test_every_wheel_member_is_the_package_or_its_metadata(built_dist):
    allowed = ("vetlayer/", f"vetlayer-{VERSION}.dist-info/")
    stray = [n for n in _wheel_names(built_dist.wheel) if not n.startswith(allowed)]
    assert stray == []


def test_the_wheel_holds_every_tracked_module(built_dist):
    names = set(_wheel_names(built_dist.wheel))
    tracked = _tracked()
    if tracked is None:
        pytest.skip("not a git checkout")
    modules = [n for n in tracked if n.startswith("vetlayer/") and n.endswith(".py")]
    assert "vetlayer/cli.py" in modules
    assert [m for m in modules if m not in names] == []


def test_the_wheel_metadata_is_what_pypi_shows(built_dist):
    raw = _wheel_text(built_dist.wheel, ".dist-info/METADATA")
    meta = email.message_from_string(raw)
    assert meta["Name"] == "vetlayer"
    assert meta["Version"] == VERSION
    assert meta["Requires-Python"] == ">=3.12"
    assert meta["License-Expression"] == "Apache-2.0"
    urls = dict(v.split(", ", 1) for v in meta.get_all("Project-URL"))
    assert urls == URLS
    python_classifiers = [
        c for c in meta.get_all("Classifier") if c.startswith("Programming Language :: Python")
    ]
    assert sorted(python_classifiers) == [
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.12",
    ]
    for line in raw.split("\n\n", 1)[0].splitlines():
        field = line.split(":", 1)[0].lower()
        assert field not in ("author-email", "maintainer-email"), line
        if field in ("author", "maintainer"):
            assert "@" not in line


def test_the_wheel_installs_the_console_script(built_dist):
    entry = _wheel_text(built_dist.wheel, ".dist-info/entry_points.txt")
    assert "vetlayer = vetlayer.cli:app" in entry.splitlines()


def test_every_sdist_member_is_a_file_git_does_not_ignore_or_the_package_info(built_dist):
    """In a clean checkout the files git does not ignore are exactly the tracked files."""
    kept = _not_ignored()
    if kept is None:
        pytest.skip("not a git checkout")
    extra = [n for n in _sdist_names(built_dist.sdist) if n != "PKG-INFO" and n not in kept]
    assert extra == []


def test_the_sdist_leaves_out_tooling_and_local_output(built_dist):
    for name in _sdist_names(built_dist.sdist):
        base = name.rsplit("/", 1)[-1]
        assert not name.startswith((".claude/", ".github/", "scan-out/")), name
        assert base not in ("CLAUDE.md", "registry-servers.yaml"), name
        assert not (base.startswith("registry-") and base.endswith(".json")), name


def test_the_sdist_holds_the_licence_readme_and_project_file(built_dist):
    names = set(_sdist_names(built_dist.sdist))
    assert {"LICENSE", "NOTICE", "README.md", "pyproject.toml"} <= names


def test_the_sdist_holds_the_contributing_and_security_pages(built_dist):
    """CONTRIBUTING.md links to SECURITY.md, and the tests in the sdist read both."""
    names = set(_sdist_names(built_dist.sdist))
    assert {"CONTRIBUTING.md", "SECURITY.md"} <= names


def test_the_wheel_metadata_holds_the_readme_as_markdown(built_dist):
    """PyPI shows this text as the project's page."""
    raw = _wheel_text(built_dist.wheel, ".dist-info/METADATA")
    headers, _, body = raw.partition("\n\n")
    assert email.message_from_string(headers)["Description-Content-Type"] == "text/markdown"
    assert body == (ROOT / "README.md").read_text(encoding="utf-8")


IGNORED_IN_INCLUDED_FOLDERS = [
    "scan-out/summary.csv",
    "registry-1.json",
    "tests/scan-out/summary.csv",
    "docs/registry-1.json",
]


def _sdist_of_copy(tmp_path: Path, *, keep_gitignore: bool) -> list[str]:
    """Build the sdist of a copy of the tracked files plus ignored files in included folders."""
    tracked = _tracked()
    if tracked is None:
        pytest.skip("not a git checkout")
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH")
    copy = tmp_path / "copy"
    for name in tracked:
        if name == ".gitignore" and not keep_gitignore:
            continue
        source = ROOT / name
        if source.is_file():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy / name)
    for name in IGNORED_IN_INCLUDED_FOLDERS:
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        (copy / name).write_text("{}")
    out = tmp_path / "out"
    build_into(copy, out)
    (sdist,) = out.glob("*.tar.gz")
    return _sdist_names(sdist)


def test_the_sdist_leaves_out_ignored_files_even_inside_included_folders(tmp_path):
    names = _sdist_of_copy(tmp_path, keep_gitignore=True)
    assert [n for n in IGNORED_IN_INCLUDED_FOLDERS if n in names] == []
    assert "pyproject.toml" in names


def test_the_same_files_appear_when_the_ignore_rules_are_missing(tmp_path):
    """The control: without `.gitignore` the files are packed, so the test above can tell."""
    names = _sdist_of_copy(tmp_path, keep_gitignore=False)
    in_folders = [n for n in IGNORED_IN_INCLUDED_FOLDERS if n.startswith(("tests/", "docs/"))]
    assert [n for n in in_folders if n not in names] == []
