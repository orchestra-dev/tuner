from pathlib import Path

from tuner.core.lines import complete


def tail(path: Path, *, offset: int) -> bytes:
    try:
        with path.open("rb") as stream:
            _ = stream.seek(offset)
            return complete(stream.read())
    except OSError:
        return b""
