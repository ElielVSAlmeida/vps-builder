"""What the checks share: the config repo's settings, commands, and the view from outside."""

import json
import shlex
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import app_files
import pytest
from port_scan import ScanResult
from testinfra.host import Host

SCANNER = Path(__file__).with_name("port_scan.py")
VISITOR = Path(__file__).with_name("web_check.py")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--config-folder",
        type=Path,
        required=True,
        metavar="FOLDER",
        help="the private config repo; bin/verify fills this in",
    )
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

    def now(self) -> datetime:
        """The server's clock (H4). The one of the computer that runs this can be wrong."""
        return datetime.fromtimestamp(int(self.as_operator("date +%s")), UTC)


@pytest.fixture(scope="module")
def server(host: Host) -> Server:
    return Server(host)


@pytest.fixture(scope="module")
def settings(host: Host) -> dict[str, Any]:
    """The server's settings from the config repo."""
    return host.ansible.get_variables()


@pytest.fixture(scope="module")
def apps(
    request: pytest.FixtureRequest, settings: dict[str, Any]
) -> list[app_files.App]:
    """The app files of this server in the config repo."""
    config = request.config.getoption("--config-folder")
    return app_files.read_all(config / "apps" / settings["inventory_hostname"])


class Outside:
    """Looks at the server like a stranger on the internet would.

    Full scans run in the background, because each takes most of a minute.
    """

    def __init__(self, scan_through: str) -> None:
        self._shell = shlex.split(scan_through)
        self._python = [*self._shell, "python3"] if scan_through else [sys.executable]
        self._running: dict[str, subprocess.Popen[str]] = {}

    def _start(self, program: Path, *arguments: str) -> subprocess.Popen[str]:
        with program.open() as source:
            return subprocess.Popen(
                [*self._python, "-", *arguments],
                stdin=source,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

    @staticmethod
    def _answer(process: subprocess.Popen[str], what: str) -> Any:
        output, errors = process.communicate(timeout=300)
        if process.returncode != 0:
            reason = errors.strip().splitlines()[-1]
            pytest.fail(f"NOT TESTED: {what} could not run: {reason}")
        return json.loads(output)

    def start(self, address: str) -> None:
        if address not in self._running:
            self._running[address] = self._start(SCANNER, address)

    def result(self, address: str) -> ScanResult:
        """Every TCP port of an address."""
        self.start(address)
        process = self._running.pop(address)
        return ScanResult(**self._answer(process, f"the scan of {address}"))

    def try_ports(self, address: str, ports: Iterable[int]) -> ScanResult:
        """Only some ports, now. Example: outside.try_ports("192.0.2.10", [9999])"""
        process = self._start(SCANNER, address, *map(str, ports))
        return ScanResult(**self._answer(process, f"the scan of {address}"))

    def visit(self, pages: Iterable[str]) -> dict[str, dict[str, dict[str, Any]]]:
        """Example: outside.visit(["blog.example.com/"])["blog.example.com/"]["https"]"""
        return self._answer(self._start(VISITOR, *pages), "visiting the websites")

    def reaches(self, address: str) -> bool:
        """Whether the server answers a ping, which the firewall lets everyone do."""
        ping = [*self._shell, "ping", "-c", "3", "-i", "0.3", "-W", "2", address]
        return subprocess.run(ping, capture_output=True).returncode == 0

    def stop(self) -> None:
        for process in self._running.values():
            process.kill()


@pytest.fixture(scope="session")
def outside(request: pytest.FixtureRequest) -> Iterator[Outside]:
    stranger = Outside(request.config.getoption("--scan-through"))
    yield stranger
    stranger.stop()


@pytest.fixture(scope="module", autouse=True)
def scan_early(
    request: pytest.FixtureRequest, outside: Outside, settings: dict[str, Any]
) -> None:
    """Start scanning before the other checks, unless no selected check needs it."""
    if not any("full_scan" in item.fixturenames for item in request.session.items):
        return
    for name in ("public_ipv4", "public_ipv6"):
        if name in settings:
            outside.start(settings[name])


@pytest.fixture
def full_scan(outside: Outside) -> Outside:
    """Asking for this makes the scan of every port start early."""
    return outside
