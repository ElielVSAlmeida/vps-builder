"""What the role and bin/verify tell this program: the owner's settings and the app files."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from vps_grafana.checks import Website


@dataclass(frozen=True)
class Tokens:
    """They stay on the operator's computer (M2)."""

    grafana: str
    checks: str


@dataclass(frozen=True)
class Settings:
    monitoring: dict[str, Any]
    tokens: Tokens
    heartbeat: str
    servers: list[str]
    websites: list[Website]
    authority: str

    @classmethod
    def of(cls, values: dict[str, Any], config: Path) -> "Settings":
        """Example: Settings.of(host.ansible.get_variables(), Path("../my-servers"))"""
        servers = sorted(values["groups"]["servers"])
        return cls(
            values["monitoring"],
            Tokens(
                values["monitoring_grafana_token"], values["monitoring_checks_token"]
            ),
            values["monitoring_heartbeat_url"],
            servers,
            [site for server in servers for site in websites(config / "apps" / server)],
            values.get("monitoring_ca", ""),
        )


def websites(folder: Path) -> list[Website]:
    """Those of one server. Visitors do not use staging copies, so they do not count (P9)."""
    found = []
    for file in sorted(folder.glob("*.yml")):
        app = (
            {} if file.name.endswith(".sops.yml") else yaml.safe_load(file.read_text())
        )
        if app.get("domains") and "login" not in app:
            address = f"https://{app['domains'][0]}{app['health']}"
            important = app.get("outside_check") == "every_minute"
            found.append(Website(folder.name, file.stem, address, important))
    return found
