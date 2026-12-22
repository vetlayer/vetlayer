"""Command line entry point."""

import json
from enum import StrEnum
from typing import Annotated

import typer

from vetlayer import __version__
from vetlayer.rules import Finding, exit_code, run
from vetlayer.surface import SurfaceError, load_file, load_stdio, one_line

app = typer.Typer(
    name="vetlayer",
    help="Vetlayer vets the MCP server your customers' AI agents use.",
    no_args_is_help=True,
    add_completion=False,
    # Rich's pretty exceptions print locals and the chained cause; neither may reach the
    # user, because a command's first word can carry a credential.
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"vetlayer {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_print_version,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """Vetlayer vets the MCP server your customers' AI agents use."""


class FailOn(StrEnum):
    """Severities that can turn the exit code to 1; `info` never can."""

    critical = "critical"
    warning = "warning"


def _positive(value: float) -> float:
    if not value > 0:
        raise typer.BadParameter("must be greater than zero.")
    return value


# Rule messages are fixed text plus a few server words; the default cut would clip them.
MESSAGE_LIMIT = 400


def _finding_line(found: Finding) -> str:
    """One output line per finding; server-supplied text is cut to its first printable line."""
    tool = one_line(found.tool) if found.tool else ""
    message = one_line(found.message, MESSAGE_LIMIT)
    return "  ".join([found.rule, found.severity, tool or "-", message])


@app.command()
def lint(
    stdio: str | None = typer.Option(
        None,
        "--stdio",
        help="Command that starts the MCP server over stdio.",
    ),
    file: str | None = typer.Option(
        None,
        "--file",
        help="Saved tools/list JSON file to read instead of starting a server.",
    ),
    timeout: float = typer.Option(
        30.0,
        "--timeout",
        callback=_positive,
        help="Seconds to wait for the server before giving up (--stdio only).",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Print one JSON document (server, tools, findings) instead of text.",
    ),
    fail_on: Annotated[
        FailOn,
        typer.Option(
            "--fail-on",
            case_sensitive=True,
            help="Lowest severity that makes the exit code 1.",
        ),
    ] = FailOn.critical,
) -> None:
    """Grade a server's tool definitions against the design rules.

    Prints the tool count and one line per finding. Exits 1 when a finding is critical
    (with --fail-on warning, when a finding is critical or a warning), 2 when the server
    or file cannot be read, otherwise 0.
    """
    if (stdio is None) == (file is None):
        raise typer.BadParameter("give exactly one of --stdio and --file.")
    try:
        surface = load_stdio(stdio, timeout_s=timeout) if stdio is not None else load_file(file)
    except SurfaceError as exc:
        # Only the message is printed: the chained cause may hold text it leaves out.
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    findings = run(surface)
    if as_json:
        # ensure_ascii keeps control and non-ASCII characters escaped, so the raw output is
        # safe to show in a terminal while the parsed values stay exact.
        document = {
            "server": surface.server_name,
            "tools": len(surface.tools),
            "findings": [found.model_dump() for found in findings],
        }
        typer.echo(json.dumps(document, indent=2, ensure_ascii=True))
        raise typer.Exit(exit_code(findings, fail_on.value))
    count = len(surface.tools)
    noun = "tool" if count == 1 else "tools"
    name = one_line(surface.server_name or "") or "server"
    typer.echo(f"{name}: {count} {noun}")
    for found in findings:
        typer.echo(_finding_line(found))
    raise typer.Exit(exit_code(findings, fail_on.value))
