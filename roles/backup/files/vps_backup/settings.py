"""What the role backup wrote about the apps on this server."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FILE = Path("/etc/vps-backup/settings.json")
APPS = Path("/srv/apps")
# The part of an app that is not a database. No adaptor may have this name.
FILES = "files"


@dataclass(frozen=True)
class Database:
    """How to copy and load one database. See roles/apps/adaptors/README.md."""

    name: str
    copy: list[str]
    load: list[str]
    load_while: str
    contents: list[str]


@dataclass(frozen=True)
class App:
    """Example: App.parse({"name": "shop", "has_files": False, "databases": []}).parts"""

    name: str
    has_files: bool
    databases: list[Database]

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "App":
        databases = [Database(**database) for database in values["databases"]]
        return cls(values["name"], values["has_files"], databases)

    @property
    def files_folder(self) -> Path:
        return APPS / self.name / "data/app"

    @property
    def parts(self) -> list[str]:
        """Everything that is copied on its own. Example: ["postgres", "files"]"""
        names = [database.name for database in self.databases]
        return [*names, FILES] if self.has_files else names

    def database(self, name: str) -> Database:
        return next(entry for entry in self.databases if entry.name == name)

    def in_container(self, database: str, command: list[str]) -> list[str]:
        return ["docker", "exec", f"app-{self.name}-{database}-1", *command]


@dataclass(frozen=True)
class Settings:
    apps: list[App]
    environment: dict[str, str]  # where the storage is, and the secrets to use it

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "Settings":
        return cls([App.parse(app) for app in values["apps"]], values["environment"])

    @classmethod
    def read(cls, file: Path = FILE) -> "Settings":
        return cls.parse(json.loads(file.read_text()))

    def app(self, name: str) -> App:
        for app in self.apps:
            if app.name == name:
                return app
        known = ", ".join(app.name for app in self.apps)
        raise KeyError(f"there is no app {name!r} on this server, only: {known}")
