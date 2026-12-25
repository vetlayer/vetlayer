"""The README, also the PyPI page, says how to install VetLayer and what the release has."""

import re
from pathlib import Path

import pytest
from test_lint_echo import VALUE, lint_url, serving
from test_text_output import BIKESHOP, invoke
from typer.main import get_command

from vetlayer import __version__, scan
from vetlayer.cli import app
from vetlayer.rules import RULE_TOTAL, RULES

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
PIP_LINE = "pip install vetlayer"
UVX_LINE = "uvx vetlayer --version"
REPOSITORY = "https://github.com/vetlayer/vetlayer"
RELEASE_HEADING = f"What {__version__} has"
NOT_RELEASED = "Not released yet:"
POST_LINK = "https://vetlayer.dev/posts/design-rules"
RULES_LINK = "https://vetlayer.dev/rules"
NUMBER_WORDS = {2: "two", 9: "nine", 14: "fourteen"}


def section(heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |^License:|\Z)", README, re.M | re.S)
    assert match, f"README.md has no '## {heading}' section"
    return match.group(1)


def code_blocks(text: str) -> list[str]:
    return re.findall(r"^```[a-z]*\n(.*?)^```", text, re.M | re.S)


def test_the_sections_sit_between_the_opening_and_the_reports():
    order = [
        README.index(m)
        for m in (
            "Everything runs on your machine.",
            f"## {RELEASE_HEADING}",
            "## Install",
            "## Lint a server",
            "## Three real reports",
        )
    ]
    assert order == sorted(order)


def test_the_opening_says_what_is_sent_and_where_it_connects():
    opening = " ".join(README.split("\n## ", 1)[0].split())
    assert "VetLayer sends no telemetry." in opening
    assert (
        "It connects only to the servers you name, with one exception: a scan in which "
        f"{scan.OUTAGE_STREAK} servers in a row cannot be reached may also connect to "
        f"{NUMBER_WORDS[len(scan.CHECK_HOSTS)]} public hosts, to check this machine's own "
        "connection (see [Scanning many servers]"
        f"({REPOSITORY}/blob/main/README.md#scanning-many-servers))."
    ) in opening
    assert opening.endswith("no SDK or exporter is installed, and VetLayer configures none.")
    for claim in ("nothing leaves", "nothing is sent"):
        assert claim not in README.lower(), claim


def test_install_gives_pip_then_uvx_each_in_its_own_code_block():
    blocks = [block.strip() for block in code_blocks(section("Install"))]
    assert blocks == [PIP_LINE, UVX_LINE]
    assert README.count(PIP_LINE) == 1 and README.count(UVX_LINE) == 1


def test_install_says_what_each_line_does_and_which_python():
    text = " ".join(section("Install").split())
    assert "Python 3.12 or later" in text
    assert "installs the `vetlayer` command into the current environment" in text
    assert "runs it with uv, without installing it" in text
    after_uvx = section("Install").split(f"{UVX_LINE}\n```\n", 1)[1]
    assert after_uvx.strip() == "With uv, put `uvx` in front of each command below."


STALE = [
    "2027",
    "not on pypi",
    "git+https",
    "pre-release",
    "not built yet",
    "check back",
    "coming soon",
    "next month",
]


@pytest.mark.parametrize("phrase", STALE)
def test_the_readme_holds_nothing_that_stops_being_true_on_release_day(phrase):
    assert phrase not in " ".join(README.split()).lower()


def years(text: str) -> list[str]:
    """Every `20` and two digits that stand alone, except a count of tools."""
    return re.findall(r"(?<!\d)20\d\d(?!\d| tools)", text)


def test_a_year_stands_only_with_the_reports_of_past_runs():
    reports = section("Three real reports")
    assert years(reports)
    assert years(README.replace(reports, "")) == []


def test_the_year_check_finds_a_year_and_not_another_number():
    assert years("In early 2031, by 2031-03-01, or Q1/2031.") == ["2031"] * 3
    assert years("2000 tools, 53444 entries, 120001 rows") == []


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


def command_names() -> tuple[set[str], set[str]]:
    """The app's commands and command groups: the visible names, then the hidden ones."""
    commands = get_command(app).commands.items()
    return (
        {name for name, command in commands if not command.hidden},
        {name for name, command in commands if command.hidden},
    )


def released_and_not() -> tuple[str, str]:
    """The release section, split at the line that opens the list of what is not released."""
    released, mark, waiting = section(RELEASE_HEADING).partition(f"\n{NOT_RELEASED}\n")
    assert mark, f"the section has no line {NOT_RELEASED!r}"
    return released, waiting


def bullets(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- ")]


def test_the_released_list_is_the_visible_commands_one_bullet_each():
    visible, _ = command_names()
    released, _ = released_and_not()
    starts = [re.match(r"- `vetlayer (\w+)` ", line) for line in bullets(released)]
    assert all(starts)
    assert sorted(start.group(1) for start in starts) == sorted(visible)


def test_the_lint_bullet_says_how_many_rules_run():
    released, _ = released_and_not()
    [bullet] = [line for line in bullets(released) if line.startswith("- `vetlayer lint`")]
    assert bullet.endswith(
        f" It runs {NUMBER_WORDS[len(RULES)]} of the {NUMBER_WORDS[RULE_TOTAL]} rules, "
        "the ones that need only a tool list."
    )


NOT_RELEASED_PARTS = [
    "recording an agent's sessions through a proxy",
    "a report over the recordings",
    "holding writes until a person confirms them",
]


def test_the_parts_that_are_not_released_are_named_in_that_section_only():
    _, waiting = released_and_not()
    lines = [line.removeprefix("- ").rstrip(".") for line in bullets(waiting)]
    assert lines == NOT_RELEASED_PARTS
    assert "`" not in waiting
    assert README.lower().count("released yet") == 1
    for part in NOT_RELEASED_PARTS:
        assert README.count(part) == 1, part


def test_one_line_after_the_list_says_the_code_is_there_and_unsupported():
    _, waiting = released_and_not()
    after = waiting.split(bullets(waiting)[-1], 1)[1].strip()
    assert after == (
        "The code for these is in the package behind hidden commands; it is unfinished and "
        "unsupported, and will change."
    )


def test_the_opening_says_what_the_release_does_and_nothing_else():
    opening = " ".join(README.split("\n## ", 1)[0].split())
    assert "tools" in opening and "design rules" in opening
    for word in ("proxy", "record", "session", "guard", "confirm", "report"):
        assert word not in opening.lower(), word


# Each case that exits 2, with the phrase the README uses for it.
EXIT_2_PHRASES = {
    "unreadable": "the server or file cannot be read",
    "command line": "the command line is wrong",
    "output": "the `--output` file cannot be written",
    "echo": (
        "reply repeats a checked `--header` value (one under a name such as `Authorization`, "
        "or one of 12 characters or more)"
    ),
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


@pytest.mark.parametrize(
    ("header", "code"),
    [
        (f"Authorization: {VALUE[:5]}", 2),
        (f"X-Shop: {VALUE[:12]}", 2),
        (f"X-Shop: {VALUE[:11]}", 0),
    ],
    ids=["short-credential", "plain-12", "plain-11"],
)
def test_a_repeated_header_value_exits_2_as_the_readme_says(header, code):
    tools, name = serving("tool-name", VALUE)
    assert lint_url(tools, name, [header]).exit_code == code


def hidden_names() -> tuple[set[str], set[str]]:
    """The hidden commands of the app, and the hidden options of its visible commands."""
    commands, options = set(), set()

    def visit(group) -> None:
        for name, command in group.commands.items():
            if command.hidden:
                commands.add(name)
                continue
            for parameter in command.params:
                if getattr(parameter, "hidden", False):
                    options.update([*parameter.opts, *parameter.secondary_opts])
            if hasattr(command, "commands"):
                visit(command)

    visit(get_command(app))
    return commands, options


def commands_named(text: str, names: set[str]) -> list[str]:
    """The names that `text` presents as a command: after `vetlayer`, or opening a code span."""
    flat = " ".join(text.split())
    return [
        name
        for name in sorted(names)
        if re.search(rf"\bvetlayer {re.escape(name)}\b", flat, re.I)
        or re.search(rf"`{re.escape(name)}(?=[ `])", flat)
    ]


def options_named(text: str, options: set[str]) -> list[str]:
    return [o for o in sorted(options) if re.search(rf"(?<![\w-]){re.escape(o)}(?![\w-])", text)]


def test_no_hidden_command_and_no_guard_command_is_named_anywhere():
    commands, _ = hidden_names()
    assert commands
    assert commands_named(README, commands | {"guard"}) == []


def test_no_hidden_option_of_a_visible_command_is_named_anywhere():
    _, options = hidden_names()
    assert options and all(option.startswith("-") for option in options)
    assert options_named(README, options) == []


def test_the_option_check_finds_an_option_and_not_a_longer_one():
    assert options_named("`--max-calls 3` and --max-callsign", {"--max-calls"}) == ["--max-calls"]
    assert options_named("`--max-callsign` or `x--max-calls`", {"--max-calls"}) == []


@pytest.mark.parametrize(
    "added",
    [
        "```\nvetlayer report --dir x\n```",
        "    vetlayer report --dir x",
        "Try `vetlayer report` first.",
        "Try [vetlayer report](https://vetlayer.dev).",
        "VetLayer\nreport is the command.",
        "Then run `report --dir x`.",
        "Then run `report`.",
    ],
    ids=["block", "indented", "span", "link", "wrapped", "bare-span", "bare-name"],
)
def test_the_command_check_finds_a_name_in_every_form(added):
    text = "`vetlayer lint` writes a report, `report.json`.\n\n"
    assert commands_named(text, {"report", "guard"}) == []
    assert commands_named(text + added + "\n", {"report", "guard"}) == ["report"]


# --- links: PyPI shows this file, and a relative link leads nowhere there -------------------------


def link_targets(text: str) -> list[str]:
    """Every link and image target: Markdown inline and reference forms, and HTML attributes."""
    inline = re.findall(r"\]\(\s*<?([^)\s>]*)", text)
    reference = re.findall(r"^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)", text, re.M)
    html = re.findall(r"""\b(?:href|src|srcset)\s*=\s*["']?([^"'\s>]*)""", text, re.I)
    return inline + reference + html


def relative_links(text: str) -> list[str]:
    return [target for target in link_targets(text) if not target.startswith("https://")]


def missing_from_the_tree(text: str) -> list[str]:
    """The files and folders that `text` names on the main branch and the tree does not hold."""
    named = re.findall(rf"{re.escape(REPOSITORY)}/(blob|tree)/main/([^\s)#>\"'`]+)", text)
    held = {"blob": Path.is_file, "tree": Path.is_dir}
    return [path for kind, path in named if not held[kind](ROOT / path)]


def test_every_link_in_the_readme_is_absolute():
    assert link_targets(README)
    assert relative_links(README) == []


def test_the_readme_does_not_link_to_the_playbook_page():
    """The page describes a command that is not released."""
    assert (ROOT / "docs" / "playbook.md").is_file()
    assert [target for target in link_targets(README) if "playbook" in target.lower()] == []


def test_every_repository_file_the_readme_links_to_is_in_the_tree():
    assert f"{REPOSITORY}/blob/main/" in README
    assert missing_from_the_tree(README) == []


@pytest.mark.parametrize(
    "link",
    [
        "[a](docs/examples/README.md)",
        "[a](#install)",
        "[a](/docs/x.md)",
        "[a](<docs/x.md>)",
        "![a](docs/x.png)",
        "[a]: docs/x.md",
        '<a href="docs/x.md">a</a>',
        "<img src='docs/x.png'>",
        "[a](http://example.com)",
    ],
)
def test_the_link_check_finds_a_link_that_is_not_absolute(link):
    good = "[a](https://example.com) <a href='https://example.com'>a</a>\n"
    assert relative_links(good) == []
    assert len(relative_links(f"{good}{link}\n")) == 1


def test_the_tree_check_finds_a_missing_file_and_a_folder_linked_as_a_file():
    good = f"[a]({REPOSITORY}/blob/main/README.md#install) [b]({REPOSITORY}/tree/main/docs)"
    assert missing_from_the_tree(good) == []
    bad = f"[a]({REPOSITORY}/blob/main/no-such.md#x) [b]({REPOSITORY}/blob/main/docs)"
    assert missing_from_the_tree(bad) == ["no-such.md", "docs"]


def test_a_file_the_package_does_not_hold_is_linked_to_the_repository():
    """A reader who installed the package has no clone."""
    flat = " ".join(README.split())
    assert "in this repository" not in flat
    assert f"[`examples/bikeshop/`]({REPOSITORY}/tree/main/examples/bikeshop)" in flat
    assert f"[`servers.yaml`]({REPOSITORY}/blob/main/servers.yaml) in the repository" in flat
    clone_line = 'vetlayer lint --stdio "python examples/bikeshop/server.py"'
    assert README.count(clone_line) == 1
    assert f"`{clone_line}` from a clone" in flat


def heading_anchors(markdown: str) -> set[str]:
    """The anchors GitHub gives the headings outside fenced code (a repeated heading gets one)."""
    text = re.sub(r"^```.*?^```", "", markdown, flags=re.M | re.S)
    headings = re.findall(r"^#{1,6} +(.+?) *$", text, re.M)
    return {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}


def dead_anchors(text: str) -> list[str]:
    """The links with an anchor that is not a heading of a Markdown file in this repository."""
    dead = []
    for target in link_targets(text):
        page, mark, anchor = target.partition("#")
        if not mark:
            continue
        path = ROOT / page.removeprefix(f"{REPOSITORY}/blob/main/")
        in_the_tree = page.startswith(f"{REPOSITORY}/blob/main/") and path.is_file()
        if not in_the_tree or anchor not in heading_anchors(path.read_text(encoding="utf-8")):
            dead.append(target)
    return dead


def test_every_link_with_an_anchor_names_a_heading_of_that_file():
    assert any("#" in target for target in link_targets(README))
    assert dead_anchors(README) == []


def test_the_anchor_check_finds_a_missing_heading_and_reads_no_code_block():
    page = f"{REPOSITORY}/blob/main/README.md"
    assert dead_anchors(f"[a]({page}#lint-a-server) [b]({page})") == []
    assert dead_anchors(f"[a]({page}#no-such-heading)") == [f"{page}#no-such-heading"]
    assert dead_anchors("[a](https://example.com/x.md#lint-a-server)") != []
    assert heading_anchors("## What 0.1.0 has\n```\n# comment\n```\n") == {"what-010-has"}
