from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import takewhile
from json import dumps
from typing import Final, final

from pydantic import TypeAdapter
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record

from tuner.core.telemetry import Span, StatusCode, json_object

SERVICE: Final = "github"

RUNS: Final = "github:runs:"

PULLS: Final = "github:pulls:"

WEB: Final = "https://github.com/"

COMPLETED: Final = "completed"

FAILURE: Final = "failure"

QUEUE_BRANCH: Final = "gh-readonly-queue/"

QUEUE_PULL: Final = "pr-"

ADDED: Final = "added_to_merge_queue"

REMOVED: Final = "removed_from_merge_queue"

MERGED: Final = "merged"

CLOSED: Final = "closed"

QUEUE_EVENTS: Final = FrozenOrderedSet((ADDED, REMOVED, MERGED))

NEXT_PAGE: Final = 'rel="next"'

STAMP: Final = "%Y-%m-%dT%H:%M:%SZ"

TRACE_BYTES: Final = 16

SPAN_BYTES: Final = 8

ACTION: Final = "RUN"

PULL_SPAN: Final = "pull request"

QUEUE_SPAN: Final = "merge queue"

RESULTS: Final[FrozenOrderedDict[str, str]] = FrozenOrderedDict((
    ("success", "success"),
    ("failure", "failure"),
    ("cancelled", "cancellation"),
    ("skipped", "skip"),
    ("timed_out", "timeout"),
    ("startup_failure", "error"),
))

ERRORS: Final = FrozenOrderedSet(("failure", "error", "timeout"))

LAST_SECOND: Final = timedelta(seconds=1)

type Value = str | int | float | None

type Attributes = Sequence[tuple[str, Value]]


@final
@record
class Repository:
    owner: str
    name: str


@final
@record
class Window:
    since: datetime | None = None
    until: datetime | None = None


UNBOUNDED: Final = Window()


@final
@record
class Numbered:
    number: int


@final
@record
class Run:
    id: int
    name: str
    event: str
    status: str
    conclusion: str | None
    head_branch: str | None
    head_sha: str
    html_url: str
    pull_requests: Sequence[Numbered]
    created_at: datetime
    run_started_at: datetime
    updated_at: datetime


@final
@record
class Runs:
    workflow_runs: Sequence[Run]


@final
@record
class Step:
    name: str
    conclusion: str | None


@final
@record
class Job:
    id: int
    name: str
    html_url: str
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    conclusion: str | None
    steps: Sequence[Step] = ()


@final
@record
class Jobs:
    jobs: Sequence[Job]


@final
@record
class Changed:
    number: int
    created_at: datetime
    updated_at: datetime


@final
@record
class Branch:
    ref: str


@final
@record
class Pull:
    id: int
    number: int
    title: str
    base: Branch
    head: Branch
    created_at: datetime
    merged_at: datetime | None
    closed_at: datetime | None
    additions: int
    deletions: int


@final
@record
class Event:
    event: str
    created_at: datetime | None = None


@final
@record
class Queued:
    event: str
    at: datetime


@final
@record
class Entry:
    added: datetime
    left: datetime
    outcome: str


RUNS_READ: Final = TypeAdapter(Runs)

JOBS_READ: Final = TypeAdapter(Jobs)

CHANGES_READ: Final[TypeAdapter[Sequence[Changed]]] = TypeAdapter(
    tuple[Changed, ...]
)

PULL_READ: Final = TypeAdapter(Pull)

EVENTS_READ: Final[TypeAdapter[Sequence[Event]]] = TypeAdapter(
    tuple[Event, ...]
)


def full_name(repo: Repository) -> str:
    return f"{repo.owner}/{repo.name}"


def repository_of(text: str) -> Repository:
    owner, _, name = text.partition("/")
    return Repository(owner=owner, name=name)


def runs_route(repo: Repository) -> str:
    return f"/repos/{full_name(repo)}/actions/runs"


def jobs_route(repo: Repository, *, run: int) -> str:
    return f"{runs_route(repo)}/{run}/jobs"


def pulls_route(repo: Repository) -> str:
    return f"/repos/{full_name(repo)}/pulls"


def pull_route(repo: Repository, *, number: int) -> str:
    return f"{pulls_route(repo)}/{number}"


def timeline_route(repo: Repository, *, number: int) -> str:
    return f"/repos/{full_name(repo)}/issues/{number}/timeline"


def has_next(link: str) -> bool:
    return any(NEXT_PAGE in part.replace(" ", "") for part in link.split(","))


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(STAMP)


def since(position: str | None, *, now: datetime, window: Window) -> datetime:
    if window.since is not None:
        return window.since
    if position is not None:
        return datetime.fromisoformat(position)
    day = now.astimezone(UTC)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def bounded(window: Window) -> bool:
    return window.since is not None or window.until is not None


def created(after: datetime, *, window: Window) -> str:
    match window.until:
        case datetime() as until:
            return f"{stamp(after)}..{stamp(until - LAST_SECOND)}"
        case None:
            return f">={stamp(after)}"


def _identifier(*key: object, size: int) -> str:
    text = ":".join(map(str, (SERVICE, *key)))
    return sha256(text.encode()).hexdigest()[: size * 2]


def run_trace(run: Run) -> str:
    return _identifier("run", run.id, size=TRACE_BYTES)


def run_span(run: Run) -> str:
    return _identifier("run", run.id, size=SPAN_BYTES)


def _queued_pull(branch: str | None) -> int | None:
    if branch is None or not branch.startswith(QUEUE_BRANCH):
        return None
    _, _, last = branch.rpartition("/")
    number, _, _ = last.removeprefix(QUEUE_PULL).partition("-")
    return int(number) if number.isdecimal() else None


def run_pull(run: Run) -> int | None:
    first = next(iter(run.pull_requests), None)
    return first.number if first is not None else _queued_pull(run.head_branch)


def needs_jobs(run: Run, *, stored: datetime | None) -> bool:
    return run.status == COMPLETED and run.updated_at != stored


def runs_cursor(runs: Sequence[Run], *, previous: datetime) -> datetime:
    if running := FrozenList(
        run.created_at for run in runs if run.status != COMPLETED
    ):
        return min(running)
    return max((run.created_at for run in runs), default=previous)


def _within(pull: Changed, *, window: Window) -> bool:
    return window.until is None or pull.created_at < window.until


def changed(
    page: Sequence[Changed], *, after: datetime, window: Window
) -> FrozenList[Changed]:
    return FrozenList(
        pull
        for pull in page
        if pull.updated_at >= after and _within(pull, window=window)
    )


def reaches(page: Sequence[Changed], *, after: datetime) -> bool:
    return all(pull.updated_at >= after for pull in page)


def pulls_cursor(found: Sequence[Changed], *, previous: datetime) -> datetime:
    return max((pull.updated_at for pull in found), default=previous)


def _encoded(attributes: Attributes) -> str:
    return json_object(
        FrozenList(
            (key, dumps(value))
            for key, value in attributes
            if value is not None
        )
    )


def _repository(repo: Repository) -> Attributes:
    return FrozenList((
        ("vcs.provider.name", SERVICE),
        ("vcs.owner.name", repo.owner),
        ("vcs.repository.name", repo.name),
        ("vcs.repository.url.full", WEB + full_name(repo)),
    ))


def _result(conclusion: str | None) -> str | None:
    match conclusion:
        case str() as known:
            return RESULTS.get(known, known)
        case None:
            return None


def _status(result: str | None) -> StatusCode:
    return "error" if result in ERRORS else "unset"


def _error(result: str | None, *, cause: str | None) -> str | None:
    if result not in ERRORS:
        return None
    return cause or result


def _failed_step(job: Job) -> str | None:
    return next(
        (step.name for step in job.steps if step.conclusion == FAILURE), None
    )


def _runner_wait(job: Job) -> float | None:
    match job.started_at:
        case datetime() as started:
            return (started - job.created_at).total_seconds()
        case None:
            return None


def _job_span(repo: Repository, *, run: Run, job: Job, ended: datetime) -> Span:
    result = _result(job.conclusion)
    return Span(
        trace_id=run_trace(run),
        span_id=_identifier("job", job.id, size=SPAN_BYTES),
        parent_span_id=run_span(run),
        service=SERVICE,
        name=job.name,
        started_at=job.started_at or job.created_at,
        ended_at=ended,
        status=_status(result),
        attributes=_encoded((
            *_repository(repo),
            ("cicd.pipeline.task.name", job.name),
            ("cicd.pipeline.task.run.id", str(job.id)),
            ("cicd.pipeline.task.run.result", result),
            ("cicd.pipeline.task.run.url.full", job.html_url),
            ("error.type", _error(result, cause=_failed_step(job))),
            ("github.job.runner_wait_seconds", _runner_wait(job)),
        )),
    )


def _run_span(repo: Repository, *, run: Run, jobs: Sequence[Job]) -> Span:
    result = _result(run.conclusion)
    pull = run_pull(run)
    failed = next((job.name for job in jobs if job.conclusion == FAILURE), None)
    return Span(
        trace_id=run_trace(run),
        span_id=run_span(run),
        parent_span_id=None,
        service=SERVICE,
        name=f"{ACTION} {run.name}",
        started_at=run.run_started_at,
        ended_at=run.updated_at,
        status=_status(result),
        attributes=_encoded((
            *_repository(repo),
            ("cicd.pipeline.name", run.name),
            ("cicd.pipeline.action.name", ACTION),
            ("cicd.pipeline.run.id", str(run.id)),
            ("cicd.pipeline.run.url.full", run.html_url),
            ("cicd.pipeline.result", result),
            ("error.type", _error(result, cause=failed)),
            ("vcs.ref.head.name", run.head_branch),
            ("vcs.ref.head.revision", run.head_sha),
            ("vcs.change.id", str(pull) if pull is not None else None),
            ("github.event_name", run.event),
        )),
    )


def run_spans(
    repo: Repository, *, run: Run, jobs: Sequence[Job]
) -> FrozenList[Span]:
    return FrozenList((
        _run_span(repo, run=run, jobs=jobs),
        *(
            _job_span(repo, run=run, job=job, ended=ended)
            for job in jobs
            if (ended := job.completed_at) is not None
        ),
    ))


def _queued(events: Sequence[Event]) -> FrozenList[Queued]:
    return FrozenList(
        Queued(event=event.event, at=at)
        for event in events
        if event.event in QUEUE_EVENTS and (at := event.created_at) is not None
    )


def _entry(added: Queued, *, later: Sequence[Queued]) -> Entry | None:
    match FrozenList(takewhile(lambda each: each.event != ADDED, later)):
        case [first, *_] as held:
            merged = any(each.event == MERGED for each in held)
            return Entry(
                added=added.at,
                left=first.at,
                outcome=MERGED if merged else REMOVED,
            )
        case _:
            return None


def entries(events: Sequence[Event]) -> FrozenList[Entry]:
    queued = _queued(events)
    return FrozenList(
        entry
        for index, each in enumerate(queued)
        if each.event == ADDED
        and (entry := _entry(each, later=queued[index + 1 :])) is not None
    )


def _change(repo: Repository, *, pull: Pull) -> Attributes:
    return FrozenList((*_repository(repo), ("vcs.change.id", str(pull.number))))


def _entry_span(repo: Repository, *, pull: Pull, entry: Entry) -> Span:
    return Span(
        trace_id=_identifier("pull", pull.id, size=TRACE_BYTES),
        span_id=_identifier(
            "queue", pull.id, stamp(entry.added), size=SPAN_BYTES
        ),
        parent_span_id=_identifier("pull", pull.id, size=SPAN_BYTES),
        service=SERVICE,
        name=QUEUE_SPAN,
        started_at=entry.added,
        ended_at=entry.left,
        status="unset",
        attributes=_encoded((
            *_change(repo, pull=pull),
            ("github.merge_queue.outcome", entry.outcome),
        )),
    )


def _pull_span(repo: Repository, *, pull: Pull, ended: datetime) -> Span:
    return Span(
        trace_id=_identifier("pull", pull.id, size=TRACE_BYTES),
        span_id=_identifier("pull", pull.id, size=SPAN_BYTES),
        parent_span_id=None,
        service=SERVICE,
        name=PULL_SPAN,
        started_at=pull.created_at,
        ended_at=ended,
        status="unset",
        attributes=_encoded((
            *_change(repo, pull=pull),
            ("vcs.change.title", pull.title),
            ("vcs.change.state", MERGED if pull.merged_at else CLOSED),
            ("vcs.ref.head.name", pull.head.ref),
            ("vcs.ref.base.name", pull.base.ref),
            ("github.pull_request.additions", pull.additions),
            ("github.pull_request.deletions", pull.deletions),
        )),
    )


def pull_spans(
    repo: Repository, *, pull: Pull, events: Sequence[Event]
) -> FrozenList[Span]:
    ended = pull.merged_at or pull.closed_at
    return FrozenList((
        *(
            (_pull_span(repo, pull=pull, ended=ended),)
            if ended is not None
            else ()
        ),
        *(
            _entry_span(repo, pull=pull, entry=entry)
            for entry in entries(events)
        ),
    ))
