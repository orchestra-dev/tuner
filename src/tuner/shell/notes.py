import re
from os import getpid
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess, run
from time import monotonic, sleep, time
from typing import Final, final
lazy from collections.abc import Mapping, Sequence

import pygit2
from standards_runtime.collections import FrozenList
from standards_runtime.records import record

from tuner.core.passes import RecordFailure, redacted

type Repository = pygit2.Repository
type Finished = CompletedProcess[str]

REF: Final = "refs/notes/checks"
FETCHED: Final = "refs/notes/origin/checks"
REFSPEC: Final = f"+{REF}:{FETCHED}"
UNION: Final = "cat_sort_uniq"
PUSH_ATTEMPTS: Final = 3
REF_ABSENT: Final = 2
NAME: Final = "standards"
EMAIL: Final = "checks@standards.invalid"
IDENTITY: Final = FrozenList((
    "-c",
    f"user.name={NAME}",
    "-c",
    f"user.email={EMAIL}",
))
OID: Final = re.compile(r"[0-9a-f]{40}")
FORCE: Final = True
SWAP_PATIENCE: Final = 30.0
FIRST_PAUSE: Final = 0.001
LONGEST_PAUSE: Final = 0.1
LOCK_SETTLED: Final = 2.0
PROCESSES: Final = Path("/proc")
PROCESSES_OPEN: Final = PROCESSES / "self/fd"
PENDING: Final = "refs/notes/pending/"
NOT_STARTED: Final = 127


@final
@record
class Note:
    key: str
    message: str


def repository(folder: Path) -> Repository | RecordFailure:
    try:
        found = pygit2.discover_repository(str(folder))
        if found:
            return pygit2.Repository(found)
    except pygit2.GitError as failure:
        return RecordFailure(
            operation="open repository", diagnostic=str(failure)
        )
    return RecordFailure(
        operation="open repository", diagnostic=f"no Git repository at {folder}"
    )


def top(repo: Repository) -> str:
    return repo.path if repo.is_bare else repo.workdir


def has_origin(repo: Repository) -> bool:
    return "origin" in repo.remotes.names()


def paths(tree: pygit2.Tree, *, prefix: str = "") -> FrozenList[str]:
    return FrozenList(
        path
        for entry in tree
        for path in (
            paths(entry, prefix=f"{prefix}{entry.name}")
            if isinstance(entry, pygit2.Tree)
            else (f"{prefix}{entry.name}",)
        )
    )


def annotated(repo: Repository, *, ref: str = REF) -> FrozenList[str] | None:
    try:
        tree = repo.revparse_single(ref).peel(pygit2.Tree)
    except KeyError:
        return FrozenList()
    except pygit2.GitError:
        return None
    return FrozenList(path for path in paths(tree) if OID.fullmatch(path))


def noted(
    repo: Repository,
    *,
    who: pygit2.Signature,
    old: pygit2.Reference | None,
    note: Note,
) -> pygit2.Oid:
    pending = f"{PENDING}{getpid()}"
    left = repo.references.get(pending)
    if left is not None:
        left.delete()
    if old is not None:
        _ = repo.references.create(pending, old.target)
    _ = repo.create_note(note.message, who, who, note.key, pending, FORCE)
    new = repo.revparse_single(pending).id
    repo.references.delete(pending)
    return new


def swap(repo: Repository, *, who: pygit2.Signature, note: Note) -> None:
    with repo.transaction() as locked:
        locked.lock_ref(REF)
        old = repo.references.get(REF)
        locked.set_target(REF, noted(repo, who=who, old=old, note=note))


def written(repo: Repository, *, note: Note) -> bool:
    try:
        swap(repo, who=pygit2.Signature(NAME, EMAIL), note=note)
    except pygit2.GitError, OSError:
        return False
    return True


def common_folder(repo: Repository) -> Path:
    folder = Path(repo.path)
    linked = folder / "commondir"
    if not linked.is_file():
        return folder
    return (folder / linked.read_text(encoding="utf-8").strip()).resolve()


def opened_file(handle: Path) -> str | None:
    try:
        return str(handle.readlink())
    except OSError:
        return None


def open_anywhere(path: Path) -> bool:
    return not PROCESSES_OPEN.is_dir() or any(
        opened_file(handle) == str(path)
        for handle in PROCESSES.glob("[0-9]*/fd/*")
    )


def abandoned(lock: Path, *, now: float) -> bool:
    try:
        age = now - lock.stat().st_mtime
    except OSError:
        return False
    return age > LOCK_SETTLED and not open_anywhere(lock)


def recover(repo: Repository) -> None:
    lock = common_folder(repo) / f"{REF}.lock"
    if abandoned(lock, now=time()):
        lock.unlink(missing_ok=True)


def annotate(
    repo: Repository, *, note: Note, patience: float = SWAP_PATIENCE
) -> bool:
    return retried(
        repo, note=note, until=monotonic() + patience, pause=FIRST_PAUSE
    )


def retried(
    repo: Repository, *, note: Note, until: float, pause: float
) -> bool:
    return written(repo, note=note) or (
        monotonic() < until
        and waited(repo, note=note, until=until, pause=pause)
    )


def waited(repo: Repository, *, note: Note, until: float, pause: float) -> bool:
    recover(repo)
    sleep(pause)
    return retried(
        repo, note=note, until=until, pause=min(pause * 2, LONGEST_PAUSE)
    )


def started(
    argv: Sequence[str], *, cwd: str, environment: Mapping[str, str]
) -> Finished:
    try:
        return run(
            argv,
            capture_output=True,
            text=True,
            cwd=cwd,
            env=environment,
            check=False,
        )
    except OSError as error:
        return CompletedProcess(argv, NOT_STARTED, "", str(error))


def git(
    repo: Repository, *arguments: str, environment: Mapping[str, str]
) -> Finished:
    program = which("git", path=environment.get("PATH"))
    if program is None:
        return CompletedProcess(
            arguments, NOT_STARTED, "", "git is not on PATH"
        )
    return started(
        (program, *IDENTITY, *arguments), cwd=top(repo), environment=environment
    )


def attempt(
    repo: Repository,
    *arguments: str,
    environment: Mapping[str, str],
    operation: str,
) -> RecordFailure | None:
    done = git(repo, *arguments, environment=environment)
    if done.returncode == 0:
        return None
    return RecordFailure(
        operation=f"git {operation}", diagnostic=redacted(done.stderr)
    )


def probed(
    repo: Repository, *, environment: Mapping[str, str], failed: RecordFailure
) -> RecordFailure | None:
    probe = git(
        repo, "ls-remote", "--exit-code", "origin", REF, environment=environment
    )
    if probe.returncode == REF_ABSENT:
        return None
    told = (failed.diagnostic, redacted(probe.stderr))
    return RecordFailure(
        operation=failed.operation, diagnostic="\n".join(filter(None, told))
    )


def fetch(
    repo: Repository, *, environment: Mapping[str, str], absent_ok: bool = False
) -> RecordFailure | None:
    if not has_origin(repo):
        return None
    failed = attempt(
        repo,
        "fetch",
        "origin",
        REFSPEC,
        environment=environment,
        operation="fetch",
    )
    if failed is not None:
        return (
            probed(repo, environment=environment, failed=failed)
            if absent_ok
            else failed
        )
    merge = ("notes", f"--ref={REF}", "merge", "-q", "-s", UNION, FETCHED)
    return attempt(
        repo, *merge, environment=environment, operation="notes merge"
    )


def pushed(
    repo: Repository, *, environment: Mapping[str, str], attempts: int
) -> RecordFailure | None:
    failed = attempt(
        repo, "push", "origin", REF, environment=environment, operation="push"
    )
    if failed is None:
        return None
    _ = fetch(repo, environment=environment)
    if attempts > 1:
        return pushed(repo, environment=environment, attempts=attempts - 1)
    return failed


def push_notes(
    repo: Repository,
    *,
    environment: Mapping[str, str],
    attempts: int = PUSH_ATTEMPTS,
) -> RecordFailure | None:
    if not has_origin(repo):
        return None
    return pushed(repo, environment=environment, attempts=attempts)


def named(repo: Repository) -> str:
    urls = (remote.url for remote in repo.remotes if remote.name == "origin")
    return redacted(next(urls, None) or str(common_folder(repo)))
