"""The wheel and the sdist that `uv build` makes hold what they should and nothing else."""

import email
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest
from conftest import ROOT, build_into

VERSION = "0.1.0"
URLS = {
    "Homepage": "https://vetlayer.dev",
    "Repository": "https://github.com/vetlayer/vetlayer",
    "Rules": "https://vetlayer.dev/rules",
    "Issues": "https://github.com/vetlayer/vetlayer/issues",
}


def _tracked() -> list[str] | None:
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        return None
    return [name for name in result.stdout.split("\0") if name]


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
    for line in raw.split("\n\n", 1)[0].splitlines():
        field = line.split(":", 1)[0].lower()
        assert field not in ("author-email", "maintainer-email"), line
        if field in ("author", "maintainer"):
            assert "@" not in line


def test_the_wheel_installs_the_console_script(built_dist):
    entry = _wheel_text(built_dist.wheel, ".dist-info/entry_points.txt")
    assert "vetlayer = vetlayer.cli:app" in entry.splitlines()


def test_every_sdist_member_is_tracked_or_the_package_info(built_dist):
    tracked = _tracked()
    if tracked is None:
        pytest.skip("not a git checkout")
    extra = [n for n in _sdist_names(built_dist.sdist) if n != "PKG-INFO" and n not in tracked]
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


def test_the_sdist_rule_leaves_out_untracked_output(tmp_path):
    tracked = _tracked()
    if tracked is None:
        pytest.skip("not a git checkout")
    copy = tmp_path / "copy"
    for name in tracked:
        source = ROOT / name
        if not source.is_file():
            continue
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (copy / "scan-out").mkdir()
    (copy / "scan-out" / "summary.csv").write_text("a,b\n")
    (copy / "registry-1.json").write_text("{}")
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH")
    out = tmp_path / "out"
    build_into(copy, out)
    (sdist,) = out.glob("*.tar.gz")
    names = _sdist_names(sdist)
    assert "scan-out/summary.csv" not in names
    assert "registry-1.json" not in names
    assert "pyproject.toml" in names
