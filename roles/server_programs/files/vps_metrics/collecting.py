"""Brings the numbers together. A source that fails does not stop the others."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from vps_backup.errors import BackupError

from vps_metrics.docker import DockerError
from vps_metrics.numbers import Number

EXPECTED = (BackupError, DockerError, OSError, ValueError, KeyError)


@dataclass(frozen=True)
class Source:
    name: str
    read: Callable[[], list[Number]]


class Collector:
    """Example: Collector([Source("docker", read_containers)]).collect(datetime.now(UTC))"""

    def __init__(self, sources: list[Source]) -> None:
        self._sources = sources
        self._problems: dict[str, str] = {}

    def collect(self, now: datetime) -> list[Number]:
        numbers = [Number("vps_metrics_written_seconds", {}, now.timestamp())]
        for source in self._sources:
            found, problem = self._read(source)
            self._report(source.name, problem)
            labels = {"source": source.name}
            numbers += [*found, Number("vps_metrics_source_ok", labels, not problem)]
        return numbers

    @staticmethod
    def _read(source: Source) -> tuple[list[Number], str]:
        try:
            return source.read(), ""
        except EXPECTED as error:
            return [], f"{type(error).__name__}: {error}"

    def _report(self, name: str, problem: str) -> None:
        """Only when it changes. Every 15 seconds would fill the server's log."""
        if problem != self._problems.get(name, ""):
            event = "source failed" if problem else "source works again"
            line = {"event": event, "source": name, "reason": problem}
            print(json.dumps(line), flush=True)
        self._problems[name] = problem
