from datetime import UTC, date, datetime, timedelta
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from tuner.core.github import UNBOUNDED, Window
from tuner.core.reports import REPORTS

USAGE: Final = (
    "tuner collect [--since DAY] [--until DAY]"
    ' | tuner query "<sql>"'
    f" | tuner report {'|'.join(REPORTS)} [--day DAY] [--repo OWNER/NAME]"
)

SEPARATOR: Final = "  "

FLAG: Final = "--"

SAME_DAY: Final = timedelta()

ONE_DAY: Final = timedelta(days=1)

COLLECT_OPTIONS: Final = ("since", "until")

REPORT_OPTIONS: Final = ("day", "repo")

DAYS: Final = ("since", "until", "day")


@final
@record
class Query:
    sql: str


@final
@record
class Collect:
    window: Window = UNBOUNDED


@final
@record
class Report:
    sql: str
    day: date | None = None
    repo: str | None = None


type Asked = Query | Collect | Report


def _options(
    arguments: Sequence[str], *, names: Sequence[str]
) -> FrozenOrderedDict[str, str] | None:
    match arguments:
        case []:
            return FrozenOrderedDict()
        case [flag, value, *rest] if (
            flag.startswith(FLAG) and (name := flag.removeprefix(FLAG)) in names
        ):
            later = _options(
                rest, names=FrozenList(each for each in names if each != name)
            )
            return (
                FrozenOrderedDict(((name, value), *later.items()))
                if later is not None
                else None
            )
        case _:
            return None


def _day(text: str | None) -> date | None:
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _dated(options: Mapping[str, str]) -> bool:
    return all(
        _day(value) is not None
        for name, value in options.items()
        if name in DAYS
    )


def _start(text: str | None, *, later: timedelta) -> datetime | None:
    match _day(text):
        case date() as day:
            return datetime(day.year, day.month, day.day, tzinfo=UTC) + later
        case None:
            return None


def _collect(options: Mapping[str, str]) -> Collect:
    return Collect(
        window=Window(
            since=_start(options.get("since"), later=SAME_DAY),
            until=_start(options.get("until"), later=ONE_DAY),
        )
    )


def _report(sql: str, *, options: Mapping[str, str]) -> Report:
    return Report(
        sql=sql, day=_day(options.get("day")), repo=options.get("repo")
    )


def _given(
    arguments: Sequence[str], *, names: Sequence[str]
) -> FrozenOrderedDict[str, str] | None:
    options = _options(arguments, names=names)
    return options if options is not None and _dated(options) else None


def asked(arguments: Sequence[str]) -> Asked | None:
    match arguments:
        case ["collect", *rest] if (
            options := _given(rest, names=COLLECT_OPTIONS)
        ) is not None:
            return _collect(options)
        case ["query", sql]:
            return Query(sql=sql)
        case ["report", name, *rest] if (
            sql := REPORTS.get(name)
        ) is not None and (
            options := _given(rest, names=REPORT_OPTIONS)
        ) is not None:
            return _report(sql, options=options)
        case _:
            return None


def _cell(value: object) -> str:
    match value:
        case None:
            return ""
        case _:
            return str(value)


def _width(*column: str) -> int:
    return max(map(len, column))


def _aligned(rows: Sequence[Sequence[str]]) -> str:
    widths = FrozenList(map(_width, *rows, strict=True))
    return "".join(
        SEPARATOR.join(map(str.ljust, row, widths, strict=True)).rstrip() + "\n"
        for row in rows
    )


def rendered(
    columns: Sequence[str], *, rows: Sequence[Sequence[object]]
) -> str:
    if not columns:
        return ""
    return _aligned(
        FrozenList((columns, *(FrozenList(map(_cell, row)) for row in rows)))
    )
