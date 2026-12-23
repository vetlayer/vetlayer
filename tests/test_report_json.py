"""The JSON text of a report is made in one place, for `lint --format json` and for `scan`."""

import json

from test_cli import BIKESHOP_FILE, lint_file

from vetlayer.render import build_report
from vetlayer.report_json import report_json
from vetlayer.rules import run
from vetlayer.surface import load_file


def test_report_json_is_what_lint_prints():
    surface = load_file(BIKESHOP_FILE)
    text = report_json(build_report(surface, run(surface)))
    assert text == lint_file(BIKESHOP_FILE, "--format", "json").stdout


def test_report_json_is_indented_ascii_with_a_final_newline():
    surface = load_file(BIKESHOP_FILE)
    text = report_json(build_report(surface, run(surface)))
    assert text.endswith("}\n")
    assert text.isascii()
    assert text.startswith('{\n  "server"')
    assert json.loads(text)["summary"]["tools"] == len(surface.tools)
