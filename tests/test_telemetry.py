from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from std.collections import FrozenList
from std.result import Ok

from tests.support import opened
from tuner.core.telemetry import Batch, Span
from tuner.shell import store, telemetry
lazy from tuner.shell.store import Store

FIXTURES: Final = Path(__file__).parent / "fixtures" / "telemetry"

NOW: Final = datetime(2026, 12, 15, tzinfo=UTC)

TRACES: Final = Path("standards", "traces.jsonl")

COLLECTED: Final = "telemetry: 5 spans, 4 metric points\n"

SPANS: Final = (
    "select span_id, parent_span_id, service, name, status,"
    " epoch(ended_at - started_at), attributes::text"
    " from spans order by span_id"
)

CRITICAL_PATH: Final = """with recursive path(span_id, name, depth) as (
    select span_id, name, 0 from spans where parent_span_id is null
    union all
    select child.span_id, child.name, path.depth + 1
    from path join spans child on child.parent_span_id = path.span_id
    where child.ended_at = (
        select max(ended_at) from spans sibling
        where sibling.parent_span_id = path.span_id
    )
)
select name from path order by depth"""

POINTS: Final = (
    "select service, name, kind, value, occurred_at::text, attributes::text"
    " from metric_points order by name"
)

LATER: Final = (
    b'{"resourceSpans":[{"scopeSpans":[{"spans":[{"traceId":"ab","spanId":"06",'
    b'"name":"later","startTimeUnixNano":"0","endTimeUnixNano":"1000"}]}]}]}\n'
)


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "telemetry"
    for fixture in FIXTURES.rglob("*.jsonl"):
        copy = root / fixture.relative_to(FIXTURES)
        copy.parent.mkdir(parents=True, exist_ok=True)
        _ = copy.write_bytes(fixture.read_bytes())
    return root


def _rows(target: Store, sql: str) -> FrozenList[FrozenList[object]]:
    answer = store.query(target, sql=sql)
    assert isinstance(answer, Ok)
    _, rows = answer.value
    return rows


def test_a_span_tree_keeps_its_parent_links_and_gives_its_critical_path(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    assert telemetry.collect(target, root=_root(tmp_path), now=NOW) == COLLECTED
    assert _rows(target, SPANS) == (
        (
            "0000000000000001",
            None,
            "standards",
            "check run",
            "error",
            10.0,
            '{"vcs.repository.name":"tuner","checks.parts":2}',
        ),
        (
            "0000000000000002",
            "0000000000000001",
            "standards",
            "lint",
            "ok",
            3.0,
            "{}",
        ),
        (
            "0000000000000003",
            "0000000000000001",
            "standards",
            "test",
            "unset",
            8.0,
            "{}",
        ),
        (
            "0000000000000004",
            "0000000000000003",
            "standards",
            "unit",
            "unset",
            3.0,
            "{}",
        ),
        (
            "0000000000000005",
            "0000000000000003",
            "standards",
            "mutation",
            "unset",
            4.5,
            '{"flags":[true,0.5],"scope":{"part":"python"}}',
        ),
    )
    assert _rows(target, CRITICAL_PATH) == (
        ("check run",),
        ("test",),
        ("mutation",),
    )


def test_counter_histogram_and_gauge_points_land_with_kind_and_attributes(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    _ = telemetry.collect(target, root=_root(tmp_path), now=NOW)
    at = "2026-12-08 12:01:00+00"
    assert _rows(target, POINTS) == (
        ("librarian", "librarian.index_bytes", "gauge", 2048.5, at, "{}"),
        (
            "librarian",
            "librarian.keying",
            "histogram",
            1.5,
            at,
            (
                '{"repo":"tuner","histogram":{"count":3,"bucket_counts":[1,2,0],'
                '"explicit_bounds":[0.25,1.0],"min":0.1,"max":0.9}}'
            ),
        ),
        (
            "librarian",
            "librarian.open_leases",
            "up_down_counter",
            -1.0,
            at,
            "{}",
        ),
        (
            "librarian",
            "librarian.refreshes",
            "counter",
            3.0,
            at,
            '{"repo":"tuner"}',
        ),
    )


def test_a_second_collect_adds_nothing_and_a_partial_line_waits(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    root = _root(tmp_path)
    _ = telemetry.collect(target, root=root, now=NOW)
    with (root / TRACES).open("ab") as stream:
        _ = stream.write(LATER[:30])
    assert telemetry.collect(target, root=root, now=NOW) == (
        "telemetry: 0 spans, 0 metric points\n"
    )
    with (root / TRACES).open("ab") as stream:
        _ = stream.write(LATER[30:])
    assert telemetry.collect(target, root=root, now=NOW) == (
        "telemetry: 1 spans, 0 metric points\n"
    )
    assert _rows(
        target, "select service, count(*) from spans group by 1 order by 1"
    ) == (("standards", 6),)
    assert _rows(target, "select count(*) from metric_points") == ((4,),)


def test_a_line_that_is_no_export_request_is_passed_over(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    root = tmp_path / "telemetry"
    (root / "home").mkdir(parents=True)
    _ = (root / "home" / "broken.jsonl").write_bytes(b'{"resourceSpans":7}\n')
    assert telemetry.collect(target, root=root, now=NOW) == (
        "telemetry: 0 spans, 0 metric points\n"
    )
    assert _rows(target, "select source, position from cursors") == (
        ("telemetry:home/broken.jsonl", "20"),
    )


def _execution(span: str, *, age: int, service: str = "standards") -> Span:
    ended = NOW - timedelta(days=age)
    return Span(
        trace_id=span,
        span_id=span,
        parent_span_id=None,
        service=service,
        name="check",
        started_at=ended - timedelta(seconds=3),
        ended_at=ended,
        status="ok",
        attributes=(
            '{"repo":"demo","part":"core","language":"python","check":"lint",'
            '"mode":"run","environment":"local","outcome":"passed"}'
        ),
    )


def test_collect_rolls_old_standard_checks_into_daily_history(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    root = tmp_path / "telemetry"
    store.add(
        target,
        batch=Batch(
            spans=FrozenList((
                _execution("recent", age=30),
                _execution("aged", age=31),
                _execution("expired", age=366),
                _execution("unrelated", age=366, service="librarian"),
            )),
            points=FrozenList(),
        ),
    )
    _ = telemetry.collect(target, root=root, now=NOW)
    assert _rows(target, "select span_id from spans order by 1") == (
        ("recent",),
        ("unrelated",),
    )
    daily = "select sum(spans), sum(seconds) from standards_check_daily"
    assert _rows(target, daily) == ((2, 6.0),)
    store.add(
        target,
        batch=Batch(
            spans=FrozenList((_execution("late", age=31),)), points=FrozenList()
        ),
    )
    _ = telemetry.collect(target, root=root, now=NOW)
    assert _rows(target, daily) == ((3, 9.0),)
    target.close()
    reopened = opened(tmp_path)
    _ = telemetry.collect(reopened, root=root, now=NOW + timedelta(days=335))
    assert _rows(reopened, daily) == ((1, 3.0),)


def _ready_batch(root: Path) -> Path:
    path = (
        root / "standards/checks-4f957abd13db4e30add87316a14fa3b7.ready.jsonl"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


READY_BATCH: Final = b'{"resourceSpans":[{"scopeSpans":[{"spans":[{"traceId":"a","spanId":"b","name":"run","startTimeUnixNano":"1796731200000000000","endTimeUnixNano":"1796731200000000000"}]}]}]}\n'


def test_ready_standard_batches_are_removed_and_replays_are_ignored(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    root = tmp_path / "telemetry"
    ready = _ready_batch(root)
    _ = ready.write_bytes(READY_BATCH)
    assert telemetry.collect(target, root=root, now=NOW) == (
        "telemetry: 1 spans, 0 metric points\n"
    )
    assert not ready.exists()
    target.close()
    reopened = opened(tmp_path)
    _ = ready.write_bytes(READY_BATCH)
    _ = telemetry.collect(reopened, root=root, now=NOW + timedelta(days=31))
    assert not ready.exists()
    assert _rows(reopened, "select count(*) from spans") == ((0,),)
    daily = "select count(*) from standards_check_daily"
    assert _rows(reopened, daily) == ((1,),)


def test_replaying_expired_check_batches_does_not_restore_history(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    root = tmp_path / "telemetry"
    ready = _ready_batch(root)
    _ = ready.write_bytes(READY_BATCH)
    _ = telemetry.collect(target, root=root, now=NOW)
    expired = NOW + timedelta(days=366)
    _ = telemetry.collect(target, root=root, now=expired)
    _ = ready.write_bytes(READY_BATCH)
    assert telemetry.collect(target, root=root, now=expired) == (
        "telemetry: 0 spans, 0 metric points\n"
    )
    assert not ready.exists()
    assert _rows(target, "select count(*) from standards_check_daily") == (
        (0,),
    )
