"""`vetlayer report` over the four sessions recorded through the real proxy
(`tests/fixtures/sessions/bikeshop/`), compared with committed output.

The committed sessions are copied first and never written to.

`bikeshop_sessions.txt` is the stdout of `uv run vetlayer report --dir COPY` for a copy of the
committed sessions; `bikeshop_sessions.json` is the same with `--json` and the copy's `sessions`
path replaced by `"<directory>"`. Write them again with those commands, never by hand.
"""

import json
import shutil
from pathlib import Path

import pytest
from test_cli import invoke

HERE = Path(__file__).parent
COMMITTED = HERE / "fixtures" / "sessions" / "bikeshop"
GOLDEN = HERE / "fixtures" / "report"


@pytest.fixture
def copy(tmp_path):
    target = tmp_path / "bikeshop"
    shutil.copytree(COMMITTED, target)
    return target


def test_the_text_report_of_the_recorded_sessions_matches_its_golden(copy):
    result = invoke("report", "--dir", str(copy))
    assert result.exit_code == 0 and result.stderr == ""
    assert result.stdout == (GOLDEN / "bikeshop_sessions.txt").read_text()


def test_the_json_report_of_the_recorded_sessions_matches_its_golden(copy):
    result = invoke("report", "--dir", str(copy), "--json")
    assert result.exit_code == 0 and result.stderr == ""
    folder = json.dumps(str((copy / "sessions").resolve()))
    assert (
        result.stdout.replace(folder, '"<directory>"')
        == (GOLDEN / "bikeshop_sessions.json").read_text()
    )


def test_the_recorded_sessions_show_no_stop_of_pairing(copy):
    data = json.loads(invoke("report", "--dir", str(copy), "--json").stdout)
    assert data["pairing"]["sessions_stopped"] == 0 and data["pairing"]["causes"] == []
    assert data["totals"]["unpaired"] == 0


def test_reporting_does_not_write_under_the_committed_folder(copy):
    before = sorted(path.name for path in COMMITTED.rglob("*"))
    invoke("report", "--dir", str(copy))
    assert sorted(path.name for path in COMMITTED.rglob("*")) == before
