from datetime import UTC, date, datetime

from tuner.core.command import Collect, Report, asked
from tuner.core.github import Window
from tuner.core.reports import GATE


def test_collect_bounds_its_window_by_whole_days() -> None:
    assert asked(("collect",)) == Collect()
    assert asked((
        "collect",
        "--until",
        "2026-12-08",
        "--since",
        "2026-12-07",
    )) == Collect(
        window=Window(
            since=datetime(2026, 12, 7, tzinfo=UTC),
            until=datetime(2026, 12, 9, tzinfo=UTC),
        )
    )
    assert asked(("collect", "--since", "2026-12-07")) == Collect(
        window=Window(since=datetime(2026, 12, 7, tzinfo=UTC))
    )


def test_a_report_takes_its_day_and_repository() -> None:
    assert asked(("report", "gate")) == Report(sql=GATE)
    assert asked((
        "report",
        "gate",
        "--repo",
        "orchestra-dev/standards",
        "--day",
        "2026-12-08",
    )) == Report(
        sql=GATE, day=date(2026, 12, 8), repo="orchestra-dev/standards"
    )


def test_a_malformed_option_is_refused() -> None:
    for refused in (
        ("collect", "since", "2026-12-07"),
        ("collect", "--since"),
        ("collect", "--day", "2026-12-07"),
        ("collect", "--until", "tomorrow"),
        ("report", "gate", "--day", "2026-12-08", "--day", "2026-12-09"),
        ("report", "gate", "--since", "2026-12-08"),
        ("report", "gate", "repo", "orchestra-dev/standards"),
    ):
        assert asked(refused) is None
