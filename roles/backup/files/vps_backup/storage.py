"""The storage at another provider. restic encrypts everything before it leaves (B2)."""

import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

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
NOTHING_THERE = 10  # restic's exit code when the storage was never prepared


class StorageError(Exception):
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

    def __init__(self, environment: dict[str, str], programs: Programs) -> None:
        self._environment = environment
        self._programs = programs

    def save_output(self, app: str, part: str, command: list[str]) -> None:
        """Save what a command prints. If the command fails, nothing is saved."""
        name = ["--stdin-filename", f"{app}-{part}"]
        self._backup(app, part, [*name, "--stdin-from-command", "--", *command])

    def save_folder(self, app: str, part: str, folder: Path) -> None:
        self._backup(app, part, [str(folder)])

    def copies(self) -> list[Copy]:
        """Every copy that is still there, in no particular order."""
        snapshots = json.loads(self._restic(["snapshots", "--json"]))
        return [copy for copy in map(Copy.parse, snapshots) if copy]

    def clean(self) -> None:
        """Hide the copies that are no longer needed. This key cannot delete them (B3)."""
        self._restic(["forget", "--group-by", "tags", *KEEP, "--prune"])

    def unlock(self) -> None:
        """Remove the lock of a run that a restart cut off. Keeps locks that are in use."""
        self._restic(["unlock"])

    def identity(self) -> str | None:
        """The number restic gave this storage, or None if there is nothing yet."""
        answer = self._run(["cat", "config"])
        if answer.returncode == NOTHING_THERE:
            return None
        return json.loads(self._checked("cat", answer))["id"]

    def create(self) -> None:
        self._restic(["init"])

    def _backup(self, app: str, part: str, source: list[str]) -> None:
        self._restic(["backup", "--tag", f"app={app},part={part}", *source])

    def _run(self, words: list[str]) -> subprocess.CompletedProcess[str]:
        # Cleaning up locks the storage for a moment, and then the others wait.
        patient = ["restic", "--quiet", "--retry-lock=5m"]
        return self._programs.run([*patient, *words], self._environment)

    def _restic(self, words: list[str]) -> str:
        return self._checked(words[0], self._run(words))

    @staticmethod
    def _checked(word: str, answer: subprocess.CompletedProcess[str]) -> str:
        if answer.returncode != 0:
            said = " / ".join(answer.stderr.strip().splitlines()[-3:])
            raise StorageError(f"restic {word} failed: {said}")
        return answer.stdout
