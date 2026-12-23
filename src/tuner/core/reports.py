from typing import Final

from std.collections import FrozenList, FrozenOrderedDict

VIEWS: Final = FrozenList((
    """create or replace view qa_timings as
with executions as (
    select started_at as measured_at, attributes->>'repo' as repo, attributes->>'part' as part,
        attributes->>'check' as operation, attributes->>'kind' as kind,
        attributes->>'scope' as scope, attributes->>'outcome' as outcome,
        epoch(ended_at - started_at) as seconds, try_cast(attributes->>'units' as int) as units,
        try_cast(attributes->>'scope_seconds' as json) as timings
    from spans where service = 'standards' and name = 'check'
), readings as (
    select measured_at, repo, part, operation, coalesce(unit.key, scope) as scope, outcome,
        coalesce(unit.value::double, seconds) as seconds,
        case when unit.key is null and units is distinct from 1 then null
             when kind = 'command' then 'command'
             when operation = 'mutation' then 'mutation'
             when operation in ('test', 'doctest') then 'test'
             when kind = 'check' then 'static' end as category
    from executions left join lateral json_each(timings) unit on true
    union all
    select occurred_at, attributes->>'repo', '.', attributes->>'mode', attributes->>'scope',
        attributes->>'outcome', value,
        case when attributes->>'scope' = 'full' then attributes->>'mode' end
    from metric_points where service = 'standards' and name = 'checks.elapsed'
)
select readings.*, qa_targets.seconds as target_seconds,
    readings.seconds - qa_targets.seconds as difference_seconds
from readings left join qa_targets using (category)""",
    """create or replace view github_runs as select trace_id, span_id, started_at, status,
    (attributes->>'vcs.owner.name') || '/' || (attributes->>'vcs.repository.name') as repo,
    attributes->>'cicd.pipeline.run.id' as run,
    attributes->>'cicd.pipeline.name' as workflow,
    attributes->>'github.event_name' as event,
    attributes->>'cicd.pipeline.result' as result,
    attributes->>'error.type' as failed_job
from spans where service = 'github' and attributes->>'cicd.pipeline.run.id' is not null""",
    """create or replace view github_jobs as select trace_id, span_id, name, started_at, ended_at, status,
    epoch(ended_at - started_at) as seconds,
    coalesce((attributes->>'github.job.runner_wait_seconds')::double, 0) as wait,
    attributes->>'error.type' as failed_step
from spans where service = 'github' and attributes->>'cicd.pipeline.task.run.id' is not null""",
    """create or replace view github_pulls as select trace_id, span_id, started_at, ended_at,
    (attributes->>'vcs.owner.name') || '/' || (attributes->>'vcs.repository.name') as repo,
    (attributes->>'vcs.change.id')::int as pull,
    left(attributes->>'vcs.change.title', 60) as title,
    attributes->>'vcs.change.state' as state,
    (attributes->>'github.pull_request.additions')::int as additions,
    (attributes->>'github.pull_request.deletions')::int as deletions
from spans where service = 'github' and name = 'pull request' and parent_span_id is null""",
    """create or replace view merge_queue_entries as select trace_id, parent_span_id, started_at, ended_at,
    attributes->>'github.merge_queue.outcome' as outcome
from spans where service = 'github' and name = 'merge queue'""",
    """create or replace view agent_spans as select trace_id, span_id, parent_span_id, started_at, ended_at,
    attributes->>'gen_ai.conversation.id' as session,
    attributes->>'claude_code.repository' as repository,
    attributes->>'gen_ai.request.model' as model,
    (attributes->>'claude_code.tool_calls')::bigint as tool_calls,
    (attributes->>'gen_ai.usage.input_tokens')::bigint as input_tokens,
    (attributes->>'gen_ai.usage.output_tokens')::bigint as output_tokens,
    (attributes->>'gen_ai.usage.cache_read.input_tokens')::bigint as cache_read_tokens,
    (attributes->>'gen_ai.usage.cache_creation.input_tokens')::bigint as cache_write_tokens
from spans where service = 'claude-code'""",
))

RUNS: Final = """select workflow, event, count(distinct runs.trace_id) as runs,
    count(distinct runs.trace_id) filter (where runs.status = 'error') as failed,
    count(distinct runs.trace_id) filter (where result = 'cancellation') as cancelled,
    round(coalesce(sum(jobs.seconds), 0) / 60) as runner_minutes
from github_runs runs left join github_jobs jobs using (trace_id)
where runs.started_at::date = $1 and ($2::text is null or repo = $2)
group by workflow, event
order by runs desc, workflow, event"""

GATE: Final = """select run, workflow, event, result, strftime(runs.started_at, '%H:%M') as started,
    count(jobs.span_id) as jobs,
    round(epoch(max(jobs.ended_at) - runs.started_at)) as critical_path_seconds,
    arg_max(jobs.name, jobs.seconds) as longest_job,
    round(max(jobs.seconds)) as longest_job_seconds,
    round(max(jobs.wait)) as runner_wait_seconds,
    round(coalesce(sum(jobs.seconds), 0) / 60, 1) as runner_minutes
from github_runs runs left join github_jobs jobs using (trace_id)
where runs.started_at::date = $1 and ($2::text is null or repo = $2)
group by run, workflow, event, result, runs.started_at
order by runs.started_at, run"""

FAILURES: Final = """select workflow, event, failed_job, coalesce(jobs.failed_step, failed_job) as cause,
    count(distinct runs.trace_id) as runs
from github_runs runs left join github_jobs jobs on jobs.trace_id = runs.trace_id and jobs.status = 'error'
where runs.status = 'error' and runs.started_at::date = $1
    and ($2::text is null or repo = $2)
group by all
order by runs desc, workflow, event, failed_job, cause"""

LANDING: Final = """select pulls.pull, title, strftime(pulls.ended_at, '%H:%M') as merged,
    round(epoch(pulls.ended_at - pulls.started_at) / 60) as lead_minutes,
    count(queue_entries.outcome) as queue_entries,
    count(queue_entries.outcome) filter (where outcome <> 'merged') as removed,
    round(coalesce(sum(epoch(queue_entries.ended_at - queue_entries.started_at)), 0) / 60, 1)
        as queue_minutes
from github_pulls pulls left join merge_queue_entries queue_entries on queue_entries.trace_id = pulls.trace_id
    and queue_entries.parent_span_id = pulls.span_id
where state = 'merged' and pulls.ended_at::date = $1
    and ($2::text is null or repo = $2)
group by pulls.pull, title, pulls.started_at, pulls.ended_at
order by pulls.ended_at, pulls.pull"""

VOLUME: Final = """select coalesce(pull::text, 'total') as pull, title, sum(additions) as additions,
    sum(deletions) as deletions, sum(additions) - sum(deletions) as net
from github_pulls pulls
where state = 'merged' and ended_at::date = $1 and ($2::text is null or repo = $2)
group by grouping sets ((pull, title), ())
having count(*) > 0
order by grouping(pull), pull"""

AGENTS: Final = """select sessions.session, sessions.repository, sessions.model,
    strftime(sessions.started_at, '%H:%M') as started,
    round(epoch(sessions.ended_at - sessions.started_at) / 60, 1) as minutes,
    count(*) filter (where agent.parent_span_id is not null) as sub_agents,
    sum(agent.tool_calls) as tool_calls,
    sum(agent.input_tokens) as input_tokens,
    sum(agent.output_tokens) as output_tokens,
    sum(agent.cache_read_tokens) as cache_read_tokens,
    sum(agent.cache_write_tokens) as cache_write_tokens
from agent_spans sessions join agent_spans agent on agent.trace_id = sessions.trace_id
where sessions.parent_span_id is null
    and sessions.started_at::date <= $1 and sessions.ended_at::date >= $1
    and ($2::text is null
        or regexp_extract(sessions.repository, '[^/]+$') = split_part($2, '/', 2))
group by sessions.session, sessions.repository, sessions.model,
    sessions.started_at, sessions.ended_at
order by sessions.started_at, sessions.session"""

QA: Final = """select strftime(measured_at, '%H:%M:%S') as measured, repo, part, operation, scope,
    outcome, seconds, target_seconds, difference_seconds
from qa_timings
where measured_at::date = $1 and ($2::text is null or repo = regexp_extract($2, '[^/]+$'))
order by measured_at, repo, part, operation, scope"""

REPORTS: Final[FrozenOrderedDict[str, str]] = FrozenOrderedDict((
    ("landing", LANDING),
    ("gate", GATE),
    ("qa", QA),
    ("runs", RUNS),
    ("failures", FAILURES),
    ("agents", AGENTS),
    ("volume", VOLUME),
))
