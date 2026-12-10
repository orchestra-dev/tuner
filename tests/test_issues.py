from datetime import UTC, datetime
from typing import Final
lazy from collections.abc import Mapping
lazy from pathlib import Path

from home.core.github.access import Repository
from home.core.refusal import Refused
from home.shell.github.client import Client, Response
from home.shell.github.issues import Tracker
from ordered import FrozenOrderedDict
from standards_runtime.collections import FrozenList

from tests.support import no_pause, opened, reading, reply, routed, scripted
from tuner.core.issues import (
    Change,
    Event,
    EventIssue,
    IssueType,
    Item,
    ItemField,
    ItemIssue,
    Option,
    OptionName,
    changes,
    cursor,
    items_filter,
)
from tuner.shell.flow import observed
from tuner.shell.issues import boards_of, collect, repository_recorded
from tuner.shell.sources import Sources

EVENTS_ROUTE: Final = "/repos/owner/work/issues/events"

BOARD: Final = "/users/owner/projectsV2/4"

NOW: Final = datetime(2026, 12, 8, tzinfo=UTC)

ROWS: Final = (
    "select issue, field, value from issue_events"
    " order by occurred_at, issue, field"
)


def _at(minute: int) -> datetime:
    return datetime(2026, 12, 1, 10, minute, tzinfo=UTC)


def _event(
    name: str, number: int, minute: int, typed: str | None = None
) -> Event:
    return Event(
        event=name,
        created_at=_at(minute),
        issue=EventIssue(number=number),
        issue_type=IssueType(name=typed) if typed is not None else None,
    )


def _field(name: str, value: str) -> ItemField:
    return ItemField(name=name, value=Option(name=OptionName(raw=value)))


def _change(issue: int, field: str, value: str, minute: int) -> Change:
    return Change(
        issue=issue, field=field, value=value, occurred_at=_at(minute)
    )


EVENTS: Final = (
    _event("issue_type_added", 1, 1, "Spec"),
    _event("project_v2_item_status_changed", 1, 2),
    _event("closed", 2, 3),
    _event("issue_type_removed", 2, 4),
    _event("labeled", 1, 5),
    Event(
        event="closed",
        created_at=_at(6),
        issue=EventIssue(number=3, pull_request="pr"),
    ),
)

ITEMS: Final = (
    Item(
        updated_at=_at(7),
        content=ItemIssue(
            number=1, title="One", state="open", type=IssueType(name="Spec")
        ),
        fields=(_field("Status", "review"), _field("Stage", "spec")),
    ),
    Item(
        updated_at=_at(8),
        content=ItemIssue(
            number=2, title="Two", state="closed", state_reason="completed"
        ),
    ),
)


def test_each_change_of_kind_status_and_stage_is_kept_once_in_time_order() -> (
    None
):
    seen = observed(reading(), events=EVENTS, items=ITEMS)
    held = FrozenOrderedDict((((2, "kind"), "bug"), ((1, "stage"), "shape")))
    assert changes(held, seen=seen) == (
        _change(1, "kind", "spec", 1),
        _change(1, "status", "review", 2),
        _change(2, "status", "done", 3),
        _change(2, "kind", "task", 4),
        _change(1, "stage", "spec", 7),
    )


def test_a_value_already_held_is_no_change() -> None:
    seen = observed(reading(), events=(), items=ITEMS[:1])
    held = FrozenOrderedDict((
        ((1, "kind"), "spec"),
        ((1, "status"), "review"),
        ((1, "stage"), "spec"),
    ))
    assert changes(held, seen=seen) == FrozenList[Change]()


def test_the_cursor_moves_to_the_latest_time_seen() -> None:
    assert cursor(None, events=EVENTS, items=ITEMS) == _at(8)
    assert cursor(_at(9), events=(), items=()) == _at(9)
    assert cursor(None, events=(), items=()) is None


def test_board_items_are_asked_for_by_repository_and_day_updated() -> None:
    assert items_filter("owner/work", since=None) == "is:issue repo:owner/work"
    assert items_filter("owner/work", since=_at(3)) == (
        "is:issue repo:owner/work updated:>=2026-12-01"
    )


def _wire_event(
    name: str, number: int, at: str, typed: str | None = None
) -> str:
    issue_type = f'{{"name":"{typed}"}}' if typed is not None else "null"
    return (
        f'{{"event":"{name}","created_at":"2026-12-01T10:{at}:00Z",'
        f'"issue":{{"number":{number}}},"issue_type":{issue_type}}}'
    )


def _item(number: int, at: str, stage: str) -> str:
    issue_type = '{"name":"Spec"}' if number == 1 else "null"
    return (
        f'{{"updated_at":"2026-12-01T10:{at}:00Z","content":{{"number":{number},'
        f'"title":"x","state":"open","type":{issue_type}}},"fields":['
        '{"name":"Status","value":{"name":{"raw":"ready"}}},'
        f'{{"name":"Stage","value":{{"name":{{"raw":"{stage}"}}}}}}]}}'
    )


def _array(*items: str) -> str:
    return f"[{','.join(items)}]"


def _next(route: str, parameter: str) -> str:
    return f'<https://api.github.com{route}?{parameter}>; rel="next"'


FIELDS: Final = (
    '[{"id":11,"name":"Status"},{"id":12,"name":"Stage"},'
    '{"id":13,"name":"Title"}]'
)

OWNED: Final = (
    '[{"number":4,"node_id":"PVT_work",'
    '"owner":{"login":"owner","type":"User"}}]'
)

ITEMS_ROUTE: Final = f"{BOARD}/items?fields=11,12&q=is:issue repo:owner/work"

FIRST: Final[FrozenOrderedDict[str, Response]] = FrozenOrderedDict((
    ("/user", reply(200, '{"login":"me"}')),
    ("/users/owner/projectsV2", reply(200, OWNED)),
    ("/users/me/projectsV2", reply(200, "[]")),
    (
        f"{EVENTS_ROUTE}?page=1",
        reply(
            200,
            _array(
                _wire_event("project_v2_item_status_changed", 1, "02"),
                _wire_event("issue_type_added", 1, "01", "Spec"),
            ),
            link=_next(EVENTS_ROUTE, "page=2"),
        ),
    ),
    (
        f"{EVENTS_ROUTE}?page=2",
        reply(200, _array(_wire_event("opened", 2, "00"))),
    ),
    (f"{BOARD}/fields", reply(200, FIELDS)),
    (
        ITEMS_ROUTE,
        reply(
            200,
            _array(_item(1, "03", "spec")),
            link=_next(f"{BOARD}/items", "after=abc"),
        ),
    ),
    (
        f"{BOARD}/items?after=abc&fields=11,12&q=is:issue repo:owner/work",
        reply(200, _array(_item(2, "04", "shape"))),
    ),
))

LATER: Final[FrozenOrderedDict[str, Response]] = FrozenOrderedDict((
    (
        f"{EVENTS_ROUTE}?page=1",
        reply(
            200,
            _array(_wire_event("project_v2_item_status_changed", 1, "02")),
            link=_next(EVENTS_ROUTE, "page=2"),
        ),
    ),
    (f"{BOARD}/fields", reply(200, FIELDS)),
    (
        f"{ITEMS_ROUTE} updated:>=2026-12-01",
        reply(200, _array(_item(1, "05", "build"), _item(2, "04", "shape"))),
    ),
))


def _tracker(replies: Mapping[str, Response]) -> Tracker:
    client = Client(
        Repository("owner", "work"), scripted(replies, keyed=routed)
    )
    return Tracker(client, client, "PVT_work", reading(), pause=no_pause)


def test_issue_changes_are_read_from_events_and_the_board_then_from_the_cursor(
    tmp_path: Path,
) -> None:
    first = _tracker(FIRST)
    boards = boards_of((first,))
    assert boards == FrozenOrderedDict((("PVT_work", BOARD),))
    with opened(tmp_path) as target:
        assert repository_recorded(target, tracker=first, boards=boards) == 6
        assert (
            repository_recorded(target, tracker=_tracker(LATER), boards=boards)
            == 1
        )
        rows = target.execute(ROWS).fetchall()
    assert FrozenList(rows) == (
        (1, "kind", "spec"),
        (1, "status", "ready"),
        (1, "stage", "spec"),
        (2, "kind", "task"),
        (2, "stage", "shape"),
        (2, "status", "ready"),
        (1, "stage", "build"),
    )


def test_issue_events_are_skipped_outside_a_home_or_without_a_token(
    tmp_path: Path,
) -> None:
    no_token = Refused("no GitHub token")
    outside = Sources(home=tmp_path, root=None, host=no_token, now=NOW)
    inside = Sources(home=tmp_path, root=tmp_path, host=no_token, now=NOW)
    with opened(tmp_path) as target:
        assert collect(target, sources=outside) == (
            "issue_events: skipped, not in a home\n"
        )
        assert collect(target, sources=inside) == (
            "issue_events: skipped, no GitHub token\n"
        )
