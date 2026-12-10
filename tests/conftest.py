from pathlib import Path

import pygit2
import pytest
from hypothesis import settings

settings.register_profile("fast", max_examples=10)
settings.register_profile("full", max_examples=1000)
settings.register_profile(
    "mutation", max_examples=10, deadline=None, derandomize=True
)


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    _ = pygit2.init_repository(str(tmp_path / "origin.git"), bare=True)
    return tmp_path / "origin.git"


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    return tmp_path / "inbox"
