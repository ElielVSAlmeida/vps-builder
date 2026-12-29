"""Stands in for restic, curl and docker, so the backup program runs without them."""

import subprocess
from dataclasses import dataclass, field


@dataclass
class Call:
    command: list[str]
    environment: dict[str, str]
    text: str


@dataclass
class FakePrograms:
    """Answers each call with the next answer, and with success when none is left.

    Example: FakePrograms([(10, "", "no repository")]).run(["restic"], {})
    """

    answers: list[tuple[int, str, str]] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)

    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(Call(command, environment, text))
        code, output, error = self.answers.pop(0) if self.answers else (0, "", "")
        return subprocess.CompletedProcess(command, code, output, error)

    def pipe(
        self, source: list[str], target: list[str], environment: dict[str, str]
    ) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
        """Counts as two calls, the source first."""
        return self.run(source, environment), self.run(target, {})

    @property
    def commands(self) -> list[list[str]]:
        return [call.command for call in self.calls]
