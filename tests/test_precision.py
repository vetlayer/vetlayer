"""Every registered rule fires on its bad fixture and stays silent on every clean one."""

from pathlib import Path

import pytest
from recorded_fixtures import surface_fixtures

from vetlayer.rules import RULES
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CLEAN_FILES = surface_fixtures("clean.json") + [FIXTURES / "bikeshop_clean.json"]


def rule_dir(rule) -> Path:
    return FIXTURES / rule.id.lower()


def test_something_is_being_checked():
    assert len(RULES) >= 1
    assert len(CLEAN_FILES) >= 2


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_rule_has_both_fixtures(rule):
    assert (rule_dir(rule) / "bad.json").is_file()
    assert (rule_dir(rule) / "clean.json").is_file()


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_rule_fires_on_its_bad_fixture(rule):
    assert rule.check(load_file(rule_dir(rule) / "bad.json"))


@pytest.mark.parametrize("path", CLEAN_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_rule_is_silent_on_every_clean_fixture(rule, path):
    assert rule.check(load_file(path)) == []
