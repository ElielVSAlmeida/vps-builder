"""B4: verify notices when old copies are gone, and does not complain without a reason."""

from datetime import UTC, datetime, timedelta

import pytest
from kept_copies import gaps, lateness

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)
# What restic keeps: 24 hourly, 7 daily, 4 weekly and 12 monthly.
KEPT_DAYS = [0, 0.5, 1, 2, 3, 4, 5, 6, 7, 14, 21, 28, *range(59, 360, 30)]


def copies(days: list[float]) -> list[datetime]:
    return [NOW - timedelta(days=day) for day in days]


@pytest.mark.parametrize("age", [0, 1, 3, 10, 40, 100, 365, 900])
def test_B4_everything_that_should_be_kept_is_enough(age: int) -> None:
    kept = [day for day in KEPT_DAYS if day <= age]
    assert gaps(copies(kept), NOW - timedelta(days=age), NOW) == []


def test_B4_only_copies_from_today_are_not_enough() -> None:
    first = NOW - timedelta(days=5)
    assert gaps(copies([0, 0.2, 0.5]), first, NOW) == [
        "no copy from the week before today"
    ]


def test_B4_missing_old_copies_are_noticed() -> None:
    """For example after a cleanup that kept only the last days."""
    first = NOW - timedelta(days=200)
    assert gaps(copies([0, 1, 2, 3]), first, NOW) == [
        "the oldest copy is 3 days old, expected 169"
    ]


def test_B4_no_copies_at_all_are_noticed() -> None:
    assert len(gaps([], NOW - timedelta(days=200), NOW)) == 2


def test_B1_the_newest_copy_has_to_be_recent_and_complete() -> None:
    recent, old = NOW - timedelta(minutes=44), NOW - timedelta(minutes=46)
    assert lateness([old, recent], recent, NOW) is None
    assert lateness([], None, NOW) == "last copy: never"
    assert lateness([old], old, NOW) == f"last copy: {old}"
    assert lateness([old, recent], old, NOW) == f"last complete copy: {old}"
    assert lateness([recent], None, NOW) == "last complete copy: never"
