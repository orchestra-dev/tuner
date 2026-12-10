from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Final

from tuner.core.sessions import (
    Position,
    Tally,
    Transcript,
    complete,
    description,
    moved,
    position_read,
    position_text,
    repository,
    tallied,
    transcript,
)

SESSION: Final = "00000000-0000-4000-8000-000000000001"

FIXTURES: Final = Path(__file__).parent / "fixtures" / "claude" / "-home-tester"

HOME: Final = PurePath("/home/tester")

SUB: Final = FIXTURES / SESSION / "subagents" / "agent-a0000000000000001"

DEMO: Final = "/home/tester/projects/demo"


def _main() -> bytes:
    return (FIXTURES / f"{SESSION}.jsonl").read_bytes()


def _at(minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 1, 10, minute, second, tzinfo=UTC)


def test_a_main_transcript_is_its_session_and_a_sub_agent_names_its_parent() -> (
    None
):
    assert transcript(("-home-tester", f"{SESSION}.jsonl")) == Transcript(
        session=SESSION, parent=None
    )
    assert transcript((
        "-home-tester",
        SESSION,
        "subagents",
        "agent-a0000000000000001.jsonl",
    )) == Transcript(session="a0000000000000001", parent=SESSION)
    assert (
        transcript(("-home-tester", SESSION, "tool-results", "x.jsonl")) is None
    )


def test_only_complete_lines_are_read() -> None:
    assert complete(b'{"a":1}\n{"b":') == b'{"a":1}\n'
    assert not complete(b'{"b":')


def test_a_session_counts_each_message_s_usage_once_and_every_tool_call() -> (
    None
):
    assert tallied(_main(), counted=None, home=HOME) == Tally(
        project=DEMO,
        started=_at(0),
        ended=_at(1),
        tool_calls=1,
        input_tokens=15,
        output_tokens=27,
        cache_read_tokens=100,
        counted="msg_2",
    )


def test_a_message_counted_by_the_last_read_adds_no_usage_again() -> None:
    assert tallied(_main(), counted="msg_1", home=HOME) == Tally(
        project=DEMO,
        started=_at(0),
        ended=_at(1),
        tool_calls=1,
        input_tokens=5,
        output_tokens=7,
        cache_read_tokens=0,
        counted="msg_2",
    )


def test_a_position_keeps_the_offset_and_the_message_counted_last() -> None:
    assert position_read(None) == Position(offset=0, counted=None)
    kept = Position(offset=42, counted="msg_1")
    assert position_read(position_text(kept)) == kept
    bare = Position(offset=7, counted=None)
    assert position_read(position_text(bare)) == bare


def test_a_session_s_project_is_the_repository_holding_its_folder() -> None:
    assert repository(f"{DEMO}/src/deep", home=HOME) == DEMO
    assert (
        repository(f"{DEMO}/.claude/worktrees/agent-a1/src", home=HOME) == DEMO
    )
    assert repository("/srv/app/.claude/worktrees/one", home=HOME) == "/srv/app"
    assert repository("/home/tester/projects", home=HOME) == (
        "/home/tester/projects"
    )
    assert repository("/home/tester", home=HOME) == "/home/tester"


def test_only_projects_that_map_elsewhere_move() -> None:
    assert moved((DEMO, f"{DEMO}/src"), home=HOME) == ((DEMO, f"{DEMO}/src"),)


def test_a_sub_agent_is_described_by_its_task() -> None:
    assert description(SUB.with_suffix(".meta.json").read_bytes()) == (
        "Find the config"
    )
    assert description(b"{}") is None
    assert description(None) is None


def test_an_empty_read_counts_nothing() -> None:
    assert tallied(b"", counted="msg_1", home=HOME) == Tally(
        project=None,
        started=None,
        ended=None,
        tool_calls=0,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        counted="msg_1",
    )
