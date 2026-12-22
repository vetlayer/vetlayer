"""Command line entry point."""

import typer

from vetlayer import __version__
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


def _positive(value: float) -> float:
    if not value > 0:
        raise typer.BadParameter("must be greater than zero.")
    return value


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
) -> None:
    """Read a server's tool definitions and print how many tools it offers."""
    if (stdio is None) == (file is None):
        raise typer.BadParameter("give exactly one of --stdio and --file.")
    try:
        surface = load_stdio(stdio, timeout_s=timeout) if stdio is not None else load_file(file)
    except SurfaceError as exc:
        # Only the message is printed: the chained cause may hold text it leaves out.
        typer.echo(f"vetlayer: {exc}", err=True)
        raise typer.Exit(2) from None
    count = len(surface.tools)
    noun = "tool" if count == 1 else "tools"
    name = one_line(surface.server_name or "") or "server"
    typer.echo(f"{name}: {count} {noun}")
