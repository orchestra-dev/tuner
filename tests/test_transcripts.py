from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Final

from tuner.core.telemetry import Span
from tuner.core.transcripts import (
    ATTRIBUTES,
    Position,
    Tally,
    Transcript,
    agent_name,
    grown,
    position_read,
    position_text,
    repository,
    tallied,
    transcript,
)

SESSION: Final = "00000000-0000-4000-8000-000000000001"

AGENT: Final = "a0000000000000001"

FIXTURES: Final = Path(__file__).parent / "fixtures" / "claude" / "-home-tester"

HOME: Final = PurePath("/home/tester")

SUB: Final = FIXTURES / SESSION / "subagents" / f"agent-{AGENT}"

DEMO: Final = "/home/tester/projects/demo"

MAIN: Final = Transcript(session=SESSION, agent=None)

SUB_AGENT: Final = Transcript(session=SESSION, agent=AGENT)

TALLY: Final = Tally(
    started=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    ended=datetime(2026, 12, 1, 10, 1, tzinfo=UTC),
    repository=DEMO,
    model="synthetic",
    tool_calls=1,
    input_tokens=118,
    output_tokens=27,
    cache_read_tokens=100,
    cache_creation_tokens=3,
    counted="msg_2",
)

EMPTY: Final = Tally(
    started=None,
    ended=None,
    repository=None,
    model=None,
    tool_calls=0,
    input_tokens=0,
    output_tokens=0,
    cache_read_tokens=0,
    cache_creation_tokens=0,
    counted="msg_1",
)


def _held(span: Span | None) -> Span:
    assert span is not None
    return span


def _main() -> bytes:
    return (FIXTURES / f"{SESSION}.jsonl").read_bytes()


def _at(minute: int) -> datetime:
    return datetime(2026, 12, 1, 10, minute, tzinfo=UTC)


def test_a_main_transcript_is_its_session_and_a_sub_agent_names_its_session() -> (
    None
):
    assert transcript(("-home-tester", f"{SESSION}.jsonl")) == MAIN
    assert (
        transcript((
            "-home-tester",
            SESSION,
            "subagents",
            f"agent-{AGENT}.jsonl",
        ))
        == SUB_AGENT
    )
    assert (
        transcript(("-home-tester", SESSION, "tool-results", "x.jsonl")) is None
    )


def test_a_session_counts_each_message_s_usage_once_and_cache_within_input() -> (
    None
):
    assert tallied(_main(), counted=None, home=HOME) == TALLY


def test_a_message_counted_by_the_last_read_adds_no_usage_again() -> None:
    assert tallied(_main(), counted="msg_1", home=HOME) == Tally(
        started=_at(0),
        ended=_at(1),
        repository=DEMO,
        model="synthetic",
        tool_calls=1,
        input_tokens=5,
        output_tokens=7,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        counted="msg_2",
    )


def test_an_empty_read_counts_nothing() -> None:
    assert tallied(b"", counted="msg_1", home=HOME) == EMPTY


def test_a_position_keeps_the_offset_and_the_message_counted_last() -> None:
    assert position_read(None) == Position(offset=0, counted=None)
    kept = Position(offset=42, counted="msg_1")
    assert position_read(position_text(kept)) == kept
    bare = Position(offset=7, counted=None)
    assert position_read(position_text(bare)) == bare


def test_a_session_s_repository_is_the_one_holding_its_folder() -> None:
    assert repository(f"{DEMO}/src/deep", home=HOME) == DEMO
    assert (
        repository(f"{DEMO}/.claude/worktrees/agent-a1/src", home=HOME) == DEMO
    )
    assert repository("/srv/app/.claude/worktrees/one", home=HOME) == "/srv/app"
    assert repository("/home/tester/projects", home=HOME) == (
        "/home/tester/projects"
    )


def test_a_sub_agent_is_named_by_its_agent_type() -> None:
    assert agent_name(SUB.with_suffix(".meta.json").read_bytes()) == "Explore"
    assert agent_name(b"{}") is None
    assert agent_name(None) is None


def test_a_session_span_carries_gen_ai_counts_under_ids_from_the_session() -> (
    None
):
    span = grown(None, tally=TALLY, found=MAIN, name=None)
    assert span is not None
    assert (span.trace_id, len(span.span_id), span.parent_span_id) == (
        "cfdd7f27627418593d4287b04e56aa0d",
        16,
        None,
    )
    assert (span.service, span.name, span.started_at, span.ended_at) == (
        "claude-code",
        "invoke_agent",
        _at(0),
        _at(1),
    )
    assert span.attributes == (
        '{"gen_ai.conversation.id":"00000000-0000-4000-8000-000000000001",'
        '"gen_ai.usage.input_tokens":118,'
        '"gen_ai.usage.output_tokens":27,'
        '"gen_ai.usage.cache_read.input_tokens":100,'
        '"gen_ai.usage.cache_creation.input_tokens":3,'
        '"claude_code.tool_calls":1,'
        '"gen_ai.operation.name":"invoke_agent",'
        '"gen_ai.provider.name":"anthropic",'
        '"gen_ai.request.model":"synthetic",'
        '"claude_code.repository":"/home/tester/projects/demo"}'
    )


def test_a_sub_agent_span_is_a_child_of_its_session_span() -> None:
    session = grown(None, tally=TALLY, found=MAIN, name=None)
    agent = grown(None, tally=TALLY, found=SUB_AGENT, name="Explore")
    assert session is not None
    assert agent is not None
    assert (agent.trace_id, agent.parent_span_id, agent.name) == (
        session.trace_id,
        session.span_id,
        "invoke_agent Explore",
    )
    assert agent.span_id != session.span_id
    assert ATTRIBUTES.validate_json(agent.attributes).agent_id == AGENT


def test_a_grown_span_adds_the_new_counts_and_widens_its_time() -> None:
    first = grown(None, tally=TALLY, found=MAIN, name=None)
    later = Tally(
        started=_at(5),
        ended=_at(9),
        repository="/elsewhere",
        model="other",
        tool_calls=2,
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        counted="msg_9",
    )
    span = grown(_held(first), tally=later, found=MAIN, name=None)
    assert span is not None
    attributes = ATTRIBUTES.validate_json(span.attributes)
    assert (span.started_at, span.ended_at) == (_at(0), _at(9))
    assert (
        attributes.input_tokens,
        attributes.tool_calls,
        attributes.model,
        attributes.repository,
    ) == (119, 3, "other", DEMO)
    assert grown(_held(span), tally=EMPTY, found=MAIN, name=None) == span


def test_a_read_without_times_and_no_span_writes_nothing() -> None:
    assert grown(None, tally=EMPTY, found=MAIN, name=None) is None
