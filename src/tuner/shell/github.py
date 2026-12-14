from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from functools import partial
from http.client import HTTPException, HTTPResponse, HTTPSConnection
from typing import Final, Protocol, final
from urllib.parse import urlencode
lazy from collections.abc import Callable, Mapping, Sequence
lazy from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from std.collections import FrozenList, FrozenOrderedDict
from std.record import record

from tuner.core import config, github
from tuner.core.github import Jobs, Repository, Run, Window
from tuner.core.telemetry import Span
from tuner.shell import store
lazy from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

HEADERS: Final = FrozenOrderedDict((
    ("Accept", "application/vnd.github+json"),
    ("X-GitHub-Api-Version", "2022-11-28"),
    ("User-Agent", "tuner"),
))

HOST: Final = "api.github.com"

OK: Final = 200

TIMEOUT: Final = 30

WORKERS: Final = 8

PAGE_SIZE: Final = "100"

RUNS_QUERY: Final = "created"

PULLS_QUERY: Final[FrozenOrderedDict[str, str]] = FrozenOrderedDict((
    ("state", "all"),
    ("sort", "updated"),
    ("direction", "desc"),
))

NO_QUERY: Final = FrozenOrderedDict[str, str]()


@final
@record
class Page:
    body: bytes
    more: bool


@final
@record
class Failure:
    reason: str


class Fetch(Protocol):
    def __call__(
        self, route: str, *, query: Mapping[str, str]
    ) -> Page | Failure: ...


def _reply(reply: HTTPResponse, *, route: str) -> Page | Failure:
    body = reply.read()
    if reply.status != OK:
        return Failure(reason=f"HTTP {reply.status} on {route}")
    return Page(body=body, more=github.has_next(reply.getheader("link", "")))


def fetcher(token: str) -> Fetch:
    headers: FrozenOrderedDict[str, str] = FrozenOrderedDict((
        *HEADERS.items(),
        ("Authorization", f"Bearer {token}"),
    ))

    def fetch(route: str, *, query: Mapping[str, str]) -> Page | Failure:
        with closing(HTTPSConnection(HOST, timeout=TIMEOUT)) as connection:
            try:
                connection.request(
                    "GET",
                    f"{route}?{urlencode(FrozenList(query.items()))}",
                    headers=headers,
                )
                return _reply(connection.getresponse(), route=route)
            except (HTTPException, OSError) as error:
                return Failure(reason=f"{error} on {route}")

    return fetch


def _read[T](
    fetch: Fetch,
    *,
    route: str,
    query: Mapping[str, str],
    schema: TypeAdapter[T],
) -> tuple[T, bool] | Failure:
    reply = fetch(route, query=query)
    if isinstance(reply, Failure):
        return reply
    try:
        return schema.validate_json(reply.body, extra="ignore"), reply.more
    except ValidationError:
        return Failure(reason=f"unexpected reply on {route}")


def _always(_page: object) -> bool:
    return True


@final
@record
class Listing[T]:
    route: str
    query: Mapping[str, str]
    schema: TypeAdapter[T]
    more: Callable[[T], bool] = _always


def _listed[T](
    fetch: Fetch, *, listing: Listing[T], found: Sequence[T] = ()
) -> FrozenList[T] | Failure:
    asked = FrozenOrderedDict((
        *listing.query.items(),
        ("per_page", PAGE_SIZE),
        ("page", str(len(found) + 1)),
    ))
    read = _read(fetch, route=listing.route, query=asked, schema=listing.schema)
    if isinstance(read, Failure):
        return read
    items, later = read
    pages = FrozenList((*found, items))
    if later and listing.more(items):
        return _listed(fetch, listing=listing, found=pages)
    return pages


def _each[T, R](work: Callable[[T], R], *, items: Sequence[T]) -> FrozenList[R]:
    with ThreadPoolExecutor(WORKERS) as pool:
        return FrozenList(pool.map(work, items))


def _joined(traces: Sequence[FrozenList[Span] | Failure]) -> FrozenList[Span]:
    return FrozenList(
        span
        for trace in traces
        if not isinstance(trace, Failure)
        for span in trace
    )


def _failed(results: Sequence[object]) -> Failure | None:
    return next((each for each in results if isinstance(each, Failure)), None)


def _run_spans(
    run: Run, *, fetch: Fetch, repo: Repository
) -> FrozenList[Span] | Failure:
    pages = _listed(
        fetch,
        listing=Listing[Jobs](
            route=github.jobs_route(repo, run=run.id),
            query=NO_QUERY,
            schema=github.JOBS_READ,
        ),
    )
    if isinstance(pages, Failure):
        return pages
    return github.run_spans(
        repo,
        run=run,
        jobs=FrozenList(job for page in pages for job in page.jobs),
    )


def _pull_spans(
    number: int, *, fetch: Fetch, repo: Repository
) -> FrozenList[Span] | Failure:
    pull = _read(
        fetch,
        route=github.pull_route(repo, number=number),
        query=NO_QUERY,
        schema=github.PULL_READ,
    )
    if isinstance(pull, Failure):
        return pull
    events = _listed(
        fetch,
        listing=Listing(
            route=github.timeline_route(repo, number=number),
            query=NO_QUERY,
            schema=github.EVENTS_READ,
        ),
    )
    if isinstance(events, Failure):
        return events
    found, _ = pull
    return github.pull_spans(
        repo,
        pull=found,
        events=FrozenList(each for page in events for each in page),
    )


def _unstored(target: Store, *, run: Run) -> bool:
    stored = store.ended(
        target, trace_id=github.run_trace(run), span_id=github.run_span(run)
    )
    return github.needs_jobs(run, stored=stored)


def _advanced(
    target: Store, *, source: str, at: datetime, window: Window
) -> None:
    if not github.bounded(window):
        store.advance(target, source=source, at=github.stamp(at))


def _runs(
    target: Store,
    *,
    fetch: Fetch,
    repo: Repository,
    now: datetime,
    window: Window,
) -> str | Failure:
    cursor = github.RUNS + github.full_name(repo)
    after = github.since(
        store.position(target, source=cursor), now=now, window=window
    )
    pages = _listed(
        fetch,
        listing=Listing(
            route=github.runs_route(repo),
            query=FrozenOrderedDict((
                (RUNS_QUERY, github.created(after, window=window)),
            )),
            schema=github.RUNS_READ,
        ),
    )
    if isinstance(pages, Failure):
        return pages
    runs = FrozenList(run for page in pages for run in page.workflow_runs)
    wanted = FrozenList(run for run in runs if _unstored(target, run=run))
    traces = _each(partial(_run_spans, fetch=fetch, repo=repo), items=wanted)
    if failure := _failed(traces):
        return failure
    spans = _joined(traces)
    with store.transaction(target):
        store.replaced(target, spans=spans)
        _advanced(
            target,
            source=cursor,
            at=github.runs_cursor(runs, previous=after),
            window=window,
        )
    return f"{len(wanted)} runs, {len(spans) - len(wanted)} jobs"


def _pulls(
    target: Store,
    *,
    fetch: Fetch,
    repo: Repository,
    now: datetime,
    window: Window,
) -> str | Failure:
    cursor = github.PULLS + github.full_name(repo)
    after = github.since(
        store.position(target, source=cursor), now=now, window=window
    )
    pages = _listed(
        fetch,
        listing=Listing(
            route=github.pulls_route(repo),
            query=PULLS_QUERY,
            schema=github.CHANGES_READ,
            more=partial(github.reaches, after=after),
        ),
    )
    if isinstance(pages, Failure):
        return pages
    changed = github.changed(
        FrozenList(pull for page in pages for pull in page),
        after=after,
        window=window,
    )
    traces = _each(
        partial(_pull_spans, fetch=fetch, repo=repo),
        items=FrozenList(pull.number for pull in changed),
    )
    if failure := _failed(traces):
        return failure
    spans = _joined(traces)
    with store.transaction(target):
        store.replaced(target, spans=spans)
        _advanced(
            target,
            source=cursor,
            at=github.pulls_cursor(changed, previous=after),
            window=window,
        )
    return f"{len(changed)} pulls, {len(spans)} spans"


def _said(outcome: str | Failure) -> str:
    return outcome if isinstance(outcome, str) else outcome.reason


def collected(
    target: Store,
    *,
    fetch: Fetch,
    repo: Repository,
    now: datetime,
    window: Window = github.UNBOUNDED,
) -> str:
    runs = _runs(target, fetch=fetch, repo=repo, now=now, window=window)
    pulls = _pulls(target, fetch=fetch, repo=repo, now=now, window=window)
    return f"github {github.full_name(repo)}: {_said(runs)}, {_said(pulls)}\n"


def _configured(home: Path) -> config.Config | str:
    try:
        text = (home / config.CONFIG).read_text()
    except FileNotFoundError:
        return config.Config()
    except OSError as error:
        return str(error)
    return config.decoded(text)


def collect(
    target: Store, *, sources: Sources, window: Window = github.UNBOUNDED
) -> str:
    configured = _configured(sources.home)
    if isinstance(configured, str):
        return f"github: skipped, {configured}\n"
    if not configured.repositories:
        return f"github: skipped, no repositories in ~/{config.CONFIG}\n"
    if sources.token is None:
        return "github: skipped, no token from gh auth token\n"
    fetch = fetcher(sources.token)
    return "".join(
        collected(
            target,
            fetch=fetch,
            repo=github.repository_of(each),
            now=sources.now,
            window=window,
        )
        for each in configured.repositories
    )
