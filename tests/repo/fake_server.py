"""A server with containers, so its numbers can be tested without one."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vps_metrics.docker import DockerError, Gone


@dataclass
class FakeEngine:
    """Docker's own answers. Example: FakeEngine([container("app-blog", "web")])"""

    details: list[dict[str, Any]]
    gone: set[str] = field(default_factory=set)  # removed after they were listed
    is_away: bool = False

    def ask(self, path: str) -> Any:
        if self.is_away:
            raise DockerError("Docker did not answer")
        if path == "/containers/json?all=1":
            return [{"Id": detail["Id"]} for detail in self.details]
        identity = path.split("/")[2]
        if identity in self.gone:
            raise Gone(path)
        return next(detail for detail in self.details if detail["Id"] == identity)


def container(
    project: str, service: str, running: bool = True, **labels: str
) -> dict[str, Any]:
    """What Docker says about one. Its ID is made of its names."""
    identity = f"{project}-{service}-id"
    return {
        "Id": identity,
        "LogPath": f"/var/lib/docker/1.1/containers/{identity}/{identity}-json.log",
        "RestartCount": 2,
        "State": {"Running": running},
        "HostConfig": {"Memory": 536870912, "NanoCpus": 500000000},
        "Config": {
            "Labels": {
                "com.docker.compose.project": project,
                "com.docker.compose.service": service,
                **labels,
            }
        },
        "NetworkSettings": {
            "Networks": {f"{project}_edge": {"IPAddress": "172.18.0.2"}}
        },
    }


def write_cgroup(root: Path, identity: str, out_of_memory: int = 0) -> None:
    """What the kernel shows about a running container."""
    folder = root / "system.slice" / f"docker-{identity}.scope"
    folder.mkdir(parents=True)
    (folder / "memory.current").write_text("300000000\n")
    (folder / "memory.stat").write_text("anon 1\ninactive_file 100000000\nfile 2\n")
    (folder / "memory.events").write_text(f"oom 9\noom_kill {out_of_memory}\n")
    (folder / "cpu.stat").write_text("usage_usec 2500000\nuser_usec 1\n")
