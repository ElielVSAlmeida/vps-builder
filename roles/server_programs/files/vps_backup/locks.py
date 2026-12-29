"""Keeps two runs of vps-backup out of each other's way."""

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# For everything that writes: to the storage, to an app's data or to the state file.
WRITING = Path("/run/vps-backup.lock")
# A rehearsal takes long, and the copies every 20 minutes must not wait for it.
REHEARSING = Path("/run/vps-backup-rehearsal.lock")
# For vps-archive. After days without the storage, its upload can take half an hour.
ARCHIVING = Path("/run/vps-archive.lock")


@contextmanager
def only_one_at_a_time(file: Path) -> Iterator[None]:
    """Wait until no other run has the lock. It ends with the program, even a killed one.

    Example: with only_one_at_a_time(WRITING): copy()
    """
    with file.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
