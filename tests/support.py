from typing import Final, final
lazy from collections.abc import Callable, Mapping
lazy from pathlib import Path

from home.core.flow import root
from home.core.flow.vocabulary import Flow
from home.core.github import configuration
from home.core.github.access import AccessError, Repositories
from home.core.github.mapping.read import Reading
from home.core.ids import ProjectId
from home.core.tracker import Ids
from home.shell.files import starter
from home.shell.github.client import Response
from ordered import FrozenOrderedDict, FrozenOrderedSet
from standards_runtime.records import record
from standards_runtime.results import Ok

from tuner.shell import store
lazy from tuner.shell.store import Store

HERE: Final = ProjectId("000071")

UNSCRIPTED: Final = '{"message":"unscripted"}'


def reply(status: int, body: str, **headers: str) -> Response:
    return Response(status, FrozenOrderedDict(headers), body)


def paged(method: str, route: str, query: Mapping[str, str]) -> str:
    page = query.get("page")
    return f"{method} {route}" + (f"#{page}" if page is not None else "")


def routed(_method: str, route: str, query: Mapping[str, str]) -> str:
    asked = "&".join(
        f"{name}={value}"
        for name, value in sorted(query.items())
        if name != "per_page"
    )
    return f"{route}?{asked}" if asked else route


type Keyed = Callable[[str, str, Mapping[str, str]], str]


@final
@record
class ScriptedTransport:
    request: Callable[
        [str, str, Mapping[str, str], str | None], Response | AccessError
    ]
    graphql: Callable[[str], Response | AccessError]


def scripted(
    replies: Mapping[str, Response], *, keyed: Keyed = paged
) -> ScriptedTransport:
    def request(
        method: str, route: str, query: Mapping[str, str], _body: str | None
    ) -> Response | AccessError:
        return replies.get(keyed(method, route, query), reply(404, UNSCRIPTED))

    def graphql(_payload: str) -> Response | AccessError:
        return replies.get("graphql", AccessError.REQUEST_FAILED)

    return ScriptedTransport(request=request, graphql=graphql)


def reading() -> Reading:
    flow = root.load(starter())
    assert isinstance(flow, Flow)
    configured = configuration.load("", flow, HERE)
    assert isinstance(configured, configuration.Configuration)
    return Reading(
        flow,
        configured,
        Ids(FrozenOrderedSet((HERE, ProjectId("000001")))),
        Repositories(),
        HERE,
    )


def opened(home: Path) -> Store:
    held = store.opened(home)
    assert isinstance(held, Ok)
    return held.value


def no_pause(seconds: float) -> None:
    assert seconds > 0
