"""Reads the log of one container, and remembers how far it got.

Docker renames a full file from x.log to x.log.1 and so on, and starts a new one. Files are
recognised by their first line, because Linux gives the number of a deleted file to a new one.
"""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Any, BinaryIO

from vps_archive.entry import Entry

type Position = dict[str, Any]


@dataclass(frozen=True)
class OpenLog:
    file: BinaryIO
    first_line: str  # a checksum of all of it: the time, at its end, makes it unique

    @classmethod
    def open(cls, path: Path) -> "OpenLog | None":
        """None for a file that has no complete line yet."""
        file = path.open("rb")
        first = file.readline()
        file.seek(0)
        if not first.endswith(b"\n"):
            file.close()
            return None
        return cls(file, hashlib.sha256(first).hexdigest())


class LogFolder:
    """Example: list(LogFolder(Path("/run/vps-logs/abc/abc-json.log"), {}).read())"""

    def __init__(self, log: Path, position: Position) -> None:
        self._log = log
        self.position = position

    def _files(self) -> list[OpenLog]:
        """The oldest first. Opened the other way round, because a rename in between then
        shows one file twice, instead of hiding one."""
        found: dict[str, OpenLog] = {}
        for number in count():
            name = f"{self._log}.{number}" if number else str(self._log)
            try:
                opened = OpenLog.open(Path(name))
            except FileNotFoundError:
                return list(found.values())[::-1]
            if opened and opened.first_line in found:
                opened.file.close()
            elif opened:
                found[opened.first_line] = opened
        raise AssertionError("count() never ends")

    def read(self) -> Iterator[Entry]:
        """Everything that is new. Changes the position, which is for the next time."""
        files = self._files()
        known = [opened.first_line for opened in files]
        if self.position.get("first_line") in known:
            files = files[known.index(self.position["first_line"]) :]
            files[0].file.seek(self.position["offset"])
        for opened in files:
            with opened.file as file:
                yield from self._entries(file)
                self.position = {"first_line": opened.first_line, "offset": file.tell()}

    @staticmethod
    def _entries(file: BinaryIO) -> Iterator[Entry]:
        """Leaves a line that Docker is still writing for the next time."""
        while (line := file.readline()).endswith(b"\n"):
            try:
                said = json.loads(line)
                time, text = datetime.fromisoformat(said["time"]), said["log"]
            except (ValueError, KeyError):
                continue  # a power cut can leave half a line
            yield Entry(time, {}, text.rstrip("\n"))
        file.seek(-len(line), 1)
