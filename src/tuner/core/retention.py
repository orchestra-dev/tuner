from datetime import UTC, timedelta
from typing import Final, final
lazy from datetime import date, datetime

from std.collections import FrozenList
from std.record import record

from tuner.core.telemetry import Batch
lazy from tuner.core.telemetry import Span

SERVICE: Final = "standards"

EXECUTIONS: Final = FrozenList(("run", "check", "verify"))

RAW_WINDOW: Final = timedelta(days=30)

DAILY_WINDOW: Final = timedelta(days=365)


@final
@record
class Retention:
    raw: datetime
    daily: date


def retention(now: datetime) -> Retention:
    utc = now.astimezone(UTC)
    return Retention(raw=utc - RAW_WINDOW, daily=utc.date() - DAILY_WINDOW)


def _expired(span: Span, *, oldest: date) -> bool:
    return (
        span.service == SERVICE
        and span.name in EXECUTIONS
        and span.ended_at.astimezone(UTC).date() < oldest
    )


def retained(batch: Batch, *, since: date) -> Batch:
    return Batch(
        spans=FrozenList(
            span for span in batch.spans if not _expired(span, oldest=since)
        ),
        points=batch.points,
    )
