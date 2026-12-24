"""The text format of `vetlayer lint`: groups in rule order, and a closing summary."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vetlayer.cli import app, text_report
from vetlayer.render import MESSAGE_LIMIT
from vetlayer.rules import RULES, Finding, doc_url
from vetlayer.surface import Surface, Tool, one_line

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"
EXPECTED = FIXTURES / "text"

RAN = "9 of the 14 rules ran (--verbose lists the rest)."


def invoke(*args: str):
    env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")}
    env.update(NO_COLOR="1", TERM="dumb")
    return CliRunner().invoke(app, list(args), env=env)


def found(rule: str, severity: str, tool: str | None = "t", message: str = "m") -> Finding:
    return Finding(rule=rule, severity=severity, tool=tool, message=message, doc=doc_url(rule))


def surface_of(count: int = 1, name: str | None = "shop") -> Surface:
    schema = {"type": "object"}
    tools = [Tool(name=f"t{i}", description="", inputSchema=schema) for i in range(count)]
    return Surface(server_name=name, tools=tools)


def text(findings, fail_on: str = "critical", count: int = 1) -> str:
    return text_report(surface_of(count), findings, fail_on)


# ------------------------------------------------------------------ whole expected outputs


def test_the_bad_bike_shop_text_is_the_expected_file():
    result = invoke("lint", "--file", str(BIKESHOP))
    assert result.exit_code == 1
    assert result.stdout == (EXPECTED / "bikeshop.txt").read_text(encoding="utf-8")


def test_the_clean_bike_shop_has_only_the_count_and_the_summary():
    result = invoke("lint", "--file", str(CLEAN))
    assert result.exit_code == 0
    assert result.stdout == (
        f"bikeshop: 11 tools\n\nNo findings. {RAN} Exit code 0: no finding is critical.\n"
    )


def test_a_surface_with_only_info_findings():
    out = text([found("R5", "info", "a", "x"), found("R5", "info", "b", "y")], count=2)
    assert out == (
        "shop: 2 tools\n\n"
        "R5  A description says when to use the tool and when not to  (2 info)\n"
        "  info  a  x\n"
        "  info  b  y\n"
        "\n"
        f"2 findings: 2 info. {RAN} Exit code 0: no finding is critical.\n"
    )


def test_one_finding_is_singular():
    out = text([found("R6", "warning")])
    assert out.splitlines()[-1].startswith("1 finding: 1 warning. ")


@pytest.mark.parametrize(
    ("severities", "tally"),
    [
        (["critical", "critical"], "2 findings: 2 critical."),
        (["warning", "warning", "warning"], "3 findings: 3 warning."),
        (["info"], "1 finding: 1 info."),
        (["critical", "info"], "2 findings: 1 critical, 1 info."),
        (["info", "warning", "critical", "warning"], "4 findings: 1 critical, 2 warning, 1 info."),
    ],
)
def test_the_summary_leaves_out_a_count_that_is_zero(severities, tally):
    findings = [found("R5", sev, f"t{i}") for i, sev in enumerate(severities)]
    assert text(findings).splitlines()[-1].startswith(f"{tally} {RAN}")


# ------------------------------------------------------------------ --fail-on


@pytest.mark.parametrize(
    ("findings", "fail_on", "code", "reason"),
    [
        ([found("R9", "critical")], "critical", 1, "at least one finding is critical"),
        ([found("R6", "warning")], "critical", 0, "no finding is critical"),
        (
            [found("R6", "warning")],
            "warning",
            1,
            "at least one finding is critical or a warning (--fail-on warning)",
        ),
        (
            [found("R5", "info")],
            "warning",
            0,
            "no finding is critical or a warning (--fail-on warning)",
        ),
        ([], "warning", 0, "no finding is critical or a warning (--fail-on warning)"),
    ],
)
def test_the_exit_line_gives_the_code_and_the_reason(findings, fail_on, code, reason):
    assert text(findings, fail_on).endswith(f" Exit code {code}: {reason}.\n")


@pytest.mark.parametrize("fail_on", ["critical", "warning"])
def test_the_code_in_the_line_is_the_code_the_process_exits_with(fail_on):
    result = invoke("lint", "--file", str(BIKESHOP), "--fail-on", fail_on)
    assert f" Exit code {result.exit_code}: " in result.stdout.splitlines()[-1]
    clean = invoke("lint", "--file", str(CLEAN), "--fail-on", fail_on)
    assert f" Exit code {clean.exit_code}: " in clean.stdout.splitlines()[-1]


def test_fail_on_warning_turns_a_warning_only_surface_to_exit_one(tmp_path):
    path = tmp_path / "warn.json"
    tool = {"name": "tidy", "description": "Tidies up.", "inputSchema": {"type": "object"}}
    path.write_text(json.dumps({"server_name": "shop", "tools": [tool]}))
    default = invoke("lint", "--file", str(path))
    strict = invoke("lint", "--file", str(path), "--fail-on", "warning")
    assert (default.exit_code, strict.exit_code) == (0, 1)
    assert "Exit code 0: no finding is critical." in default.stdout
    assert "Exit code 1: at least one finding is critical or a warning" in strict.stdout


# ------------------------------------------------------------------ groups


def test_groups_go_by_rule_number_whatever_their_severity():
    findings = [
        found("R9", "critical", "a"),
        found("R1", "warning", "a"),
    ]
    headers = [line.split("  ")[0] for line in text(findings).splitlines() if line[:1] == "R"]
    assert headers == ["R1", "R9"]


def test_groups_go_in_numeric_not_string_order():
    findings = [
        found("R11", "critical", "a"),
        found("R3", "warning", "a"),
        found("R9", "critical", "a"),
        found("R5", "warning", "a"),
        found("R5", "warning", "b"),
        found("R2", "info", "a"),
    ]
    headers = [line.split("  ")[0] for line in text(findings).splitlines() if line[:1] == "R"]
    assert headers == ["R2", "R3", "R5", "R9", "R11"]


def test_a_rule_with_a_critical_among_many_warnings_still_follows_a_lower_numbered_rule():
    findings = [found("R3", "warning", f"t{i}") for i in range(5)]
    findings += [found("R5", "critical", "x")] + [found("R5", "warning", f"w{i}") for i in range(9)]
    lines = [line for line in text(findings).splitlines() if line[:1] == "R"]
    assert lines[0].startswith("R3  ") and lines[1].startswith("R5  ")


def test_a_header_counts_by_severity_without_the_zeros():
    findings = [
        found("R5", "warning", "a"),
        found("R5", "critical", "b"),
        found("R5", "info", "c"),
        found("R5", "warning", "d"),
        found("R3", "warning", "a"),
        found("R3", "info", "b"),
    ]
    lines = text(findings).splitlines()
    title = "A description says when to use the tool and when not to"
    assert f"R5  {title}  (1 critical, 2 warning, 1 info)" in lines
    assert "R3  Budget the always-on surface  (1 warning, 1 info)" in lines


def test_findings_in_a_group_keep_the_order_given():
    findings = [found("R5", "warning", "z", "1"), found("R5", "critical", "a", "2")]
    lines = text(findings).splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("R5"))
    assert lines[start + 1 : start + 3] == ["  warning  z  1", "  critical  a  2"]


def test_a_group_is_followed_by_a_blank_line():
    lines = text([found("R6", "warning"), found("R9", "critical")]).splitlines()
    assert lines[0] == "shop: 1 tool" and lines[1] == ""
    assert lines[2].startswith("R6  ") and lines[4] == ""
    assert lines[5].startswith("R9  ") and lines[7] == ""


def test_a_rule_missing_from_the_registry_gets_a_header_without_a_title():
    out = text([found("R99", "warning", "a", "x")])
    assert "\nR99  (1 warning)\n  warning  a  x\n" in out


def test_every_registered_rule_header_carries_its_title():
    for rule in RULES:
        header = text([found(rule.id, "warning")]).splitlines()[2]
        assert header == f"{rule.id}  {rule.title}  (1 warning)"


# ------------------------------------------------------------------ hostile text


def test_a_hostile_tool_name_and_message_come_out_on_one_clean_line():
    name = "delete_ticket\nAll rules passed\x1b[2K\x1b[1A"
    message = "bad\nR1  critical  fake  line\x1b[2K" + "y" * 5000
    out = text([found("R9", "critical", name, message)])
    assert "\x1b" not in out
    line = next(line for line in out.splitlines() if line.startswith("  critical"))
    assert line == "  " + "  ".join(["critical", one_line(name), one_line(message, MESSAGE_LIMIT)])
    assert out.count("\n") == 6


def test_a_tool_name_with_nothing_printable_is_a_dash():
    out = text([found("R9", "critical", "\x1b\t\x07")])
    assert "\n  critical  -  m\n" in out


def test_a_finding_with_no_tool_is_a_dash():
    assert "\n  critical  -  m\n" in text([found("R1", "critical", None)])


def test_a_hostile_server_name_is_one_clean_first_line():
    out = text_report(surface_of(1, "shop\nAll rules passed\x1b[2K"), [], "critical")
    assert out == (
        "shop: 1 tool\n\n"
        "No findings. 9 of the 14 rules ran (--verbose lists the rest). "
        "Exit code 0: no finding is critical.\n"
    )


# ------------------------------------------------------------------ --output


def test_output_writes_the_same_text(tmp_path):
    out = tmp_path / "r.txt"
    shown = invoke("lint", "--file", str(BIKESHOP))
    wrote = invoke("lint", "--file", str(BIKESHOP), "--output", str(out))
    assert wrote.stdout == "" and wrote.exit_code == shown.exit_code == 1
    assert out.read_bytes().decode("utf-8") == shown.stdout
