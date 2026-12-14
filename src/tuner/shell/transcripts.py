from itertools import groupby
from pathlib import Path
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from std.collections import FrozenList, FrozenOrderedDict
from std.record import record

from tuner.core import transcripts
from tuner.shell import files, store
lazy from tuner.core.telemetry import Span
lazy from tuner.core.transcripts import Position, Transcript
lazy from tuner.shell.store import Store

PROJECTS: Final = Path(".claude", "projects")

PATTERNS: Final = ("*/*.jsonl", "*/*/subagents/*.jsonl")


@final
@record
class Found:
    path: Path
    transcript: Transcript
    cursor: str


@final
@record
class Read:
    found: Found
    start: Position
    lines: bytes


def _meta(path: Path) -> bytes | None:
    try:
        return path.with_suffix(".meta.json").read_bytes()
    except OSError:
        return None


def _read(target: Store, *, found: Found) -> Read:
    start = transcripts.position_read(
        store.position(target, source=found.cursor)
    )
    return Read(
        found=found,
        start=start,
        lines=files.tail(found.path, offset=start.offset),
    )


def _grown(
    target: Store, *, read: Read, held: Mapping[str, Span], home: Path
) -> Span | None:
    tally = transcripts.tallied(
        read.lines, counted=read.start.counted, home=home
    )
    store.advance(
        target,
        source=read.found.cursor,
        at=transcripts.position_text(
            transcripts.Position(
                offset=read.start.offset + len(read.lines),
                counted=tally.counted,
            )
        ),
    )
    return transcripts.grown(
        held.get(transcripts.span_id(read.found.transcript)),
        tally=tally,
        found=read.found.transcript,
        name=transcripts.agent_name(_meta(read.found.path)),
    )


def _session(
    target: Store, *, session: str, found: Sequence[Found], home: Path
) -> int:
    with store.transaction(target):
        reads = FrozenList(
            read for each in found if (read := _read(target, found=each)).lines
        )
        if not reads:
            return 0
        held = FrozenOrderedDict(
            (span.span_id, span)
            for span in store.trace(
                target, trace_id=transcripts.trace_id(session)
            )
        )
        grown = FrozenList(
            span
            for read in reads
            if (span := _grown(target, read=read, held=held, home=home))
            is not None
        )
        if grown:
            store.replaced(
                target,
                spans=FrozenList(
                    FrozenOrderedDict(
                        (span.span_id, span)
                        for span in (*held.values(), *grown)
                    ).values()
                ),
            )
    return len(grown)


def _found(root: Path) -> FrozenList[Found]:
    return FrozenList(
        sorted(
            (
                Found(
                    path=path,
                    transcript=found,
                    cursor=transcripts.SOURCE
                    + path.relative_to(root).as_posix(),
                )
                for pattern in PATTERNS
                for path in root.glob(pattern)
                if (
                    found := transcripts.transcript(
                        path.relative_to(root).parts
                    )
                )
                is not None
            ),
            key=lambda each: (each.transcript.session, each.cursor),
        )
    )


def collect(target: Store, *, home: Path) -> str:
    read = sum(
        _session(target, session=session, found=FrozenList(group), home=home)
        for session, group in groupby(
            _found(home / PROJECTS), key=lambda each: each.transcript.session
        )
    )
    return f"{transcripts.SERVICE}: {read} transcripts read\n"
