from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from tests.support import opened
from tuner.shell import cli

FIXTURES: Final = Path(__file__).parent / "fixtures" / "claude"

NOW: Final = datetime(2026, 12, 8, tzinfo=UTC)

SESSION: Final = "00000000-0000-4000-8000-000000000001"

SESSIONS: Final = (
    "select session_id, parent_session, project, description, started_at,"
    " ended_at, tool_calls, input_tokens, output_tokens, cache_read_tokens"
    " from agent_sessions order by started_at"
)

MAIN_SESSION: Final = (
    "select project, ended_at, tool_calls, input_tokens from agent_sessions"
    " where parent_session is null"
)

LATER: Final = (
    '{"type":"assistant","cwd":"/elsewhere","sessionId":"x",'
    '"timestamp":"2026-12-01T11:00:00.000Z","message":{"id":"msg_9",'
    '"content":[{"type":"tool_use"}],'
    '"usage":{"input_tokens":1,"output_tokens":1}}}\n'
)


COLLECTED: Final = (
    "agent_sessions: {} transcripts read\n"
    "github: skipped, no repositories in ~/.config/tuner/config.json\n"
    "telemetry: 0 spans, 0 metric points\n"
)


def _home(tmp_path: Path) -> Path:
    projects = tmp_path / ".claude" / "projects"
    for fixture in FIXTURES.rglob("*.json*"):
        copy = projects / fixture.relative_to(FIXTURES)
        copy.parent.mkdir(parents=True, exist_ok=True)
        _ = copy.write_bytes(fixture.read_bytes())
    return tmp_path


def _stats(home: Path | None, *arguments: str) -> tuple[str, int]:
    return cli.answered(
        arguments,
        user=str(home) if home is not None else None,
        token=None,
        now=NOW,
    )


def _collected(home: Path) -> None:
    _, code = _stats(home, "collect")
    assert code == 0


def test_collect_adds_each_session_and_sub_agent_and_query_prints_them(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    assert _stats(home, "collect") == (COLLECTED.format(2), 0)
    assert _stats(home, "query", SESSIONS) == (
        (
            "session_id                            parent_session                        project                     description      started_at                 ended_at                   tool_calls  input_tokens  output_tokens  cache_read_tokens\n"
            f"{SESSION}                                        /home/tester/projects/demo                   2026-12-01 10:00:00+00:00  2026-12-01 10:01:00+00:00  1           15            27             100\n"
            f"a0000000000000001                     {SESSION}  /home/tester/projects/demo  Find the config  2026-12-01 10:00:10+00:00  2026-12-01 10:00:13+00:00  2           2             4              50\n"
        ),
        0,
    )


def test_collect_reads_on_from_its_cursor_and_leaves_a_partial_line(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    transcript = (
        home / ".claude" / "projects" / "-home-tester" / f"{SESSION}.jsonl"
    )
    _collected(home)
    with transcript.open("a") as stream:
        _ = stream.write(LATER + LATER[:20])
    _collected(home)
    _collected(home)
    assert _stats(home, "query", MAIN_SESSION) == (
        (
            "project                     ended_at                   tool_calls  input_tokens\n"
            "/home/tester/projects/demo  2026-12-01 11:00:00+00:00  2           16\n"
        ),
        0,
    )


def test_a_message_read_in_part_counts_its_usage_once(tmp_path: Path) -> None:
    home = _home(tmp_path)
    transcript = (
        home / ".claude" / "projects" / "-home-tester" / f"{SESSION}.jsonl"
    )
    lines = transcript.read_bytes().splitlines(keepends=True)
    _ = transcript.write_bytes(b"".join(lines[:3]))
    _collected(home)
    with transcript.open("ab") as stream:
        _ = stream.write(b"".join(lines[3:]))
    _collected(home)
    assert _stats(home, "query", MAIN_SESSION) == (
        (
            "project                     ended_at                   tool_calls  input_tokens\n"
            "/home/tester/projects/demo  2026-12-01 10:01:00+00:00  1           15\n"
        ),
        0,
    )


def test_collect_moves_a_worktree_session_to_its_repository(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    worktree = home / "projects" / "demo" / ".claude" / "worktrees" / "one"
    with opened(home) as held:
        _ = held.execute(
            "insert into agent_sessions (session_id, project) values (?, ?)",
            ("old", str(worktree / "src")),
        )
    _collected(home)
    assert _stats(
        home,
        "query",
        "select project from agent_sessions where session_id = 'old'",
    ) == (f"project\n{home / 'projects' / 'demo'}\n", 0)


def test_a_failing_query_or_unknown_command_is_refused(tmp_path: Path) -> None:
    failed, code = _stats(tmp_path, "query", "select nothing from nowhere")
    assert code == 1
    assert failed.startswith("tuner: Catalog Error")
    assert _stats(tmp_path, "collected") == (
        'usage: tuner collect | tuner query "<sql>"\n',
        2,
    )
    assert _stats(None, "collect") == ("tuner: no home folder: set HOME\n", 2)


def test_collect_needs_a_token_for_the_configured_repositories(
    tmp_path: Path,
) -> None:
    config = tmp_path / ".config" / "tuner" / "config.json"
    config.parent.mkdir(parents=True)
    _ = config.write_text('{"repositories": ["orchestra-dev/tuner"]}')
    said, code = _stats(tmp_path, "collect")
    assert code == 0
    assert "github: skipped, no token from gh auth token\n" in said
    _ = config.write_text('{"repositories": 7}')
    refused, _ = _stats(tmp_path, "collect")
    assert (
        "github: skipped, .config/tuner/config.json: 1 validation error"
        in refused
    )
