"""Checks on the published example reports under docs/examples/ and the README that cites them."""

import re
from pathlib import Path

import pytest

from vetlayer.render import Report, to_markdown

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "docs" / "examples"
HOSTS = ["api.githubcopilot.com", "mcp.linear.app", "mcp.stripe.com"]
URLS = [
    "https://api.githubcopilot.com/mcp/",
    "https://mcp.linear.app/mcp",
    "https://mcp.stripe.com",
]
ENV_NAMES = ["GITHUB_MCP_TOKEN", "LINEAR_API_KEY", "STRIPE_MCP_KEY"]
JUDGMENT_WORDS = ["bad", "poor", "sloppy", "bloated", "fails"]

# Token-shaped text that must not appear in any published report.
SECRET_PATTERNS = {
    "github": r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}",
    "linear": r"\blin_(?:api|oauth)_[A-Za-z0-9]+",
    "stripe_key": r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]+",
    "stripe_account": r"\bacct_[A-Za-z0-9]+",
    "bearer": r"\bBearer\b",
    "authorization": r"\bAuthorization\b",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "uuid": r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
}

SAMPLES = {
    "github": "gh" + "p_" + "x" * 36,
    "linear": "lin" + "_api_" + "a1b2c3d4",
    "stripe_key": "sk" + "_live_" + "a1b2c3d4e5",
    "stripe_account": "ac" + "ct_" + "1AbCdEf2",
    "bearer": "Bea" + "rer abc",
    "authorization": "Author" + "ization: x",
    "email": "someone" + "@" + "example.org",
    "uuid": "123e4567" + "-e89b-12d3-" + "a456-426614174000",
}


def _read(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as f:
        return f.read()


def _report(host: str) -> Report:
    return Report.model_validate_json(_read(EXAMPLES / host / "report.json"))


def _all_report_files() -> list[Path]:
    return [EXAMPLES / h / n for h in HOSTS for n in ("report.json", "report.md")]


def test_examples_directory_holds_exactly_the_three_hosts():
    entries = {p.name for p in EXAMPLES.iterdir()}
    assert entries == set(HOSTS) | {"README.md"}
    for host in HOSTS:
        assert (EXAMPLES / host).is_dir()
        assert {p.name for p in (EXAMPLES / host).iterdir()} == {"report.json", "report.md"}


@pytest.mark.parametrize("host", HOSTS)
def test_report_json_is_valid_and_its_summary_matches(host):
    text = _read(EXAMPLES / host / "report.json")
    report = Report.model_validate_json(text)
    s = report.summary
    assert s.findings == len(report.findings)
    for sev in ("critical", "warning", "info"):
        assert getattr(s, sev) == sum(f.severity == sev for f in report.findings)
    assert s.tools >= len(report.tools)
    assert text.isascii()
    assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("host", HOSTS)
def test_report_md_is_the_rendering_of_report_json(host):
    md = _read(EXAMPLES / host / "report.md")
    assert md == to_markdown(_report(host)), (
        f"docs/examples/{host}/report.md no longer matches report.json; "
        "re-run the lint command from docs/examples/README.md"
    )


@pytest.mark.parametrize("name", SECRET_PATTERNS)
def test_secret_pattern_matches_its_sample(name):
    assert re.search(SECRET_PATTERNS[name], SAMPLES[name])


@pytest.mark.parametrize("path", _all_report_files(), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_no_token_shaped_text_in_reports(path):
    text = _read(path)
    for name, pattern in SECRET_PATTERNS.items():
        assert not re.search(pattern, text), f"{name} pattern matched in {path.name}"


def _section(readme: str) -> str:
    m = re.search(r"^## Three real reports\n(.*?)(?=^## |^Status:|\Z)", readme, re.M | re.S)
    assert m, "README.md has no '## Three real reports' section"
    return m.group(1)


@pytest.mark.parametrize("host", HOSTS)
def test_readme_section_links_and_numbers(host):
    section = _section(_read(ROOT / "README.md"))
    for name in ("report.json", "report.md"):
        link = f"](docs/examples/{host}/{name})"
        assert link in section
        assert (ROOT / "docs" / "examples" / host / name).is_file()
    rows = [line for line in section.splitlines() if f"docs/examples/{host}/" in line]
    assert len(rows) == 1
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    tools, critical, warning = (int(c) for c in cells[1:4])
    s = _report(host).summary
    assert (tools, critical, warning) == (s.tools, s.critical, s.warning)


def test_examples_readme_content():
    text = _read(EXAMPLES / "README.md")
    for url in URLS:
        assert url in text
    assert "2026-12-23" in text
    assert "read-only" in text
    for name in ENV_NAMES:
        assert f"${name}" in text
        assert not re.search(rf"(?<!\$){name}", text)
        assert not re.search(rf"\$?{name}\s*=", text)


@pytest.mark.parametrize("readme", [ROOT / "README.md", EXAMPLES / "README.md"], ids=str)
def test_readmes_have_no_judgment_words_or_em_dashes(readme):
    text = _read(readme)
    assert "\u2014" not in text
    for word in JUDGMENT_WORDS:
        assert not re.search(rf"\b{word}\b", text, re.I), word
