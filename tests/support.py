lazy from pathlib import Path

from standards_runtime.results import Ok

from tuner.shell import store
lazy from tuner.shell.store import Store


def opened(home: Path) -> Store:
    held = store.opened(home)
    assert isinstance(held, Ok)
    return held.value
