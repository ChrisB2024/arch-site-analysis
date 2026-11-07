import pytest

from sitekit import __version__
from sitekit.cli import main


def test_version_flag_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"sitekit {__version__}"


def test_no_args_exits_cleanly() -> None:
    assert main([]) == 0
