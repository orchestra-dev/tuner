from datetime import UTC, datetime
from pathlib import Path
from typing import Final
lazy from collections.abc import Mapping

from std.collections import FrozenList, FrozenOrderedDict
from std.result import Ok

from tests.support import opened
from tuner.core.config import Config, decoded
from tuner.core.github import Repository, Window, has_next, repository_of
from tuner.shell import github, store
from tuner.shell.github import Failure, Fetch, Page
lazy from tuner.shell.store import Store

FIXTURES: Final = Path(__file__).parent / "fixtures" / "github"

REPOSITORY: Final = Repository(owner="orchestra-dev", name="standards")

REPO: Final = "/repos/orchestra-dev/standards"

NOW: Final = datetime(2026, 12, 8, 20, 12, tzinfo=UTC)

PULLED: Final = (500, 486)

RUN_SPANS: Final = """select name, parent_span_id is null, status,
    attributes->>'cicd.pipeline.result',
    attributes->>'cicd.pipeline.task.run.result',
    attributes->>'error.type',
    attributes->>'vcs.change.id',
    attributes->>'github.event_name',
    (attributes->>'github.job.runner_wait_seconds')::double
from spans where name not in ('pull request', 'merge queue')
order by started_at, name"""

PULL_SPANS: Final = """select name, attributes->>'vcs.change.id', started_at, ended_at,
    attributes->>'vcs.change.state',
    (attributes->>'github.pull_request.additions')::int,
    attributes->>'github.merge_queue.outcome'
from spans where name in ('pull request', 'merge queue')
order by attributes->>'vcs.change.id', started_at, name"""

ORPHANS: Final = """select name, attributes->>'vcs.change.id' from spans child
where parent_span_id is not null and not exists (
    select 1 from spans parent
    where parent.trace_id = child.trace_id and parent.span_id = child.parent_span_id
)"""

CREATED: Final = "2026-12-06T00:00:00Z..2026-12-07T23:59:59Z"

EVERYTHING: Final = "select * from spans order by span_id"


def _json(name: str, *, more: bool = False) -> Page:
    return Page(body=(FIXTURES / name).read_bytes(), more=more)


def _scripted(replies: Mapping[str, Page]) -> Fetch:
    def fetch(route: str, *, query: Mapping[str, str]) -> Page | Failure:
        key = f"{route}#{query.get('page', '')}"
        return replies.get(key, Failure(reason=f"HTTP 404 on {route}"))

    return fetch


def _pulls() -> FrozenList[tuple[str, Page]]:
    return FrozenList((
        (f"{REPO}/pulls#1", _json("pulls.json", more=True)),
        *(
            (f"{REPO}/pulls/{number}#", _json(f"pull-{number}.json"))
            for number in PULLED
        ),
        *(
            (
                f"{REPO}/issues/{number}/timeline#1",
                _json(f"timeline-{number}.json"),
            )
            for number in PULLED
        ),
    ))


def _fetch(runs: str, *jobs: int) -> Fetch:
    return _scripted(
        FrozenOrderedDict((
            (f"{REPO}/actions/runs#1", _json(runs)),
            *(
                (f"{REPO}/actions/runs/{run}/jobs#1", _json(f"jobs-{run}.json"))
                for run in jobs
            ),
            *_pulls(),
        ))
    )


def _rows(target: Store, sql: str) -> FrozenList[object]:
    answer = store.query(target, sql=sql)
    assert isinstance(answer, Ok)
    _, rows = answer.value
    return rows


def _collected(target: Store, runs: str, *jobs: int) -> str:
    return github.collected(
        target, fetch=_fetch(runs, *jobs), repo=REPOSITORY, now=NOW
    )


def test_each_completed_run_is_a_span_with_a_child_per_job(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    first = _collected(target, "runs.json", 48145832898, 48148519694)
    assert (
        first
        == "github orchestra-dev/standards: 2 runs, 3 jobs, 2 pulls, 4 spans\n"
    )
    second = _collected(target, "runs-later.json", 48145830128)
    assert (
        second
        == "github orchestra-dev/standards: 1 runs, 2 jobs, 1 pulls, 2 spans\n"
    )
    assert _rows(target, RUN_SPANS) == (
        (
            "RUN Standards",
            True,
            "error",
            "failure",
            None,
            "failure",
            "502",
            "merge_group",
            None,
        ),
        (
            "RUN Standards",
            True,
            "error",
            "failure",
            None,
            "gate / parts",
            "486",
            "merge_group",
            None,
        ),
        ("main", False, "unset", None, "skip", None, None, None, 0.0),
        ("main", False, "unset", None, "skip", None, None, None, 0.0),
        (
            "gate / parts",
            False,
            "error",
            None,
            "failure",
            "Run checks",
            None,
            None,
            47.0,
        ),
        (
            "gate / parts",
            False,
            "unset",
            None,
            "success",
            None,
            None,
            None,
            68.0,
        ),
        (
            "RUN Pull request",
            True,
            "unset",
            "success",
            None,
            None,
            "503",
            "pull_request",
            None,
        ),
        (
            "gate / verdict",
            False,
            "unset",
            None,
            "success",
            None,
            None,
            None,
            131.0,
        ),
    )


def test_a_pull_request_is_a_span_with_a_child_per_merge_queue_entry(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    _ = _collected(target, "runs.json", 48145832898, 48148519694)
    at = datetime.fromisoformat
    assert _rows(target, PULL_SPANS) == (
        (
            "merge queue",
            "486",
            at("2026-12-08T19:37:45Z"),
            at("2026-12-08T19:38:23Z"),
            None,
            None,
            "removed_from_merge_queue",
        ),
        (
            "merge queue",
            "486",
            at("2026-12-08T19:44:41Z"),
            at("2026-12-08T19:45:14Z"),
            None,
            None,
            "removed_from_merge_queue",
        ),
        (
            "pull request",
            "500",
            at("2026-12-08T19:40:06Z"),
            at("2026-12-08T20:01:42Z"),
            "merged",
            16,
            None,
        ),
        (
            "merge queue",
            "500",
            at("2026-12-08T19:43:07Z"),
            at("2026-12-08T20:01:42Z"),
            None,
            None,
            "merged",
        ),
    )
    assert _rows(target, ORPHANS) == (
        ("merge queue", "486"),
        ("merge queue", "486"),
    )
    assert _rows(target, "select source, position from cursors order by 1") == (
        ("github:pulls:orchestra-dev/standards", "2026-12-08T20:01:43Z"),
        ("github:runs:orchestra-dev/standards", "2026-12-08T19:45:34Z"),
    )


def test_a_second_import_adds_nothing(tmp_path: Path) -> None:
    target = opened(tmp_path)
    _ = _collected(
        target, "runs-later.json", 48145830128, 48145832898, 48148519694
    )
    stored = _rows(target, EVERYTHING)
    again = _collected(target, "runs-later.json")
    assert (
        again
        == "github orchestra-dev/standards: 0 runs, 0 jobs, 1 pulls, 2 spans\n"
    )
    assert _rows(target, EVERYTHING) == stored
    assert len(stored) == 12


def test_a_failed_read_is_reported_and_leaves_the_runs_unwritten(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    said = _collected(target, "runs.json")
    assert said == (
        f"github orchestra-dev/standards: HTTP 404 on {REPO}/actions/runs/48145832898/jobs, 2 pulls, 4 spans\n"
    )
    assert _rows(
        target, "select count(*) from spans where name like 'RUN %'"
    ) == ((0,),)
    assert _rows(
        target, "select count(*) from cursors where source like 'github:runs:%'"
    ) == ((0,),)


def test_a_repository_without_runs_since_the_cursor_is_collected(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    quiet = _scripted(
        FrozenOrderedDict((
            (
                f"{REPO}/actions/runs#1",
                Page(body=b'{"total_count":0,"workflow_runs":[]}', more=False),
            ),
            (f"{REPO}/pulls#1", Page(body=b"[]", more=False)),
        ))
    )
    assert github.collected(target, fetch=quiet, repo=REPOSITORY, now=NOW) == (
        "github orchestra-dev/standards: 0 runs, 0 jobs, 0 pulls, 0 spans\n"
    )


def test_a_window_bounds_runs_and_pulls_and_moves_no_cursor(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    scripted = _fetch("runs.json", 48145832898, 48148519694)

    def fetch(route: str, *, query: Mapping[str, str]) -> Page | Failure:
        created = query.get("created", CREATED)
        if route.endswith("/actions/runs") and created != CREATED:
            return Failure(reason=created)
        return scripted(route, query=query)

    window = Window(
        since=datetime(2026, 12, 6, tzinfo=UTC),
        until=datetime(2026, 12, 8, tzinfo=UTC),
    )
    assert github.collected(
        target, fetch=fetch, repo=REPOSITORY, now=NOW, window=window
    ) == ("github orchestra-dev/standards: 2 runs, 3 jobs, 0 pulls, 0 spans\n")
    assert not _rows(target, "select * from cursors")


def test_an_unexpected_reply_is_a_failure(tmp_path: Path) -> None:
    target = opened(tmp_path)
    broken = _scripted(
        FrozenOrderedDict((
            (f"{REPO}/actions/runs#1", Page(body=b"[]", more=False)),
            (f"{REPO}/pulls#1", Page(body=b"[]", more=False)),
        ))
    )
    assert github.collected(target, fetch=broken, repo=REPOSITORY, now=NOW) == (
        f"github orchestra-dev/standards: unexpected reply on {REPO}/actions/runs, 0 pulls, 0 spans\n"
    )


def test_a_link_header_names_the_next_page() -> None:
    assert has_next(
        '<https://x?page=2>; rel="next", <https://x?page=9>; rel="last"'
    )
    assert not has_next('<https://x?page=1>; rel="prev"')
    assert not has_next("")


def test_the_config_lists_repositories_as_owner_and_name() -> None:
    match decoded('{"repositories": ["orchestra-dev/tuner"]}'):
        case Config(repositories=["orchestra-dev/tuner"]):
            pass
        case other:
            raise AssertionError(other)
    assert decoded("{}") == Config()
    assert isinstance(decoded('{"repositories": ["tuner"]}'), str)
    assert isinstance(decoded('{"repositories": ['), str)
    assert repository_of("orchestra-dev/tuner") == Repository(
        owner="orchestra-dev", name="tuner"
    )
