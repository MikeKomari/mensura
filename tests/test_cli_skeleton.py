import pytest
from typer.testing import CliRunner

from mensura import __version__
from mensura.cli import app
from mensura.exit_codes import ExitCode

runner = CliRunner()


def test_version_prints_package_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


@pytest.mark.parametrize("command", ["run", "compare", "noise", "calibrate", "anonymize", "serve"])
def test_unbuilt_commands_fail_closed(command: str) -> None:
    result = runner.invoke(app, [command])
    assert result.exit_code == ExitCode.ERROR
