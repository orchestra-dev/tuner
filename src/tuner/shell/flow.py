from itertools import chain
lazy from collections.abc import Mapping, Sequence
lazy from datetime import datetime

from home.core.github import board
from home.core.github.mapping import read
from home.core.issue.native import NativeIssue
from ordered import FrozenList, FrozenOrderedDict
lazy from home.core.github.mapping.read import Reading

from tuner.core import issues
from tuner.core.issues import Change, Event, IssueType, Item


def _typed(reading: Reading, *, event: Event) -> Change | None:
    number = issues.on_issue(event)
    if number is None:
        return None
    match event:
        case Event(event=name, issue_type=IssueType(name=typed)) if (
            name in issues.TYPE_SET
        ):
            kind = read.kind_named(reading.flow, typed)
        case Event(event=name) if name == issues.TYPE_REMOVED:
            kind = read.kind_named(reading.flow, None)
        case _:
            return None
    return Change(
        issue=number,
        field=issues.KIND,
        value=kind,
        occurred_at=event.created_at,
    )


def _native(item: Item) -> NativeIssue:
    issue = item.content
    return NativeIssue(
        title=issue.title,
        issue_type=issue.type.name if issue.type is not None else None,
        body="",
        labels=FrozenList(),
        open=issue.state == issues.OPEN,
        reason=issue.state_reason,
        board=FrozenOrderedDict(
            (held.name, held.value.name.raw)
            for held in item.fields
            if held.value is not None
        ),
    )


def _held(
    reading: Reading,
    *,
    item: Item,
    statuses: Mapping[int, datetime],
    kinds: Mapping[int, datetime],
) -> FrozenList[Change]:
    number = item.content.number
    native = _native(item)
    status = read.status(native, reading).name
    stage = native.board.get(board.STAGE)
    return FrozenList(
        change
        for change in (
            Change(
                issue=number,
                field=issues.KIND,
                value=read.kind(reading.flow, native),
                occurred_at=kinds.get(number, item.updated_at),
            ),
            Change(
                issue=number,
                field=issues.STATUS,
                value=status,
                occurred_at=statuses.get(number, item.updated_at),
            )
            if status
            else None,
            Change(
                issue=number,
                field=issues.STAGE,
                value=stage,
                occurred_at=item.updated_at,
            )
            if stage is not None
            else None,
        )
        if change is not None
    )


def observed(
    reading: Reading, *, events: Sequence[Event], items: Sequence[Item]
) -> FrozenList[Change]:
    statuses = issues.moved_last(events, moves=issues.STATUS_MOVES)
    kinds = issues.moved_last(events, moves=issues.TYPE_MOVES)
    return FrozenList(
        chain(
            (
                change
                for event in events
                if (change := _typed(reading, event=event)) is not None
            ),
            (
                change
                for item in items
                for change in _held(
                    reading, item=item, statuses=statuses, kinds=kinds
                )
            ),
        )
    )
