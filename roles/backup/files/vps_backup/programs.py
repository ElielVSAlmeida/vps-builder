"""Runs other programs. The tests put a fake in its place."""

import os
import subprocess
from typing import Protocol


class Programs(Protocol):
    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]: ...


class RealPrograms:
    """Example: RealPrograms().run(["restic", "version"], {}).stdout"""

    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]:
        """Secrets belong in the environment or the text, never in the command."""
        return subprocess.run(
            command,
            env={**os.environ, **environment},
            input=text,
            capture_output=True,
            text=True,
        )
