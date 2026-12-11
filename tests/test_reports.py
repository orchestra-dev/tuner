from datetime import UTC, date, datetime, timedelta
from typing import Final
lazy from collections.abc import Sequence
lazy from pathlib import Path

import duckdb
from standards_runtime.collections import FrozenList
from standards_runtime.results import Ok

from tests.support import opened
from tuner.core import github, transcripts
from tuner.core.github import Branch, Event, Job, Pull, Repository, Run, Step
from tuner.core.reports import AGENTS, FAILURES, GATE, LANDING, RUNS, VOLUME
from tuner.core.telemetry import Batch, Span
from tuner.core.transcripts import Tally, Transcript
from tuner.shell import store
lazy from tuner.shell.store import Store

STANDARDS: Final = Repository(owner="orchestra-dev", name="standards")

TUNER: Final = Repository(owner="orchestra-dev", name="tuner")

DAY: Final = date(2026, 12, 8)

SESSION: Final = "00000000-0000-4000-8000-000000000001"


def _at(hour: int, minute: int = 0, *, day: int = 8) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def _job(
    number: int,
    *,
    name: str,
    started: datetime,
    seconds: int,
    failed_step: str | None = None,
) -> Job:
    return Job(
        id=number,
        name=name,
        html_url=f"https://github.com/jobs/{number}",
        created_at=started - timedelta(seconds=30),
        started_at=started,
        completed_at=started + timedelta(seconds=seconds),
        conclusion="failure" if failed_step is not None else "success",
        steps=FrozenList((
            Step(name="Set up job", conclusion="success"),
            *(
                (Step(name=failed_step, conclusion="failure"),)
                if failed_step is not None
                else ()
            ),
        )),
    )


def _run(
    number: int,
    *,
    started: datetime,
    conclusion: str,
    event: str = "merge_group",
    workflow: str = "Standards",
) -> Run:
    return Run(
        id=number,
        name=workflow,
        event=event,
        status="completed",
        conclusion=conclusion,
        head_branch="gh-readonly-queue/main/pr-7-abc",
        head_sha="abc",
        html_url=f"https://github.com/runs/{number}",
        pull_requests=(),
        created_at=started,
        run_started_at=started,
        updated_at=started + timedelta(minutes=20),
    )


def _runs() -> FrozenList[Span]:
    failed = _run(1, started=_at(10), conclusion="failure")
    passed = _run(2, started=_at(11), conclusion="success")
    cancelled = _run(3, started=_at(12), conclusion="cancelled")
    yesterday = _run(4, started=_at(10, day=7), conclusion="failure")
    elsewhere = _run(5, started=_at(13), conclusion="failure")
    return FrozenList((
        *github.run_spans(
            STANDARDS,
            run=failed,
            jobs=(
                _job(11, name="parts", started=_at(10, 1), seconds=60),
                _job(
                    12,
                    name="gate / python",
                    started=_at(10, 3),
                    seconds=600,
                    failed_step="Run checks",
                ),
            ),
        ),
        *github.run_spans(
            STANDARDS,
            run=passed,
            jobs=(_job(21, name="gate / rust", started=_at(11), seconds=300),),
        ),
        *github.run_spans(STANDARDS, run=cancelled, jobs=()),
        *github.run_spans(STANDARDS, run=yesterday, jobs=()),
        *github.run_spans(TUNER, run=elsewhere, jobs=()),
    ))


def _pull(number: int, *, opened_at: datetime, merged_at: datetime) -> Pull:
    return Pull(
        id=number * 10,
        number=number,
        title=f"Change {number}",
        base=Branch(ref="main"),
        head=Branch(ref=f"change-{number}"),
        created_at=opened_at,
        merged_at=merged_at,
        closed_at=merged_at,
        additions=number * 10,
        deletions=number,
    )


def _pulls() -> FrozenList[Span]:
    queued = (
        Event(event="added_to_merge_queue", created_at=_at(9)),
        Event(event="removed_from_merge_queue", created_at=_at(9, 6)),
        Event(event="added_to_merge_queue", created_at=_at(9, 30)),
        Event(event="merged", created_at=_at(9, 42)),
    )
    return FrozenList((
        *github.pull_spans(
            STANDARDS,
            pull=_pull(7, opened_at=_at(8), merged_at=_at(9, 42)),
            events=queued,
        ),
        *github.pull_spans(
            STANDARDS,
            pull=_pull(8, opened_at=_at(10), merged_at=_at(10, 30)),
            events=(),
        ),
        *github.pull_spans(
            STANDARDS,
            pull=_pull(9, opened_at=_at(10, day=7), merged_at=_at(11, day=7)),
            events=(),
        ),
    ))


def _agent(
    agent: str | None,
    *,
    started: datetime,
    minutes: int,
    tokens: int,
    name: str | None = None,
) -> Span:
    grown = transcripts.grown(
        None,
        tally=Tally(
            started=started,
            ended=started + timedelta(minutes=minutes),
            repository="/home/tester/projects/standards",
            model="claude-opus-5-5",
            tool_calls=3,
            input_tokens=tokens,
            output_tokens=tokens // 10,
            cache_read_tokens=tokens * 2,
            cache_creation_tokens=tokens // 2,
            counted=None,
        ),
        found=Transcript(session=SESSION, agent=agent),
        name=name,
    )
    assert grown is not None
    return grown


def _agents() -> FrozenList[Span]:
    return FrozenList((
        _agent(None, started=_at(9), minutes=90, tokens=1000),
        _agent("a1", started=_at(9, 10), minutes=5, tokens=200, name="Explore"),
    ))


def _store(tmp_path: Path) -> Store:
    target = opened(tmp_path)
    store.add(
        target,
        batch=Batch(
            spans=FrozenList((*_runs(), *_pulls(), *_agents())),
            points=FrozenList(),
        ),
    )
    return target


def _report(
    target: Store, sql: str, *, repo: str | None = None
) -> Sequence[Sequence[object]]:
    answer = store.query(target, sql=sql, parameters=(DAY, repo))
    assert isinstance(answer, Ok)
    _, rows = answer.value
    return rows


def test_runs_counts_a_days_runs_failures_and_runner_minutes(
    tmp_path: Path,
) -> None:
    target = _store(tmp_path)
    assert _report(target, RUNS) == (
        ("Standards", "merge_group", 4, 2, 1, 16.0),
    )
    assert _report(target, RUNS, repo="orchestra-dev/standards") == (
        ("Standards", "merge_group", 3, 1, 1, 16.0),
    )


def test_gate_gives_each_runs_critical_path_longest_job_and_runner_wait(
    tmp_path: Path,
) -> None:
    rows = _report(_store(tmp_path), GATE, repo="orchestra-dev/standards")
    assert rows == (
        (
            "1",
            "Standards",
            "merge_group",
            "failure",
            "10:00",
            2,
            780.0,
            "gate / python",
            600.0,
            30.0,
            11.0,
        ),
        (
            "2",
            "Standards",
            "merge_group",
            "success",
            "11:00",
            1,
            300.0,
            "gate / rust",
            300.0,
            30.0,
            5.0,
        ),
        (
            "3",
            "Standards",
            "merge_group",
            "cancellation",
            "12:00",
            0,
            None,
            None,
            None,
            None,
            0.0,
        ),
    )


def test_failures_name_the_failed_job_and_its_failed_step(
    tmp_path: Path,
) -> None:
    assert _report(_store(tmp_path), FAILURES) == (
        ("Standards", "merge_group", "failure", "failure", 1),
        ("Standards", "merge_group", "gate / python", "Run checks", 1),
    )


def test_landing_gives_lead_time_and_merge_queue_time_of_a_days_merges(
    tmp_path: Path,
) -> None:
    assert _report(_store(tmp_path), LANDING) == (
        (7, "Change 7", "09:42", 102.0, 2, 1, 18.0),
        (8, "Change 8", "10:30", 30.0, 0, 0, 0.0),
    )


def test_volume_sums_the_lines_of_a_days_merges(tmp_path: Path) -> None:
    target = _store(tmp_path)
    assert _report(target, VOLUME) == (
        ("7", "Change 7", 70, 7, 63),
        ("8", "Change 8", 80, 8, 72),
        ("total", None, 150, 15, 135),
    )
    assert not _report(target, VOLUME, repo="orchestra-dev/tuner")


def test_agents_list_a_days_sessions_with_their_sub_agents(
    tmp_path: Path,
) -> None:
    target = _store(tmp_path)
    assert _report(target, AGENTS) == (
        (
            SESSION,
            "/home/tester/projects/standards",
            "claude-opus-5-5",
            "09:00",
            90.0,
            1,
            6,
            1200,
            120,
            2400,
            600,
        ),
    )
    assert not _report(target, AGENTS, repo="orchestra-dev/tuner")


def test_a_store_holding_the_old_source_tables_still_opens(
    tmp_path: Path,
) -> None:
    path = tmp_path / store.STORE
    path.parent.mkdir(parents=True)
    with duckdb.connect(path) as old:
        for table in ("runs", "jobs", "pulls", "agent_sessions"):
            _ = old.execute(f"create table {table} (id int)")
    assert not _report(opened(tmp_path), RUNS)
