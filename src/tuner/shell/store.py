from pathlib import Path
from typing import Final

import duckdb
from standards_runtime.collections import FrozenList
from standards_runtime.results import Err, Ok, Result

from tuner.core.schema import CURSOR_READ, CURSOR_WRITE, TABLES, UTC

STORE: Final = Path(".local", "share", "tuner", "stats.duckdb")

type Store = duckdb.DuckDBPyConnection

type Answer = tuple[FrozenList[str], FrozenList[FrozenList[object]]]


def opened(home: Path) -> Result[Store, str]:
    path = home / STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        store = duckdb.connect(path)
    except duckdb.Error as error:
        return Err(error=str(error))
    for table in (UTC, *TABLES):
        _ = store.execute(table)
    return Ok(value=store)


def position(store: Store, *, source: str) -> str | None:
    match store.execute(CURSOR_READ, (source,)).fetchone():
        case (str() as at,):
            return at
        case _:
            return None


def advance(store: Store, *, source: str, at: str) -> None:
    _ = store.execute(CURSOR_WRITE, (source, at))


def query(store: Store, *, sql: str) -> Result[Answer, str]:
    try:
        result = store.execute(sql)
        described = result.description or ()
        rows = result.fetchall() if described else ()
    except duckdb.Error as error:
        return Err(error=str(error))
    return Ok(
        value=(
            FrozenList(column for column, *_ in described),
            FrozenList(FrozenList(row) for row in rows),
        )
    )
