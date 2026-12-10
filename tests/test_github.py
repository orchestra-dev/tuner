from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from home.core.github.access import Repository
from home.core.issue.tracking import ReadFailure
from home.shell.github.client import Client, Response
from ordered import FrozenOrderedDict
from standards_runtime.collections import FrozenList

from tests.support import opened, reply, scripted
from tuner.shell import github
lazy from tuner.shell.store import Store

FIXTURES: Final = Path(__file__).parent / "fixtures" / "github"

REPO: Final = "/repos/lundin-labs/standards"

NOW: Final = datetime(2026, 12, 8, 20, 12, tzinfo=UTC)

RUNS_SEEN: Final = "select run_id, event, pr, conclusion, completed_at is not null from runs order by run_id"

PULLS_SEEN: Final = "select number, base, head, additions, deletions, merged_at is not null from pulls order by number"

PULLED: Final = (500, 486)

MORE: Final = '<https://api.github.com/x?page=2>; rel="next"'


def _json(name: str, **headers: str) -> Response:
    return reply(200, (FIXTURES / name).read_text(), **headers)


def _pulls() -> FrozenList[tuple[str, Response]]:
    return FrozenList((
        (f"GET {REPO}/pulls#1", _json("pulls.json", link=MORE)),
        *(
            (f"GET {REPO}/pulls/{number}", _json(f"pull-{number}.json"))
            for number in PULLED
        ),
        *(
            (
                f"GET {REPO}/issues/{number}/timeline#1",
                _json(f"timeline-{number}.json"),
            )
            for number in PULLED
        ),
    ))


def _jobs(*runs: int) -> FrozenList[tuple[str, Response]]:
    return FrozenList(
        (f"GET {REPO}/actions/runs/{run}/jobs#1", _json(f"jobs-{run}.json"))
        for run in runs
    )


def _client(runs: str, *jobs: int) -> Client:
    return Client(
        Repository("lundin-labs", "standards"),
        scripted(
            FrozenOrderedDict((
                (f"GET {REPO}/actions/runs#1", _json(runs)),
                *_jobs(*jobs),
                *_pulls(),
            ))
        ),
    )


def _rows(target: Store, sql: str) -> FrozenList[object]:
    return FrozenList(target.execute(sql).fetchall())


def test_collect_upserts_runs_and_reads_jobs_once_a_run_completes(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    first = github.collected(
        target, client=_client("runs.json", 48145832898, 48148519694), now=NOW
    )
    assert first == (
        "github lundin-labs/standards: 3 runs, 3 jobs, 2 pulls, 8 queue events\n"
    )
    second = github.collected(
        target, client=_client("runs-later.json", 48145830128), now=NOW
    )
    assert second == (
        "github lundin-labs/standards: 3 runs, 2 jobs, 1 pulls, 3 queue events\n"
    )
    assert _rows(target, RUNS_SEEN) == (
        (48145830128, "merge_group", 502, "failure", True),
        (48145832898, "merge_group", 486, "failure", True),
        (48148519694, "pull_request", 503, "success", True),
    )
    assert _rows(
        target, "select run_id, count(*) from jobs group by 1 order by 1"
    ) == ((48145830128, 2), (48145832898, 2), (48148519694, 1))


def test_collect_keeps_each_pull_and_its_queue_events_and_stops_at_the_cursor(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    for _ in range(2):
        _ = github.collected(
            target,
            client=_client("runs.json", 48145832898, 48148519694),
            now=NOW,
        )
    assert _rows(target, PULLS_SEEN) == (
        (486, "main", "476-fixtures-wiring", 6949, 9803, False),
        (500, "main", "verdict-once", 16, 11, True),
    )
    assert _rows(
        target,
        "select pr, event, count(*) from queue_events group by 1, 2 order by 1, 2",
    ) == (
        (486, "added_to_merge_queue", 3),
        (486, "removed_from_merge_queue", 2),
        (500, "added_to_merge_queue", 1),
        (500, "merged", 1),
        (500, "removed_from_merge_queue", 1),
    )
    assert _rows(target, "select source, position from cursors order by 1") == (
        ("github:pulls:lundin-labs/standards", "2026-12-08T20:01:43Z"),
        ("github:runs:lundin-labs/standards", "2026-12-08T19:45:34Z"),
    )


def test_a_failed_read_is_reported_and_leaves_the_store_unchanged(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    said = github.collected(target, client=_client("runs.json"), now=NOW)
    assert said == (
        f"github lundin-labs/standards: {ReadFailure.UNAVAILABLE}, 2 pulls, 8 queue events\n"
    )
    assert _rows(target, "select count(*) from runs") == ((0,),)


def test_a_repository_without_runs_since_the_cursor_is_collected(
    tmp_path: Path,
) -> None:
    target = opened(tmp_path)
    quiet = Client(
        Repository("lundin-labs", "standards"),
        scripted(
            FrozenOrderedDict((
                (
                    f"GET {REPO}/actions/runs#1",
                    reply(200, '{"total_count":0,"workflow_runs":[]}'),
                ),
                (f"GET {REPO}/pulls#1", reply(200, "[]")),
            ))
        ),
    )
    assert github.collected(target, client=quiet, now=NOW) == (
        "github lundin-labs/standards: 0 runs, 0 jobs, 0 pulls, 0 queue events\n"
    )
