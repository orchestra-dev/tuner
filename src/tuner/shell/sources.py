from typing import final
lazy from datetime import datetime
lazy from pathlib import Path

from standards_runtime.records import record


@final
@record
class Sources:
    home: Path
    token: str | None
    now: datetime
