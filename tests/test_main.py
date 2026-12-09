lazy from pathlib import Path

import pytest

from tuner.__main__ import main


def written(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def test_each_python_file_under_a_root_prints_its_readings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    written(tmp_path / "pkg" / "b.py", "def f(a):\n    return a or 1\n")
    written(tmp_path / "a.py", "def g(:\n")
    written(tmp_path / ".venv" / "c.py", "def h():\n    pass\n")
    written(tmp_path / "d.txt", "def i():\n    pass\n")
    root = tmp_path.as_posix()
    assert main((root,)) == 0
    assert capsys.readouterr().out.splitlines() == [
        (
            f'{{"error": "invalid syntax (line 1)", "path": "{root}/a.py",'
            f' "root": "{root}"}}'
        ),
        (
            f'{{"decisions": 1, "function": "f", "line": 1,'
            f' "path": "{root}/pkg/b.py", "root": "{root}"}}'
        ),
    ]


def test_a_python_file_given_as_a_root_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "only.py"
    written(source, "X = 1 if Y else 2\n")
    root = source.as_posix()
    assert main((root,)) == 0
    assert capsys.readouterr().out == (
        f'{{"decisions": 1, "function": "(module)", "line": 1,'
        f' "path": "{root}", "root": "{root}"}}\n'
    )
