from itertools import chain
from pathlib import Path
from typing import Final

from home.core.refusal import Refused
from home.shell import files
from standards_runtime.collections import FrozenList

from tuner.core import sessions
from tuner.core.lines import complete
from tuner.shell import store
lazy from tuner.core.sessions import Transcript
lazy from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

PROJECTS: Final = Path(".claude", "projects")

PATTERNS: Final = ("*/*.jsonl", "*/*/subagents/*.jsonl")


def _meta(path: Path) -> bytes | None:
    meta = path.with_suffix(".meta.json")
    read = files.tail(meta, 0) if meta.is_file() else None
    return None if isinstance(read, Refused) else read


def _read(
    target: Store, *, path: Path, found: Transcript, cursor: str, home: Path
) -> int:
    start = sessions.position_read(store.position(target, source=cursor))
    chunk = files.tail(path, start.offset)
    if isinstance(chunk, Refused):
        return 0
    lines = complete(chunk)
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
