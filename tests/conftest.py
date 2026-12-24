"""Fixtures shared by several test modules: the bike shop over streamable HTTP, and the wheel
and sdist that `uv build` makes from this repository."""

import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from url_servers import BikeshopServer

ROOT = Path(__file__).resolve().parent.parent


class BuiltDist(NamedTuple):
    wheel: Path
    sdist: Path


def build_into(source: Path, out: Path) -> None:
    """Run `uv build` on the tree at `source`, writing both files to `out`."""
    result = subprocess.run(
        ["uv", "build", "--out-dir", str(out), str(source)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="module")
def bikeshop():
    """The invented bike shop on a loopback port; `bikeshop.app.requests` logs the headers."""
    server = BikeshopServer().start()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def built_dist(tmp_path_factory):
    """The wheel and sdist that `uv build` makes from this repository, in a temp directory."""
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH, so the distribution files cannot be built")
    out = tmp_path_factory.mktemp("dist")
    build_into(ROOT, out)
    (wheel,) = out.glob("*.whl")
    (sdist,) = out.glob("*.tar.gz")
    return BuiltDist(wheel=wheel, sdist=sdist)
