import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import sleep, time
from typing import Final, assert_never
lazy from collections.abc import Sequence

from home.core.refusal import Refused
from home.shell import files
from home.shell.github.client import Host, host_of
from standards_runtime.collections import FrozenList
from standards_runtime.results import Err, Ok

from tuner.core.command import USAGE, Asked, Collect, Query, asked, rendered
from tuner.shell import agents, github, store, telemetry
from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

FAILED: Final = 1

USAGE_EXIT: Final = 2

NO_HOME: Final = "tuner: no home folder: set HOME\n"


def _query(target: Store, *, sql: str) -> tuple[str, int]:
    match answer := store.query(target, sql=sql):
        case Err(error=reason):
            return f"tuner: {reason}\n", FAILED
        case Ok(value=(columns, rows)):
            return rendered(columns, rows=rows), 0
        case _:
            assert_never(answer)


def _collected(target: Store, *, sources: Sources) -> str:
    return "".join((
        agents.collect(target, sources=sources),
        github.collect(target, sources=sources),
        telemetry.collect(target, root=sources.home / telemetry.TELEMETRY),
    ))


def _done(target: Store, *, wanted: Asked, sources: Sources) -> tuple[str, int]:
    match wanted:
        case Query(sql=sql):
            return _query(target, sql=sql)
        case Collect():
            return _collected(target, sources=sources), 0
        case _:
            assert_never(wanted)


def answered(
    arguments: Sequence[str],
    *,
    user: str | None,
    root: Path | None,
    host: Host | Refused,
    now: datetime,
) -> tuple[str, int]:
    if user is None:
        return NO_HOME, USAGE_EXIT
    wanted = asked(arguments)
    if wanted is None:
        return f"usage: {USAGE}\n", USAGE_EXIT
    home = Path(user)
    match opened := store.opened(home):
        case Err(error=reason):
            return f"tuner: {reason}\n", FAILED
        case Ok(value=connection):
            with connection as target:
                return _done(
                    target,
                    wanted=wanted,
                    sources=Sources(home=home, root=root, host=host, now=now),
                )
        case _:
            assert_never(opened)


def main() -> int:
    variables = os.environ
    text, code = answered(
        FrozenList(sys.argv[1:]),
        user=variables.get("HOME", variables.get("USERPROFILE")),
        root=files.root_from(Path.cwd().resolve()),
        host=host_of(variables, sleep),
        now=datetime.fromtimestamp(time(), UTC),
    )
    _ = sys.stdout.write(text)
    return code
