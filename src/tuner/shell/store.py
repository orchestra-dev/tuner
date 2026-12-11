from pathlib import Path
from typing import Final, assert_never

import duckdb
from standards_runtime.collections import FrozenList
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

GITHUB_TABLES: Final = FrozenList((
    "create table if not exists runs (repo text, run_id bigint primary key, workflow text, event text, head_branch text, head_sha text, pr int, created_at timestamptz, started_at timestamptz, completed_at timestamptz, conclusion text)",
    "create table if not exists jobs (repo text, job_id bigint primary key, run_id bigint, name text, created_at timestamptz, started_at timestamptz, completed_at timestamptz, conclusion text)",
    "create table if not exists pulls (repo text, number int, title text, base text, head text, created_at timestamptz, merged_at timestamptz, closed_at timestamptz, additions int, deletions int, primary key (repo, number))",
    "create table if not exists queue_events (repo text, pr int, event text, occurred_at timestamptz, reason text)",
))

TRANSCRIPT_TABLES: Final = FrozenList((
    "create table if not exists agent_sessions (session_id text primary key, parent_session text, project text, description text, started_at timestamptz, ended_at timestamptz, tool_calls int, input_tokens bigint, output_tokens bigint, cache_read_tokens bigint)",
))

UTC: Final = "set TimeZone = 'UTC'"

CURSOR_READ: Final = "select position from cursors where source = ?"

CURSOR_WRITE: Final = "insert or replace into cursors values (?, ?)"

SPAN_ADD: Final = "insert into spans values (?, ?, ?, ?, ?, ?, ?, ?, ?)"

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
    for table in (UTC, *TELEMETRY_TABLES, *GITHUB_TABLES, *TRANSCRIPT_TABLES):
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
