"""`cgraph` command-line interface."""

from __future__ import annotations

import typer

app = typer.Typer(
    help="MedAI Compliance Graph (research prototype, not legal or regulatory advice).",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Keep `cgraph` a command group even while it has a single command."""


@app.command()
def version() -> None:
    """Print the package version."""
    from compliance_graph import __version__

    typer.echo(__version__)


if __name__ == "__main__":
    app()
