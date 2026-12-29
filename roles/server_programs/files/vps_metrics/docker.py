"""Asks Docker about the containers, over the socket that only root can use (C2)."""

import http.client
import json
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

SOCKET = "/var/run/docker.sock"
PATIENCE = 5  # seconds
LABEL = "com.docker.compose."


class DockerError(Exception):
    """Docker did not answer, or not as expected."""


class Gone(DockerError):
    """The container was removed."""


class Engine(Protocol):
    def ask(self, path: str) -> Any: ...


class SocketConnection(http.client.HTTPConnection):
    """HTTP, but over a file instead of a network."""

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(PATIENCE)
        self.sock.connect(SOCKET)


class RealEngine:
    """Example: RealEngine().ask("/containers/json?all=1")"""

    def ask(self, path: str) -> Any:
        connection = SocketConnection("docker", timeout=PATIENCE)
        try:
            connection.request("GET", path)
            answer = connection.getresponse()
            body = answer.read()
        except (OSError, http.client.HTTPException) as error:
            raise DockerError(f"Docker did not answer {path}: {error}") from error
        finally:
            connection.close()
        if answer.status == 404:
            raise Gone(path)
        if answer.status != 200:
            raise DockerError(f"Docker answered {answer.status} to {path}")
        return json.loads(body)


@dataclass(frozen=True)
class Container:
    """One that belongs to an app, or to the web server."""

    id: str
    app: str
    service: str
    is_running: bool
    restarts: int
    memory_limit: int
    processors: float
    address: str | None  # where the web server reaches it
    log: Path

    @classmethod
    def parse(cls, detail: dict[str, Any]) -> "Container | None":
        """None if Docker Compose did not make it, as with throwaway databases."""
        labels = detail["Config"]["Labels"] or {}
        project = labels.get(f"{LABEL}project")
        if not project:
            return None
        networks = detail["NetworkSettings"]["Networks"] or {}
        limits = detail["HostConfig"]
        return cls(
            id=detail["Id"],
            app=app_name(project),
            service=labels[f"{LABEL}service"],
            is_running=detail["State"]["Running"],
            restarts=detail["RestartCount"],
            memory_limit=limits["Memory"],
            processors=limits["NanoCpus"] / 1e9,
            address=networks.get(f"{project}_edge", {}).get("IPAddress") or None,
            log=Path(detail["LogPath"]),
        )


def app_name(project: str) -> str:
    """No app has a name that starts with "_", so nothing can be taken for an app.

    Example: app_name("app-blog") == "blog", and app_name("web") == "_web"
    """
    return re.sub(r"^app-", "", project) if project[:4] == "app-" else f"_{project}"


class Docker:
    """Example: Docker(RealEngine()).containers()[0].app"""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def containers(self) -> list[Container]:
        """Without those that are removed while this looks at them."""
        found = []
        for listed in self._engine.ask("/containers/json?all=1"):
            try:
                detail = self._engine.ask(f"/containers/{listed['Id']}/json")
            except Gone:
                continue
            found.append(Container.parse(detail))
        return [container for container in found if container]
