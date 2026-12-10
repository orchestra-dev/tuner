from collections.abc import Sequence
from datetime import UTC, datetime
from os import defpath, devnull
from pathlib import Path
from typing import Final

import pygit2
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from tuner.core.passes import CheckResult, Outcome
from tuner.shell import notes
from tuner.shell.notes import REF

FIRST: Final = "1" * 40
SECOND: Final = "2" * 40
THIRD: Final = "ab" * 20
COMMIT: Final = "c" * 40
AT: Final = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
ENVIRONMENT: Final = FrozenOrderedDict({
    "PATH": defpath,
    "GIT_CONFIG_GLOBAL": devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
})


def git(directory: str | Path, *arguments: str) -> str:
    done = notes.git(
        pygit2.Repository(str(directory)), *arguments, environment=ENVIRONMENT
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def blob_of(directory: Path, data: bytes) -> str:
    return str(pygit2.Repository(str(directory)).create_blob(data))


def point_notes(directory: Path, target: str) -> None:
    repo = pygit2.Repository(str(directory))
    _ = repo.references.create(REF, target, force=True)


def notes_tree(directory: Path, names: Sequence[str]) -> None:
    for name in names:
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("x\n")
    _ = git(directory, "add", "-A")
    made = git(directory, "write-tree").strip()
    commit = git(directory, "commit-tree", "-m", "x", made).strip()
    _ = git(directory, "update-ref", REF, commit)


def local(origin: Path, name: str) -> Path:
    _ = pygit2.init_repository(str(origin.parent / name))
    return origin.parent / name


def clone(origin: Path, name: str) -> Path:
    project = local(origin, name)
    _ = git(project, "remote", "add", "origin", str(origin))
    return project


def git_record(directory: str | Path, key: str, message: str) -> None:
    add = ("notes", f"--ref={REF}", "add", "-f", "-m", message, key)
    _ = git(directory, *add)


def listed(directory: str | Path) -> FrozenList[str]:
    return FrozenList(git(directory, "notes", f"--ref={REF}", "list").split())


def message(directory: str | Path, key: str) -> FrozenList[str]:
    shown = git(directory, "notes", f"--ref={REF}", "show", key)
    return FrozenList(shown.splitlines())


def tree(directory: str | Path) -> str:
    return git(directory, "rev-parse", f"{REF}^{{tree}}")


def result(
    key: str,
    *,
    outcome: Outcome = "passed",
    check: str = "lint",
    scope: str = ".",
) -> CheckResult:
    return CheckResult(
        key=key,
        language="python",
        check=check,
        scope=scope,
        outcome=outcome,
        seconds=1.5,
        findings=0,
        commit=COMMIT,
        occurred_at=AT,
    )
