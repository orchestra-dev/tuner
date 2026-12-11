from datetime import UTC, datetime, timedelta
from json import dumps
from math import isfinite
from typing import Annotated, Final, final
lazy from collections.abc import Sequence

from pydantic import (
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    with_config,
)
from pydantic.alias_generators import to_camel
from standards_runtime.collections import FrozenList
from standards_runtime.records import record

from tuner.core.telemetry import (
    Batch,
    Distribution,
    Measurement,
    MetricPoint,
    NumberKind,
    Span,
    StatusCode,
)

CAMEL: Final = ConfigDict(alias_generator=to_camel)

SERVICE: Final = "service.name"

HISTOGRAM: Final = "histogram"

EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)

NANOSECONDS: Final = 1000


@final
@with_config(CAMEL)
@record
class AnyValue:
    string_value: str | None = None
    bool_value: bool | None = None
    int_value: int | None = None
    double_value: float | None = None
    array_value: ArrayValue | None = None
    kvlist_value: KeyValueList | None = None
    bytes_value: str | None = None


@final
@with_config(CAMEL)
@record
class ArrayValue:
    values: Sequence[AnyValue] = ()


@final
@with_config(CAMEL)
@record
class KeyValue:
    key: str
    value: AnyValue = AnyValue()


@final
@with_config(CAMEL)
@record
class KeyValueList:
    values: Sequence[KeyValue] = ()


@final
@with_config(CAMEL)
@record
class Resource:
    attributes: Sequence[KeyValue] = ()


@final
@with_config(CAMEL)
@record
class SpanStatus:
    code: int = 0


@final
@with_config(CAMEL)
@record
class OtlpSpan:
    trace_id: str
    span_id: str
    name: str
    start_time_unix_nano: int
    end_time_unix_nano: int
    parent_span_id: str = ""
    attributes: Sequence[KeyValue] = ()
    status: SpanStatus = SpanStatus()


@final
@with_config(CAMEL)
@record
class ScopeSpans:
    spans: Sequence[OtlpSpan] = ()


@final
@with_config(CAMEL)
@record
class ResourceSpans:
    resource: Resource = Resource()
    scope_spans: Sequence[ScopeSpans] = ()


@final
@with_config(CAMEL)
@record
class NumberPoint:
    time_unix_nano: int
    attributes: Sequence[KeyValue] = ()
    as_double: float | None = None
    as_int: int | None = None


@final
@with_config(CAMEL)
@record
class HistogramPoint:
    time_unix_nano: int
    attributes: Sequence[KeyValue] = ()
    count: int = 0
    total: Annotated[float | None, Field(alias="sum")] = None
    bucket_counts: Sequence[int] = ()
    explicit_bounds: Sequence[float] = ()
    least: Annotated[float | None, Field(alias="min")] = None
    most: Annotated[float | None, Field(alias="max")] = None


@final
@with_config(CAMEL)
@record
class Sum:
    data_points: Sequence[NumberPoint] = ()
    is_monotonic: bool = False


@final
@with_config(CAMEL)
@record
class Gauge:
    data_points: Sequence[NumberPoint] = ()


@final
@with_config(CAMEL)
@record
class Histogram:
    data_points: Sequence[HistogramPoint] = ()


@final
@with_config(CAMEL)
@record
class Metric:
    name: str
    sum: Sum | None = None
    gauge: Gauge | None = None
    histogram: Histogram | None = None


@final
@with_config(CAMEL)
@record
class ScopeMetrics:
    metrics: Sequence[Metric] = ()


@final
@with_config(CAMEL)
@record
class ResourceMetrics:
    resource: Resource = Resource()
    scope_metrics: Sequence[ScopeMetrics] = ()


@final
@with_config(CAMEL)
@record
class Export:
    resource_spans: Sequence[ResourceSpans] = ()
    resource_metrics: Sequence[ResourceMetrics] = ()


EXPORT: Final = TypeAdapter(Export)


def _number(value: float) -> str:
    return dumps(value) if isfinite(value) else "null"


def _object(pairs: Sequence[tuple[str, str]]) -> str:
    return "{" + ",".join(f"{dumps(key)}:{text}" for key, text in pairs) + "}"


def _array(texts: Sequence[str]) -> str:
    return "[" + ",".join(texts) + "]"


def _optional(value: float | None) -> str:
    return _number(value) if value is not None else "null"


def _value(value: AnyValue) -> str:
    match value:
        case (
            AnyValue(string_value=str() as scalar)
            | AnyValue(bytes_value=str() as scalar)
            | AnyValue(bool_value=bool() as scalar)
            | AnyValue(int_value=int() as scalar)
        ):
            return dumps(scalar)
        case AnyValue(double_value=float() as real):
            return _number(real)
        case AnyValue(array_value=ArrayValue(values=values)):
            return _array(FrozenList(map(_value, values)))
        case AnyValue(kvlist_value=KeyValueList(values=values)):
            return _attributes(values)
        case _:
            return "null"


def _pairs(attributes: Sequence[KeyValue]) -> FrozenList[tuple[str, str]]:
    return FrozenList((each.key, _value(each.value)) for each in attributes)


def _attributes(attributes: Sequence[KeyValue]) -> str:
    return _object(_pairs(attributes))


def _moment(nanoseconds: int) -> datetime:
    return EPOCH + timedelta(microseconds=nanoseconds // NANOSECONDS)


def _service(resource: Resource, *, fallback: str) -> str:
    return next(
        (
            each.value.string_value
            for each in resource.attributes
            if each.key == SERVICE and each.value.string_value is not None
        ),
        fallback,
    )


def _status(status: SpanStatus) -> StatusCode:
    match status:
        case SpanStatus(code=1):
            return "ok"
        case SpanStatus(code=2):
            return "error"
        case _:
            return "unset"


def _span(span: OtlpSpan, *, service: str) -> Span:
    return Span(
        trace_id=span.trace_id,
        span_id=span.span_id,
        parent_span_id=span.parent_span_id or None,
        service=service,
        name=span.name,
        started_at=_moment(span.start_time_unix_nano),
        ended_at=_moment(span.end_time_unix_nano),
        status=_status(span.status),
        attributes=_attributes(span.attributes),
    )


def _resource_spans(found: ResourceSpans, *, service: str) -> FrozenList[Span]:
    named = _service(found.resource, fallback=service)
    return FrozenList(
        _span(span, service=named)
        for scope in found.scope_spans
        for span in scope.spans
    )


def _spans(request: Export, *, service: str) -> FrozenList[Span]:
    return FrozenList(
        span
        for found in request.resource_spans
        for span in _resource_spans(found, service=service)
    )


def _reading(point: NumberPoint) -> float | None:
    if point.as_double is not None:
        return point.as_double
    return float(point.as_int) if point.as_int is not None else None


def _numbers(
    points: Sequence[NumberPoint], *, service: str, name: str, kind: NumberKind
) -> FrozenList[MetricPoint]:
    return FrozenList(
        Measurement(
            service=service,
            name=name,
            kind=kind,
            value=value,
            occurred_at=_moment(point.time_unix_nano),
            attributes=_attributes(point.attributes),
        )
        for point in points
        if (value := _reading(point)) is not None
    )


def _distribution(point: HistogramPoint) -> str:
    return _object((
        ("count", dumps(point.count)),
        ("bucket_counts", _array(FrozenList(map(dumps, point.bucket_counts)))),
        (
            "explicit_bounds",
            _array(FrozenList(map(_number, point.explicit_bounds))),
        ),
        ("min", _optional(point.least)),
        ("max", _optional(point.most)),
    ))


def _histograms(
    points: Sequence[HistogramPoint], *, service: str, name: str
) -> FrozenList[MetricPoint]:
    return FrozenList(
        Distribution(
            service=service,
            name=name,
            total=point.total,
            occurred_at=_moment(point.time_unix_nano),
            attributes=_object((
                *_pairs(point.attributes),
                (HISTOGRAM, _distribution(point)),
            )),
        )
        for point in points
    )


def _metric(metric: Metric, *, service: str) -> FrozenList[MetricPoint]:
    name = metric.name
    match metric:
        case Metric(sum=Sum(data_points=points, is_monotonic=monotonic)):
            return _numbers(
                points,
                service=service,
                name=name,
                kind="counter" if monotonic else "up_down_counter",
            )
        case Metric(gauge=Gauge(data_points=points)):
            return _numbers(points, service=service, name=name, kind="gauge")
        case Metric(histogram=Histogram(data_points=points)):
            return _histograms(points, service=service, name=name)
        case _:
            return FrozenList()


def _scope_points(
    scope: ScopeMetrics, *, service: str
) -> FrozenList[MetricPoint]:
    return FrozenList(
        point
        for metric in scope.metrics
        for point in _metric(metric, service=service)
    )


def _resource_metrics(
    found: ResourceMetrics, *, service: str
) -> FrozenList[MetricPoint]:
    named = _service(found.resource, fallback=service)
    return FrozenList(
        point
        for scope in found.scope_metrics
        for point in _scope_points(scope, service=named)
    )


def _points(request: Export, *, service: str) -> FrozenList[MetricPoint]:
    return FrozenList(
        point
        for found in request.resource_metrics
        for point in _resource_metrics(found, service=service)
    )


def _decoded(line: bytes) -> Export | None:
    try:
        return EXPORT.validate_json(line)
    except ValidationError:
        return None


def batch(lines: bytes, *, service: str) -> Batch:
    requests = FrozenList(
        request
        for line in lines.splitlines()
        if (request := _decoded(line)) is not None
    )
    return Batch(
        spans=FrozenList(
            span
            for request in requests
            for span in _spans(request, service=service)
        ),
        points=FrozenList(
            point
            for request in requests
            for point in _points(request, service=service)
        ),
    )
