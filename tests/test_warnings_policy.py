"""A DeprecationWarning from the package fails the tests, and the package binds `?` by position.

The filter is in `[tool.pytest.ini_options]`; it is scoped by the module a warning is attributed
to, so a warning raised on behalf of a dependency does not fail a test.
"""

import re
import warnings
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "vetlayer"


def warn_from(module: str) -> None:
    code = compile("import warnings\nwarnings.warn('old', DeprecationWarning)\n", module, "exec")
    exec(code, {"__name__": module})


@pytest.mark.parametrize("module", ["vetlayer", "vetlayer.report", "vetlayer.proxy.stdio"])
def test_a_deprecation_warning_from_the_package_is_an_error(module):
    with pytest.raises(DeprecationWarning):
        warn_from(module)


@pytest.mark.parametrize("module", ["mcp.client", "vetlayerish", "tests.test_x"])
def test_a_deprecation_warning_from_elsewhere_is_not(module):
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("default")
        warn_from(module)
    assert len(seen) == 1


def test_no_sql_of_the_package_uses_a_numbered_placeholder():
    numbered = re.compile(r"\?\d")
    found = [
        f"{path.name}:{number}"
        for path in sorted(PACKAGE.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if numbered.search(line)
    ]
    assert found == []
