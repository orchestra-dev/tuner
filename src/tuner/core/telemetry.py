from datetime import datetime
from typing import Literal, final

from standards_runtime.collections import FrozenList
from standards_runtime.records import record

type StatusCode = Literal["unset", "ok", "error"]

type NumberKind = Literal["counter", "up_down_counter", "gauge"]


@final
@record
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    name: str
    started_at: datetime
    ended_at: datetime
    status: StatusCode
    attributes: str


@final
@record
class Measurement:
    service: str
    name: str
    kind: NumberKind
    value: float
    occurred_at: datetime
    attributes: str


@final
@record
class Distribution:
    service: str
    name: str
    total: float | None
    occurred_at: datetime
    attributes: str


type MetricPoint = Measurement | Distribution


@final
@record
class Batch:
    spans: FrozenList[Span]
    points: FrozenList[MetricPoint]
