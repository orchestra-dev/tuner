from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import UTC
from math import nan
from os import getpid, utime
from pathlib import Path
from time import sleep
from typing import Final

import pygit2
import pytest
from hypothesis import given
from hypothesis.strategies import (
    builds,
    datetimes,
    floats,
    just,
    sampled_from,
    text,
)
from standards_runtime.collections import FrozenList, FrozenOrderedDict

from tests.gits import (
    ENVIRONMENT,
    FIRST,
    SECOND,
    THIRD,
    blob_of,
    clone,
    git,
    git_record,
    listed,
    local,
    message,
    notes_tree,
    point_notes,
    result,
    tree,
)
from tuner.core.passes import (
    CheckResult,
    Outcome,
    Recorded,
    RecordFailure,
    decoded,
    lines,
)
from tuner.passes import missing, push, record
from tuner.shell.notes import PENDING, REF

MANY: Final = 300
SPREAD: Final = 0x9E3779B97F4A7C15F39CC0605CEDC8341082276B
SPACE: Final = 2**160
FAN: Final = 2
HELD: Final = 0.5
KEYS: Final = (FIRST, SECOND, THIRD)
OUTCOMES: Final[FrozenList[Outcome]] = FrozenList((
    "passed",
    "flaky",
    "failed",
    "skipped",
))
UNFOUND: Final = FrozenOrderedDict({"PATH": ""})


def held(project: Path) -> FrozenList[str]:
    return FrozenList(
        key
        for key in KEYS
        if key not in missing(project, environment=ENVIRONMENT, keys=KEYS)
    )


def inboxed(inbox: Path) -> FrozenList[Recorded | None]:
    return FrozenList(
        decoded(line)
        for path in sorted(inbox.iterdir())
        for line in path.read_bytes().splitlines()
    )


def test_a_recorded_pass_is_no_longer_missing(
    origin: Path, inbox: Path
) -> None:
    project = clone(origin, "project")
    assert missing(project, environment=ENVIRONMENT, keys=KEYS) == KEYS
    assert (
        record(project, results=(result(FIRST), result(SECOND)), inbox=inbox)
        is None
    )
    assert missing(project, environment=ENVIRONMENT, keys=KEYS) == (THIRD,)
    assert message(project, FIRST) == ("python lint .",)


def test_passes_git_notes_recorded_before_are_not_missing(origin: Path) -> None:
    project = local(origin, "project")
    for key in (SECOND, FIRST):
        git_record(project, key, f"python lint {key}")
    assert missing(
        project, environment=ENVIRONMENT, keys=(THIRD, FIRST, SECOND)
    ) == (THIRD,)


def test_passes_recorded_here_are_the_notes_git_would_write(
    origin: Path, inbox: Path
) -> None:
    here, cli = local(origin, "here"), local(origin, "cli")
    results = (
        result(SECOND, scope="rust"),
        result(FIRST, check="format"),
        result(THIRD, outcome="flaky", check="types", scope="src"),
    )
    assert record(here, results=results, inbox=inbox) is None
    git_record(cli, SECOND, "python lint rust")
    git_record(cli, FIRST, "python format .")
    git_record(cli, THIRD, "python types src")
    assert listed(here) == listed(cli)
    assert tree(here) == tree(cli)
    note, *_ = listed(here)
    assert git(here, "cat-file", "-p", note) == "python format .\n"


def test_only_passed_and_flaky_results_are_passes(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    results = (
        result(FIRST, outcome="failed"),
        result(SECOND, outcome="skipped"),
        result(THIRD, outcome="flaky"),
    )
    assert record(project, results=results, inbox=inbox) is None
    assert missing(project, environment=ENVIRONMENT, keys=KEYS) == (
        FIRST,
        SECOND,
    )


def test_a_later_pass_replaces_the_note_under_its_key(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    git_record(project, FIRST, "python lint .")
    assert (
        record(project, results=(result(FIRST, check="format"),), inbox=inbox)
        is None
    )
    assert message(project, FIRST) == ("python format .",)


@pytest.mark.parametrize(
    "key", FrozenList(("1" * 64, "1" * 39, "g" * 40, "HEAD", ""))
)
def test_a_key_that_is_no_object_id_is_not_recorded(
    origin: Path, inbox: Path, key: str
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(key),), inbox=inbox) is None
    assert not git(project, "for-each-ref", REF)


def lock_of(project: Path) -> Path:
    lock = project / ".git" / f"{REF}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    return lock


def test_a_pass_that_cannot_be_written_is_a_failure(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    lock = lock_of(project)
    with lock.open("w"):
        failed = record(
            project, results=(result(SECOND),), inbox=inbox, patience=0.2
        )
    lock.unlink()
    assert failed == RecordFailure(
        operation="write notes", diagnostic=f"no pass written for {SECOND}"
    )
    assert held(project) == (FIRST,)


def recorded_first(directory: Path, inbox: Path) -> RecordFailure | None:
    return record(directory, results=(result(FIRST),), inbox=inbox)


def test_a_pass_waits_for_the_lock_its_holder_releases(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    lock = lock_of(project)
    with ProcessPoolExecutor(max_workers=1) as pool:
        assert pool.submit(len, str(project)).result()
        with lock.open("w"):
            waiting = pool.submit(recorded_first, project, inbox)
            sleep(HELD)
        lock.unlink()
        assert waiting.result() is None
    assert held(project) == (FIRST,)


def test_a_lock_its_holder_left_behind_is_recovered(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    lock = lock_of(project)
    _ = lock.write_text("")
    utime(lock, (0, 0))
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    assert not lock.exists()
    assert held(project) == (FIRST,)


def test_a_pending_ref_a_crashed_run_left_adds_nothing(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(SECOND),), inbox=inbox) is None
    opened = pygit2.Repository(str(project))
    written = opened.lookup_reference(REF)
    _ = opened.references.create(f"{PENDING}{getpid()}", written.target)
    written.delete()
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    assert held(project) == (FIRST,)


def test_notes_that_cannot_be_read_hold_no_pass(origin: Path) -> None:
    project = local(origin, "project")
    git_record(project, FIRST, "python lint .")
    point_notes(project, blob_of(project, b"x"))
    assert missing(project, environment=ENVIRONMENT, keys=KEYS) == KEYS


def test_passes_are_read_from_and_recorded_into_the_folders_git_fans_out(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    keys = FrozenList(
        f"{number * SPREAD % SPACE:040x}" for number in range(MANY)
    )
    notes_tree(project, FrozenList(f"{key[:2]}/{key[2:]}" for key in keys))
    assert missing(project, environment=ENVIRONMENT, keys=(*keys, FIRST)) == (
        FIRST,
    )
    known, *_ = keys
    passes = (result(known), result(FIRST, check="format"))
    assert record(project, results=passes, inbox=inbox) is None
    assert missing(project, environment=ENVIRONMENT, keys=(*keys, FIRST)) == ()
    assert message(project, known) == ("python lint .",)


def test_a_file_in_the_notes_tree_that_is_no_note_is_not_a_pass(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    notes_tree(project, (FIRST, "README"))
    assert missing(
        project, environment=ENVIRONMENT, keys=(FIRST, "README")
    ) == ("README",)


def test_notes_commits_carry_the_standards_identity(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    author = git(project, "log", "-1", "--format=%an <%ae>", REF)
    assert author.strip() == "standards <checks@standards.invalid>"
    assert git(project, "log", "-1", "--format=%cn <%ce>", REF) == author


def test_a_folder_outside_git_is_no_repository(
    tmp_path: Path, inbox: Path
) -> None:
    folder = tmp_path / "plain"
    folder.mkdir()
    failed = RecordFailure(
        operation="open repository", diagnostic=f"no Git repository at {folder}"
    )
    assert record(folder, results=(result(FIRST),), inbox=inbox) == failed
    assert push(folder, environment=ENVIRONMENT) == failed
    assert missing(folder, environment=ENVIRONMENT, keys=KEYS) == KEYS
    assert inboxed(inbox) == (
        Recorded(repo=str(folder), check_result=result(FIRST)),
    )


def test_a_pushed_pass_is_not_missing_in_another_clone(
    origin: Path, inbox: Path
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    assert record(first, results=(result(FIRST),), inbox=inbox) is None
    assert push(first, environment=ENVIRONMENT) is None
    assert missing(second, environment=ENVIRONMENT, keys=KEYS) == (
        SECOND,
        THIRD,
    )
    assert listed(origin) == listed(first)


def test_missing_reads_local_passes_when_origin_has_none(
    origin: Path, inbox: Path
) -> None:
    project = clone(origin, "project")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    assert missing(project, environment=ENVIRONMENT, keys=KEYS) == (
        SECOND,
        THIRD,
    )


def test_a_project_without_origin_keeps_its_passes_local(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "local")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    assert push(project, environment=UNFOUND) is None
    assert missing(project, environment=UNFOUND, keys=KEYS) == (SECOND, THIRD)


def test_notes_are_kept_from_a_subfolder_and_a_linked_worktree(
    origin: Path, inbox: Path
) -> None:
    project = clone(origin, "project")
    folder = project / "packages/core"
    folder.mkdir(parents=True)
    _ = git(project, "commit", "-q", "--allow-empty", "-m", "x")
    linked = origin.parent / "linked"
    _ = git(project, "worktree", "add", "-q", str(linked))
    assert record(folder, results=(result(FIRST),), inbox=inbox) is None
    assert push(linked, environment=ENVIRONMENT) is None
    assert missing(linked, environment=ENVIRONMENT, keys=KEYS) == (
        SECOND,
        THIRD,
    )
    assert listed(origin)[1::2] == (FIRST,)


def writer(directory: Path, start: int, inbox: Path) -> RecordFailure | None:
    results = FrozenList(result(f"{start + n:040x}") for n in range(MANY))
    return record(directory, results=results, inbox=inbox)


def test_two_runs_recording_at_once_keep_every_result(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    with ProcessPoolExecutor(max_workers=FAN) as pool:
        done = FrozenList(
            pool.map(writer, (project,) * FAN, (0, MANY), (inbox,) * FAN)
        )
    assert done == (None,) * FAN
    keys = FrozenList(f"{n:040x}" for n in range(FAN * MANY))
    assert missing(project, environment=ENVIRONMENT, keys=keys) == ()
    found = inboxed(inbox)
    assert len(found) == FAN * MANY
    assert sorted(
        told.check_result.key for told in found if told is not None
    ) == sorted(keys)


def test_every_result_reaches_the_inbox_named_by_its_origin(
    origin: Path, inbox: Path
) -> None:
    project = clone(origin, "project")
    results = (result(FIRST, outcome="failed"), result("HEAD"))
    assert record(project, results=results, inbox=inbox) is None
    assert inboxed(inbox) == FrozenList(
        Recorded(repo=str(origin), check_result=told) for told in results
    )


def test_a_local_project_is_named_by_its_git_folder(
    origin: Path, inbox: Path
) -> None:
    project = local(origin, "project")
    assert record(project, results=(result(FIRST),), inbox=inbox) is None
    assert inboxed(inbox) == (
        Recorded(repo=str(project / ".git"), check_result=result(FIRST)),
    )


def test_an_inbox_that_cannot_be_written_fails_nothing(
    origin: Path, tmp_path: Path
) -> None:
    project = local(origin, "project")
    blocked = tmp_path / "blocked"
    _ = blocked.write_text("")
    assert (
        record(project, results=(result(FIRST),), inbox=blocked / "inbox")
        is None
    )
    assert held(project) == (FIRST,)


def test_a_result_no_line_can_carry_stays_out_of_the_inbox() -> None:
    kept = result(FIRST)
    lost = (result("\ud800"), replace(kept, seconds=nan))
    assert lines("repo", results=(*lost, kept)) == lines(
        "repo", results=(kept,)
    )
    assert lines("\ud800", results=(kept,)) == b""


def test_a_line_that_is_no_result_decodes_to_nothing() -> None:
    assert decoded(b'{"repo": "x"}') is None
    assert decoded(b"not json") is None


@given(
    told=builds(
        CheckResult,
        outcome=sampled_from(OUTCOMES),
        seconds=floats(allow_nan=False, allow_infinity=False),
        occurred_at=datetimes(timezones=just(UTC)),
    ),
    repo=text(),
)
def test_every_inbox_line_decodes_back_into_its_result(
    told: CheckResult, repo: str
) -> None:
    line, *rest = lines(repo, results=(told,)).splitlines(keepends=True)
    assert not rest
    assert line.endswith(b"\n")
    assert decoded(line) == Recorded(repo=repo, check_result=told)
