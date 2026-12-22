import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


def run(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=60)


def test_version_via_console_script():
    script = Path(sys.executable).parent / "vetlayer"
    assert script.exists(), "console script from [project.scripts] is not installed"
    result = run(str(script), "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"vetlayer {version('vetlayer')}\n"


def test_version_via_module():
    result = run(sys.executable, "-m", "vetlayer", "--version")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"vetlayer {version('vetlayer')}\n"


def test_no_arguments_prints_usage_without_traceback():
    result = run(sys.executable, "-m", "vetlayer")
    assert result.returncode in (0, 2)
    output = result.stdout + result.stderr
    assert "Usage" in output
    assert "--version" in output
    assert "Traceback" not in output
