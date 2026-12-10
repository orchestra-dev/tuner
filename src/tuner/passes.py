from os import environ
from pathlib import Path
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedSet

from tuner.core.passes import CheckResult, RecordFailure, lines, message, passes
from tuner.shell.inbox import INBOX, appended
from tuner.shell.notes import (
    SWAP_PATIENCE,
    Note,
    Repository,
    annotate,
    annotated,
    fetch,
    named,
    push_notes,
    repository,
)

type Results = Sequence[CheckResult]


def unwritten(
    repo: Repository, *, results: Results, patience: float
) -> FrozenList[str]:
    return FrozenList(
        result.key
        for result in passes(results)
        if not annotate(
            repo,
            note=Note(key=result.key, message=message(result)),
            patience=patience,
        )
    )


def record(
    repo: Path,
    *,
    results: Results,
    inbox: Path = INBOX,
    patience: float = SWAP_PATIENCE,
) -> RecordFailure | None:
    opened = repository(repo)
    label = str(repo) if isinstance(opened, RecordFailure) else named(opened)
    appended(inbox.expanduser(), payload=lines(label, results=results))
    if isinstance(opened, RecordFailure):
        return opened
    if lost := unwritten(opened, results=results, patience=patience):
        return RecordFailure(
            operation="write notes",
            diagnostic=f"no pass written for {', '.join(lost)}",
        )
    return None


def missing(
    repo: Path, *, keys: Sequence[str], environment: Mapping[str, str] = environ
) -> FrozenList[str]:
    opened = repository(repo)
    if isinstance(opened, RecordFailure):
        return FrozenList(keys)
    _ = fetch(opened, environment=environment, absent_ok=True)
    held = FrozenOrderedSet(annotated(opened) or ())
    return FrozenList(key for key in keys if key not in held)


def push(
    repo: Path, *, environment: Mapping[str, str] = environ
) -> RecordFailure | None:
    opened = repository(repo)
    if isinstance(opened, RecordFailure):
        return opened
    return push_notes(opened, environment=environment)
