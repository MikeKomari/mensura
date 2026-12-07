"""Command-line entry point.

Phase 0 skeleton: every command exists but exits with code 2 (error) until it is built,
so an unfinished command can never be mistaken for a pass.
"""

import typer

from mensura import __version__
from mensura.exit_codes import ExitCode

app = typer.Typer(
    name="mensura",
    help="Is the new version actually better, or did we just change it?",
    no_args_is_help=True,
)


def _not_built(command: str) -> None:
    typer.echo(f"mensura {command}: not built yet (exit {ExitCode.ERROR.value}).", err=True)
    raise typer.Exit(code=ExitCode.ERROR)


@app.command()
def version() -> None:
    """Print the Mensura version."""
    typer.echo(__version__)


@app.command()
def run() -> None:
    """Run a target on a suite."""
    _not_built("run")


@app.command()
def compare() -> None:
    """Compare baseline and candidate runs and apply the gate."""
    _not_built("compare")


@app.command()
def noise() -> None:
    """Run the baseline against itself (A/A) to measure the noise floor."""
    _not_built("noise")


@app.command()
def calibrate() -> None:
    """Measure LLM-judge agreement with human labels."""
    _not_built("calibrate")


@app.command()
def anonymize() -> None:
    """Replace personal data with consistent placeholders."""
    _not_built("anonymize")


@app.command()
def serve() -> None:
    """Serve the web UI and its read API."""
    _not_built("serve")
