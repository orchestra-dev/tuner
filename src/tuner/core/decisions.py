import ast
from dataclasses import dataclass
from typing import Final, final
lazy from collections.abc import Iterator, Mapping

from ordered.types import FrozenList

MODULE: Final = "(module)"
BRANCHES: Final = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.BoolOp,
)

type Defined = ast.FunctionDef | ast.AsyncFunctionDef


@final
@dataclass(frozen=True, slots=True)
class Function:
    path: str
    line: int
    function: str
    decisions: int


@final
@dataclass(frozen=True, slots=True)
class Failure:
    path: str
    error: str


def own(node: ast.AST) -> int:
    match node:
        case ast.Match(cases=cases):
            return int(len(cases) > 1)
        case ast.match_case(guard=guard):
            return int(guard is not None)
        case ast.Try(handlers=handlers) | ast.TryStar(handlers=handlers):
            return int(len(handlers) > 1)
        case _:
            return int(isinstance(node, BRANCHES))


def evaluated(node: ast.AST) -> Iterator[ast.AST]:
    match node:
        case ast.FunctionDef(body=body) | ast.AsyncFunctionDef(body=body):
            return (
                child
                for child in ast.iter_child_nodes(node)
                if child not in body
            )
        case _:
            return ast.iter_child_nodes(node)


def decisions(node: ast.AST) -> int:
    return own(node) + sum(map(decisions, evaluated(node)))


def defined(node: ast.AST, owner: str) -> Iterator[tuple[str, Defined]]:
    for child in ast.iter_child_nodes(node):
        match child:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                yield f"{owner}{child.name}", child
                yield from defined(child, f"{owner}{child.name}.")
            case ast.ClassDef():
                yield from defined(child, f"{owner}{child.name}.")
            case _:
                yield from defined(child, owner)


def functions(path: str, tree: ast.Module) -> FrozenList[Function]:
    found = FrozenList(
        Function(
            path,
            node.lineno,
            name,
            sum(decisions(statement) for statement in node.body),
        )
        for name, node in defined(tree, "")
    )
    module = decisions(tree)
    head = (Function(path, 1, MODULE, module),) if module else ()
    return FrozenList((*head, *found))


def measured(path: str, text: bytes) -> FrozenList[Function | Failure]:
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        failure = Failure(path, f"{error.msg} (line {error.lineno})")
        return FrozenList((failure,))
    return FrozenList(functions(path, tree))


def records(sources: Mapping[str, bytes]) -> FrozenList[Function | Failure]:
    return FrozenList(
        record
        for path, text in sources.items()
        for record in measured(path, text)
    )
