from datetime import UTC
from pathlib import Path
from typing import Final
lazy from datetime import datetime

from std.collections import FrozenList

from tuner.core import otlp
from tuner.core.lines import complete
from tuner.core.retention import SERVICE, retained, retention
from tuner.core.telemetry import Batch
from tuner.shell import files, store
from tuner.shell.retention import settled
lazy from tuner.core.retention import Retention
lazy from tuner.shell.store import Store

TELEMETRY: Final = Path(".local", "share", "telemetry")

SOURCE: Final = "telemetry:"

READY: Final = "checks-*.ready.jsonl"

NOTHING: Final = Batch(spans=FrozenList(), points=FrozenList())


def _read(target: Store, *, path: Path, cursor: str, keep: Retention) -> Batch:
    offset = int(store.position(target, source=cursor) or 0)
    lines = files.tail(path, offset=offset)
    if not lines:
        return NOTHING
    read = retained(
        otlp.batch(lines, service=path.parent.name), since=keep.daily
    )
    _ = target.begin()
    store.add(target, batch=read)
    store.advance(target, source=cursor, at=str(offset + len(lines)))
    _ = target.commit()
    return read


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return


def _ready(
    target: Store, *, path: Path, now: datetime, keep: Retention
) -> Batch:
    if store.received(target, name=path.name):
        _remove(path)
        return NOTHING
    try:
        payload = path.read_bytes()
    except OSError:
        return NOTHING
    if complete(payload) != payload:
        return NOTHING
    read = retained(otlp.batch(payload, service=SERVICE), since=keep.daily)
    _ = target.begin()
    store.add(target, batch=read)
    store.receive(target, name=path.name, on=now.astimezone(UTC).date())
    _ = target.commit()
    _remove(path)
    return read


def _collected(
    target: Store, *, path: Path, root: Path, now: datetime, keep: Retention
) -> Batch:
    if path.parent.name == SERVICE and path.match(READY):
        return _ready(target, path=path, now=now, keep=keep)
    return _read(
        target,
        path=path,
        cursor=SOURCE + path.relative_to(root).as_posix(),
        keep=keep,
    )


def collect(target: Store, *, root: Path, now: datetime) -> str:
    keep = retention(now)
    read = FrozenList(
        _collected(target, path=path, root=root, now=now, keep=keep)
        for path in sorted(root.glob("*/*"))
        if path.is_file()
        and (path.parent.name != SERVICE or path.suffix == ".jsonl")
    )
    settled(target, retention=keep)
    spans = sum(len(each.spans) for each in read)
    points = sum(len(each.points) for each in read)
    return f"telemetry: {spans} spans, {points} metric points\n"
