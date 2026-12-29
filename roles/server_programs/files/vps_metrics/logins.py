"""Wrong passwords in a row, as the server's lockout counts them (A5, M1).

Not from the log: Ubuntu's sudo writes one line there for up to three wrong ones.
"""

import struct
from datetime import datetime, timedelta
from pathlib import Path

from vps_metrics.numbers import Number

# pam_faillock has one file per person here, and empties it after a right password.
LOCKOUT = Path("/run/faillock")
# Its faillock.h: where it was typed, unused, what kind of record this is, and the time.
RECORD = struct.Struct("=52sHHQ")
COUNTS = 1
RECENT = timedelta(minutes=10)


def _count(file: Path, since: float) -> int:
    records = file.read_bytes()
    if len(records) % RECORD.size:
        found = f"{len(records)} bytes"
        raise ValueError(f"{file} has {found}, expected a multiple of {RECORD.size}")
    return sum(
        1
        for _, _, status, when in RECORD.iter_unpack(records)
        if status & COUNTS and when >= since
    )


def wrong_passwords(folder: Path, now: datetime) -> list[Number]:
    """Example: wrong_passwords(LOCKOUT, datetime.now(UTC))"""
    if not folder.exists():
        return []
    since = (now - RECENT).timestamp()
    return [
        Number("vps_wrong_passwords", {"user": file.name}, _count(file, since))
        for file in sorted(folder.iterdir())
    ]
