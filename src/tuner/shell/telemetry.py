from functools import partial
from pathlib import Path
from typing import Final, final

from std.collections import FrozenList
from std.consumers import fold
from std.effect import Effect, settled
from std.record import record
from std.result import Ok
from std.runtime import run
from std.stream import streamed

from tuner.core import otlp
from tuner.core.telemetry import Batch
from tuner.shell import files, store
lazy from tuner.shell.store import Store

TELEMETRY: Final = Path(".local", "share", "telemetry")

SOURCE: Final = "telemetry:"

NOTHING: Final = Batch(spans=FrozenList(), points=FrozenList())


def _read(target: Store, *, path: Path, cursor: str) -> Batch:
    offset = int(store.position(target, source=cursor) or 0)
    lines = files.tail(path, offset=offset)
    if not lines:
        return NOTHING
    read = otlp.batch(lines, service=path.parent.name)
    _ = target.begin()
    store.add(target, batch=read)
    store.advance(target, source=cursor, at=str(offset + len(lines)))
    _ = target.commit()
    return read


@final
@record
class Counts:
    spans: int = 0
    points: int = 0

    def plus(self, batch: Counts) -> Counts:
        return Counts(
            spans=self.spans + batch.spans, points=self.points + batch.points
        )


def _counts(batch: Batch) -> Counts:
    return Counts(spans=len(batch.spans), points=len(batch.points))


def _ingest(path: Path, *, root: Path, target: Store) -> Effect[Batch]:
    return settled(
        Ok(
            _read(
                target,
                path=path,
                cursor=SOURCE + path.relative_to(root).as_posix(),
            )
        )
    )


def collect(target: Store, *, root: Path) -> str:
    paths = streamed(
        FrozenList(path for path in sorted(root.glob("*/*")) if path.is_file())
    )
    totals = run(
        paths >> partial(_ingest, root=root, target=target) >> _counts
        ^ fold(Counts, step=Counts.plus)
    ).value
    return f"telemetry: {totals.spans} spans, {totals.points} metric points\n"
