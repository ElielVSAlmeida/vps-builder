"""The storage at another provider. restic encrypts everything before it leaves (B2)."""

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vps_backup.errors import BackupError
from vps_backup.programs import Programs

# By age and not by number, because an attacker could push out good copies with many
# empty ones (B4). restic counts from the newest copy, so an app that was removed keeps
# its last ones.
KEEP = [
    "--keep-within-hourly=24h",
    "--keep-within-daily=7d",
    "--keep-within-weekly=28d",
    "--keep-within-monthly=12m",
]
# Marks what vps-archive saves: logs and numbers, of which the last one of a day has all of
# the day before (M9).
ARCHIVE = "archive"
KEEP_ARCHIVES = ["--keep-within-daily=13m"]
NOTHING_THERE = 10  # restic's exit code when the storage was never prepared


class StorageError(BackupError):
    """The storage or the command that makes the copy failed. Says what it said."""


@dataclass(frozen=True)
class Copy:
    """One part of an app at one moment."""

    id: str
    app: str
    part: str
    time: datetime

    @classmethod
    def parse(cls, snapshot: dict[str, Any]) -> "Copy | None":
        """None for a snapshot that this program did not make."""
        tags = dict(tag.split("=", 1) for tag in snapshot.get("tags", []) if "=" in tag)
        if not {"app", "part"} <= tags.keys():
            return None
        time = datetime.fromisoformat(snapshot["time"])
        return cls(snapshot["id"], tags["app"], tags["part"], time)


class Restic:
    """Example: Restic(settings.environment, RealPrograms()).clean()"""

    # Cleaning up locks the storage for a moment, and then the others wait.
    _patient = ("restic", "--quiet", "--retry-lock=5m")

    def __init__(self, environment: dict[str, str], programs: Programs) -> None:
        self._environment = environment
        self._programs = programs

    def save_output(self, app: str, part: str, command: list[str]) -> None:
        """Save what a command prints. If the command fails, nothing is saved."""
        name = ["--stdin-filename", f"{app}-{part}"]
        self._backup(app, part, [*name, "--stdin-from-command", "--", *command])

    def save_folder(self, app: str, part: str, folder: Path) -> None:
        self._backup(app, part, [str(folder)])

    def load_output(self, copy: Copy, command: list[str]) -> None:
        """Give a copy that save_output() made to a command.

        Checks both ends: a program that reads half a copy may well be content with it.
        """
        dump = [*self._patient, "dump", copy.id, f"/{copy.app}-{copy.part}"]
        sent, loaded = self._programs.pipe(dump, command, self._environment)
        # When loading fails, sending does too, and the reason is with the first.
        self._checked(f"{copy.app}/{copy.part}: loading", loaded)
        self._checked(f"{copy.app}/{copy.part}: restic dump", sent)

    def restore_folder(self, copy: Copy, folder: Path) -> None:
        """Bring back what save_folder() saved, with its owners and rights."""
        self.ask(["restore", f"{copy.id}:{folder}", "--target", str(folder)])

    def read_folder(self, copy: Copy, folder: Path) -> None:
        """Read back all that save_folder() saved, without using any disk space."""
        source = ["--archive", "tar", f"{copy.id}:{folder}", "/"]
        dump = [*self._patient, "dump", *source]
        listing = ["tar", "--list", "--file=-"]
        sent, listed = self._programs.pipe(dump, listing, self._environment)
        self._checked(f"{copy.app}/{copy.part}: restic dump", sent)
        self._checked(f"{copy.app}/{copy.part}: tar", listed)

    def size(self, copy: Copy) -> int:
        """How many bytes it has once it is restored, which is more than it takes here."""
        measure = ["stats", "--json", "--mode=restore-size", copy.id]
        return int(json.loads(self.ask(measure))["total_size"])

    def copies(self) -> list[Copy]:
        """Every copy that is still there, in no particular order."""
        snapshots = json.loads(self.ask(["snapshots", "--json"]))
        return [copy for copy in map(Copy.parse, snapshots) if copy]

    def clean(self) -> None:
        """Hide what is no longer needed. This key cannot delete it (B3).

        Not "forget --prune", which leaves the storage alone if that command itself finds
        nothing to forget.
        """
        self.ask(["forget", "--group-by", "tags", *KEEP, "--keep-tag", ARCHIVE])
        self.ask(["forget", "--group-by", "tags", *KEEP_ARCHIVES, "--tag", ARCHIVE])
        self.ask(["prune"])

    def dump(self, snapshot: str, path: str, command: list[str]) -> None:
        """Give one file from the storage to a command."""
        source = [*self._patient, "dump", snapshot, path]
        sent, received = self._programs.pipe(source, command, self._environment)
        self._checked(f"{command[0]}, which gets {path},", received)
        self._checked(f"{path}: restic dump", sent)

    def unlock(self) -> None:
        """Remove the lock of a run that a restart cut off. Keeps locks that are in use."""
        self.ask(["unlock"])

    def identity(self) -> str | None:
        """The number restic gave this storage, or None if there is nothing yet."""
        answer = self._run(["cat", "config"])
        if answer.returncode == NOTHING_THERE:
            return None
        return json.loads(self._checked("restic cat", answer))["id"]

    def create(self) -> None:
        self.ask(["init"])

    def _backup(self, app: str, part: str, source: list[str]) -> None:
        self.ask(["backup", "--tag", f"app={app},part={part}", *source])

    def _run(self, words: list[str]) -> subprocess.CompletedProcess[str]:
        return self._programs.run([*self._patient, *words], self._environment)

    def ask(self, words: list[str]) -> str:
        """What restic prints for a command. Example: storage.ask(["snapshots"])"""
        return self._checked(f"restic {words[0]}", self._run(words))

    @staticmethod
    def _checked(step: str, answer: subprocess.CompletedProcess[str]) -> str:
        if answer.returncode != 0:
            said = " / ".join(answer.stderr.strip().splitlines()[-3:])
            raise StorageError(f"{step} failed: {said}")
        return answer.stdout
