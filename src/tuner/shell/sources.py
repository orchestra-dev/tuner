from typing import final
lazy from datetime import datetime
lazy from pathlib import Path

from standards_runtime.records import record
lazy from home.core.refusal import Refused
lazy from home.shell.github.client import Host


@final
@record
class Sources:
    home: Path
    root: Path | None
    host: Host | Refused
    now: datetime
