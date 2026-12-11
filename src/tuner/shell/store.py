from datetime import datetime
from pathlib import Path
from typing import Final, assert_never
lazy from collections.abc import Sequence

import duckdb
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.results import Err, Ok, Result

from tuner.core.telemetry import (
    Batch,
    Distribution,
    Measurement,
    MetricPoint,
    Span,
)

STORE: Final = Path(".local", "share", "tuner", "stats.duckdb")

TELEMETRY_TABLES: Final = FrozenList((
    "create table if not exists spans (trace_id text, span_id text, parent_span_id text, service text, name text, started_at timestamptz, ended_at timestamptz, status text, attributes json)",
    "create table if not exists metric_points (service text, name text, kind text, value double, occurred_at timestamptz, attributes json)",
    "create table if not exists cursors (source text primary key, position text)",
))

TRANSCRIPT_TABLES: Final = FrozenList((
    "create table if not exists agent_sessions (session_id text primary key, parent_session text, project text, description text, started_at timestamptz, ended_at timestamptz, tool_calls int, input_tokens bigint, output_tokens bigint, cache_read_tokens bigint)",
))

UTC: Final = "set TimeZone = 'UTC'"

CURSOR_READ: Final = "select position from cursors where source = ?"

CURSOR_WRITE: Final = "insert or replace into cursors values (?, ?)"

SPAN_ADD: Final = "insert into spans values (?, ?, ?, ?, ?, ?, ?, ?, ?)"

TRACE_DROP: Final = "delete from spans where trace_id = ?"

SPAN_ENDED: Final = (
    "select ended_at from spans where trace_id = ? and span_id = ?"
)

HISTOGRAM: Final = "histogram"

POINT_ADD: Final = "insert into metric_points values (?, ?, ?, ?, ?, ?)"

type Store = duckdb.DuckDBPyConnection

type Answer = tuple[FrozenList[str], FrozenList[FrozenList[object]]]


def opened(home: Path) -> Result[Store, str]:
    path = home / STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        store = duckdb.connect(path)
    except duckdb.Error as error:
        return Err(error=str(error))
    for table in (UTC, *TELEMETRY_TABLES, *TRANSCRIPT_TABLES):
        _ = store.execute(table)
    return Ok(value=store)


def position(store: Store, *, source: str) -> str | None:
    match store.execute(CURSOR_READ, (source,)).fetchone():
        case (str() as at,):
            return at
        case _:
            return None


def advance(store: Store, *, source: str, at: str) -> None:
    _ = store.execute(CURSOR_WRITE, (source, at))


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
    if batch.spans:
        _ = store.executemany(SPAN_ADD, FrozenList(map(_span_row, batch.spans)))
    if batch.points:
        _ = store.executemany(
            POINT_ADD, FrozenList(map(_point_row, batch.points))
        )


def replaced(store: Store, *, spans: Sequence[Span]) -> None:
    if traces := FrozenOrderedSet(span.trace_id for span in spans):
        _ = store.executemany(
            TRACE_DROP, FrozenList((trace,) for trace in traces)
        )
    add(store, batch=Batch(spans=FrozenList(spans), points=FrozenList()))


def ended(store: Store, *, trace_id: str, span_id: str) -> datetime | None:
    match store.execute(SPAN_ENDED, (trace_id, span_id)).fetchone():
        case (datetime() as at,):
            return at
        case _:
            return None


def query(store: Store, *, sql: str) -> Result[Answer, str]:
    try:
        result = store.execute(sql)
        described = result.description or ()
        rows = result.fetchall() if described else ()
    except duckdb.Error as error:
        return Err(error=str(error))
    return Ok(
        value=(
            FrozenList(column for column, *_ in described),
            FrozenList(FrozenList(row) for row in rows),
        )
    )
