"""Reads the server's own log: logins, sudo, updates and our own programs."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from vps_backup.errors import BackupError
from vps_backup.programs import Programs

from vps_archive.entry import Entry

FIELDS = "_SYSTEMD_UNIT,_TRANSPORT,SYSLOG_IDENTIFIER,MESSAGE"
READ = [
    "journalctl",
    "--quiet",
    "--no-pager",
    "--output=json",
    f"--output-fields={FIELDS}",
]
LINES, STEPS = 20_000, 5


def text_of(message: Any) -> str:
    """journalctl gives a list of numbers when it is no proper text, and null when it is
    too long."""
    if isinstance(message, list):
        return bytes(message).decode(errors="replace")
    return message or ""


class Journal:
    """Example: list(Journal(RealPrograms()).read())"""

    def __init__(self, programs: Programs) -> None:
        self._programs = programs
        self.position: dict[str, str] = {}
        self.is_behind = False

    def read(self) -> Iterator[Entry]:
        """What came after the position, or in the last hour. Moves the position along.

        After a long break that is too much for the memory, so it takes several steps, and
        leaves the rest for the next time. Until then, it is behind.
        """
        self.is_behind = True
        for _ in range(STEPS):
            lines = self._next_lines()
            for line in lines:
                said = json.loads(line)
                yield self._entry(said)
                self.position = {"cursor": said["__CURSOR"]}
            if len(lines) < LINES:
                self.is_behind = False
                return

    def _next_lines(self) -> list[str]:
        cursor = self.position.get("cursor")
        start = f"--after-cursor={cursor}" if cursor else "--since=-1h"
        answer = self._programs.run([*READ, f"--lines=+{LINES}", start], {})
        if answer.returncode != 0:
            raise BackupError(f"journalctl failed: {answer.stderr.strip()[-300:]}")
        return answer.stdout.splitlines()

    @staticmethod
    def _entry(said: dict[str, Any]) -> Entry:
        time = datetime.fromtimestamp(int(said["__REALTIME_TIMESTAMP"]) / 1e6, UTC)
        source = {
            "unit": said.get("_SYSTEMD_UNIT") or said.get("_TRANSPORT", ""),
            "program": said.get("SYSLOG_IDENTIFIER", ""),
        }
        known = {name: text for name, text in source.items() if text}
        return Entry(time, known, text_of(said.get("MESSAGE")))
