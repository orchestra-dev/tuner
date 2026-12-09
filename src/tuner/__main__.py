import json
import sys
from pathlib import Path
from typing import Final
lazy from collections.abc import Iterator, Sequence

from ordered.types import FrozenOrderedDict

from tuner.core.decisions import Failure, Function, records

SUFFIX: Final = ".py"


def hidden(path: Path, root: Path) -> bool:
    return any(part.startswith(".") for part in path.relative_to(root).parts)


def sources(root: Path) -> Iterator[Path]:
    if root.suffix == SUFFIX:
        yield root
    yield from sorted(
        found for found in root.rglob(f"*{SUFFIX}") if not hidden(found, root)
    )


def reading(root: str, record: Function | Failure) -> str:
    match record:
        case Function(path=path, line=line, function=name, decisions=count):
            fields = {"decisions": count, "function": name, "line": line}
        case _:
            path = record.path
            fields = {"error": record.error}
    return json.dumps({**fields, "path": path, "root": root}, sort_keys=True)


def readings(root: str) -> Iterator[str]:
    texts = FrozenOrderedDict(
        (path.as_posix(), path.read_bytes()) for path in sources(Path(root))
    )
    return (reading(root, record) for record in records(texts))


def main(roots: Sequence[str]) -> int:
    for root in roots:
        _ = sys.stdout.write("".join(f"{line}\n" for line in readings(root)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
