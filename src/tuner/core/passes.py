import re
from datetime import datetime
from typing import Final, Literal, final
lazy from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError
from standards_runtime.collections import FrozenList
from standards_runtime.records import record

type Outcome = Literal["passed", "flaky", "failed", "skipped"]

KEY: Final = re.compile(r"[0-9a-fA-F]{40}")
USERINFO: Final = re.compile(r"(?<=://)[^/\s]+@")


@final
@record
class CheckResult:
    key: str
    language: str
    check: str
    scope: str
    outcome: Outcome
    seconds: float
    findings: int
    commit: str
    occurred_at: datetime


@final
@record
class RecordFailure:
    operation: str
    diagnostic: str


@final
@record
class Recorded:
    repo: str
    check_result: CheckResult


LINE: Final = TypeAdapter(Recorded)


def passes(results: Sequence[CheckResult]) -> FrozenList[CheckResult]:
    return FrozenList(
        result
        for result in results
        if result.outcome in {"passed", "flaky"} and KEY.fullmatch(result.key)
    )


def message(result: CheckResult) -> str:
    return f"{result.language} {result.check} {result.scope}\n"


def redacted(diagnostic: str) -> str:
    return USERINFO.sub("***@", diagnostic).strip()


def decoded(line: bytes) -> Recorded | None:
    try:
        return LINE.validate_json(line, strict=True)
    except ValidationError:
        return None


def line(recorded: Recorded) -> bytes:
    try:
        encoded = LINE.dump_json(recorded)
    except ValueError:
        return b""
    return encoded + b"\n" if decoded(encoded) == recorded else b""


def lines(repo: str, *, results: Sequence[CheckResult]) -> bytes:
    return b"".join(
        line(Recorded(repo=repo, check_result=result)) for result in results
    )
