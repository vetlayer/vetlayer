"""Checks on the published example reports under docs/examples/ and the README that cites them."""

import re
from pathlib import Path

import anyio
import pytest
from url_servers import GENEROUS_TIMEOUT_S, stub_server

from vetlayer.render import Report, to_markdown
from vetlayer.surface import read_url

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
KEY_SENTENCE = "Each run used a key with the narrowest scope the vendor's dashboard offered."
LINT_SENTENCE = (
    "A lint run connects, asks for the tool list and disconnects. It never calls a tool."
)
EXAMPLES_URL = "https://github.com/vetlayer/vetlayer/blob/main/docs/examples"
POINTER_SENTENCE = (
    "The exact request sequence is in "
    f"[docs/examples/README.md]({EXAMPLES_URL}/README.md#the-keys)."
)
READ_ONLY_KEY_CLAIMS = [r"read-only key", r"key was read-only", r"keys were read-only"]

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
    m = re.search(r"^## Three real reports\n(.*?)(?=^## |^License:|\Z)", readme, re.M | re.S)
    assert m, "README.md has no '## Three real reports' section"
    return m.group(1)


@pytest.mark.parametrize("host", HOSTS)
def test_readme_section_links_and_numbers(host):
    section = _section(_read(ROOT / "README.md"))
    for name in ("report.json", "report.md"):
        link = f"]({EXAMPLES_URL}/{host}/{name})"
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
    assert KEY_SENTENCE in text
    for name in ENV_NAMES:
        assert f"${name}" in text
        assert not re.search(rf"(?<!\$){name}", text)
        assert not re.search(rf"\$?{name}\s*=", text)


def test_examples_readme_says_how_the_reports_follow_the_rules():
    text = _read(EXAMPLES / "README.md")
    for phrase in [
        "a sample of the public MCP registry",
        "recomputed on 2026-12-24",
        "reported by R9 as a warning",
    ]:
        assert phrase in text


@pytest.mark.parametrize("host", HOSTS)
def test_no_r11_finding_on_a_tool_whose_idempotent_hint_is_true(host):
    r = _report(host)
    idempotent = {t.name for t in r.tools if t.annotations and t.annotations.idempotent_hint}
    assert {f.tool for f in r.findings if f.rule == "R11"}.isdisjoint(idempotent)


def _what_is_here() -> str:
    m = re.search(r"^## What is here\n(.*?)(?=^## )", _read(EXAMPLES / "README.md"), re.M | re.S)
    assert m, "docs/examples/README.md has no '## What is here' section"
    return m.group(1)


def test_what_is_here_says_what_the_reports_hold():
    text = _what_is_here()
    assert "no tool descriptions" not in text
    assert "no schemas" not in text
    assert "does not repeat the descriptions" not in text
    for phrase in [
        "the same report `vetlayer lint --format json` prints",
        "name and version as the server reported them",
        "for each tool its name, description, parameters and annotation hints as served",
        "cut to fixed limits",
        "each once, in `findings`, naming its tool, with its fix and its evidence",
        "no raw schemas",
        "`report.md` opens with the counts, a table of the fourteen rules and where to start",
        "each row shows the start of the tool's description, or the parameter for R6 and R7, "
        "cut at 160 characters",
    ]:
        assert phrase in text, phrase


@pytest.mark.parametrize("readme", [ROOT / "README.md", EXAMPLES / "README.md"], ids=str)
def test_readmes_have_no_judgment_words_or_em_dashes(readme):
    text = _read(readme)
    assert "\u2014" not in text
    for word in JUDGMENT_WORDS:
        assert not re.search(rf"\b{word}\b", text, re.I), word


PARAGRAPH_STARTS = {
    "api.githubcopilot.com": "**GitHub.**",
    "mcp.linear.app": "**Linear.**",
    "mcp.stripe.com": "**Stripe.**",
}
TABLE_HEADER = "| Server | Tools | Critical | Warning | Report |"
BANNED_PHRASES = ["take no confirmation", "without a confirmation step", "two requests"]


def _paragraph(host: str) -> str:
    section = _section(_read(ROOT / "README.md"))
    for block in re.split(r"\n\s*\n", section):
        if block.startswith(PARAGRAPH_STARTS[host]):
            return block
    raise AssertionError(f"no paragraph starting {PARAGRAPH_STARTS[host]}")


def _count(report: Report, rule: str, severity: str | None = None) -> int:
    return sum(
        f.rule == rule and (severity is None or f.severity == severity) for f in report.findings
    )


def _paragraph_numbers(host: str) -> list[int]:
    text = re.sub(r"`[^`]*`", "", _paragraph(host))
    text = re.sub(r"\]\([^)]*\)", "]", text)
    return [int(n) for n in re.findall(r"\b\d+\b", text)]


def _linear_destructive_tools(r: Report) -> list[str | None]:
    return [
        f.tool
        for f in r.findings
        if f.rule == "R9" and '"destructiveHint" in its annotations' in f.message
    ]


def _linear_destructive_idempotent(r: Report) -> int:
    idempotent = {t.name for t in r.tools if t.annotations and t.annotations.idempotent_hint}
    return sum(tool in idempotent for tool in _linear_destructive_tools(r))


def _expected_numbers(host: str) -> list[int]:
    from vetlayer.rules import r3, r5

    r = _report(host)
    tools = r.summary.tools
    budget = r3.CRITICAL_OVER
    if host == "api.githubcopilot.com":
        return [tools, budget, _count(r, "R9"), _count(r, "R5", "warning"), r5.MIN_WORDS]
    if host == "mcp.linear.app":
        return [
            tools,
            budget,
            len(_linear_destructive_tools(r)),
            _count(r, "R9"),
            _linear_destructive_idempotent(r),
            len(_linear_destructive_tools(r)),
            _count(r, "R5", "warning"),
            r5.MIN_WORDS,
            _count(r, "R6"),
        ]
    return [
        tools,
        budget,
        r.summary.warning,
        _count(r, "R6"),
        _count(r, "R5", "warning"),
        r5.MIN_WORDS,
    ]


@pytest.mark.parametrize("host", HOSTS)
def test_paragraph_numbers_match_the_report(host):
    assert _paragraph_numbers(host) == _expected_numbers(host)


def test_paragraph_comparisons_hold():
    from vetlayer.rules import r3

    budget = r3.CRITICAL_OVER
    assert _report("mcp.linear.app").summary.tools > 5 * budget
    assert 1.8 * budget <= _report("api.githubcopilot.com").summary.tools < 2 * budget
    assert _report("mcp.stripe.com").summary.tools <= budget


def _tools_with(report: Report, rule: str) -> set[str | None]:
    return {f.tool for f in report.findings if f.rule == rule}


@pytest.mark.parametrize("host", ["api.githubcopilot.com", "mcp.linear.app"])
def test_tools_without_confirmation_are_the_tools_without_idempotency_key(host):
    r = _report(host)
    idempotent = {t.name for t in r.tools if t.annotations and t.annotations.idempotent_hint}
    assert _tools_with(r, "R9") - idempotent == _tools_with(r, "R11")


def test_linear_paragraph_ties_idempotent_hint_to_the_r11_findings():
    r = _report("mcp.linear.app")
    assert "`idempotentHint`" in _paragraph("mcp.linear.app")
    assert _count(r, "R11") == _count(r, "R9") - _linear_destructive_idempotent(r)


def test_linear_write_findings_name_the_destructive_hint():
    r = _report("mcp.linear.app")
    r9 = [f for f in r.findings if f.rule == "R9"]
    assert r9
    assert all('"destructiveHint" in its annotations' in f.message for f in r9)


def test_stripe_critical_finding_and_free_form_parameters():
    r = _report("mcp.stripe.com")
    critical = [f for f in r.findings if f.severity == "critical"]
    assert [(f.rule, f.tool) for f in critical] == [("R9", "send_stripe_feedback")]
    r6 = [f for f in r.findings if f.rule == "R6"]
    assert r6
    assert all('parameter "parameters" is a free-form object' in f.message for f in r6)
    assert len(r6) == 2


def test_stripe_general_write_tool_is_a_write_that_has_a_confirmation_parameter():
    r = _report("mcp.stripe.com")
    assert "stripe_api_write" in _tools_with(r, "R11")
    assert "stripe_api_write" not in _tools_with(r, "R9")
    assert _tools_with(r, "R9") == {"send_stripe_feedback"}
    names = [t if isinstance(t, str) else t.name for t in r.tools]
    assert not [n for n in names if re.search("propose|confirm", n, re.I)]


def test_readme_table_header_is_pinned():
    section = _section(_read(ROOT / "README.md"))
    header = next(line for line in section.splitlines() if line.startswith("| Server"))
    assert header == TABLE_HEADER


def test_prose_leads_with_the_definitions_sentence():
    assert (
        "Every finding below is about the tool definitions a server lists "
        "(names, descriptions, parameters), not about what happens when a tool is called."
    ) in _section(_read(ROOT / "README.md"))


@pytest.mark.parametrize("phrase", BANNED_PHRASES)
def test_prose_does_not_claim_runtime_behaviour(phrase):
    for text in (_section(_read(ROOT / "README.md")), _read(EXAMPLES / "README.md")):
        assert phrase not in text.lower()


def test_examples_readme_names_every_registered_rule():
    from vetlayer.rules import RULES

    text = _read(EXAMPLES / "README.md")
    listed = re.search(r"static rules: ([^\n]*?)\.(?:\s|$)", text)
    assert listed, "no 'static rules:' sentence"
    for rule in RULES:
        assert re.search(rf"\b{rule.id}\b", listed.group(1)), rule.id


README_TEXT = {"top": ROOT / "README.md", "examples": EXAMPLES / "README.md"}


@pytest.mark.parametrize("which", README_TEXT)
def test_key_wording_is_the_scope_statement_and_makes_no_read_only_claim(which):
    text = _read(README_TEXT[which])
    assert KEY_SENTENCE + " " + LINT_SENTENCE in text
    for claim in READ_ONLY_KEY_CLAIMS:
        assert not re.search(claim, text, re.I), claim


def test_the_top_readme_points_at_the_request_sequence_and_the_anchor_exists():
    assert POINTER_SENTENCE in _read(ROOT / "README.md")
    headings = re.findall(r"^#+ (.*)$", _read(EXAMPLES / "README.md"), re.M)
    anchors = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in headings}
    assert "the-keys" in anchors


def test_the_examples_page_lists_the_request_sequence_after_the_two_sentences():
    text = _read(EXAMPLES / "README.md")
    assert LINT_SENTENCE + " In detail, the handshake starts with a `server/discover` probe" in text
    assert (
        "A server that answers the probe with a current protocol version gets nothing more" in text
    )


def _keys_section() -> str:
    match = re.search(r"^## The keys\n(.*?)(?=^## |\Z)", _read(EXAMPLES / "README.md"), re.M | re.S)
    assert match, "the examples page has no '## The keys' section"
    return match.group(1)


def test_the_keys_section_says_a_repeated_header_value_means_no_report():
    text = " ".join(_keys_section().split())
    assert (
        "The key is sent only to the server named in `--url`; it is not printed, logged or "
        "written to the report. Lint checks a header by its name: `Authorization`, "
        "`Proxy-Authorization`, `Cookie` and any header whose name contains `key`, `token`, "
        "`secret`, `auth` or `password`, in any letter case, are always checked, and any other "
        "header is checked when its value has 12 characters or more. If the server's reply "
        "repeats a checked `--header` value, or any 12 characters in a row of it, lint prints an "
        "error and no report."
    ) in text


ADOPTED_PROBE = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}


@pytest.mark.parametrize(
    "probe",
    ["error", "http-404", "adopted"],
    ids=["probe-error", "probe-http-404", "probe-adopted"],
)
@pytest.mark.parametrize("sessions", [False, True], ids=["no-session", "session"])
def test_the_keys_section_names_every_request_a_read_sends(probe, sessions):
    with stub_server("pages") as stub:
        stub.discover_status = 404 if probe == "http-404" else None
        stub.discover_result = ADOPTED_PROBE if probe == "adopted" else None
        stub.sessions = sessions
        stub.page_count = 2
        sent = [("Authorization", "Bearer placeholder")]
        anyio.run(
            lambda: read_url(f"{stub.origin}/mcp", headers=sent, timeout_s=GENEROUS_TIMEOUT_S)
        )
        methods = set(stub.methods)
        verbs = {verb for verb, _, _ in stub.requests} - {"POST"}
        carried = [dict(headers).get("Authorization") for _, _, headers in stub.requests]
    assert {"server/discover", "tools/list"} <= methods
    if probe == "adopted":
        assert not {"initialize", "notifications/initialized"} & methods
    else:
        assert {"initialize", "notifications/initialized"} <= methods
    assert carried and all(value == "Bearer placeholder" for value in carried)
    section = _keys_section()
    for method in methods:
        assert f"`{method}`" in section, method
    for verb in verbs:
        assert f"`{verb}`" in section, verb
    # A server that adopts the probe never issues a session id, so there is nothing to delete.
    assert ("DELETE" in verbs) is (sessions and probe != "adopted")


def test_no_published_text_says_lint_only_calls_some_methods():
    paths = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "servers.yaml"]
    paths += [p for top in ("docs", "vetlayer") for p in (ROOT / top).rglob("*") if p.is_file()]
    for path in paths:
        if path.suffix in (".py", ".md", ".yaml", ".json", ".txt", ""):
            assert "only calls" not in path.read_text(encoding="utf-8"), path


def _tool_names(report: Report) -> set[str]:
    return {t if isinstance(t, str) else t.name for t in report.tools}


def _bullet(text: str, start: str) -> str:
    m = re.search(rf"^- {re.escape(start)}.*$", text, re.M)
    assert m, start
    return m.group(0)


LISTED_UNCOUNTED = {"fork_repository", "request_copilot_review"}


def test_uncounted_tools_named_on_the_page_are_listed_and_have_no_write_finding():
    text = _read(EXAMPLES / "README.md")
    bullet = _bullet(text, "The write rules")
    reports = {host: _report(host) for host in HOSTS}
    named = [
        name
        for name in re.findall(r"`([A-Za-z_]+)`", bullet)
        if any(name in _tool_names(report) for report in reports.values())
    ]
    assert LISTED_UNCOUNTED <= set(named)
    for name in named:
        for report in reports.values():
            if name in _tool_names(report):
                assert name not in _tools_with(report, "R9") | _tools_with(report, "R11"), name
    for counted in ("merge_pull_request", "push_files", "RestoreIssue", "RunAutomation"):
        assert counted not in bullet
    assert "stripe_api_write" not in bullet


def test_quoted_read_write_counts_appear_in_an_r2_message():
    text = _read(EXAMPLES / "README.md")
    quoted = re.findall(
        r"\b\d+ tools look like reads and \d+ (?:looks? like a write|look like writes)\b", text
    )
    assert quoted
    messages = [f.message for h in HOSTS for f in _report(h).findings if f.rule == "R2"]
    for q in quoted:
        assert any(q in m for m in messages), q


def test_examples_readme_does_not_say_annotations_are_unread():
    text = _read(EXAMPLES / "README.md")
    assert "does not read tool annotations" not in text
    assert "yet, and it cannot tell" not in text
    assert "Write detection reads a tool's annotations first" in text
    assert "vetlayer/rules/words.py" in text
    assert "calibrated on these three servers" in text


def test_examples_readme_names_the_commit_the_runs_were_made_at():
    text = _read(EXAMPLES / "README.md")
    assert "at commit `e7f60d1`" in text
    assert "added these files" not in text


def test_uncounted_tools_sentence_gives_examples_and_not_a_complete_list():
    bullet = _bullet(_read(EXAMPLES / "README.md"), "The write rules")
    assert "that leaves out, for example, `fork_repository`" in bullet


def _all_findings(report: Report):
    yield from report.findings


def check_findings_carry_fix_and_evidence(report: Report) -> None:
    from vetlayer.rules.words import WRITE_WORDS

    tools = {t.name: t for t in report.tools}
    for found in _all_findings(report):
        where = f"{found.rule} {found.tool}"
        assert found.fix, where
        assert found.evidence, where
        for item in found.evidence:
            if item.start is None:
                continue
            owner = tools[item.tool or found.tool]
            if item.field == "name":
                text = owner.name
            elif item.field == "description":
                text = owner.description
            else:
                text = next(p.description for p in owner.parameters if p.name == item.parameter)
            assert 0 <= item.start < item.end <= len(text), where
            if found.rule in ("R9", "R11") and item.field == "name":
                sliced = text[item.start : item.end].lower()
                assert sliced == "write" or any(w in sliced for w in WRITE_WORDS), (where, sliced)


def check_report_is_as_written(text: str) -> None:
    from vetlayer.report_json import report_json

    assert report_json(Report.model_validate_json(text)) == text


@pytest.mark.parametrize("host", HOSTS)
def test_report_json_is_byte_for_byte_what_the_tool_writes(host):
    check_report_is_as_written(_read(EXAMPLES / host / "report.json"))


@pytest.mark.parametrize("host", HOSTS)
def test_every_finding_has_a_fix_and_evidence_that_indexes_the_held_text(host):
    check_findings_carry_fix_and_evidence(_report(host))


def test_the_readmes_say_that_linears_report_was_recomputed_and_not_that_nothing_changed():
    examples, top = _read(EXAMPLES / "README.md"), _read(ROOT / "README.md")
    assert "the findings are the same" not in top
    assert "Linear's report was recomputed from its saved tool list" in top
    first, _, rest = examples.partition("The findings follow the rules at commit `d6f40b3`")
    assert "public MCP registry" not in first and "public MCP registry" in rest


def test_the_readmes_say_the_wording_was_changed_after_the_runs_and_use_the_new_words():
    examples = _read(EXAMPLES / "README.md")
    words = "(the messages of R2, R3 and R4, and the evidence note of R2)"
    assert f"the wording of some findings {words} was changed" in examples
    assert "no new run and no change in what was found" in examples
    top = _read(ROOT / "README.md")
    assert "17 tools that look like writes have no confirmation parameter" in top
    assert "17 write tools" not in top and "The general write tool" not in top
    assert "nothing was edited" not in top
    assert "wording of some findings was changed" in top
