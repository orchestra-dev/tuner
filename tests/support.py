from typing import Final, final
lazy from collections.abc import Callable, Mapping
lazy from pathlib import Path

from home.core.github.access import AccessError
from home.shell.github.client import NO_PARAMETERS, Response
from standards_runtime.records import record
from standards_runtime.results import Ok

from tuner.shell import store
lazy from tuner.shell.store import Store

UNSCRIPTED: Final = '{"message":"unscripted"}'


def reply(status: int, body: str, **headers: str) -> Response:
    return Response(status, NO_PARAMETERS | headers, body)


def paged(method: str, route: str, query: Mapping[str, str]) -> str:
    page = query.get("page")
    return f"{method} {route}" + (f"#{page}" if page is not None else "")


@final
@record
class ScriptedTransport:
    request: Callable[
        [str, str, Mapping[str, str], str | None], Response | AccessError
    ]
    graphql: Callable[[str], Response | AccessError]


def scripted(replies: Mapping[str, Response]) -> ScriptedTransport:
    def request(
        method: str, route: str, query: Mapping[str, str], _body: str | None
    ) -> Response | AccessError:
        return replies.get(paged(method, route, query), reply(404, UNSCRIPTED))

    def graphql(_payload: str) -> Response | AccessError:
        return replies.get("graphql", AccessError.REQUEST_FAILED)

    return ScriptedTransport(request=request, graphql=graphql)


def opened(home: Path) -> Store:
    held = store.opened(home)
    assert isinstance(held, Ok)
    return held.value
