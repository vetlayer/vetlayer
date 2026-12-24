"""`vetlayer lint --format` and `--output`."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from vetlayer.cli import app
from vetlayer.render import Report, build_report, to_html, to_markdown
from vetlayer.rules import exit_code, run
from vetlayer.surface import load_file

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BIKESHOP = FIXTURES / "bikeshop.json"
CLEAN = FIXTURES / "bikeshop_clean.json"
MARKER = "marker-path-9f3a1c"
FORMATS = ["text", "json", "markdown", "html"]


def invoke(*args: str):
    """Run `vetlayer <args>` in process with unstyled output; stdout and stderr stay separate."""
    env: dict[str, str | None] = {k: None for k in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS")}
    env.update(NO_COLOR="1", TERM="dumb")
    return CliRunner().invoke(app, list(args), env=env)


def script() -> str:
    path = Path(sys.executable).parent / "vetlayer"
    assert path.exists(), "console script from [project.scripts] is not installed"
    return str(path)


def run_script(*argv: str) -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "FORCE_COLOR")}
    env.update(NO_COLOR="1", TERM="dumb")
    return subprocess.run([script(), *argv], capture_output=True, timeout=60, env=env)


def read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def stdout_of(fmt: str, path: Path = BIKESHOP, *extra: str) -> str:
    result = invoke("lint", "--file", str(path), "--format", fmt, *extra)
    assert result.stderr == ""
    return result.stdout


def surface_file(tmp_path: Path, name: str = "shop") -> Path:
    path = tmp_path / "surface.json"
    path.write_text(json.dumps({"server_name": name, "tools": []}), encoding="utf-8")
    return path


@pytest.mark.parametrize("path", [BIKESHOP, CLEAN], ids=["bikeshop", "clean"])
@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("fail_on", ["critical", "warning"])
def test_output_file_holds_what_stdout_would_have(fmt, path, fail_on, tmp_path):
    out = tmp_path / "report.out"
    args = ("lint", "--file", str(path), "--format", fmt, "--fail-on", fail_on)
    to_stdout = invoke(*args)
    to_file = invoke(*args, "--output", str(out))
    assert to_stdout.stderr == ""
    assert to_file.stdout == "" and to_file.stderr == ""
    assert to_file.exit_code == to_stdout.exit_code == exit_code(run(load_file(path)), fail_on)
    assert read(out) == to_stdout.stdout
    assert b"\r" not in out.read_bytes()


def test_default_format_is_text():
    default = invoke("lint", "--file", str(BIKESHOP))
    assert default.stdout == stdout_of("text")
    assert default.stdout.startswith("bikeshop: 9 tools\n")


def test_json_flag_equals_format_json():
    old = invoke("lint", "--file", str(BIKESHOP), "--json")
    assert old.stdout == stdout_of("json")
    assert json.loads(old.stdout)["summary"]["tools"] == 9
    both = invoke("lint", "--file", str(BIKESHOP), "--json", "--format", "json")
    assert both.exit_code == old.exit_code and both.stdout == old.stdout


def test_markdown_and_html_equal_the_renderer_output():
    surface = load_file(BIKESHOP)
    findings = run(surface)
    report = build_report(surface, findings)
    assert stdout_of("markdown") == to_markdown(report)
    assert stdout_of("html") == to_html(report)


def test_fail_on_warning_with_html_and_output(tmp_path):
    out = tmp_path / "r.html"
    result = invoke(
        "lint", "--file", str(BIKESHOP), "--format", "html", "--fail-on", "warning",
        "--output", str(out),
    )  # fmt: skip
    assert result.exit_code == 1
    assert read(out).startswith("<!DOCTYPE html>\n")


def never_started(tmp_path: Path) -> tuple[Path, str]:
    marker = tmp_path / "started"
    return marker, shlex.join([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"])


@pytest.mark.parametrize(
    "flags",
    [
        ("--json", "--format", "text"),
        ("--json", "--format", "markdown"),
        ("--json", "--format", "html"),
        ("--format", "text", "--json"),
    ],
)
def test_json_with_another_format_is_a_usage_error(flags, tmp_path):
    marker, command = never_started(tmp_path)
    result = invoke("lint", "--stdio", command, *flags)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr and "--json" in result.stderr
    assert "Traceback" not in result.stderr
    assert not marker.exists()


@pytest.mark.parametrize("value", ["HTML", "Markdown", "xml", ""])
def test_invalid_format_value_is_a_usage_error(value, tmp_path):
    marker, command = never_started(tmp_path)
    result = invoke("lint", "--stdio", command, "--format", value)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage" in result.stderr and "--format" in result.stderr
    assert not marker.exists()


@pytest.mark.parametrize(
    "make_target",
    [
        lambda tmp: tmp / "missing" / f"{MARKER}.out",
        lambda tmp: tmp,
    ],
    ids=["missing-directory", "is-a-directory"],
)
@pytest.mark.parametrize("fmt", FORMATS)
def test_write_failure_is_one_line_without_the_path(make_target, fmt, tmp_path):
    target = make_target(tmp_path / MARKER)
    (tmp_path / MARKER).mkdir()
    result = invoke("lint", "--file", str(BIKESHOP), "--format", fmt, "--output", str(target))
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("vetlayer: ")
    assert result.stderr.count("\n") == 1
    assert MARKER not in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_write_failure_without_permission(tmp_path):
    locked = tmp_path / MARKER
    locked.mkdir()
    locked.chmod(0o500)
    try:
        result = invoke("lint", "--file", str(BIKESHOP), "--output", str(locked / "r.txt"))
    finally:
        locked.chmod(0o700)
    assert result.exit_code == 2
    assert result.stderr.startswith("vetlayer: ") and result.stderr.count("\n") == 1
    assert MARKER not in result.stderr


def test_unreadable_surface_leaves_the_output_file_alone(tmp_path):
    out = tmp_path / "keep.txt"
    out.write_text("old content\n", encoding="utf-8")
    result = invoke("lint", "--file", str(tmp_path / "nope.json"), "--output", str(out))
    assert result.exit_code == 2
    assert result.stderr.startswith("vetlayer: ")
    assert out.read_text(encoding="utf-8") == "old content\n"
    fresh = tmp_path / "fresh.txt"
    invoke("lint", "--file", str(tmp_path / "nope.json"), "--output", str(fresh))
    assert not fresh.exists()


def test_overwriting_a_longer_file_leaves_no_tail(tmp_path):
    out = tmp_path / "r.md"
    out.write_text("x" * 100_000, encoding="utf-8")
    invoke("lint", "--file", str(CLEAN), "--format", "markdown", "--output", str(out))
    assert read(out) == stdout_of("markdown", CLEAN)


@pytest.mark.parametrize("fmt", FORMATS)
def test_non_ascii_server_name_is_written_as_utf8(fmt, tmp_path):
    path = surface_file(tmp_path, "caf\u00e9 \u81ea\u8f6c\u8f66")
    out = tmp_path / "r.out"
    result = invoke("lint", "--file", str(path), "--format", fmt, "--output", str(out))
    assert result.exit_code == 0
    data = out.read_bytes()
    assert data.decode("utf-8") == invoke("lint", "--file", str(path), "--format", fmt).stdout
    if fmt in ("text", "markdown", "html"):
        assert "caf\u00e9 \u81ea\u8f6c\u8f66".encode() in data


@pytest.mark.parametrize("fmt", ["markdown", "html"])
def test_console_script_writes_the_same_bytes(fmt, tmp_path):
    out = tmp_path / "r.out"
    done = run_script("lint", "--file", str(BIKESHOP), "--format", fmt, "--output", str(out))
    assert done.returncode == 1  # the bikeshop has critical findings
    assert done.stdout == b"" and done.stderr == b""
    assert out.read_bytes() == stdout_of(fmt).encode("utf-8")


def test_console_script_write_failure(tmp_path):
    target = tmp_path / MARKER / "r.out"
    done = run_script("lint", "--file", str(BIKESHOP), "--output", str(target))
    assert done.returncode == 2
    assert done.stdout == b""
    assert done.stderr.startswith(b"vetlayer: ") and done.stderr.count(b"\n") == 1
    assert MARKER.encode() not in done.stderr


def test_help_documents_format_output_and_json():
    result = run_script("lint", "--help")
    assert result.returncode == 0
    text = result.stdout.decode()
    rows = {
        flag: [ln for ln in text.splitlines() if ln.strip().lstrip("│| ").startswith(flag)]
        for flag in ("--format", "--output", "--json")
    }
    assert all(rows.values()), text
    for word in FORMATS:
        assert word in rows["--format"][0] or word in text
    assert "text (the default)" in " ".join(text.replace("│", " ").split())
    assert "alias" in text.lower() and "--format json" in " ".join(text.split())


def surface_with(
    tmp_path: Path, label: str, server: str | None, version: str | None, names: list[str]
) -> Path:
    tools = [{"name": n, "description": n, "inputSchema": {"type": "object"}} for n in names]
    path = tmp_path / f"{label}.json"
    path.write_text(
        json.dumps({"server_name": server, "server_version": version, "tools": tools}),
        encoding="utf-8",
    )
    return path


HOSTILE_NAMES = [
    "delete_ticket\x1b[2K",
    "a\u202eb\u2028c",
    "q\"uo'te",
    "</script><b>",
    "caf\u00e9",
]


def report_of(path: Path) -> Report:
    surface = load_file(path)
    return build_report(surface, run(surface))


@pytest.mark.parametrize("which", ["bikeshop", "clean", "hostile", "surrogate", "empty"])
def test_json_is_the_report_and_renders_the_same_pages(which, tmp_path):
    path = {
        "bikeshop": BIKESHOP,
        "clean": CLEAN,
        "hostile": surface_with(tmp_path, "hostile", HOSTILE_NAMES[0], "v\u202e1", HOSTILE_NAMES),
        "surrogate": surface_with(tmp_path, "surrogate", "s\ud800", None, ["t\udc00", "ok"]),
        "empty": surface_with(tmp_path, "empty", None, None, []),
    }[which]
    expected = report_of(path)
    text = stdout_of("json", path)
    text.encode("ascii")
    assert text.endswith("}\n") and not text.endswith("\n\n")
    document = json.loads(text)
    assert text == json.dumps(expected.model_dump(), indent=2, ensure_ascii=True) + "\n"
    assert list(document) == ["server", "server_version", "tools", "findings", "summary"]
    back = Report.model_validate_json(text)
    assert back == expected
    assert to_html(back) == stdout_of("html", path)
    assert to_markdown(back) == stdout_of("markdown", path)
    assert document["summary"]["critical"] == sum(
        f["severity"] == "critical" for f in document["findings"]
    )


def test_text_output_is_unchanged_and_has_no_report_keys():
    out = stdout_of("text")
    assert out.splitlines()[0] == "bikeshop: 9 tools"
    assert "summary" not in out and "server_version" not in out


def test_json_carries_each_tools_served_definition_and_an_evidence_list():
    document = json.loads(stdout_of("json"))
    first = document["tools"][0]
    assert first["name"] == "get_tickets" and first["description"] == "Get tickets."
    assert [p["name"] for p in first["parameters"]] == ["status", "options"]
    assert first["annotations"] is None and first["capped"] == []
    for found in document["findings"]:
        assert len(found["evidence"]) >= 1
        if found["rule"] in ("R9", "R11"):
            assert len(found["evidence"]) == 2
    assert all("evidence" in f for t in document["tools"] for f in t["findings"])
