from datetime import datetime
from hashlib import blake2b
from pathlib import PurePath
from typing import Annotated, Final, Literal, final
lazy from collections.abc import Sequence

from pydantic import Field, TypeAdapter, ValidationError
from standards_runtime.collections import FrozenList, FrozenOrderedDict
from standards_runtime.records import record

from tuner.core.telemetry import Span

SERVICE: Final = "claude-code"

OPERATION: Final = "invoke_agent"

PROVIDER: Final = "anthropic"

SOURCE: Final = "claude:"

TRANSCRIPT: Final = ".jsonl"

SUB_AGENT: Final = "agent-"

TOOL_CALL: Final = "tool_use"

NO_MODEL: Final = "<synthetic>"

PROJECTS: Final = "projects"

WORKTREES: Final = "/.claude/worktrees/"

COUNTED: Final = " "

TRACE_BYTES: Final = 16

SPAN_BYTES: Final = 8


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
    cache_creation_input_tokens: int = 0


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
    model: str | None = None


@final
@record
class Turn:
    type: Literal["assistant"]
    message: Message


@final
@record
class Meta:
    agent_type: Annotated[str | None, Field(alias="agentType")] = None


@final
@record
class Transcript:
    session: str
    agent: str | None


@final
@record
class Position:
    offset: int
    counted: str | None


@final
@record
class Tally:
    started: datetime | None
    ended: datetime | None
    repository: str | None
    model: str | None
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    counted: str | None


@final
@record
class Attributes:
    conversation: Annotated[str, Field(alias="gen_ai.conversation.id")]
    input_tokens: Annotated[int, Field(alias="gen_ai.usage.input_tokens")]
    output_tokens: Annotated[int, Field(alias="gen_ai.usage.output_tokens")]
    cache_read_tokens: Annotated[
        int, Field(alias="gen_ai.usage.cache_read.input_tokens")
    ]
    cache_creation_tokens: Annotated[
        int, Field(alias="gen_ai.usage.cache_creation.input_tokens")
    ]
    tool_calls: Annotated[int, Field(alias="claude_code.tool_calls")]
    operation: Annotated[
        Literal["invoke_agent"], Field(alias="gen_ai.operation.name")
    ] = OPERATION
    provider: Annotated[
        Literal["anthropic"], Field(alias="gen_ai.provider.name")
    ] = PROVIDER
    model: Annotated[str | None, Field(alias="gen_ai.request.model")] = None
    repository: Annotated[str | None, Field(alias="claude_code.repository")] = (
        None
    )
    agent_id: Annotated[str | None, Field(alias="gen_ai.agent.id")] = None
    agent_name: Annotated[str | None, Field(alias="gen_ai.agent.name")] = None


ENTRY: Final = TypeAdapter(Entry)

TURNS: Final = TypeAdapter(Turn)

METAS: Final = TypeAdapter(Meta)

ATTRIBUTES: Final = TypeAdapter(Attributes)


def _decoded[T](text: bytes | str, *, schema: TypeAdapter[T]) -> T | None:
    try:
        return schema.validate_json(text, strict=True)
    except ValidationError:
        return None


def transcript(parts: Sequence[str]) -> Transcript | None:
    match parts:
        case [_, name] if name.endswith(TRANSCRIPT):
            return Transcript(session=name.removesuffix(TRANSCRIPT), agent=None)
        case [_, session, "subagents", name] if name.startswith(
            SUB_AGENT
        ) and name.endswith(TRANSCRIPT):
            return Transcript(
                session=session,
                agent=name.removeprefix(SUB_AGENT).removesuffix(TRANSCRIPT),
            )
        case _:
            return None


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


def agent_name(meta: bytes | None) -> str | None:
    decoded = _decoded(meta, schema=METAS) if meta is not None else None
    return decoded.agent_type if decoded is not None else None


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
        started=min(times, default=None),
        ended=max(times, default=None),
        repository=repository(cwd, home=home) if cwd is not None else None,
        model=next(
            (
                message.model
                for message in reversed(messages)
                if message.model not in {None, NO_MODEL}
            ),
            None,
        ),
        tool_calls=sum(
            block.type == TOOL_CALL
            for message in messages
            for block in message.content
        ),
        input_tokens=sum(
            usage.input_tokens
            + usage.cache_read_input_tokens
            + usage.cache_creation_input_tokens
            for usage in usages
        ),
        output_tokens=sum(usage.output_tokens for usage in usages),
        cache_read_tokens=sum(
            usage.cache_read_input_tokens for usage in usages
        ),
        cache_creation_tokens=sum(
            usage.cache_creation_input_tokens for usage in usages
        ),
        counted=next((message.id for message in reversed(messages)), counted),
    )


def _hex(key: str, *, size: int) -> str:
    return blake2b(key.encode(), digest_size=size).hexdigest()


def trace_id(session: str) -> str:
    return _hex(session, size=TRACE_BYTES)


def span_id(found: Transcript) -> str:
    key = (
        f"{found.session}/{found.agent}"
        if found.agent is not None
        else found.session
    )
    return _hex(key, size=SPAN_BYTES)


def _parent(found: Transcript) -> str | None:
    return (
        _hex(found.session, size=SPAN_BYTES)
        if found.agent is not None
        else None
    )


def _held(previous: Span | None, *, found: Transcript) -> Attributes:
    held = (
        _decoded(previous.attributes, schema=ATTRIBUTES)
        if previous is not None
        else None
    )
    return held or Attributes(
        conversation=found.session,
        agent_id=found.agent,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        tool_calls=0,
    )


def _attributes(
    held: Attributes, *, tally: Tally, name: str | None
) -> Attributes:
    return Attributes(
        conversation=held.conversation,
        operation=held.operation,
        provider=held.provider,
        agent_id=held.agent_id,
        agent_name=name or held.agent_name,
        input_tokens=held.input_tokens + tally.input_tokens,
        output_tokens=held.output_tokens + tally.output_tokens,
        cache_read_tokens=held.cache_read_tokens + tally.cache_read_tokens,
        cache_creation_tokens=held.cache_creation_tokens
        + tally.cache_creation_tokens,
        tool_calls=held.tool_calls + tally.tool_calls,
        model=tally.model or held.model,
        repository=held.repository or tally.repository,
    )


def _bounds(
    previous: Span | None, *, tally: Tally
) -> tuple[datetime, datetime] | None:
    match previous, tally:
        case None, Tally(
            started=datetime() as started, ended=datetime() as ended
        ):
            return started, ended
        case Span() as held, Tally(
            started=datetime() as started, ended=datetime() as ended
        ):
            return min(held.started_at, started), max(held.ended_at, ended)
        case Span() as held, _:
            return held.started_at, held.ended_at
        case _:
            return None


def grown(
    previous: Span | None, *, tally: Tally, found: Transcript, name: str | None
) -> Span | None:
    match _bounds(previous, tally=tally):
        case (started, ended):
            return _span(
                found,
                started=started,
                ended=ended,
                attributes=_attributes(
                    _held(previous, found=found), tally=tally, name=name
                ),
            )
        case _:
            return None


def _span(
    found: Transcript,
    *,
    started: datetime,
    ended: datetime,
    attributes: Attributes,
) -> Span:
    return Span(
        trace_id=trace_id(found.session),
        span_id=span_id(found),
        parent_span_id=_parent(found),
        service=SERVICE,
        name=" ".join(
            filter(None, (attributes.operation, attributes.agent_name))
        ),
        started_at=started,
        ended_at=ended,
        status="unset",
        attributes=ATTRIBUTES.dump_json(
            attributes, by_alias=True, exclude_none=True
        ).decode(),
    )
