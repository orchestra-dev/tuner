from itertools import chain
from pathlib import Path
from typing import Final

from standards_runtime.collections import FrozenList

from tuner.core import sessions
from tuner.shell import files, store
lazy from tuner.core.sessions import Transcript
lazy from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

PROJECTS: Final = Path(".claude", "projects")

PATTERNS: Final = ("*/*.jsonl", "*/*/subagents/*.jsonl")


def _meta(path: Path) -> bytes | None:
    try:
        return path.with_suffix(".meta.json").read_bytes()
    except OSError:
        return None


def _read(
    target: Store, *, path: Path, found: Transcript, cursor: str, home: Path
) -> int:
    start = sessions.position_read(store.position(target, source=cursor))
    lines = files.tail(path, offset=start.offset)
    if not lines:
        return 0
    tally = sessions.tallied(lines, counted=start.counted, home=home)
    _ = target.begin()
    _ = target.execute(
        sessions.UPSERT,
        sessions.row(
            found, tally=tally, described=sessions.description(_meta(path))
        ),
    )
    store.advance(
        target,
        source=cursor,
        at=sessions.position_text(
            sessions.Position(
                offset=start.offset + len(lines), counted=tally.counted
            )
        ),
    )
    _ = target.commit()
    return 1


def _rederive(target: Store, *, home: Path) -> None:
    held = target.execute(sessions.PROJECTS_HELD).fetchall()
    for move in sessions.moved(FrozenList(map(str, chain(*held))), home=home):
        _ = target.execute(sessions.PROJECT_MOVE, move)


def _transcripts(root: Path) -> FrozenList[tuple[Path, Transcript]]:
    return FrozenList(
        (path, found)
        for pattern in PATTERNS
        for path in sorted(root.glob(pattern))
        if (found := sessions.transcript(path.relative_to(root).parts))
        is not None
    )


def collect(target: Store, *, sources: Sources) -> str:
    home = sources.home
    _rederive(target, home=home)
    root = home / PROJECTS
    read = sum(
        _read(
            target,
            path=path,
            found=found,
            cursor=sessions.source(path.relative_to(root).as_posix()),
            home=home,
        )
        for path, found in _transcripts(root)
    )
    return f"agent_sessions: {read} transcripts read\n"
