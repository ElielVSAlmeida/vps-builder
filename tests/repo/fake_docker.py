"""A Docker that runs what an app's .env names, so deploys can be tested without one."""

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from vps_deploy.settings import App
from vps_deploy.web import Answer, NoAnswer


@dataclass
class FakeClock:
    """Example: FakeClock().sleep(5) returns at once, five seconds later."""

    time: datetime = datetime(2026, 12, 29, 12, tzinfo=UTC)

    def now(self) -> datetime:
        return self.time

    def sleep(self, seconds: float) -> None:
        self.time += timedelta(seconds=seconds)


@dataclass
class FakeDocker:
    """Both the programs and the web of a server with one app.

    Example: FakeDocker(app, broken={DIGEST}).run(["docker", "compose", "up"], {})
    """

    app: App
    broken: set[str] = field(default_factory=set)  # digests that never become healthy
    crashing_workers: set[str] = field(default_factory=set)
    failing: dict[str, str] = field(
        default_factory=dict
    )  # part of a command: what it says
    running: dict[str, str] = field(default_factory=dict)  # service: digest
    commands: list[list[str]] = field(default_factory=list)
    inspections: int = 0

    def run(
        self, command: list[str], environment: dict[str, str], text: str = ""
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        shown = " ".join(command)
        for part, said in self.failing.items():
            if part in shown:
                return subprocess.CompletedProcess(command, 1, "", said)
        output = ""
        if "up" in command:
            self._start(command[command.index("--no-deps") + 1 :])
        if command[:2] == ["docker", "inspect"]:
            output = self._inspect(command[2])
        return subprocess.CompletedProcess(command, 0, output, "")

    def pipe(self, *_: object) -> None:
        raise AssertionError("a deploy sends nothing from one program to another")

    def ask(self, method: str, address: str, headers: dict[str, str]) -> Answer:
        """Each container's address is http://SERVICE:PORT, which no real one would be."""
        service = re.fullmatch(r"http://([a-z-]+):8080/healthz", address)[1]
        if self.running[service] in self.broken:
            raise NoAnswer(f"{address} did not answer")
        return Answer(200, {}, "")

    def _start(self, services: list[str]) -> None:
        written = (self.app.folder / ".env").read_text()
        images = dict(line.split("=", 1) for line in written.splitlines())
        for service in services:
            variable = "IMAGE_" + service.upper().replace("-", "_")
            image = images.get(variable, images["IMAGE_WEB"])
            self.running[service] = image.split("@")[1]

    def _inspect(self, container: str) -> str:
        service = container.removeprefix(f"app-{self.app.name}-").removesuffix("-1")
        self.inspections += 1
        crashing = self.running.get(service) in self.crashing_workers
        started = self.inspections if crashing else 0
        networks = {f"app-{self.app.name}_edge": {"IPAddress": service}}
        shown = {
            "State": {"Running": True, "StartedAt": str(started)},
            "NetworkSettings": {"Networks": networks},
        }
        return json.dumps([shown])
