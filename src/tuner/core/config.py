from pathlib import PurePath
from typing import Annotated, Final, final
lazy from collections.abc import Sequence

from pydantic import Field, TypeAdapter, ValidationError
from standards_runtime.records import record

CONFIG: Final = PurePath(".config", "tuner", "config.json")

REPOSITORY: Final = r"^[\w.-]+/[\w.-]+$"


@final
@record
class Config:
    repositories: Sequence[Annotated[str, Field(pattern=REPOSITORY)]] = ()


CONFIG_READ: Final = TypeAdapter(Config)


def decoded(text: str) -> Config | str:
    try:
        return CONFIG_READ.validate_json(text)
    except ValidationError as error:
        first, *_ = str(error).splitlines()
        return f"{CONFIG}: {first}"
