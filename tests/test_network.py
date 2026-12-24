"""One integration test against a public MCP server that needs no authentication.

It is skipped unless `VETLAYER_NETWORK_TESTS=1`; the decision reads the environment and does
nothing else, so a skipped run makes no network activity. The server's answers change, so the
test asserts only the shape of the output, and nothing the server returned is stored.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER_URL = "https://mcp.deepwiki.com/mcp"
ENABLE = "VETLAYER_NETWORK_TESTS"
FINDING_KEYS = {"rule", "severity", "tool", "message", "fix", "doc", "evidence"}


def script() -> str:
    path = Path(sys.executable).parent / "vetlayer"
    assert path.exists(), "console script from [project.scripts] is not installed"
    return str(path)


@pytest.mark.network
@pytest.mark.skipif(os.environ.get(ENABLE) != "1", reason=f"set {ENABLE}=1 to run")
def test_lint_a_public_server_over_https():
    result = subprocess.run(
        [script(), "lint", "--url", SERVER_URL, "--json", "--timeout", "60"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode in (0, 1), result.stderr
    assert result.stderr == ""
    document = json.loads(result.stdout)
    assert {"server", "tools", "findings"} <= document.keys()
    assert document["summary"]["tools"] >= 1
    for finding in document["findings"]:
        assert finding.keys() == FINDING_KEYS


def test_the_network_test_is_skipped_without_the_variable():
    env = {k: v for k, v in os.environ.items() if k != ENABLE}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["-k", "public_server", __file__],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=Path(__file__).resolve().parent.parent,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 skipped" in result.stdout
    assert "failed" not in result.stdout
    assert "warning" not in result.stdout.lower()
