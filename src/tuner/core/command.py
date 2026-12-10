from typing import Final, final
lazy from collections.abc import Sequence

from standards_runtime.collections import FrozenList
from standards_runtime.records import record

USAGE: Final = 'tuner collect | tuner query "<sql>"'

SEPARATOR: Final = "  "


@final
@record
class Query:
    sql: str


@final
@record
class Collect:
    pass


type Asked = Query | Collect


def asked(arguments: Sequence[str]) -> Asked | None:
    match arguments:
        case ["collect"]:
            return Collect()
        case ["query", sql]:
            return Query(sql=sql)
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
