from datetime import datetime
from itertools import compress, groupby
from operator import ne
from typing import Final, final
lazy from collections.abc import Container, Iterator, Mapping, Sequence

from pydantic import TypeAdapter
from standards_runtime.collections import (
    FrozenList,
    FrozenOrderedDict,
    FrozenOrderedSet,
)
from standards_runtime.records import record

SOURCE: Final = "github-issues:"

KIND: Final = "kind"

STAGE: Final = "stage"

STATUS: Final = "status"

TYPE_SET: Final = FrozenOrderedSet(("issue_type_added", "issue_type_changed"))

TYPE_REMOVED: Final = "issue_type_removed"

TYPE_MOVES: Final = FrozenOrderedSet((*TYPE_SET, TYPE_REMOVED))

STATUS_MOVES: Final = FrozenOrderedSet((
    "project_v2_item_status_changed",
    "closed",
    "reopened",
))

OPEN: Final = "open"

LATEST: Final = (
    "select issue, field, arg_max(value, occurred_at) from issue_events"
    " where repo = ? group by issue, field"
)

INSERT: Final = "insert into issue_events values (?, ?, ?, ?, ?)"

USERS: Final = "users"

ORGS: Final = "orgs"

OWNERS: Final = (USERS, ORGS)


@final
@record
class IssueType:
    name: str


@final
@record
class EventIssue:
    number: int
    pull_request: object = None


@final
@record
class Event:
    event: str
    created_at: datetime
    issue: EventIssue | None = None
    issue_type: IssueType | None = None


@final
@record
class OptionName:
    raw: str


@final
@record
class Option:
    name: OptionName


@final
@record
class ItemField:
    name: str
    value: Option | None = None


@final
@record
class ItemIssue:
    number: int
    title: str
    state: str
    state_reason: str | None = None
    type: IssueType | None = None


@final
@record
class Item:
    updated_at: datetime
    content: ItemIssue
    fields: Sequence[ItemField] = ()


@final
@record
class Change:
    issue: int
    field: str
    value: str
    occurred_at: datetime


@final
@record
class Owner:
    login: str
    type: str


@final
@record
class Board:
    number: int
    node_id: str
    owner: Owner


@final
@record
class BoardField:
    id: int
    name: str


EVENTS_READ: Final[TypeAdapter[Sequence[Event]]] = TypeAdapter(
    tuple[Event, ...]
)

ITEMS_READ: Final[TypeAdapter[Sequence[Item]]] = TypeAdapter(tuple[Item, ...])

BOARDS_READ: Final[TypeAdapter[Sequence[Board]]] = TypeAdapter(
    tuple[Board, ...]
)

FIELDS_READ: Final[TypeAdapter[Sequence[BoardField]]] = TypeAdapter(
    tuple[BoardField, ...]
)

type Latest = Mapping[tuple[int, str], str]


def source(repo: str) -> str:
    return SOURCE + repo


def board_route(found: Board) -> str:
    kind = USERS if found.owner.type == "User" else ORGS
    return f"/{kind}/{found.owner.login}/projectsV2/{found.number}"


def on_issue(event: Event) -> int | None:
    issue = event.issue
    return (
        issue.number
        if issue is not None and issue.pull_request is None
        else None
    )


def moved_last(
    events: Sequence[Event], *, moves: Container[str]
) -> FrozenOrderedDict[int, datetime]:
    return FrozenOrderedDict(
        sorted(
            (number, event.created_at)
            for event in events
            if event.event in moves and (number := on_issue(event)) is not None
        )
    )


def _key(change: Change) -> tuple[int, str]:
    return change.issue, change.field


def _fresh(before: str | None, *, run: Sequence[Change]) -> Iterator[Change]:
    values = FrozenList(change.value for change in run)
    return compress(run, map(ne, values, (before, *values), strict=False))


def changes(latest: Latest, *, seen: Sequence[Change]) -> FrozenList[Change]:
    timed = sorted(seen, key=lambda each: each.occurred_at)
    return FrozenList(
        sorted(
            (
                change
                for key, run in groupby(sorted(timed, key=_key), _key)
                for change in _fresh(latest.get(key), run=FrozenList(run))
            ),
            key=lambda each: each.occurred_at,
        )
    )


def cursor(
    previous: datetime | None, *, events: Sequence[Event], items: Sequence[Item]
) -> datetime | None:
    times = (
        *(event.created_at for event in events),
        *(item.updated_at for item in items),
        *((previous,) if previous is not None else ()),
    )
    return max(times, default=None)


def items_filter(repo: str, *, since: datetime | None) -> str:
    updated = (
        f" updated:>={since.date().isoformat()}" if since is not None else ""
    )
    return f"is:issue repo:{repo}{updated}"


def row(repo: str, *, change: Change) -> FrozenList[object]:
    return FrozenList((
        repo,
        change.issue,
        change.field,
        change.value,
        change.occurred_at,
    ))
