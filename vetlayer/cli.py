"""Command line entry point."""

import typer

from vetlayer import __version__

app = typer.Typer(
    name="vetlayer",
    help="Vetlayer vets the MCP server your customers' AI agents use.",
    no_args_is_help=True,
    add_completion=False,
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
