from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Final, assert_never, final
lazy from collections.abc import Generator, Sequence
lazy from types import TracebackType

import duckdb
from std.collections import FrozenList, FrozenOrderedSet
from std.result import Err, Ok, Result

from tuner.core.reports import VIEWS
from tuner.core.telemetry import (
    Batch,
    Distribution,
    Measurement,
    MetricPoint,
    Span,
    StatusCode,
)

STORE: Final = Path(".local", "share", "tuner", "stats.duckdb")

TELEMETRY_TABLES: Final = FrozenList((
    "create table if not exists spans (trace_id text, span_id text, parent_span_id text, service text, name text, started_at timestamptz, ended_at timestamptz, status text, attributes json)",
    "create table if not exists metric_points (service text, name text, kind text, value double, occurred_at timestamptz, attributes json)",
    "create table if not exists cursors (source text primary key, position text)",
))

UTC: Final = "set TimeZone = 'UTC'"

CURSOR_READ: Final = "select position from cursors where source = ?"

CURSOR_WRITE: Final = "insert or replace into cursors values (?, ?)"

SPAN_ADD: Final = "insert into spans values (?, ?, ?, ?, ?, ?, ?, ?, ?)"

TRACE_DROP: Final = "delete from spans where trace_id = ?"

SPAN_ENDED: Final = (
    "select ended_at from spans where trace_id = ? and span_id = ?"
)

TRACE_READ: Final = "select * from spans where trace_id = ?"

HISTOGRAM: Final = "histogram"

POINT_ADD: Final = "insert into metric_points values (?, ?, ?, ?, ?, ?)"


@final
class Store:
    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection: Final = connection
        self._lock: Final = RLock()

    @contextmanager
    def connection(self) -> Generator[duckdb.DuckDBPyConnection]:
        with self._lock:
            yield self._connection

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self,
        _kind: type[BaseException] | None,
        _raised: BaseException | None,
        _trace: TracebackType | None,
    ) -> None:
        with self.connection() as connection:
            connection.close()


@contextmanager
def transaction(target: Store) -> Generator[None]:
    with target.connection() as connection:
        _ = connection.begin()
        try:
            yield
            _ = connection.commit()
        except BaseException:
            _ = connection.rollback()
            raise


type Answer = tuple[FrozenList[str], FrozenList[FrozenList[object]]]


def opened(home: Path) -> Result[Store, str]:
    path = home / STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        store = duckdb.connect(path)
    except duckdb.Error as error:
        return Err(str(error))
    for table in (UTC, *TELEMETRY_TABLES, *VIEWS):
        _ = store.execute(table)
    return Ok(Store(store))


def position(store: Store, *, source: str) -> str | None:
    with store.connection() as connection:
        match connection.execute(CURSOR_READ, (source,)).fetchone():
            case (str() as at,):
                return at
            case _:
                return None


def advance(store: Store, *, source: str, at: str) -> None:
    with store.connection() as connection:
        _ = connection.execute(CURSOR_WRITE, (source, at))


def _span_row(span: Span) -> FrozenList[object]:
    return FrozenList((
        span.trace_id,
        span.span_id,
        span.parent_span_id,
        span.service,
        span.name,
        span.started_at,
        span.ended_at,
        span.status,
        span.attributes,
    ))


def _measured(point: MetricPoint) -> tuple[str, float | None]:
    match point:
        case Measurement(kind=kind, value=value):
            return kind, value
        case Distribution(total=total):
            return HISTOGRAM, total
        case _:
            assert_never(point)


def _point_row(point: MetricPoint) -> FrozenList[object]:
    kind, value = _measured(point)
    return FrozenList((
        point.service,
        point.name,
        kind,
        value,
        point.occurred_at,
        point.attributes,
    ))


def add(store: Store, *, batch: Batch) -> None:
    with store.connection() as connection:
        if batch.spans:
            _ = connection.executemany(
                SPAN_ADD, FrozenList(map(_span_row, batch.spans))
            )
        if batch.points:
            _ = connection.executemany(
                POINT_ADD, FrozenList(map(_point_row, batch.points))
            )


def replaced(store: Store, *, spans: Sequence[Span]) -> None:
    with store.connection() as connection:
        if traces := FrozenOrderedSet(span.trace_id for span in spans):
            _ = connection.executemany(
                TRACE_DROP, FrozenList((trace,) for trace in traces)
            )
        add(store, batch=Batch(spans=FrozenList(spans), points=FrozenList()))


def ended(store: Store, *, trace_id: str, span_id: str) -> datetime | None:
    with store.connection() as connection:
        match connection.execute(SPAN_ENDED, (trace_id, span_id)).fetchone():
            case (datetime() as at,):
                return at
            case _:
                return None


def _status(text: str) -> StatusCode | None:
    match text:
        case "unset" | "ok" | "error":
            return text
        case _:
            return None


def _span(row: Sequence[object]) -> Span | None:
    match row:
        case (
            str() as trace_id,
            str() as span_id,
            str() | None as parent_span_id,
            str() as service,
            str() as name,
            datetime() as started_at,
            datetime() as ended_at,
            str() as status,
            str() as attributes,
        ) if (code := _status(status)) is not None:
            return Span(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_span_id,
                service=service,
                name=name,
                started_at=started_at,
                ended_at=ended_at,
                status=code,
                attributes=attributes,
            )
        case _:
            return None


def trace(store: Store, *, trace_id: str) -> FrozenList[Span]:
    with store.connection() as connection:
        rows = connection.execute(TRACE_READ, (trace_id,)).fetchall()
        return FrozenList(
            span for row in rows if (span := _span(row)) is not None
        )


def query(
    store: Store, *, sql: str, parameters: Sequence[object] = ()
) -> Result[Answer, str]:
    with store.connection() as connection:
        try:
            result = connection.execute(sql, parameters)
            described = result.description or ()
            rows = result.fetchall() if described else ()
        except duckdb.Error as error:
            return Err(str(error))
        return Ok((
            FrozenList(column for column, *_ in described),
            FrozenList(FrozenList(row) for row in rows),
        ))
