"""The last days, one file for each, until they are safe in the storage."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TextIO

FOLDER = Path("/var/lib/vps-archive/days")
# Of one container on one day. Without a limit, a loop in an app could fill the disk.
MOST = 250_000_000  # bytes
# Of all days together, which only matters while the storage cannot be reached for long.
MOST_WAITING = 3_000_000_000
LEFT_OUT = "from here on, lines of this day are left out: there are too many"


class Spool:
    """Example: Spool(FOLDER, MOST).add(datetime.now(UTC), {"app": "blog", "text": "hi"})"""

    def __init__(self, folder: Path = FOLDER, most: int = MOST) -> None:
        self._folder = folder
        self._most = most
        self._files: dict[str, TextIO] = {}
        self.sizes: dict[str, int] = {}

    def add(self, time: datetime, values: dict[str, Any]) -> None:
        """In the file of the day it happened, in the server's time zone."""
        local = time.astimezone()
        day = local.date().isoformat()
        source = values.get("app", ""), values.get("container", values.get("unit", ""))
        key = "/".join((day, *source))
        so_far = self.sizes.get(key, 0)
        if so_far > self._most:
            return
        line = self._line(local, values)
        if so_far + len(line) > self._most:
            line = self._line(local, {**values, "text": LEFT_OUT})
            so_far = self._most
        self.sizes[key] = so_far + len(line)
        self._file(day).write(line)

    def _file(self, day: str) -> TextIO:
        if day not in self._files:
            self._folder.mkdir(parents=True, exist_ok=True)
            path = self._folder / f"{day}.jsonl"
            was_cut_off = path.exists() and not ends_with_a_line(path)
            self._files[day] = path.open("a")
            if was_cut_off:
                self._files[day].write("\n")
        return self._files[day]

    @staticmethod
    def _line(time: datetime, values: dict[str, Any]) -> str:
        entry = {"time": time.isoformat(), **values}
        return json.dumps(entry, ensure_ascii=False) + "\n"

    def close(self) -> None:
        """Everything is written after this."""
        for file in self._files.values():
            file.close()
        self._files = {}

    def tidy(self, uploaded: datetime, collected: datetime) -> None:
        """Remove the days that did not change any more after this upload began, and to
        which nothing can be added, because everything until then was collected."""
        for file in self._days():
            is_uploaded = file.stat().st_mtime < uploaded.timestamp()
            if is_uploaded and end_of(file.stem) < collected:
                file.unlink()

    def make_room(self, most: int = MOST_WAITING) -> list[str]:
        """Give up the oldest days, never the newest. Returns which."""
        days = self._days()
        given_up = []
        while len(days) > 1 and sum(file.stat().st_size for file in days) > most:
            oldest = days.pop(0)
            oldest.unlink()
            given_up.append(oldest.stem)
        return given_up

    def _days(self) -> list[Path]:
        return sorted(self._folder.glob("*.jsonl"))


def end_of(day: str) -> datetime:
    """In the server's time zone. Example: end_of("2026-12-29")"""
    return (datetime.fromisoformat(day) + timedelta(days=1)).astimezone()


def ends_with_a_line(file: Path) -> bool:
    """False after a power cut in the middle of writing one."""
    with file.open("rb") as content:
        if content.seek(0, 2) == 0:
            return True
        content.seek(-1, 2)
        return content.read() == b"\n"
