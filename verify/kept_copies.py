"""Judges the times of copies (B1, B4). Knows nothing about servers."""

from datetime import datetime, timedelta

# A run every 20 minutes, one that failed, and a few minutes to copy.
OLDEST_ALLOWED = timedelta(minutes=45)
DAY = timedelta(days=1)
# A copy is kept for each of the last 12 months, so the oldest is never younger than this
# once a server is a year old.
KEPT = 335 * DAY
MONTH = 31 * DAY


def lateness(
    times: list[datetime], complete: datetime | None, now: datetime
) -> str | None:
    """Why the newest copy is not good enough, or None if it is.

    restic also saves a copy when it could not read every file. Only the server knows.
    Example: lateness([now], complete=now, now=now) is None
    """
    newest = max(times, default=None)
    if newest is None or now - newest > OLDEST_ALLOWED:
        return f"last copy: {newest or 'never'}"
    if complete is None or now - complete > OLDEST_ALLOWED:
        return f"last complete copy: {complete or 'never'}"
    return None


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
