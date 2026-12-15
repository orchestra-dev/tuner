import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from subprocess import CalledProcessError, SubprocessError, run
from time import time
from typing import Final, assert_never
lazy from collections.abc import Sequence

from std.collections import FrozenList
from std.result import Err, Ok

from tuner.core.command import (
    USAGE,
    Asked,
    Collect,
    Query,
    Report,
    asked,
    rendered,
)
from tuner.core.github import Window
from tuner.shell import github, store, telemetry, transcripts
from tuner.shell.sources import Sources
lazy from tuner.shell.store import Store

FAILED: Final = 1

USAGE_EXIT: Final = 2

NO_HOME: Final = "tuner: no home folder: set HOME\n"

TOKEN: Final = ("gh", "auth", "token")

TOKEN_TIMEOUT: Final = 30


def _query(
    target: Store, *, sql: str, parameters: Sequence[object] = ()
) -> tuple[str, int]:
    match answer := store.query(target, sql=sql, parameters=parameters):
        case Err(error=reason):
            return f"tuner: {reason}\n", FAILED
        case Ok(value=(columns, rows)):
            return rendered(columns, rows=rows), 0
        case _:
            assert_never(answer)


def _collected(target: Store, *, sources: Sources, window: Window) -> str:
    return "".join((
        transcripts.collect(target, home=sources.home),
        github.collect(target, sources=sources, window=window),
        telemetry.collect(
            target, root=sources.home / telemetry.TELEMETRY, now=sources.now
        ),
    ))


def _done(target: Store, *, wanted: Asked, sources: Sources) -> tuple[str, int]:
    match wanted:
        case Query(sql=sql):
            return _query(target, sql=sql)
        case Collect(window=window):
            return _collected(target, sources=sources, window=window), 0
        case Report(sql=sql, day=day, repo=repo):
            return _query(
                target,
                sql=sql,
                parameters=(day or sources.now.astimezone(UTC).date(), repo),
            )
        case _:
            assert_never(wanted)


def answered(
    arguments: Sequence[str],
    *,
    user: str | None,
    token: str | None,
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
                    sources=Sources(home=home, token=token, now=now),
                )
        case _:
            assert_never(opened)


def _token() -> str | None:
    try:
        done = run(
            TOKEN,
            capture_output=True,
            text=True,
            check=True,
            timeout=TOKEN_TIMEOUT,
        )
    except OSError, CalledProcessError, SubprocessError:
        return None
    return done.stdout.strip() or None


def main() -> int:
    variables = os.environ
    text, code = answered(
        FrozenList(sys.argv[1:]),
        user=variables.get("HOME", variables.get("USERPROFILE")),
        token=_token(),
        now=datetime.fromtimestamp(time(), UTC),
    )
    _ = sys.stdout.write(text)
    return code
