"""The storage at another provider. restic encrypts everything before it leaves (B2)."""

import os
import subprocess
from pathlib import Path
from typing import Protocol

# By age and not by number, because an attacker could push out good copies with many
# empty ones (B4). restic counts from the newest copy, so an app that was removed keeps
# its last ones.
KEEP = [
    "--keep-within-hourly=24h",
    "--keep-within-daily=7d",
    "--keep-within-weekly=28d",
    "--keep-within-monthly=12m",
]


class StorageError(Exception):
    """The storage or the command that makes the copy failed. Says what it said."""


class Programs(Protocol):
    def run(
        self, command: list[str], environment: dict[str, str]
    ) -> subprocess.CompletedProcess[str]: ...


class RealPrograms:
    def run(
        self, command: list[str], environment: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        everything = {**os.environ, **environment}
        return subprocess.run(command, env=everything, capture_output=True, text=True)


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

    def clean(self) -> None:
        """Hide the copies that are no longer needed. This key cannot delete them (B3)."""
        self._restic(["forget", "--group-by", "tags", *KEEP, "--prune"])

    def unlock(self) -> None:
        """Remove the lock of a run that a restart cut off. Keeps locks that are in use."""
        self._restic(["unlock"])

    def _backup(self, app: str, part: str, source: list[str]) -> None:
        self._restic(["backup", "--tag", f"app={app},part={part}", *source])

    def _restic(self, words: list[str]) -> str:
        result = self._programs.run(["restic", "--quiet", *words], self._environment)
        if result.returncode != 0:
            said = " / ".join(result.stderr.strip().splitlines()[-3:])
            raise StorageError(f"restic {words[0]} failed: {said}")
        return result.stdout
