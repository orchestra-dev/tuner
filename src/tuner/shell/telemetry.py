from pathlib import Path
from typing import Final

from standards_runtime.collections import FrozenList

from tuner.core import otlp
from tuner.core.lines import complete
from tuner.core.telemetry import Batch
from tuner.shell import store
lazy from tuner.shell.store import Store

TELEMETRY: Final = Path(".local", "share", "telemetry")

SOURCE: Final = "telemetry:"

NOTHING: Final = Batch(spans=FrozenList(), points=FrozenList())


def _tail(path: Path, *, offset: int) -> bytes:
    try:
        with path.open("rb") as stream:
            _ = stream.seek(offset)
            return complete(stream.read())
    except OSError:
        return b""


def _read(target: Store, *, path: Path, cursor: str) -> Batch:
    offset = int(store.position(target, source=cursor) or 0)
    lines = _tail(path, offset=offset)
    if not lines:
        return NOTHING
    read = otlp.batch(lines, service=path.parent.name)
    _ = target.begin()
    store.add(target, batch=read)
    store.advance(target, source=cursor, at=str(offset + len(lines)))
    _ = target.commit()
    return read


def collect(target: Store, *, root: Path) -> str:
    read = FrozenList(
        _read(
            target, path=path, cursor=SOURCE + path.relative_to(root).as_posix()
        )
        for path in sorted(root.glob("*/*"))
        if path.is_file()
    )
    spans = sum(len(each.spans) for each in read)
    points = sum(len(each.points) for each in read)
    return f"telemetry: {spans} spans, {points} metric points\n"
