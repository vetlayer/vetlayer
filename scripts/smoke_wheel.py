"""Install a built wheel into a fresh virtual environment and use it.

Usage (from the repository root): python scripts/smoke_wheel.py WHEEL

The checks run the installed `vetlayer` command, not the source tree: the version it prints,
the text and HTML reports for the invented bike shop, and where the imported module lives. The
first check that fails is named on stderr and the exit code is 1; otherwise one OK line per
check is printed. Only the standard library and `uv` are needed.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIKESHOP_COMMAND = "python examples/bikeshop/server.py"
EXPECTED_TEXT = ROOT / "tests" / "fixtures" / "text" / "bikeshop.txt"
USAGE = "usage: smoke_wheel.py WHEEL"
TIMEOUT_S = 300
PYTHON = "3.12"  # the oldest interpreter the package supports


def check_command(found: str | None, venv: Path) -> str | None:
    """The `vetlayer` command found on PATH must live in the environment's own `bin`."""
    if found is None:
        return f"no vetlayer command on PATH; expected one in {venv}"
    if not Path(found).absolute().is_relative_to(venv.absolute()):
        return f"the vetlayer command is {found}, not one inside the environment {venv}"
    return None


def check_version(done, version: str) -> str | None:
    if done.returncode != 0:
        return f"vetlayer --version exited {done.returncode}"
    if done.stdout != f"vetlayer {version}\n".encode():
        return f"vetlayer --version printed {done.stdout[:80]!r}, expected 'vetlayer {version}'"
    return None


def check_text(done, expected: bytes) -> str | None:
    if done.returncode != 1:
        return f"text lint exited {done.returncode}, expected 1"
    if done.stdout != expected:
        return "text lint output differs from tests/fixtures/text/bikeshop.txt"
    return None


def check_html(done) -> str | None:
    if done.returncode != 1:
        return f"html lint exited {done.returncode}, expected 1"
    if not done.stdout.lstrip().lower().startswith(b"<!doctype html"):
        return f"html lint output starts with {done.stdout[:40]!r}, expected '<!doctype html'"
    return None


def check_origin(done, venv: Path) -> str | None:
    if done.returncode != 0:
        return f"importing vetlayer failed with exit {done.returncode}"
    location = Path(done.stdout.decode("utf-8", "replace").strip() or "/").resolve()
    if not location.is_relative_to(venv.resolve()):
        return f"vetlayer was imported from {location}, not from the environment {venv}"
    return None


def venv_command(venv: Path) -> list[str]:
    return ["uv", "venv", "-q", "--python", PYTHON, str(venv)]


def run_checks(checks: list[tuple[str, Callable[[], str | None]]]) -> int:
    """Run each check in order; stop at the first that returns a problem."""
    for name, check in checks:
        problem = check()
        if problem:
            print(f"FAILED {name}: {problem}", file=sys.stderr)
            return 1
        print(f"OK {name}")
    return 0


def _run(command: list[str], env: dict[str, str], cwd: Path = ROOT):
    return subprocess.run(
        command, capture_output=True, cwd=cwd, env=env, timeout=TIMEOUT_S, check=False
    )


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    wheel = Path(argv[0]).resolve()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "venv"
        python = venv / "bin" / "python"
        made = subprocess.run(venv_command(venv), capture_output=True, check=False)
        if made.returncode:
            print("FAILED create environment: uv venv failed", file=sys.stderr)
            return 1
        installed = subprocess.run(
            ["uv", "pip", "install", "-q", "--python", str(python), str(wheel)],
            capture_output=True,
            check=False,
        )
        if installed.returncode:
            print("FAILED install wheel: uv pip install failed", file=sys.stderr)
            return 1
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
        env["PATH"] = f"{venv / 'bin'}{os.pathsep}{env.get('PATH', '')}"
        lint = ["vetlayer", "lint", "--stdio", BIKESHOP_COMMAND]
        return run_checks(
            [
                (
                    "command location",
                    lambda: check_command(shutil.which("vetlayer", path=env["PATH"]), venv),
                ),
                ("version", lambda: check_version(_run(["vetlayer", "--version"], env), version)),
                (
                    "text report",
                    lambda: check_text(_run(lint, env), EXPECTED_TEXT.read_bytes()),
                ),
                (
                    "html report",
                    lambda: check_html(_run([*lint, "--format", "html"], env)),
                ),
                (
                    "module location",
                    lambda: check_origin(
                        _run(
                            [str(python), "-I", "-c", "import vetlayer; print(vetlayer.__file__)"],
                            env,
                        ),
                        venv,
                    ),
                ),
            ]
        )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
