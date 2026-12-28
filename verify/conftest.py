"""What the checks share: the config repo's settings, commands, and the outside scan."""

import json
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from port_scan import ScanResult
from testinfra.host import Host

SCANNER = Path(__file__).with_name("port_scan.py")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--scan-through",
        default="",
        metavar="COMMAND",
        help="scan from another machine, such as 'ssh other-computer'",
    )
    parser.addoption(
        "--accept-no-ipv6-scan",
        action="store_true",
        help="this computer has no IPv6: skip that scan instead of failing",
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """pytest skips every check when there is no server, and that would count as a pass."""
    if items and all(item.get_closest_marker("skip") for item in items):
        raise pytest.UsageError(
            "found no server: expected at least one in the group 'servers' of inventory.yml"
        )


@dataclass(frozen=True)
class Server:
    """Runs commands on the server. Example: server.as_root("ufw status")"""

    host: Host

    def _run(self, script: str, become: bool) -> dict[str, Any]:
        return self.host.ansible(
            "ansible.builtin.shell", script, become=become, check=False
        )

    def as_root(self, script: str) -> str:
        answer = self._run(script, become=True)
        assert answer.get("rc") == 0, f"{script!r} failed: {answer}"
        return answer["stdout"]

    def as_operator(self, script: str) -> str:
        answer = self._run(script, become=False)
        assert answer.get("rc") == 0, f"{script!r} failed: {answer}"
        return answer["stdout"]

    def works_as_operator(self, script: str) -> bool:
        return self._run(script, become=False).get("rc") == 0


@pytest.fixture(scope="module")
def server(host: Host) -> Server:
    return Server(host)


@pytest.fixture(scope="module")
def settings(host: Host) -> dict[str, Any]:
    """The server's settings from the config repo."""
    return host.ansible.get_variables()


class OutsideScan:
    """Scans in the background, because a full scan takes most of a minute."""

    def __init__(self, scan_through: str) -> None:
        self._python = [*shlex.split(scan_through), "python3", "-"]
        if not scan_through:
            self._python[0] = sys.executable
        self._running: dict[str, subprocess.Popen[str]] = {}

    def start(self, address: str) -> None:
        if address in self._running:
            return
        with SCANNER.open() as program:
            self._running[address] = subprocess.Popen(
                [*self._python, address],
                stdin=program,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

    def result(self, address: str) -> ScanResult:
        self.start(address)
        process = self._running.pop(address)
        output, errors = process.communicate(timeout=300)
        if process.returncode != 0:
            reason = errors.strip().splitlines()[-1]
            pytest.fail(f"NOT TESTED: the scan of {address} could not run: {reason}")
        return ScanResult(**json.loads(output))

    def stop(self) -> None:
        for process in self._running.values():
            process.kill()


@pytest.fixture(scope="session")
def outside_scan(request: pytest.FixtureRequest) -> Iterator[OutsideScan]:
    scan = OutsideScan(request.config.getoption("--scan-through"))
    yield scan
    scan.stop()


@pytest.fixture(scope="module", autouse=True)
def scan_early(
    request: pytest.FixtureRequest, outside_scan: OutsideScan, settings: dict[str, Any]
) -> None:
    """Start scanning before the other checks, unless no selected check needs it."""
    if not any("outside_scan" in item.fixturenames for item in request.session.items):
        return
    for name in ("public_ipv4", "public_ipv6"):
        if name in settings:
            outside_scan.start(settings[name])
