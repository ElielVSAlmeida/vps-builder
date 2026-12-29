"""One line of a log."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Entry:
    """Example: Entry(now, {"unit": "ssh.service"}, "Server listening")"""

    time: datetime
    source: dict[str, str]
    text: str
