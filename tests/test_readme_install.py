"""The README says how to install and run VetLayer today, and what exists."""

import re
from pathlib import Path

from test_lint_echo import VALUE, lint_url, serving
from test_text_output import BIKESHOP, invoke

from vetlayer.cli import app

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
UVX_LINE = "uvx --from git+https://github.com/vetlayer/vetlayer vetlayer --version"
PIP_LINE = "pip install git+https://github.com/vetlayer/vetlayer"
POST_LINK = "https://vetlayer.dev/posts/design-rules"
RULES_LINK = "https://vetlayer.dev/rules"


def section(heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |^Status:|\Z)", README, re.M | re.S)
    assert match, f"README.md has no '## {heading}' section"
    return match.group(1)


def code_blocks(text: str) -> list[str]:
    return re.findall(r"^```[a-z]*\n(.*?)^```", text, re.M | re.S)


def test_the_sections_sit_between_the_opening_and_the_reports():
    order = [
        README.index(m)
        for m in (
            "Everything runs on your machine.",
            "## Install",
            "## Lint a server",
            "## Three real reports",
        )
    ]
    assert order == sorted(order)


def test_install_gives_the_two_lines_each_in_its_own_code_block():
    blocks = [block.strip() for block in code_blocks(section("Install"))]
    assert blocks == [UVX_LINE, PIP_LINE]
    assert README.count(UVX_LINE) == 1 and README.count(PIP_LINE) == 1


def test_install_says_what_is_true_today():
    text = " ".join(section("Install").split())
    assert "not on PyPI yet" in text
    assert "Python 3.12 or later" in text
    assert "runs it with uv, without installing it" in text
    assert "installs the `vetlayer` command into the current environment" in text


def test_lint_a_server_shows_the_three_sources():
    blocks = [block.strip() for block in code_blocks(section("Lint a server"))]
    assert 'vetlayer lint --stdio "python server.py"' in blocks
    url_line = "vetlayer lint --url https://your-server.example/mcp"
    assert f'{url_line} --header "Authorization: Bearer $TOKEN"' in blocks
    assert "vetlayer lint --file tools-list.json" in blocks


def test_lint_a_server_describes_the_exit_codes_formats_and_verbose():
    text = " ".join(section("Lint a server").split())
    assert "1 when a finding is critical" in text
    assert "`--fail-on warning` makes a warning count too" in text
    for word in ("`--format json`", "`markdown`", "`html`", "`--output`", "`--verbose`"):
        assert word in text, word


def test_the_text_sample_matches_the_real_output_line_by_line():
    sample = next(b for b in code_blocks(section("Lint a server")) if "bikeshop: 9 tools" in b)
    wanted = [line for line in sample.splitlines() if line != "..."]
    assert wanted[0] == "bikeshop: 9 tools"
    assert "..." in sample.splitlines()
    real = iter(invoke("lint", "--file", str(BIKESHOP)).stdout.splitlines())
    for line in wanted:
        assert any(line == candidate for candidate in real), line


def test_the_post_is_linked_once_and_the_rules_page_is_named():
    assert README.count(POST_LINK) == 1
    assert README.count(RULES_LINK + " ") + README.count(RULES_LINK + ".") >= 1
    assert "The fourteen rules are explained in the post" in " ".join(README.split())


def status_commands(text: str) -> tuple[set[str], set[str]]:
    """The command names of the status sentence: those that work today, those not built yet."""
    status = " ".join(text[text.index("Status:") :].split())
    works = re.search(r"((?:`vetlayer \w+`(?:, | and )?)+) work today", status)
    waits = re.search(r"((?:`vetlayer \w+`(?:, | and )?)+) are not built yet", status)
    assert works and waits
    return (
        set(re.findall(r"`vetlayer (\w+)`", works.group(1))),
        set(re.findall(r"`vetlayer (\w+)`", waits.group(1))),
    )


def test_the_status_sentence_names_exactly_the_commands_that_exist():
    built = {
        command.name or command.callback.__name__
        for command in app.registered_commands
        if not command.hidden
    }
    promised = set(re.findall(r"`vetlayer (\w+)`", README.split("\n## ", 1)[0]))
    works, waits = status_commands(README)
    status = " ".join(README[README.index("Status:") :].split())
    assert works == built
    assert waits == promised - built
    assert "Status: pre-release. The design rules are published first; the tools follow." in status
    assert "Watch this repository or check back in early 2027." in status


# Each case that exits 2, with the phrase the README uses for it.
EXIT_2_PHRASES = {
    "unreadable": "the server or file cannot be read",
    "command line": "the command line is wrong",
    "output": "the `--output` file cannot be written",
    "echo": "reply repeats a `--header` value",
}


def exit_2_runs(tmp_path):
    """Each case that exits 2, run through the CLI: the result of each, by case."""
    tools, name = serving("tool-name", VALUE)
    return {
        "unreadable": invoke("lint", "--file", str(tmp_path / "missing.json")),
        "command line": invoke("lint", "--file", str(BIKESHOP), "--no-such-option"),
        "two sources": invoke("lint", "--file", str(BIKESHOP), "--stdio", "python x.py"),
        "verbose with json": invoke(
            "lint", "--file", str(BIKESHOP), "--verbose", "--format", "json"
        ),
        "output": invoke(
            "lint", "--file", str(BIKESHOP), "--output", str(tmp_path / "no" / "dir" / "r.txt")
        ),
        "echo": lint_url(tools, name, [f"X-Api-Key: {VALUE}"]),
    }


def test_every_case_that_exits_2_is_named_in_the_readme(tmp_path):
    for case, result in exit_2_runs(tmp_path).items():
        assert result.exit_code == 2, case
    text = " ".join(section("Lint a server").split())
    for case, phrase in EXIT_2_PHRASES.items():
        assert phrase in text, case


def hidden_command_problems(text: str, hidden: list[str]) -> list[str]:
    """Where `text` presents a hidden command as usable.

    The rule: a hidden command is not in the part of the status sentence before "work today",
    not in a fenced code block or an indented command line, and, if the README names it at
    all, it is named in the "not built yet" part.
    """
    works, waits = status_commands(text)
    blocks = "\n".join(code_blocks(text))
    indented = "\n".join(line for line in text.splitlines() if re.match(r"(?: {4}|\t)\S", line))
    problems = []
    for name in hidden:
        usage = f"vetlayer {name}"
        if name in works:
            problems.append(f"{name}: listed as working today")
        if usage in blocks or usage in indented:
            problems.append(f"{name}: shown in a code block or an indented line")
        if f"`{usage}`" in text and name not in waits:
            problems.append(f"{name}: named but not in the 'not built yet' part")
    return problems


def test_a_hidden_command_is_not_presented_as_usable():
    hidden = [
        command.name or command.callback.__name__
        for command in app.registered_commands
        if command.hidden
    ]
    assert hidden_command_problems(README, hidden) == []


def test_the_hidden_command_rule_passes_for_commands_the_readme_only_promises():
    assert hidden_command_problems(README, ["report", "proxy", "guard", "reindex"]) == []


def test_the_hidden_command_rule_fails_on_a_code_block_a_moved_name_and_a_silent_name():
    in_block = README.replace("```\n", "```\nvetlayer report --dir x\n", 1)
    assert hidden_command_problems(in_block, ["report"]) == [
        "report: shown in a code block or an indented line"
    ]
    indented = README.replace("Status:", "    vetlayer proxy --stdio x\n\nStatus:", 1)
    assert hidden_command_problems(indented, ["proxy"]) == [
        "proxy: shown in a code block or an indented line"
    ]
    moved = README.replace("`vetlayer lint` and", "`vetlayer report`, `vetlayer lint` and", 1)
    assert "report: listed as working today" in hidden_command_problems(moved, ["report"])
    mentioned = README.replace("License:", "Try `vetlayer reindex` first.\n\nLicense:", 1)
    assert hidden_command_problems(mentioned, ["reindex"]) == [
        "reindex: named but not in the 'not built yet' part"
    ]
