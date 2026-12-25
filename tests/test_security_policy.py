"""SECURITY.md says how to report a vulnerability in private, and the other texts lead to it."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REPORT_FORM = "https://github.com/vetlayer/vetlayer/security/advisories/new"
CONTACT = "hello@vetlayer.dev"


def policy() -> str:
    return " ".join((ROOT / "SECURITY.md").read_text(encoding="utf-8").split())


def test_a_vulnerability_goes_through_githubs_private_reporting():
    text = policy()
    assert REPORT_FORM in text
    assert "private vulnerability reporting" in text
    assert "Security tab" in text and '"Report a vulnerability"' in text
    assert "not in a public issue" in text


def test_the_one_address_is_for_anything_else():
    text = policy()
    assert re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text) == [CONTACT]
    reporting, _, rest = text.partition("## Anything else")
    assert CONTACT not in reporting
    assert CONTACT in rest


def test_it_says_what_helps_in_a_report_and_which_code_it_covers():
    text = policy()
    assert "`vetlayer --version`" in text
    assert "the command you ran" in text
    assert "what happened" in text
    assert "no real key or token" in text
    assert "Findings in unreleased code on `main` are welcome too." in text


def test_it_makes_no_promise_about_which_version_gets_a_fix():
    assert not re.search(r"\b(fix(es|ed)?|latest|older)\b", policy(), re.I)


@pytest.mark.parametrize("word", ["bounty", "reward", "within", "hours", "days", "respond"])
def test_it_promises_no_time_and_no_payment(word):
    assert not re.search(rf"\b{word}\b", policy(), re.I)


def test_contributing_links_to_it_and_gives_no_other_way():
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    match = re.search(r"^## Security\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match
    section = " ".join(match.group(1).split())
    assert "[SECURITY.md](SECURITY.md)" in section
    assert "email" not in section and "docs/security.md" not in section


def test_contributing_names_a_leaked_key_first_and_the_rest_as_unreleased():
    text = " ".join((ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").split())
    leak = text.index("a way for `lint` or `scan` to leak a key")
    assert leak < text.index("the unreleased proxy and guarded writes")
