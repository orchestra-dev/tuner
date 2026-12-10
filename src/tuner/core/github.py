from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final, final

from pydantic import TypeAdapter
from standards_runtime.collections import FrozenList, FrozenOrderedSet
from standards_runtime.records import record

RUNS: Final = "github:runs:"

PULLS: Final = "github:pulls:"

COMPLETED: Final = "completed"

QUEUE_BRANCH: Final = "gh-readonly-queue/"

QUEUE_PULL: Final = "pr-"

QUEUE_EVENTS: Final = FrozenOrderedSet((
    "added_to_merge_queue",
    "removed_from_merge_queue",
    "merged",
))

STAMP: Final = "%Y-%m-%dT%H:%M:%SZ"

RUN_UPSERT: Final = (
    "insert or replace into runs values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

JOB_UPSERT: Final = (
    "insert or replace into jobs values (?, ?, ?, ?, ?, ?, ?, ?)"
)

PULL_UPSERT: Final = (
    "insert or replace into pulls values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

QUEUE_CLEAR: Final = "delete from queue_events where repo = ? and pr = ?"

QUEUE_ADD: Final = "insert into queue_events values (?, ?, ?, ?, ?)"

RUN_COMPLETED: Final = "select completed_at from runs where run_id = ?"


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
class Job:
    id: int
    run_id: int
    name: str
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    conclusion: str | None


@final
@record
class Jobs:
    jobs: Sequence[Job]


@final
@record
class Changed:
    number: int
    updated_at: datetime


@final
@record
class Branch:
    ref: str


@final
@record
class Pull:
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


RUNS_READ: Final = TypeAdapter(Runs)

JOBS_READ: Final = TypeAdapter(Jobs)

CHANGES_READ: Final[TypeAdapter[Sequence[Changed]]] = TypeAdapter(
    tuple[Changed, ...]
)

PULL_READ: Final = TypeAdapter(Pull)

EVENTS_READ: Final[TypeAdapter[Sequence[Event]]] = TypeAdapter(
    tuple[Event, ...]
)


def runs_route(repo: str) -> str:
    return f"/repos/{repo}/actions/runs"


def jobs_route(repo: str, *, run: int) -> str:
    return f"{runs_route(repo)}/{run}/jobs"


def pulls_route(repo: str) -> str:
    return f"/repos/{repo}/pulls"


def pull_route(repo: str, *, number: int) -> str:
    return f"{pulls_route(repo)}/{number}"


def timeline_route(repo: str, *, number: int) -> str:
    return f"/repos/{repo}/issues/{number}/timeline"


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(STAMP)


def since(position: str | None, *, now: datetime) -> datetime:
    if position is not None:
        return datetime.fromisoformat(position)
    day = now.astimezone(UTC)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _queued_pull(branch: str | None) -> int | None:
    if branch is None or not branch.startswith(QUEUE_BRANCH):
        return None
    _, _, last = branch.rpartition("/")
    number, _, _ = last.removeprefix(QUEUE_PULL).partition("-")
    return int(number) if number.isdecimal() else None


def run_pull(run: Run) -> int | None:
    first = next(iter(run.pull_requests), None)
    return first.number if first is not None else _queued_pull(run.head_branch)


def completed_at(run: Run) -> datetime | None:
    return run.updated_at if run.status == COMPLETED else None


def needs_jobs(run: Run, *, stored: datetime | None) -> bool:
    finished = completed_at(run)
    return finished is not None and finished != stored


def runs_cursor(runs: Sequence[Run], *, previous: datetime) -> datetime:
    if running := FrozenList(
        run.created_at for run in runs if completed_at(run) is None
    ):
        return min(running)
    return max((run.created_at for run in runs), default=previous)


def changed(page: Sequence[Changed], *, after: datetime) -> FrozenList[Changed]:
    return FrozenList(pull for pull in page if pull.updated_at >= after)


def reaches(page: Sequence[Changed], *, after: datetime) -> bool:
    return all(pull.updated_at >= after for pull in page)


def pulls_cursor(found: Sequence[Changed], *, previous: datetime) -> datetime:
    return max((pull.updated_at for pull in found), default=previous)


def run_row(repo: str, *, run: Run) -> FrozenList[object]:
    return FrozenList((
        repo,
        run.id,
        run.name,
        run.event,
        run.head_branch,
        run.head_sha,
        run_pull(run),
        run.created_at,
        run.run_started_at,
        completed_at(run),
        run.conclusion,
    ))


def job_row(repo: str, *, job: Job) -> FrozenList[object]:
    return FrozenList((
        repo,
        job.id,
        job.run_id,
        job.name,
        job.created_at,
        job.started_at,
        job.completed_at,
        job.conclusion,
    ))


def pull_row(repo: str, *, pull: Pull) -> FrozenList[object]:
    return FrozenList((
        repo,
        pull.number,
        pull.title,
        pull.base.ref,
        pull.head.ref,
        pull.created_at,
        pull.merged_at,
        pull.closed_at,
        pull.additions,
        pull.deletions,
    ))


def queue_rows(
    repo: str, *, number: int, events: Sequence[Event]
) -> FrozenList[FrozenList[object]]:
    return FrozenList(
        FrozenList((repo, number, event.event, event.created_at, None))
        for event in events
        if event.event in QUEUE_EVENTS
    )
