from collections.abc import Sequence
from datetime import datetime
from functools import partial
from itertools import chain
from typing import Final, final
lazy from collections.abc import Callable, Mapping
lazy from pathlib import Path

from home.core import configuration
from home.core.github.access import AccessError, read_failure, repositories_of
from home.core.issue.tracking import ReadFailure
from home.core.refusal import Refused
from home.shell import files, parallel
from home.shell.github.client import (
    PAGE_SIZE,
    Client,
    Host,
    connect_board,
    decoded,
    fetch,
    has_next,
)
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record
lazy from pydantic import TypeAdapter

from tuner.core import github
from tuner.core.github import Event, Jobs, Pull, Run
from tuner.shell import store
lazy from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

TABLES: Final = "runs, jobs, pulls, queue_events"

RUNS_QUERY: Final = "created"

PULLS_QUERY: Final[FrozenOrderedDict[str, str]] = FrozenOrderedDict((
    ("state", "all"),
    ("sort", "updated"),
    ("direction", "desc"),
))

NO_QUERY: Final = FrozenOrderedDict[str, str]()


@final
@record
class Pulled:
    pull: Pull
    events: FrozenList[Event]


def _always(_page: object) -> bool:
    return True


def _page[T](
    client: Client,
    *,
    route: str,
    asked: Mapping[str, str],
    schema: TypeAdapter[T],
) -> tuple[T, bool] | ReadFailure:
    reply = fetch(client, "GET", route, asked)
    if isinstance(reply, AccessError):
        return read_failure(reply)
    read = decoded(reply, schema)
    if isinstance(read, AccessError):
        return ReadFailure.INVALID_RESPONSE
    return read, has_next(reply)


@final
@record
class Listing[T]:
    route: str
    query: Mapping[str, str]
    schema: TypeAdapter[T]
    more: Callable[[T], bool] = _always


def _listed[T](
    client: Client, *, listing: Listing[T], found: Sequence[T] = ()
) -> FrozenList[T] | ReadFailure:
    asked = FrozenOrderedDict(listing.query) | FrozenOrderedDict((
        ("per_page", PAGE_SIZE),
        ("page", str(len(found) + 1)),
    ))
    read = _page(
        client, route=listing.route, asked=asked, schema=listing.schema
    )
    if isinstance(read, ReadFailure):
        return read
    items, later = read
    pages = FrozenList((*found, items))
    if later and listing.more(items):
        return _listed(client, listing=listing, found=pages)
    return pages


def _one[T](
    client: Client, *, route: str, schema: TypeAdapter[T]
) -> T | ReadFailure:
    reply = fetch(client, "GET", route)
    if isinstance(reply, AccessError):
        return read_failure(reply)
    read = decoded(reply, schema)
    return (
        ReadFailure.INVALID_RESPONSE if isinstance(read, AccessError) else read
    )


def _jobs(run: int, *, client: Client) -> FrozenList[Jobs] | ReadFailure:
    return _listed(
        client,
        listing=Listing(
            route=github.jobs_route(str(client.repository), run=run),
            query=NO_QUERY,
            schema=github.JOBS_READ,
        ),
    )


def _pulled(number: int, *, client: Client) -> Pulled | ReadFailure:
    repo = str(client.repository)
    pull = _one(
        client,
        route=github.pull_route(repo, number=number),
        schema=github.PULL_READ,
    )
    if isinstance(pull, ReadFailure):
        return pull
    events = _listed(
        client,
        listing=Listing(
            route=github.timeline_route(repo, number=number),
            query=NO_QUERY,
            schema=github.EVENTS_READ,
        ),
    )
    if isinstance(events, ReadFailure):
        return events
    return Pulled(
        pull=pull, events=FrozenList(each for page in events for each in page)
    )


def _many(target: Store, *, sql: str, rows: Sequence[Sequence[object]]) -> None:
    if rows:
        _ = target.executemany(sql, rows)


def _stored_completion(target: Store, *, run: Run) -> datetime | None:
    match target.execute(github.RUN_COMPLETED, (run.id,)).fetchone():
        case (datetime() as at,):
            return at
        case _:
            return None


def _runs(target: Store, *, client: Client, now: datetime) -> str | ReadFailure:
    repo = str(client.repository)
    cursor = github.RUNS + repo
    after = github.since(store.position(target, source=cursor), now=now)
    pages = _listed(
        client,
        listing=Listing(
            route=github.runs_route(repo),
            query=FrozenOrderedDict((
                (RUNS_QUERY, f">={github.stamp(after)}"),
            )),
            schema=github.RUNS_READ,
        ),
    )
    if isinstance(pages, ReadFailure):
        return pages
    runs = FrozenList(run for page in pages for run in page.workflow_runs)
    wanted = FrozenList(
        run.id
        for run in runs
        if github.needs_jobs(run, stored=_stored_completion(target, run=run))
    )
    jobs = parallel.each(partial(_jobs, client=client), wanted)
    if failure := next(
        (each for each in jobs if isinstance(each, ReadFailure)), None
    ):
        return failure
    found = FrozenList(
        job
        for page in chain.from_iterable(
            each for each in jobs if not isinstance(each, ReadFailure)
        )
        for job in page.jobs
    )
    _ = target.begin()
    _many(
        target,
        sql=github.RUN_UPSERT,
        rows=FrozenList(github.run_row(repo, run=run) for run in runs),
    )
    _many(
        target,
        sql=github.JOB_UPSERT,
        rows=FrozenList(github.job_row(repo, job=job) for job in found),
    )
    store.advance(
        target,
        source=cursor,
        at=github.stamp(github.runs_cursor(runs, previous=after)),
    )
    _ = target.commit()
    return f"{len(runs)} runs, {len(found)} jobs"


def _write_pull(target: Store, *, repo: str, pulled: Pulled) -> int:
    number = pulled.pull.number
    rows = github.queue_rows(repo, number=number, events=pulled.events)
    _ = target.execute(
        github.PULL_UPSERT, github.pull_row(repo, pull=pulled.pull)
    )
    _ = target.execute(github.QUEUE_CLEAR, (repo, number))
    _many(target, sql=github.QUEUE_ADD, rows=rows)
    return len(rows)


def _write_pulls(target: Store, *, repo: str, pulled: Sequence[Pulled]) -> int:
    return sum(_write_pull(target, repo=repo, pulled=each) for each in pulled)


def _pulls(
    target: Store, *, client: Client, now: datetime
) -> str | ReadFailure:
    repo = str(client.repository)
    cursor = github.PULLS + repo
    after = github.since(store.position(target, source=cursor), now=now)
    pages = _listed(
        client,
        listing=Listing(
            route=github.pulls_route(repo),
            query=PULLS_QUERY,
            schema=github.CHANGES_READ,
            more=partial(github.reaches, after=after),
        ),
    )
    if isinstance(pages, ReadFailure):
        return pages
    changed = github.changed(
        FrozenList(pull for page in pages for pull in page), after=after
    )
    pulled = parallel.each(
        partial(_pulled, client=client),
        FrozenList(pull.number for pull in changed),
    )
    if failure := next(
        (each for each in pulled if isinstance(each, ReadFailure)), None
    ):
        return failure
    _ = target.begin()
    events = _write_pulls(
        target,
        repo=repo,
        pulled=FrozenList(each for each in pulled if isinstance(each, Pulled)),
    )
    store.advance(
        target,
        source=cursor,
        at=github.stamp(github.pulls_cursor(changed, previous=after)),
    )
    _ = target.commit()
    return f"{len(changed)} pulls, {events} queue events"


def collected(target: Store, *, client: Client, now: datetime) -> str:
    runs = _runs(target, client=client, now=now)
    pulls = _pulls(target, client=client, now=now)
    return (
        f"github {client.repository}: "
        + ", ".join(
            each if isinstance(each, str) else str(each)
            for each in (runs, pulls)
        )
        + "\n"
    )


def _repository(
    target: Store, *, now: datetime, client: Client | AccessError
) -> str:
    if isinstance(client, AccessError):
        return f"github: {client}\n"
    return collected(target, client=client, now=now)


def gathered(target: Store, *, root: Path, host: Host, now: datetime) -> str:
    listing = configuration.read(files.configured(root)).projects
    return "".join(
        _repository(target, now=now, client=connect_board(host, repository))
        for repository in repositories_of(listing.projects).known.values()
    )


def collect(target: Store, *, sources: Sources) -> str:
    if sources.root is None:
        return f"{TABLES}: skipped, not in a home\n"
    if isinstance(sources.host, Refused):
        return f"{TABLES}: skipped, {sources.host.reason}\n"
    return gathered(
        target, root=sources.root, host=sources.host, now=sources.now
    )
