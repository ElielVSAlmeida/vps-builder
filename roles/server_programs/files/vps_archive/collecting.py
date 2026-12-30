"""One round: everything that is new goes to the files of the days."""

import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from vps_backup.errors import BackupError

from vps_archive.addresses import shorten
from vps_archive.docker_logs import LogFolder
from vps_archive.journal import Journal
from vps_archive.spool import Spool

CONTAINERS = Path("/run/vps-metrics/containers.json")
POSITION = Path("/var/lib/vps-archive/position.json")
# Its time is that of the last round in which nothing failed. The upload and an alert use it.
COLLECTED = POSITION.with_name("collected")
EXPECTED = (OSError, ValueError, KeyError, BackupError)


class Numbers(Protocol):
    def read(self) -> dict[str, float]: ...


class Archive:
    """Example: Archive(CONTAINERS, journal, numbers, Spool(), POSITION).collect(now)"""

    def __init__(
        self,
        containers: Path,
        journal: Journal,
        numbers: Numbers,
        spool: Spool,
        position: Path,
    ) -> None:
        self._containers = containers
        self._journal = journal
        self._numbers = numbers
        self._spool = spool
        self._position = position
        self._problems: list[str] = []

    def collect(self, now: datetime) -> list[str]:
        """Returns what went wrong. A part that fails does not stop the others."""
        self._problems = []
        known = self._read_position()
        self._spool.sizes = known.get("sizes", {})
        reached = {
            "logs": self._save_logs(known.get("logs", {})),
            "journal": self._save_journal(known.get("journal", {})),
        }
        self._try("numbers", lambda: self._save_numbers(now))
        # Only now: a power cut before this saves some lines twice, and loses none.
        self._spool.close()
        self._remember({**reached, "sizes": self._recent_sizes(now)})
        for day in self._spool.make_room():
            reason = "given up, because collecting or uploading fails for too long"
            self._problems.append(f"{day}: {reason}")
        if not self._problems and not self._journal.is_behind:
            self._note_success(now)
        return self._problems

    def _note_success(self, now: datetime) -> None:
        """Everything from before this moment is in the files of the days."""
        collected = self._position.with_name(COLLECTED.name)
        collected.touch()
        os.utime(collected, (now.timestamp(), now.timestamp()))

    def _try(self, name: str, save: Callable[[], None]) -> None:
        try:
            save()
        except EXPECTED as error:
            self._problems.append(f"{name}: {type(error).__name__}: {error}")

    def _save_logs(self, known: dict[str, Any]) -> dict[str, Any]:
        """Goes on where each one was. What it no longer knows is a removed container."""
        reached: dict[str, Any] = {}
        self._try("containers", lambda: self._each_log(known, reached))
        return reached or known

    def _each_log(self, known: dict[str, Any], reached: dict[str, Any]) -> None:
        for target in json.loads(self._containers.read_text()):
            labels = target["labels"]
            folder = LogFolder(
                Path(labels["__path__"]), known.get(labels["__path__"], {})
            )
            source = {"app": labels["app"], "container": labels["container"]}
            self._try(
                "/".join(source.values()),
                lambda f=folder, s=source: self._one_log(f, s),
            )
            reached[labels["__path__"]] = folder.position

    def _one_log(self, folder: LogFolder, source: dict[str, str]) -> None:
        for entry in folder.read():
            self._spool.add(entry.time, {**source, "text": shorten(entry.text)})

    def _save_journal(self, known: dict[str, str]) -> dict[str, str]:
        """With complete addresses: of whoever tried to get in, not of visitors."""
        self._journal.position = known
        self._try("journal", self._each_line)
        return self._journal.position

    def _each_line(self) -> None:
        for entry in self._journal.read():
            self._spool.add(entry.time, {**entry.source, "text": entry.text})

    def _save_numbers(self, now: datetime) -> None:
        self._spool.add(now, {"numbers": self._numbers.read()})

    def _recent_sizes(self, now: datetime) -> dict[str, int]:
        """Lines of a day can arrive a day later, but not after that."""
        today = now.astimezone().date()
        return {
            key: size
            for key, size in self._spool.sizes.items()
            if (today - datetime.fromisoformat(key[:10]).date()).days <= 2
        }

    def _read_position(self) -> dict[str, Any]:
        return json.loads(self._position.read_text()) if self._position.exists() else {}

    def _remember(self, reached: dict[str, Any]) -> None:
        self._position.parent.mkdir(parents=True, exist_ok=True)
        new = self._position.with_suffix(".new")
        new.write_text(json.dumps(reached))
        new.replace(self._position)
