"""What each container uses, and where its log is (M1)."""

from pathlib import Path
from typing import Any

from vps_metrics.docker import Container
from vps_metrics.numbers import Number

CGROUPS = Path("/sys/fs/cgroup")
# Where the collector sees Docker's folder of logs. See roles/collector.
LOGS = Path("/run/vps-logs")


def kernel_values(file: Path) -> dict[str, int]:
    """Example: kernel_values(folder / "cpu.stat")["usage_usec"]"""
    lines = (line.split() for line in file.read_text().splitlines())
    return {name: int(value) for name, value in lines}


def use(container: Container, cgroups: Path) -> dict[str, float]:
    """Empty when it is stopped, also when that happens at this moment."""
    folder = cgroups / "system.slice" / f"docker-{container.id}.scope"
    try:
        used = int((folder / "memory.current").read_text())
        files = kernel_values(folder / "memory.stat")["inactive_file"]
        killed = kernel_values(folder / "memory.events")["oom_kill"]
        busy = kernel_values(folder / "cpu.stat")["usage_usec"]
    except OSError:
        return {}
    return {
        "cpu_seconds_total": busy / 1e6,
        # Linux takes the memory of files back when a program needs it.
        "memory_bytes": max(0, used - files),
        "out_of_memory_total": killed,
    }


def container_numbers(
    containers: list[Container], cgroups: Path = CGROUPS
) -> list[Number]:
    """Example: container_numbers(Docker(RealEngine()).containers())"""
    numbers = []
    for found in containers:
        labels = {"app": found.app, "container": found.service}
        values = {
            "running": found.is_running,
            "restarts_total": found.restarts,
            "cpu_limit": found.processors,
            "memory_limit_bytes": found.memory_limit,
            **use(found, cgroups),
        }
        numbers += [
            Number(f"vps_container_{name}", labels, value)
            for name, value in values.items()
        ]
    return numbers


def log_files(containers: list[Container]) -> list[dict[str, Any]]:
    """Tells the collector whose log each file is, so it need not ask Docker."""
    return [
        {
            "targets": ["localhost"],  # the format asks for it, and nothing uses it
            "labels": {
                "__path__": str(LOGS / found.log.parent.name / found.log.name),
                "app": found.app,
                "container": found.service,
            },
        }
        for found in containers
    ]
