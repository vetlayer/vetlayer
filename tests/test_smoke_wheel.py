"""scripts/smoke_wheel.py installs a built wheel into a fresh environment and uses it."""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "smoke_wheel.py"
EXPECTED_TEXT = (ROOT / "tests" / "fixtures" / "text" / "bikeshop.txt").read_bytes()


def load_script():
    spec = importlib.util.spec_from_file_location("smoke_wheel", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = load_script()


@pytest.fixture(autouse=True)
def no_proxy_from_the_shell():
    """These tests run the package tools, which reach the index the way the shell does."""


def proc(stdout: bytes = b"", code: int = 0, stderr: bytes = b""):
    return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


def test_the_version_check_accepts_the_printed_version():
    assert smoke.check_version(proc(b"vetlayer 0.1.0\n"), "0.1.0") is None


@pytest.mark.parametrize(
    "fake",
    [proc(b"vetlayer 0.0.9\n"), proc(b"vetlayer 0.1.0\n", code=1), proc(b"vetlayer 0.1.0")],
)
def test_the_version_check_rejects_a_wrong_version_or_exit_code(fake):
    assert smoke.check_version(fake, "0.1.0")


def test_the_text_check_accepts_the_fixture_with_exit_one():
    assert smoke.check_text(proc(EXPECTED_TEXT, code=1), EXPECTED_TEXT) is None


@pytest.mark.parametrize(
    "fake",
    [
        proc(EXPECTED_TEXT, code=0),
        proc(EXPECTED_TEXT, code=2),
        proc(EXPECTED_TEXT + b"\n", code=1),
        proc(EXPECTED_TEXT.replace(b"1 critical", b"2 critical"), code=1),
        proc(b"", code=1),
    ],
)
def test_the_text_check_rejects_a_wrong_exit_code_or_output(fake):
    assert smoke.check_text(fake, EXPECTED_TEXT)


def test_the_html_check_accepts_a_document_with_exit_one():
    assert smoke.check_html(proc(b"<!DOCTYPE html>\n<html>", code=1)) is None
    assert smoke.check_html(proc(b"<!doctype html lang=en>", code=1)) is None


@pytest.mark.parametrize(
    "fake",
    [proc(b"<!doctype html>", code=0), proc(b"bikeshop: 9 tools\n", code=1), proc(b"", code=1)],
)
def test_the_html_check_rejects_a_wrong_exit_code_or_start(fake):
    assert smoke.check_html(fake)


def test_the_origin_check_wants_the_module_inside_the_environment(tmp_path):
    inside = tmp_path / "venv" / "lib" / "site-packages" / "vetlayer" / "__init__.py"
    outside = ROOT / "vetlayer" / "__init__.py"
    assert smoke.check_origin(proc(f"{inside}\n".encode()), tmp_path / "venv") is None
    assert smoke.check_origin(proc(f"{outside}\n".encode()), tmp_path / "venv")
    assert smoke.check_origin(proc(b"", code=1), tmp_path / "venv")


def test_the_command_check_wants_the_command_inside_the_environment(tmp_path):
    venv = tmp_path / "venv"
    assert smoke.check_command(str(venv / "bin" / "vetlayer"), venv) is None
    outside = smoke.check_command(str(ROOT / ".venv" / "bin" / "vetlayer"), venv)
    assert outside and str(ROOT / ".venv" / "bin" / "vetlayer") in outside and str(venv) in outside
    missing = smoke.check_command(None, venv)
    assert missing and str(venv) in missing


def test_the_first_failed_check_is_named_and_stops_the_run(capsys):
    calls = []

    def passing():
        calls.append("a")

    def failing():
        calls.append("b")
        return "wrong exit code"

    def never():
        calls.append("c")

    code = smoke.run_checks([("first", passing), ("second", failing), ("third", never)])
    out = capsys.readouterr()
    assert code == 1 and calls == ["a", "b"]
    assert "OK first" in out.out
    assert "second" in out.err and "wrong exit code" in out.err


def test_all_checks_passing_exits_zero(capsys):
    assert smoke.run_checks([("one", lambda: None), ("two", lambda: None)]) == 0
    assert capsys.readouterr().out.splitlines() == ["OK one", "OK two"]


def test_no_argument_is_a_usage_error():
    result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 2 and result.stderr.startswith("usage:")


def _offline_install_works(wheel: Path) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "venv"
        if subprocess.run(smoke.venv_command(venv), capture_output=True).returncode:
            return False
        done = subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--offline",
                "-q",
                "--python",
                str(venv / "bin" / "python"),
                str(wheel),
            ],
            capture_output=True,
        )
        return done.returncode == 0


def test_the_built_wheel_passes_the_smoke_run(built_dist):
    if shutil.which("uv") is None:
        pytest.skip("uv is not on PATH")
    if not _offline_install_works(built_dist.wheel):
        pytest.skip("the dependency wheels cannot be installed without network")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(built_dist.wheel)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=600,
        env={**os.environ, "UV_OFFLINE": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("OK ") == 5


def test_the_environment_is_made_for_python_3_12(tmp_path):
    command = smoke.venv_command(tmp_path / "venv")
    assert command[:2] == ["uv", "venv"]
    assert command[command.index("--python") + 1] == "3.12"
    assert command[-1] == str(tmp_path / "venv")
