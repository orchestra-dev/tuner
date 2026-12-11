from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from tuner.core.command import USAGE
from tuner.shell import cli

FIXTURES: Final = Path(__file__).parent / "fixtures" / "claude"

NOW: Final = datetime(2026, 12, 8, tzinfo=UTC)

SESSION: Final = "00000000-0000-4000-8000-000000000001"

SESSIONS: Final = (
    "select name, parent_span_id is null, started_at, ended_at,"
    " attributes->>'claude_code.repository',"
    " attributes->>'claude_code.tool_calls',"
    " attributes->>'gen_ai.usage.input_tokens',"
    " attributes->>'gen_ai.usage.output_tokens'"
    " from spans order by started_at"
)

SPANS: Final = "select * from spans order by span_id"

MAIN_SESSION: Final = (
    "select ended_at, attributes->>'claude_code.tool_calls',"
    " attributes->>'gen_ai.usage.input_tokens'"
    " from spans where parent_span_id is null"
)

LATER: Final = (
    '{"type":"assistant","cwd":"/elsewhere","sessionId":"x",'
    '"timestamp":"2026-12-01T11:00:00.000Z","message":{"id":"msg_9",'
    '"content":[{"type":"tool_use"}],'
    '"usage":{"input_tokens":1,"output_tokens":1}}}\n'
)


COLLECTED: Final = (
    "claude-code: {} transcripts read\n"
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


def test_collect_adds_a_span_per_session_and_sub_agent_and_again_nothing(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    assert _stats(home, "collect") == (COLLECTED.format(2), 0)
    spans = _stats(home, "query", SPANS)
    assert _stats(home, "query", SESSIONS) == (
        (
            "name                  (parent_span_id IS NULL)  started_at                 ended_at                   (attributes ->> 'claude_code.repository')  (attributes ->> 'claude_code.tool_calls')  (attributes ->> 'gen_ai.usage.input_tokens')  (attributes ->> 'gen_ai.usage.output_tokens')\n"
            "invoke_agent          True                      2026-12-01 10:00:00+00:00  2026-12-01 10:01:00+00:00  /home/tester/projects/demo                 1                                          118                                           27\n"
            "invoke_agent Explore  False                     2026-12-01 10:00:10+00:00  2026-12-01 10:00:13+00:00  /home/tester/projects/demo                 2                                          52                                            4\n"
        ),
        0,
    )
    assert _stats(home, "collect") == (COLLECTED.format(0), 0)
    assert _stats(home, "query", SPANS) == spans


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
            "ended_at                   (attributes ->> 'claude_code.tool_calls')  (attributes ->> 'gen_ai.usage.input_tokens')\n"
            "2026-12-01 11:00:00+00:00  2                                          119\n"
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
            "ended_at                   (attributes ->> 'claude_code.tool_calls')  (attributes ->> 'gen_ai.usage.input_tokens')\n"
            "2026-12-01 10:01:00+00:00  1                                          118\n"
        ),
        0,
    )


def test_a_failing_query_or_unknown_command_is_refused(tmp_path: Path) -> None:
    failed, code = _stats(tmp_path, "query", "select nothing from nowhere")
    assert code == 1
    assert failed.startswith("tuner: Catalog Error")
    for refused in (
        ("collected",),
        ("collect", "--since", "2026-13-01"),
        ("collect", "--since", "2026-12-08", "--since", "2026-12-09"),
        ("report", "nothing"),
        ("report", "gate", "--days", "2026-12-08"),
    ):
        assert _stats(tmp_path, *refused) == (f"usage: {USAGE}\n", 2)
    assert _stats(None, "collect") == ("tuner: no home folder: set HOME\n", 2)


def test_a_report_defaults_to_the_day_of_now(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _collected(home)
    said, code = _stats(home, "report", "agents")
    assert code == 0
    assert said.startswith("session ")
    assert len(said.splitlines()) == 1
    dated, _ = _stats(home, "report", "agents", "--day", "2026-12-01")
    assert len(dated.splitlines()) == 2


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
