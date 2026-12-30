"""Every source of numbers on one server, and one round through all of them."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from vps_archive.collecting import COLLECTED
from vps_archive.keeping import UPLOADED
from vps_backup import settings as backup_settings
from vps_backup import state as backup_state
from vps_deploy import settings as deploy_settings
from vps_deploy import state as deploy_state
from vps_deploy.web import Web

from vps_metrics import books, logins
from vps_metrics.collecting import Collector, Source
from vps_metrics.containers import CGROUPS, container_numbers, log_files
from vps_metrics.docker import Container, Docker
from vps_metrics.files import write
from vps_metrics.health import health_numbers
from vps_metrics.numbers import Number, as_text
from vps_metrics.settings import Settings

# The names of the units end with these, and the alert says so.
ARCHIVE_STEPS = {"collect": COLLECTED, "upload": UPLOADED}


@dataclass
class Server:
    """Example: write_round(server.collector(), server, FOLDER, datetime.now(UTC))"""

    settings: Settings
    docker: Docker
    web: Web
    certificates: books.Certificates
    cgroups: Path = CGROUPS
    lockout: Path = logins.LOCKOUT
    containers: list[Container] | None = field(default=None, init=False)

    def collector(self) -> Collector:
        return Collector(
            [
                Source("docker", self._docker),
                Source("backups", self._backups),
                Source("archive", lambda: books.archive_numbers(ARCHIVE_STEPS)),
                Source("deploys", self._deploys),
                Source("dates", self._dates),
                Source("logins", self._logins),
            ]
        )

    def _logins(self) -> list[Number]:
        return logins.wrong_passwords(self.lockout, datetime.now(UTC))

    def _docker(self) -> list[Number]:
        self.containers = None
        found = self.docker.containers()
        self.containers = found
        healthy = health_numbers(self.settings.websites, found, self.web)
        return [*container_numbers(found, self.cgroups), *healthy]

    @staticmethod
    def _backups() -> list[Number]:
        """Read again each time, because bin/apply may have added an app."""
        if not backup_settings.FILE.exists():
            return []
        apps = backup_settings.Settings.read().apps
        return books.backup_numbers(apps, backup_state.State(backup_state.FILE))

    @staticmethod
    def _deploys() -> list[Number]:
        if not deploy_settings.FILE.exists():
            return []
        apps = deploy_settings.read_apps(deploy_settings.FILE)
        return books.deploy_numbers(apps, deploy_state.State(deploy_state.FILE))

    def _dates(self) -> list[Number]:
        websites = books.website_certificates(self.settings.domains)
        files = {**websites, **self.settings.certificates}
        return books.expiry_numbers(files, self.settings.dates, self.certificates)


def write_round(
    collector: Collector, server: Server, folder: Path, now: datetime
) -> None:
    write(folder / "server.prom", as_text(collector.collect(now)))
    if server.containers is not None:
        write(folder / "containers.json", json.dumps(log_files(server.containers)))
