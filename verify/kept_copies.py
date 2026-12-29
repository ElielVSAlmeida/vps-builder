"""Judges whether old copies are still there (B4). Knows nothing about servers."""

from datetime import datetime, timedelta

DAY = timedelta(days=1)
# A copy is kept for each of the last 12 months, so the oldest is never younger than this
# once a server is a year old.
KEPT = 335 * DAY
MONTH = 31 * DAY


def gaps(times: list[datetime], first: datetime, now: datetime) -> list[str]:
    """What is missing, given when this server made its first copy.

    Allows for a few days without copies, such as after a long outage.
    Example: gaps([yesterday, today], first=yesterday, now=today) == []
    """
    age = now - first
    missing = []
    if age > 2 * DAY and not any(DAY <= now - time <= 8 * DAY for time in times):
        missing.append("no copy from the week before today")
    expected = min(age, KEPT) - MONTH
    oldest = max((now - time for time in times), default=timedelta())
    if oldest < expected:
        missing.append(
            f"the oldest copy is {oldest.days} days old, expected {expected.days}"
        )
    return missing
