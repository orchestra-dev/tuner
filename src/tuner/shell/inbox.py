from os import getpid
from pathlib import Path
from socket import gethostname
from typing import Final

INBOX: Final = Path("~/.local/share/tuner/inbox/checks")


def appended(folder: Path, *, payload: bytes) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{gethostname()}-{getpid()}.jsonl"
        with path.open("ab", buffering=0) as inbox:
            _ = inbox.write(payload)
    except OSError:
        return
