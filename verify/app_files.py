"""What the app files in the config repo say must be running. Never decrypts anything."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class App:
    """One file such as apps/web1/blog.yml. Example: App.read(file).containers"""

    name: str
    settings: dict[str, Any]

    @classmethod
    def read(cls, file: Path) -> "App":
        return cls(file.stem, yaml.safe_load(file.read_text()))

    @property
    def domains(self) -> list[str]:
        return self.settings["domains"]

    @property
    def release(self) -> dict[str, Any]:
        """Empty for an app with a fixed image."""
        return self.settings.get("release") or {}

    @property
    def has_login(self) -> bool:
        """Whether strangers are kept out, as on a staging copy (P9)."""
        return bool(self.settings.get("login"))

    @property
    def websites(self) -> list[str]:
        """What visitors reach, one container for each version of an A/B test (P8).

        Example: ["app-blog-web-1", "app-blog-web-b-1"]
        """
        others = (self.settings.get("ab_test") or {}).get("versions", [])[1:]
        services = ["web", *(f"web-{version['name']}" for version in others)]
        return [f"app-{self.name}-{service}-1" for service in services]

    @property
    def databases_by_need(self) -> dict[str, str]:
        """Example: {"postgres": "app-blog-postgres-1"}"""
        needs = self.settings.get("needs") or ()
        return {need: f"app-{self.name}-{need}-1" for need in needs}

    @property
    def databases(self) -> list[str]:
        return list(self.databases_by_need.values())

    @property
    def backup_parts(self) -> list[str]:
        """What is copied on its own. Example: ["blog/postgres", "blog/files"]"""
        files = ["files"] if self.settings.get("writable") else []
        needs = self.settings.get("needs") or ()
        return [f"{self.name}/{part}" for part in [*needs, *files]]

    @property
    def containers(self) -> set[str]:
        workers = self.settings.get("workers") or ()
        own = {f"app-{self.name}-{worker}-1" for worker in workers}
        return {*own, *self.databases, *self.websites}


def read_all(folder: Path) -> list[App]:
    """Every app of one server. Example: read_all(Path("my-servers/apps/web1"))"""
    files = [f for f in folder.glob("*.yml") if not f.name.endswith(".sops.yml")]
    return [App.read(file) for file in sorted(files)]
