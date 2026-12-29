"""Runs other programs. The tests put a fake in its place."""

import os
import subprocess
import tempfile
from typing import Protocol


class Programs(Protocol):
    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]: ...

    def pipe(
        self, source: list[str], target: list[str], environment: dict[str, str]
    ) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]: ...


class RealPrograms:
    """Example: RealPrograms().run(["restic", "version"], {}).stdout

    Errors may quote parts of a binary copy, so bytes that are no text are replaced.
    """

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
            errors="replace",
        )

    def pipe(
        self, source: list[str], target: list[str], environment: dict[str, str]
    ) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
        """Send the output of one program to another, and return how both ended.

        Only the source gets the environment. Its errors go through a file, because a
        full pipe that nobody reads yet would stop it.
        """
        with tempfile.TemporaryFile("w+", errors="replace") as errors:
            sender = subprocess.Popen(
                source,
                env={**os.environ, **environment},
                stdout=subprocess.PIPE,
                stderr=errors,
            )
            assert sender.stdout is not None
            with sender.stdout as output:
                loaded = subprocess.run(
                    target,
                    stdin=output,
                    capture_output=True,
                    text=True,
                    errors="replace",
                )
            # Now nobody reads any more, which ends a sender that is not finished.
            code = sender.wait()
            errors.seek(0)
            sent = subprocess.CompletedProcess(source, code, "", errors.read())
        return sent, loaded
