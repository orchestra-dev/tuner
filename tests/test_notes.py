from pathlib import Path
from shutil import rmtree
from typing import Final

import pygit2
from standards_runtime.collections import FrozenOrderedDict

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
    point_notes,
    result,
    tree,
)
from tuner.core.passes import redacted
from tuner.passes import record
from tuner.shell.notes import (
    PUSH_ATTEMPTS,
    REF,
    Repository,
    annotated,
    attempt,
    fetch,
    has_origin,
    push_notes,
)

REJECT: Final = """\
#!/bin/sh
echo attempt >>"$GIT_DIR/attempts"
[ "$(wc -l <"$GIT_DIR/attempts")" -gt {rejections} ]
"""
ALWAYS: Final = 99


def opened(directory: Path) -> Repository:
    return pygit2.Repository(str(directory))


def recorded(directory: Path, key: str, *, check: str = "lint") -> None:
    inbox = directory.parent / "inbox"
    assert (
        record(directory, results=(result(key, check=check),), inbox=inbox)
        is None
    )


def hook(origin: Path, rejections: int) -> None:
    path = origin / "hooks/pre-receive"
    _ = path.write_text(REJECT.format(rejections=rejections), newline="\n")
    path.chmod(0o755)


def attempts(origin: Path) -> int:
    return len((origin / "attempts").read_text().splitlines())


def test_only_the_remote_named_origin_is_the_origin(origin: Path) -> None:
    project = local(origin, "project")
    _ = git(project, "remote", "add", "upstream", str(origin))
    assert not has_origin(opened(project))
    _ = git(project, "remote", "add", "origin", str(origin))
    assert has_origin(opened(project))


def test_fetching_from_an_origin_without_notes_fails(origin: Path) -> None:
    project = clone(origin, "project")
    failed = fetch(opened(project), environment=ENVIRONMENT)
    assert failed is not None
    assert failed.operation == "git fetch"
    assert "couldn't find remote ref refs/notes/checks" in failed.diagnostic
    assert (
        fetch(opened(project), environment=ENVIRONMENT, absent_ok=True) is None
    )


def test_a_failed_fetch_tells_why_even_when_absent_notes_are_accepted(
    origin: Path,
) -> None:
    project = local(origin, "project")
    absent = origin.parent / "missing.git"
    _ = git(project, "remote", "add", "origin", str(absent))
    plain = fetch(opened(project), environment=ENVIRONMENT)
    failed = fetch(opened(project), environment=ENVIRONMENT, absent_ok=True)
    assert plain is not None
    assert failed is not None
    told = f"fatal: '{absent}' does not appear to be"
    assert plain.diagnostic.count(told) == 1
    assert plain.diagnostic == plain.diagnostic.strip()
    assert failed.operation == "git fetch"
    assert failed.diagnostic.startswith(told)
    assert failed.diagnostic.endswith("and the repository exists.")
    assert failed.diagnostic.count(told) == 2


def test_a_failed_merge_is_named_with_its_diagnostic(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    recorded(first, FIRST)
    assert push_notes(opened(first), environment=ENVIRONMENT) is None
    point_notes(second, blob_of(second, b"x"))
    failed = fetch(opened(second), environment=ENVIRONMENT, absent_ok=True)
    assert failed is not None
    assert failed.operation == "git notes merge"
    assert failed.diagnostic.startswith("fatal: ")


def test_a_diagnostic_never_shows_the_credential_of_a_url() -> None:
    told = (
        "fatal: unable to access 'https://bot:s3cret@example.invalid/a.git/'\n"
    )
    assert redacted(told) == (
        "fatal: unable to access 'https://***@example.invalid/a.git/'"
    )
    assert redacted("https://user:p@ss@example.com/x.git") == (
        "https://***@example.com/x.git"
    )
    plain = (
        "fatal: '/tmp/a@b/missing.git' does not appear to be a git repository"
    )
    assert redacted(plain) == plain


def test_a_pass_git_notes_pushed_is_fetched_here(origin: Path) -> None:
    cli, here = clone(origin, "cli"), clone(origin, "here")
    git_record(cli, FIRST, "python lint .")
    _ = git(cli, "push", "-q", "origin", REF)
    recorded(here, SECOND, check="format")
    assert fetch(opened(here), environment=ENVIRONMENT) is None
    assert annotated(opened(here)) == (FIRST, SECOND)
    assert push_notes(opened(here), environment=ENVIRONMENT) is None
    assert listed(origin)[1::2] == (FIRST, SECOND)


def test_a_push_behind_origin_merges_and_retries(origin: Path) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    recorded(first, FIRST)
    recorded(second, SECOND)
    assert push_notes(opened(first), environment=ENVIRONMENT) is None
    assert push_notes(opened(second), environment=ENVIRONMENT) is None
    assert annotated(opened(origin)) == (FIRST, SECOND)
    assert annotated(opened(second)) == (FIRST, SECOND)


def test_notes_recorded_at_once_under_one_key_merge_by_union(
    origin: Path,
) -> None:
    first, second = clone(origin, "first"), clone(origin, "second")
    recorded(first, FIRST, check="b")
    recorded(first, SECOND)
    recorded(second, FIRST, check="a")
    recorded(second, SECOND)
    recorded(second, THIRD)
    assert push_notes(opened(first), environment=ENVIRONMENT) is None
    assert push_notes(opened(second), environment=ENVIRONMENT) is None
    assert message(origin, FIRST) == ("python a .", "python b .")
    assert message(origin, SECOND) == ("python lint .",)
    assert fetch(opened(first), environment=ENVIRONMENT) is None
    assert annotated(opened(first)) == (FIRST, SECOND, THIRD)
    assert tree(first) == tree(origin)


def test_a_rejected_push_is_retried_twice(origin: Path) -> None:
    hook(origin, PUSH_ATTEMPTS - 1)
    project = clone(origin, "project")
    recorded(project, FIRST)
    assert push_notes(opened(project), environment=ENVIRONMENT) is None
    assert attempts(origin) == PUSH_ATTEMPTS
    assert annotated(opened(origin)) == (FIRST,)


def test_a_push_origin_keeps_rejecting_fails_after_three_attempts(
    origin: Path,
) -> None:
    hook(origin, ALWAYS)
    project = clone(origin, "project")
    recorded(project, FIRST)
    failed = push_notes(opened(project), environment=ENVIRONMENT)
    assert failed is not None
    assert failed.operation == "git push"
    assert "pre-receive hook declined" in failed.diagnostic
    assert (PUSH_ATTEMPTS, attempts(origin)) == (3, 3)
    assert annotated(opened(origin)) == ()


def test_a_last_failed_push_still_merges_what_origin_holds(
    origin: Path,
) -> None:
    first = clone(origin, "first")
    recorded(first, FIRST)
    assert push_notes(opened(first), environment=ENVIRONMENT) is None
    second = clone(origin, "second")
    recorded(second, SECOND)
    assert (
        push_notes(opened(second), environment=ENVIRONMENT, attempts=1)
        is not None
    )
    assert annotated(opened(second)) == (FIRST, SECOND)


def test_a_push_that_lands_is_not_repeated(origin: Path) -> None:
    hook(origin, 0)
    project = clone(origin, "project")
    recorded(project, FIRST)
    assert push_notes(opened(project), environment=ENVIRONMENT) is None
    assert attempts(origin) == 1


def test_git_that_cannot_start_is_a_failure(origin: Path) -> None:
    project = clone(origin, "project")
    recorded(project, FIRST)
    unfound = FrozenOrderedDict({"PATH": ""})
    failed = push_notes(opened(project), environment=unfound, attempts=1)
    assert failed is not None
    assert failed.operation == "git push"
    assert failed.diagnostic == "git is not on PATH"


def test_git_that_fails_to_start_is_a_failure(origin: Path) -> None:
    project = clone(origin, "project")
    repo = opened(project)
    rmtree(project)
    failed = attempt(
        repo, "status", environment=ENVIRONMENT, operation="status"
    )
    assert failed is not None
    assert failed.operation == "git status"
    assert str(project) in failed.diagnostic
