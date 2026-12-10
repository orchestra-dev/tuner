from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final
lazy from pathlib import Path

from home.core import configuration
from home.core.flow.snapshot import Inputs, Snapshot, snapshot_of
from home.core.github import board
from home.core.github.access import AccessError, read_failure
from home.core.github.number import ADAPTER
from home.core.github.paging import next_after
from home.core.refusal import Refused
from home.shell import files
from home.shell.github.client import (
    PAGE_SIZE,
    Client,
    Host,
    decoded,
    fetch,
    has_next,
)
from home.shell.github.issues import Tracker
from home.shell.github.tracker import connected
from home.shell.github.work import USER
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
lazy from home.core.project import Project
lazy from pydantic import TypeAdapter

from tuner.core import issues
from tuner.core.issues import Event, Item
from tuner.shell import flow, store
lazy from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

NO_QUERY: Final = FrozenOrderedDict[str, str]()

WANTED: Final = FrozenOrderedSet((board.STATUS, board.STAGE))

type Boards = FrozenOrderedDict[str, str]


def _failed(error: AccessError | Refused) -> Refused:
    return (
        error
        if isinstance(error, Refused)
        else Refused(read_failure(error).value)
    )


def _events(
    client: Client,
    *,
    since: datetime | None,
    found: Sequence[Event] = (),
    page: int = 1,
) -> FrozenList[Event] | Refused:
    repository = client.repository
    route = f"/repos/{repository.owner}/{repository.name}/issues/events"
    query: FrozenOrderedDict[str, str] = FrozenOrderedDict((
        ("per_page", PAGE_SIZE),
        ("page", str(page)),
    ))
    reply = fetch(client, "GET", route, query)
    if isinstance(reply, AccessError):
        return _failed(reply)
    read = decoded(reply, issues.EVENTS_READ)
    if isinstance(read, AccessError):
        return _failed(read)
    newer = FrozenList(
        event for event in read if since is None or event.created_at >= since
    )
    events = FrozenList((*found, *newer))
    if len(newer) < len(read) or not has_next(reply):
        return events
    return _events(client, since=since, found=events, page=page + 1)


def _listed[T](
    client: Client,
    *,
    route: str,
    query: Mapping[str, str],
    schema: TypeAdapter[Sequence[T]],
    found: Sequence[T] = (),
) -> FrozenList[T] | Refused:
    paged = FrozenOrderedDict(query) | FrozenOrderedDict((
        ("per_page", PAGE_SIZE),
    ))
    reply = fetch(client, "GET", route, paged)
    if isinstance(reply, AccessError):
        return _failed(reply)
    read = decoded(reply, schema)
    if isinstance(read, AccessError):
        return _failed(read)
    listed = FrozenList((*found, *read))
    following = next_after(reply.headers.get("link", ""))
    if following is None:
        return listed
    return _listed(
        client,
        route=route,
        query=FrozenOrderedDict(query)
        | FrozenOrderedDict((("after", following),)),
        schema=schema,
        found=listed,
    )


def _owned(client: Client, *, owner: str) -> FrozenList[issues.Board]:
    found = (
        _listed(
            client,
            route=f"/{kind}/{owner}/projectsV2",
            query=NO_QUERY,
            schema=issues.BOARDS_READ,
        )
        for kind in issues.OWNERS
    )
    return FrozenList(
        each for read in found if not isinstance(read, Refused) for each in read
    )


def _me(client: Client) -> FrozenList[str]:
    reply = fetch(client, "GET", "/user")
    me = decoded(reply, USER) if not isinstance(reply, AccessError) else reply
    return (
        FrozenList(())
        if isinstance(me, AccessError)
        else FrozenList((me.login,))
    )


def boards_of(trackers: Sequence[Tracker]) -> Boards:
    match trackers:
        case [first, *_]:
            client = first.boards
        case _:
            return FrozenOrderedDict()
    owners = FrozenOrderedSet((
        *(tracker.issues.repository.owner for tracker in trackers),
        *_me(client),
    ))
    return FrozenOrderedDict(
        (found.node_id, issues.board_route(found))
        for owner in owners
        for found in _owned(client, owner=owner)
    )


def _items(
    tracker: Tracker, *, route: str, since: datetime | None
) -> FrozenList[Item] | Refused:
    fields = _listed(
        tracker.boards,
        route=f"{route}/fields",
        query=NO_QUERY,
        schema=issues.FIELDS_READ,
    )
    if isinstance(fields, Refused):
        return fields
    wanted = ",".join(str(each.id) for each in fields if each.name in WANTED)
    query: FrozenOrderedDict[str, str] = FrozenOrderedDict((
        ("q", issues.items_filter(str(tracker.issues.repository), since=since)),
        ("fields", wanted),
    ))
    return _listed(
        tracker.boards,
        route=f"{route}/items",
        query=query,
        schema=issues.ITEMS_READ,
    )


def _since(target: Store, *, repo: str) -> datetime | None:
    held = store.position(target, source=issues.source(repo))
    return datetime.fromisoformat(held) if held is not None else None


def _held(row: object) -> tuple[tuple[int, str], str] | None:
    match row:
        case (int() as issue, str() as field, str() as value):
            return (issue, field), value
        case _:
            return None


def _latest(target: Store, *, repo: str) -> issues.Latest:
    rows = target.execute(issues.LATEST, (repo,)).fetchall()
    return FrozenOrderedDict(
        held for row in rows if (held := _held(row)) is not None
    )


def repository_recorded(
    target: Store, *, tracker: Tracker, boards: Boards
) -> int | Refused:
    repo = str(tracker.issues.repository)
    since = _since(target, repo=repo)
    events = _events(tracker.issues, since=since)
    if isinstance(events, Refused):
        return events
    route = boards.get(tracker.board)
    items = (
        _items(tracker, route=route, since=since)
        if route is not None
        else FrozenList[Item]()
    )
    if isinstance(items, Refused):
        return items
    found = issues.changes(
        _latest(target, repo=repo),
        seen=flow.observed(tracker.reading, events=events, items=items),
    )
    _ = target.begin()
    for change in found:
        _ = target.execute(issues.INSERT, issues.row(repo, change=change))
    moved = issues.cursor(since, events=events, items=items)
    if moved is not None:
        store.advance(target, source=issues.source(repo), at=moved.isoformat())
    _ = target.commit()
    return len(found)


def _tracked(home: Snapshot, *, host: Host, project: Project) -> Tracker | None:
    selection = project.backends.tracker
    if selection is None or selection.adapter != ADAPTER:
        return None
    tracker = connected(home, host, project)
    return tracker if isinstance(tracker, Tracker) else None


def recorded(target: Store, *, root: Path, host: Host) -> str:
    configured = configuration.read(files.configured(root))
    home = snapshot_of(Inputs(configured.flow, configured.projects))
    trackers = FrozenList(
        tracker
        for project in home.listing.projects
        if (tracker := _tracked(home, host=host, project=project)) is not None
    )
    boards = boards_of(trackers)
    done = FrozenList(
        (
            str(tracker.issues.repository),
            repository_recorded(target, tracker=tracker, boards=boards),
        )
        for tracker in trackers
    )
    added = sum(count for _, count in done if isinstance(count, int))
    failures = "".join(
        f"issue_events: {repo} not read: {count.reason}\n"
        for repo, count in done
        if isinstance(count, Refused)
    )
    return f"issue_events: {added} changes from {len(trackers)} repositories\n{failures}"


def collect(target: Store, *, sources: Sources) -> str:
    if sources.root is None:
        return "issue_events: skipped, not in a home\n"
    if isinstance(sources.host, Refused):
        return f"issue_events: skipped, {sources.host.reason}\n"
    return recorded(target, root=sources.root, host=sources.host)
