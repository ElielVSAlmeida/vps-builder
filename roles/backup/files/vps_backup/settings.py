"""What the role backup wrote about the apps on this server."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

FILE = Path("/etc/vps-backup/settings.json")
APPS = Path("/srv/apps")
# The part of an app that is not a database. No adaptor may have this name.
FILES = "files"


def region(address: str) -> str:
    """The storage checks it as part of the signature.

    Example: region("https://s3.eu-central-003.backblazeb2.com/web1") == "eu-central-003"
    """
    named = re.match(r"s3[.-]([a-z0-9-]+)\.[a-z]", urlsplit(address).netloc)
    return named[1] if named else "us-east-1"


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
    """Example: App.parse({"name": "shop", "writable": [], "databases": []}).parts"""

    name: str
    writable: list[str]  # as the app sees them. Example: ["/uploads"]
    databases: list[Database]

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "App":
        databases = [Database(**database) for database in values["databases"]]
        return cls(values["name"], values["writable"], databases)

    @property
    def folder(self) -> Path:
        return APPS / self.name

    @property
    def files_folder(self) -> Path:
        return self.folder / "data/app"

    @property
    def data_folders(self) -> list[str]:
        """Those that must exist before a container starts, inside the folder "data"."""
        names = [database.name for database in self.databases]
        return [*names, *(f"app/{path.strip('/')}" for path in self.writable)]

    @property
    def parts(self) -> list[str]:
        """Everything that is copied on its own. Example: ["postgres", "files"]"""
        names = [database.name for database in self.databases]
        return [*names, FILES] if self.writable else names

    @property
    def compose(self) -> list[str]:
        """The start of every command about all of its containers."""
        return ["docker", "compose", "--file", str(self.folder / "compose.yml")]

    def database(self, name: str) -> Database:
        return next(entry for entry in self.databases if entry.name == name)

    def in_container(
        self, database: str, command: list[str], *options: str
    ) -> list[str]:
        container = f"app-{self.name}-{database}-1"
        return ["docker", "exec", *options, container, *command]


@dataclass(frozen=True)
class Settings:
    apps: list[App]
    environment: dict[str, str]  # where the storage is, and the secrets to use it

    @classmethod
    def parse(cls, values: dict[str, Any]) -> "Settings":
        apps = [App.parse(app) for app in values["apps"]]
        address = values["environment"].get("RESTIC_REPOSITORY", "")
        # Otherwise restic asks for it, which the server's key may not be allowed to do.
        named = {"AWS_DEFAULT_REGION": region(address.removeprefix("s3:"))}
        return cls(apps, {**named, **values["environment"]})

    @classmethod
    def read(cls, file: Path = FILE) -> "Settings":
        return cls.parse(json.loads(file.read_text()))

    def app(self, name: str) -> App:
        for app in self.apps:
            if app.name == name:
                return app
        known = ", ".join(app.name for app in self.apps)
        raise KeyError(f"there is no app {name!r} on this server, only: {known}")
