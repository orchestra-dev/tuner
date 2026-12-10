from datetime import datetime
from pathlib import PurePath
from typing import Final, Literal, final
lazy from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

SOURCE: Final = "claude:"

TRANSCRIPT: Final = ".jsonl"

SUB_AGENT: Final = "agent-"

TOOL_CALL: Final = "tool_use"

PROJECTS: Final = "projects"

WORKTREES: Final = "/.claude/worktrees/"

COUNTED: Final = " "

PROJECTS_HELD: Final = (
    "select distinct project from agent_sessions where project is not null"
)

PROJECT_MOVE: Final = "update agent_sessions set project = ? where project = ?"

UPSERT: Final = """insert into agent_sessions values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
on conflict (session_id) do update set
    parent_session = coalesce(agent_sessions.parent_session, excluded.parent_session),
    project = coalesce(agent_sessions.project, excluded.project),
    description = coalesce(excluded.description, agent_sessions.description),
    started_at = least(agent_sessions.started_at, excluded.started_at),
    ended_at = greatest(agent_sessions.ended_at, excluded.ended_at),
    tool_calls = agent_sessions.tool_calls + excluded.tool_calls,
    input_tokens = agent_sessions.input_tokens + excluded.input_tokens,
    output_tokens = agent_sessions.output_tokens + excluded.output_tokens,
    cache_read_tokens = agent_sessions.cache_read_tokens + excluded.cache_read_tokens"""


@final
@record
class Entry:
    timestamp: str | None = None
    cwd: str | None = None


@final
@record
class Usage:
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int = 0


@final
@record
class Block:
    type: str


@final
@record
class Message:
    id: str
    usage: Usage
    content: Sequence[Block]


@final
@record
class Turn:
    type: Literal["assistant"]
    message: Message


@final
@record
class Meta:
    description: str | None = None


@final
@record
class Transcript:
    session: str
    parent: str | None


@final
@record
class Position:
    offset: int
    counted: str | None


@final
@record
class Tally:
    project: str | None
    started: datetime | None
    ended: datetime | None
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    counted: str | None


ENTRY: Final = TypeAdapter(Entry)

TURNS: Final = TypeAdapter(Turn)

METAS: Final = TypeAdapter(Meta)


def _decoded[T](text: bytes, *, schema: TypeAdapter[T]) -> T | None:
    try:
        return schema.validate_json(text, strict=True)
    except ValidationError:
        return None


def transcript(parts: Sequence[str]) -> Transcript | None:
    match parts:
        case [_, name] if name.endswith(TRANSCRIPT):
            return Transcript(
                session=name.removesuffix(TRANSCRIPT), parent=None
            )
        case [_, parent, "subagents", name] if name.startswith(
            SUB_AGENT
        ) and name.endswith(TRANSCRIPT):
            return Transcript(
                session=name.removeprefix(SUB_AGENT).removesuffix(TRANSCRIPT),
                parent=parent,
            )
        case _:
            return None


def source(relative: str) -> str:
    return SOURCE + relative


def position_read(text: str | None) -> Position:
    if text is None:
        return Position(offset=0, counted=None)
    offset, _, counted = text.partition(COUNTED)
    return Position(offset=int(offset), counted=counted or None)


def position_text(position: Position) -> str:
    return f"{position.offset}{COUNTED}{position.counted or ''}"


def repository(cwd: str, *, home: PurePath) -> str:
    within, _, _ = cwd.partition(WORKTREES)
    path = PurePath(within)
    projects = home / PROJECTS
    if path.is_relative_to(projects) and path != projects:
        first, *_ = path.relative_to(projects).parts
        return str(projects / first)
    return within


def moved(
    held: Sequence[str], *, home: PurePath
) -> FrozenList[tuple[str, str]]:
    return FrozenList(
        (found, project)
        for project in held
        if (found := repository(project, home=home)) != project
    )


def complete(chunk: bytes) -> bytes:
    return chunk[: chunk.rfind(b"\n") + 1]


def description(meta: bytes | None) -> str | None:
    decoded = _decoded(meta, schema=METAS) if meta is not None else None
    return decoded.description if decoded is not None else None


def _entries(lines: Sequence[bytes]) -> FrozenList[tuple[bytes, Entry]]:
    return FrozenList(
        (line, entry)
        for line in lines
        if (entry := _decoded(line, schema=ENTRY)) is not None
    )


def _messages(entries: Sequence[tuple[bytes, Entry]]) -> FrozenList[Message]:
    return FrozenList(
        turn.message
        for line, _ in entries
        if (turn := _decoded(line, schema=TURNS)) is not None
    )


def tallied(chunk: bytes, *, counted: str | None, home: PurePath) -> Tally:
    entries = _entries(FrozenList(chunk.splitlines()))
    times = FrozenList(
        datetime.fromisoformat(entry.timestamp)
        for _, entry in entries
        if entry.timestamp is not None
    )
    messages = _messages(entries)
    usages = FrozenOrderedDict(
        (message.id, message.usage)
        for message in messages
        if message.id != counted
    ).values()
    cwd = next(
        (entry.cwd for _, entry in entries if entry.cwd is not None), None
    )
    return Tally(
        project=repository(cwd, home=home) if cwd is not None else None,
        started=min(times, default=None),
        ended=max(times, default=None),
        tool_calls=sum(
            block.type == TOOL_CALL
            for message in messages
            for block in message.content
        ),
        input_tokens=sum(usage.input_tokens for usage in usages),
        output_tokens=sum(usage.output_tokens for usage in usages),
        cache_read_tokens=sum(
            usage.cache_read_input_tokens for usage in usages
        ),
        counted=next((message.id for message in reversed(messages)), counted),
    )


def row(
    found: Transcript, *, tally: Tally, described: str | None
) -> FrozenList[object]:
    return FrozenList((
        found.session,
        found.parent,
        tally.project,
        described,
        tally.started,
        tally.ended,
        tally.tool_calls,
        tally.input_tokens,
        tally.output_tokens,
        tally.cache_read_tokens,
    ))
