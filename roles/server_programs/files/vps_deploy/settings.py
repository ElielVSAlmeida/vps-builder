"""What the role deploys wrote about the apps that follow releases."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FILE = Path("/etc/vps-deploy/settings.json")
APPS = Path("/srv/apps")


@dataclass(frozen=True)
class Version:
    """One container that visitors reach. Only an A/B test has more than one (P8)."""

    name: str  # empty without a test
    service: str  # in compose.yml. Example: web-b
    tag: str


@dataclass(frozen=True)
class App:
    """Example: App.parse({...}).tags == ["release"]"""

    name: str
    image: str  # without a tag. Example: ghcr.io/example/blog
    key_file: str
    signed_for: str  # another app's name on a staging copy (P9)
    versions: list[Version]
    workers: list[str]
    port: int
    health: str
    domain: str

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "App":
        versions = [Version(**version) for version in values["versions"]]
        return cls(**{**values, "versions": versions})

    @property
    def folder(self) -> Path:
        return APPS / self.name

    @property
    def tags(self) -> list[str]:
        """Each one once, in the order of the versions."""
        return list(dict.fromkeys(version.tag for version in self.versions))

    def websites(self, tag: str) -> list[str]:
        """The containers that visitors reach and that change with a tag."""
        return [version.service for version in self.versions if version.tag == tag]

    def services(self, tag: str) -> list[str]:
        """Everything that changes with a tag. Workers belong to the first version."""
        own = self.workers if self.versions[0].tag == tag else []
        return [*self.websites(tag), *own]


def read_apps(file: Path) -> list[App]:
    """Example: read_apps(FILE)"""
    return [App.parse(values) for values in json.loads(file.read_text())["apps"]]
