from datetime import UTC, date, datetime, timedelta
from typing import Final
lazy from pathlib import Path

from std.collections import FrozenList
from std.result import Ok

from tests.support import opened
from tuner.core.command import Report, asked
from tuner.core.telemetry import Batch, Measurement, Span
from tuner.shell import store

AT: Final = datetime(2026, 12, 8, 9, tzinfo=UTC)


def _check(number: int, *, attributes: str) -> Span:
    return Span(
        service="standards",
        name="check",
        trace_id="trace",
        span_id=str(number),
        parent_span_id="run",
        started_at=AT,
        ended_at=AT + timedelta(seconds=13),
        status="ok",
        attributes=attributes,
    )


def test_qa_compares_only_observed_units_and_full_commands(
    tmp_path: Path,
) -> None:
    command = asked(("report", "qa"))
    assert isinstance(command, Report)
    with opened(tmp_path) as target:
        _ = target.execute(
            "insert into qa_targets values ('run', 8), ('command', 6), ('mutation', 4)"
        )
        store.add(
            target,
            batch=Batch(
                spans=FrozenList((
                    _check(
                        1,
                        attributes='{"repo":"demo","part":".","kind":"command","check":"fixtures","outcome":"passed","scope":".","units":1}',
                    ),
                    _check(
                        2,
                        attributes='{"repo":"demo","part":"src","kind":"check","check":"mutation","outcome":"passed","scope":"batch","units":2,"scope_seconds":{"f":7,"g":4}}',
                    ),
                    _check(
                        3,
                        attributes='{"repo":"demo","part":"src","kind":"check","check":"mutation","outcome":"passed","scope":"unmeasured","units":2}',
                    ),
                    _check(
                        4,
                        attributes='{"repo":"peer","kind":"command","check":"other","outcome":"passed","units":1}',
                    ),
                )),
                points=FrozenList((
                    Measurement(
                        service="standards",
                        name="checks.elapsed",
                        kind="gauge",
                        value=11.5,
                        occurred_at=AT,
                        attributes='{"repo":"demo","mode":"run","scope":"full","outcome":"failed"}',
                    ),
                    Measurement(
                        service="standards",
                        name="checks.elapsed",
                        kind="gauge",
                        value=1.5,
                        occurred_at=AT,
                        attributes='{"repo":"demo","mode":"run","scope":"static","outcome":"passed"}',
                    ),
                )),
            ),
        )
        answer = store.query(
            target, sql=command.sql, parameters=(date(2026, 12, 8), "org/demo")
        )
        assert isinstance(answer, Ok)
        _, rows = answer.value
        assert rows == (
            (
                "09:00:00",
                "demo",
                ".",
                "fixtures",
                ".",
                "passed",
                13.0,
                6.0,
                7.0,
            ),
            ("09:00:00", "demo", ".", "run", "full", "failed", 11.5, 8.0, 3.5),
            (
                "09:00:00",
                "demo",
                ".",
                "run",
                "static",
                "passed",
                1.5,
                None,
                None,
            ),
            (
                "09:00:00",
                "demo",
                "src",
                "mutation",
                "f",
                "passed",
                7.0,
                4.0,
                3.0,
            ),
            (
                "09:00:00",
                "demo",
                "src",
                "mutation",
                "g",
                "passed",
                4.0,
                4.0,
                0.0,
            ),
            (
                "09:00:00",
                "demo",
                "src",
                "mutation",
                "unmeasured",
                "passed",
                13.0,
                None,
                None,
            ),
        )
