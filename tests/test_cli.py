import pytest

from tuner.shell.cli import main


def test_no_command_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main() == 2
    assert capsys.readouterr().err == "usage: tuner <command>\n"
