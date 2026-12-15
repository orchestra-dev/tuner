from typing import Final

from std.collections import FrozenList
lazy from duckdb import DuckDBPyConnection

lazy from tuner.core.retention import Retention

_PROJECT: Final = """
create or replace view standards_check_executions as
select rowid as stored_row, ended_at, ended_at::date as day, name as kind,
    coalesce(attributes->>'repo', '') as repo,
    coalesce(attributes->>'part', '') as part,
    coalesce(attributes->>'language', '') as language,
    coalesce(attributes->>'check', '') as check_name,
    coalesce(attributes->>'mode', '') as mode,
    coalesce(attributes->>'environment', '') as environment,
    coalesce(attributes->>'outcome', status, '') as outcome,
    epoch(ended_at - started_at) as seconds
from spans where service = 'standards' and name in ('run', 'check', 'verify')
"""

_ARCHIVE: Final = """
create table if not exists standards_check_archive (
    day date, kind text, repo text, part text, language text, check_name text,
    mode text, environment text, outcome text,
    spans bigint, seconds double, fastest_seconds double, slowest_seconds double,
    primary key (day, kind, repo, part, language, check_name, mode, environment, outcome)
)
"""

_SUMMARY: Final = """
create or replace view standards_check_daily as
select day, kind, repo, part, language, check_name, mode, environment, outcome, sum(spans)::bigint as spans, sum(seconds) as seconds,
    min(fastest_seconds) as fastest_seconds,
    max(slowest_seconds) as slowest_seconds
from (
    select * from standards_check_archive
    union all
    select day, kind, repo, part, language, check_name, mode, environment, outcome, 1, seconds, seconds, seconds
    from standards_check_executions
)
group by all
"""

SCHEMA: Final = FrozenList((
    _PROJECT,
    _ARCHIVE,
    _SUMMARY,
    """
    create table if not exists standards_check_batches (
        name text primary key, collected_on date
    )
    """,
))

_ROLLUP: Final = """
insert into standards_check_archive
select day, kind, repo, part, language, check_name, mode, environment, outcome, count(*), sum(seconds), min(seconds), max(seconds)
from standards_check_executions
where ended_at < ? and day >= ?
group by all
on conflict (day, kind, repo, part, language, check_name, mode, environment, outcome) do update set
    spans = standards_check_archive.spans + excluded.spans,
    seconds = standards_check_archive.seconds + excluded.seconds,
    fastest_seconds = least(standards_check_archive.fastest_seconds, excluded.fastest_seconds),
    slowest_seconds = greatest(standards_check_archive.slowest_seconds, excluded.slowest_seconds)
"""

_PRUNE_RAW: Final = "delete from spans where service = 'standards' and name in ('run', 'check', 'verify') and ended_at < ?"


def settled(target: DuckDBPyConnection, *, retention: Retention) -> None:
    _ = target.begin()
    _ = target.execute(_ROLLUP, (retention.raw, retention.daily))
    _ = target.execute(_PRUNE_RAW, (retention.raw,))
    _ = target.execute(
        "delete from standards_check_archive where day < ?", (retention.daily,)
    )
    _ = target.execute(
        "delete from standards_check_batches where collected_on < ?",
        (retention.daily,),
    )
    _ = target.commit()
