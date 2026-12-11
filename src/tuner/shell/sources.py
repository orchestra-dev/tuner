from typing import final
lazy from datetime import datetime
lazy from pathlib import Path

from std.record import record


@final
@record
class Sources:
    home: Path
    token: str | None
    now: datetime
