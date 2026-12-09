import textwrap
from typing import Final

import pytest
from ordered.types import FrozenList

from tuner.core.decisions import MODULE, Failure, Function, measured, records

GUARDED: Final = """\
match a:
    case 1 if b:
        pass
    case _:
        pass
"""
HANDLERS: Final = """\
try:
    pass
except ValueError:
    pass
except KeyError:
    pass
"""


def counted(body: str) -> int:
    source = "def f(a, b, c, xs):\n" + textwrap.indent(
        textwrap.dedent(body), "    "
    )
    found, *_ = measured("m.py", source.encode())
    assert isinstance(found, Function)
    assert found.function == "f"
    return found.decisions


@pytest.mark.parametrize(
    ("body", "decisions"),
    [
        ("return a\n", 0),
        ("if a:\n    return b\n", 1),
        ("if a:\n    pass\nelif b:\n    pass\nelse:\n    pass\n", 2),
        ("return b if a else c\n", 1),
        ("for x in xs:\n    pass\n", 1),
        ("async for x in xs:\n    pass\n", 1),
        ("while a:\n    pass\n", 1),
        ("while a:\n    pass\nelse:\n    pass\n", 1),
        ("return [x for x in xs]\n", 0),
        ("return {x: y for x in xs for y in x}\n", 0),
        ("return (x for x in xs if x if a)\n", 0),
        ("return [x if a else b for x in xs if b or c]\n", 2),
        ("return {x: [y for y in x] for x in xs if x and a}\n", 1),
        ("return a and b\n", 1),
        ("return a and b and c\n", 1),
        ("return a and b or c\n", 2),
        ("return a or (b and c)\n", 2),
        ("match a:\n    case 1:\n        pass\n", 0),
        ("match a:\n    case 1:\n        pass\n    case _:\n        pass\n", 1),
        (GUARDED, 2),
        ("try:\n    pass\nexcept ValueError:\n    pass\n", 0),
        (HANDLERS, 1),
        (HANDLERS.replace("except", "except*"), 1),
        ("try:\n    pass\nfinally:\n    pass\n", 0),
        ("with a:\n    assert b\n", 0),
        ("return lambda x: x if x else a\n", 1),
        ("def g(x=a or b):\n    return c and x\nreturn g\n", 1),
        ("class C:\n    N = a if b else c\n", 1),
    ],
)
def test_each_kind_of_decision_counts_in_its_function(
    body: str, decisions: int
) -> None:
    assert counted(body) == decisions


SOURCE: Final = """\
import sys

LIMIT = 1 if sys.argv else 2


@decorate(a or b)
def top(x=c if d else e):
    if x:
        return [y for y in x]
    return None


class Shell:
    NAME = "n" if sys else "m"

    def run(self):
        while self:
            pass

    class Inner:
        async def go(self):
            return self and 1


if sys.platform:

    def platform():
        return 1 if sys else 0
"""


def test_functions_and_methods_are_records_and_the_rest_is_the_module() -> None:
    assert measured("app/shell.py", SOURCE.encode()) == FrozenList((
        Function("app/shell.py", 1, MODULE, 5),
        Function("app/shell.py", 7, "top", 1),
        Function("app/shell.py", 16, "Shell.run", 1),
        Function("app/shell.py", 21, "Shell.Inner.go", 1),
        Function("app/shell.py", 27, "platform", 1),
    ))


NESTED: Final = """\
def outer(a):
    @wrap(a or 1)
    def inner(b):
        if b:
            return lambda c: c if c else b
        return None

    class Local:
        KIND = a and 1

        def method(self):
            for x in self:
                pass

    return inner(a) if a else Local
"""


def test_a_def_inside_a_function_is_its_own_record() -> None:
    assert measured("m.py", NESTED.encode()) == FrozenList((
        Function("m.py", 1, "outer", 3),
        Function("m.py", 3, "outer.inner", 2),
        Function("m.py", 11, "outer.Local.method", 1),
    ))


def test_a_module_without_decisions_has_no_module_record() -> None:
    assert measured("a.py", b"X = 1\n\n\ndef f():\n    return X\n") == (
        Function("a.py", 4, "f", 0),
    )


def test_a_file_that_does_not_parse_is_a_failure() -> None:
    assert records({"a.py": b"def f(:\n", "b.py": b"X = 1\n"}) == (
        Failure("a.py", "invalid syntax (line 1)"),
    )
