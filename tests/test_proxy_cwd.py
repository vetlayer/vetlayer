"""The proxy command's tests do not depend on `./.vetlayer` of the working directory.

Without `--dir` the command reads `.vetlayer/config.toml` of the working directory, the place a
developer running the proxy from the repository root gets by default (the folder is ignored by
git). Every test of a `test_proxy*` module therefore starts in an empty directory of its own
(see `conftest.py`), so a test that passes no `--dir` sees no config file and records nothing
outside `tmp_path`.
"""

import os
from pathlib import Path

from proxy_support import ROOT


def test_a_proxy_test_starts_in_an_empty_working_directory(tmp_path):
    assert Path.cwd() == tmp_path.resolve()
    assert os.listdir(".") == []


def test_a_proxy_test_does_not_run_in_the_repository(tmp_path):
    assert Path.cwd() != ROOT
    assert not Path(".vetlayer").exists()

